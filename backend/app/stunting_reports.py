"""Simpan hasil impor dan susun laporan stunting (statistik bulanan, semesteran, anggaran, dashboard)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from flask import current_app
from sqlalchemy import delete, func, or_, select, tuple_

from .models import (
    BudgetDetail,
    Department,
    DevelopmentIndicator,
    IndicatorAchievement,
    IndicatorTagging,
    IndicatorTarget,
    IndicatorTaggingType,
    OrganizationalUnit,
    Program,
    Stage,
    StuntingBudgetTagging,
    StuntingFile,
    StuntingRegion,
    StuntingRegionAlias,
    StuntingReport,
    StuntingValue,
    Subactivity,
    SubactivityTagging,
    TaggingType,
    Unit,
    Year,
)
from .stunting_catalog import (
    DEFAULT_MODULE,
    DOCUMENT_CATEGORIES,
    FILE_ROLE_LABELS,
    METRICS_BY_SOURCE,
    MODULES,
    MONTH_NAMES,
    NUTRITION_DERIVED,
    SEMESTER_SOURCES,
    SOURCE_LABELS,
    metric_json,
    normalize_name,
    period_label,
)

MONTHLY_LEVELS = ("city", "district", "health_center", "village")
LEVEL_LABELS = {
    "city": "Kota",
    "district": "Kecamatan",
    "health_center": "Puskesmas",
    "village": "Kelurahan",
}
CITY_NAME = "Kota Tegal"


# ---------------------------------------------------------------------------
# Wilayah
# ---------------------------------------------------------------------------
def load_regions(session):
    regions = session.scalars(
        select(StuntingRegion).order_by(StuntingRegion.sort_order, StuntingRegion.name)
    ).all()
    districts = [region for region in regions if region.level == "district"]
    villages = [region for region in regions if region.level == "village"]
    aliases = dict(session.execute(select(StuntingRegionAlias.alias, StuntingRegionAlias.region_id)).all())
    return districts, villages, aliases


def region_json(region: StuntingRegion, aliases: list[str] | None = None) -> dict[str, Any]:
    data = {
        "id": region.id,
        "level": region.level,
        "code": region.code,
        "name": region.name,
        "parent_id": region.parent_id,
        "health_center": region.health_center,
        "unit_code": region.unit_code,
        "sort_order": region.sort_order,
    }
    if aliases is not None:
        data["aliases"] = aliases
    return data


# ---------------------------------------------------------------------------
# Laporan & file
# ---------------------------------------------------------------------------
def find_report(session, source: str, year: int, period: int, scope_region_id: int | None):
    return session.scalar(
        select(StuntingReport).where(
            StuntingReport.source == source,
            StuntingReport.year == year,
            StuntingReport.period == period,
            StuntingReport.scope_region_id.is_(None)
            if scope_region_id is None
            else StuntingReport.scope_region_id == scope_region_id,
        )
    )


def get_or_create_report(session, source: str, year: int, period: int, scope_region_id: int | None):
    """Laporan untuk periode itu; tolak campuran cakupan kota dan kecamatan dalam satu semester."""
    report = find_report(session, source, year, period, scope_region_id)
    if report is not None:
        return report
    if source in SEMESTER_SOURCES:
        conflict = session.scalar(
            select(StuntingReport.id).where(
                StuntingReport.source == source,
                StuntingReport.year == year,
                StuntingReport.period == period,
                StuntingReport.scope_region_id.is_not(None)
                if scope_region_id is None
                else StuntingReport.scope_region_id.is_(None),
            )
        )
        if conflict is not None:
            raise ValueError(
                "Periode ini sudah berisi data dengan cakupan berbeda (seluruh kota vs per kecamatan). "
                "Hapus data itu dulu agar angka tidak terhitung dua kali."
            )
    report = StuntingReport(
        source=source,
        period_type="month" if source == "nutrition_monthly" else "semester",
        year=year,
        period=period,
        scope_region_id=scope_region_id,
    )
    session.add(report)
    session.flush()
    return report


def replace_report_values(session, report: StuntingReport, matched: dict[int, dict[str, float]]) -> int:
    session.execute(delete(StuntingValue).where(StuntingValue.report_id == report.id))
    rows = [
        {"report_id": report.id, "region_id": region_id, "metric_code": code, "value": value}
        for region_id, values in matched.items()
        for code, value in values.items()
    ]
    if rows:
        session.execute(StuntingValue.__table__.insert(), rows)
    report.row_count = len(matched)
    report.updated_at = datetime.now()
    return len(rows)


def retire_current_files(session, report_id: int, role: str) -> None:
    """Versi lama tetap disimpan (riwayat privat); hanya versi terbaru yang tampil publik."""
    for item in session.scalars(
        select(StuntingFile).where(
            StuntingFile.report_id == report_id,
            StuntingFile.role == role,
            StuntingFile.is_current.is_(True),
        )
    ):
        item.is_current = False
        item.is_public = False


def file_json(item: StuntingFile, admin: bool = False) -> dict[str, Any]:
    data = {
        "id": item.id,
        "role": item.role,
        "module": item.module,
        "role_label": FILE_ROLE_LABELS.get(item.role, item.role),
        "category": item.category,
        "category_label": DOCUMENT_CATEGORIES.get(item.category or "", ""),
        "title": item.title,
        "year": item.year,
        "filename": item.original_filename,
        "size_bytes": item.size_bytes,
        "uploaded_at": item.uploaded_at.isoformat(sep=" ", timespec="minutes"),
        "download_url": (
            f"/api/admin/stunting/files/{item.id}/download"
            if admin
            else f"/api{MODULES[item.module].public_path}/files/{item.id}/download"
        ),
    }
    if admin:
        data.update(
            {
                "report_id": item.report_id,
                "is_public": item.is_public,
                "is_current": item.is_current,
                "sha256": item.sha256,
            }
        )
    return data


def final_report_ids(session, report_ids) -> set[int]:
    """Laporan berstatus final = punya PDF resmi versi terbaru."""
    if not report_ids:
        return set()
    return set(
        session.scalars(
            select(StuntingFile.report_id).where(
                StuntingFile.report_id.in_(list(report_ids)),
                StuntingFile.role == "official_pdf",
                StuntingFile.is_current.is_(True),
            )
        )
    )


def report_json(report: StuntingReport, is_final: bool, district_name: str | None = None) -> dict[str, Any]:
    return {
        "id": report.id,
        "source": report.source,
        "source_label": SOURCE_LABELS[report.source],
        "period_type": report.period_type,
        "year": report.year,
        "period": report.period,
        "period_label": period_label(report.period_type, report.period, report.year),
        "scope_region_id": report.scope_region_id,
        "scope_label": district_name or CITY_NAME,
        "source_title": report.source_title,
        "data_pulled_at": report.data_pulled_at.isoformat(sep=" ", timespec="minutes")
        if report.data_pulled_at
        else None,
        "row_count": report.row_count,
        "status": "final" if is_final else "draft",
        "updated_at": report.updated_at.isoformat(sep=" ", timespec="minutes"),
    }


def _visible_reports(session, source: str, *conditions):
    """Laporan yang boleh tampil publik: punya data, dan (bila draf disembunyikan) sudah final."""
    reports = session.scalars(
        select(StuntingReport)
        .where(StuntingReport.source == source, StuntingReport.row_count > 0, *conditions)
        .order_by(StuntingReport.year, StuntingReport.period)
    ).all()
    finals = final_report_ids(session, [report.id for report in reports])
    if not current_app.config.get("STUNTING_SHOW_DRAFT", True):
        reports = [report for report in reports if report.id in finals]
    return reports, finals


# ---------------------------------------------------------------------------
# Statistik bulanan
# ---------------------------------------------------------------------------
def derive_nutrition(counts: dict[str, float]) -> dict[str, dict[str, Any]]:
    result = {}
    for code, _label, numerators, denominator in NUTRITION_DERIVED:
        count = sum(counts.get(item, 0.0) for item in numerators)
        base = counts.get(denominator, 0.0)
        result[code] = {
            "count": int(count),
            "denominator": int(base),
            "percent": round(count / base * 100, 2) if base else None,
        }
    return result


def _group_key(level: str, village: StuntingRegion, districts: dict[int, StuntingRegion]):
    if level == "city":
        return ("city", CITY_NAME, None)
    if level == "district":
        district = districts.get(village.parent_id)
        return (district.code, district.name, None) if district else ("-", "Tanpa kecamatan", None)
    if level == "health_center":
        name = village.health_center or "Tanpa puskesmas"
        return (name, f"Puskesmas {name}" if village.health_center else name, None)
    district = districts.get(village.parent_id)
    return (village.code, village.name, district.name if district else None)


def _report_counts(session, report_ids: list[int]):
    rows = session.execute(
        select(StuntingValue.report_id, StuntingValue.region_id, StuntingValue.metric_code, StuntingValue.value)
        .where(StuntingValue.report_id.in_(report_ids))
    ).all()
    data: dict[int, dict[int, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for report_id, region_id, code, value in rows:
        data[report_id][region_id][code] = float(value)
    return data


def aggregate(values_by_region: dict[int, dict[str, float]], villages, districts, level: str):
    groups: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for village in villages:
        counts = values_by_region.get(village.id)
        if counts is None:
            continue
        key, name, parent = _group_key(level, village, districts)
        if key not in groups:
            groups[key] = {"code": key, "name": name, "parent": parent, "counts": defaultdict(float), "villages": 0}
            order.append(key)
        group = groups[key]
        group["villages"] += 1
        for code, value in counts.items():
            group["counts"][code] += value
    result = []
    for key in order:
        group = groups[key]
        counts = dict(group["counts"])
        result.append(
            {
                "code": group["code"],
                "name": group["name"],
                "parent": group["parent"],
                "village_count": group["villages"],
                "counts": {code: int(value) if value == int(value) else value for code, value in counts.items()},
                "derived": derive_nutrition(counts),
            }
        )
    return result


def monthly_options(session) -> dict[str, Any]:
    reports, finals = _visible_reports(session, "nutrition_monthly")
    years: dict[int, list[int]] = defaultdict(list)
    for report in reports:
        years[report.year].append(report.period)
    return {
        "years": [
            {"year": year, "months": sorted(months)} for year, months in sorted(years.items(), reverse=True)
        ],
        "latest": {"year": reports[-1].year, "month": reports[-1].period} if reports else None,
    }


def monthly_report(session, year: int, month: int, level: str) -> dict[str, Any] | None:
    reports, finals = _visible_reports(
        session, "nutrition_monthly", StuntingReport.year == year, StuntingReport.period == month
    )
    if not reports:
        return None
    report = reports[0]
    districts, villages, _ = load_regions(session)
    district_map = {district.id: district for district in districts}
    counts = _report_counts(session, [report.id])[report.id]
    city = aggregate(counts, villages, district_map, "city")
    return {
        "report": report_json(report, report.id in finals),
        "level": level,
        "level_label": LEVEL_LABELS[level],
        "rows": aggregate(counts, villages, district_map, level),
        "total": city[0] if city else None,
        "metrics": [metric_json(metric) for metric in METRICS_BY_SOURCE["nutrition_monthly"]],
        "derived": [{"code": code, "name": label} for code, label, _n, _d in NUTRITION_DERIVED],
        "files": [
            file_json(item)
            for item in session.scalars(
                select(StuntingFile).where(
                    StuntingFile.report_id == report.id,
                    StuntingFile.is_public.is_(True),
                    StuntingFile.is_current.is_(True),
                )
            )
        ],
    }


def monthly_trend(session, limit: int = 12, year: int | None = None, region_code: str | None = None):
    """Prevalensi kota (atau satu wilayah) per bulan: setahun penuh, atau N bulan terakhir."""
    conditions = [StuntingReport.year == year] if year else []
    reports, finals = _visible_reports(session, "nutrition_monthly", *conditions)
    if not year:
        reports = reports[-limit:]
    if not reports:
        return []
    districts, villages, _ = load_regions(session)
    district_map = {district.id: district for district in districts}
    selected = villages
    if region_code:
        region = next((item for item in districts + villages if item.code == region_code), None)
        if region is None:
            raise ValueError("Wilayah tidak ditemukan.")
        selected = [
            village for village in villages if village.id == region.id or village.parent_id == region.id
        ]
    data = _report_counts(session, [report.id for report in reports])
    points = []
    for report in reports:
        city = aggregate(data.get(report.id, {}), selected, district_map, "city")
        if not city:
            continue
        points.append(
            {
                "year": report.year,
                "month": report.period,
                "label": f"{MONTH_NAMES[report.period - 1][:3]} {report.year}",
                "status": "final" if report.id in finals else "draft",
                "derived": city[0]["derived"],
            }
        )
    return points


# ---------------------------------------------------------------------------
# Statistik semesteran
# ---------------------------------------------------------------------------
def semester_options(session) -> dict[str, Any]:
    result = defaultdict(set)
    for source in SEMESTER_SOURCES:
        reports, _ = _visible_reports(session, source)
        for report in reports:
            result[(report.year, report.period)].add(source)
    keys = sorted(result, reverse=True)
    return {
        "periods": [
            {"year": year, "semester": semester, "sources": sorted(result[(year, semester)])}
            for year, semester in keys
        ],
        "sources": [{"code": code, "name": SOURCE_LABELS[code]} for code in SEMESTER_SOURCES],
    }


def semester_report(session, year: int, semester: int, source: str, district_code: str | None):
    districts, villages, _ = load_regions(session)
    district_map = {district.id: district for district in districts}
    reports, finals = _visible_reports(
        session, source, StuntingReport.year == year, StuntingReport.period == semester
    )
    data = _report_counts(session, [report.id for report in reports]) if reports else {}
    values: dict[int, dict[str, float]] = {}
    for report in reports:
        values.update(data.get(report.id, {}))
    if district_code:
        district = next((item for item in districts if item.code == district_code), None)
        if district is None:
            raise ValueError("Kecamatan tidak ditemukan.")
        villages = [village for village in villages if village.parent_id == district.id]
    metrics = METRICS_BY_SOURCE[source]
    rows = []
    totals: dict[str, float] = defaultdict(float)
    for village in villages:
        counts = values.get(village.id)
        if counts is None:
            continue
        for code, value in counts.items():
            totals[code] += value
        rows.append(
            {
                "code": village.code,
                "name": village.name,
                "district": district_map[village.parent_id].name if village.parent_id in district_map else None,
                "values": {code: counts.get(code) for code in (metric.code for metric in metrics)},
            }
        )
    covered = {report.scope_region_id for report in reports}
    return {
        "year": year,
        "semester": semester,
        "source": source,
        "source_label": SOURCE_LABELS[source],
        "metrics": [metric_json(metric) for metric in metrics],
        "rows": rows,
        "totals": {code: totals.get(code) for code in (metric.code for metric in metrics)} if rows else None,
        "reports": [
            report_json(
                report,
                report.id in finals,
                district_map[report.scope_region_id].name if report.scope_region_id in district_map else None,
            )
            for report in reports
        ],
        "districts_missing": []
        if None in covered
        else [district.name for district in districts if district.id not in covered],
    }


def semester_comparison(session, year: int, source: str):
    """Total kota semester 1 vs 2 untuk satu form."""
    result = {}
    for semester in (1, 2):
        report = semester_report(session, year, semester, source, None)
        result[semester] = report["totals"]
    return result


# ---------------------------------------------------------------------------
# Anggaran stunting (dari tagging sub kegiatan)
# ---------------------------------------------------------------------------
def module_tagging_type(session, year: int, module: str = DEFAULT_MODULE) -> TaggingType | None:
    """Jenis tagging anggaran modul: pilihan admin, atau yang namanya memuat kata kunci modul."""
    configured = session.scalar(
        select(TaggingType)
        .join(StuntingBudgetTagging, StuntingBudgetTagging.tagging_type_id == TaggingType.id)
        .where(StuntingBudgetTagging.year == year, StuntingBudgetTagging.module == module)
    )
    if configured is not None:
        return configured
    return session.scalar(
        select(TaggingType)
        .join(Year, Year.id == TaggingType.year_id)
        .where(Year.name == year, func.lower(TaggingType.name).like(f"%{MODULES[module].keyword}%"))
        .order_by(TaggingType.id)
        .limit(1)
    )


def budget_stages(session, year_id: int):
    return session.execute(
        select(Stage.id, Stage.name)
        .join(BudgetDetail, BudgetDetail.stage_id == Stage.id)
        .where(BudgetDetail.year_id == year_id, Stage.year_id == year_id)
        .group_by(Stage.id, Stage.name)
        .order_by(func.max(BudgetDetail.id).desc(), Stage.id.desc())
    ).all()


def _tagged_budget_rows(session, year_id: int, stage_id: int, tagging_type_id: int):
    """Baris anggaran sub kegiatan bertanda, dijumlah per PD/program/sub kegiatan/sub unit.

    Dua langkah agar SQLite tidak memindai seluruh baris tahapan untuk setiap tagging:
    ambil daftar tagging (kecil) dulu, lalu baca baris anggaran lewat indeks
    (year_id, stage_id, organizational_unit_id, subactivity_id). Aturan paket/kelompok sama
    dengan halaman Tagging: tagging tanpa paket mencakup seluruh sub kegiatan di sub unit itu.
    """
    taggings = session.execute(
        select(
            SubactivityTagging.organizational_unit_id,
            SubactivityTagging.subactivity_id,
            SubactivityTagging.package_group_id,
        ).where(SubactivityTagging.tagging_type_id == tagging_type_id)
    ).all()
    if not taggings:
        return []
    whole = {(unit_id, sub_id) for unit_id, sub_id, group_id in taggings if group_id is None}
    groups = {(unit_id, sub_id, group_id) for unit_id, sub_id, group_id in taggings if group_id is not None}
    pairs = sorted({(unit_id, sub_id) for unit_id, sub_id, _ in taggings})
    totals: dict[tuple, int] = defaultdict(int)
    for start in range(0, len(pairs), 400):
        chunk = pairs[start:start + 400]
        for row in session.execute(
            select(
                Department.code,
                Department.name,
                Program.code,
                Program.name,
                Subactivity.code,
                Subactivity.name,
                OrganizationalUnit.name,
                BudgetDetail.organizational_unit_id,
                BudgetDetail.subactivity_id,
                BudgetDetail.package_group_id,
                func.sum(func.coalesce(BudgetDetail.budget, 0)),
            )
            .join(Department, Department.id == BudgetDetail.department_id)
            .join(Program, Program.id == BudgetDetail.program_id)
            .join(Subactivity, Subactivity.id == BudgetDetail.subactivity_id)
            .join(OrganizationalUnit, OrganizationalUnit.id == BudgetDetail.organizational_unit_id)
            .where(
                BudgetDetail.year_id == year_id,
                BudgetDetail.stage_id == stage_id,
                tuple_(BudgetDetail.organizational_unit_id, BudgetDetail.subactivity_id).in_(chunk),
            )
            .group_by(
                Department.code, Department.name, Program.code, Program.name, Subactivity.code,
                Subactivity.name, OrganizationalUnit.name, BudgetDetail.organizational_unit_id,
                BudgetDetail.subactivity_id, BudgetDetail.package_group_id,
            )
        ):
            *labels, unit_id, sub_id, group_id, amount = row
            if (unit_id, sub_id) in whole or (unit_id, sub_id, group_id) in groups:
                totals[tuple(labels)] += int(amount or 0)
    # urutan: nama PD, kode program, kode sub kegiatan (sama seperti sebelumnya)
    return [
        (*labels, amount)
        for labels, amount in sorted(totals.items(), key=lambda item: (item[0][1], item[0][2], item[0][4]))
    ]

def budget_years(session) -> list[int]:
    return list(session.scalars(select(Year.name).order_by(Year.name.desc())))


def budget_report(session, year: int, stage_id: int | None, module: str = DEFAULT_MODULE) -> dict[str, Any]:
    year_id = session.scalar(select(Year.id).where(Year.name == year))
    if year_id is None:
        raise LookupError(f"Tahun {year} tidak tersedia.")
    stages = budget_stages(session, year_id)
    if stage_id is None:
        stage_id = stages[0].id if stages else None
    elif stage_id not in {stage.id for stage in stages}:
        raise LookupError("Tahapan tidak tersedia untuk tahun ini.")
    tagging = module_tagging_type(session, year, module)
    result: dict[str, Any] = {
        "year": year,
        "stages": [{"id": stage.id, "name": stage.name} for stage in stages],
        "stage_id": stage_id,
        "tagging": {"id": tagging.id, "code": tagging.code, "name": tagging.name} if tagging else None,
        "total": 0,
        "total_budget_all": 0,
        "share_percent": None,
        "subactivity_count": 0,
        "departments": [],
        "programs": [],
        "rows": [],
    }
    if stage_id is None or tagging is None:
        return result
    rows = _tagged_budget_rows(session, year_id, stage_id, tagging.id)
    all_budget = session.scalar(
        select(func.sum(func.coalesce(BudgetDetail.budget, 0))).where(
            BudgetDetail.year_id == year_id, BudgetDetail.stage_id == stage_id
        )
    ) or 0
    departments: dict[str, dict[str, Any]] = {}
    programs: dict[str, dict[str, Any]] = {}
    subactivities = set()
    for dept_code, dept_name, program_code, program_name, sub_code, sub_name, unit_name, amount in rows:
        amount = int(amount or 0)
        department = departments.setdefault(dept_code, {"code": dept_code, "name": dept_name, "total": 0, "subactivities": set()})
        department["total"] += amount
        department["subactivities"].add(sub_code)
        program = programs.setdefault(program_code, {"code": program_code, "name": program_name, "total": 0})
        program["total"] += amount
        subactivities.add((dept_code, sub_code))
        result["rows"].append(
            {
                "department": dept_name,
                "unit": unit_name,
                "program_code": program_code,
                "program": program_name,
                "subactivity_code": sub_code,
                "subactivity": sub_name,
                "budget": amount,
            }
        )
    total = sum(item["total"] for item in departments.values())
    result.update(
        {
            "total": total,
            "total_budget_all": int(all_budget),
            "share_percent": round(total / all_budget * 100, 2) if all_budget else None,
            "subactivity_count": len(subactivities),
            "departments": sorted(
                (
                    {"code": item["code"], "name": item["name"], "total": item["total"],
                     "subactivity_count": len(item["subactivities"])}
                    for item in departments.values()
                ),
                key=lambda item: -item["total"],
            ),
            "programs": sorted(programs.values(), key=lambda item: -item["total"]),
        }
    )
    return result


def budget_series(session, module: str = DEFAULT_MODULE) -> list[dict[str, Any]]:
    """Total anggaran modul per tahun pada tahapan terbaru masing-masing tahun."""
    series = []
    for year in sorted(budget_years(session)):
        report = budget_report(session, year, None, module)
        if report["tagging"] and report["stage_id"] and report["subactivity_count"]:
            stage_name = next(stage["name"] for stage in report["stages"] if stage["id"] == report["stage_id"])
            series.append({"year": year, "stage": stage_name, "total": report["total"],
                           "subactivity_count": report["subactivity_count"]})
    return series


# ---------------------------------------------------------------------------
# Tahunan & dashboard
# ---------------------------------------------------------------------------
def _thematic_item(session, module: str = DEFAULT_MODULE):
    return session.scalar(
        select(IndicatorTaggingType)
        .where(
            IndicatorTaggingType.category == "tematik",
            func.lower(IndicatorTaggingType.name).like(f"%{MODULES[module].keyword}%"),
        )
        .order_by(IndicatorTaggingType.year_end.desc())
        .limit(1)
    )


def thematic_document(session, module: str = DEFAULT_MODULE):
    """Dokumen tematik Indikator Pembangunan untuk modul (nama memuat kata kunci modul), bila ada."""
    item = _thematic_item(session, module)
    if item is None:
        return None
    return {"code": item.code, "name": item.name, "year_start": item.year_start, "year_end": item.year_end}


def _number(value):
    return float(value) if value is not None else None


def thematic_target(session, year: int | None = None) -> dict[str, Any] | None:
    """Target tahun berjalan untuk kartu Dashboard, dari dokumen tematik "Stunting".

    Indikator dipilih: nama memuat "prevalensi" dan "stunting", lalu nama memuat "stunting",
    lalu indikator pertama dokumen. Target diambil langsung dari dokumen tematik (tanpa pewarisan).
    """
    document = _thematic_item(session)
    if document is None:
        return None
    rows = session.execute(
        select(DevelopmentIndicator.id, DevelopmentIndicator.name, DevelopmentIndicator.polarity, Unit.name)
        .join(IndicatorTagging, IndicatorTagging.indicator_id == DevelopmentIndicator.id)
        .join(Unit, Unit.id == DevelopmentIndicator.unit_id)
        .where(IndicatorTagging.tagging_type_id == document.id)
        .order_by(IndicatorTagging.sort_order, DevelopmentIndicator.id)
    ).all()
    if not rows:
        return None

    def rank(row):
        name = row[1].lower()
        return (0 if "prevalensi" in name and "stunting" in name else 1 if "stunting" in name else 2)

    indicator_id, name, polarity, unit = min(rows, key=rank)
    year = year or date.today().year
    targets = {
        item.year: item
        for item in session.scalars(
            select(IndicatorTarget).where(
                IndicatorTarget.indicator_id == indicator_id,
                IndicatorTarget.tagging_type_id == document.id,
            )
        )
    }
    target_year = year if year in targets else max((item for item in targets if item <= year), default=None)
    target = targets.get(target_year)
    achievement = session.scalar(
        select(IndicatorAchievement)
        .where(
            IndicatorAchievement.indicator_id == indicator_id,
            or_(IndicatorAchievement.value.is_not(None), IndicatorAchievement.text_value.is_not(None)),
        )
        .order_by(IndicatorAchievement.year.desc())
        .limit(1)
    )
    return {
        "document": {"code": document.code, "name": document.name},
        "indicator": name,
        "unit": unit,
        "polarity": polarity,
        "year": target_year,
        "target": {"value": _number(target.value), "text": target.text_value} if target else None,
        "achievement": (
            {"year": achievement.year, "value": _number(achievement.value), "text": achievement.text_value,
             "note": achievement.note}
            if achievement
            else None
        ),
    }


def annual_recap(session) -> list[dict[str, Any]]:
    """Per tahun: Februari dan Agustus (bulan timbang serentak) serta bulan terakhir. Tidak dijumlah."""
    reports, finals = _visible_reports(session, "nutrition_monthly")
    if not reports:
        return []
    districts, villages, _ = load_regions(session)
    district_map = {district.id: district for district in districts}
    data = _report_counts(session, [report.id for report in reports])
    by_year: dict[int, dict[int, StuntingReport]] = defaultdict(dict)
    for report in reports:
        by_year[report.year][report.period] = report

    def point(report):
        if report is None:
            return None
        city = aggregate(data.get(report.id, {}), villages, district_map, "city")
        return {"month": report.period, "label": MONTH_NAMES[report.period - 1], "derived": city[0]["derived"]} if city else None

    result = []
    for year in sorted(by_year, reverse=True):
        months = by_year[year]
        result.append(
            {
                "year": year,
                "february": point(months.get(2)),
                "august": point(months.get(8)),
                "latest": point(months[max(months)]),
                "month_count": len(months),
            }
        )
    return result


def latest_public_files(session, limit: int = 5, module: str = DEFAULT_MODULE):
    return [
        file_json(item)
        for item in session.scalars(
            select(StuntingFile)
            .where(StuntingFile.is_public.is_(True), StuntingFile.is_current.is_(True), StuntingFile.module == module)
            .order_by(StuntingFile.uploaded_at.desc(), StuntingFile.id.desc())
            .limit(limit)
        )
    ]


def dashboard_summary(session) -> dict[str, Any]:
    reports, finals = _visible_reports(session, "nutrition_monthly")
    districts, villages, _ = load_regions(session)
    district_map = {district.id: district for district in districts}
    latest = None
    if reports:
        current = reports[-1]
        lookup = {(report.year, report.period): report for report in reports}
        prev_key = (current.year, current.period - 1) if current.period > 1 else (current.year - 1, 12)
        previous = lookup.get(prev_key)
        last_year = lookup.get((current.year - 1, current.period))
        wanted = [item for item in (current, previous, last_year) if item is not None]
        data = _report_counts(session, [item.id for item in wanted])

        def city(report):
            if report is None:
                return None
            rows = aggregate(data.get(report.id, {}), villages, district_map, "city")
            return rows[0] if rows else None

        current_city = city(current)
        top = sorted(
            (
                row for row in aggregate(data.get(current.id, {}), villages, district_map, "village")
                if row["derived"]["stunting"]["percent"] is not None
            ),
            key=lambda row: (-row["derived"]["stunting"]["percent"], row["name"]),
        )[:5]
        latest = {
            "report": report_json(current, current.id in finals),
            "total": current_city,
            "previous": {"label": period_label("month", previous.period, previous.year), "derived": city(previous)["derived"]}
            if previous and city(previous)
            else None,
            "last_year": {"label": period_label("month", last_year.period, last_year.year), "derived": city(last_year)["derived"]}
            if last_year and city(last_year)
            else None,
            "top_villages": [
                {"name": row["name"], "district": row["parent"], "derived": row["derived"]} for row in top
            ],
        }
    semester = semester_options(session)["periods"]
    budget = None
    years = budget_series(session)
    if years:
        budget = years[-1]
    return {
        "latest": latest,
        "trend": monthly_trend(session, 12),
        "semester": semester[0] if semester else None,
        "budget": budget,
        "thematic": thematic_document(session),
        "thematic_target": thematic_target(session),
        "files": latest_public_files(session, 5),
    }


def budget_notice(session, year: int, module: str = DEFAULT_MODULE) -> dict[str, Any]:
    """Status anggaran modul satu tahun untuk panel Kelengkapan admin."""
    year_id = session.scalar(select(Year.id).where(Year.name == year))
    if year_id is None:
        return {"year": year, "state": "no_budget", "tagging": None, "subactivity_count": 0, "stage": None}
    report = budget_report(session, year, None, module)
    stage = next((item["name"] for item in report["stages"] if item["id"] == report["stage_id"]), None)
    if not report["stages"]:
        state = "no_budget"
    elif not report["tagging"]:
        state = "no_tagging_type"
    elif not report["subactivity_count"]:
        state = "no_tagged_subactivity"
    else:
        state = "ok"
    return {
        "year": year,
        "state": state,
        "tagging": report["tagging"],
        "stage": stage,
        "subactivity_count": report["subactivity_count"],
        "total": report["total"],
    }


# ---------------------------------------------------------------------------
# Sinkronisasi wilayah dengan Perangkat Daerah
# ---------------------------------------------------------------------------
_UNIT_PREFIX = re.compile(r"^\s*(kecamatan|kelurahan|desa)\s+", re.IGNORECASE)


def _unit_kind(name: str) -> str | None:
    match = _UNIT_PREFIX.match(name or "")
    if not match:
        return None
    return "district" if match.group(1).lower() == "kecamatan" else "village"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def sync_regions_with_units(session, apply: bool = False) -> dict[str, Any]:
    """Cocokkan master wilayah stunting dengan sub unit Perangkat Daerah "Kecamatan …"/"Kelurahan …".

    Sumber: tahun anggaran terbaru yang punya sub unit kecamatan. Kelurahan dicocokkan lewat kode
    yang sudah tersimpan, lalu lewat alias; kecamatan lewat kode lalu nama. Nama, kecamatan induk,
    dan kode sub unit mengikuti Perangkat Daerah. Kelurahan yang belum ada di master ditambahkan.
    Wilayah master yang tidak ditemukan di Perangkat Daerah hanya dilaporkan.
    """
    year = session.execute(
        select(Year.id, Year.name)
        .join(OrganizationalUnit, OrganizationalUnit.year_id == Year.id)
        .where(func.lower(OrganizationalUnit.name).like("kecamatan %"))
        .order_by(Year.name.desc())
        .limit(1)
    ).first()
    result: dict[str, Any] = {"year": year.name if year else None, "changes": [], "created": [], "missing": [],
                              "linked": 0, "applied": apply}
    if year is None:
        return result
    units = [
        (code, name, _unit_kind(name))
        for code, name in session.execute(
            select(OrganizationalUnit.code, OrganizationalUnit.name)
            .where(OrganizationalUnit.year_id == year.id)
            .order_by(OrganizationalUnit.code)
        )
        if _unit_kind(name)
    ]
    districts, villages, aliases = load_regions(session)
    by_code = {region.unit_code: region for region in [*districts, *villages] if region.unit_code}
    district_by_name = {normalize_name(region.name): region for region in districts}
    village_by_id = {region.id: region for region in villages}
    district_for_code: dict[str, StuntingRegion] = {}
    matched: set[int] = set()
    order = max([region.sort_order for region in [*districts, *villages]] or [0])

    field_labels = {"unit_code": "kode sub unit", "name": "nama"}

    def change(region, field, old, new):
        if old == new:
            return
        result["changes"].append({"region": region.name, "field": field_labels[field], "old": old, "new": new})
        if apply:
            setattr(region, field, new)

    for code, unit_name, kind in sorted(units, key=lambda item: (item[2] != "district", item[0])):
        official = _UNIT_PREFIX.sub("", unit_name).strip()
        if kind == "district":
            region = by_code.get(code) or district_by_name.get(normalize_name(official))
            if region is None or region.level != "district":
                result["missing"].append({"unit": f"{code} {unit_name}", "reason": "kecamatan belum ada di master"})
                continue
            district_for_code[code] = region
        else:
            region = by_code.get(code) or village_by_id.get(aliases.get(normalize_name(official)))
            parent = district_for_code.get(code.rsplit(".", 1)[0] + ".0000")
            if region is None:
                order += 1
                entry = {"unit": f"{code} {unit_name}", "name": official, "district": parent.name if parent else None}
                result["created"].append(entry)
                if apply:
                    region = StuntingRegion(level="village", code=f"kel-{_slug(official)}-{code.rsplit('.', 1)[-1]}",
                                            name=official, parent_id=parent.id if parent else None,
                                            unit_code=code, sort_order=order)
                    session.add(region)
                    session.flush()
                    session.add(StuntingRegionAlias(region_id=region.id, alias=normalize_name(official)))
                continue
            if parent is not None and region.parent_id != parent.id:
                old_parent = next((item.name for item in districts if item.id == region.parent_id), None)
                result["changes"].append({"region": region.name, "field": "kecamatan", "old": old_parent, "new": parent.name})
                if apply:
                    region.parent_id = parent.id
        matched.add(region.id)
        change(region, "unit_code", region.unit_code, code)
        if region.name != official:
            alias = normalize_name(official)
            change(region, "name", region.name, official)
            if apply and alias not in aliases:
                session.add(StuntingRegionAlias(region_id=region.id, alias=alias))
                aliases[alias] = region.id
    for region in [*districts, *villages]:
        if region.id not in matched:
            result["missing"].append({"unit": region.name, "reason": "tidak ditemukan di Perangkat Daerah"})
    result["linked"] = len(matched)
    if apply:
        session.flush()
    return result


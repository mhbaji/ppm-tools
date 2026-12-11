"""Susun data indikator pembangunan untuk halaman publik, ekspor, dan Dashboard.

Dokumen biasa (RPJPD/RPJMD/RKPD/Renstra/tematik) dibaca dari tabel indikator.
Renja dibaca dari target/capaian kinerja tingkat Program di data Realisasi (D9):
capaian tahunan = periode terakhir yang terisi.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .indicator_rules import (
    ACHIEVEMENT_CATEGORIES,
    achievement_category,
    achievement_percentage,
    latest_period_achievement,
)
from .models import (
    Department,
    DevelopmentIndicator,
    Indicator,
    IndicatorTagging,
    IndicatorTaggingType,
    JobLevel,
    OrganizationalUnit,
    PerformanceResult,
    PerformanceTarget,
    Period,
    Program,
    Unit,
    Year,
)

RENJA_CODE = "RENJA"
RENJA_LEVEL_NAME = "Program"
CATEGORY_CODES = [code for _, code, _ in ACHIEVEMENT_CATEGORIES]
GOOD_CATEGORIES = {"sangat_tinggi", "tinggi"}


def _like_pattern(search: str) -> str:
    """Pola ILIKE dengan karakter khusus di-escape (escape="\\")."""
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def number_json(value) -> int | float | None:
    if value is None:
        return None
    number = Decimal(value)
    return int(number) if number == number.to_integral_value() else float(number)


def latest_names(session: Session, model) -> dict[str, str]:
    """Nama master per kode, diambil dari tahun terbaru."""
    rows = session.execute(
        select(model.code, model.name)
        .join(Year, Year.id == model.year_id)
        .order_by(model.code, Year.name.desc())
    ).all()
    names: dict[str, str] = {}
    for code, name in rows:
        names.setdefault(code, name)
    return names


def _category_json(percentage: Decimal | None):
    category = achievement_category(percentage)
    return {"code": category[0], "label": category[1]} if category else None


def empty_summary() -> dict[str, Any]:
    return {"total": 0, "assessed": 0, "good": 0, "attention": 0, "no_data": 0,
            "categories": dict.fromkeys(CATEGORY_CODES, 0)}


def add_to_summary(summary: dict[str, Any], category: dict | None) -> None:
    summary["total"] += 1
    if category is None:
        summary["no_data"] += 1
        return
    summary["assessed"] += 1
    summary["categories"][category["code"]] += 1
    summary["good" if category["code"] in GOOD_CATEGORIES else "attention"] += 1


# ---------------------------------------------------------------------------
# Pilihan dokumen
# ---------------------------------------------------------------------------


def renja_years(session: Session) -> list[int]:
    return list(session.scalars(
        select(Year.name)
        .join(PerformanceTarget, PerformanceTarget.year_id == Year.id)
        .join(JobLevel, JobLevel.id == PerformanceTarget.job_level_id)
        .where(JobLevel.name == RENJA_LEVEL_NAME)
        .distinct()
        .order_by(Year.name.desc())
    ))


def renja_units(session: Session, year: int) -> list[dict[str, str]]:
    rows = session.execute(
        select(OrganizationalUnit.code, OrganizationalUnit.name)
        .join(PerformanceTarget, PerformanceTarget.organizational_unit_id == OrganizationalUnit.id)
        .join(JobLevel, JobLevel.id == PerformanceTarget.job_level_id)
        .join(Year, Year.id == PerformanceTarget.year_id)
        .where(JobLevel.name == RENJA_LEVEL_NAME, Year.name == year)
        .distinct()
        .order_by(OrganizationalUnit.code)
    ).all()
    return [{"code": code, "name": name} for code, name in rows]


def document_options(session: Session) -> dict[str, Any]:
    counts = dict(session.execute(
        select(IndicatorTagging.tagging_type_id, func.count())
        .group_by(IndicatorTagging.tagging_type_id)
    ).all())
    departments = latest_names(session, Department)
    documents = []
    for item in session.scalars(
        select(IndicatorTaggingType).order_by(
            IndicatorTaggingType.year_start.desc(), IndicatorTaggingType.code
        )
    ):
        documents.append({
            "code": item.code,
            "name": item.name,
            "category": item.category,
            "year_start": item.year_start,
            "year_end": item.year_end,
            "department_code": item.department_code,
            "department_name": departments.get(item.department_code) if item.department_code else None,
            "reference_code": item.reference.code if item.reference else None,
            "description": item.description,
            "indicator_count": counts.get(item.id, 0),
        })
    years = renja_years(session)
    return {
        "documents": documents,
        "renja": {"code": RENJA_CODE, "years": years} if years else None,
    }


# ---------------------------------------------------------------------------
# Dokumen indikator
# ---------------------------------------------------------------------------


def _reference_chain(tagging_type: IndicatorTaggingType) -> list[IndicatorTaggingType]:
    chain, seen, cursor = [], set(), tagging_type
    while cursor is not None and cursor.id not in seen:
        chain.append(cursor)
        seen.add(cursor.id)
        cursor = cursor.reference
    return chain


def _value_json(row) -> dict[str, Any] | None:
    if row is None or (row.value is None and not row.text_value):
        return None
    return {"value": number_json(row.value), "text": row.text_value}


def _year_cell(indicator, targets, achievements, chain, year) -> dict[str, Any]:
    target = None
    for document in chain:
        stored = _value_json(targets.get((document.id, year)))
        if stored is not None:
            target = {**stored, "inherited_from": None if document is chain[0] else document.code}
            break
    achievement_row = achievements.get(year)
    achievement = _value_json(achievement_row)
    if achievement is not None and achievement_row.note:
        achievement["note"] = achievement_row.note
    percentage = achievement_percentage(
        target["value"] if target else None,
        achievement["value"] if achievement else None,
        indicator.polarity,
    )
    return {
        "year": year,
        "target": target,
        "achievement": achievement,
        "percentage": number_json(percentage),
        "category": _category_json(percentage),
    }


def build_document_report(
    session: Session, tagging_type: IndicatorTaggingType, year: int | None, search: str = ""
) -> dict[str, Any]:
    """Baris indikator satu dokumen untuk satu tahun, atau series bila ``year`` None."""
    chain = _reference_chain(tagging_type)
    query = (
        select(DevelopmentIndicator)
        .join(IndicatorTagging)
        .where(IndicatorTagging.tagging_type_id == tagging_type.id)
        .options(
            selectinload(DevelopmentIndicator.unit),
            selectinload(DevelopmentIndicator.taggings).selectinload(IndicatorTagging.tagging_type),
            selectinload(DevelopmentIndicator.targets),
            selectinload(DevelopmentIndicator.achievements),
        )
    )
    if search:
        pattern = _like_pattern(search)
        query = query.where(or_(
            DevelopmentIndicator.code.ilike(pattern, escape="\\"),
            DevelopmentIndicator.name.ilike(pattern, escape="\\"),
        ))
    indicators = session.scalars(query).all()
    departments = latest_names(session, Department)
    programs = latest_names(session, Program)
    years = list(range(tagging_type.year_start, tagging_type.year_end + 1))
    summary = empty_summary()
    rows = []

    def tagging_of(item):
        return next(t for t in item.taggings if t.tagging_type_id == tagging_type.id)

    for item in sorted(indicators, key=lambda i: (tagging_of(i).sort_order, i.code)):
        tagging = tagging_of(item)
        targets = {(t.tagging_type_id, t.year): t for t in item.targets}
        achievements = {a.year: a for a in item.achievements}
        row = {
            "code": item.code,
            "name": item.name,
            "unit": item.unit.name if item.unit else None,
            "level": item.level,
            "polarity": item.polarity,
            "group": tagging.group_label,
            "department_code": item.department_code,
            "department_name": departments.get(item.department_code) if item.department_code else None,
            "program_code": item.program_code,
            "program_name": programs.get(item.program_code) if item.program_code else None,
            "documents": sorted(
                t.tagging_type.code for t in item.taggings if t.tagging_type_id != tagging_type.id
            ),
        }
        if year is not None:
            cell = _year_cell(item, targets, achievements, chain, year)
            row.update({key: cell[key] for key in ("target", "achievement", "percentage", "category")})
            row["previous_achievement"] = _value_json(achievements.get(year - 1))
            add_to_summary(summary, cell["category"])
        else:
            cells = [_year_cell(item, targets, achievements, chain, y) for y in years]
            row["baseline"] = _value_json(achievements.get(tagging_type.year_start - 1))
            row["years"] = cells
            assessed = [cell for cell in cells if cell["category"] is not None]
            latest = assessed[-1] if assessed else None
            row["latest"] = (
                {"year": latest["year"], "percentage": latest["percentage"], "category": latest["category"]}
                if latest else None
            )
            add_to_summary(summary, latest["category"] if latest else None)
        rows.append(row)

    return {
        "document": {
            "code": tagging_type.code,
            "name": tagging_type.name,
            "category": tagging_type.category,
            "year_start": tagging_type.year_start,
            "year_end": tagging_type.year_end,
            "department_code": tagging_type.department_code,
            "department_name": departments.get(tagging_type.department_code)
            if tagging_type.department_code else None,
            "reference_code": chain[1].code if len(chain) > 1 else None,
        },
        "mode": "year" if year is not None else "series",
        "year": year,
        "years": years,
        "rows": rows,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# Renja (dari data Realisasi)
# ---------------------------------------------------------------------------


def build_renja_report(
    session: Session, year: int, unit_code: str | None, search: str = ""
) -> dict[str, Any]:
    """Indikator program Renja satu subunit/PD (``None`` = semua, untuk Dashboard).

    Capaian = periode terakhir yang terisi.
    """
    query = (
        select(PerformanceTarget, Program, Indicator.name, Unit.name, OrganizationalUnit.name)
        .join(JobLevel, JobLevel.id == PerformanceTarget.job_level_id)
        .join(Year, Year.id == PerformanceTarget.year_id)
        .join(OrganizationalUnit, OrganizationalUnit.id == PerformanceTarget.organizational_unit_id)
        .join(Program, Program.id == PerformanceTarget.job_id)
        .join(Indicator, Indicator.id == PerformanceTarget.indicator_id)
        .join(Unit, Unit.id == PerformanceTarget.unit_id)
        .where(JobLevel.name == RENJA_LEVEL_NAME, Year.name == year)
        .order_by(Program.code, Indicator.name)
    )
    if unit_code is not None:
        query = query.where(OrganizationalUnit.code == unit_code)
    if search:
        pattern = _like_pattern(search)
        query = query.where(or_(
            Indicator.name.ilike(pattern, escape="\\"),
            Program.name.ilike(pattern, escape="\\"),
            Program.code.ilike(pattern, escape="\\"),
        ))
    results = session.execute(query).all()
    target_ids = [target.id for target, *_ in results]
    periods = dict(session.execute(select(Period.id, Period.name)).all())
    achievements: dict[int, list[tuple[int, Any]]] = defaultdict(list)
    if target_ids:
        for target_id, period_id, value in session.execute(
            select(
                PerformanceResult.performance_target_id,
                PerformanceResult.period_id,
                PerformanceResult.achievement,
            ).where(PerformanceResult.performance_target_id.in_(target_ids))
        ):
            achievements[target_id].append((period_id, value))

    summary = empty_summary()
    rows = []
    unit_name = None
    for target, program, indicator_name, unit, organizational_unit_name in results:
        unit_name = organizational_unit_name
        latest = latest_period_achievement(achievements.get(target.id, []))
        achievement = (
            {"value": number_json(latest[1]), "text": None,
             "period": f"s.d. triwulan {periods.get(latest[0], latest[0])}"}
            if latest else None
        )
        percentage = achievement_percentage(target.target, latest[1] if latest else None)
        category = _category_json(percentage)
        add_to_summary(summary, category)
        rows.append({
            "code": None,
            "name": indicator_name,
            "unit": unit,
            "level": "program",
            "polarity": "positif",
            "group": f"{program.code} {program.name}",
            "program_code": program.code,
            "program_name": program.name,
            "target": {"value": number_json(target.target), "text": None, "inherited_from": None},
            "achievement": achievement,
            "previous_achievement": None,
            "percentage": number_json(percentage),
            "category": category,
            "documents": [],
        })
    return {
        "document": {
            "code": RENJA_CODE,
            "name": f"Renja {year}" + (f" — {unit_name}" if unit_name else ""),
            "category": "renja",
            "year_start": year,
            "year_end": year,
            "department_code": unit_code,
            "department_name": unit_name,
            "reference_code": None,
        },
        "mode": "year",
        "year": year,
        "years": [year],
        "rows": rows,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# Ringkasan Dashboard
# ---------------------------------------------------------------------------


def dashboard_summary(session: Session, year: int) -> dict[str, Any]:
    """Ringkasan per dokumen yang berlaku pada ``year`` (hanya yang punya indikator) + Renja."""
    tagged_ids = set(session.scalars(select(IndicatorTagging.tagging_type_id).distinct()))
    documents = []
    for tagging_type in session.scalars(
        select(IndicatorTaggingType)
        .where(IndicatorTaggingType.year_start <= year, IndicatorTaggingType.year_end >= year)
        .order_by(IndicatorTaggingType.year_start, IndicatorTaggingType.code)
    ):
        if tagging_type.id not in tagged_ids:
            continue
        report = build_document_report(session, tagging_type, year)
        documents.append({
            "code": tagging_type.code,
            "name": tagging_type.name,
            "category": tagging_type.category,
            "summary": report["summary"],
        })
    order = {code: index for index, code in enumerate(
        ["rpjpd", "rpjmd", "rkpd", "renstra", "tematik"])}
    documents.sort(key=lambda item: order.get(item["category"], len(order)))

    renja = None
    if year in renja_years(session):
        report = build_renja_report(session, year, None)
        renja = {
            "code": RENJA_CODE,
            "name": f"Renja {year}",
            "category": "renja",
            "unit_count": len(renja_units(session, year)),
            "summary": report["summary"],
        }
    return {"year": year, "documents": documents, "renja": renja}


# ---------------------------------------------------------------------------
# Detail satu indikator
# ---------------------------------------------------------------------------


def indicator_detail(session: Session, code: str) -> dict[str, Any] | None:
    item = session.scalar(
        select(DevelopmentIndicator)
        .where(func.lower(DevelopmentIndicator.code) == code.lower())
        .options(
            selectinload(DevelopmentIndicator.unit),
            selectinload(DevelopmentIndicator.taggings).selectinload(IndicatorTagging.tagging_type),
            selectinload(DevelopmentIndicator.targets),
            selectinload(DevelopmentIndicator.achievements),
        )
    )
    if item is None:
        return None
    departments = latest_names(session, Department) if item.department_code else {}
    programs = latest_names(session, Program) if item.program_code else {}
    targets = {(t.tagging_type_id, t.year): t for t in item.targets}
    achievements = {a.year: a for a in item.achievements}
    documents = []
    all_years = {a.year for a in item.achievements}
    for tagging in sorted(item.taggings, key=lambda t: (t.tagging_type.year_start, t.tagging_type.code)):
        document = tagging.tagging_type
        chain = _reference_chain(document)
        years = list(range(document.year_start, document.year_end + 1))
        all_years.update(years)
        documents.append({
            "code": document.code,
            "name": document.name,
            "category": document.category,
            "year_start": document.year_start,
            "year_end": document.year_end,
            "group": tagging.group_label,
            "reference_code": chain[1].code if len(chain) > 1 else None,
            "years": [
                {key: cell[key] for key in ("year", "target", "percentage", "category")}
                for cell in (_year_cell(item, targets, achievements, chain, y) for y in years)
            ],
        })
    return {
        "code": item.code,
        "name": item.name,
        "unit": item.unit.name if item.unit else None,
        "level": item.level,
        "polarity": item.polarity,
        "definition": item.definition,
        "data_source": item.data_source,
        "department_code": item.department_code,
        "department_name": departments.get(item.department_code),
        "program_code": item.program_code,
        "program_name": programs.get(item.program_code),
        "documents": documents,
        "achievements": [
            {"year": year, **(_value_json(achievements.get(year)) or {"value": None, "text": None}),
             "note": achievements[year].note if year in achievements else None}
            for year in sorted(all_years)
        ],
    }

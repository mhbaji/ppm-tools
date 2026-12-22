"""Admin data tematik (Stunting, Kemiskinan): wilayah & alias, impor, file, pengaturan anggaran.

Path tetap berprefiks `/api/admin/stunting` (kontrak lama); modul dipilih lewat parameter
`module` (bawaan `stunting`) pada kelengkapan, file, dan pengaturan anggaran.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime

from flask import jsonify, request
from sqlalchemy import func, select

from ...models import (
    StuntingBudgetTagging,
    StuntingFile,
    StuntingRegion,
    StuntingRegionAlias,
    StuntingReport,
    StuntingValue,
    TaggingType,
    Year,
)
from ...poverty_importing import district_warnings, dtsen_summary, guess_period, parse_dtsen_workbook
from ...poverty_indicators import overview_items as poverty_overview_items
from ...poverty_indicators import setup_indicators as setup_poverty_indicators
from ...stunting_catalog import (
    DEFAULT_MODULE,
    DOCUMENT_CATEGORIES,
    MODULE_SOURCES,
    MODULES,
    QUARTER_NAMES,
    MONTH_NAMES,
    SEMESTER_SOURCES,
    SOURCE_LABELS,
    normalize_name,
    period_label,
)
from ...stunting_files import (
    absolute_path,
    delete_stored_file,
    detect_file_kind,
    max_pdf_bytes,
    send_stored_file,
    store_file,
)
from ...stunting_importing import (
    MAX_REPORTED_ERRORS,
    guess_source,
    match_villages,
    parse_bangda_file,
    parse_nutrition_workbook,
)
from ...stunting_reports import (
    CITY_NAME,
    aggregate,
    budget_notice,
    file_json,
    final_report_ids,
    find_report,
    get_or_create_report,
    load_regions,
    region_json,
    replace_report_values,
    report_json,
    retire_current_files,
    module_tagging_type,
    thematic_document,
)
from ..common import APIError, admin_required, current_admin_id, escape_like, get_session
from . import admin_blueprint


# ---------------------------------------------------------------------------
# Validasi bersama
# ---------------------------------------------------------------------------
def _int(value, label: str) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as error:
        raise APIError(400, f"{label} wajib berupa angka.") from error


def _period_params(values) -> tuple[str, int, int, str]:
    """Validasi jenis sumber, tahun, periode (bulan/semester), dan kecamatan."""
    source = str(values.get("source", "")).strip()
    if source not in SOURCE_LABELS:
        raise APIError(400, "Jenis data tidak valid.")
    year = _int(values.get("year"), "Tahun")
    today = date.today()
    if not 2000 <= year <= today.year:
        raise APIError(400, f"Tahun harus antara 2000 dan {today.year}.")
    period = _int(values.get("period"), "Periode")
    if source == "nutrition_monthly":
        if not 1 <= period <= 12:
            raise APIError(400, "Bulan harus 1–12.")
        if (year, period) > (today.year, today.month):
            raise APIError(400, "Bulan data tidak boleh di masa depan.")
    elif source == "poverty_bnba":
        if not 1 <= period <= 4:
            raise APIError(400, "Triwulan harus 1–4.")
        if (year, period) > (today.year, (today.month - 1) // 3 + 1):
            raise APIError(400, "Triwulan data tidak boleh di masa depan.")
    elif period not in (1, 2):
        raise APIError(400, "Semester harus 1 atau 2.")
    district = str(values.get("district", "") or "").strip()
    if source == "nutrition_monthly" and district:
        raise APIError(400, "Data bulanan berlaku untuk seluruh kota; jangan pilih kecamatan.")
    if source == "poverty_bnba" and district:
        raise APIError(400, "Rekap DTSEN berlaku untuk seluruh kota; jangan pilih kecamatan.")
    return source, year, period, district


def _district_id(session, code: str) -> int | None:
    if not code:
        return None
    region = session.scalar(
        select(StuntingRegion).where(StuntingRegion.code == code, StuntingRegion.level == "district")
    )
    if region is None:
        raise APIError(400, "Kecamatan tidak ditemukan.")
    return region.id


def _upload(field: str = "file"):
    # Batas body khusus endpoint ini (PDF hasil pindai bisa besar); batas global tetap berlaku di tempat lain.
    request.max_content_length = max_pdf_bytes() + 1024 * 1024
    upload = request.files.get(field)
    if upload is None or not upload.filename:
        raise APIError(400, "Pilih file terlebih dahulu.")
    content = upload.read(max_pdf_bytes() + 1)
    if not content:
        raise APIError(400, "File kosong.")
    return upload.filename, content


def _module(values) -> str:
    module = str(values.get("module", "") or DEFAULT_MODULE).strip()
    if module not in MODULES:
        raise APIError(400, "Modul tidak valid.")
    return module


def _modules_json():
    return [{"code": item.code, "name": item.label} for item in MODULES.values()]


def _bool(value) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# Wilayah & alias
# ---------------------------------------------------------------------------
@admin_blueprint.get("/admin/stunting/regions")
@admin_required
def get_stunting_regions():
    with get_session() as session:
        districts, villages, _ = load_regions(session)
        aliases = defaultdict(list)
        for alias_id, region_id, alias in session.execute(
            select(StuntingRegionAlias.id, StuntingRegionAlias.region_id, StuntingRegionAlias.alias)
            .order_by(StuntingRegionAlias.alias)
        ):
            aliases[region_id].append({"id": alias_id, "alias": alias})
        return jsonify(
            {
                "districts": [region_json(item) for item in districts],
                "villages": [region_json(item, aliases.get(item.id, [])) for item in villages],
            }
        )


@admin_blueprint.put("/admin/stunting/regions/<int:region_id>")
@admin_required
def update_stunting_region(region_id: int):
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    if not name or len(name) > 120:
        raise APIError(400, "Nama wilayah wajib diisi (maks. 120 karakter).")
    with get_session() as session, session.begin():
        region = session.get(StuntingRegion, region_id)
        if region is None:
            raise APIError(404, "Wilayah tidak ditemukan.")
        region.name = name
        if region.level == "village":
            health_center = str(payload.get("health_center", "") or "").strip()
            region.health_center = health_center[:120] or None
        alias = normalize_name(name)
        if alias and session.scalar(select(StuntingRegionAlias.id).where(StuntingRegionAlias.alias == alias)) is None:
            if region.level == "village":
                session.add(StuntingRegionAlias(region_id=region.id, alias=alias))
        session.flush()
        return jsonify(region_json(region))


@admin_blueprint.post("/admin/stunting/regions/<int:region_id>/aliases")
@admin_required
def add_stunting_region_alias(region_id: int):
    payload = request.get_json(silent=True) or {}
    alias = normalize_name(payload.get("alias", ""))
    if not alias:
        raise APIError(400, "Alias wajib diisi.")
    with get_session() as session, session.begin():
        region = session.get(StuntingRegion, region_id)
        if region is None or region.level != "village":
            raise APIError(404, "Kelurahan tidak ditemukan.")
        existing = session.scalar(select(StuntingRegionAlias).where(StuntingRegionAlias.alias == alias))
        if existing is not None:
            if existing.region_id == region.id:
                return jsonify({"id": existing.id, "alias": existing.alias}), 200
            owner = session.get(StuntingRegion, existing.region_id)
            raise APIError(409, f"Alias itu sudah dipakai kelurahan {owner.name}.")
        item = StuntingRegionAlias(region_id=region.id, alias=alias)
        session.add(item)
        session.flush()
        return jsonify({"id": item.id, "alias": item.alias}), 201


@admin_blueprint.delete("/admin/stunting/aliases/<int:alias_id>")
@admin_required
def delete_stunting_region_alias(alias_id: int):
    with get_session() as session, session.begin():
        item = session.get(StuntingRegionAlias, alias_id)
        if item is None:
            raise APIError(404, "Alias tidak ditemukan.")
        remaining = session.scalar(
            select(func.count()).select_from(StuntingRegionAlias).where(StuntingRegionAlias.region_id == item.region_id)
        )
        if remaining <= 1:
            raise APIError(409, "Alias terakhir tidak dapat dihapus.")
        session.delete(item)
    return jsonify({"deleted": True, "id": alias_id})


# ---------------------------------------------------------------------------
# Kelengkapan & laporan
# ---------------------------------------------------------------------------
def _files_by_report(session, report_ids):
    files = defaultdict(list)
    if report_ids:
        for item in session.scalars(
            select(StuntingFile)
            .where(StuntingFile.report_id.in_(report_ids))
            .order_by(StuntingFile.uploaded_at.desc(), StuntingFile.id.desc())
        ):
            files[item.report_id].append(item)
    return files


@admin_blueprint.get("/admin/stunting/overview")
@admin_required
def get_stunting_overview():
    year = _int(request.args.get("year", date.today().year), "Tahun")
    module = _module(request.args)
    if module != "stunting":
        return _thematic_overview(module, year)
    with get_session() as session:
        districts, _, _ = load_regions(session)
        reports = session.scalars(select(StuntingReport).where(StuntingReport.year == year)).all()
        files = _files_by_report(session, [report.id for report in reports])
        finals = final_report_ids(session, [report.id for report in reports])
        district_names = {district.id: district.name for district in districts}

        def cell(report):
            if report is None:
                return None
            current = [item for item in files.get(report.id, []) if item.is_current]
            data = report_json(report, report.id in finals, district_names.get(report.scope_region_id))
            data["has_data"] = report.row_count > 0
            data["source_file"] = next((file_json(item, True) for item in current if item.role == "source_data"), None)
            data["pdf_file"] = next((file_json(item, True) for item in current if item.role == "official_pdf"), None)
            return data

        monthly = {report.period: report for report in reports if report.source == "nutrition_monthly"}
        semester = {
            (report.period, report.source, report.scope_region_id): report
            for report in reports
            if report.source in SEMESTER_SOURCES
        }
        years = sorted(
            set(session.scalars(
                select(StuntingReport.year).where(StuntingReport.source.in_(MODULE_SOURCES["stunting"])).distinct()
            )) | {date.today().year},
            reverse=True,
        )
        return jsonify(
            {
                "year": year,
                "years": years,
                "months": [
                    {"month": month, "label": MONTH_NAMES[month - 1], "report": cell(monthly.get(month))}
                    for month in range(1, 13)
                ],
                "semesters": [
                    {
                        "semester": semester_number,
                        "scopes": [
                            {
                                "district": scope.code if scope else "",
                                "name": scope.name if scope else CITY_NAME,
                                "forms": {
                                    source: cell(semester.get((semester_number, source, scope.id if scope else None)))
                                    for source in SEMESTER_SOURCES
                                },
                            }
                            for scope in [None, *districts]
                        ],
                    }
                    for semester_number in (1, 2)
                ],
                "sources": [{"code": code, "name": SOURCE_LABELS[code]} for code in MODULE_SOURCES["stunting"]],
                "districts": [region_json(item) for item in districts],
                "budget": budget_notice(session, year),
                "module": "stunting",
                "modules": _modules_json(),
            }
        )


def _thematic_overview(module: str, year: int):
    """Kelengkapan modul selain stunting: kisi triwulan, dokumen tematik, dan status anggaran."""
    with get_session() as session:
        reports = session.scalars(
            select(StuntingReport).where(
                StuntingReport.year == year,
                StuntingReport.source == "poverty_bnba",
                StuntingReport.period_type == "quarter",
            )
        ).all()
        finals = final_report_ids(session, [report.id for report in reports])
        by_quarter = {report.period: report for report in reports}
        files = _files_by_report(session, [report.id for report in reports])
        districts, villages, _ = load_regions(session)
        report_years = set(
            session.scalars(select(StuntingReport.year).where(StuntingReport.source == "poverty_bnba").distinct())
        )
        file_years = set(
            session.scalars(select(StuntingFile.year).where(StuntingFile.module == module, StuntingFile.year.is_not(None)).distinct())
        )
        years = sorted(report_years | file_years | {date.today().year}, reverse=True)
        quarters = []
        for number in range(1, 5):
            report = by_quarter.get(number)
            data = None
            if report is not None:
                data = report_json(report, report.id in finals)
                data["has_data"] = report.row_count > 0
                data["source_file"] = next(
                    (file_json(item, True) for item in files.get(report.id, [])
                     if item.is_current and item.role == "source_data"),
                    None,
                )
                data["total"] = dtsen_summary(_dtsen_values(session, report.id), villages, districts)["total"]
            quarters.append({"quarter": number, "label": QUARTER_NAMES[number - 1], "report": data})
        return jsonify(
            {
                "year": year,
                "years": years,
                "module": module,
                "modules": _modules_json(),
                "quarters": quarters,
                "quarterly_ready": True,
                "sources": [{"code": code, "name": SOURCE_LABELS[code]} for code in MODULE_SOURCES[module]],
                "thematic": thematic_document(session, module),
                "annual": poverty_overview_items(session, year),
                "budget": budget_notice(session, year, module),
            }
        )


def _dtsen_values(session, report_id: int) -> dict[int, dict[str, float]]:
    values: dict[int, dict[str, float]] = defaultdict(dict)
    for region_id, code, value in session.execute(
        select(StuntingValue.region_id, StuntingValue.metric_code, StuntingValue.value)
        .where(StuntingValue.report_id == report_id)
    ):
        values[region_id][code] = float(value)
    return dict(values)


@admin_blueprint.get("/admin/stunting/reports/<int:report_id>/dtsen")
@admin_required
def get_dtsen_report(report_id: int):
    """Angka rekap DTSEN satu triwulan per kecamatan dan kelurahan."""
    with get_session() as session:
        report = session.get(StuntingReport, report_id)
        if report is None or report.source != "poverty_bnba":
            raise APIError(404, "Laporan tidak ditemukan.")
        districts, villages, _ = load_regions(session)
        return jsonify(
            {
                "period_label": period_label(report.period_type, report.period, report.year),
                **dtsen_summary(_dtsen_values(session, report.id), villages, districts),
            }
        )


@admin_blueprint.post("/admin/stunting/poverty-indicators")
@admin_required
def setup_poverty_indicator_set():
    """Siapkan dokumen tematik Kemiskinan dan 8 indikator standar (KMS-01..08). Idempotent."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        raise APIError(400, "Data harus berupa objek JSON.")
    year_start = _int(payload.get("year_start", 2025), "Tahun mulai")
    year_end = _int(payload.get("year_end", 2029), "Tahun akhir")
    if not 2000 <= year_start <= year_end <= 2100:
        raise APIError(400, "Rentang tahun dokumen tidak valid.")
    with get_session() as session, session.begin():
        result = setup_poverty_indicators(session, year_start, year_end)
    return jsonify(result), 201 if result["created"] or result["document_created"] else 200


@admin_blueprint.delete("/admin/stunting/reports/<int:report_id>")
@admin_required
def delete_stunting_report(report_id: int):
    """Hapus laporan beserta angka dan semua file-nya (termasuk riwayat)."""
    with get_session() as session:
        with session.begin():
            report = session.get(StuntingReport, report_id)
            if report is None:
                raise APIError(404, "Laporan tidak ditemukan.")
            items = list(report.files)
            for item in items:
                session.delete(item)
            session.delete(report)
        for item in items:
            delete_stored_file(item)
    return jsonify({"deleted": True, "id": report_id, "files_deleted": len(items)})


@admin_blueprint.post("/admin/stunting/reports/<int:report_id>/clear-values")
@admin_required
def clear_stunting_report_values(report_id: int):
    """Kosongkan angka laporan tanpa menghapus file (mis. angka salah, PDF tetap)."""
    with get_session() as session, session.begin():
        report = session.get(StuntingReport, report_id)
        if report is None:
            raise APIError(404, "Laporan tidak ditemukan.")
        replace_report_values(session, report, {})
    return jsonify({"cleared": True, "id": report_id})


# ---------------------------------------------------------------------------
# Impor angka (Excel bulanan / form Bangda)
# ---------------------------------------------------------------------------
@admin_blueprint.post("/admin/stunting/detect")
@admin_required
def detect_stunting_file():
    """Kenali file unggahan untuk mengisi form otomatis: PDF, atau jenis data + periode dari judul.

    Tidak menyimpan apa pun. Respons: ``{"kind": "pdf"}`` atau
    ``{"kind": "data", "source", "source_label", "year"?, "month"?, "title"?}``; file tak dikenal → 400.
    """
    filename, content = _upload()
    try:
        if _module(request.form) == "poverty":
            detect_file_kind(content, filename, {"xlsx"})
            parse_dtsen_workbook(content)
            return jsonify(
                {
                    "kind": "data", "source": "poverty_bnba", "source_label": SOURCE_LABELS["poverty_bnba"],
                    **guess_period(filename),
                }
            )
        kind = detect_file_kind(content, filename, {"pdf", "xlsx", "mhtml", "html"})
        if kind == "pdf":
            return jsonify({"kind": "pdf"})
        guess = guess_source(content, filename)
    except ValueError as error:
        raise APIError(400, str(error)) from error
    return jsonify({"kind": "data", "source_label": SOURCE_LABELS[guess["source"]], **guess})


@admin_blueprint.post("/admin/stunting/import")
@admin_required
def import_stunting_file():
    """Periksa (``dry_run=1``, bawaan) atau terapkan impor satu file; satu galat membatalkan semuanya."""
    filename, content = _upload()
    source, year, period, district_code = _period_params(request.form)
    module = _module(request.form)
    if source not in MODULE_SOURCES[module]:
        raise APIError(400, "Jenis data tidak sesuai dengan modul yang dipilih.")
    period_type = {"nutrition_monthly": "month", "poverty_bnba": "quarter"}.get(source, "semester")
    dry_run = request.form.get("dry_run", "1") != "0"
    allowed = {"xlsx"} if source in {"nutrition_monthly", "poverty_bnba"} else {"xlsx", "mhtml", "html"}
    try:
        kind = detect_file_kind(content, filename, allowed)
        if source == "nutrition_monthly":
            table = parse_nutrition_workbook(content)
        elif source == "poverty_bnba":
            table = parse_dtsen_workbook(content)
        else:
            table = parse_bangda_file(content, filename, source)
    except ValueError as error:
        raise APIError(400, str(error)) from error

    with get_session() as session:
        try:
            district_id = _district_id(session, district_code)
            districts, villages, aliases = load_regions(session)
            matched = match_villages(table, villages, aliases, district_id)
            if source == "poverty_bnba":
                district_warnings(table, villages, districts, aliases)
            if source == "nutrition_monthly":
                if table.month and (table.month, table.year) != (period, year):
                    table.warnings.insert(
                        0,
                        f"Judul file menyebut {MONTH_NAMES[table.month - 1]} {table.year}, "
                        f"sedangkan yang dipilih {MONTH_NAMES[period - 1]} {year}. Pastikan bulannya benar.",
                    )
            existing = find_report(session, source, year, period, district_id)
            district_map = {item.id: item for item in districts}
            preview = None
            if source == "nutrition_monthly" and matched:
                city = aggregate(matched, villages, district_map, "city")
                preview = {
                    "total": city[0] if city else None,
                    "districts": aggregate(matched, villages, district_map, "district"),
                }
            elif source == "poverty_bnba" and matched:
                preview = dtsen_summary(matched, villages, districts)
            report = {
                "dry_run": dry_run,
                "source": source,
                "period_label": period_label(period_type, period, year),
                "scope_label": district_map[district_id].name if district_id else CITY_NAME,
                "summary": {
                    "rows": len(table.rows),
                    "villages": len(matched),
                    "values": sum(len(values) for values in matched.values()),
                    "replaces_existing": bool(existing and existing.row_count),
                    "title": table.title,
                    "pulled_at": table.pulled_at.isoformat(sep=" ", timespec="minutes") if table.pulled_at else None,
                },
                "preview": preview,
                "warnings": table.warnings[:MAX_REPORTED_ERRORS],
                "errors": table.errors[:MAX_REPORTED_ERRORS],
                "error_count": len(table.errors),
                "unknown_names": table.unknown_names[:MAX_REPORTED_ERRORS],
            }
            if table.errors or not matched:
                if not table.errors:
                    report["errors"] = ["Tidak ada kelurahan yang cocok dengan master wilayah."]
                    report["error_count"] = 1
                report["error"] = (
                    f"Ada {report['error_count']} galat; tidak ada data yang diubah. "
                    "Perbaiki lalu unggah lagi."
                )
                return jsonify(report), 400
            if dry_run:
                return jsonify(report)
            try:
                target = get_or_create_report(session, source, year, period, district_id)
            except ValueError as error:
                raise APIError(409, str(error)) from error
            target.source_title = table.title
            target.data_pulled_at = table.pulled_at
            if source == "poverty_bnba":
                data_date = guess_period(filename).get("data_date")
                target.data_pulled_at = datetime.fromisoformat(data_date) if data_date else None
                # Excel yang bernama .xls disimpan dengan ekstensi aslinya agar terbuka tanpa peringatan.
                filename = re.sub(r"\.xls$", ".xlsx", filename, flags=re.IGNORECASE)
            replace_report_values(session, target, matched)
            retire_current_files(session, target.id, "source_data")
            stored = store_file(
                session,
                content,
                filename,
                kind,
                role="source_data",
                module=module,
                title=f"{SOURCE_LABELS[source]} {report['period_label']} – {report['scope_label']}",
                year=year,
                report_id=target.id,
                # Excel bulanan dan rekap DTSEN privat (bisa dibuka lewat daftar file);
                # file semesteran ikut tampil di Data Dukung.
                is_public=period_type == "semester",
                uploaded_by=current_admin_id(),
            )
            report["report_id"] = target.id
            report["file"] = file_json(stored, True)
            session.commit()
        except OSError as error:
            session.rollback()
            raise APIError(500, str(error)) from error
        except Exception:
            session.rollback()
            raise
    return jsonify(report)


# ---------------------------------------------------------------------------
# File: PDF resmi & dokumen dukung
# ---------------------------------------------------------------------------
@admin_blueprint.post("/admin/stunting/files")
@admin_required
def upload_stunting_file():
    filename, content = _upload()
    role = request.form.get("role", "")
    if role not in {"official_pdf", "document"}:
        raise APIError(400, "Jenis unggahan tidak valid.")
    module = _module(request.form)
    if role == "official_pdf" and module != "stunting":
        raise APIError(400, "PDF resmi periode untuk modul ini belum tersedia; unggah sebagai dokumen.")
    with get_session() as session:
        try:
            if role == "official_pdf":
                source, year, period, district_code = _period_params(request.form)
                if source not in MODULE_SOURCES["stunting"]:
                    raise APIError(400, "Jenis data tidak valid.")
                try:
                    kind = detect_file_kind(content, filename, {"pdf"})
                except ValueError as error:
                    raise APIError(400, str(error)) from error
                district_id = _district_id(session, district_code)
                try:
                    report = get_or_create_report(session, source, year, period, district_id)
                except ValueError as error:
                    raise APIError(409, str(error)) from error
                scope = session.get(StuntingRegion, district_id).name if district_id else CITY_NAME
                retire_current_files(session, report.id, "official_pdf")
                item = store_file(
                    session, content, filename, kind,
                    role="official_pdf",
                    title=f"{SOURCE_LABELS[source]} {period_label(report.period_type, period, year)} – {scope}",
                    year=year,
                    report_id=report.id,
                    is_public=True,
                    uploaded_by=current_admin_id(),
                )
            else:
                title = str(request.form.get("title", "")).strip()
                if not title or len(title) > 200:
                    raise APIError(400, "Judul dokumen wajib diisi (maks. 200 karakter).")
                category = request.form.get("category", "lainnya")
                if category not in DOCUMENT_CATEGORIES:
                    raise APIError(400, "Kategori dokumen tidak valid.")
                year_text = str(request.form.get("year", "") or "").strip()
                year = _int(year_text, "Tahun") if year_text else None
                if year is not None and not 2000 <= year <= 2100:
                    raise APIError(400, "Tahun tidak valid.")
                try:
                    kind = detect_file_kind(content, filename, {"pdf", "xlsx", "docx"})
                except ValueError as error:
                    raise APIError(400, str(error)) from error
                item = store_file(
                    session, content, filename, kind,
                    role="document",
                    module=module,
                    title=title,
                    category=category,
                    year=year,
                    is_public=_bool(request.form.get("is_public", "1")),
                    uploaded_by=current_admin_id(),
                )
            data = file_json(item, True)
            session.commit()
        except OSError as error:
            session.rollback()
            raise APIError(500, str(error)) from error
        except Exception:
            session.rollback()
            raise
    return jsonify(data), 201


@admin_blueprint.get("/admin/stunting/files")
@admin_required
def list_stunting_files():
    role = request.args.get("role", "")
    search = request.args.get("q", "").strip()
    limit = _int(request.args.get("limit", "25"), "Limit")
    offset = _int(request.args.get("offset", "0"), "Offset")
    if limit not in {10, 25, 50, 100} or offset < 0:
        raise APIError(400, "Limit harus 10, 25, 50, atau 100.")
    filters = [StuntingFile.module == _module(request.args)]
    if role:
        # Satu jenis atau beberapa dipisah koma (mis. "source_data,official_pdf" untuk arsip laporan).
        roles = {item.strip() for item in role.split(",") if item.strip()}
        if not roles or not roles <= {"source_data", "official_pdf", "document"}:
            raise APIError(400, "Jenis file tidak valid.")
        filters.append(StuntingFile.role.in_(sorted(roles)))
    if request.args.get("year"):
        filters.append(StuntingFile.year == _int(request.args["year"], "Tahun"))
    if request.args.get("current") == "1":
        filters.append(StuntingFile.is_current.is_(True))
    if search:
        pattern = f"%{escape_like(search)}%"
        filters.append(
            StuntingFile.title.ilike(pattern, escape="\\") | StuntingFile.original_filename.ilike(pattern, escape="\\")
        )
    with get_session() as session:
        total = session.scalar(select(func.count()).select_from(StuntingFile).where(*filters)) or 0
        items = session.scalars(
            select(StuntingFile)
            .where(*filters)
            .order_by(StuntingFile.uploaded_at.desc(), StuntingFile.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        data = []
        for item in items:
            row = file_json(item, True)
            try:
                row["missing"] = not absolute_path(item).is_file()
            except ValueError:
                row["missing"] = True
            data.append(row)
    return jsonify({"total": total, "limit": limit, "offset": offset, "items": data})


@admin_blueprint.patch("/admin/stunting/files/<int:file_id>")
@admin_required
def update_stunting_file(file_id: int):
    payload = request.get_json(silent=True) or {}
    with get_session() as session, session.begin():
        item = session.get(StuntingFile, file_id)
        if item is None:
            raise APIError(404, "File tidak ditemukan.")
        if "title" in payload:
            title = str(payload["title"] or "").strip()
            if not title or len(title) > 200:
                raise APIError(400, "Judul wajib diisi (maks. 200 karakter).")
            item.title = title
        if "category" in payload and item.role == "document":
            if payload["category"] not in DOCUMENT_CATEGORIES:
                raise APIError(400, "Kategori dokumen tidak valid.")
            item.category = payload["category"]
        if "is_public" in payload:
            if bool(payload["is_public"]) and not item.is_current:
                raise APIError(409, "Versi lama tidak dapat dipublikasikan; unggah ulang bila perlu.")
            item.is_public = bool(payload["is_public"])
        session.flush()
        return jsonify(file_json(item, True))


@admin_blueprint.delete("/admin/stunting/files/<int:file_id>")
@admin_required
def delete_stunting_file(file_id: int):
    with get_session() as session:
        with session.begin():
            item = session.get(StuntingFile, file_id)
            if item is None:
                raise APIError(404, "File tidak ditemukan.")
            session.delete(item)
        delete_stored_file(item)
    return jsonify({"deleted": True, "id": file_id})


@admin_blueprint.get("/admin/stunting/files/<int:file_id>/download")
@admin_required
def download_stunting_file_admin(file_id: int):
    with get_session() as session:
        item = session.get(StuntingFile, file_id)
        if item is None:
            raise APIError(404, "File tidak ditemukan.")
        return _send(item)


def _send(item: StuntingFile):
    response = send_stored_file(item)
    if response is None:
        raise APIError(404, "File tidak ditemukan di storage.")
    return response


# ---------------------------------------------------------------------------
# Pengaturan tagging anggaran stunting per tahun
# ---------------------------------------------------------------------------
@admin_blueprint.get("/admin/stunting/budget-tagging")
@admin_required
def get_stunting_budget_tagging():
    module = _module(request.args)
    with get_session() as session:
        years = []
        for year_name, year_id in session.execute(select(Year.name, Year.id).order_by(Year.name.desc())):
            types = session.execute(
                select(TaggingType.id, TaggingType.name).where(TaggingType.year_id == year_id).order_by(TaggingType.name)
            ).all()
            configured = session.scalar(
                select(StuntingBudgetTagging).where(
                    StuntingBudgetTagging.year == year_name, StuntingBudgetTagging.module == module
                )
            )
            effective = module_tagging_type(session, year_name, module)
            years.append(
                {
                    "year": year_name,
                    "tagging_types": [{"id": item.id, "name": item.name} for item in types],
                    "selected_id": configured.tagging_type_id if configured else None,
                    "effective": {"id": effective.id, "name": effective.name} if effective else None,
                }
            )
    return jsonify({"module": module, "keyword": MODULES[module].keyword, "years": years})


@admin_blueprint.put("/admin/stunting/budget-tagging")
@admin_required
def set_stunting_budget_tagging():
    payload = request.get_json(silent=True) or {}
    year = _int(payload.get("year"), "Tahun")
    tagging_type_id = payload.get("tagging_type_id")
    module = _module(payload)
    with get_session() as session, session.begin():
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        if year_id is None:
            raise APIError(404, "Tahun tidak tersedia.")
        current = session.scalar(
            select(StuntingBudgetTagging).where(StuntingBudgetTagging.year == year, StuntingBudgetTagging.module == module)
        )
        if tagging_type_id in (None, ""):
            if current is not None:
                session.delete(current)
            return jsonify({"module": module, "year": year, "selected_id": None})
        tagging = session.get(TaggingType, _int(tagging_type_id, "Jenis tagging"))
        if tagging is None or tagging.year_id != year_id:
            raise APIError(400, "Jenis tagging tidak ada pada tahun itu.")
        if current is None:
            session.add(StuntingBudgetTagging(module=module, year=year, tagging_type_id=tagging.id))
        else:
            current.tagging_type_id = tagging.id
    return jsonify({"module": module, "year": year, "selected_id": tagging.id})

"""API publik modul Stunting: dashboard, statistik bulanan/semesteran/tahunan, anggaran, data dukung."""

from __future__ import annotations

from io import BytesIO

from flask import jsonify, request, send_file
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select

from ...models import StuntingFile, StuntingReport
from ...stunting_files import send_stored_file
from ...stunting_catalog import (
    DOCUMENT_CATEGORIES,
    MONTH_NAMES,
    NUTRITION_DERIVED,
    SEMESTER_SOURCES,
    SOURCE_LABELS,
)
from ...stunting_reports import (
    MONTHLY_LEVELS,
    annual_recap,
    budget_report,
    budget_series,
    budget_years,
    dashboard_summary,
    file_json,
    load_regions,
    monthly_options,
    monthly_report,
    monthly_trend,
    region_json,
    semester_options,
    semester_report,
    thematic_document,
)
from ..common import (
    APIError,
    RateLimit,
    client_ip,
    escape_like,
    get_session,
    rate_limit_hit,
    rate_limit_retry_after,
    rate_limit_subject,
    too_many_requests,
)
from ..excel_helpers import excel_safe, format_export_sheet
from . import public_blueprint

XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOWNLOAD_LIMIT = RateLimit("stunting_download", 60, 3600)
FILE_GROUPS = {
    "monthly": "PDF status gizi bulanan",
    "semester": "Data semesteran (Bangda)",
    "document": "Dokumen pendukung",
}


def _int_arg(name: str, label: str, required: bool = True) -> int | None:
    value = request.args.get(name, "").strip()
    if not value:
        if required:
            raise APIError(400, f"Parameter {label} wajib diisi.")
        return None
    if not value.isdecimal():
        raise APIError(400, f"Parameter {label} tidak valid.")
    return int(value)


def _excel(sheet_title: str, header: list[str], rows: list[list], filename: str, note: str = ""):
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_title[:31]
    worksheet.append(header)
    for cell in worksheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        worksheet.append([excel_safe(value) for value in row])
    format_export_sheet(worksheet, "B2")
    if note:
        worksheet.append([])
        worksheet.append([excel_safe(note)])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name=filename, mimetype=XLSX_MIMETYPE)


@public_blueprint.get("/stunting/options")
def get_stunting_options():
    with get_session() as session:
        districts, _, _ = load_regions(session)
        return jsonify(
            {
                "monthly": monthly_options(session),
                "semester": semester_options(session),
                "budget_years": budget_years(session),
                "thematic": thematic_document(session),
                "districts": [region_json(item) for item in districts],
                "levels": [
                    {"code": "district", "name": "Kecamatan"},
                    {"code": "health_center", "name": "Puskesmas"},
                    {"code": "village", "name": "Kelurahan"},
                ],
            }
        )


@public_blueprint.get("/stunting/summary")
def get_stunting_summary():
    with get_session() as session:
        return jsonify(dashboard_summary(session))


@public_blueprint.get("/stunting/monthly")
def get_stunting_monthly():
    year = _int_arg("year", "year")
    month = _int_arg("month", "month")
    if not 1 <= month <= 12:
        raise APIError(400, "Parameter month harus 1–12.")
    level = request.args.get("level", "village")
    if level not in MONTHLY_LEVELS:
        raise APIError(400, "Parameter level tidak valid.")
    with get_session() as session:
        data = monthly_report(session, year, month, level)
    if data is None:
        raise APIError(404, f"Data {MONTH_NAMES[month - 1]} {year} belum tersedia.")
    if request.args.get("format") == "excel":
        derived = [(code, label) for code, label, _n, _d in NUTRITION_DERIVED]
        metrics = data["metrics"]
        header = [data["level_label"]]
        if level == "village":
            header.append("Kecamatan")
        header += [
            f"{metric['group'] + ' ' if metric['group'] else ''}{metric['name']}" for metric in metrics
        ]
        for _code, label in derived:
            header += [f"{label} (jumlah)", f"{label} (%)"]
        rows = []
        for row in [*data["rows"], {**data["total"], "name": "Total Kota Tegal", "parent": ""}]:
            line = [row["name"]]
            if level == "village":
                line.append(row["parent"] or "")
            line += [row["counts"].get(metric["code"]) for metric in metrics]
            for code, _label in derived:
                line += [row["derived"][code]["count"], row["derived"][code]["percent"]]
            rows.append(line)
        note = "Sumber: e-PPGBM, Dinas Kesehatan Kota Tegal. Persen dihitung terhadap baduta yang diukur (D)."
        return _excel(
            f"Gizi {MONTH_NAMES[month - 1]} {year}", header, rows,
            f"status-gizi-baduta-{year}-{month:02d}-{level}.xlsx", note,
        )
    return jsonify(data)


@public_blueprint.get("/stunting/monthly-trend")
def get_stunting_monthly_trend():
    year = _int_arg("year", "year", required=False)
    region = request.args.get("region", "").strip() or None
    with get_session() as session:
        try:
            points = monthly_trend(session, 12, year, region)
        except ValueError as error:
            raise APIError(400, str(error)) from error
    return jsonify({"year": year, "region": region, "points": points})


@public_blueprint.get("/stunting/semester")
def get_stunting_semester():
    year = _int_arg("year", "year")
    semester = _int_arg("semester", "semester")
    if semester not in (1, 2):
        raise APIError(400, "Parameter semester harus 1 atau 2.")
    source = request.args.get("source", "bangda_services")
    if source not in SEMESTER_SOURCES:
        raise APIError(400, "Parameter source tidak valid.")
    district = request.args.get("district", "").strip() or None
    with get_session() as session:
        try:
            data = semester_report(session, year, semester, source, district)
        except ValueError as error:
            raise APIError(400, str(error)) from error
        other = semester_report(session, year, 3 - semester, source, district)
    data["other_semester_totals"] = other["totals"]
    if request.args.get("format") == "excel":
        metrics = data["metrics"]
        header = ["Kelurahan", "Kecamatan"] + [
            f"{metric['number'] + '. ' if metric['number'] else ''}{metric['name']}" for metric in metrics
        ]
        rows = [
            [row["name"], row["district"] or ""] + [row["values"].get(metric["code"]) for metric in metrics]
            for row in data["rows"]
        ]
        if data["totals"]:
            rows.append(["Total", ""] + [data["totals"].get(metric["code"]) for metric in metrics])
        return _excel(
            f"{SOURCE_LABELS[source][:20]} S{semester}", header, rows,
            f"{source}-{year}-semester{semester}{'-' + district if district else ''}.xlsx",
            "Sumber: e-Monev Aksi Konvergensi Stunting, Ditjen Bina Bangda Kemendagri.",
        )
    return jsonify(data)


@public_blueprint.get("/stunting/annual")
def get_stunting_annual():
    with get_session() as session:
        return jsonify({"recap": annual_recap(session), "thematic": thematic_document(session)})


@public_blueprint.get("/stunting/budget")
def get_stunting_budget():
    with get_session() as session:
        years = budget_years(session)
        series = budget_series(session)
        default_year = series[-1]["year"] if series else (years[0] if years else None)
        year = _int_arg("year", "year", required=False) or default_year
        if year is None:
            return jsonify({"year": None, "stages": [], "tagging": None, "rows": [], "series": []})
        try:
            data = budget_report(session, year, _int_arg("stage_id", "stage_id", required=False))
        except LookupError as error:
            raise APIError(404, str(error)) from error
        data["series"] = series
        data["years"] = years
    if request.args.get("format") == "excel":
        header = ["Perangkat Daerah", "Sub Unit", "Kode Program", "Program", "Kode Sub Kegiatan", "Sub Kegiatan", "Pagu (Rp)"]
        rows = [
            [row["department"], row["unit"], row["program_code"], row["program"],
             row["subactivity_code"], row["subactivity"], row["budget"]]
            for row in data["rows"]
        ]
        rows.append(["Total", "", "", "", "", "", data["total"]])
        stage = next((item["name"] for item in data["stages"] if item["id"] == data["stage_id"]), "")
        return _excel(
            f"Anggaran Stunting {year}", header, rows, f"anggaran-stunting-{year}.xlsx",
            f"Tahapan: {stage}. Sumber: tagging sub kegiatan '{(data['tagging'] or {}).get('name', '-')}'.",
        )
    return jsonify(data)


@public_blueprint.get("/stunting/files")
def get_stunting_files():
    group = request.args.get("group", "")
    if group and group not in FILE_GROUPS:
        raise APIError(400, "Parameter group tidak valid.")
    year = _int_arg("year", "year", required=False)
    search = request.args.get("q", "").strip()
    with get_session() as session:
        statement = (
            select(StuntingFile, StuntingReport.source)
            .outerjoin(StuntingReport, StuntingReport.id == StuntingFile.report_id)
            .where(StuntingFile.is_public.is_(True), StuntingFile.is_current.is_(True), StuntingFile.module == "stunting")
        )
        if year:
            statement = statement.where(StuntingFile.year == year)
        if search:
            pattern = f"%{escape_like(search)}%"
            statement = statement.where(StuntingFile.title.ilike(pattern, escape="\\"))
        groups = {key: [] for key in FILE_GROUPS}
        for item, source in session.execute(
            statement.order_by(StuntingFile.year.desc(), StuntingFile.uploaded_at.desc(), StuntingFile.id.desc())
        ):
            key = "document" if item.role == "document" else "monthly" if source == "nutrition_monthly" else "semester"
            if group and key != group:
                continue
            data = file_json(item)
            data["group"] = key
            groups[key].append(data)
        years = sorted(
            {
                value
                for value in session.scalars(
                    select(StuntingFile.year).where(
                        StuntingFile.is_public.is_(True), StuntingFile.is_current.is_(True), StuntingFile.module == "stunting"
                    )
                )
                if value
            },
            reverse=True,
        )
    return jsonify(
        {
            "groups": [
                {"code": key, "name": name, "items": groups[key]}
                for key, name in FILE_GROUPS.items()
                if not group or key == group
            ],
            "years": years,
            "categories": DOCUMENT_CATEGORIES,
            "total": sum(len(items) for items in groups.values()),
        }
    )


@public_blueprint.get("/stunting/files/<int:file_id>/download")
def download_stunting_file(file_id: int):
    subject = rate_limit_subject(client_ip())
    retry_after = rate_limit_retry_after(DOWNLOAD_LIMIT, subject)
    if retry_after is not None:
        return too_many_requests("Terlalu banyak unduhan. Coba lagi nanti.", retry_after)
    with get_session() as session:
        item = session.get(StuntingFile, file_id)
        if item is None or not item.is_public or not item.is_current or item.module != "stunting":
            raise APIError(404, "File tidak ditemukan.")
        response = send_stored_file(item)
    if response is None:
        raise APIError(404, "File tidak ditemukan.")
    rate_limit_hit(DOWNLOAD_LIMIT, subject)
    return response

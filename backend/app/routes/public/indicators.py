"""API publik indikator pembangunan (halaman /indikator)."""

from io import BytesIO
import re

from flask import jsonify, request, send_file
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func, select

from ...indicator_reports import (
    RENJA_CODE,
    build_document_report,
    build_renja_report,
    dashboard_summary,
    document_options,
    indicator_detail,
    renja_units,
)
from ...models import IndicatorTaggingType
from ..common import APIError, get_session
from ..excel_helpers import excel_safe
from . import public_blueprint

LEVEL_LABELS = {"daerah": "Daerah", "perangkat_daerah": "Perangkat daerah", "program": "Program"}
XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_SEARCH_LENGTH = 200


def _year_param(name: str = "tahun", required: bool = True):
    value = request.args.get(name, "").strip()
    if not value:
        if required:
            raise APIError(400, "Tahun wajib dipilih.")
        return None
    if not value.isdecimal() or not 1900 <= int(value) <= 2200:
        raise APIError(400, "Tahun tidak valid.")
    return int(value)


@public_blueprint.get("/indikator/options")
def get_public_indicator_options():
    """Daftar dokumen (jenis tagging) dan tahun Renja yang tersedia."""
    with get_session() as database_session:
        return jsonify(document_options(database_session))


@public_blueprint.get("/indikator/renja-units")
def get_public_renja_units():
    """Subunit/PD yang punya target kinerja tingkat Program pada tahun tersebut."""
    year = _year_param()
    with get_session() as database_session:
        return jsonify({"year": year, "units": renja_units(database_session, year)})


@public_blueprint.get("/indikator/summary")
def get_public_indicator_summary():
    """Ringkasan capaian per dokumen untuk satu tahun (panel Dashboard)."""
    year = _year_param()
    with get_session() as database_session:
        return jsonify(dashboard_summary(database_session, year))


@public_blueprint.get("/indikator/detail/<path:code>")
def get_public_indicator_detail(code: str):
    """Detail satu indikator: definisi, target per dokumen, dan capaian per tahun."""
    with get_session() as database_session:
        detail = indicator_detail(database_session, code)
    if detail is None:
        raise APIError(404, "Indikator tidak ditemukan.")
    return jsonify(detail)


@public_blueprint.get("/indikator")
def get_public_indicators():
    """Indikator satu dokumen untuk satu tahun (``tahun``) atau series (``tahun=all``)."""
    code = request.args.get("tagging", "").strip()
    if not code:
        raise APIError(400, "Dokumen wajib dipilih.")
    search = request.args.get("q", "").strip()[:MAX_SEARCH_LENGTH]
    export_format = request.args.get("format", "")
    if export_format not in {"", "excel"}:
        raise APIError(400, "Format unduhan tidak valid.")
    year_value = request.args.get("tahun", "").strip()

    with get_session() as database_session:
        if code.upper() == RENJA_CODE:
            year = _year_param()
            unit_code = request.args.get("unit", "").strip()
            if not unit_code:
                raise APIError(400, "Pilih perangkat daerah/sub unit untuk Renja.")
            report = build_renja_report(database_session, year, unit_code, search)
        else:
            tagging_type = database_session.scalar(
                select(IndicatorTaggingType).where(
                    func.lower(IndicatorTaggingType.code) == code.lower()
                )
            )
            if tagging_type is None:
                raise APIError(404, "Dokumen tidak ditemukan.")
            if year_value == "all":
                year = None
            else:
                year = _year_param()
                if not tagging_type.year_start <= year <= tagging_type.year_end:
                    raise APIError(
                        400,
                        f"Tahun {year} di luar masa berlaku {tagging_type.code} "
                        f"({tagging_type.year_start}–{tagging_type.year_end}).",
                    )
            report = build_document_report(database_session, tagging_type, year, search)

    if export_format == "excel":
        return _excel_response(report)
    return jsonify(report)


# ---------------------------------------------------------------------------
# Ekspor Excel
# ---------------------------------------------------------------------------


def _cell_value(cell):
    if not cell:
        return None
    return cell["value"] if cell.get("value") is not None else excel_safe(cell.get("text"))


def _excel_response(report):
    document = report["document"]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Indikator"
    title = f"{document['code']} — {document['name']}"
    subtitle = (
        f"Tahun {report['year']}" if report["mode"] == "year"
        else f"Series {document['year_start']}–{document['year_end']}"
    )
    sheet.append([excel_safe(title)])
    sheet.append([subtitle + (f" · {document['department_name']}" if document.get("department_name") else "")])
    sheet.append([])
    sheet["A1"].font = Font(bold=True, size=13)

    if report["mode"] == "year":
        headers = ["Kelompok", "Kode", "Indikator", "Satuan", "Tingkat", "Polaritas",
                   "Target", "Target mengacu", "Capaian", "Keterangan capaian", "% Capaian",
                   "Kategori", f"Capaian {report['year'] - 1}", "Dokumen lain"]
        sheet.append(headers)
        for row in report["rows"]:
            target = row["target"] or {}
            achievement = row["achievement"] or {}
            sheet.append([
                excel_safe(row["group"]), excel_safe(row["code"]), excel_safe(row["name"]),
                excel_safe(row["unit"]), LEVEL_LABELS.get(row["level"], row["level"]), row["polarity"],
                _cell_value(row["target"]), target.get("inherited_from"),
                _cell_value(row["achievement"]),
                excel_safe(achievement.get("period") or achievement.get("note")),
                row["percentage"], row["category"]["label"] if row["category"] else None,
                _cell_value(row["previous_achievement"]), ", ".join(row["documents"]) or None,
            ])
    else:
        headers = ["Kelompok", "Kode", "Indikator", "Satuan", "Polaritas",
                   f"Baseline {document['year_start'] - 1}"]
        for year in report["years"]:
            headers += [f"Target {year}", f"Capaian {year}", f"% {year}"]
        headers += ["Kategori terakhir"]
        sheet.append(headers)
        for row in report["rows"]:
            values = [excel_safe(row["group"]), excel_safe(row["code"]), excel_safe(row["name"]),
                      excel_safe(row["unit"]), row["polarity"], _cell_value(row["baseline"])]
            for cell in row["years"]:
                values += [_cell_value(cell["target"]), _cell_value(cell["achievement"]), cell["percentage"]]
            latest = row["latest"]
            values.append(f"{latest['category']['label']} ({latest['year']})" if latest else None)
            sheet.append(values)

    header_row = 4
    for cell in sheet[header_row]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="EDF6FF")
    for column, width in {"A": 24, "B": 12, "C": 50, "D": 14}.items():
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = sheet.cell(row=header_row + 1, column=4)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", document["code"]).strip("-") or "indikator"
    suffix = report["year"] if report["mode"] == "year" else "series"
    return send_file(output, as_attachment=True, download_name=f"indikator-{slug}-{suffix}.xlsx",
                     mimetype=XLSX_MIMETYPE)

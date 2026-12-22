"""API publik modul Kemiskinan: dashboard, statistik tahunan (BPS) dan triwulanan (DTSEN), anggaran, data dukung.

Capaian tahunan datang dari Indikator Pembangunan (dokumen tematik "Kemiskinan"); anggaran dari
tagging sub kegiatan bernama "miskin"; file dari arsip tematik modul `poverty`. Angka triwulanan
dari rekap DTSEN per kelurahan yang diterapkan admin (hanya rekap; file aslinya privat).
"""

from __future__ import annotations

from flask import jsonify, request
from sqlalchemy import select

from ...models import StuntingFile
from ...poverty_importing import dtsen_summary, quarterly_reports, report_values
from ...poverty_indicators import MODULE, annual_data, summary_cards
from ...stunting_catalog import DOCUMENT_CATEGORIES, period_label
from ...stunting_files import send_stored_file
from ...stunting_reports import (
    budget_headline,
    budget_report,
    budget_years,
    file_json,
    latest_public_files,
    load_regions,
    thematic_document,
)
from ..common import (
    APIError,
    client_ip,
    escape_like,
    get_session,
    rate_limit_hit,
    rate_limit_retry_after,
    rate_limit_subject,
    too_many_requests,
)
from . import public_blueprint
from .stunting import DOWNLOAD_LIMIT, _excel, _int_arg

def _periods(reports):
    return [
        {"year": item.year, "quarter": item.period, "label": period_label("quarter", item.period, item.year)}
        for item in reports
    ]


def _quarter_data(session, report):
    districts, villages, _ = load_regions(session)
    return {
        "year": report.year,
        "quarter": report.period,
        "period_label": period_label("quarter", report.period, report.year),
        "data_date": report.data_pulled_at.date().isoformat() if report.data_pulled_at else None,
        **dtsen_summary(report_values(session, report.id), villages, districts),
    }


def _fmt(value):
    return value if value is not None else ""


@public_blueprint.get("/kemiskinan/options")
def get_poverty_options():
    with get_session() as session:
        data = annual_data(session)
        reports = quarterly_reports(session)
        return jsonify(
            {
                "thematic": thematic_document(session, MODULE),
                "annual_ready": data["ready"],
                "annual_years": data["years"],
                "budget_years": budget_years(session),
                "quarterly": {"ready": bool(reports), "periods": _periods(reports)},
            }
        )


@public_blueprint.get("/kemiskinan/summary")
def get_poverty_summary():
    with get_session() as session:
        data = annual_data(session)
        reports = quarterly_reports(session)
        quarterly = {"ready": False}
        if reports:
            quarterly = {"ready": True, **_quarter_data(session, reports[-1])}
        return jsonify(
            {
                "annual": {"ready": data["ready"], "document": data["document"], "cards": summary_cards(data)},
                "quarterly": quarterly,
                "budget": budget_headline(session, MODULE),
                "files": latest_public_files(session, 5, MODULE),
            }
        )


@public_blueprint.get("/kemiskinan/annual")
def get_poverty_annual():
    with get_session() as session:
        data = annual_data(session)
    if request.args.get("format") == "excel":
        years = data["years"]
        header = ["Kode", "Indikator", "Satuan", "Polaritas"] + [f"{year}" for year in years] + ["Sumber"]
        rows = []
        for indicator in data["indicators"]:
            by_year = {point["year"]: point for point in indicator["points"]}
            rows.append(
                [indicator["code"], indicator["name"], indicator["unit"], indicator["polarity"]]
                + [_fmt(by_year[year]["value"]) if year in by_year else "" for year in years]
                + [indicator["data_source"] or ""]
            )
            if any(point["target"] is not None for point in indicator["points"]):
                rows.append(
                    ["", f"Target {indicator['name']}", indicator["unit"], ""]
                    + [_fmt(by_year[year]["target"]) if year in by_year else "" for year in years]
                    + [""]
                )
        return _excel("Kemiskinan Tahunan", header, rows, "kemiskinan-tahunan.xlsx",
                      "Sumber: BPS (Susenas) melalui Indikator Pembangunan.")
    return jsonify(data)


@public_blueprint.get("/kemiskinan/quarterly")
def get_poverty_quarterly():
    """Satu triwulan (bawaan: terbaru) per kecamatan → kelurahan, plus tren semua wilayah."""
    year = _int_arg("year", "year", required=False)
    quarter = _int_arg("quarter", "quarter", required=False)
    with get_session() as session:
        reports = quarterly_reports(session)
        matches = [
            item for item in reports
            if (year is None or item.year == year) and (quarter is None or item.period == quarter)
        ]
        if not matches:
            raise APIError(404, "Data triwulanan tidak tersedia.")
        data = _quarter_data(session, matches[-1])
        if request.args.get("format") != "excel":
            data["periods"] = _periods(reports)
            data["trend"] = [
                {
                    "label": item["period_label"], "year": item["year"], "quarter": item["quarter"],
                    "total": item["total"], "districts": item["districts"],
                }
                for item in (_quarter_data(session, report) for report in reports)
            ]
            return jsonify(data)
    columns = [("total", "Jumlah")] + [(group["code"], group["name"]) for group in data["groups"]]
    units = (("households", "Keluarga"), ("persons", "Individu"))
    header = ["Kecamatan", "Kelurahan"] + [f"{name} ({label})" for _, name in columns for _, label in units]

    def line(district, village, values):
        return [district, village] + [values.get(f"dtsen_{code}_{unit}", 0) for code, _ in columns for unit, _ in units]

    rows = [
        line(district["name"], village["name"], village["values"])
        for district in data["districts"] for village in district["villages"]
    ]
    rows.append(line("Kota Tegal", "", data["total"]))
    name = f"dtsen-{data['year']}-tw{data['quarter']}.xlsx"
    return _excel(f"DTSEN TW{data['quarter']} {data['year']}", header, rows, name,
                  f"Sumber: rekap DTSEN per kelurahan, {data['period_label']}.")


@public_blueprint.get("/kemiskinan/budget")
def get_poverty_budget():
    with get_session() as session:
        try:
            data = budget_report(
                session, _int_arg("year", "year", required=False), _int_arg("stage_id", "stage_id", required=False), MODULE
            )
        except LookupError as error:
            raise APIError(404, str(error)) from error
        data["years"] = budget_years(session)
    if request.args.get("format") == "excel":
        header = ["Perangkat Daerah", "Sub Unit", "Kode Program", "Program", "Kode Sub Kegiatan", "Sub Kegiatan", "Pagu (Rp)"]
        rows = [
            [row["department"], row["unit"], row["program_code"], row["program"],
             row["subactivity_code"], row["subactivity"], row["budget"]]
            for row in data["rows"]
        ]
        rows.append(["Total", "", "", "", "", "", data["total"]])
        stage = data["stage"] or ""
        year = data["year"]
        return _excel(
            f"Anggaran Kemiskinan {year}", header, rows, f"anggaran-kemiskinan-{year}.xlsx",
            f"Tahapan: {stage}. Sumber: tagging sub kegiatan '{(data['tagging'] or {}).get('name', '-')}'.",
        )
    return jsonify(data)


@public_blueprint.get("/kemiskinan/files")
def get_poverty_files():
    year = _int_arg("year", "year", required=False)
    search = request.args.get("q", "").strip()
    with get_session() as session:
        base = [StuntingFile.is_public.is_(True), StuntingFile.is_current.is_(True), StuntingFile.module == MODULE]
        statement = select(StuntingFile).where(*base)
        if year:
            statement = statement.where(StuntingFile.year == year)
        if search:
            statement = statement.where(StuntingFile.title.ilike(f"%{escape_like(search)}%", escape="\\"))
        items = [
            file_json(item)
            for item in session.scalars(
                statement.order_by(StuntingFile.year.desc(), StuntingFile.uploaded_at.desc(), StuntingFile.id.desc())
            )
        ]
        years = sorted({value for value in session.scalars(select(StuntingFile.year).where(*base)) if value}, reverse=True)
    return jsonify(
        {
            "groups": [{"code": "document", "name": "Dokumen pendukung", "items": items}],
            "years": years,
            "categories": DOCUMENT_CATEGORIES,
            "total": len(items),
        }
    )


@public_blueprint.get("/kemiskinan/files/<int:file_id>/download")
def download_poverty_file(file_id: int):
    subject = rate_limit_subject(client_ip())
    retry_after = rate_limit_retry_after(DOWNLOAD_LIMIT, subject)
    if retry_after is not None:
        return too_many_requests("Terlalu banyak unduhan. Coba lagi nanti.", retry_after)
    with get_session() as session:
        item = session.get(StuntingFile, file_id)
        if item is None or not item.is_public or not item.is_current or item.module != MODULE:
            raise APIError(404, "File tidak ditemukan.")
        response = send_stored_file(item)
    if response is None:
        raise APIError(404, "File tidak ditemukan.")
    rate_limit_hit(DOWNLOAD_LIMIT, subject)
    return response

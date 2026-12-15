"""API realisasi & capaian publik."""

from ..excel_helpers import excel_safe
from ..admin_helpers import (
    _realization_statement,
    _realization_tree,
    _rekap_realization,
    _serialize_realization_rows,
)

from io import BytesIO

from flask import jsonify, request, send_file
from openpyxl import Workbook
from sqlalchemy import case, func, select

from ...models import (
    PerformanceResult,
    Activity,
    JobLevel,
    Indicator,
    Period,
    Program,
    Subactivity,
    OrganizationalUnit,
    PerformanceTarget,
    Year,
)
from ..common import APIError, get_session
from . import public_blueprint


@public_blueprint.get("/realisasi/periods")
def get_public_realization_periods():
    """List periods that have realization records for the selected year."""
    year_value = request.args.get("year", "")
    if not year_value.isdecimal():
        raise APIError(400, "Parameter year wajib berupa tahun yang valid.")
    with get_session() as session:
        year_id = session.scalar(select(Year.id).where(Year.name == int(year_value)))
        if year_id is None:
            raise APIError(404, f"Tahun {year_value} tidak tersedia.")
        periods = session.execute(
            select(Period.id, Period.name)
            .join(PerformanceResult, PerformanceResult.period_id == Period.id)
            .join(
                PerformanceTarget,
                PerformanceTarget.id == PerformanceResult.performance_target_id,
            )
            .where(PerformanceTarget.year_id == year_id)
            .distinct()
            .order_by(Period.id)
        ).all()
    return jsonify(
        {
            "year": int(year_value),
            "periods": [{"id": period_id, "name": name} for period_id, name in periods],
        }
    )

@public_blueprint.get("/realisasi")
def get_public_realization():
    """Return paginated public realization and achievement data."""
    year_value = request.args.get("year", "")
    period_value = request.args.get("period_id", "")
    if not year_value.isdecimal() or not period_value.isdecimal():
        raise APIError(400, "Tahun dan periode wajib dipilih.")
    export_format = request.args.get("format", "")
    if export_format not in {"", "excel"}:
        raise APIError(400, "Format unduhan realisasi tidak valid.")
    if export_format == "excel":
        limit, offset = 100, 0
    else:
        try:
            limit = int(request.args.get("limit", "10"))
            offset = int(request.args.get("offset", "0"))
        except ValueError as error:
            raise APIError(400, "Limit dan offset harus berupa bilangan bulat.") from error
        if not 1 <= limit <= 100 or offset < 0:
            raise APIError(400, "Limit harus 1–100 dan offset tidak boleh negatif.")

    sort_key = request.args.get("sort", "subunit")
    sort_direction = request.args.get("direction", "asc")
    sort_columns = {
        "subunit": OrganizationalUnit.name,
        "level": JobLevel.name,
        "work": func.coalesce(
            Program.name,
            Activity.name,
            Subactivity.name,
            OrganizationalUnit.name,
        ),
        "indicator": Indicator.name,
        "target": PerformanceTarget.target,
        "achievement": PerformanceResult.achievement,
        "realization": PerformanceResult.realized_budget,
    }
    if sort_key not in sort_columns or sort_direction not in {"asc", "desc"}:
        raise APIError(400, "Urutan data tidak valid.")
    sub_unit_codes = request.args.getlist("skpd_code")
    if any(not code or len(code) > 100 for code in sub_unit_codes):
        raise APIError(400, "Parameter sub unit tidak valid.")

    with get_session() as session:
        year = int(year_value)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        period_id = int(period_value)
        if year_id is None:
            raise APIError(404, f"Tahun {year} tidak tersedia.")
        period = session.get(Period, period_id)
        if period is None:
            raise APIError(404, "Periode tidak ditemukan.")
        statement = _realization_statement(
            session, year_id, period_id, request.args.get("q", "").strip()
        )
        if sub_unit_codes:
            valid_codes = set(
                session.scalars(
                    select(OrganizationalUnit.code).where(
                        OrganizationalUnit.year_id == year_id,
                        OrganizationalUnit.code.in_(sub_unit_codes),
                    )
                ).all()
            )
            if valid_codes != set(sub_unit_codes):
                raise APIError(400, "Sub unit tidak tersedia untuk tahun tersebut.")
            statement = statement.where(OrganizationalUnit.code.in_(sub_unit_codes))
        filtered_rows = statement.order_by(None).subquery()
        summary_row = session.execute(
            select(
                func.count(),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                func.lower(func.replace(filtered_rows.c.level, "_", " "))
                                == "sub kegiatan",
                                filtered_rows.c.realization,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.sum(
                    case(
                        (
                            func.lower(func.replace(filtered_rows.c.level, "_", " "))
                            .in_(["program", "sub unit", "subunit"])
                            & filtered_rows.c.achievement.is_not(None),
                            1,
                        ),
                        else_=0,
                    )
                ),
                func.avg(
                    case(
                        (
                            func.lower(func.replace(filtered_rows.c.level, "_", " "))
                            .in_(["program", "sub unit", "subunit"]),
                            filtered_rows.c.achievement_percentage,
                        ),
                        else_=None,
                    )
                ),
            )
            .select_from(filtered_rows)
        ).one()
        sort_column = sort_columns[sort_key]
        ordered_statement = statement.order_by(None).order_by(
            sort_column.desc() if sort_direction == "desc" else sort_column.asc(),
            PerformanceTarget.id.asc(),
        )
        if export_format == "excel":
            workbook = Workbook(write_only=True)
            worksheet = workbook.create_sheet("Realisasi")
            worksheet.append(["Tahun", year])
            worksheet.append(["Periode", excel_safe(period.name)])
            worksheet.append(
                ["Total realisasi sub kegiatan", float(summary_row[1] or 0)]
            )
            worksheet.append(["Jumlah capaian indikator", summary_row[2] or 0])
            worksheet.append(
                [
                    "Rata-rata persentase capaian",
                    float(summary_row[3] or 0),
                ]
            )
            worksheet.append([""])
            worksheet.append(
                [
                    "Kode Subunit",
                    "Subunit",
                    "Level",
                    "Kode Pekerjaan",
                    "Pekerjaan",
                    "Indikator",
                    "Satuan",
                    "Target Tahun",
                    "Target Periode",
                    "Capaian",
                    "Persentase",
                    "Anggaran",
                    "Realisasi Anggaran",
                    "% Realisasi",
                ]
            )
            export_rows = session.execute(ordered_statement).all()
            export_items = _realization_tree(session, year_id, export_rows)
            for item in export_items:
                if item["level"].lower().replace("_", " ") not in {
                    "program",
                    "sub unit",
                    "subunit",
                    "sub kegiatan",
                }:
                    item.update(
                        {
                            "indicator": None,
                            "unit": None,
                            "target": None,
                            "achievement": None,
                            "achievement_percentage": None,
                            "target_period": None,
                        }
                    )
                worksheet.append(
                    [
                        excel_safe(item["subunit_code"]),
                        excel_safe(item["subunit_name"]),
                        excel_safe(item["level"]),
                        excel_safe(item["work_code"]),
                        excel_safe(item["work_name"]),
                        excel_safe(item["indicator"]),
                        excel_safe(item["unit"]),
                        item["target"],
                        item["target_period"],
                        item["achievement"],
                        item["achievement_percentage"],
                        item["budget"],
                        item["realization"],
                        item["realization_percentage"],
                    ]
                )
            workbook_buffer = BytesIO()
            workbook.save(workbook_buffer)
            workbook_buffer.seek(0)
            return send_file(
                workbook_buffer,
                as_attachment=True,
                download_name=f"realisasi-{year}-periode-{period_id}.xlsx",
                mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        tree_mode = sort_key == "subunit" and sort_direction == "asc"
        if tree_mode:
            # Pohon per Sub Unit: Program > Kegiatan > Sub Kegiatan (Kegiatan/Program
            # tanpa target dibuatkan baris ringkasan); paginasi atas baris pohon.
            tree_rows = session.execute(ordered_statement).all()
            full_items = _realization_tree(session, year_id, tree_rows)
            total_rows = len(full_items)
            serialized = full_items[offset:offset + limit]
        else:
            rows = session.execute(
                ordered_statement.limit(limit).offset(offset)
            ).all()
            serialized = _serialize_realization_rows(
                rows, rekap=_rekap_realization(session, year_id, rows)
            )
            total_rows = summary_row[0]
    return jsonify(
        {
            "year": year,
            "period_id": period_id,
            "total": total_rows,
            "limit": limit,
            "offset": offset,
            "summary": {
                "realization_total": float(summary_row[1] or 0),
                "achievement_count": summary_row[2] or 0,
                "achievement_percentage_average": float(summary_row[3] or 0),
            },
            "rows": [
                {
                    **item,
                    **(
                        {}
                        if item["level"].lower().replace("_", " ")
                        in {"program", "sub unit", "subunit", "sub kegiatan", "kegiatan"}
                        else {
                            "indicator": None,
                            "unit": None,
                            "target": None,
                            "achievement": None,
                            "achievement_percentage": None,
                            "target_period": None,
                        }
                    ),
                }
                for item in serialized
            ],
        }
    )

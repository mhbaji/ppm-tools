"""Impor dan tampilan realisasi & capaian untuk admin."""

from ..admin_helpers import (
    _realization_statement,
    _realization_tree,
    _year_id,
)

from datetime import datetime
from pathlib import Path
from uuid import uuid4

from flask import (
    current_app,
    jsonify,
    request,
    send_from_directory,
)
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.utils import secure_filename

from ...importing import MAX_IMPORT_SIZE, MAX_IMPORT_SIZE_MESSAGE
from ...emonev_importing import (
    looks_like_emonev,
    looks_like_emonev_workbook,
    parse_emonev_report,
    parse_emonev_workbook,
    save_emonev_import,
)
from ...realization_importing import (
    parse_realization_workbook,
    save_realization_import,
)
from ...models import (
    OrganizationalUnit,
    PerformanceReport,
    PerformanceResult,
    PerformanceTarget,
    Period,
    RealizationUpload,
    StrategicIndicator,
    StrategicResult,
    Year,
)
from ..common import APIError, admin_required, get_session
from . import admin_blueprint


@admin_blueprint.post("/admin/realisasi/import")
@admin_required
def import_admin_realization():
    """Validate and import a realization workbook or an e-Monev performance report."""
    upload = request.files.get("file")
    year_value = request.form.get("year", "")
    period_value = request.form.get("period_id", "")
    filename = secure_filename(upload.filename or "") if upload else ""
    suffix = Path(filename).suffix.lower() if filename else ""
    if upload is None or not filename or suffix not in {".xlsx", ".xls"}:
        raise APIError(400, "Pilih file Excel berformat .xlsx, atau laporan e-Monev (.xls).")
    if not year_value.isdecimal() or not 1900 <= int(year_value) <= 2200:
        raise APIError(400, "Tahun impor harus berupa tahun yang valid.")
    if not period_value.isdecimal():
        raise APIError(400, "Pilih periode yang tersedia.")
    if request.content_length and request.content_length > MAX_IMPORT_SIZE + 1024 * 1024:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)

    file_bytes = upload.read(MAX_IMPORT_SIZE + 1)
    if len(file_bytes) > MAX_IMPORT_SIZE:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)
    emonev_reports: list | None = None
    parse_warnings: list[str] = []
    import_rows = None
    try:
        if suffix == ".xlsx" and looks_like_emonev_workbook(file_bytes):
            # Satu berkas berisi banyak sub unit (lembar "Daftar" + satu lembar per sub unit).
            emonev_reports, parse_warnings = parse_emonev_workbook(file_bytes)
        elif looks_like_emonev(file_bytes):
            emonev_reports = [parse_emonev_report(file_bytes)]
        elif suffix == ".xls":
            raise ValueError(
                "File .xls ini bukan laporan e-Monev. Simpan ulang sebagai .xlsx lalu unggah."
            )
        else:
            import_rows = parse_realization_workbook(file_bytes)
    except ValueError as error:
        raise APIError(400, str(error)) from error

    stored_filename = f"{uuid4().hex}{suffix}"
    upload_directory = Path(current_app.config["REALIZATION_UPLOAD_DIR"])
    upload_directory.mkdir(parents=True, exist_ok=True)
    stored_path = upload_directory / stored_filename
    stored_path.write_bytes(file_bytes)

    try:
        with get_session() as database_session:
            with database_session.begin():
                year = int(year_value)
                period_id = int(period_value)
                year_record = database_session.scalar(
                    select(Year).where(Year.name == year)
                )
                period = database_session.get(Period, period_id)
                if year_record is None:
                    raise APIError(404, f"Tahun {year} tidak tersedia.")
                if period is None:
                    raise APIError(404, "Periode tidak ditemukan.")
                metadata = RealizationUpload(
                    original_filename=upload.filename or filename,
                    stored_filename=stored_filename,
                    year_id=year_record.id,
                    period_id=period_id,
                    uploaded_at=datetime.now(),
                    imported_rows=0,
                )
                database_session.add(metadata)
                database_session.flush()
                if emonev_reports is not None:
                    imported = 0
                    warnings = list(parse_warnings)
                    multiple = len(emonev_reports) > 1
                    for emonev_report in emonev_reports:
                        prefix = f"{emonev_report['unit_name']}: " if multiple else ""
                        try:
                            count, unit_warnings = save_emonev_import(
                                database_session, emonev_report, year, period, metadata.id
                            )
                        except ValueError as error:
                            raise APIError(400, f"{prefix}{error}") from error
                        imported += count
                        warnings.extend(
                            f"{prefix}{message}"
                            for message in [*emonev_report.get("warnings", []), *unit_warnings]
                        )
                else:
                    imported, warnings = save_realization_import(
                        database_session,
                        import_rows,
                        year,
                        period_id,
                    )
                metadata.imported_rows = imported
                database_session.flush()
                result = {
                    "id": metadata.id,
                    "year": year,
                    "period_id": period_id,
                    "period": period.name,
                    "filename": metadata.original_filename,
                    "uploaded_at": metadata.uploaded_at.isoformat(sep=" "),
                    "imported_rows": imported,
                    "format": "e-Monev" if emonev_reports is not None else "tabel",
                    "units": len(emonev_reports) if emonev_reports is not None else 0,
                    "strategic_rows": sum(len(item["strategic"]) for item in emonev_reports)
                    if emonev_reports
                    else 0,
                    "warnings": warnings,
                }
    except (APIError, SQLAlchemyError):
        stored_path.unlink(missing_ok=True)
        raise

    return jsonify(result), 201


@admin_blueprint.get("/admin/realisasi/uploads")
@admin_required
def get_admin_realization_uploads():
    """List realization imports and their metadata."""
    year_value = request.args.get("year", "")
    if not year_value.isdecimal():
        raise APIError(400, "Parameter year harus berupa tahun yang valid.")
    with get_session() as database_session:
        year_id = _year_id(database_session, int(year_value))
        if year_id is None:
            raise APIError(404, f"Tahun {year_value} tidak tersedia.")
        uploads = database_session.execute(
            select(RealizationUpload, Period.name)
            .join(Period, Period.id == RealizationUpload.period_id)
            .where(RealizationUpload.year_id == year_id)
            .order_by(RealizationUpload.uploaded_at.desc(), RealizationUpload.id.desc())
        ).all()
    return jsonify(
        {
            "uploads": [
                {
                    "id": item.id,
                    "filename": item.original_filename,
                    "uploaded_at": item.uploaded_at.isoformat(sep=" "),
                    "year": int(year_value),
                    "period_id": item.period_id,
                    "period": period_name,
                    "imported_rows": item.imported_rows,
                    "download_url": f"/api/admin/realisasi/uploads/{item.id}/download",
                }
                for item, period_name in uploads
            ]
        }
    )


@admin_blueprint.delete("/admin/realisasi/uploads/<int:upload_id>")
@admin_required
def delete_admin_realization_upload(upload_id: int):
    """Hapus riwayat dan berkas sumber sebuah unggahan (data realisasi yang sudah masuk tidak ikut dihapus)."""
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(RealizationUpload, upload_id)
            if item is None:
                raise APIError(404, "File unggahan tidak ditemukan.")
            stored = Path(current_app.config["REALIZATION_UPLOAD_DIR"]) / item.stored_filename
            database_session.execute(
                update(PerformanceReport)
                .where(PerformanceReport.upload_id == item.id)
                .values(upload_id=None)
            )
            database_session.delete(item)
    stored.unlink(missing_ok=True)
    return jsonify({"deleted": True, "id": upload_id})


@admin_blueprint.post("/admin/realisasi/delete")
@admin_required
def delete_admin_realization_data():
    """Hapus data realisasi satu tahun dan periode (opsional satu sub unit).

    ``dry_run`` hanya menghitung. Yang dihapus: capaian per target, laporan e-Monev
    (ringkasan, catatan, penandatangan), capaian Tujuan/Sasaran, lalu target dan
    indikator Tujuan/Sasaran yang tidak lagi punya capaian di periode mana pun.
    Master sub unit, program, dan data APBD tidak disentuh.
    """
    body = request.get_json(silent=True) or {}
    year_value, period_value = body.get("year"), body.get("period_id")
    sub_unit_code = str(body.get("sub_unit_code") or "").strip()
    dry_run = body.get("dry_run") is True
    try:
        year, period_id = int(year_value), int(period_value)
    except (TypeError, ValueError) as error:
        raise APIError(400, "Tahun dan periode wajib dipilih.") from error
    with get_session() as database_session:
        with database_session.begin():
            year_id = _year_id(database_session, year)
            if year_id is None:
                raise APIError(404, f"Tahun {year} tidak tersedia.")
            if database_session.get(Period, period_id) is None:
                raise APIError(404, "Periode tidak ditemukan.")
            unit_filter = []
            if sub_unit_code:
                unit_ids = database_session.scalars(
                    select(OrganizationalUnit.id).where(
                        OrganizationalUnit.year_id == year_id,
                        OrganizationalUnit.code == sub_unit_code,
                    )
                ).all()
                if not unit_ids:
                    raise APIError(404, "Sub unit tidak ditemukan untuk tahun tersebut.")
                unit_filter = unit_ids

            def targets_of_scope():
                query = select(PerformanceTarget.id).where(PerformanceTarget.year_id == year_id)
                if unit_filter:
                    query = query.where(PerformanceTarget.organizational_unit_id.in_(unit_filter))
                return query

            def indicators_of_scope():
                query = select(StrategicIndicator.id).where(StrategicIndicator.year_id == year_id)
                if unit_filter:
                    query = query.where(StrategicIndicator.organizational_unit_id.in_(unit_filter))
                return query

            results_where = (
                PerformanceResult.period_id == period_id,
                PerformanceResult.performance_target_id.in_(targets_of_scope()),
            )
            reports_where = [PerformanceReport.year_id == year_id, PerformanceReport.period_id == period_id]
            if unit_filter:
                reports_where.append(PerformanceReport.organizational_unit_id.in_(unit_filter))
            strategic_where = (
                StrategicResult.period_id == period_id,
                StrategicResult.strategic_indicator_id.in_(indicators_of_scope()),
            )
            counts = {
                "results": database_session.scalar(
                    select(func.count()).select_from(PerformanceResult).where(*results_where)
                ) or 0,
                "reports": database_session.scalar(
                    select(func.count()).select_from(PerformanceReport).where(*reports_where)
                ) or 0,
                "strategic_results": database_session.scalar(
                    select(func.count()).select_from(StrategicResult).where(*strategic_where)
                ) or 0,
            }
            if not dry_run:
                database_session.execute(delete(PerformanceResult).where(*results_where))
                database_session.execute(delete(PerformanceReport).where(*reports_where))
                database_session.execute(delete(StrategicResult).where(*strategic_where))
                orphan_targets = delete(PerformanceTarget).where(
                    PerformanceTarget.id.in_(targets_of_scope()),
                    ~exists().where(PerformanceResult.performance_target_id == PerformanceTarget.id),
                )
                counts["targets"] = database_session.execute(orphan_targets).rowcount or 0
                orphan_indicators = delete(StrategicIndicator).where(
                    StrategicIndicator.id.in_(indicators_of_scope()),
                    ~exists().where(StrategicResult.strategic_indicator_id == StrategicIndicator.id),
                )
                counts["strategic_indicators"] = database_session.execute(orphan_indicators).rowcount or 0
    return jsonify({"dry_run": dry_run, "year": year, "period_id": period_id, **counts})


@admin_blueprint.get("/admin/realisasi/uploads/<int:upload_id>/download")
@admin_required
def download_admin_realization_upload(upload_id: int):
    """Download a previously imported realization workbook."""
    with get_session() as database_session:
        item = database_session.get(RealizationUpload, upload_id)
        if item is None:
            raise APIError(404, "File impor tidak ditemukan.")
        stored_filename = item.stored_filename
        original_filename = item.original_filename
    return send_from_directory(
        current_app.config["REALIZATION_UPLOAD_DIR"],
        stored_filename,
        as_attachment=True,
        download_name=original_filename,
    )


@admin_blueprint.get("/admin/realisasi")
@admin_required
def get_admin_realization():
    """Return realization and performance data for the admin dashboard."""
    year_value = request.args.get("year", "")
    period_value = request.args.get("period_id", "")
    if not year_value.isdecimal() or not period_value.isdecimal():
        raise APIError(400, "Tahun dan periode wajib dipilih.")
    try:
        limit = int(request.args.get("limit", "10"))
        offset = int(request.args.get("offset", "0"))
    except ValueError as error:
        raise APIError(400, "Limit dan offset harus berupa bilangan bulat.") from error
    if not 1 <= limit <= 1000 or offset < 0:
        raise APIError(400, "Limit harus 1–1000 dan offset tidak boleh negatif.")

    with get_session() as database_session:
        year = int(year_value)
        year_id = _year_id(database_session, year)
        period_id = int(period_value)
        if year_id is None:
            raise APIError(404, f"Tahun {year} tidak tersedia.")
        if database_session.get(Period, period_id) is None:
            raise APIError(404, "Periode tidak ditemukan.")
        statement = _realization_statement(
            database_session,
            year_id,
            period_id,
            request.args.get("q", "").strip(),
        )
        # Pohon Program > Kegiatan > Sub Kegiatan per Sub Unit (Kegiatan/Program tanpa
        # target dibuatkan baris ringkasan); paginasi atas baris pohon.
        tree_rows = database_session.execute(statement).all()
        full_items = _realization_tree(database_session, year_id, tree_rows, extended=True)
        total = len(full_items)
        serialized_rows = full_items[offset:offset + limit]
    return jsonify(
        {
            "year": year,
            "period_id": period_id,
            "total": total,
            "limit": limit,
            "offset": offset,
            "rows": serialized_rows,
        }
    )


def _number(value):
    return float(value) if value is not None else None


@admin_blueprint.get("/admin/realisasi/strategic")
@admin_required
def get_admin_realization_strategic():
    """Indikator Tujuan/Sasaran dan ringkasan laporan e-Monev per perangkat daerah."""
    year_value = request.args.get("year", "")
    period_value = request.args.get("period_id", "")
    if not year_value.isdecimal() or not period_value.isdecimal():
        raise APIError(400, "Tahun dan periode wajib dipilih.")
    query = request.args.get("q", "").strip().casefold()
    with get_session() as database_session:
        year_id = _year_id(database_session, int(year_value))
        if year_id is None:
            raise APIError(404, f"Tahun {year_value} tidak tersedia.")
        period_id = int(period_value)
        if database_session.get(Period, period_id) is None:
            raise APIError(404, "Periode tidak ditemukan.")
        units: dict[int, dict] = {}
        reports = database_session.execute(
            select(PerformanceReport, OrganizationalUnit)
            .join(OrganizationalUnit, OrganizationalUnit.id == PerformanceReport.organizational_unit_id)
            .where(PerformanceReport.year_id == year_id, PerformanceReport.period_id == period_id)
        ).all()
        for report, unit in reports:
            units[unit.id] = {
                "subunit_code": unit.code,
                "subunit_name": unit.name,
                "summary": {
                    "goal": _number(report.goal_percentage),
                    "objective": _number(report.objective_percentage),
                    "program": _number(report.program_percentage),
                    "subactivity": _number(report.subactivity_percentage),
                    "absorption": _number(report.absorption_percentage),
                    "total_budget": _number(report.total_budget),
                    "total_realization": _number(report.total_realization),
                },
                "notes": {
                    "driving_factors": report.driving_factors,
                    "inhibiting_factors": report.inhibiting_factors,
                    "follow_up": report.follow_up,
                    "follow_up_renja": report.follow_up_renja,
                },
                "signer": {
                    "name": report.signer_name,
                    "id": report.signer_id,
                    "place_date": report.report_place_date,
                },
                "indicators": [],
            }
        rows = database_session.execute(
            select(StrategicIndicator, OrganizationalUnit, StrategicResult)
            .join(OrganizationalUnit, OrganizationalUnit.id == StrategicIndicator.organizational_unit_id)
            .outerjoin(
                StrategicResult,
                (StrategicResult.strategic_indicator_id == StrategicIndicator.id)
                & (StrategicResult.period_id == period_id),
            )
            .where(StrategicIndicator.year_id == year_id)
            .order_by(OrganizationalUnit.name, StrategicIndicator.sort_order, StrategicIndicator.id)
        ).all()
        for indicator, unit, result in rows:
            entry = units.setdefault(
                unit.id,
                {
                    "subunit_code": unit.code,
                    "subunit_name": unit.name,
                    "summary": None,
                    "notes": None,
                    "signer": None,
                    "indicators": [],
                },
            )
            entry["indicators"].append(
                {
                    "level": indicator.level,
                    "code": indicator.code,
                    "goal_name": indicator.goal_name,
                    "indicator": indicator.indicator,
                    "unit": indicator.unit,
                    "iku": indicator.iku,
                    "target": _number(indicator.target),
                    "target_period": _number(result.target_period) if result else None,
                    "achievement": _number(result.achievement) if result else None,
                    "achievement_percentage": _number(result.achievement_percentage) if result else None,
                }
            )
    items = sorted(units.values(), key=lambda item: item["subunit_name"] or "")
    if query:
        items = [
            item for item in items
            if query in (item["subunit_name"] or "").casefold()
            or query in (item["subunit_code"] or "").casefold()
            or any(query in (i["indicator"] or "").casefold() for i in item["indicators"])
        ]
    return jsonify({"year": int(year_value), "period_id": period_id, "units": items})

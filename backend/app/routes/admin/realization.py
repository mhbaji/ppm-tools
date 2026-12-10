"""Impor dan tampilan realisasi & capaian untuk admin."""

from ..admin_helpers import (
    _realization_statement,
    _serialize_realization_rows,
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
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.utils import secure_filename

from ...importing import MAX_IMPORT_SIZE, MAX_IMPORT_SIZE_MESSAGE
from ...realization_importing import (
    parse_realization_workbook,
    save_realization_import,
)
from ...models import Period, RealizationUpload, Year
from ..common import APIError, admin_required, get_session
from . import admin_blueprint


@admin_blueprint.post("/admin/realisasi/import")
@admin_required
def import_admin_realization():
    """Validate and import a realization workbook."""
    upload = request.files.get("file")
    year_value = request.form.get("year", "")
    period_value = request.form.get("period_id", "")
    filename = secure_filename(upload.filename or "") if upload else ""
    if upload is None or not filename or Path(filename).suffix.lower() != ".xlsx":
        raise APIError(400, "Pilih file Excel berformat .xlsx.")
    if not year_value.isdecimal() or not 1900 <= int(year_value) <= 2200:
        raise APIError(400, "Tahun impor harus berupa tahun yang valid.")
    if not period_value.isdecimal():
        raise APIError(400, "Pilih periode yang tersedia.")
    if request.content_length and request.content_length > MAX_IMPORT_SIZE + 1024 * 1024:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)

    file_bytes = upload.read(MAX_IMPORT_SIZE + 1)
    if len(file_bytes) > MAX_IMPORT_SIZE:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)
    try:
        import_rows = parse_realization_workbook(file_bytes)
    except ValueError as error:
        raise APIError(400, str(error)) from error

    stored_filename = f"{uuid4().hex}.xlsx"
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
                imported, warnings = save_realization_import(
                    database_session,
                    import_rows,
                    year,
                    period_id,
                )
                metadata = RealizationUpload(
                    original_filename=upload.filename or filename,
                    stored_filename=stored_filename,
                    year_id=year_record.id,
                    period_id=period_id,
                    uploaded_at=datetime.now(),
                    imported_rows=imported,
                )
                database_session.add(metadata)
                database_session.flush()
                result = {
                    "id": metadata.id,
                    "year": year,
                    "period_id": period_id,
                    "period": period.name,
                    "filename": metadata.original_filename,
                    "uploaded_at": metadata.uploaded_at.isoformat(sep=" "),
                    "imported_rows": imported,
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
        total = database_session.scalar(
            select(func.count()).select_from(statement.order_by(None).subquery())
        ) or 0
        rows = database_session.execute(
            statement.limit(limit).offset(offset)
        ).all()
    serialized_rows = _serialize_realization_rows(rows)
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

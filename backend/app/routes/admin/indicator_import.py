"""Unduh template dan impor Excel indikator pembangunan per dokumen."""

from io import BytesIO
from pathlib import Path
import re

from flask import jsonify, request, send_file
from werkzeug.utils import secure_filename

from ...importing import MAX_IMPORT_SIZE, MAX_IMPORT_SIZE_MESSAGE
from ...indicator_importing import (
    build_indicator_template,
    import_indicator_rows,
    parse_indicator_workbook,
)
from ...models import IndicatorTaggingType
from ..admin_helpers import _admin_upload_json, _save_admin_upload
from ..common import APIError, admin_required, get_session
from . import admin_blueprint

UPLOAD_KIND = "indikator_pembangunan"
MAX_REPORTED_ERRORS = 200
XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _tagging_type(database_session, item_id: int) -> IndicatorTaggingType:
    item = database_session.get(IndicatorTaggingType, item_id)
    if item is None:
        raise APIError(404, "Dokumen (jenis tagging indikator) tidak ditemukan.")
    return item


@admin_blueprint.get("/admin/indicator-tagging-types/<int:item_id>/template")
@admin_required
def download_indicator_template(item_id: int):
    """Template Excel untuk satu dokumen; ``isi=1`` memuat indikator yang sudah ditag."""
    filled = request.args.get("isi") == "1"
    with get_session() as database_session:
        tagging_type = _tagging_type(database_session, item_id)
        content = build_indicator_template(database_session, tagging_type, filled)
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", tagging_type.code).strip("-") or "dokumen"
    name = f"indikator-{slug}{'-terisi' if filled else ''}.xlsx"
    return send_file(BytesIO(content), as_attachment=True, download_name=name, mimetype=XLSX_MIMETYPE)


@admin_blueprint.post("/admin/indicator-tagging-types/<int:item_id>/import")
@admin_required
def import_indicator_workbook(item_id: int):
    """Periksa (``dry_run=1``) atau terapkan impor; satu galat membatalkan semuanya."""
    upload = request.files.get("file")
    filename = secure_filename(upload.filename or "") if upload else ""
    if upload is None or not filename or Path(filename).suffix.lower() != ".xlsx":
        raise APIError(400, "Pilih file Excel berformat .xlsx.")
    if request.content_length and request.content_length > MAX_IMPORT_SIZE + 1024 * 1024:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)
    dry_run = request.form.get("dry_run", "1") != "0"
    file_bytes = upload.read(MAX_IMPORT_SIZE + 1)
    if len(file_bytes) > MAX_IMPORT_SIZE:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)

    with get_session() as database_session:
        try:
            tagging_type = _tagging_type(database_session, item_id)
            try:
                rows, errors = parse_indicator_workbook(file_bytes, tagging_type)
            except ValueError as error:
                raise APIError(400, str(error)) from error
            summary = import_indicator_rows(database_session, tagging_type, rows, errors)
            report = {
                "dry_run": dry_run,
                "document": tagging_type.code,
                "summary": summary,
                "errors": errors[:MAX_REPORTED_ERRORS],
                "error_count": len(errors),
            }
            if errors:
                database_session.rollback()
                report["error"] = (
                    f"Ada {len(errors)} galat; tidak ada data yang diubah. "
                    "Perbaiki baris yang disebut lalu unggah lagi."
                )
                return jsonify(report), 400
            if dry_run:
                # Perubahan sudah dihitung pada sesi; batalkan agar pratinjau tidak menyimpan.
                database_session.rollback()
                return jsonify(report)
            upload_item = _save_admin_upload(database_session, upload, file_bytes, UPLOAD_KIND)
            report["upload"] = _admin_upload_json(upload_item)
            database_session.commit()
        except Exception:
            database_session.rollback()
            raise
    return jsonify(report)

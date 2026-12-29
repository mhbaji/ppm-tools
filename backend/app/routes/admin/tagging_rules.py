"""Template dan impor aturan tagging (daftar sub kegiatan + daftar rekening)."""

from io import BytesIO
from pathlib import Path

from flask import jsonify, request, send_file
from sqlalchemy import select
from werkzeug.utils import secure_filename

from ...importing import MAX_IMPORT_SIZE, MAX_IMPORT_SIZE_MESSAGE
from ...models import TaggingType
from ...tagging_rules import accepted_keys, apply_rules, build_rules_workbook, plan_rules
from ..admin_helpers import _admin_upload_json, _save_admin_upload, _year_id
from ..common import APIError, admin_required, get_session
from . import admin_blueprint

XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@admin_blueprint.get("/admin/tagging-rules/template")
@admin_required
def download_tagging_rules_template():
    return send_file(
        BytesIO(build_rules_workbook()), as_attachment=True,
        download_name="template-aturan-tagging.xlsx", mimetype=XLSX_MIMETYPE,
    )


@admin_blueprint.post("/admin/tagging-rules/import")
@admin_required
def import_tagging_rules():
    """``dry_run=1`` (bawaan) hanya memeriksa; ``accepted`` = JSON kunci baris meragukan yang disetujui."""
    upload = request.files.get("file")
    year_value = request.form.get("year", "")
    code_value = request.form.get("tagging_code", "")
    dry_run = request.form.get("dry_run", "1") != "0"
    filename = secure_filename(upload.filename or "") if upload else ""
    if upload is None or not filename or Path(filename).suffix.lower() != ".xlsx":
        raise APIError(400, "Pilih file Excel berformat .xlsx.")
    if not year_value.isdecimal() or not code_value.isdecimal():
        raise APIError(400, "Tahun dan jenis tagging wajib dipilih.")
    file_bytes = upload.read(MAX_IMPORT_SIZE + 1)
    if len(file_bytes) > MAX_IMPORT_SIZE:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)

    file_info = None
    try:
        accepted = accepted_keys(request.form.get("accepted", ""))
        with get_session() as session:
            with session.begin():
                year_id = _year_id(session, int(year_value))
                tagging_type = session.scalar(
                    select(TaggingType).where(
                        TaggingType.code == int(code_value), TaggingType.year_id == year_id
                    )
                )
                if tagging_type is None:
                    raise APIError(400, "Jenis tagging tidak tersedia untuk tahun tersebut.")
                plan = plan_rules(session, year_id, tagging_type, file_bytes, accepted)
                if not dry_run:
                    if not plan["keys"]:
                        raise APIError(400, "Tidak ada baris anggaran yang cocok; tagging lama tidak diubah.")
                    apply_rules(session, year_id, tagging_type, plan["keys"], plan["impacts"])
                    file_info = _admin_upload_json(
                        _save_admin_upload(session, upload, file_bytes, "tagging_sub_kegiatan")
                    )
    except ValueError as error:
        raise APIError(400, str(error)) from error
    result = {"dry_run": dry_run, **plan["report"]}
    if file_info is None:
        return jsonify(result)
    return jsonify({**result, "file": file_info}), 201

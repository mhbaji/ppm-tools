"""Arsip file unggahan admin: daftar, unduh, hapus."""

from ..admin_helpers import ADMIN_UPLOAD_KINDS, _admin_upload_json

from pathlib import Path

from flask import (
    current_app,
    jsonify,
    request,
    send_from_directory,
)
from sqlalchemy import func, select

from ...models import AdminUpload
from ..common import (
    APIError,
    admin_required,
    escape_like,
    get_session,
)
from . import admin_blueprint


@admin_blueprint.get("/admin/uploads")
@admin_required
def get_admin_uploads():
    """List uploaded admin workbooks with search and pagination."""
    kind = request.args.get("kind", "")
    search = request.args.get("q", "").strip()
    try:
        limit = int(request.args.get("limit", "10"))
        offset = int(request.args.get("offset", "0"))
    except ValueError as error:
        raise APIError(400, "Limit dan offset harus berupa bilangan bulat.") from error
    if kind not in ADMIN_UPLOAD_KINDS:
        raise APIError(400, "Jenis file unggahan tidak valid.")
    if limit not in {10, 25, 50, 100} or offset < 0:
        raise APIError(400, "Limit harus 10, 25, 50, atau 100.")

    filters = [AdminUpload.kind == kind]
    if search:
        filters.append(
            AdminUpload.original_filename.ilike(
                f"%{escape_like(search)}%",
                escape="\\",
            )
        )
    with get_session() as database_session:
        total = database_session.scalar(
            select(func.count()).select_from(AdminUpload).where(*filters)
        ) or 0
        items = database_session.scalars(
            select(AdminUpload)
            .where(*filters)
            .order_by(AdminUpload.uploaded_at.desc(), AdminUpload.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    return jsonify(
        {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [_admin_upload_json(item) for item in items],
        }
    )


@admin_blueprint.get("/admin/uploads/<kind>/<path:stored_filename>")
@admin_required
def download_admin_upload(kind: str, stored_filename: str):
    """Serve a stored admin workbook after authentication."""
    if kind not in ADMIN_UPLOAD_KINDS:
        raise APIError(404, "File unggahan tidak ditemukan.")
    url = f"/api/admin/uploads/{kind}/{stored_filename}"
    with get_session() as database_session:
        item = database_session.scalar(
            select(AdminUpload).where(AdminUpload.url == url)
        )
        if item is None:
            raise APIError(404, "File unggahan tidak ditemukan.")
        original_filename = item.original_filename
        storage_name = item.url.rsplit("/", 1)[-1]
    return send_from_directory(
        current_app.config["ADMIN_UPLOAD_DIR"],
        storage_name,
        as_attachment=True,
        download_name=original_filename,
        mimetype=item.file_type,
    )


@admin_blueprint.delete("/admin/uploads/<int:upload_id>")
@admin_required
def delete_admin_upload(upload_id: int):
    """Delete an uploaded workbook and its stored file."""
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(AdminUpload, upload_id)
            if item is None:
                raise APIError(404, "File unggahan tidak ditemukan.")
            storage_name = item.url.rsplit("/", 1)[-1]
            stored_path = Path(current_app.config["ADMIN_UPLOAD_DIR"]) / storage_name
            try:
                stored_path.unlink(missing_ok=True)
            except OSError as error:
                raise APIError(500, "File unggahan tidak dapat dihapus dari storage.") from error
            database_session.delete(item)
    return jsonify({"deleted": True, "id": upload_id})

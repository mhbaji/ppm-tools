"""Penyimpanan file stunting di disk. DB hanya menyimpan path relatif + metadata."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
from io import BytesIO

from flask import current_app, send_file
from sqlalchemy import event

from .importing import ensure_xlsx_archive
from .models import StuntingFile

MAX_SPREADSHEET_BYTES = 5 * 1024 * 1024
FILE_KINDS = {
    "pdf": ("application/pdf", ".pdf"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
    # Halaman simpanan Bangda: selalu diunduh sebagai lampiran, tidak pernah dirender.
    "mhtml": ("application/octet-stream", ".mhtml"),
    "html": ("application/octet-stream", ".html"),
}


def max_pdf_bytes() -> int:
    return int(current_app.config["STUNTING_MAX_PDF_MB"]) * 1024 * 1024


def storage_dir() -> Path:
    return Path(current_app.config["STUNTING_FILE_DIR"])


def detect_file_kind(file_bytes: bytes, filename: str, allowed: set[str]) -> str:
    """Kenali jenis file dari isinya (bukan hanya ekstensi) dan tolak yang tidak diizinkan."""
    lower = filename.lower()
    kind = None
    if file_bytes[:5] == b"%PDF-":
        kind = "pdf"
    elif file_bytes[:2] == b"PK":
        try:
            with ZipFile(BytesIO(file_bytes)) as archive:
                names = set(archive.namelist())
        except (BadZipFile, OSError):
            names = set()
        if "xl/workbook.xml" in names:
            kind = "xlsx"
        elif "word/document.xml" in names:
            kind = "docx"
    elif file_bytes[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError("Format Office lama (.xls/.doc) tidak didukung. Simpan ulang sebagai .xlsx/.docx.")
    elif lower.endswith((".mhtml", ".mht")):
        kind = "mhtml"
    elif lower.endswith((".html", ".htm")):
        kind = "html"
    if kind is None or kind not in allowed:
        labels = ", ".join(sorted(f".{item}" for item in allowed))
        raise ValueError(f"Jenis file tidak didukung. Gunakan {labels}.")
    if kind == "pdf" and len(file_bytes) > max_pdf_bytes():
        raise ValueError(f"Ukuran PDF maksimal {current_app.config['STUNTING_MAX_PDF_MB']} MB.")
    if kind != "pdf" and len(file_bytes) > MAX_SPREADSHEET_BYTES:
        raise ValueError("Ukuran file maksimal 5 MB.")
    if kind == "xlsx":
        ensure_xlsx_archive(file_bytes)
    return kind


def store_file(
    database_session,
    file_bytes: bytes,
    original_filename: str,
    kind: str,
    *,
    role: str,
    title: str,
    module: str = "stunting",
    year: int | None,
    report_id: int | None = None,
    category: str | None = None,
    is_public: bool = False,
    uploaded_by: int | None = None,
) -> StuntingFile:
    """Tulis file ke disk lalu catat metadatanya; file dihapus lagi bila transaksi batal."""
    mime_type, extension = FILE_KINDS[kind]
    relative = Path(str(year or "umum")) / f"{uuid4().hex}{extension}"
    target = storage_dir() / relative
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(file_bytes)
    except OSError as error:
        target.unlink(missing_ok=True)
        raise OSError("File tidak dapat disimpan ke storage.") from error

    def remove_after_rollback(_session) -> None:
        target.unlink(missing_ok=True)

    event.listen(database_session, "after_rollback", remove_after_rollback, once=True)
    item = StuntingFile(
        report_id=report_id,
        role=role,
        module=module,
        category=category,
        title=title,
        year=year,
        original_filename=Path(original_filename or f"berkas{extension}").name[:200],
        stored_path=relative.as_posix(),
        mime_type=mime_type,
        size_bytes=len(file_bytes),
        sha256=hashlib.sha256(file_bytes).hexdigest(),
        is_public=is_public,
        is_current=True,
        uploaded_by=uploaded_by,
        uploaded_at=datetime.now(),
    )
    database_session.add(item)
    database_session.flush()
    return item


def absolute_path(item: StuntingFile) -> Path:
    """Path absolut file; menolak path yang keluar dari folder penyimpanan."""
    root = storage_dir().resolve()
    path = (root / item.stored_path).resolve()
    if root not in path.parents:
        raise ValueError("Path file tidak valid.")
    return path


def delete_stored_file(item: StuntingFile) -> None:
    try:
        absolute_path(item).unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def send_stored_file(item: StuntingFile):
    """Kirim file sebagai lampiran (tidak pernah dirender di browser)."""
    try:
        path = absolute_path(item)
    except ValueError:
        return None
    if not path.is_file():
        return None
    response = send_file(path, mimetype=item.mime_type, as_attachment=True, download_name=item.original_filename)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response

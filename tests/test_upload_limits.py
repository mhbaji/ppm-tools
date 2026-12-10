"""Upload size limits and .xlsx archive validation for every import endpoint."""

import zipfile
from io import BytesIO

import pytest

import app.importing as importing
from conftest import import_budget, make_budget_workbook

LIMIT_MESSAGE = "Ukuran file maksimal 5 MB."


def zip_bytes(members):
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return output.getvalue()


IMPORT_ENDPOINTS = [
    ("/api/admin/sub-kegiatan/import", {"year": "2026", "tahapan_id": "1"}),
    ("/api/admin/tagging-sub-kegiatan/import", {"year": "2026", "tagging_code": "1"}),
    ("/api/admin/realisasi/import", {"year": "2026", "period_id": "1"}),
]


def post_file(admin, url, fields, content, filename="data.xlsx"):
    return admin.post(
        url,
        data={**fields, "file": (BytesIO(content), filename)},
        content_type="multipart/form-data",
    )


def stored_files(app):
    found = []
    for key in ("ADMIN_UPLOAD_DIR", "REALIZATION_UPLOAD_DIR"):
        directory = app.config[key]
        if directory.exists():
            found.extend(path for path in directory.rglob("*") if path.is_file())
    return found


@pytest.mark.parametrize(("url", "fields"), IMPORT_ENDPOINTS)
def test_file_over_5_mb_is_rejected_with_413(app, admin, url, fields):
    response = post_file(admin, url, fields, b"0" * (5 * 1024 * 1024 + 1))
    assert response.status_code == 413
    assert response.get_json() == {"error": LIMIT_MESSAGE}
    assert stored_files(app) == []


def test_body_over_global_limit_returns_json_413(admin):
    response = post_file(admin, *IMPORT_ENDPOINTS[0], b"0" * (7 * 1024 * 1024))
    assert response.status_code == 413
    assert response.get_json() == {"error": LIMIT_MESSAGE}


@pytest.mark.parametrize(("url", "fields"), IMPORT_ENDPOINTS)
@pytest.mark.parametrize(
    "content",
    [
        b"teks biasa yang diganti nama menjadi .xlsx",
        zip_bytes({"readme.txt": "bukan excel"}),
    ],
    ids=["bukan-zip", "zip-tanpa-workbook"],
)
def test_fake_xlsx_is_rejected_before_storing(app, admin, url, fields, content):
    response = post_file(admin, url, fields, content)
    assert response.status_code == 400
    assert "bukan workbook Excel" in response.get_json()["error"]
    assert stored_files(app) == []


def test_archive_with_huge_uncompressed_size_is_rejected(admin, monkeypatch):
    monkeypatch.setattr(importing, "MAX_XLSX_UNCOMPRESSED_SIZE", 1024)
    response = import_budget(admin, 2026, 1, make_budget_workbook())
    assert response.status_code == 400
    assert "terlalu besar" in response.get_json()["error"]


def test_valid_workbook_under_limit_still_imports(seeded):
    """Regression guard: the new archive check accepts real openpyxl workbooks."""
    assert seeded["stage_id"]

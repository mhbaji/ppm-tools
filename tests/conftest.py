"""Shared fixtures: isolated app instances backed by a temporary SQLite file."""

import sys
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook
from werkzeug.security import generate_password_hash

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app import create_app  # noqa: E402
from app.models import AdminUser  # noqa: E402

ADMIN_USERNAME = "admin-uji"
ADMIN_PASSWORD = "kata-sandi-uji"

BUDGET_HEADERS = [
    "KODE SKPD", "NAMA SKPD",
    "KODE SUB UNIT", "NAMA SUB UNIT",
    "KODE URUSAN", "NAMA URUSAN",
    "KODE BIDANG URUSAN", "NAMA BIDANG URUSAN",
    "KODE PROGRAM", "NAMA PROGRAM",
    "KODE KEGIATAN", "NAMA KEGIATAN",
    "KODE SUB KEGIATAN", "NAMA SUB KEGIATAN",
    "KODE SUMBER DANA", "NAMA SUMBER DANA",
    "KODE REKENING", "NAMA REKENING",
    "NAMA PAKET/KELOMPOK", "PAGU",
]


def budget_row(sub_unit, sub_unit_name, program, subactivity, pagu, package=None):
    """Build one workbook row with fixed affair/activity codes."""
    return [
        "1.01.0.00.0.00.01.0000", "Dinas Pendidikan",
        sub_unit, sub_unit_name,
        "1", "Urusan Wajib",
        "1.01", "Pendidikan",
        program, f"Program {program}",
        f"{program}.2.01", f"Kegiatan {program}",
        subactivity, f"Sub Kegiatan {subactivity}",
        "1.1", "PAD",
        "5.1.02.01.01.0001", "Belanja Alat Tulis Kantor",
        package, pagu,
    ]


DEFAULT_BUDGET_ROWS = [
    budget_row("1.01.0.00.0.00.01.0001", "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 1_000_000, "Paket A"),
    budget_row("1.01.0.00.0.00.01.0001", "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0002", 2_500_000),
    budget_row("1.01.0.00.0.00.01.0002", "Bidang Sekolah Dasar", "1.01.02", "1.01.02.2.01.0001", 4_000_000, "Paket B"),
]


def make_budget_workbook(rows=None) -> bytes:
    """Return an in-memory .xlsx file in the budget import format."""
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(BUDGET_HEADERS)
    for row in rows if rows is not None else DEFAULT_BUDGET_ROWS:
        worksheet.append(row)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


@pytest.fixture
def app(tmp_path):
    """Create an app on an empty temporary database with one active admin."""
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "kunci-uji",
            "DATABASE_PATH": tmp_path / "uji.sqlite3",
            "ADMIN_UPLOAD_DIR": tmp_path / "admin_uploads",
            "REALIZATION_UPLOAD_DIR": tmp_path / "realization_uploads",
            "STUNTING_FILE_DIR": tmp_path / "stunting_files",
        }
    )
    with application.extensions["apbd_session_factory"].begin() as session:
        session.add(
            AdminUser(
                username=ADMIN_USERNAME,
                password_hash=generate_password_hash(ADMIN_PASSWORD),
                is_active=True,
            )
        )
    yield application
    application.extensions["apbd_engine"].dispose()


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_token(test_client) -> str:
    """Fetch (and create if needed) the session CSRF token."""
    return test_client.get("/api/auth/session").get_json()["csrf_token"]


class AdminClient:
    """Wrap a logged-in test client and attach the CSRF header to mutations."""

    def __init__(self, test_client, token):
        self.raw = test_client
        self.token = token

    def get(self, *args, **kwargs):
        return self.raw.get(*args, **kwargs)

    def _send(self, method, *args, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("X-CSRF-Token", self.token)
        return getattr(self.raw, method)(*args, headers=headers, **kwargs)

    def post(self, *args, **kwargs):
        return self._send("post", *args, **kwargs)

    def put(self, *args, **kwargs):
        return self._send("put", *args, **kwargs)

    def patch(self, *args, **kwargs):
        return self._send("patch", *args, **kwargs)

    def delete(self, *args, **kwargs):
        return self._send("delete", *args, **kwargs)


def login(test_client, username=ADMIN_USERNAME, password=ADMIN_PASSWORD):
    token = csrf_token(test_client)
    return test_client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-CSRF-Token": token},
    )


@pytest.fixture
def admin(app):
    test_client = app.test_client()
    response = login(test_client)
    assert response.status_code == 200, response.get_json()
    return AdminClient(test_client, response.get_json()["csrf_token"])


def create_year_and_stage(admin_client, year=2026, code=1, name="Penetapan APBD") -> int:
    """Create a year (if new) and a stage through the admin API; return stage id."""
    response = admin_client.post("/api/admin/years", json={"year": year})
    assert response.status_code in {201, 409}, response.get_json()
    response = admin_client.post(
        "/api/admin/tahapan", json={"code": code, "name": name, "year": year}
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def import_budget(admin_client, year, stage_id, workbook_bytes=None, filename="apbd.xlsx"):
    return admin_client.post(
        "/api/admin/sub-kegiatan/import",
        data={
            "year": str(year),
            "tahapan_id": str(stage_id),
            "file": (BytesIO(workbook_bytes or make_budget_workbook()), filename),
        },
        content_type="multipart/form-data",
    )


@pytest.fixture
def seeded(admin):
    """Year 2026 with one stage holding DEFAULT_BUDGET_ROWS."""
    stage_id = create_year_and_stage(admin)
    response = import_budget(admin, 2026, stage_id)
    assert response.status_code == 201, response.get_json()
    return {"year": 2026, "stage_id": stage_id, "admin": admin}


def pytest_addoption(parser):
    parser.addoption(
        "--update-routes",
        action="store_true",
        help="Rewrite tests/routes_snapshot.txt from the current url_map.",
    )

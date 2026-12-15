"""Impor sub kegiatan: format e-Rekap, hierarki induk, dan realisasi."""

import sqlite3
from io import BytesIO

from openpyxl import Workbook

from app.schema_migration import migrate_v11
from conftest import create_year_and_stage, import_budget

EREKAP_HEADERS = [
    "KODE DAERAH", "NAMA DAERAH", "NO", "KODE SKPD", "NAMA SKPD",
    "KODE UNIT SKPD", "NAMA UNIT SKPD", "KODE URUSAN", "NAMA URUSAN",
    "KODE BIDANG URUSAN", "NAMA BIDANG URUSAN", "KODE PROGRAM", "NAMA PROGRAM",
    "KODE GIAT", "NAMA GIAT", "KODE SUB GIAT", "NAMA SUB GIAT",
    "KODE SRO", "NAMA SRO", "TOTAL ANGGARAN", "TOTAL REALISASI", "SELISIH", "KETERANGAN",
]


def erekap_row(number, subactivity, anggaran, realisasi, *, program="1.01.02", bidang="1.01", note="SUDAH OK"):
    activity = f"{program}.2.01"
    return [
        "33.76", "Kota Tegal", number, "1.01.2.22.0.00.01.0000", "Dinas Pendidikan",
        "1.01.2.22.0.00.01.0000", "Dinas Pendidikan", "1", "Urusan Wajib",
        bidang, "Bidang Pendidikan", program, f"Program {program}",
        activity, f"Kegiatan {activity}", subactivity, f"Sub {subactivity}",
        "5.1.02.02.001.00004", "Honorarium", anggaran, realisasi, anggaran - (realisasi or 0), note,
    ]


def workbook(rows) -> bytes:
    book = Workbook()
    book.active.append(EREKAP_HEADERS)
    for row in rows:
        book.active.append(row)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def query(app, sql):
    engine = app.extensions["apbd_engine"]
    with engine.connect() as connection:
        return connection.exec_driver_sql(sql).fetchall()


def test_erekap_headers_are_accepted_and_realization_saved(app, admin):
    stage = create_year_and_stage(admin)
    rows = [
        erekap_row(1, "1.01.02.2.01.0006", 1_600_000, 400_000),
        erekap_row(2, "1.01.02.2.01.0007", 2_000_000, None),
    ]
    response = import_budget(admin, 2026, stage, workbook(rows))
    assert response.status_code == 201, response.get_json()
    summary = response.get_json()["summary"]
    assert summary["budget_total"] == 3_600_000
    assert summary["realization_total"] == 400_000
    assert summary["rows_with_realization"] == 1
    assert summary["warnings"] == []
    stored = query(app, "SELECT budget, realization, remark FROM budget_details ORDER BY id")
    assert stored == [(1_600_000, 400_000, "SUDAH OK"), (2_000_000, None, "SUDAH OK")]


def test_parent_columns_are_filled(app, admin):
    stage = create_year_and_stage(admin)
    rows = [erekap_row(1, "1.01.02.2.01.0006", 10, 5)]
    assert import_budget(admin, 2026, stage, workbook(rows)).status_code == 201
    chain = query(
        app,
        "SELECT a.code, f.code, p.code, k.code, s.code FROM subactivities s "
        "JOIN activities k ON s.activity_id = k.id JOIN programs p ON k.program_id = p.id "
        "JOIN affair_fields f ON p.affair_field_id = f.id JOIN affairs a ON f.affair_id = a.id",
    )
    assert chain == [("1", "1.01", "1.01.02", "1.01.02.2.01", "1.01.02.2.01.0006")]


def test_conflicting_parent_is_rejected_with_row_numbers(admin):
    stage = create_year_and_stage(admin)
    # Program yang sama berada di bawah dua bidang urusan berbeda.
    rows = [
        erekap_row(1, "1.01.02.2.01.0006", 10, 5, bidang="1.01"),
        erekap_row(2, "1.01.02.2.01.0007", 10, 5, bidang="1.02"),
    ]
    response = import_budget(admin, 2026, stage, workbook(rows))
    assert response.status_code == 400
    message = response.get_json()["error"]
    assert "Hierarki kode tidak konsisten" in message
    assert "1.01.02" in message and "baris 2" in message and "baris 3" in message


def test_realization_above_budget_gives_warning(admin):
    stage = create_year_and_stage(admin)
    rows = [erekap_row(1, "1.01.02.2.01.0006", 100, 150)]
    response = import_budget(admin, 2026, stage, workbook(rows))
    assert response.status_code == 201
    assert any("lebih besar dari anggaran" in item for item in response.get_json()["summary"]["warnings"])


def test_standard_headers_still_work_without_realization(seeded):
    # Berkas format lama (tanpa kolom realisasi) tetap terimpor; realisasi kosong.
    summary_rows = seeded["admin"].get("/api/admin/sub-kegiatan/summary?year=2026&tahapan_id=%d" % seeded["stage_id"])
    assert summary_rows.status_code == 200


def test_migrate_v11_backfills_parents_from_codes(tmp_path):
    path = tmp_path / "v10.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE affairs (id INTEGER PRIMARY KEY, year_id INT, code TEXT, name TEXT);
            CREATE TABLE affair_fields (id INTEGER PRIMARY KEY, year_id INT, code TEXT, name TEXT);
            CREATE TABLE programs (id INTEGER PRIMARY KEY, year_id INT, code TEXT, name TEXT);
            CREATE TABLE activities (id INTEGER PRIMARY KEY, year_id INT, code TEXT, name TEXT);
            CREATE TABLE subactivities (id INTEGER PRIMARY KEY, year_id INT, code TEXT, name TEXT);
            CREATE TABLE budget_details (id INTEGER PRIMARY KEY, budget INT);
            INSERT INTO affairs VALUES (1, 1, '1', 'U'), (2, 2, '1', 'U');
            INSERT INTO affair_fields VALUES (1, 1, '1.01', 'B'), (2, 2, '1.01', 'B');
            INSERT INTO programs VALUES (1, 1, '1.01.02', 'P'), (2, 1, '9.99.99', 'Yatim');
            INSERT INTO activities VALUES (1, 1, '1.01.02.2.01', 'K');
            INSERT INTO subactivities VALUES (1, 1, '1.01.02.2.01.0006', 'S');
            """
        )
        migrate_v11(db)
        migrate_v11(db)  # aman dijalankan ulang
        assert db.execute("SELECT affair_id FROM affair_fields ORDER BY id").fetchall() == [(1,), (2,)]
        assert db.execute("SELECT affair_field_id FROM programs ORDER BY id").fetchall() == [(1,), (None,)]
        assert db.execute("SELECT program_id FROM activities").fetchall() == [(1,)]
        assert db.execute("SELECT activity_id FROM subactivities").fetchall() == [(1,)]
        columns = {row[1] for row in db.execute("PRAGMA table_info(budget_details)")}
        assert {"realization", "remark"} <= columns


def test_warns_when_import_without_packages_replaces_package_rows(seeded):
    rows = [erekap_row(1, "1.01.02.2.01.0006", 10, 5)]
    response = import_budget(seeded["admin"], 2026, seeded["stage_id"], workbook(rows))
    assert response.status_code == 201
    warnings = response.get_json()["summary"]["warnings"]
    assert any("paket/kelompok" in item for item in warnings)

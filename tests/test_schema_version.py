"""Versi skema: DB baru, DB lama tanpa versi, dan migrasi bernomor sekali jalan."""

import sqlite3

import pytest

import app.schema_migration as schema_migration
from app.schema_migration import LATEST_SCHEMA_VERSION, get_schema_version
from conftest import create_app


def boot(path):
    application = create_app({"SECRET_KEY": "x", "DATABASE_PATH": path})
    application.extensions["apbd_engine"].dispose()
    return application


def indexes(path, table):
    with sqlite3.connect(path) as connection:
        return {row[1] for row in connection.execute(f'PRAGMA index_list("{table}")')}


def test_fresh_database_is_stamped_latest(tmp_path):
    path = tmp_path / "baru.sqlite3"
    boot(path)
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION


def test_unversioned_database_runs_legacy_once(tmp_path, monkeypatch):
    path = tmp_path / "lama.sqlite3"
    boot(path)
    with sqlite3.connect(path) as connection:  # tiru DB sebelum Tahap 7
        connection.execute("DROP TABLE schema_version")
        connection.execute("DROP INDEX IF EXISTS uq_tagging_types_code_year")
    calls = []
    original = schema_migration.run_legacy_migrations
    monkeypatch.setattr(
        "app.run_legacy_migrations", lambda p: (calls.append(p), original(p))
    )
    boot(path)
    assert calls == [path]
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION
    assert "uq_tagging_types_code_year" in indexes(path, "tagging_types")
    boot(path)
    assert len(calls) == 1  # versi sudah tercatat: fungsi lama tidak jalan lagi


def test_numbered_migration_runs_once_and_rolls_back_on_error(tmp_path, monkeypatch):
    path = tmp_path / "vnext.sqlite3"
    next_version = LATEST_SCHEMA_VERSION + 1
    boot(path)
    runs = []

    def failing(connection):
        connection.execute("CREATE INDEX ix_uji_vnext ON years (name)")
        raise RuntimeError("gagal di tengah")

    monkeypatch.setattr(
        schema_migration, "MIGRATIONS", schema_migration.MIGRATIONS + ((next_version, failing),)
    )
    with pytest.raises(RuntimeError):
        boot(path)
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION
    assert "ix_uji_vnext" not in indexes(path, "years")  # rollback utuh

    def working(connection):
        runs.append(1)
        connection.execute("CREATE INDEX ix_uji_vnext ON years (name)")

    monkeypatch.setattr(
        schema_migration, "MIGRATIONS", schema_migration.MIGRATIONS[:-1] + ((next_version, working),)
    )
    boot(path)
    boot(path)
    assert runs == [1]
    assert get_schema_version(path) == next_version
    assert "ix_uji_vnext" in indexes(path, "years")


def test_v6_removes_legacy_subtagging_leftovers(tmp_path):
    path = tmp_path / "asli.sqlite3"
    boot(path)
    with sqlite3.connect(path) as connection:  # tiru sisa aplikasi lama di DB `_asli_`
        connection.execute(
            "CREATE TABLE subtagging_types (id INTEGER PRIMARY KEY, "
            "tagging_type_id INTEGER NOT NULL, name TEXT NOT NULL)"
        )
        connection.execute("ALTER TABLE subactivity_taggings ADD COLUMN subtagging TEXT")
        connection.execute("UPDATE schema_version SET version = 5")
    boot(path)
    with sqlite3.connect(path) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        columns = {row[1] for row in connection.execute('PRAGMA table_info("subactivity_taggings")')}
    assert "subtagging_types" not in tables
    if sqlite3.sqlite_version_info >= (3, 35, 0):
        assert "subtagging" not in columns
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION


def test_v7_adds_stunting_region_unit_code(tmp_path):
    """DB yang tabel stunting-nya dibuat sebelum v7 mendapat kolom unit_code; data lama tetap."""
    path = tmp_path / "v6.sqlite3"
    boot(path)
    with sqlite3.connect(path) as connection:
        connection.execute("ALTER TABLE stunting_regions DROP COLUMN unit_code")
        connection.execute("UPDATE schema_version SET version = 6")
        count = connection.execute("SELECT count(*) FROM stunting_regions").fetchone()[0]
    boot(path)
    with sqlite3.connect(path) as connection:
        columns = {row[1] for row in connection.execute('PRAGMA table_info("stunting_regions")')}
        assert connection.execute("SELECT count(*) FROM stunting_regions").fetchone()[0] == count == 31
    assert "unit_code" in columns
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION


V7_REPORTS = """CREATE TABLE stunting_reports (
    id INTEGER NOT NULL, source TEXT NOT NULL, period_type TEXT NOT NULL, year INTEGER NOT NULL,
    period INTEGER NOT NULL, scope_region_id INTEGER, source_title TEXT, data_pulled_at DATETIME,
    row_count INTEGER DEFAULT 0 NOT NULL, note TEXT, created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL, PRIMARY KEY (id),
    CONSTRAINT ck_stunting_reports_source CHECK (source IN ('nutrition_monthly', 'bangda_targets', 'bangda_support', 'bangda_services')),
    CONSTRAINT ck_stunting_reports_period_type CHECK (period_type IN ('month', 'semester')),
    CONSTRAINT ck_stunting_reports_period CHECK ((period_type = 'month' AND period BETWEEN 1 AND 12) OR (period_type = 'semester' AND period BETWEEN 1 AND 2)),
    FOREIGN KEY(scope_region_id) REFERENCES stunting_regions (id) ON DELETE RESTRICT)"""


V7_FILES = """CREATE TABLE stunting_files (
    id INTEGER NOT NULL, report_id INTEGER, role TEXT NOT NULL, category TEXT, title TEXT NOT NULL,
    year INTEGER, original_filename TEXT NOT NULL, stored_path TEXT NOT NULL, mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, is_public BOOLEAN DEFAULT 0 NOT NULL,
    is_current BOOLEAN DEFAULT 1 NOT NULL, uploaded_by INTEGER, uploaded_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_stunting_files_role CHECK (role IN ('source_data', 'official_pdf', 'document')),
    FOREIGN KEY(report_id) REFERENCES stunting_reports (id) ON DELETE CASCADE, UNIQUE (stored_path),
    FOREIGN KEY(uploaded_by) REFERENCES admin_users (id) ON DELETE SET NULL)"""


def make_v7_thematic(path):
    """DB bentuk v7: tabel tematik lama berisi laporan, angka, file, dan pengaturan anggaran."""
    boot(path)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE stunting_reports")
        connection.execute(V7_REPORTS)
        connection.execute(
            "CREATE UNIQUE INDEX uq_stunting_reports_scope ON stunting_reports "
            "(source, year, period, coalesce(scope_region_id, 0))"
        )
        connection.execute("DROP TABLE stunting_files")
        connection.execute(V7_FILES)
        connection.execute("DROP TABLE stunting_budget_taggings")
        connection.execute(
            "CREATE TABLE stunting_budget_taggings (id INTEGER NOT NULL, year INTEGER NOT NULL, "
            "tagging_type_id INTEGER NOT NULL, PRIMARY KEY (id), UNIQUE (year), "
            "FOREIGN KEY(tagging_type_id) REFERENCES tagging_types (id) ON DELETE CASCADE)"
        )
        connection.execute(
            "INSERT INTO stunting_reports (id, source, period_type, year, period, created_at, updated_at) "
            "VALUES (5, 'nutrition_monthly', 'month', 2026, 2, '2026-03-01', '2026-03-01')"
        )
        village = connection.execute("SELECT id FROM stunting_regions WHERE level = 'village' LIMIT 1").fetchone()[0]
        connection.execute(
            "INSERT INTO stunting_values (report_id, region_id, metric_code, value) VALUES (5, ?, 'measured', 10)",
            (village,),
        )
        connection.execute(
            "INSERT INTO stunting_files (report_id, role, title, original_filename, stored_path, mime_type, "
            "size_bytes, sha256, uploaded_at) VALUES (5, 'official_pdf', 'Feb', 'a.pdf', '2026/a.pdf', "
            "'application/pdf', 1, 'x', '2026-03-01')"
        )
        connection.execute("UPDATE schema_version SET version = 7")


def test_v8_makes_thematic_tables_multi_module(tmp_path):
    path = tmp_path / "v7.sqlite3"
    make_v7_thematic(path)
    boot(path)
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        assert connection.execute("SELECT count(*) FROM stunting_values WHERE report_id = 5").fetchone()[0] == 1
        assert connection.execute("SELECT module FROM stunting_files").fetchall() == [("stunting",)]
        assert "uq_stunting_reports_scope" in {row[1] for row in connection.execute('PRAGMA index_list("stunting_reports")')}
        # Periode triwulan dan sumber kemiskinan kini diterima.
        connection.execute(
            "INSERT INTO stunting_reports (source, period_type, year, period, created_at, updated_at) "
            "VALUES ('poverty_bnba', 'quarter', 2026, 4, '2026-12-01', '2026-12-01')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO stunting_reports (source, period_type, year, period, created_at, updated_at) "
                "VALUES ('poverty_bnba', 'quarter', 2026, 5, '2026-12-01', '2026-12-01')"
            )
        # Pengaturan anggaran unik per (modul, tahun); CASCADE dari laporan ke angka & file tetap jalan.
        tagging = connection.execute("SELECT id FROM tagging_types LIMIT 1").fetchone()
        if tagging:
            connection.execute("INSERT INTO stunting_budget_taggings (module, year, tagging_type_id) VALUES ('stunting', 2026, ?)", tagging)
            connection.execute("INSERT INTO stunting_budget_taggings (module, year, tagging_type_id) VALUES ('poverty', 2026, ?)", tagging)
        connection.execute("DELETE FROM stunting_reports WHERE id = 5")
        assert connection.execute("SELECT count(*) FROM stunting_values").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM stunting_files").fetchone()[0] == 0


def test_v9_allows_neutral_polarity(tmp_path):
    path = tmp_path / "v8.sqlite3"
    boot(path)
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DROP TABLE development_indicators")
        connection.execute(
            "CREATE TABLE development_indicators (id INTEGER NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, "
            "unit_id INTEGER NOT NULL, level TEXT NOT NULL, department_code TEXT, program_code TEXT, "
            "polarity TEXT DEFAULT 'positif' NOT NULL, definition TEXT, data_source TEXT, created_at DATETIME NOT NULL, "
            "updated_at DATETIME NOT NULL, PRIMARY KEY (id), "
            "CONSTRAINT ck_development_indicators_level CHECK (level IN ('daerah', 'perangkat_daerah', 'program')), "
            "CONSTRAINT ck_development_indicators_polarity CHECK (polarity IN ('positif', 'negatif')), "
            "UNIQUE (code), FOREIGN KEY(unit_id) REFERENCES units (id))"
        )
        connection.execute("INSERT INTO units (id, name) VALUES (1, 'Indeks')")
        connection.execute(
            "INSERT INTO development_indicators (id, code, name, unit_id, level, polarity, created_at, updated_at) "
            "VALUES (7, 'X-1', 'Uji', 1, 'daerah', 'negatif', '2026-01-01', '2026-01-01')"
        )
        connection.execute("UPDATE schema_version SET version = 8")
    boot(path)
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT polarity FROM development_indicators WHERE id = 7").fetchone() == ("negatif",)
        connection.execute(
            "INSERT INTO development_indicators (code, name, unit_id, level, polarity, created_at, updated_at) "
            "VALUES ('X-2', 'Netral', 1, 'daerah', 'netral', '2026-01-01', '2026-01-01')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO development_indicators (code, name, unit_id, level, polarity, created_at, updated_at) "
                "VALUES ('X-3', 'Salah', 1, 'daerah', 'acak', '2026-01-01', '2026-01-01')"
            )

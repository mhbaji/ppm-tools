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

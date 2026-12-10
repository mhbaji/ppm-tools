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
    path = tmp_path / "v6.sqlite3"
    boot(path)
    runs = []

    def failing(connection):
        connection.execute("CREATE INDEX ix_uji_v6 ON years (name)")
        raise RuntimeError("gagal di tengah")

    monkeypatch.setattr(
        schema_migration, "MIGRATIONS", schema_migration.MIGRATIONS + ((6, failing),)
    )
    with pytest.raises(RuntimeError):
        boot(path)
    assert get_schema_version(path) == LATEST_SCHEMA_VERSION
    assert "ix_uji_v6" not in indexes(path, "years")  # rollback utuh

    def working(connection):
        runs.append(1)
        connection.execute("CREATE INDEX ix_uji_v6 ON years (name)")

    monkeypatch.setattr(
        schema_migration, "MIGRATIONS", schema_migration.MIGRATIONS[:-1] + ((6, working),)
    )
    boot(path)
    boot(path)
    assert runs == [1]
    assert get_schema_version(path) == 6
    assert "ix_uji_v6" in indexes(path, "years")

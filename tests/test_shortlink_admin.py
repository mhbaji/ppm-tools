"""Destination filtering and admin control over public shortlinks."""

import sqlite3
from datetime import timedelta

import pytest

import app.routes.public.shortlinks as public_routes
from conftest import create_app


@pytest.fixture
def clock(monkeypatch):
    state = {"now": 1_800_000_000}
    monkeypatch.setattr(public_routes, "_shortlink_timestamp", lambda: state["now"])
    return state


def create_public(client, clock, alias, target="https://example.com/x"):
    token = client.get("/api/shortlinks/form-token").get_json()["form_token"]
    clock["now"] += 5
    return client.post("/api/shortlinks", json={
        "form_token": token, "alias": alias, "title": "Uji", "target_url": target})


BLOCKED_TARGETS = [
    "http://127.0.0.1/",
    "http://localhost:8000/",
    "http://192.168.1.10/admin",
    "http://10.0.0.1/",
    "http://[::1]/",
    "http://169.254.169.254/latest",
    "http://2130706433/",
    "https://user:pass@example.com/",
    "https://localhost/s/lain",
    "javascript:alert(1)",
    "https://example.com/" + "a" * 2050,
]


@pytest.mark.parametrize("target", BLOCKED_TARGETS)
def test_public_rejects_unsafe_destinations(client, clock, target):
    response = create_public(client, clock, "tujuan-buruk", target)
    assert response.status_code == 400


@pytest.mark.parametrize("target", BLOCKED_TARGETS)
def test_admin_rejects_unsafe_destinations(admin, target):
    response = admin.post("/api/admin/shortlinks", json={"alias": "tujuan-buruk", "title": "x", "target_url": target})
    assert response.status_code == 400


def test_rejects_links_back_to_own_site(app, client, clock):
    app.config["PUBLIC_HOSTS"] = ["ppm.contoh.go.id"]
    response = create_public(client, clock, "berantai", "https://ppm.contoh.go.id/s/lain")
    assert response.status_code == 400
    assert "situs ini" in response.get_json()["error"]


def test_admin_edit_also_filters_destination(admin):
    created = admin.post("/api/admin/shortlinks", json={"alias": "edit-uji", "title": "x", "target_url": "https://example.com"})
    link_id = created.get_json()["shortlink"]["id"]
    response = admin.patch(f"/api/admin/shortlinks/{link_id}", json={"target_url": "http://10.1.1.1/"})
    assert response.status_code == 400


def test_source_recorded_filtered_and_summarized(client, admin, clock):
    assert create_public(client, clock, "dari-publik").status_code == 201
    admin.post("/api/admin/shortlinks", json={"alias": "dari-admin", "title": "x", "target_url": "https://example.com"})

    everything = admin.get("/api/admin/shortlinks").get_json()["items"]
    assert {item["alias"]: item["created_source"] for item in everything} == {
        "dari-publik": "public", "dari-admin": "admin"}
    public_only = admin.get("/api/admin/shortlinks?source=public").get_json()
    assert [item["alias"] for item in public_only["items"]] == ["dari-publik"]
    assert public_only["total"] == 1
    assert admin.get("/api/admin/shortlinks?source=lain").status_code == 400

    summary = admin.get("/api/admin/shortlinks/summary").get_json()
    assert summary["public_last_24h"] == 1
    assert summary["public_last_7d"] == 1
    assert summary["total"] == 2


def test_admin_can_disable_public_shortlink(client, admin, clock):
    link_id = create_public(client, clock, "nonaktifkan").get_json()["shortlink"]["id"]
    assert admin.patch(f"/api/admin/shortlinks/{link_id}/status", json={"is_active": False}).status_code == 200
    assert client.get("/s/nonaktifkan").status_code == 404


def test_migration_adds_created_source_to_existing_database(tmp_path):
    database_path = tmp_path / "lama.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute(
        "CREATE TABLE short_links (id INTEGER PRIMARY KEY AUTOINCREMENT, alias TEXT NOT NULL, "
        "title TEXT NOT NULL, target_url TEXT NOT NULL, is_active BOOLEAN NOT NULL DEFAULT 1, "
        "expires_at DATETIME, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
    )
    connection.execute(
        "INSERT INTO short_links (alias, title, target_url, created_at, updated_at) "
        "VALUES ('lama', 'Lama', 'https://example.com', '2026-01-01', '2026-01-01')"
    )
    connection.commit()
    connection.close()

    application = create_app({"SECRET_KEY": "x", "DATABASE_PATH": database_path})
    application.extensions["apbd_engine"].dispose()
    connection = sqlite3.connect(database_path)
    try:
        assert connection.execute("SELECT alias, created_source FROM short_links").fetchall() == [("lama", "admin")]
    finally:
        connection.close()

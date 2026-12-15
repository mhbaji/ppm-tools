"""Authentication, session, and CSRF protection for admin endpoints."""

from conftest import ADMIN_USERNAME, csrf_token, login


def test_session_issues_csrf_token_for_anonymous(client):
    body = client.get("/api/auth/session").get_json()
    assert body["authenticated"] is False
    assert body["csrf_token"]


def test_login_success_rotates_csrf_token(client):
    before = csrf_token(client)
    response = login(client)
    assert response.status_code == 200
    body = response.get_json()
    assert body == {"authenticated": True, "username": ADMIN_USERNAME, "csrf_token": body["csrf_token"]}
    assert body["csrf_token"] != before
    assert client.get("/api/auth/session").get_json()["authenticated"] is True


def test_login_wrong_password_and_unknown_user_share_message(client):
    wrong = login(client, password="salah")
    unknown = login(client, username="tidak-ada")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.get_json() == unknown.get_json()


def test_login_requires_csrf(client):
    response = client.post(
        "/api/auth/login",
        json={"username": ADMIN_USERNAME, "password": "x"},
    )
    assert response.status_code == 403


def test_admin_endpoint_requires_login(client):
    assert client.get("/api/admin/years").status_code == 401


def test_admin_mutation_requires_csrf(admin):
    response = admin.raw.post("/api/admin/years", json={"year": 2030})
    assert response.status_code == 403
    response = admin.post("/api/admin/years", json={"year": 2030}, headers={"X-CSRF-Token": "palsu"})
    assert response.status_code == 403
    assert admin.post("/api/admin/years", json={"year": 2030}).status_code == 201


def test_admin_and_auth_responses_are_not_cached(admin):
    assert admin.get("/api/admin/years").headers["Cache-Control"] == "no-store"
    assert admin.get("/api/auth/session").headers["Cache-Control"] == "no-store"


def test_logout_clears_session(admin):
    assert admin.post("/api/auth/logout").status_code == 200
    assert admin.get("/api/admin/years").status_code == 401


def _shift_clock(monkeypatch, seconds):
    from app.routes import common

    base = common.now_ts()
    monkeypatch.setattr(common, "now_ts", lambda: base + seconds)


def test_session_reports_idle_limit(admin):
    body = admin.get("/api/auth/session").get_json()
    assert body["idle_seconds"] == 3600
    assert 3590 <= body["expires_in"] <= 3600


def test_admin_session_expires_after_idle(admin, monkeypatch):
    assert admin.get("/api/admin/years").status_code == 200
    _shift_clock(monkeypatch, 3600 + 5)
    response = admin.get("/api/admin/years")
    assert response.status_code == 401
    assert response.get_json()["expired"] is True
    assert admin.get("/api/auth/session").get_json()["authenticated"] is False


def test_activity_keeps_session_alive(admin, monkeypatch):
    _shift_clock(monkeypatch, 3000)
    assert admin.post("/api/auth/keepalive").status_code == 200
    # Hitungan idle dimulai ulang: 3000 + 3000 detik masih di bawah 60 menit sejak keepalive.
    from app.routes import common

    base = common.now_ts()
    monkeypatch.setattr(common, "now_ts", lambda: base + 3000)
    assert admin.get("/api/admin/years").status_code == 200


def test_session_hard_limit_even_when_active(admin, monkeypatch, app):
    app.config["ADMIN_SESSION_HOURS"] = 1
    from app.routes import common

    start = common.now_ts()
    for step in (1800, 3500):
        monkeypatch.setattr(common, "now_ts", lambda step=step: start + step)
        assert admin.post("/api/auth/keepalive").status_code == 200
    monkeypatch.setattr(common, "now_ts", lambda: start + 3700)
    assert admin.post("/api/auth/keepalive").status_code == 401


def test_keepalive_requires_login(client):
    token = csrf_token(client)
    response = client.post("/api/auth/keepalive", headers={"X-CSRF-Token": token})
    assert response.status_code == 401

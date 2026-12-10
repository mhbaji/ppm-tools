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

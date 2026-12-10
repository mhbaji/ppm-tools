"""Public shortlink creation (anti-bot checks) and redirect behaviour."""

from datetime import datetime, timedelta

import pytest

from app.models import ShortLink, ShortLinkClick
import app.routes.public.shortlinks as public_routes


@pytest.fixture
def clock(monkeypatch):
    """Controllable replacement for the shortlink form clock (seconds)."""
    state = {"now": 1_800_000_000}
    monkeypatch.setattr(public_routes, "_shortlink_timestamp", lambda: state["now"])
    return state


def form_token(client):
    return client.get("/api/shortlinks/form-token").get_json()["form_token"]


def payload(token, alias="contoh-1", **extra):
    body = {"form_token": token, "alias": alias, "title": "Contoh", "target_url": "https://example.com/a"}
    body.update(extra)
    return body


def test_create_and_redirect(client, clock):
    token = form_token(client)
    clock["now"] += 5
    response = client.post("/api/shortlinks", json=payload(token))
    assert response.status_code == 201, response.get_json()
    redirect = client.get("/s/contoh-1")
    assert redirect.status_code == 302
    assert redirect.headers["Location"] == "https://example.com/a"
    assert redirect.headers["Cache-Control"] == "no-store"


def test_redirect_counts_clicks(app, client, clock):
    token = form_token(client)
    clock["now"] += 5
    client.post("/api/shortlinks", json=payload(token))
    client.get("/s/contoh-1")
    client.get("/s/contoh-1")
    with app.extensions["apbd_session_factory"]() as session:
        assert session.query(ShortLinkClick).one().click_count == 2


def test_rejects_submission_faster_than_minimum(client, clock):
    token = form_token(client)
    response = client.post("/api/shortlinks", json=payload(token))
    assert response.status_code == 400


def test_rejects_honeypot(client, clock):
    token = form_token(client)
    clock["now"] += 5
    response = client.post("/api/shortlinks", json=payload(token, website="spam"))
    assert response.status_code == 400


def test_rejects_token_from_other_session(app, client, clock):
    token = form_token(client)
    clock["now"] += 5
    other = app.test_client()
    other.get("/api/shortlinks/form-token")
    assert other.post("/api/shortlinks", json=payload(token)).status_code == 400


def test_token_cannot_be_reused(client, clock):
    token = form_token(client)
    clock["now"] += 5
    assert client.post("/api/shortlinks", json=payload(token)).status_code == 201
    assert client.post("/api/shortlinks", json=payload(token, alias="contoh-2")).status_code == 400


@pytest.mark.parametrize(
    "changes",
    [
        {"alias": "AB"},
        {"alias": "Huruf-Besar"},
        {"title": ""},
        {"target_url": "javascript:alert(1)"},
        {"target_url": "ftp://example.com"},
    ],
)
def test_rejects_invalid_fields(client, clock, changes):
    token = form_token(client)
    clock["now"] += 5
    assert client.post("/api/shortlinks", json=payload(token, **changes)).status_code == 400


def test_rejects_duplicate_alias(client, clock):
    token = form_token(client)
    clock["now"] += 5
    assert client.post("/api/shortlinks", json=payload(token)).status_code == 201
    token = form_token(client)
    clock["now"] += 5
    assert client.post("/api/shortlinks", json=payload(token)).status_code == 409


def test_per_session_limit(app, client, clock):
    app.config.update(SHORTLINK_LIMIT_HOUR=100, SHORTLINK_LIMIT_DAY=100)
    for index in range(10):
        token = form_token(client)
        clock["now"] += 5
        response = client.post("/api/shortlinks", json=payload(token, alias=f"batas-{index}"))
        assert response.status_code == 201, response.get_json()
    token = form_token(client)
    clock["now"] += 5
    assert client.post("/api/shortlinks", json=payload(token, alias="batas-x")).status_code == 429


def add_link(app, alias, *, active=True, expires_at=None):
    now = datetime.now()
    with app.extensions["apbd_session_factory"].begin() as session:
        session.add(ShortLink(alias=alias, title="t", target_url="https://example.com", is_active=active,
                              expires_at=expires_at, created_at=now, updated_at=now))


def test_redirect_missing_inactive_and_expired(app, client):
    add_link(app, "nonaktif", active=False)
    add_link(app, "lewat", expires_at=datetime.utcnow() - timedelta(days=1))
    assert client.get("/s/tidak-ada").status_code == 404
    assert client.get("/s/nonaktif").status_code == 404
    assert client.get("/s/lewat").status_code == 410

"""Server-side rate limits shared across workers (stored in SQLite, keyed by hashed IP)."""

from datetime import datetime, timedelta

import pytest

import app.routes.common as common
import app.routes.public.shortlinks as public_routes
from app.models import RateLimitBucket
from conftest import ADMIN_PASSWORD, ADMIN_USERNAME, create_app, csrf_token


def client_from(app, ip, headers=None):
    test_client = app.test_client()
    test_client.environ_base["REMOTE_ADDR"] = ip
    if headers:
        test_client.environ_base.update(
            {f"HTTP_{name.upper().replace('-', '_')}": value for name, value in headers.items()}
        )
    return test_client


def attempt_login(test_client, username=ADMIN_USERNAME, password="salah"):
    token = csrf_token(test_client)
    return test_client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-CSRF-Token": token},
    )


@pytest.fixture
def clock(monkeypatch):
    """Shared controllable clock for form tokens and rate-limit windows."""
    state = {"now": datetime(2027, 3, 1, 10, 0, 0)}
    monkeypatch.setattr(common, "_utc_now", lambda: state["now"])
    monkeypatch.setattr(
        public_routes, "_shortlink_timestamp", lambda: int(state["now"].timestamp())
    )
    return state


# ---------- login ----------

def test_login_blocked_after_five_failures_per_ip(app, clock):
    caller = client_from(app, "203.0.113.10")
    for _ in range(5):
        assert attempt_login(caller).status_code == 401
    blocked = attempt_login(caller, password=ADMIN_PASSWORD)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert "Terlalu banyak percobaan login" in blocked.get_json()["error"]


def test_login_limit_is_per_ip(app, clock):
    for _ in range(5):
        attempt_login(client_from(app, "203.0.113.10"))
    assert attempt_login(client_from(app, "203.0.113.11"), password=ADMIN_PASSWORD).status_code == 200


def test_login_limit_window_expires(app, clock):
    caller = client_from(app, "203.0.113.10")
    for _ in range(5):
        attempt_login(caller)
    assert attempt_login(caller).status_code == 429
    clock["now"] += timedelta(minutes=16)
    assert attempt_login(caller, password=ADMIN_PASSWORD).status_code == 200


def test_login_limit_per_username_across_ips(app, clock):
    for index in range(20):
        assert attempt_login(client_from(app, f"198.51.100.{index}")).status_code == 401
    response = attempt_login(client_from(app, "198.51.100.200"), password=ADMIN_PASSWORD)
    assert response.status_code == 429


def test_successful_login_does_not_reset_ip_failures(app, clock):
    caller = client_from(app, "203.0.113.10")
    for _ in range(4):
        attempt_login(caller)
    assert attempt_login(caller, password=ADMIN_PASSWORD).status_code == 200
    assert attempt_login(caller).status_code == 401
    assert attempt_login(caller).status_code == 429


def test_rate_limit_rows_store_hashes_not_ips(app, clock):
    attempt_login(client_from(app, "203.0.113.77"))
    with app.extensions["apbd_session_factory"]() as session:
        keys = [row.key_hash for row in session.query(RateLimitBucket).all()]
    assert keys and all("203.0.113.77" not in key and len(key) == 64 for key in keys)


def test_limits_are_shared_between_app_instances(app, tmp_path, clock):
    """Two Gunicorn workers = two app objects on the same SQLite file."""
    second_worker = create_app({"SECRET_KEY": app.config["SECRET_KEY"], "DATABASE_PATH": app.config["DATABASE_PATH"]})
    try:
        for index in range(5):
            worker = app if index % 2 else second_worker
            attempt_login(client_from(worker, "203.0.113.10"))
        assert attempt_login(client_from(app, "203.0.113.10"), password=ADMIN_PASSWORD).status_code == 429
    finally:
        second_worker.extensions["apbd_engine"].dispose()


# ---------- client IP behind Cloudflare Tunnel ----------

def test_cf_header_ignored_without_trusted_proxy(app, clock):
    for index in range(5):
        attempt_login(client_from(app, "127.0.0.1", {"CF-Connecting-IP": f"192.0.2.{index}"}))
    blocked = attempt_login(client_from(app, "127.0.0.1", {"CF-Connecting-IP": "192.0.2.99"}))
    assert blocked.status_code == 429


def test_cf_header_used_from_loopback_when_trusted(app, clock):
    app.config["TRUSTED_PROXY"] = "cloudflare"
    for _ in range(5):
        attempt_login(client_from(app, "127.0.0.1", {"CF-Connecting-IP": "192.0.2.1"}))
    other_visitor = client_from(app, "127.0.0.1", {"CF-Connecting-IP": "192.0.2.2"})
    assert attempt_login(other_visitor, password=ADMIN_PASSWORD).status_code == 200


def test_cf_header_ignored_from_non_loopback_even_when_trusted(app, clock):
    """Direct hits on 0.0.0.0-bound Gunicorn must not be able to spoof the header."""
    app.config["TRUSTED_PROXY"] = "cloudflare"
    for index in range(5):
        attempt_login(client_from(app, "203.0.113.5", {"CF-Connecting-IP": f"192.0.2.{index}"}))
    spoofed = client_from(app, "203.0.113.5", {"CF-Connecting-IP": "192.0.2.50"})
    assert attempt_login(spoofed).status_code == 429


def test_invalid_cf_header_falls_back_to_remote_addr(app):
    app.config["TRUSTED_PROXY"] = "cloudflare"
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                  headers={"CF-Connecting-IP": "bukan-ip"}):
        assert common.client_ip() == "127.0.0.1"


def test_ipv6_grouped_by_64():
    assert common.rate_limit_subject("2001:db8:1:2::a") == common.rate_limit_subject("2001:db8:1:2:ffff::1")
    assert common.rate_limit_subject("2001:db8:1:3::a") != common.rate_limit_subject("2001:db8:1:2::a")
    assert common.rate_limit_subject("192.0.2.1") == "192.0.2.1"


def test_unknown_trusted_proxy_value_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        create_app({"SECRET_KEY": "x", "DATABASE_PATH": tmp_path / "x.sqlite3", "TRUSTED_PROXY": "nginx"})


# ---------- public shortlinks ----------

def create_public(test_client, clock, alias):
    token = test_client.get("/api/shortlinks/form-token").get_json()["form_token"]
    clock["now"] += timedelta(seconds=5)
    return test_client.post("/api/shortlinks", json={
        "form_token": token, "alias": alias, "title": "Uji", "target_url": "https://example.com/x",
    })


def test_shortlink_ip_hourly_limit_survives_new_session(app, clock):
    for index in range(5):
        assert create_public(client_from(app, "203.0.113.20"), clock, f"jam-{index}").status_code == 201
    fresh_session = client_from(app, "203.0.113.20")  # cookie dibuang = sesi baru
    blocked = create_public(fresh_session, clock, "jam-x")
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    assert create_public(client_from(app, "203.0.113.21"), clock, "jam-lain").status_code == 201


def test_shortlink_ip_daily_limit(app, clock):
    app.config["SHORTLINK_LIMIT_HOUR"] = 100
    app.config["SHORTLINK_LIMIT_DAY"] = 3
    for index in range(3):
        assert create_public(client_from(app, "203.0.113.30"), clock, f"hari-{index}").status_code == 201
    clock["now"] += timedelta(hours=2)
    assert create_public(client_from(app, "203.0.113.30"), clock, "hari-x").status_code == 429


def test_shortlink_global_daily_brake(app, clock):
    app.config["SHORTLINK_LIMIT_GLOBAL_DAY"] = 2
    assert create_public(client_from(app, "192.0.2.1"), clock, "global-1").status_code == 201
    assert create_public(client_from(app, "192.0.2.2"), clock, "global-2").status_code == 201
    blocked = create_public(client_from(app, "192.0.2.3"), clock, "global-3")
    assert blocked.status_code == 429
    assert blocked.get_json()["error"] == "Pembuatan shortlink sedang dibatasi, coba lagi besok."


def test_failed_shortlink_attempts_do_not_consume_quota(app, clock):
    caller = client_from(app, "203.0.113.40")
    for _ in range(6):
        token = caller.get("/api/shortlinks/form-token").get_json()["form_token"]
        clock["now"] += timedelta(seconds=5)
        response = caller.post("/api/shortlinks", json={
            "form_token": token, "alias": "x", "title": "Uji", "target_url": "https://example.com"})
        assert response.status_code == 400
    assert create_public(caller, clock, "masih-boleh").status_code == 201


def test_admin_shortlinks_not_limited(app, admin, clock):
    app.config["SHORTLINK_LIMIT_GLOBAL_DAY"] = 1
    for index in range(3):
        response = admin.post("/api/admin/shortlinks", json={
            "alias": f"admin-{index}", "title": "Admin", "target_url": "https://example.com"})
        assert response.status_code == 201


def test_expired_buckets_are_cleaned_up(app):
    old = datetime.utcnow() - timedelta(days=3)
    with app.extensions["apbd_session_factory"].begin() as session:
        session.add(RateLimitBucket(scope="login_ip", key_hash="a" * 64, window_start=old, count=9))
        session.add(RateLimitBucket(scope="login_ip", key_hash="b" * 64, window_start=datetime.utcnow(), count=1))
    app.extensions["request_event_cleanup_at"] = None
    app.test_client().get("/api/years")  # permintaan publik memicu pembersihan berkala
    with app.extensions["apbd_session_factory"]() as session:
        assert [row.key_hash[0] for row in session.query(RateLimitBucket).all()] == ["b"]

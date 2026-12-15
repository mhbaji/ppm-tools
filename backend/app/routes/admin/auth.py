"""Sesi, login (dengan rate limit), logout, dan kebijakan edit admin."""

import secrets

from flask import (
    current_app,
    jsonify,
    request,
    session as web_session,
)
from sqlalchemy import select
from werkzeug.security import check_password_hash

from ...models import AdminNote, AdminUser
from ..common import (
    APIError,
    RateLimit,
    admin_required,
    admin_session_state,
    check_csrf_token,
    client_ip,
    get_session,
    rate_limit_hit,
    rate_limit_retry_after,
    rate_limit_subject,
    start_admin_session,
    too_many_requests,
    touch_admin_session,
)
from . import admin_blueprint


@admin_blueprint.get("/auth/session")
def get_auth_session():
    """Report the current admin session and its CSRF token."""
    csrf_token = web_session.get("csrf_token")
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        web_session["csrf_token"] = csrf_token

    admin_id = web_session.get("admin_user_id")
    username = None
    session_state = None
    if isinstance(admin_id, int):
        with get_session() as database_session:
            admin = database_session.get(AdminUser, admin_id)
            session_state = admin_session_state()
            if admin is not None and admin.is_active and session_state is not None:
                username = admin.username
            else:
                session_state = None
                web_session.clear()
                csrf_token = secrets.token_urlsafe(32)
                web_session["csrf_token"] = csrf_token

    return jsonify(
        {
            "authenticated": username is not None,
            "username": username,
            "csrf_token": csrf_token,
            "idle_seconds": session_state["idle_seconds"] if session_state else None,
            "expires_in": session_state["expires_in"] if session_state else None,
        }
    )


@admin_blueprint.post("/auth/keepalive")
@admin_required
def keepalive():
    """Perpanjang sesi admin yang masih aktif (dipanggil saat admin beraktivitas di halaman)."""
    touch_admin_session(force=True)
    return jsonify({"authenticated": True, **admin_session_state()})


LOGIN_WINDOW_SECONDS = 15 * 60


def _login_rate_limits() -> tuple[RateLimit, RateLimit]:
    """Failed-login limits per caller IP and per attempted username (15-minute windows)."""
    return (
        RateLimit("login_ip", current_app.config["LOGIN_LIMIT_IP"], LOGIN_WINDOW_SECONDS),
        RateLimit(
            "login_username",
            current_app.config["LOGIN_LIMIT_USERNAME"],
            LOGIN_WINDOW_SECONDS,
        ),
    )


@admin_blueprint.post("/auth/login")
def login():
    """Authenticate an administrator and establish a protected session."""
    if not check_csrf_token():
        return jsonify({"error": "Token keamanan tidak valid. Muat ulang halaman."}), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data login tidak valid.")

    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise APIError(400, "Username dan password wajib diisi.")
    username = username.strip()
    ip_subject = rate_limit_subject(client_ip())
    username_subject = username.lower()[:200]
    ip_rule, username_rule = _login_rate_limits()
    retry_after = max(
        rate_limit_retry_after(ip_rule, ip_subject) or 0,
        rate_limit_retry_after(username_rule, username_subject) or 0,
    )
    if retry_after:
        return too_many_requests(
            "Terlalu banyak percobaan login. Coba lagi beberapa menit lagi.",
            retry_after,
        )

    def failed_login():
        """Count the failure for both the caller IP and the attempted username."""
        rate_limit_hit(ip_rule, ip_subject)
        rate_limit_hit(username_rule, username_subject)
        return jsonify({"error": "Username atau password salah."}), 401

    if not username or not password or len(username) > 200 or len(password) > 1024:
        return failed_login()

    with get_session() as database_session:
        admin = database_session.scalar(
            select(AdminUser).where(AdminUser.username == username)
        )
        if (
            admin is None
            or not admin.is_active
            or not check_password_hash(admin.password_hash, password)
        ):
            return failed_login()
        admin_id = admin.id
        admin_username = admin.username

    session_csrf_token = secrets.token_urlsafe(32)
    web_session.clear()
    web_session["admin_user_id"] = admin_id
    web_session["csrf_token"] = session_csrf_token
    start_admin_session()
    return jsonify(
        {
            "authenticated": True,
            "username": admin_username,
            "csrf_token": session_csrf_token,
        }
    )

@admin_blueprint.post("/auth/logout")
@admin_required
def logout():
    """Clear the authenticated administrator session."""
    web_session.clear()
    return jsonify({"authenticated": False})

@admin_blueprint.get("/admin/edit-policy")
@admin_required
def get_admin_edit_policy():
    """Return the current admin editing policy."""
    with get_session() as database_session:
        notes = database_session.scalars(
            select(AdminNote).order_by(AdminNote.key)
        ).all()
    return jsonify(
        {
            "editable_data": [
                {"key": note.key, "description": note.description}
                for note in notes
            ]
        }
    )

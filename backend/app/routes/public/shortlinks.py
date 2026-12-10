"""Shortlink publik: token form, pembuatan (dengan rate limit), dan redirect /s/<alias>."""

from datetime import datetime, timezone
import hmac
import secrets
import time

from flask import (
    current_app,
    jsonify,
    redirect,
    request,
    session as web_session,
)
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from itsdangerous import BadSignature, SignatureExpired

from ...models import ShortLink, ShortLinkClick
from ..common import (
    APIError,
    RateLimit,
    client_ip,
    get_session,
    rate_limit_hit,
    rate_limit_retry_after,
    rate_limit_subject,
    too_many_requests,
)
from ..shortlink_helpers import (
    SHORTLINK_ALIAS_PATTERN,
    parse_shortlink_expiry,
    shortlink_form_serializer,
    shortlink_json,
    shortlink_url_error,
)
from . import public_blueprint, shortlink_redirect_blueprint


SHORTLINK_CREATION_LIMIT = 10
SHORTLINK_CREATION_WINDOW_SECONDS = 3600
SHORTLINK_MIN_FORM_AGE_SECONDS = 2
SHORTLINK_GLOBAL_KEY = "semua"


def _public_shortlink_limits() -> tuple[RateLimit, RateLimit, RateLimit]:
    """Server-side creation limits: per IP per hour/day and a global daily brake."""
    config = current_app.config
    return (
        RateLimit("shortlink_ip_hour", config["SHORTLINK_LIMIT_HOUR"], 3600),
        RateLimit("shortlink_ip_day", config["SHORTLINK_LIMIT_DAY"], 86400),
        RateLimit("shortlink_global_day", config["SHORTLINK_LIMIT_GLOBAL_DAY"], 86400),
    )


def _shortlink_timestamp() -> int:
    """Return the current epoch time for form timing and rate checks."""
    return int(time.time())


@public_blueprint.get("/shortlinks/form-token")
def get_shortlink_form_token():
    """Issue a short-lived, session-bound anti-bot token for the public form."""
    nonce = secrets.token_urlsafe(24)
    web_session["shortlink_form_nonce"] = nonce
    token = shortlink_form_serializer().dumps(
        {"nonce": nonce, "issued_at": _shortlink_timestamp()}
    )
    return jsonify({"form_token": token})


@public_blueprint.post("/shortlinks")
def create_public_shortlink():
    """Create a public shortlink after server-side validation and bot checks."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data shortlink tidak valid.")
    if body.get("website"):
        raise APIError(400, "Permintaan tidak dapat diproses.")
    token = body.get("form_token")
    if not isinstance(token, str) or not token:
        raise APIError(400, "Pemeriksaan anti-bot tidak valid. Muat ulang form.")
    try:
        token_data = shortlink_form_serializer().loads(token, max_age=3600)
    except (BadSignature, SignatureExpired) as error:
        raise APIError(400, "Pemeriksaan anti-bot kedaluwarsa. Muat ulang form.") from error
    nonce = web_session.get("shortlink_form_nonce", "")
    if (
        not isinstance(token_data, dict)
        or not isinstance(token_data.get("nonce"), str)
        or not isinstance(nonce, str)
        or not hmac.compare_digest(token_data["nonce"], nonce)
    ):
        raise APIError(400, "Pemeriksaan anti-bot tidak valid. Muat ulang form.")
    issued_at = token_data.get("issued_at")
    now_seconds = _shortlink_timestamp()
    if (
        not isinstance(issued_at, int)
        or now_seconds - issued_at < SHORTLINK_MIN_FORM_AGE_SECONDS
        or issued_at > now_seconds
    ):
        raise APIError(400, "Tunggu sebentar sebelum mengirim form.")

    timestamps = web_session.get("shortlink_creation_timestamps", [])
    if not isinstance(timestamps, list):
        timestamps = []
    recent_timestamps = [
        value
        for value in timestamps
        if isinstance(value, int)
        and now_seconds - SHORTLINK_CREATION_WINDOW_SECONDS < value <= now_seconds
    ]
    if len(recent_timestamps) >= SHORTLINK_CREATION_LIMIT:
        raise APIError(429, "Batas pembuatan shortlink tercapai. Coba lagi nanti.")

    alias = body.get("alias")
    title = body.get("title")
    target_url = body.get("target_url")
    if (
        not isinstance(alias, str)
        or not SHORTLINK_ALIAS_PATTERN.fullmatch(alias)
    ):
        raise APIError(
            400,
            "Alias harus 3–63 karakter: huruf kecil, angka, tanda hubung, atau garis bawah.",
        )
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise APIError(400, "Judul wajib diisi (maksimal 200 karakter).")
    url_error = shortlink_url_error(target_url)
    if url_error:
        raise APIError(400, url_error)
    try:
        expires_at = parse_shortlink_expiry(body.get("expires_at"))
    except ValueError as error:
        raise APIError(400, str(error)) from error

    hour_rule, day_rule, global_rule = _public_shortlink_limits()
    ip_subject = rate_limit_subject(client_ip())
    global_retry = rate_limit_retry_after(global_rule, SHORTLINK_GLOBAL_KEY)
    if global_retry:
        return too_many_requests(
            "Pembuatan shortlink sedang dibatasi, coba lagi besok.", global_retry
        )
    ip_retry = max(
        rate_limit_retry_after(hour_rule, ip_subject) or 0,
        rate_limit_retry_after(day_rule, ip_subject) or 0,
    )
    if ip_retry:
        return too_many_requests(
            "Batas pembuatan shortlink tercapai. Coba lagi nanti.", ip_retry
        )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with get_session() as database_session:
        with database_session.begin():
            item = ShortLink(
                alias=alias,
                title=title.strip(),
                target_url=target_url.strip(),
                is_active=True,
                expires_at=expires_at,
                created_source="public",
                created_at=now,
                updated_at=now,
            )
            database_session.add(item)
            try:
                database_session.flush()
            except IntegrityError as error:
                raise APIError(409, "Alias shortlink tersebut sudah digunakan.") from error
            result = shortlink_json(item)

    rate_limit_hit(hour_rule, ip_subject)
    rate_limit_hit(day_rule, ip_subject)
    rate_limit_hit(global_rule, SHORTLINK_GLOBAL_KEY)
    web_session.pop("shortlink_form_nonce", None)
    web_session["shortlink_creation_timestamps"] = [
        *recent_timestamps,
        now_seconds,
    ]
    return jsonify({"created": True, "shortlink": result}), 201


@shortlink_redirect_blueprint.get("/s/<alias>")
def redirect_shortlink(alias: str):
    """Redirect an active, unexpired alias and record its click atomically."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.scalar(
                select(ShortLink).where(ShortLink.alias == alias)
            )
            if item is None or not item.is_active:
                raise APIError(404, "Shortlink tidak ditemukan.")
            if item.expires_at is not None and item.expires_at <= now:
                raise APIError(410, "Shortlink sudah kedaluwarsa.")
            target_url = item.target_url
            statement = sqlite_insert(ShortLinkClick).values(
                short_link_id=item.id,
                year=now.year,
                click_count=1,
            )
            database_session.execute(
                statement.on_conflict_do_update(
                    index_elements=[
                        ShortLinkClick.short_link_id,
                        ShortLinkClick.year,
                    ],
                    set_={"click_count": ShortLinkClick.click_count + 1},
                )
            )
    response = redirect(target_url, code=302)
    response.headers["Cache-Control"] = "no-store"
    return response

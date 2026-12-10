"""Validation and serialization helpers for public shortlinks."""

from datetime import datetime, timezone
import ipaddress
import re
from urllib.parse import urlsplit

from flask import current_app, has_request_context, request
from itsdangerous import URLSafeTimedSerializer

from ..models import ShortLink


SHORTLINK_ALIAS_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{2,62}\Z")


SHORTLINK_URL_MAX_LENGTH = 2048
NUMERIC_HOST_LABEL = re.compile(r"(?:0x[0-9a-f]*|[0-9]+)")


def _own_hosts() -> set[str]:
    """Hostnames that serve this app; a shortlink must not point back at them."""
    hosts = set(current_app.config.get("PUBLIC_HOSTS", []))
    if has_request_context() and request.host:
        hosts.add(request.host.rsplit(":", 1)[0].strip("[]").lower())
    return hosts


def shortlink_url_error(value: object) -> str | None:
    """Explain why a destination URL is not allowed, or return None when it is.

    Rejects non-HTTP(S) schemes, embedded credentials, localhost, private/reserved IP
    literals, and links back to this site (which would allow redirect chains).
    Hostnames are not DNS-resolved; admins can still disable a link manually.
    """
    if not isinstance(value, str) or not value.strip():
        return "URL tujuan wajib diisi."
    value = value.strip()
    if len(value) > SHORTLINK_URL_MAX_LENGTH:
        return f"URL tujuan maksimal {SHORTLINK_URL_MAX_LENGTH} karakter."
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError:
        return "URL tujuan tidak valid."
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return "URL tujuan harus menggunakan HTTP atau HTTPS."
    if parsed.username is not None or parsed.password is not None:
        return "URL tujuan tidak boleh memuat nama pengguna atau kata sandi."
    hostname = parsed.hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(".localhost"):
        return "URL tujuan tidak boleh mengarah ke alamat lokal."
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address is None and all(
        NUMERIC_HOST_LABEL.fullmatch(label) for label in hostname.split(".")
    ):
        # Bentuk IP tak baku (mis. 2130706433 atau 0x7f.1) yang tetap ditafsirkan browser.
        return "URL tujuan tidak valid."
    if address is not None and not address.is_global:
        return "URL tujuan tidak boleh mengarah ke alamat jaringan lokal atau khusus."
    if hostname in _own_hosts():
        return "URL tujuan tidak boleh mengarah ke situs ini."
    return None


def valid_shortlink_url(value: object) -> bool:
    """Return True when the destination passes `shortlink_url_error`."""
    return shortlink_url_error(value) is None


def parse_shortlink_expiry(value: object) -> datetime | None:
    """Parse an optional ISO timestamp and normalize it to naive UTC."""
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError("Masa berlaku harus berupa waktu ISO 8601.")
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        expiry = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError("Masa berlaku harus berupa waktu ISO 8601.") from error
    if expiry.tzinfo is None:
        raise ValueError("Masa berlaku harus menyertakan zona waktu.")
    expiry_utc = expiry.astimezone(timezone.utc).replace(tzinfo=None)
    if expiry_utc <= datetime.now(timezone.utc).replace(tzinfo=None):
        raise ValueError("Masa berlaku harus berada di masa depan.")
    return expiry_utc


def shortlink_form_serializer() -> URLSafeTimedSerializer:
    """Create the signer used for shortlink form anti-bot tokens."""
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"],
        salt="ppm-tools-shortlink-form",
    )


def shortlink_json(link: ShortLink, click_count: int | None = None) -> dict:
    """Serialize a shortlink using UTC timestamps and a relative public URL."""
    result = {
        "id": link.id,
        "alias": link.alias,
        "title": link.title,
        "target_url": link.target_url,
        "is_active": link.is_active,
        "expires_at": link.expires_at.isoformat(sep=" ") if link.expires_at else None,
        "created_source": link.created_source,
        "created_at": link.created_at.isoformat(sep=" "),
        "updated_at": link.updated_at.isoformat(sep=" "),
        "short_url": f"/s/{link.alias}",
    }
    if click_count is not None:
        result["click_count"] = click_count
    return result

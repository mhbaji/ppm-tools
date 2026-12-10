"""Kelola shortlink (pendekin) oleh admin."""

from datetime import datetime, timedelta, timezone

from flask import jsonify, request
from sqlalchemy import (
    case,
    delete,
    func,
    or_,
    select,
)
from sqlalchemy.exc import IntegrityError

from ...models import ShortLink, ShortLinkClick
from ..common import (
    APIError,
    admin_required,
    escape_like,
    get_session,
)
from ..shortlink_helpers import (
    SHORTLINK_ALIAS_PATTERN,
    parse_shortlink_expiry,
    shortlink_json,
    shortlink_url_error,
)
from . import admin_blueprint


def _shortlink_year_counts(database_session, timestamp_column, model, year: int) -> dict:
    """Aggregate a timestamp column into the four requested calendar-year buckets."""
    current_start = datetime(year, 1, 1)
    previous_start = datetime(year - 1, 1, 1)
    older_start = datetime(year - 2, 1, 1)
    counts = database_session.execute(
        select(
            func.sum(
                case(
                    (timestamp_column >= current_start, 1),
                    else_=0,
                )
            ).label("this_year"),
            func.sum(
                case(
                    (
                        (timestamp_column >= previous_start)
                        & (timestamp_column < current_start),
                        1,
                    ),
                    else_=0,
                )
            ).label("year_minus_1"),
            func.sum(
                case(
                    (
                        (timestamp_column >= older_start)
                        & (timestamp_column < previous_start),
                        1,
                    ),
                    else_=0,
                )
            ).label("year_minus_2"),
            func.sum(
                case((timestamp_column < older_start, 1), else_=0)
            ).label("before_year_minus_2"),
        )
        .select_from(model)
    ).one()
    return {
        "this_year": counts.this_year or 0,
        "year_minus_1": counts.year_minus_1 or 0,
        "year_minus_2": counts.year_minus_2 or 0,
        "before_year_minus_2": counts.before_year_minus_2 or 0,
    }


def _shortlink_click_year_counts(database_session, year: int) -> dict:
    """Sum yearly click counters into the requested four calendar buckets."""
    counts = database_session.execute(
        select(
            func.sum(
                case(
                    (ShortLinkClick.year == year, ShortLinkClick.click_count),
                    else_=0,
                )
            ).label("this_year"),
            func.sum(
                case(
                    (
                        ShortLinkClick.year == year - 1,
                        ShortLinkClick.click_count,
                    ),
                    else_=0,
                )
            ).label("year_minus_1"),
            func.sum(
                case(
                    (
                        ShortLinkClick.year == year - 2,
                        ShortLinkClick.click_count,
                    ),
                    else_=0,
                )
            ).label("year_minus_2"),
            func.sum(
                case(
                    (
                        ShortLinkClick.year < year - 2,
                        ShortLinkClick.click_count,
                    ),
                    else_=0,
                )
            ).label("before_year_minus_2"),
        )
        .select_from(ShortLinkClick)
    ).one()
    return {
        "this_year": counts.this_year or 0,
        "year_minus_1": counts.year_minus_1 or 0,
        "year_minus_2": counts.year_minus_2 or 0,
        "before_year_minus_2": counts.before_year_minus_2 or 0,
    }


@admin_blueprint.get("/admin/shortlinks/summary")
@admin_required
def get_admin_shortlink_summary():
    """Return shortlink status counts and creation/click totals by calendar year."""
    year = datetime.now(timezone.utc).year
    with get_session() as database_session:
        counts = database_session.execute(
            select(
                func.count().label("total"),
                func.sum(case((ShortLink.is_active.is_(True), 1), else_=0)).label(
                    "active"
                ),
                func.sum(case((ShortLink.is_active.is_(False), 1), else_=0)).label(
                    "inactive"
                ),
            )
        ).one()
        created = _shortlink_year_counts(
            database_session, ShortLink.created_at, ShortLink, year
        )
        clicks = _shortlink_click_year_counts(database_session, year)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        public_recent = database_session.execute(
            select(
                func.sum(
                    case((ShortLink.created_at >= now - timedelta(hours=24), 1), else_=0)
                ).label("last_24h"),
                func.count().label("last_7d"),
            ).where(
                ShortLink.created_source == "public",
                ShortLink.created_at >= now - timedelta(days=7),
            )
        ).one()
    return jsonify(
        {
            "year": year,
            "total": counts.total or 0,
            "active": counts.active or 0,
            "inactive": counts.inactive or 0,
            "created": created,
            "clicks": clicks,
            "public_last_24h": public_recent.last_24h or 0,
            "public_last_7d": public_recent.last_7d or 0,
        }
    )


@admin_blueprint.get("/admin/shortlinks")
@admin_required
def get_admin_shortlinks():
    """Search and paginate shortlinks with their click totals."""
    search = request.args.get("q", "").strip()
    source = request.args.get("source", "")
    try:
        limit = int(request.args.get("limit", "25"))
        offset = int(request.args.get("offset", "0"))
    except ValueError as error:
        raise APIError(400, "Limit dan offset harus berupa bilangan bulat.") from error
    if not 1 <= limit <= 100 or offset < 0:
        raise APIError(400, "Limit harus 1–100 dan offset tidak boleh negatif.")
    if source not in {"", "public", "admin"}:
        raise APIError(400, "Sumber shortlink harus public atau admin.")

    filters = []
    if source:
        filters.append(ShortLink.created_source == source)
    if search:
        pattern = f"%{escape_like(search)}%"
        filters.append(
            or_(
                ShortLink.alias.ilike(pattern, escape="\\"),
                ShortLink.title.ilike(pattern, escape="\\"),
                ShortLink.target_url.ilike(pattern, escape="\\"),
            )
        )
    click_counts = (
        select(
            ShortLinkClick.short_link_id.label("short_link_id"),
            func.sum(ShortLinkClick.click_count).label("click_count"),
        )
        .group_by(ShortLinkClick.short_link_id)
        .subquery()
    )
    with get_session() as database_session:
        total = database_session.scalar(
            select(func.count()).select_from(ShortLink).where(*filters)
        ) or 0
        rows = database_session.execute(
            select(ShortLink, func.coalesce(click_counts.c.click_count, 0))
            .outerjoin(click_counts, click_counts.c.short_link_id == ShortLink.id)
            .where(*filters)
            .order_by(ShortLink.created_at.desc(), ShortLink.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    return jsonify(
        {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [shortlink_json(link, clicks) for link, clicks in rows],
        }
    )


@admin_blueprint.post("/admin/shortlinks")
@admin_required
def create_admin_shortlink():
    """Create a shortlink from the authenticated admin page."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data shortlink tidak valid.")

    alias = body.get("alias")
    title = body.get("title")
    target_url = body.get("target_url")
    if not isinstance(alias, str) or not SHORTLINK_ALIAS_PATTERN.fullmatch(alias):
        raise APIError(400, "Alias shortlink tidak valid.")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise APIError(400, "Judul wajib diisi (maksimal 200 karakter).")
    url_error = shortlink_url_error(target_url)
    if url_error:
        raise APIError(400, url_error)
    try:
        expires_at = parse_shortlink_expiry(body.get("expires_at"))
    except ValueError as error:
        raise APIError(400, str(error)) from error

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with get_session() as database_session:
        with database_session.begin():
            item = ShortLink(
                alias=alias,
                title=title.strip(),
                target_url=target_url.strip(),
                is_active=True,
                expires_at=expires_at,
                created_source="admin",
                created_at=now,
                updated_at=now,
            )
            database_session.add(item)
            try:
                database_session.flush()
            except IntegrityError as error:
                raise APIError(409, "Alias shortlink tersebut sudah digunakan.") from error
            result = shortlink_json(item)
    return jsonify({"created": True, "shortlink": result}), 201


@admin_blueprint.patch("/admin/shortlinks/<int:shortlink_id>")
@admin_required
def update_admin_shortlink(shortlink_id: int):
    """Edit a shortlink's alias, title, destination, or expiration time."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data shortlink tidak valid.")
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(ShortLink, shortlink_id)
            if item is None:
                raise APIError(404, "Shortlink tidak ditemukan.")
            alias = body.get("alias", item.alias)
            title = body.get("title", item.title)
            target_url = body.get("target_url", item.target_url)
            if (
                not isinstance(alias, str)
                or not SHORTLINK_ALIAS_PATTERN.fullmatch(alias)
            ):
                raise APIError(400, "Alias shortlink tidak valid.")
            if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
                raise APIError(400, "Judul wajib diisi (maksimal 200 karakter).")
            url_error = shortlink_url_error(target_url)
            if url_error:
                raise APIError(400, url_error)
            if "expires_at" in body:
                try:
                    expires_at = parse_shortlink_expiry(body["expires_at"])
                except ValueError as error:
                    raise APIError(400, str(error)) from error
                item.expires_at = expires_at
            duplicate = database_session.scalar(
                select(ShortLink.id).where(
                    ShortLink.alias == alias,
                    ShortLink.id != shortlink_id,
                )
            )
            if duplicate is not None:
                raise APIError(409, "Alias shortlink tersebut sudah digunakan.")
            item.alias = alias
            item.title = title.strip()
            item.target_url = target_url.strip()
            item.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            try:
                database_session.flush()
            except IntegrityError as error:
                raise APIError(409, "Alias shortlink tersebut sudah digunakan.") from error
            result = shortlink_json(item)
    return jsonify({"updated": True, "shortlink": result})


@admin_blueprint.patch("/admin/shortlinks/<int:shortlink_id>/status")
@admin_required
def update_admin_shortlink_status(shortlink_id: int):
    """Enable or disable a shortlink."""
    body = request.get_json(silent=True)
    is_active = body.get("is_active") if isinstance(body, dict) else None
    if not isinstance(is_active, bool):
        raise APIError(400, "Status harus aktif atau nonaktif.")
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(ShortLink, shortlink_id)
            if item is None:
                raise APIError(404, "Shortlink tidak ditemukan.")
            item.is_active = is_active
            item.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    return jsonify({"updated": True, "id": shortlink_id, "is_active": is_active})


@admin_blueprint.delete("/admin/shortlinks/<int:shortlink_id>")
@admin_required
def delete_admin_shortlink(shortlink_id: int):
    """Permanently remove a shortlink and its click history."""
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(ShortLink, shortlink_id)
            if item is None:
                raise APIError(404, "Shortlink tidak ditemukan.")
            database_session.execute(
                delete(ShortLinkClick).where(
                    ShortLinkClick.short_link_id == shortlink_id
                )
            )
            database_session.delete(item)
    return jsonify({"deleted": True, "id": shortlink_id})

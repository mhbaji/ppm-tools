"""Statistik akses halaman/API publik untuk admin."""

from datetime import datetime, timedelta, timezone

from flask import jsonify, request
from sqlalchemy import func, select

from ...models import RequestEvent
from ..common import APIError, admin_required, get_session
from . import admin_blueprint


STATISTICS_PERIODS = {
    "year": ("day", "%Y-%m-%d", 365),
    "month": ("day", "%Y-%m-%d", 30),
    "week": ("day", "%Y-%m-%d", 7),
    "day": ("hour", "%Y-%m-%dT%H", 24),
    "hour": ("minute", "%Y-%m-%dT%H:%M", 60),
}


def _statistics_bucket_start(value: datetime, resolution: str) -> datetime:
    """Round a UTC timestamp down to the requested reporting interval."""
    if resolution == "minute":
        return value.replace(second=0, microsecond=0)
    if resolution == "hour":
        return value.replace(minute=0, second=0, microsecond=0)
    return value.replace(hour=0, minute=0, second=0, microsecond=0)


def _statistics_interval(resolution: str) -> timedelta:
    """Return the duration of one statistics bucket."""
    return {
        "minute": timedelta(minutes=1),
        "hour": timedelta(hours=1),
        "day": timedelta(days=1),
    }[resolution]


@admin_blueprint.get("/admin/statistics")
@admin_required
def get_admin_statistics():
    """Aggregate public page and API requests for a rolling time window."""
    period = request.args.get("period", "")
    if period not in STATISTICS_PERIODS:
        raise APIError(400, "Periode statistik tidak valid.")

    resolution, bucket_format, bucket_count = STATISTICS_PERIODS[period]
    until = datetime.now(timezone.utc).replace(tzinfo=None)
    bucket_end = _statistics_bucket_start(until, resolution)
    interval = _statistics_interval(resolution)
    since = bucket_end - interval * (bucket_count - 1)
    buckets = []
    current = since
    while len(buckets) < bucket_count:
        buckets.append(current.strftime(bucket_format))
        current += interval

    reports = {}
    with get_session() as database_session:
        for event_type in ("web", "api"):
            bucket_column = func.strftime(
                bucket_format, RequestEvent.bucket_start
            ).label("bucket")
            bucket_rows = database_session.execute(
                select(bucket_column, func.sum(RequestEvent.request_count))
                .where(
                    RequestEvent.event_type == event_type,
                    RequestEvent.resolution == resolution,
                    RequestEvent.bucket_start >= since,
                    RequestEvent.bucket_start <= bucket_end,
                )
                .group_by(bucket_column)
                .order_by(bucket_column)
            ).all()
            counts_by_bucket = {
                bucket: count for bucket, count in bucket_rows if bucket is not None
            }
            top_rows = database_session.execute(
                select(
                    RequestEvent.route,
                    func.sum(RequestEvent.request_count).label("count"),
                )
                .where(
                    RequestEvent.event_type == event_type,
                    RequestEvent.resolution == resolution,
                    RequestEvent.bucket_start >= since,
                    RequestEvent.bucket_start <= bucket_end,
                )
                .group_by(RequestEvent.route)
                .order_by(
                    func.sum(RequestEvent.request_count).desc(),
                    RequestEvent.route,
                )
                .limit(10)
            ).all()
            reports[event_type] = {
                "total": sum(counts_by_bucket.values()),
                "series": [
                    {"bucket": bucket, "count": counts_by_bucket.get(bucket, 0)}
                    for bucket in buckets
                ],
                "top_routes": [
                    {"route": route, "count": count} for route, count in top_rows
                ],
            }

    return jsonify(
        {
            "period": period,
            "timezone": "UTC",
            "since": since.isoformat(sep=" "),
            "until": until.isoformat(sep=" "),
            "resolution": resolution,
            "web": reports["web"],
            "api": reports["api"],
        }
    )

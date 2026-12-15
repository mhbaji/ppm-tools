"""Shared API helpers for validation, authorization, hierarchy building, and errors."""

import hashlib
import hmac
import ipaddress
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, session as web_session
from sqlalchemy import String, cast, delete, exists, or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..models import (
    BudgetDetail,
    AdminUser,
    TaggingType,
    Activity,
    PackageGroup,
    Program,
    Account,
    Department,
    DepartmentAlias,
    FundingSource,
    Subactivity,
    OrganizationalUnit,
    RateLimitBucket,
    SubactivityTagging,
    Year,
)


LOGGER = logging.getLogger("apbd")


class APIError(Exception):
    """Represent a controlled API error with an HTTP status."""
    def __init__(self, status: int, message: str) -> None:
        """Store the HTTP status associated with this API error."""
        super().__init__(message)
        self.status = status

def get_session() -> Session:
    """Create a database session from the active Flask application."""
    session_factory = current_app.extensions["apbd_session_factory"]
    return session_factory()

def check_csrf_token() -> bool:
    """Compare the submitted CSRF token without timing-sensitive string checks."""
    submitted = request.headers.get("X-CSRF-Token", "")
    expected = web_session.get("csrf_token", "")
    return bool(submitted and expected and hmac.compare_digest(submitted, expected))

ADMIN_EXPIRED_MESSAGE = "Sesi admin berakhir karena tidak aktif. Silakan login kembali."
ADMIN_SESSION_TOUCH_SECONDS = 30


def now_ts() -> int:
    """Waktu sekarang (detik epoch); dipisah agar mudah diganti pada tes."""
    return int(time.time())


def admin_idle_seconds() -> int:
    return int(current_app.config["ADMIN_IDLE_MINUTES"]) * 60


def admin_session_state(now: int | None = None) -> dict | None:
    """Sisa waktu sesi admin, atau None bila sesi sudah habis.

    Sesi lama tanpa penanda waktu dianggap baru aktif (tidak memutus admin
    yang sedang login saat aplikasi diperbarui)."""
    now = now_ts() if now is None else now
    last_seen = web_session.get("admin_last_seen")
    login_at = web_session.get("admin_login_at")
    last_seen = last_seen if isinstance(last_seen, int) else now
    login_at = login_at if isinstance(login_at, int) else now
    idle_left = last_seen + admin_idle_seconds() - now
    max_left = login_at + int(current_app.config["ADMIN_SESSION_HOURS"]) * 3600 - now
    if idle_left <= 0 or max_left <= 0:
        return None
    return {
        "idle_seconds": admin_idle_seconds(),
        "expires_in": min(idle_left, max_left),
    }


def touch_admin_session(force: bool = False) -> None:
    """Catat aktivitas admin; tulis ulang cookie paling sering tiap 30 detik."""
    now = now_ts()
    last_seen = web_session.get("admin_last_seen")
    if "admin_login_at" not in web_session:
        web_session["admin_login_at"] = now
    if force or not isinstance(last_seen, int) or now - last_seen >= ADMIN_SESSION_TOUCH_SECONDS:
        web_session["admin_last_seen"] = now


def start_admin_session() -> None:
    now = now_ts()
    web_session["admin_login_at"] = now
    web_session["admin_last_seen"] = now


def admin_required(view):
    """Protect admin endpoints and enforce CSRF checks for mutations."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        """Apply authorization checks before dispatching to an admin handler."""
        admin_id = web_session.get("admin_user_id")
        if not isinstance(admin_id, int):
            return jsonify({"error": "Silakan login sebagai admin."}), 401
        with get_session() as database_session:
            admin = database_session.get(AdminUser, admin_id)
            if admin is None or not admin.is_active:
                web_session.clear()
                return jsonify({"error": "Silakan login sebagai admin."}), 401
        if admin_session_state() is None:
            web_session.clear()
            return jsonify({"error": ADMIN_EXPIRED_MESSAGE, "expired": True}), 401
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if not check_csrf_token():
                return jsonify({"error": "Token keamanan tidak valid."}), 403
        touch_admin_session()
        return view(*args, **kwargs)

    return wrapped

def current_admin_id() -> int | None:
    """Return the logged-in, still-active admin id, or None for anonymous callers."""
    admin_id = web_session.get("admin_user_id")
    if not isinstance(admin_id, int):
        return None
    if admin_session_state() is None:
        return None
    with get_session() as database_session:
        admin = database_session.get(AdminUser, admin_id)
        return admin_id if admin is not None and admin.is_active else None


def client_ip() -> str:
    """Resolve the caller IP, trusting CF-Connecting-IP only from a local tunnel.

    With APBD_TRUSTED_PROXY=cloudflare, cloudflared connects from loopback and passes
    the visitor address in CF-Connecting-IP. Any other caller cannot spoof it.
    """
    remote = request.remote_addr or ""
    if current_app.config.get("TRUSTED_PROXY") == "cloudflare":
        try:
            from_loopback = ipaddress.ip_address(remote).is_loopback
        except ValueError:
            from_loopback = False
        if from_loopback:
            forwarded = request.headers.get("CF-Connecting-IP", "").strip()
            try:
                return str(ipaddress.ip_address(forwarded))
            except ValueError:
                pass
    return remote


def rate_limit_subject(ip: str) -> str:
    """Group IPv6 callers by /64 so rotating addresses within one network share a limit."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


@dataclass(frozen=True)
class RateLimit:
    """A fixed-window limit: at most `limit` hits per `window_seconds` per key."""

    scope: str
    limit: int
    window_seconds: int


def _rate_limit_key(scope: str, value: str) -> str:
    secret = str(current_app.config["SECRET_KEY"]).encode()
    return hmac.new(secret, f"{scope}:{value}".encode(), hashlib.sha256).hexdigest()


def _rate_limit_window(rule: RateLimit, now: datetime) -> datetime:
    epoch = int(now.replace(tzinfo=timezone.utc).timestamp())
    start = epoch - epoch % rule.window_seconds
    return datetime.fromtimestamp(start, timezone.utc).replace(tzinfo=None)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def rate_limit_retry_after(rule: RateLimit, value: str) -> int | None:
    """Return seconds to wait if the key has reached its limit, otherwise None."""
    now = _utc_now()
    window_start = _rate_limit_window(rule, now)
    with get_session() as database_session:
        count = database_session.scalar(
            select(RateLimitBucket.count).where(
                RateLimitBucket.scope == rule.scope,
                RateLimitBucket.key_hash == _rate_limit_key(rule.scope, value),
                RateLimitBucket.window_start == window_start,
            )
        )
    if count is None or count < rule.limit:
        return None
    window_end = window_start + timedelta(seconds=rule.window_seconds)
    return max(1, int((window_end - now).total_seconds()))


def rate_limit_hit(rule: RateLimit, value: str) -> None:
    """Count one event for the key in the current window (committed immediately)."""
    statement = sqlite_insert(RateLimitBucket).values(
        scope=rule.scope,
        key_hash=_rate_limit_key(rule.scope, value),
        window_start=_rate_limit_window(rule, _utc_now()),
        count=1,
    )
    with get_session() as database_session, database_session.begin():
        database_session.execute(
            statement.on_conflict_do_update(
                index_elements=[
                    RateLimitBucket.scope,
                    RateLimitBucket.key_hash,
                    RateLimitBucket.window_start,
                ],
                set_={"count": RateLimitBucket.count + 1},
            )
        )


def delete_expired_rate_limits(database_session: Session, now: datetime) -> None:
    """Remove counters older than the longest window in use (one day) plus margin."""
    database_session.execute(
        delete(RateLimitBucket).where(
            RateLimitBucket.window_start < now - timedelta(days=2)
        )
    )


def too_many_requests(message: str, retry_after: int):
    """Build a 429 JSON response carrying Retry-After."""
    response = jsonify({"error": message})
    response.status_code = 429
    response.headers["Retry-After"] = str(retry_after)
    return response


def requested_year(session: Session) -> int:
    """Validate and resolve the year requested by an API caller."""
    value = request.args.get("year", "")
    if not value.isdecimal():
        raise APIError(400, "Parameter year wajib berupa tahun yang valid.")

    year = int(value)
    available = session.scalar(select(Year.id).where(Year.name == year))
    if available is None:
        raise APIError(404, f"Tahun {year} tidak tersedia.")
    return year

def requested_stage_id(session: Session, year: int) -> int:
    """Validate that the requested stage contains budget data for the year."""
    value = request.args.get("tahapan_id", "")
    if not value.isdecimal():
        raise APIError(400, "Parameter tahapan_id wajib berupa ID tahapan yang valid.")

    stage_id = int(value)
    available = session.scalar(
        select(BudgetDetail.id)
        .where(
            BudgetDetail.year.has(Year.name == year),
            BudgetDetail.stage_id == stage_id,
        )
        .limit(1)
    )
    if available is None:
        raise APIError(
            404, f"Data tahapan {stage_id} untuk tahun {year} tidak tersedia."
        )
    return stage_id

def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcards in user-supplied search text."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

def get_search_filters(search: str) -> list[Any]:
    """Build reusable filters for searching across budget hierarchy fields."""
    if not search:
        return []

    pattern = f"%{escape_like(search)}%"
    return [
        cast(BudgetDetail.id, String).ilike(pattern, escape="\\"),
        BudgetDetail.year.has(cast(Year.name, String).ilike(pattern, escape="\\")),
        BudgetDetail.department.has(
            or_(
                Department.code.ilike(pattern, escape="\\"),
                Department.name.ilike(pattern, escape="\\"),
                Department.aliases.any(DepartmentAlias.name.ilike(pattern, escape="\\")),
            )
        ),
        BudgetDetail.organizational_unit.has(
            or_(
                OrganizationalUnit.code.ilike(pattern, escape="\\"),
                OrganizationalUnit.name.ilike(pattern, escape="\\"),
            )
        ),
        BudgetDetail.program.has(
            or_(
                Program.code.ilike(pattern, escape="\\"),
                Program.name.ilike(pattern, escape="\\"),
            )
        ),
        BudgetDetail.activity.has(
            or_(
                Activity.code.ilike(pattern, escape="\\"),
                Activity.name.ilike(pattern, escape="\\"),
            )
        ),
        BudgetDetail.subactivity.has(
            or_(
                Subactivity.code.ilike(pattern, escape="\\"),
                Subactivity.name.ilike(pattern, escape="\\"),
            )
        ),
        BudgetDetail.account.has(
            or_(
                Account.code.ilike(pattern, escape="\\"),
                Account.name.ilike(pattern, escape="\\"),
            )
        ),
        BudgetDetail.funding_source.has(
            or_(
                FundingSource.code.ilike(pattern, escape="\\"),
                FundingSource.name.ilike(pattern, escape="\\"),
            )
        ),
        BudgetDetail.package_group.has(
            PackageGroup.name.ilike(pattern, escape="\\")
        ),
        cast(BudgetDetail.budget, String).ilike(pattern, escape="\\"),
        exists(
            select(1)
            .select_from(SubactivityTagging)
            .join(
                TaggingType,
                TaggingType.id == SubactivityTagging.tagging_type_id,
            )
            .where(
                SubactivityTagging.subactivity_id
                == BudgetDetail.subactivity_id,
                or_(
                    cast(TaggingType.code, String).ilike(
                        pattern, escape="\\"
                    ),
                    TaggingType.name.ilike(pattern, escape="\\"),
                ),
                SubactivityTagging.year_id == BudgetDetail.year_id,
            )
        ),
    ]

def create_tree_node(
    level: str,
    code: str | None,
    name: str,
    department: str | None = None,
    funding_source: str | None = None,
) -> dict[str, Any]:
    """Initialize a consistent hierarchy node for budget aggregation."""
    return {
        "level": level,
        "code": code,
        "skpd": department,
        "name": name,
        "pagu": 0,
        "sumber_dana": funding_source,
        "tagging": set(),
        "children": {},
    }

def build_hierarchy_rows(
    records: list[Any],
    tagging_by_subactivity: dict[tuple[int, int, int | None], set[str]] | None = None,
) -> tuple[list[dict[str, object]], int]:
    """Aggregate budget records into the full API hierarchy.

    Returns the flattened rows and the number of sub kegiatan groups.

    Each record is a row with the labeled columns selected in
    ``public/budget.py`` (ids, ``budget``, ``unit_code``/``unit_name``,
    ``program_*``, ``activity_*``, ``subactivity_*``, ``package_name``,
    ``account_*`` and ``funding_source_*``).
    """
    roots: dict[tuple[str, str], dict[str, Any]] = {}
    group_nodes: list[dict[str, Any]] = []
    nomor_by_group: dict[tuple[int, int, int, int], int] = {}

    def get_child(
        parent: dict[str, Any],
        key: tuple[str, ...],
        level: str,
        code: str | None,
        name: str,
        department: str | None = None,
        funding_source: str | None = None,
    ) -> dict[str, Any]:
        """Reuse an existing hierarchy node or create it under its parent."""
        children = parent["children"]
        if key not in children:
            children[key] = create_tree_node(
                level, code, name, department=department, funding_source=funding_source
            )
        return children[key]

    for budget in records:
        group_key = (
            budget.organizational_unit_id,
            budget.program_id,
            budget.activity_id,
            budget.subactivity_id,
        )
        group_node = nomor_by_group.get(group_key)
        if group_node is None:
            group_node = len(group_nodes) + 1
            nomor_by_group[group_key] = group_node
            group_nodes.append(
                {
                    "nomor": group_node,
                    "node": None,
                }
            )

        root_key = ("skpd", budget.unit_code)
        if root_key not in roots:
            roots[root_key] = create_tree_node(
                "skpd", budget.unit_code, budget.unit_name, department=budget.unit_name
            )
        department_node = roots[root_key]
        program_node = get_child(
            department_node,
            ("program", budget.program_code),
            "program",
            budget.program_code,
            budget.program_name,
        )
        activity_node = get_child(
            program_node,
            ("kegiatan", budget.activity_code),
            "kegiatan",
            budget.activity_code,
            budget.activity_name,
        )
        subactivity_node = get_child(
            activity_node,
            ("sub_kegiatan", budget.subactivity_code),
            "sub_kegiatan",
            budget.subactivity_code,
            budget.subactivity_name,
        )
        if tagging_by_subactivity is not None:
            subactivity_node["tagging"].update(
                tagging_by_subactivity.get(
                    (
                        budget.organizational_unit_id,
                        budget.subactivity_id,
                        None,
                    ),
                    set(),
                )
            )
        group_index = group_node - 1
        if group_nodes[group_index]["node"] is None:
            group_nodes[group_index]["node"] = subactivity_node

        amount = budget.budget or 0
        path_nodes = [department_node, program_node, activity_node, subactivity_node]
        for node in path_nodes:
            node["pagu"] += amount

        parent_node = subactivity_node
        if budget.package_name is not None:
            package_key = ("paket", budget.package_name)
            parent_node = get_child(
                subactivity_node,
                package_key,
                "paket",
                None,
                budget.package_name,
            )
            if tagging_by_subactivity is not None:
                parent_node["tagging"].update(
                    tagging_by_subactivity.get(
                        (
                            budget.organizational_unit_id,
                            budget.subactivity_id,
                            budget.package_group_id,
                        ),
                        set(),
                    )
                )
            parent_node["pagu"] += amount

        if budget.account_code is not None:
            account_key = (
                "rekening",
                budget.account_code,
                budget.funding_source_code if budget.funding_source_code is not None else "",
            )
            account_node = get_child(
                parent_node,
                account_key,
                "rekening",
                budget.account_code,
                budget.account_name,
                funding_source=budget.funding_source_name if budget.funding_source_code is not None else None,
            )
            account_node["pagu"] += amount

    for item in group_nodes:
        item["node"]["nomor"] = item["nomor"]

    rows: list[dict[str, object]] = []

    def flatten(
        node: dict[str, Any],
        parent_key: str | None = None,
        root_code: str | None = None,
    ) -> None:
        """Emit hierarchy nodes with their ancestor keys.

        Every node receives at least one group when it is created, so the
        whole tree is emitted.
        """
        if node["level"] == "skpd":
            root_code = node["code"]
        row_key = (
            f"{parent_key}/" if parent_key is not None else ""
        ) + f"{node['level']}:{quote(str(node['code'] or node['name']), safe='')}"
        has_children = bool(node["children"])
        rows.append(
            {
                "nomor": node.get("nomor") if node["level"] == "sub_kegiatan" else None,
                "level": node["level"],
                "code": node["code"],
                "skpd": node["skpd"],
                "name": node["name"],
                "row_key": row_key,
                "parent_key": parent_key,
                "root_code": root_code,
                "has_children": has_children,
                "pagu": node["pagu"],
                "sumber_dana": node["sumber_dana"],
                "tagging": sorted(node["tagging"]),
            }
        )
        for child in node["children"].values():
            flatten(child, row_key, root_code)

    for root in roots.values():
        flatten(root)
    return rows, len(group_nodes)

def handle_api_error(error: APIError):
    """Convert expected API errors into JSON responses."""
    return jsonify({"error": str(error)}), error.status

def handle_database_error(error: SQLAlchemyError):
    """Log database failures and return a generic server error."""
    LOGGER.exception(
        "Gagal mengakses database (%s) untuk permintaan %s", error, request.path
    )
    return jsonify({"error": "Terjadi kesalahan saat mengakses data anggaran."}), 500

def handle_data_error(error: RuntimeError):
    """Log malformed data failures and return a generic server error."""
    LOGGER.exception(
        "Format data tidak valid (%s) untuk permintaan %s", error, request.path
    )
    return jsonify({"error": "Format data anggaran tidak valid."}), 500

def register_api_error_handlers(blueprint: Blueprint) -> None:
    """Attach shared JSON error handlers to an API blueprint."""
    blueprint.register_error_handler(APIError, handle_api_error)
    blueprint.register_error_handler(SQLAlchemyError, handle_database_error)
    blueprint.register_error_handler(RuntimeError, handle_data_error)

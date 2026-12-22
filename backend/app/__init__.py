"""Configure the Flask application, database, and route blueprints."""

import os
from contextlib import contextmanager
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

from flask import Flask, g, has_request_context, jsonify, request
from sqlalchemy import create_engine, delete, event, or_, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import generate_password_hash

from .job_levels import seed_job_levels
from .importing import MAX_IMPORT_SIZE_MESSAGE
from .stunting_catalog import seed_regions as seed_stunting_regions
from .models import (
    AdminNote,
    AdminUser,
    Base,
    BudgetDetail,
    MaintenanceRun,
    RequestEvent,
)
from .routes.common import delete_expired_rate_limits
from .routes import (
    admin_blueprint,
    pages_blueprint,
    public_blueprint,
    shortlink_redirect_blueprint,
)
from .schema_migration import (
    LATEST_SCHEMA_VERSION,
    LEGACY_SCHEMA_VERSION,
    get_schema_version,
    has_application_tables,
    initialize_database_file,
    run_legacy_migrations,
    run_numbered_migrations,
    set_schema_version,
)


BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
DEFAULT_DATABASE_PATH = PROJECT_DIR / "data" / "ppm_tools.sqlite3"
LEGACY_DATABASE_PATH = (
    PROJECT_DIR / "data" / "Penetapan APBD Pergeseran II 2026.sqlite3"
)
REQUEST_EVENT_CLEANUP_TASK = "request_events_cleanup"
REQUEST_EVENT_CLEANUP_INTERVAL = timedelta(hours=24)
SQLITE_BUSY_TIMEOUT_MS = 5000
# Statistik best-effort: jangan menahan thread request lama saat impor memegang kunci.
STATS_BUSY_TIMEOUT_MS = 250
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data: https:; "
    "style-src 'self'; "
    "script-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


def _env_flag(name: str) -> bool:
    """Read a boolean environment variable written as 1/true/yes."""
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def _env_int(name: str, default: int) -> int:
    """Read a positive integer environment variable, failing fast on bad values."""
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    if not value.isdecimal() or int(value) < 1:
        raise ValueError(f"{name} harus bilangan bulat positif.")
    return int(value)


def _request_bucket_start(value: datetime, resolution: str) -> datetime:
    """Round a UTC timestamp down for bounded request-count aggregation."""
    if resolution == "minute":
        return value.replace(second=0, microsecond=0)
    if resolution == "hour":
        return value.replace(minute=0, second=0, microsecond=0)
    return value.replace(hour=0, minute=0, second=0, microsecond=0)



@contextmanager
def _startup_schema_lock(database_path: Path):
    """Serialkan migrasi & pembuatan skema antar-proses.

    Worker Gunicorn start bersamaan; tanpa kunci, migrasi/`create_all` bisa
    bentrok (`already exists`, `database is locked`) dan worker gagal boot.
    """
    lock_path = database_path.with_name(database_path.name + ".startup.lock")
    with open(lock_path, "a+b") as handle:
        if os.name == "nt":  # laptop pengembangan Windows
            import msvcrt

            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        static_folder=None,
    )
    app.config.from_mapping(
        DATABASE_PATH=Path(
            os.environ.get("APBD_DATABASE", DEFAULT_DATABASE_PATH)
        ),
        ADMIN_UPLOAD_DIR=PROJECT_DIR / "data" / "admin_uploads",
        REALIZATION_UPLOAD_DIR=PROJECT_DIR / "data" / "realization_uploads",
        # File stunting (Excel/PDF/dokumen); DB hanya menyimpan path relatif terhadap folder ini.
        STUNTING_FILE_DIR=Path(
            os.environ.get("APBD_STUNTING_FILE_DIR", PROJECT_DIR / "data" / "stunting_files")
        ),
        STUNTING_MAX_PDF_MB=_env_int("APBD_STUNTING_MAX_PDF_MB", 20),
        # Tampilkan statistik sebelum PDF resmi diunggah (berlabel "data sementara").
        STUNTING_SHOW_DRAFT=os.environ.get("APBD_STUNTING_SHOW_DRAFT", "1").strip().lower()
        not in {"0", "false", "no"},
        APBD_ENV=os.environ.get("APBD_ENV", "development").strip().lower(),
        SECRET_KEY=os.environ.get("APBD_SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("APBD_COOKIE_SECURE", "").lower()
        in {"1", "true", "yes"},
        PERFORMANCE_LOGGING=os.environ.get(
            "APBD_PERFORMANCE_LOGGING", ""
        ).lower()
        in {"1", "true", "yes"},
        # Batas keras seluruh body request; file Excel sendiri dibatasi 5 MB di impor.
        MAX_CONTENT_LENGTH=int(os.environ.get("APBD_MAX_UPLOAD_MB", "6")) * 1024 * 1024,
        CSP_ENFORCE=_env_flag("APBD_CSP_ENFORCE"),
        # WAL aktif kecuali dimatikan eksplisit (mis. DB di sistem file jaringan).
        SQLITE_WAL=os.environ.get("APBD_SQLITE_WAL", "1").strip().lower()
        not in {"0", "false", "no"},
        TRUSTED_PROXY=os.environ.get("APBD_TRUSTED_PROXY", "").strip().lower(),
        # Sesi admin: keluar otomatis setelah tidak aktif, dan batas umur sesi walau aktif.
        ADMIN_IDLE_MINUTES=_env_int("APBD_ADMIN_IDLE_MINUTES", 60),
        ADMIN_SESSION_HOURS=_env_int("APBD_ADMIN_SESSION_HOURS", 12),
        LOGIN_LIMIT_IP=_env_int("APBD_LOGIN_LIMIT_IP", 5),
        LOGIN_LIMIT_USERNAME=_env_int("APBD_LOGIN_LIMIT_USERNAME", 20),
        SHORTLINK_LIMIT_HOUR=_env_int("APBD_SHORTLINK_LIMIT_HOUR", 5),
        SHORTLINK_LIMIT_DAY=_env_int("APBD_SHORTLINK_LIMIT_DAY", 20),
        SHORTLINK_LIMIT_GLOBAL_DAY=_env_int("APBD_SHORTLINK_LIMIT_GLOBAL_DAY", 100),
        PUBLIC_HOSTS=[
            host.strip().lower()
            for host in os.environ.get("APBD_PUBLIC_HOSTS", "").split(",")
            if host.strip()
        ],
    )
    if test_config:
        app.config.update(test_config)
    if app.config["TRUSTED_PROXY"] not in {"", "cloudflare"}:
        raise ValueError("APBD_TRUSTED_PROXY hanya mendukung nilai 'cloudflare'.")
    secret_key = app.config["SECRET_KEY"]
    if not secret_key or (isinstance(secret_key, str) and not secret_key.strip()):
        if app.config["APBD_ENV"] == "production":
            raise RuntimeError("APBD_SECRET_KEY wajib diatur pada mode produksi.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)
        app.logger.warning(
            "APBD_SECRET_KEY belum diatur; sesi tidak bertahan setelah aplikasi dimulai ulang."
        )
    if app.config["PERFORMANCE_LOGGING"]:
        app.logger.setLevel("INFO")

    database_path = Path(app.config["DATABASE_PATH"])
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with _startup_schema_lock(database_path):
        if (
            "DATABASE_PATH" not in (test_config or {})
            and not os.environ.get("APBD_DATABASE")
        ):
            initialize_database_file(database_path, LEGACY_DATABASE_PATH)
        schema_version_before = get_schema_version(database_path)
        fresh_database = not has_application_tables(database_path)
        if not fresh_database and schema_version_before < LEGACY_SCHEMA_VERSION:
            run_legacy_migrations(database_path)
        engine = create_engine(
            f"sqlite:///{database_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        @event.listens_for(engine, "connect")
        def configure_sqlite_connection(connection, _record):
            """Per-connection settings: FK checks, wait on locks, WAL-safe sync level."""
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            # Tunggu hingga 5 detik bila worker lain sedang menulis, alih-alih langsung gagal.
            cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
            if app.config["SQLITE_WAL"]:
                cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

        # Mode jurnal tersimpan di file DB, cukup diatur sekali setelah migrasi.
        with engine.connect() as connection:
            journal_mode = connection.exec_driver_sql(
                "PRAGMA journal_mode=" + ("WAL" if app.config["SQLITE_WAL"] else "DELETE")
            ).scalar()
        if app.config["SQLITE_WAL"] and str(journal_mode).lower() != "wal":
            app.logger.warning(
                "SQLite tidak dapat beralih ke mode WAL (mode saat ini: %s).", journal_mode
            )

        Base.metadata.create_all(engine)
        with engine.begin() as connection:
            seed_stunting_regions(connection)
            seed_job_levels(connection)
            connection.execute(
                MaintenanceRun.__table__.insert().prefix_with("OR IGNORE"),
                {"task": REQUEST_EVENT_CLEANUP_TASK, "last_run_at": None},
            )
        budget_index = next(
            index
            for index in BudgetDetail.__table__.indexes
            if index.name
            == "ix_budget_details_year_stage_unit_subactivity_package"
        )
        budget_index.create(engine, checkfirst=True)

        if fresh_database:
            # Skema dibuat lengkap oleh create_all; tidak perlu migrasi bernomor.
            schema_version = LATEST_SCHEMA_VERSION
            set_schema_version(database_path, schema_version)
        else:
            if schema_version_before < LEGACY_SCHEMA_VERSION:
                set_schema_version(database_path, LEGACY_SCHEMA_VERSION)
            schema_version = run_numbered_migrations(
                database_path, max(schema_version_before, LEGACY_SCHEMA_VERSION)
            )
        if schema_version_before > LATEST_SCHEMA_VERSION:
            app.logger.warning(
                "Versi skema database (%s) lebih baru dari kode (%s); "
                "kemungkinan kode di-rollback. Pastikan kompatibel.",
                schema_version_before,
                LATEST_SCHEMA_VERSION,
            )
        elif schema_version != schema_version_before:
            app.logger.warning(
                "Skema database diperbarui dari versi %s ke %s.",
                schema_version_before,
                schema_version,
            )
        else:
            app.logger.info("Skema database versi %s.", schema_version)

    @event.listens_for(engine, "before_cursor_execute")
    def start_query_timer(
        _connection,
        _cursor,
        _statement,
        _parameters,
        context,
        _executemany,
    ):
        if (
            app.config["PERFORMANCE_LOGGING"]
            and has_request_context()
            and getattr(g, "_apbd_perf_start", None) is not None
        ):
            context._apbd_query_started_at = perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def finish_query_timer(
        _connection,
        _cursor,
        _statement,
        _parameters,
        context,
        _executemany,
    ):
        started_at = getattr(context, "_apbd_query_started_at", None)
        if started_at is not None and has_request_context():
            g._apbd_db_duration_ms += (perf_counter() - started_at) * 1000
            g._apbd_db_query_count += 1

    @app.before_request
    def start_api_request_timer():
        if (
            app.config["PERFORMANCE_LOGGING"]
            and request.endpoint
            in {
                "public_api.get_years",
                "public_api.get_stage",
                "public_api.get_tagging_summary",
                "public_api.get_public_tagging",
                "public_api.get_budget",
            }
        ):
            g._apbd_perf_start = perf_counter()
            g._apbd_db_duration_ms = 0.0
            g._apbd_db_query_count = 0

    @app.after_request
    def log_api_request_performance(response):
        started_at = getattr(g, "_apbd_perf_start", None)
        if started_at is not None:
            app.logger.info(
                "api_performance endpoint=%s status=%s duration_ms=%.1f "
                "db_execute_duration_ms=%.1f db_query_count=%d "
                "response_bytes=%s",
                request.endpoint,
                response.status_code,
                (perf_counter() - started_at) * 1000,
                g._apbd_db_duration_ms,
                g._apbd_db_query_count,
                response.content_length,
            )
        if (
            request.method == "GET"
            and response.status_code == 200
            and request.endpoint
            in {
                "public_api.get_years",
                "public_api.get_stage",
                "public_api.get_public_tagging_types",
                "public_api.get_tagging_summary",
                "public_api.get_stunting_options",
                "public_api.get_stunting_summary",
                "public_api.get_stunting_annual",
                "public_api.get_stunting_budget",
            }
        ):
            response.headers["Cache-Control"] = "public, max-age=30"
        if request.path.startswith(("/api/auth/", "/api/admin/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.after_request
    def apply_security_headers(response):
        """Add browser hardening headers without overriding route-specific values."""
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        headers.setdefault("X-Frame-Options", "DENY")
        csp_header = (
            "Content-Security-Policy"
            if app.config["CSP_ENFORCE"]
            else "Content-Security-Policy-Report-Only"
        )
        headers.setdefault(csp_header, CONTENT_SECURITY_POLICY)
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def handle_request_too_large(error):
        """Return the upload size limit as JSON for API callers."""
        if request.path.startswith("/api/admin/stunting/"):
            return jsonify(
                {"error": f"Ukuran file maksimal {app.config['STUNTING_MAX_PDF_MB']} MB (PDF) atau 5 MB (Excel)."}
            ), 413
        if request.path.startswith("/api/"):
            return jsonify({"error": MAX_IMPORT_SIZE_MESSAGE}), 413
        return error

    @app.after_request
    def record_public_request(response):
        """Record public page and API requests without storing caller identifiers."""
        endpoint = request.endpoint or ""
        public_pages = {
            "pages.index",
            "pages.public_tagging_page",
            "pages.public_realization_page",
            "pages.public_link_directory_page",
            "pages.public_budget_comparison_page",
            "pages.public_shortlink_page",
            "pages.public_stunting_dashboard_page",
            "pages.public_stunting_statistics_page",
            "pages.public_stunting_budget_page",
            "pages.public_stunting_files_page",
        }
        if endpoint in public_pages:
            event_type = "web"
        elif endpoint.startswith("public_api."):
            event_type = "api"
        else:
            return response

        route = request.url_rule.rule if request.url_rule is not None else request.path
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        cleanup_checked = False
        claimed = False
        try:
            with app.extensions["apbd_engine"].connect() as connection:
                connection.exec_driver_sql(f"PRAGMA busy_timeout={STATS_BUSY_TIMEOUT_MS}")
                connection.commit()
                try:
                    with app.extensions["apbd_session_factory"](
                        bind=connection
                    ) as database_session, database_session.begin():
                        for resolution in ("minute", "hour", "day"):
                            statement = sqlite_insert(RequestEvent).values(
                                event_type=event_type,
                                route=route,
                                resolution=resolution,
                                bucket_start=_request_bucket_start(now, resolution),
                                request_count=1,
                            )
                            database_session.execute(
                                statement.on_conflict_do_update(
                                    index_elements=[
                                        RequestEvent.event_type,
                                        RequestEvent.route,
                                        RequestEvent.resolution,
                                        RequestEvent.bucket_start,
                                    ],
                                    set_={
                                        "request_count": RequestEvent.request_count + 1,
                                    },
                                )
                            )

                        # Penanda lokal menghemat query; klaim di DB memastikan hanya satu
                        # worker yang membersihkan per 24 jam.
                        last_check = app.extensions["request_event_cleanup_at"]
                        if (
                            last_check is None
                            or now - last_check >= REQUEST_EVENT_CLEANUP_INTERVAL
                        ):
                            cleanup_checked = True
                            claimed = database_session.execute(
                                update(MaintenanceRun)
                                .where(
                                    MaintenanceRun.task == REQUEST_EVENT_CLEANUP_TASK,
                                    or_(
                                        MaintenanceRun.last_run_at.is_(None),
                                        MaintenanceRun.last_run_at
                                        <= now - REQUEST_EVENT_CLEANUP_INTERVAL,
                                    ),
                                )
                                .values(last_run_at=now)
                                .execution_options(synchronize_session=False)
                            ).rowcount == 1
                        if claimed:
                            database_session.execute(
                                delete(RequestEvent).where(
                                    or_(
                                        (
                                            RequestEvent.resolution == "minute"
                                        )
                                        & (
                                            RequestEvent.bucket_start
                                            < now - timedelta(hours=25)
                                        ),
                                        (
                                            RequestEvent.resolution == "hour"
                                        )
                                        & (
                                            RequestEvent.bucket_start
                                            < now - timedelta(days=8)
                                        ),
                                        (
                                            RequestEvent.resolution == "day"
                                        )
                                        & (
                                            RequestEvent.bucket_start
                                            < now - timedelta(days=366)
                                        ),
                                    )
                                )
                            )
                            delete_expired_rate_limits(database_session, now)
                finally:
                    connection.rollback()
                    connection.exec_driver_sql(
                        f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}"
                    )
                    connection.commit()
        except SQLAlchemyError as error:
            # Statistik bersifat best-effort dan tidak boleh menggagalkan respons.
            # Saat impor besar memegang kunci tulis lebih lama dari busy_timeout,
            # hitungan dilewati dengan peringatan singkat tanpa traceback.
            if isinstance(error, OperationalError) and "database is locked" in str(error):
                app.logger.warning(
                    "Statistik request dilewati karena database sedang dikunci (route=%s)",
                    route,
                )
            else:
                app.logger.exception(
                    "Tidak dapat mencatat request publik untuk route=%s", route
                )
        else:
            if cleanup_checked:
                app.extensions["request_event_cleanup_at"] = now
        return response

    policy_description = (
        "Admin dapat mengelola jenis tagging dan penandaan subkegiatan atau "
        "paket/kelompok. Data APBD dan referensi diperbarui melalui impor Excel."
    )
    with engine.begin() as connection:
        connection.execute(
            AdminNote.__table__.update()
            .where(AdminNote.key == "subkegiatan_tagging")
            .values(description=policy_description)
        )
        connection.execute(
            AdminNote.__table__.insert().prefix_with("OR IGNORE"),
            {
                "key": "subkegiatan_tagging",
                "description": policy_description,
            },
        )

    admin_username = os.environ.get("APBD_ADMIN_USERNAME")
    admin_password = os.environ.get("APBD_ADMIN_PASSWORD")
    if bool(admin_username) != bool(admin_password):
        raise ValueError(
            "APBD_ADMIN_USERNAME dan APBD_ADMIN_PASSWORD harus diatur bersama."
        )
    if admin_username and admin_password:
        # OR IGNORE: beberapa worker Gunicorn bisa start bersamaan; admin yang sudah
        # ada (termasuk yang baru dibuat worker lain) tidak diubah.
        with engine.begin() as connection:
            existing_admin = connection.execute(
                AdminUser.__table__.select().where(
                    AdminUser.username == admin_username
                )
            ).first()
            if existing_admin is None:
                connection.execute(
                    AdminUser.__table__.insert().prefix_with("OR IGNORE"),
                    {
                        "username": admin_username,
                        "password_hash": generate_password_hash(admin_password),
                        "is_active": True,
                    },
                )

    app.extensions["apbd_engine"] = engine
    app.extensions["apbd_session_factory"] = sessionmaker(
        bind=engine,
        expire_on_commit=False,
    )
    app.extensions["request_event_cleanup_at"] = None

    app.register_blueprint(
        pages_blueprint(FRONTEND_DIR),
    )
    app.register_blueprint(public_blueprint)
    app.register_blueprint(admin_blueprint)
    app.register_blueprint(shortlink_redirect_blueprint)
    return app

"""SQLite connection settings and once-per-day maintenance across workers."""

from datetime import datetime, timedelta

from app.models import MaintenanceRun, RequestEvent
from conftest import create_app


def pragmas(app, *names):
    with app.extensions["apbd_engine"].connect() as connection:
        return [connection.exec_driver_sql(f"PRAGMA {name}").scalar() for name in names]


def test_wal_mode_and_connection_pragmas(app):
    journal, busy, synchronous, foreign_keys = pragmas(
        app, "journal_mode", "busy_timeout", "synchronous", "foreign_keys"
    )
    assert journal == "wal"
    assert busy == 5000
    assert synchronous == 1  # NORMAL
    assert foreign_keys == 1


def test_wal_can_be_disabled(tmp_path):
    application = create_app({"SECRET_KEY": "x", "DATABASE_PATH": tmp_path / "d.sqlite3", "SQLITE_WAL": False})
    try:
        journal, busy = pragmas(application, "journal_mode", "busy_timeout")
        assert journal == "delete"
        assert busy == 5000
    finally:
        application.extensions["apbd_engine"].dispose()


def add_old_event(app, route):
    with app.extensions["apbd_session_factory"].begin() as session:
        session.add(RequestEvent(event_type="api", route=route, resolution="minute",
                                 bucket_start=datetime.utcnow() - timedelta(days=3), request_count=1))


def old_routes(app):
    with app.extensions["apbd_session_factory"]() as session:
        return sorted(
            row.route for row in session.query(RequestEvent).filter(
                RequestEvent.bucket_start < datetime.utcnow() - timedelta(days=2))
        )


def test_cleanup_runs_once_per_day_across_workers(app):
    second_worker = create_app({"SECRET_KEY": "x", "DATABASE_PATH": app.config["DATABASE_PATH"]})
    try:
        add_old_event(app, "/lama-1")
        app.test_client().get("/api/years")  # worker 1 mengklaim dan membersihkan
        assert old_routes(app) == []

        add_old_event(app, "/lama-2")
        second_worker.test_client().get("/api/years")  # worker 2: sudah diklaim < 24 jam
        assert old_routes(app) == ["/lama-2"]

        with app.extensions["apbd_session_factory"].begin() as session:
            session.get(MaintenanceRun, "request_events_cleanup").last_run_at = (
                datetime.utcnow() - timedelta(hours=25)
            )
        second_worker.extensions["request_event_cleanup_at"] = None
        second_worker.test_client().get("/api/years")  # klaim kedaluwarsa: worker 2 membersihkan
        assert old_routes(app) == []
    finally:
        second_worker.extensions["apbd_engine"].dispose()


def test_worker_checks_database_at_most_once_per_interval(app):
    app.test_client().get("/api/years")
    first_check = app.extensions["request_event_cleanup_at"]
    assert first_check is not None
    app.test_client().get("/api/years")
    assert app.extensions["request_event_cleanup_at"] == first_check


def test_locked_database_skips_statistics_without_failing_response(app, caplog):
    """A long write (e.g. a big import) must not turn public requests into errors."""
    import sqlite3

    blocker = sqlite3.connect(app.config["DATABASE_PATH"], timeout=0)
    blocker.execute("BEGIN IMMEDIATE")  # pegang kunci tulis > busy_timeout (5 detik)
    try:
        with caplog.at_level("WARNING"):
            response = app.test_client().get("/api/years")
        assert response.status_code == 200
        assert "Statistik request dilewati" in caplog.text
        assert "Traceback" not in caplog.text
    finally:
        blocker.rollback()
        blocker.close()


def test_concurrent_startup_on_fresh_database(tmp_path):
    """Dua worker Gunicorn start bersamaan tidak boleh gagal boot (tabel/admin baru)."""
    import threading

    path = tmp_path / "fresh.sqlite3"
    barrier = threading.Barrier(4)
    errors, apps = [], []

    def boot():
        barrier.wait()
        try:
            apps.append(create_app({
                "SECRET_KEY": "x", "DATABASE_PATH": path,
                "ADMIN_USERNAME": "admin-serentak", "ADMIN_PASSWORD": "kata-sandi-serentak",
            }))
        except Exception as error:  # pragma: no cover - dilaporkan lewat assert
            errors.append(error)

    threads = [threading.Thread(target=boot) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    try:
        assert errors == []
        assert len(apps) == 4
    finally:
        for application in apps:
            application.extensions["apbd_engine"].dispose()


def test_stats_write_restores_busy_timeout(client, app):
    assert client.get("/api/years").status_code == 200
    assert pragmas(app, "busy_timeout") == [5000]

"""Pagu di /api/realisasi: nilai per tingkat benar dan tanpa correlated subquery (O1)."""

from sqlalchemy import event, select

from app.models import (
    Activity,
    BudgetDetail,
    Indicator,
    JobLevel,
    OrganizationalUnit,
    Period,
    PerformanceTarget,
    Program,
    Subactivity,
    Unit,
    Year,
)
from conftest import budget_row, create_year_and_stage, import_budget, make_budget_workbook

SUB_UNIT = "1.01.0.00.0.00.01.0001"
OTHER_UNIT = "1.01.0.00.0.00.01.0002"


def seed_targets(app):
    """Tambah satu target per tingkat untuk SUB_UNIT; kembalikan id periode."""
    with app.extensions["apbd_session_factory"]() as session:
        year_id = session.scalar(select(Year.id).where(Year.name == 2026))
        unit_id = session.scalar(
            select(OrganizationalUnit.id).where(
                OrganizationalUnit.code == SUB_UNIT, OrganizationalUnit.year_id == year_id
            )
        )

        def by_code(model, code):
            return session.scalar(
                select(model.id).where(model.code == code, model.year_id == year_id)
            )

        jobs = {
            "Sub Unit": unit_id,
            "Program": by_code(Program, "1.01.01"),
            "Kegiatan": by_code(Activity, "1.01.01.2.01"),
            "Sub Kegiatan": by_code(Subactivity, "1.01.01.2.01.0001"),
        }
        assert all(jobs.values()), jobs
        indicator = Indicator(name="Indikator uji")
        unit = Unit(name="Dokumen")
        period = Period(name="Triwulan I")
        session.add_all([indicator, unit, period])
        session.flush()
        for level_name, job_id in jobs.items():
            level = session.query(JobLevel).filter_by(name=level_name).one_or_none()
            if level is None:
                level = JobLevel(name=level_name)
                session.add(level)
            session.flush()
            session.add(
                PerformanceTarget(
                    organizational_unit_id=unit_id,
                    year_id=year_id,
                    job_id=job_id,
                    job_level_id=level.id,
                    indicator_id=indicator.id,
                    unit_id=unit.id,
                    target=1,
                )
            )
        session.commit()
        return period.id


def test_realization_budget_uses_latest_stage_without_correlated_subquery(app, admin, client):
    first_stage = create_year_and_stage(admin)
    old_rows = [budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 9_999)]
    assert import_budget(admin, 2026, first_stage, make_budget_workbook(old_rows)).status_code == 201

    latest_stage = create_year_and_stage(admin, code=2, name="Perubahan APBD")
    rows = [
        budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 1_000),
        budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0002", 2_000),
        budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.02", "1.01.02.2.01.0001", 4_000),
        budget_row(OTHER_UNIT, "Bidang Lain", "1.01.01", "1.01.01.2.01.0001", 8_000),
    ]
    assert import_budget(admin, 2026, latest_stage, make_budget_workbook(rows)).status_code == 201
    period_id = seed_targets(app)

    statements = []
    engine = app.extensions["apbd_engine"]

    def record(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get(f"/api/realisasi?year=2026&period_id={period_id}&limit=100")
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.get_json()

    budgets = {row["level"]: row["budget"] for row in response.get_json()["rows"]}
    # Hanya tahapan terakhir, hanya SUB_UNIT, dijumlah sesuai tingkat pekerjaan.
    assert budgets == {
        "Sub Unit": 7_000,
        "Program": 3_000,
        "Kegiatan": 3_000,
        "Sub Kegiatan": 1_000,
    }

    realization_queries = [s for s in statements if "FROM performance_targets" in s]
    assert realization_queries
    for statement in realization_queries:
        # Pagu lewat GROUP BY yang di-join, bukan subquery per baris.
        assert "budget_details.organizational_unit_id = performance_targets" not in statement
        assert "ORDER BY budget_details.id DESC" not in statement


def test_realization_budget_is_null_without_budget_rows(app, admin, client):
    stage_id = create_year_and_stage(admin)
    assert import_budget(admin, 2026, stage_id).status_code == 201
    period_id = seed_targets(app)
    with app.extensions["apbd_session_factory"]() as session:
        session.query(BudgetDetail).delete()
        session.commit()

    response = client.get(f"/api/realisasi?year=2026&period_id={period_id}&limit=100")
    assert response.status_code == 200, response.get_json()
    rows = response.get_json()["rows"]
    assert len(rows) == 4
    assert all(row["budget"] is None for row in rows)


def test_realization_rekap_fallback_percentage_and_note_visibility(app, admin, client):
    """K13: e-Monev dipakai bila ada, e-Rekap bila tidak; % dihitung server; Keterangan hanya admin."""
    from app.models import PerformanceResult

    stage = create_year_and_stage(admin)
    rows = [
        budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 1_000),
        budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0002", 3_000),
    ]
    assert import_budget(admin, 2026, stage, make_budget_workbook(rows)).status_code == 201
    period_id = seed_targets(app)
    with app.extensions["apbd_session_factory"]() as session:
        details = session.scalars(select(BudgetDetail).order_by(BudgetDetail.id)).all()
        details[0].realization = 400
        details[1].realization = 1_100
        sub_level = session.scalar(select(JobLevel.id).where(JobLevel.name == "Sub Kegiatan"))
        target = session.scalar(
            select(PerformanceTarget).where(PerformanceTarget.job_level_id == sub_level)
        )
        session.add(
            PerformanceResult(
                performance_target_id=target.id,
                period_id=period_id,
                realized_budget=250,
                target_period=2,
                achievement=1,
                note="rahasia admin",
                evidence_url="https://contoh.test/bukti",
            )
        )
        session.commit()

    public = client.get(f"/api/realisasi?year=2026&period_id={period_id}&limit=100").get_json()
    by_level = {row["level"]: row for row in public["rows"]}
    # Sub Kegiatan memakai e-Monev (250 dari pagu 1.000); tingkat lain memakai jumlah e-Rekap.
    assert by_level["Sub Kegiatan"]["realization"] == 250
    assert by_level["Sub Kegiatan"]["realization_source"] == "emonev"
    assert by_level["Sub Kegiatan"]["realization_percentage"] == 25.0
    assert by_level["Program"]["realization"] == 1_500
    assert by_level["Program"]["realization_source"] == "rekap"
    assert by_level["Program"]["realization_percentage"] == 37.5
    assert all("note" not in row and "evidence_url" not in row for row in public["rows"])

    admin_rows = admin.get(f"/api/admin/realisasi?year=2026&period_id={period_id}&limit=100").get_json()["rows"]
    notes = [row.get("note") for row in admin_rows]
    assert "rahasia admin" in notes
    assert any(row.get("evidence_url") for row in admin_rows)
    assert all("realization_percentage" in row for row in admin_rows)


def test_public_realization_is_a_tree_with_kegiatan_rows(app, admin, client):
    """Program > Kegiatan > Sub Kegiatan; Kegiatan tanpa target dibuatkan baris ringkasan."""
    stage = create_year_and_stage(admin)
    rows = [
        budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 1_000),
        budget_row(SUB_UNIT, "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0002", 3_000),
    ]
    assert import_budget(admin, 2026, stage, make_budget_workbook(rows)).status_code == 201
    period_id = seed_targets(app)
    with app.extensions["apbd_session_factory"]() as session:
        # Sumber e-Monev tidak punya indikator tingkat Kegiatan: hapus target itu.
        level_id = session.scalar(select(JobLevel.id).where(JobLevel.name == "Kegiatan"))
        for target in session.scalars(
            select(PerformanceTarget).where(PerformanceTarget.job_level_id == level_id)
        ):
            session.delete(target)
        session.commit()
    data = client.get(f"/api/realisasi?year=2026&period_id={period_id}&limit=100").get_json()
    levels = [(row["level"], row["depth"]) for row in data["rows"] if row["level"] != "Sub Unit"]
    assert levels == [("Program", 0), ("Kegiatan", 1), ("Sub Kegiatan", 2)]
    kegiatan = next(row for row in data["rows"] if row["level"] == "Kegiatan")
    assert kegiatan["budget"] == 4_000 and kegiatan["indicator"] is None
    sub = next(row for row in data["rows"] if row["level"] == "Sub Kegiatan")
    assert sub["indicator"] == "Indikator uji"
    assert data["total"] == len(data["rows"])

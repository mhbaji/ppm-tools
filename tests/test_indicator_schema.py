"""Skema indikator pembangunan: dibuat di DB baru dan lama, constraint, hapus berantai."""

import sqlite3
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import (
    DevelopmentIndicator,
    IndicatorAchievement,
    IndicatorTagging,
    IndicatorTaggingType,
    IndicatorTarget,
    Unit,
)
from app.schema_migration import LATEST_SCHEMA_VERSION, get_schema_version
from conftest import create_app

TABLES = (
    "indicator_tagging_types",
    "development_indicators",
    "indicator_taggings",
    "indicator_targets",
    "indicator_achievements",
)


def boot(path):
    application = create_app({"SECRET_KEY": "x", "DATABASE_PATH": path})
    application.extensions["apbd_engine"].dispose()
    return application


def schema_sql(path):
    with sqlite3.connect(path) as connection:
        return sorted(
            row[0]
            for row in connection.execute(
                "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL "
                "AND name NOT LIKE 'sqlite_%' AND tbl_name LIKE '%indicator%'"
            )
        )


def test_existing_database_gets_indicator_tables_without_version_bump(tmp_path):
    fresh = tmp_path / "baru.sqlite3"
    boot(fresh)
    existing = tmp_path / "lama.sqlite3"
    boot(existing)
    with sqlite3.connect(existing) as connection:  # tiru DB sebelum dev1
        for table in reversed(TABLES):
            connection.execute(f"DROP TABLE {table}")
    boot(existing)
    assert schema_sql(existing) == schema_sql(fresh)
    assert get_schema_version(existing) == LATEST_SCHEMA_VERSION


@pytest.fixture
def session(app):
    with app.extensions["apbd_session_factory"]() as database_session:
        yield database_session


def make_indicator(session, code="IND-001"):
    unit = session.scalar(select(Unit).where(Unit.name == "Persen"))
    if unit is None:
        unit = Unit(name="Persen")
    indicator = DevelopmentIndicator(code=code, name=f"Indikator {code}", unit=unit, level="daerah")
    session.add(indicator)
    session.flush()
    return indicator


def make_tagging_type(session, code="RPJMD-2025", flush=True, **fields):
    values = {"name": code, "category": "rpjmd", "year_start": 2025, "year_end": 2029} | fields
    tagging_type = IndicatorTaggingType(code=code, **values)
    session.add(tagging_type)
    if flush:
        session.flush()
    return tagging_type


@pytest.mark.parametrize(
    ("model", "fields"),
    [
        ("tagging", {"category": "renja"}),  # Renja dibaca dari data realisasi
        ("tagging", {"year_start": 2030, "year_end": 2025}),
        ("indicator", {"level": "kegiatan"}),  # minimal tingkat program
        ("indicator", {"polarity": "netral"}),
    ],
)
def test_check_constraints_reject_invalid_values(session, model, fields):
    if model == "tagging":
        make_tagging_type(session, flush=False, **fields)
    else:
        indicator = make_indicator(session)
        for key, value in fields.items():
            setattr(indicator, key, value)
    with pytest.raises(IntegrityError):
        session.flush()


def test_unique_constraints(session):
    indicator = make_indicator(session)
    tagging_type = make_tagging_type(session)
    session.add_all([
        IndicatorTarget(indicator=indicator, tagging_type=tagging_type, year=2026, value=1),
        IndicatorTarget(indicator=indicator, tagging_type=tagging_type, year=2026, value=2),
    ])
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    indicator = make_indicator(session)
    session.add_all([
        IndicatorAchievement(indicator=indicator, year=2026, value=1),
        IndicatorAchievement(indicator=indicator, year=2026, value=2),
    ])
    with pytest.raises(IntegrityError):
        session.flush()


def test_deleting_indicator_removes_its_values_and_taggings(session):
    indicator = make_indicator(session)
    rpjmd = make_tagging_type(session)
    rkpd = make_tagging_type(
        session, "RKPD-2026", category="rkpd", year_start=2026, year_end=2026, reference=rpjmd
    )
    session.add_all([
        IndicatorTagging(indicator=indicator, tagging_type=rpjmd, group_label="Sasaran 1"),
        IndicatorTagging(indicator=indicator, tagging_type=rkpd),
        IndicatorTarget(indicator=indicator, tagging_type=rpjmd, year=2026, value=Decimal("10.5")),
        IndicatorTarget(indicator=indicator, tagging_type=rkpd, year=2026, text_value="Baik"),
        IndicatorAchievement(indicator=indicator, year=2026, value=Decimal("9.75")),
    ])
    session.commit()
    assert session.get(IndicatorTarget, 1).value == Decimal("10.5000")

    session.delete(indicator)
    session.commit()
    for model in (IndicatorTagging, IndicatorTarget, IndicatorAchievement):
        assert session.scalars(select(model)).all() == []
    assert len(session.scalars(select(IndicatorTaggingType)).all()) == 2


def test_deleting_reference_document_keeps_dependent_document(session):
    rpjmd = make_tagging_type(session)
    make_tagging_type(
        session, "RKPD-2026", category="rkpd", year_start=2026, year_end=2026, reference=rpjmd
    )
    session.commit()
    session.delete(rpjmd)
    session.commit()
    session.expire_all()
    rkpd = session.scalar(select(IndicatorTaggingType).where(IndicatorTaggingType.code == "RKPD-2026"))
    assert rkpd.reference_tagging_type_id is None

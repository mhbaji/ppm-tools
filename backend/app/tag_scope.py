"""Cakupan satu baris tagging: sub kegiatan, paket/kelompok, atau rekening belanja.

- paket None, rekening None : seluruh sub kegiatan (di sub unit itu)
- paket P,    rekening None : seluruh paket/kelompok P
- rekening A                : hanya rekening A pada paket yang tersimpan (None = rincian tanpa paket)
"""

from sqlalchemy import and_, func, or_, select, tuple_

from .models import BudgetDetail, JobLevel, Period, PerformanceResult, PerformanceTarget, SubactivityTagging


def covers(keys, package_id, account_id) -> bool:
    """True bila rincian (paket, rekening) tercakup salah satu kunci (paket, rekening) tagging."""
    return (
        (None, None) in keys
        or (package_id is not None and (package_id, None) in keys)
        or (account_id is not None and (package_id, account_id) in keys)
    )


def match_condition():
    """Syarat SQL: baris anggaran ``BudgetDetail`` tercakup baris ``SubactivityTagging``."""
    return or_(
        and_(
            SubactivityTagging.account_id.is_(None),
            or_(
                SubactivityTagging.package_group_id.is_(None),
                SubactivityTagging.package_group_id == BudgetDetail.package_group_id,
            ),
        ),
        and_(
            SubactivityTagging.account_id == BudgetDetail.account_id,
            SubactivityTagging.package_group_id.is_not_distinct_from(BudgetDetail.package_group_id),
        ),
    )


def emonev_realization(session, year_id: int, pairs) -> dict[tuple[int, int], dict[str, float]]:
    """Realisasi e-Monev tingkat sub kegiatan: {(sub unit, sub kegiatan): {periode: nilai}}."""
    result: dict[tuple[int, int], dict[str, float]] = {}
    level_id = session.scalar(
        select(JobLevel.id).where(func.lower(func.replace(JobLevel.name, "_", " ")) == "sub kegiatan")
    )
    if not pairs or level_id is None:
        return result
    period_names = dict(session.execute(select(Period.id, Period.name)).all())
    for unit_id, subactivity_id, period_id, amount in session.execute(
        select(
            PerformanceTarget.organizational_unit_id,
            PerformanceTarget.job_id,
            PerformanceResult.period_id,
            func.max(PerformanceResult.realized_budget),
        )
        .join(PerformanceResult, PerformanceResult.performance_target_id == PerformanceTarget.id)
        .where(
            PerformanceTarget.year_id == year_id,
            PerformanceTarget.job_level_id == level_id,
            tuple_(PerformanceTarget.organizational_unit_id, PerformanceTarget.job_id).in_(set(pairs)),
            PerformanceResult.realized_budget.is_not(None),
        )
        .group_by(
            PerformanceTarget.organizational_unit_id, PerformanceTarget.job_id, PerformanceResult.period_id
        )
    ).all():
        result.setdefault((unit_id, subactivity_id), {})[period_names.get(period_id, str(period_id))] = float(amount or 0)
    return result


def latest_value(session, values: dict[str, float]) -> float:
    """Nilai periode terakhir yang ada."""
    names = session.scalars(select(Period.name).order_by(Period.id.desc())).all()
    return next((values[name] for name in names if name in values), 0.0)


def effective_keys(keys) -> list:
    """Buang kunci (paket, rekening) yang sudah tercakup kunci lain yang lebih luas,
    agar anggaran tidak terhitung dua kali."""
    if (None, None) in keys:
        return [(None, None)]
    return [
        (package_id, account_id)
        for package_id, account_id in keys
        if account_id is None or package_id is None or (package_id, None) not in keys
    ]

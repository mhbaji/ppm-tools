"""API tagging publik: ringkasan, jenis, dan daftar."""

from ..public_helpers import _latest_realization, _period_label, _public_tagging_data

from collections import defaultdict
from io import BytesIO
from typing import Any

from flask import jsonify, request, send_file
from sqlalchemy import func, select, tuple_

from ...oppkpke_export import build_oppkpke_workbook
from ...tag_scope import covers
from ...tagging_subtypes import subtagging_summary
from ...models import (
    TaggingSubtype,
    BudgetDetail,
    PerformanceResult,
    TaggingType,
    JobLevel,
    Period,
    OrganizationalUnit,
    SubactivityTagging,
    PerformanceTarget,
    Year,
)
from ..common import (
    APIError,
    get_session,
    requested_stage_id,
    requested_year,
)
from . import public_blueprint


@public_blueprint.get("/tagging-summary")
def get_tagging_summary():
    """Aggregate tagging coverage, budget, and realization metrics."""
    with get_session() as session:
        year = requested_year(session)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        stage_id = requested_stage_id(session, year)
        filters = (
            BudgetDetail.year_id == year_id,
            BudgetDetail.stage_id == stage_id,
        )
        metrics_row = session.execute(
            select(
                func.count(),
                func.count(func.distinct(BudgetDetail.organizational_unit_id)),
                func.count(func.distinct(BudgetDetail.affair_id)),
                func.count(func.distinct(BudgetDetail.affair_field_id)),
                func.count(func.distinct(BudgetDetail.program_id)),
                func.count(func.distinct(BudgetDetail.activity_id)),
                func.count(func.distinct(BudgetDetail.subactivity_id)),
                func.sum(func.coalesce(BudgetDetail.budget, 0)),
            ).where(*filters)
        ).one()
        rows = session.execute(
            select(
                BudgetDetail.subactivity_id,
                BudgetDetail.organizational_unit_id,
                BudgetDetail.package_group_id,
                BudgetDetail.budget,
                BudgetDetail.account_id,
            ).where(
                BudgetDetail.year_id == year_id,
                BudgetDetail.stage_id == stage_id,
            )
        ).all()
        periods = [
            {"id": period_id, "name": name, "label": _period_label(name)}
            for period_id, name in session.execute(
                select(Period.id, Period.name).order_by(Period.id)
            ).all()
        ]
        activity_keys = {
            (organizational_unit_id, subactivity_id)
            for subactivity_id, organizational_unit_id, *_ in rows
        }
        level_id = session.scalar(
            select(JobLevel.id).where(
                func.lower(
                    func.replace(JobLevel.name, "_", " ")
                ) == "sub kegiatan"
            )
        )
        realization_by_activity: dict[
            tuple[int, int], dict[str, float]
        ] = defaultdict(dict)
        if activity_keys and level_id is not None:
            realization_rows = session.execute(
                select(
                    PerformanceTarget.organizational_unit_id,
                    PerformanceTarget.job_id,
                    PerformanceResult.period_id,
                    func.max(PerformanceResult.realized_budget),
                )
                .join(PerformanceResult)
                .where(
                    PerformanceTarget.year_id == year_id,
                    PerformanceTarget.job_level_id == level_id,
                    tuple_(
                        PerformanceTarget.organizational_unit_id,
                        PerformanceTarget.job_id,
                    ).in_(activity_keys),
                    PerformanceResult.realized_budget.is_not(None),
                )
                .group_by(
                    PerformanceTarget.organizational_unit_id,
                    PerformanceTarget.job_id,
                    PerformanceResult.period_id,
                )
            ).all()
            period_names = {period["id"]: period["name"] for period in periods}
            for unit_id, activity_id, period_id, amount in realization_rows:
                realization_by_activity[(unit_id, activity_id)][
                    period_names.get(period_id, str(period_id))
                ] = float(amount or 0)
        names = dict(
            session.execute(
                select(TaggingType.code, TaggingType.name).where(
                    TaggingType.year_id == year_id
                )
            ).all()
        )
        tagging_rows = session.execute(
            select(
                SubactivityTagging.organizational_unit_id,
                SubactivityTagging.subactivity_id,
                SubactivityTagging.package_group_id,
                TaggingType.code,
                SubactivityTagging.account_id,
            )
            .join(TaggingType)
            .where(SubactivityTagging.year_id == year_id)
        ).all()

    tags_by_pair: dict[tuple[int, int], dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for organizational_unit_id, subactivity_id, package_id, tagging_code, account_id in tagging_rows:
        tags_by_pair[(organizational_unit_id, subactivity_id)][str(tagging_code)].add(
            (package_id, account_id)
        )
    type_stats: dict[str, dict[str, Any]] = {
        str(code): {
            "code": str(code),
            "name": name,
            "sub_units": set(),
            "subactivities": set(),
            "packages": set(),
            "budget": 0,
            "count": 0,
        }
        for code, name in names.items()
    }
    untagged_rows = 0
    untagged_subactivities: set[tuple[int, int]] = set()
    all_subactivities: set[tuple[int, int]] = set()
    tagged_subactivities: set[tuple[int, int]] = set()
    tagged_organizational_units: set[int] = set()
    realization_totals = {period["name"]: 0.0 for period in periods}
    for subactivity_id, organizational_unit_id, package_id, budget, account_id in rows:
        subactivity_key = (organizational_unit_id, subactivity_id)
        all_subactivities.add(subactivity_key)
        tags = {
            code
            for code, keys in tags_by_pair.get(subactivity_key, {}).items()
            if covers(keys, package_id, account_id)
        }
        if not tags:
            untagged_rows += 1
            untagged_subactivities.add(subactivity_key)
        else:
            tagged_subactivities.add(subactivity_key)
            tagged_organizational_units.add(organizational_unit_id)
        for code in tags:
            stats = type_stats.get(str(code))
            if stats is not None:
                stats["count"] += 1
                stats["sub_units"].add(organizational_unit_id)
                stats["subactivities"].add(subactivity_key)
                if package_id is not None:
                    stats["packages"].add(
                        (organizational_unit_id, subactivity_id, package_id)
                    )
                stats["budget"] += budget or 0
    for activity_key in all_subactivities:
        values = realization_by_activity.get(activity_key, {})
        for name, amount in values.items():
            realization_totals[name] = realization_totals.get(name, 0.0) + amount

    total_budget = float(metrics_row[7] or 0)
    realization_total = sum(
        _latest_realization(realization_by_activity.get(key, {}), periods)
        for key in all_subactivities
    )
    percentage = (
        lambda amount: round(amount * 100 / total_budget, 2)
        if total_budget
        else 0
    )
    period_metrics = {
        period["name"]: {
            "label": period["label"],
            "realization": realization_totals.get(period["name"], 0.0),
            "percentage": percentage(realization_totals.get(period["name"], 0.0)),
        }
        for period in periods
    }

    tagging_type = []
    for stats in type_stats.values():
        tagging_type.append(
            {
                "code": stats["code"],
                "name": stats["name"],
                "count": stats["count"],
                "opd_count": len(stats["sub_units"]),
                "sub_unit_count": len(stats["sub_units"]),
                "subactivity_count": len(stats["subactivities"]),
                "package_count": len(stats["packages"]),
                "budget": stats["budget"],
            }
        )
    tagging_type.sort(
        key=lambda item: (str(item["name"]).casefold(), str(item["code"]))
    )
    return jsonify(
        {
            "year": year,
            "tahapan_id": stage_id,
            "total_rows": len(rows),
            "total_budget": total_budget,
            "untagged_rows": untagged_rows,
            "opd_count": len(tagged_organizational_units),
            "sub_unit_count": len(tagged_organizational_units),
            "total_apbd_subactivities": len(all_subactivities),
            "total_subactivities": len(tagged_subactivities),
            "untagged_subactivities": len(untagged_subactivities),
            "tagging_types": tagging_type,
            "metrics": {
                "total": metrics_row[0] or 0,
                "sub_units": metrics_row[1] or 0,
                "urusan": metrics_row[2] or 0,
                "bidang_urusan": metrics_row[3] or 0,
                "program": metrics_row[4] or 0,
                "kegiatan": metrics_row[5] or 0,
                "subactivities": metrics_row[6] or 0,
                "total_budget": total_budget,
                "realization_total": realization_total,
                "realization_by_period": realization_totals,
                "percentage_total": percentage(realization_total),
                "period_metrics": period_metrics,
            },
        }
    )


@public_blueprint.get("/tagging-types")
def get_public_tagging_types():
    """List public tagging types for the selected year."""
    with get_session() as session:
        year = requested_year(session)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        types = session.execute(
            select(TaggingType.id, TaggingType.code, TaggingType.name)
            .where(TaggingType.year_id == year_id)
            .order_by(TaggingType.name, TaggingType.code)
        ).all()
        subtypes: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for subtype in session.scalars(
            select(TaggingSubtype)
            .where(TaggingSubtype.year_id == year_id)
            .order_by(TaggingSubtype.sort_order, TaggingSubtype.name)
        ).all():
            subtypes[subtype.tagging_type_id].append({"id": subtype.id, "name": subtype.name})
    return jsonify(
        {
            "year": year,
            "tagging_types": [
                {"code": code, "name": name, "subtypes": subtypes.get(type_id, [])}
                for type_id, code, name in types
            ],
        }
    )


def _oppkpke_file(session, year, year_id, tagging_code, items, periods, subtagging_filter):
    """Berkas Excel Format OPPKPKE untuk item tagging yang sudah disaring."""
    type_id = session.scalar(
        select(TaggingType.id).where(TaggingType.code == tagging_code, TaggingType.year_id == year_id)
    )
    strategies = [] if subtagging_filter is not None else list(session.scalars(
        select(TaggingSubtype.name)
        .where(TaggingSubtype.tagging_type_id == type_id)
        .order_by(TaggingSubtype.sort_order, TaggingSubtype.name)
    ))
    impacts = dict(session.execute(
        select(SubactivityTagging.id, SubactivityTagging.impact).where(
            SubactivityTagging.year_id == year_id, SubactivityTagging.tagging_type_id == type_id
        )
    ).all())
    return send_file(
        BytesIO(build_oppkpke_workbook(items, periods, strategies, impacts)),
        as_attachment=True,
        download_name=f"oppkpke-{year}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@public_blueprint.get("/tagging")
def get_public_tagging():
    """Return filtered tagging details and summary metrics."""
    try:
        limit = int(request.args.get("limit", "10"))
        offset = int(request.args.get("offset", "0"))
        code_value = request.args.get("tagging_code", "")
        tagging_code = int(code_value) if code_value else None
    except ValueError as error:
        raise APIError(400, "Parameter daftar tagging tidak valid.") from error
    if not 1 <= limit <= 200 or offset < 0:
        raise APIError(400, "Limit harus 1–200 dan offset tidak boleh negatif.")
    if code_value and not code_value.isdecimal():
        raise APIError(400, "Parameter tagging_code tidak valid.")
    subtagging_value = request.args.get("subtagging_id", "")
    if subtagging_value not in {"", "none"} and not subtagging_value.isdecimal():
        raise APIError(400, "Parameter subtagging_id tidak valid.")
    subtagging_filter = (
        None if not subtagging_value else subtagging_value if subtagging_value == "none" else int(subtagging_value)
    )
    sub_unit_codes = request.args.getlist("skpd_code")
    if any(not code or len(code) > 100 for code in sub_unit_codes):
        raise APIError(400, "Parameter sub unit tidak valid.")

    export_format = request.args.get("format", "")
    if export_format not in {"", "oppkpke"} or (export_format and tagging_code is None):
        raise APIError(400, "Format unduhan tagging tidak valid.")

    with get_session() as session:
        year = requested_year(session)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        stage_id = requested_stage_id(session, year)
        if sub_unit_codes:
            valid_codes = set(
                session.scalars(
                    select(OrganizationalUnit.code).where(
                        OrganizationalUnit.year_id == year_id,
                        OrganizationalUnit.code.in_(sub_unit_codes),
                    )
                ).all()
            )
            if valid_codes != set(sub_unit_codes):
                raise APIError(400, "Sub unit tidak tersedia untuk tahun tersebut.")
        if export_format == "oppkpke":
            items, _, periods, _ = _public_tagging_data(
                session, year_id, stage_id, tagging_code, request.args.get("q", "").strip(),
                0, None, list(dict.fromkeys(sub_unit_codes)) or None, subtagging_filter,
            )
            return _oppkpke_file(session, year, year_id, tagging_code, items, periods, subtagging_filter)
        items, summary, periods, total = _public_tagging_data(
            session,
            year_id,
            stage_id,
            tagging_code,
            request.args.get("q", "").strip(),
            offset,
            limit,
            list(dict.fromkeys(sub_unit_codes)) or None,
            subtagging_filter,
        )
        if tagging_code is not None:
            type_id = session.scalar(
                select(TaggingType.id).where(
                    TaggingType.code == tagging_code, TaggingType.year_id == year_id
                )
            )
            by_subtagging = (
                subtagging_summary(session, year_id, stage_id, type_id) if type_id else None
            )
            summary["by_subtagging"] = by_subtagging if by_subtagging and by_subtagging["has_subtypes"] else None
    return jsonify(
        {
            "year": year,
            "tahapan_id": stage_id,
            "total": total,
            "limit": limit,
            "offset": offset,
            "summary": summary,
            "periods": periods,
            "items": items,
        }
    )

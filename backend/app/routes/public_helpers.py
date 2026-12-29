"""Query, workbook, and serialization helpers used by public API routes."""

from collections import defaultdict
from typing import Any

from openpyxl.cell import WriteOnlyCell
from openpyxl import Workbook
from sqlalchemy import and_, exists, func, or_, select, tuple_

from ..models import (
    SubactivityTaggingSubtype,
    TaggingSubtype,
    Account,
    FundingSource,
    Activity,
    Program,
    BudgetDetail,
    PerformanceResult,
    TaggingType,
    JobLevel,
    PackageGroup,
    Period,
    Department,
    Subactivity,
    OrganizationalUnit,
    SubactivityTagging,
    PerformanceTarget,
)
from .excel_helpers import safe_sheet_title
from .common import escape_like
from ..tag_scope import effective_keys, emonev_realization, match_condition

def _period_label(name: str) -> str:
    """Normalize realization period names for display."""
    value = name.strip()
    if value.casefold().startswith("realisasi "):
        value = value[len("realisasi "):].strip()
    if value.casefold().startswith("triwulan "):
        value = value[len("triwulan "):].strip()
    if value in {"1", "2", "3", "4"}:
        value = ("I", "II", "III", "IV")[int(value) - 1]
    return f"Triwulan {value}"

def _latest_realization(
    values: dict[str, float],
    periods: list[dict[str, Any]],
) -> float:
    """Return the most recent available realization amount."""
    return next(
        (
            values[period["name"]]
            for period in reversed(periods)
            if period["name"] in values
        ),
        0.0,
    )

def _public_tagging_data(
    session,
    year_id: int,
    stage_id: int,
    tagging_code: int | None,
    search: str,
    item_offset: int = 0,
    item_limit: int | None = None,
    sub_unit_codes: list[str] | None = None,
    subtagging_filter: int | str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], int]:
    """Build page details while aggregating summary data across all matches.

    ``subtagging_filter``: id sub tagging, atau "none" untuk baris tanpa sub tagging."""
    filters = [SubactivityTagging.year_id == year_id]
    if subtagging_filter == "none":
        filters.append(
            ~exists(
                select(1).where(SubactivityTaggingSubtype.tagging_id == SubactivityTagging.id)
            )
        )
    elif subtagging_filter is not None:
        filters.append(
            exists(
                select(1).where(
                    SubactivityTaggingSubtype.tagging_id == SubactivityTagging.id,
                    SubactivityTaggingSubtype.subtype_id == subtagging_filter,
                )
            )
        )
    if tagging_code is not None:
        filters.append(TaggingType.code == tagging_code)
    if sub_unit_codes:
        filters.append(OrganizationalUnit.code.in_(sub_unit_codes))
    if search:
        pattern = f"%{escape_like(search)}%"
        filters.append(
            or_(
                OrganizationalUnit.code.ilike(pattern, escape="\\"),
                OrganizationalUnit.name.ilike(pattern, escape="\\"),
                Department.name.ilike(pattern, escape="\\"),
                Subactivity.code.ilike(pattern, escape="\\"),
                Subactivity.name.ilike(pattern, escape="\\"),
                PackageGroup.name.ilike(pattern, escape="\\"),
                TaggingType.name.ilike(pattern, escape="\\"),
                BudgetDetail.package_group.has(
                    PackageGroup.name.ilike(pattern, escape="\\")
                ),
                BudgetDetail.account.has(
                    and_(
                        SubactivityTagging.account_id.is_not(None),
                        or_(
                            Account.code.ilike(pattern, escape="\\"),
                            Account.name.ilike(pattern, escape="\\"),
                        ),
                    )
                ),
            )
        )

    statement = (
        select(
            SubactivityTagging.id,
            SubactivityTagging.organizational_unit_id,
            OrganizationalUnit.code,
            OrganizationalUnit.name,
            SubactivityTagging.subactivity_id,
            Subactivity.code,
            Subactivity.name,
            func.min(Department.name),
            SubactivityTagging.package_group_id,
            func.min(PackageGroup.name),
            TaggingType.code,
            TaggingType.name,
            func.sum(func.coalesce(BudgetDetail.budget, 0)),
            func.min(BudgetDetail.department_id),
            func.min(BudgetDetail.program_id),
            func.min(BudgetDetail.activity_id),
            func.sum(func.coalesce(BudgetDetail.realization, 0)),
            func.count(BudgetDetail.realization),
            SubactivityTagging.account_id,
            func.min(Account.code),
            func.min(Account.name),
        )
        .select_from(SubactivityTagging)
        .join(OrganizationalUnit, OrganizationalUnit.id == SubactivityTagging.organizational_unit_id)
        .join(Subactivity, Subactivity.id == SubactivityTagging.subactivity_id)
        .join(TaggingType, TaggingType.id == SubactivityTagging.tagging_type_id)
        .outerjoin(
            PackageGroup,
            PackageGroup.id == SubactivityTagging.package_group_id,
        )
        .outerjoin(Account, Account.id == SubactivityTagging.account_id)
        .join(
            BudgetDetail,
            and_(
                BudgetDetail.year_id == year_id,
                BudgetDetail.stage_id == stage_id,
                BudgetDetail.organizational_unit_id == SubactivityTagging.organizational_unit_id,
                BudgetDetail.subactivity_id == SubactivityTagging.subactivity_id,
                match_condition(),
            ),
        )
        .join(Department, Department.id == BudgetDetail.department_id)
        .where(*filters)
        .group_by(
            SubactivityTagging.id,
            SubactivityTagging.organizational_unit_id,
            OrganizationalUnit.code,
            OrganizationalUnit.name,
            SubactivityTagging.subactivity_id,
            Subactivity.code,
            Subactivity.name,
            SubactivityTagging.package_group_id,
            SubactivityTagging.account_id,
            TaggingType.code,
            TaggingType.name,
        )
        .order_by(
            func.min(Department.name),
            OrganizationalUnit.code,
            Subactivity.code,
            PackageGroup.name,
            func.min(Account.code),
            TaggingType.name,
        )
    )
    rows = session.execute(statement).all()
    pairs = {(row[1], row[4]) for row in rows}
    realization_by_pair = emonev_realization(session, year_id, pairs)

    item_rows = (
        rows
        if item_limit is None
        else rows[item_offset : item_offset + item_limit]
    )
    # Realisasi e-Rekap (budget_details.realization) dipakai bila sub kegiatan tidak
    # punya realisasi dari data kinerja (e-Monev).
    # Kunci (paket, rekening) yang ditag per sub kegiatan, beserta anggaran dan e-Rekap-nya.
    key_values: dict[tuple[int, int], dict[tuple, tuple[int, int, int]]] = defaultdict(dict)
    for row in rows:
        key_values[(row[1], row[4])][(row[8], row[18])] = (
            int(row[12] or 0), int(row[16] or 0), int(row[17] or 0)
        )
    covered = {
        pair: [values[key] for key in effective_keys(values)]
        for pair, values in key_values.items()
    }
    rekap_by_pair = {
        pair: sum(value[1] for value in values)
        for pair, values in covered.items()
        if any(value[2] > 0 for value in values)
    }

    def pair_realization(pair: tuple[int, int], periods_: list[dict[str, Any]]) -> float:
        values = realization_by_pair.get(pair)
        if values:
            return _latest_realization(values, periods_)
        return float(rekap_by_pair.get(pair, 0))

    item_links: dict[int, list[int]] = {}
    subtype_names: dict[int, str] = {}
    if item_rows:
        from ..tagging_subtypes import links_for_taggings

        item_links = links_for_taggings(session, [row[0] for row in item_rows])
        wanted_ids = {subtype_id for ids in item_links.values() for subtype_id in ids}
        if wanted_ids:
            subtype_names = dict(
                session.execute(
                    select(TaggingSubtype.id, TaggingSubtype.name).where(TaggingSubtype.id.in_(wanted_ids))
                ).all()
            )

    program_names = {
        item_id: (code, name)
        for item_id, code, name in session.execute(
            select(Program.id, Program.code, Program.name).where(
                Program.id.in_({row[14] for row in item_rows})
            )
        ).all()
    } if item_rows else {}
    activity_names = {
        item_id: (code, name)
        for item_id, code, name in session.execute(
            select(Activity.id, Activity.code, Activity.name).where(
                Activity.id.in_({row[15] for row in item_rows})
            )
        ).all()
    } if item_rows else {}
    parent_keys = {
        (row[1], row[4])
        for row in item_rows
        if row[8] is None and row[18] is None
    }
    children_by_parent: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    if parent_keys:
        package_rows = session.execute(
            select(
                BudgetDetail.organizational_unit_id,
                BudgetDetail.subactivity_id,
                PackageGroup.id,
                PackageGroup.name,
                func.sum(func.coalesce(BudgetDetail.budget, 0)),
            )
            .join(PackageGroup, PackageGroup.id == BudgetDetail.package_group_id)
            .where(
                BudgetDetail.year_id == year_id,
                BudgetDetail.stage_id == stage_id,
                BudgetDetail.package_group_id.is_not(None),
                tuple_(
                    BudgetDetail.organizational_unit_id,
                    BudgetDetail.subactivity_id,
                ).in_(parent_keys),
            )
            .group_by(
                BudgetDetail.organizational_unit_id,
                BudgetDetail.subactivity_id,
                PackageGroup.id,
                PackageGroup.name,
            )
            .order_by(PackageGroup.name)
        ).all()
        for unit_id, activity_id, package_id, package_name, budget in package_rows:
            children_by_parent[(unit_id, activity_id)].append(
                {
                    "id": f"package:{unit_id}:{activity_id}:{package_id}",
                    "sub_unit_id": unit_id,
                    "sub_kegiatan_id": activity_id,
                    "paket_kelompok_id": package_id,
                    "paket_kelompok_name": package_name,
                    "budget": int(budget or 0),
                }
            )

    # Rekening belanja per (sub unit, sub kegiatan, paket); paket None = rincian tanpa paket.
    accounts: dict[tuple[int, int, int | None], list[dict[str, Any]]] = defaultdict(list)
    if item_rows:
        account_rows = session.execute(
            select(
                BudgetDetail.organizational_unit_id,
                BudgetDetail.subactivity_id,
                BudgetDetail.package_group_id,
                Account.code,
                Account.name,
                func.sum(func.coalesce(BudgetDetail.budget, 0)),
                FundingSource.name,
            )
            .join(Account, Account.id == BudgetDetail.account_id)
            .outerjoin(FundingSource, FundingSource.id == BudgetDetail.funding_source_id)
            .where(
                BudgetDetail.year_id == year_id,
                BudgetDetail.stage_id == stage_id,
                tuple_(
                    BudgetDetail.organizational_unit_id,
                    BudgetDetail.subactivity_id,
                ).in_({(row[1], row[4]) for row in item_rows}),
            )
            .group_by(
                BudgetDetail.organizational_unit_id,
                BudgetDetail.subactivity_id,
                BudgetDetail.package_group_id,
                Account.code,
                Account.name,
                FundingSource.name,
            )
            .order_by(Account.code, Account.name, FundingSource.name)
        ).all()
        for unit_id, activity_id, package_id, code, name, amount, funding in account_rows:
            entries = accounts[(unit_id, activity_id, package_id)]
            # Satu rekening dengan beberapa sumber dana tetap satu entri.
            if not entries or (entries[-1]["code"], entries[-1]["name"]) != (code, name):
                entries.append({"code": code, "name": name, "budget": 0, "sumber_dana": ""})
            entries[-1]["budget"] += int(amount or 0)
            if funding:
                entries[-1]["sumber_dana"] = "; ".join(filter(None, [entries[-1]["sumber_dana"], funding]))
        for (unit_id, activity_id), children in children_by_parent.items():
            for child in children:
                child["accounts"] = accounts.get((unit_id, activity_id, child["paket_kelompok_id"]), [])

    periods = [
        {"id": period_id, "name": name, "label": _period_label(name)}
        for period_id, name in session.execute(
            select(Period.id, Period.name).order_by(Period.id)
        ).all()
    ]
    organizational_unit_ids: set[int] = set()
    subactivities: set[tuple[int, int]] = set(key_values)
    packages: set[tuple[int, int, int]] = {
        (*pair, package_id)
        for pair, values in key_values.items()
        for package_id, _ in values
        if package_id is not None
    }
    department_ids: set[int] = set()
    program_ids: set[int] = set()
    realization_totals = {item["name"]: 0.0 for item in periods}
    for row in rows:
        organizational_unit_ids.add(row[1])
        department_ids.add(row[13])
        program_ids.add(row[14])
    for pair in subactivities:
        for name, amount in realization_by_pair.get(pair, {}).items():
            realization_totals[name] = realization_totals.get(name, 0) + amount
    budget = sum(value[0] for values in covered.values() for value in values)
    realization_total = sum(pair_realization(pair, periods) for pair in subactivities)
    total_apbd = int(
        session.scalar(
            select(func.sum(func.coalesce(BudgetDetail.budget, 0))).where(
                BudgetDetail.year_id == year_id, BudgetDetail.stage_id == stage_id
            )
        )
        or 0
    )
    summary = {
        "opd_count": len(organizational_unit_ids),
        "sub_unit_count": len(organizational_unit_ids),
        "department_count": len(department_ids),
        "program_count": len(program_ids),
        "kegiatan_count": len({row[15] for row in rows}),
        "total_apbd": total_apbd,
        "share_percent": round(budget * 100 / total_apbd, 2) if total_apbd else None,
        "subactivity_count": len(subactivities),
        "package_count": len(packages),
        "budget": budget,
        "realization_total": realization_total,
        "realization_percentage": round(realization_total * 100 / budget, 2)
        if budget
        else 0,
        "realization_by_period": realization_totals,
    }
    items = []
    for row in item_rows:
        unit_id, activity_id = row[1], row[4]
        pair = (unit_id, activity_id)
        realization = realization_by_pair.get(pair, {})
        items.append(
            {
                "id": row[0],
                "sub_unit_id": unit_id,
                "sub_unit_code": row[2],
                "sub_unit_name": row[3],
                "sub_kegiatan_id": activity_id,
                "sub_kegiatan_code": row[5],
                "sub_kegiatan_name": row[6],
                "perangkat_daerah_name": row[3],
                "opd_name": row[7] or row[3],
                "paket_kelompok_id": row[8],
                "paket_kelompok_name": row[9],
                "rekening_id": row[18],
                "rekening_kode": row[19],
                "rekening_nama": row[20],
                "tagging_code": row[10],
                "tagging_name": row[11],
                "budget": int(row[12] or 0),
                "realization_by_period": realization,
                "realization_total": pair_realization(pair, periods),
                "realization_source": (
                    "e-Monev" if realization else ("e-Rekap" if pair in rekap_by_pair else None)
                ),
                "subtaggings": [
                    {"id": subtype_id, "name": subtype_names.get(subtype_id, "")}
                    for subtype_id in item_links.get(row[0], [])
                ],
                "program_id": row[14],
                "program_code": program_names.get(row[14], ("", ""))[0],
                "program_name": program_names.get(row[14], ("", ""))[1],
                "kegiatan_id": row[15],
                "kegiatan_code": activity_names.get(row[15], ("", ""))[0],
                "kegiatan_name": activity_names.get(row[15], ("", ""))[1],
                "children": children_by_parent.get(pair, [])
                if row[8] is None and row[18] is None
                else [],
                "accounts": (
                    accounts.get((unit_id, activity_id, row[8]), [])
                    if row[18] is None
                    else [{
                        "code": row[19], "name": row[20], "budget": int(row[12] or 0),
                        "sumber_dana": next((
                            entry["sumber_dana"] for entry in accounts.get((unit_id, activity_id, row[8]), [])
                            if (entry["code"], entry["name"]) == (row[19], row[20])
                        ), ""),
                    }]
                ),
            }
        )
    return items, summary, periods, len(rows)

def finish_budget_comparison_hierarchy(
    nodes: dict[tuple[Any, ...], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert comparison nodes into a nested hierarchy."""
    finished = []
    for node in nodes.values():
        node["children"] = finish_budget_comparison_hierarchy(
            node.pop("_children_by_key")
        )
        if isinstance(node["sumber_dana"], set):
            node["sumber_dana"] = "; ".join(sorted(node["sumber_dana"])) if node["level"] == "rekening" else ""
        finished.append(node)
    return finished


def flatten_budget_comparison_hierarchy(
    nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Create ordered export rows from the comparison hierarchy."""
    rows = []
    for node in nodes:
        rows.append(
            {
                "code": node["code"],
                "name": node["name"],
                "hierarchy": node["hierarchy"],
                "depth": node["depth"],
                "level": node["level"],
                "has_children": bool(node["children"]),
                "sub_unit_code": node["sub_unit_code"],
                "sub_unit_name": node["sub_unit_name"],
                "department_code": node["department_code"],
                "department_name": node["department_name"],
                "sumber_dana": node["sumber_dana"],
                "amounts": node["amounts"],
            }
        )
        rows.extend(flatten_budget_comparison_hierarchy(node["children"]))
    return rows


def create_budget_export_sheet(
    workbook: Workbook,
    title: str,
    used_titles: set[str],
    headers: list[str],
):
    """Create a formatted budget-export worksheet with a safe title."""
    worksheet = workbook.create_sheet(
        title=safe_sheet_title(title, used_titles)
    )
    worksheet.freeze_panes = "A2"
    for column, width in {"A": 18, "B": 72, "C": 20, "D": 28}.items():
        worksheet.column_dimensions[column].width = width
    worksheet.append([WriteOnlyCell(worksheet, value=value) for value in headers])
    return worksheet

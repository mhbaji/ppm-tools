"""Tagging manual: pohon Sub Kegiatan > Paket/Kelompok > Rekening Belanja per sub unit."""

from flask import jsonify, request
from sqlalchemy import func, select

from ...models import (
    Account,
    BudgetDetail,
    OrganizationalUnit,
    PackageGroup,
    Subactivity,
    SubactivityTagging,
    SubactivityTaggingSubtype,
    TaggingSubtype,
    TaggingType,
    Year,
)
from ...tag_scope import effective_keys
from ...tagging_subtypes import delete_links_for_taggings, links_for_taggings
from ..common import APIError, admin_required, get_session, requested_stage_id, requested_year
from . import admin_blueprint


def _tagging_type(session, year_id: int, code) -> TaggingType:
    if not str(code).isdecimal():
        raise APIError(400, "Jenis tagging wajib dipilih.")
    tagging_type = session.scalar(
        select(TaggingType).where(TaggingType.code == int(code), TaggingType.year_id == year_id)
    )
    if tagging_type is None:
        raise APIError(404, "Jenis tagging tidak tersedia untuk tahun tersebut.")
    return tagging_type


def _tags(session, tagging_type: TaggingType, unit_id: int | None, subactivity_id: int | None = None):
    statement = select(SubactivityTagging).where(
        SubactivityTagging.year_id == tagging_type.year_id,
        SubactivityTagging.tagging_type_id == tagging_type.id,
    )
    if unit_id is not None:
        statement = statement.where(SubactivityTagging.organizational_unit_id == unit_id)
    if subactivity_id is not None:
        statement = statement.where(SubactivityTagging.subactivity_id == subactivity_id)
    return session.scalars(statement).all()


@admin_blueprint.get("/admin/tagging-tree")
@admin_required
def get_tagging_tree():
    """Daftar sub unit; bila ``tagging_code`` diisi, juga pohon beserta tandanya.

    Tanpa ``sub_unit_id`` pohon memuat semua sub unit."""
    unit_value = request.args.get("sub_unit_id", "")
    code = request.args.get("tagging_code", "")
    with get_session() as session:
        year = requested_year(session)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        stage_id = requested_stage_id(session, year)
        units = session.execute(
            select(OrganizationalUnit.id, OrganizationalUnit.code, OrganizationalUnit.name)
            .join(BudgetDetail, BudgetDetail.organizational_unit_id == OrganizationalUnit.id)
            .where(BudgetDetail.year_id == year_id, BudgetDetail.stage_id == stage_id)
            .group_by(OrganizationalUnit.id)
            .order_by(OrganizationalUnit.code)
        ).all()
        result = {"sub_units": [{"id": i, "code": c, "name": n} for i, c, n in units]}
        if not code:
            return jsonify(result)
        if unit_value and not unit_value.isdecimal():
            raise APIError(400, "Sub unit tidak valid.")
        unit_id = int(unit_value) if unit_value else None
        filters = [BudgetDetail.year_id == year_id, BudgetDetail.stage_id == stage_id]
        if unit_id is not None:
            filters.append(BudgetDetail.organizational_unit_id == unit_id)
        tagging_type = _tagging_type(session, year_id, code)
        rows = session.execute(
            select(
                OrganizationalUnit.id,
                OrganizationalUnit.code,
                OrganizationalUnit.name,
                Subactivity.id,
                Subactivity.code,
                Subactivity.name,
                PackageGroup.id,
                PackageGroup.name,
                Account.id,
                Account.code,
                Account.name,
                func.sum(func.coalesce(BudgetDetail.budget, 0)),
            )
            .join(OrganizationalUnit, OrganizationalUnit.id == BudgetDetail.organizational_unit_id)
            .join(Subactivity, Subactivity.id == BudgetDetail.subactivity_id)
            .outerjoin(PackageGroup, PackageGroup.id == BudgetDetail.package_group_id)
            .outerjoin(Account, Account.id == BudgetDetail.account_id)
            .where(*filters)
            .group_by(OrganizationalUnit.id, Subactivity.id, PackageGroup.id, Account.id)
            .order_by(OrganizationalUnit.code, Subactivity.code, PackageGroup.name, Account.code)
        ).all()
        tags = _tags(session, tagging_type, unit_id)
        links = links_for_taggings(session, [tag.id for tag in tags])
        subtypes = session.scalars(
            select(TaggingSubtype)
            .where(TaggingSubtype.tagging_type_id == tagging_type.id)
            .order_by(TaggingSubtype.sort_order, TaggingSubtype.name)
        ).all()

        activities: dict[tuple[int, int], dict] = {}
        packages: dict[tuple[int, int, int | None], dict] = {}
        for (
            row_unit, unit_code, unit_name, sub_id, sub_code, sub_name,
            package_id, package_name, account_id, account_code, account_name, budget,
        ) in rows:
            activity = activities.get((row_unit, sub_id))
            if activity is None:
                activity = activities[(row_unit, sub_id)] = {
                    "id": sub_id, "code": sub_code, "name": sub_name,
                    "sub_unit_id": row_unit, "sub_unit_code": unit_code, "sub_unit_name": unit_name,
                    "budget": 0, "packages": [], "tags": [],
                }
            package = packages.get((row_unit, sub_id, package_id))
            if package is None:
                package = packages[(row_unit, sub_id, package_id)] = {
                    "id": package_id, "name": package_name, "budget": 0, "accounts": [],
                }
                activity["packages"].append(package)
            amount = int(budget or 0)
            activity["budget"] += amount
            package["budget"] += amount
            if account_id is not None:
                package["accounts"].append(
                    {"id": account_id, "code": account_code, "name": account_name, "budget": amount}
                )
        for tag in tags:
            activity = activities.get((tag.organizational_unit_id, tag.subactivity_id))
            if activity is not None:
                activity["tags"].append(
                    {
                        "paket_kelompok_id": tag.package_group_id,
                        "rekening_id": tag.account_id,
                        "subtagging_ids": links.get(tag.id, []),
                    }
                )
        result["subtypes"] = [{"id": item.id, "name": item.name} for item in subtypes]
        result["items"] = list(activities.values())
    return jsonify(result)


def _optional_id(value) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool))


@admin_blueprint.put("/admin/tagging-tree")
@admin_required
def save_tagging_tree():
    """Ganti tanda satu sub kegiatan (satu sub unit, satu jenis tagging) dengan isi ``selections``.

    Tanda pada paket/rekening yang tidak ada di tahapan yang ditampilkan dibiarkan."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data tagging tidak valid.")
    year, stage_id = body.get("year"), body.get("tahapan_id")
    unit_id, subactivity_id = body.get("sub_unit_id"), body.get("sub_kegiatan_id")
    selections = body.get("selections")
    if (
        not all(isinstance(v, int) and not isinstance(v, bool) for v in (year, stage_id, unit_id, subactivity_id))
        or not isinstance(selections, list)
        or not all(
            isinstance(item, dict)
            and _optional_id(item.get("paket_kelompok_id"))
            and _optional_id(item.get("rekening_id"))
            and isinstance(item.get("subtagging_ids", []), list)
            for item in selections
        )
    ):
        raise APIError(400, "Data tagging tidak valid.")

    with get_session() as session:
        with session.begin():
            year_id = session.scalar(select(Year.id).where(Year.name == year))
            tagging_type = _tagging_type(session, year_id, body.get("tagging_code"))
            details = session.execute(
                select(BudgetDetail.package_group_id, BudgetDetail.account_id)
                .where(
                    BudgetDetail.year_id == year_id,
                    BudgetDetail.stage_id == stage_id,
                    BudgetDetail.organizational_unit_id == unit_id,
                    BudgetDetail.subactivity_id == subactivity_id,
                )
                .distinct()
            ).all()
            if not details:
                raise APIError(404, "Sub kegiatan tidak ada pada anggaran tahapan tersebut.")
            available = {(None, None)}
            for package_id, account_id in details:
                if package_id is not None:
                    available.add((package_id, None))
                if account_id is not None:
                    available.add((package_id, account_id))

            wanted: dict[tuple, set[int]] = {}
            for item in selections:
                key = (item.get("paket_kelompok_id"), item.get("rekening_id"))
                if key not in available:
                    raise APIError(400, "Paket atau rekening tidak ada pada sub kegiatan tersebut.")
                wanted[key] = set(item.get("subtagging_ids", []))
            allowed = set(
                session.scalars(
                    select(TaggingSubtype.id).where(TaggingSubtype.tagging_type_id == tagging_type.id)
                ).all()
            )
            if any(not ids <= allowed for ids in wanted.values()):
                raise APIError(400, "Sub tagging tidak tersedia untuk jenis tagging ini.")
            keys = effective_keys(set(wanted))

            old = [
                tag.id
                for tag in _tags(session, tagging_type, unit_id, subactivity_id)
                if (tag.package_group_id, tag.account_id) in available
            ]
            if old:
                delete_links_for_taggings(
                    session, select(SubactivityTagging.id).where(SubactivityTagging.id.in_(old))
                )
                for tag_id in old:
                    session.delete(session.get(SubactivityTagging, tag_id))
            for package_id, account_id in keys:
                tag = SubactivityTagging(
                    year_id=year_id,
                    organizational_unit_id=unit_id,
                    subactivity_id=subactivity_id,
                    tagging_type_id=tagging_type.id,
                    package_group_id=package_id,
                    account_id=account_id,
                )
                session.add(tag)
                session.flush()
                session.add_all(
                    SubactivityTaggingSubtype(tagging_id=tag.id, subtype_id=subtype_id)
                    for subtype_id in sorted(wanted[(package_id, account_id)])
                )
    return jsonify({"saved": True, "count": len(keys)})

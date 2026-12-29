"""API perbandingan anggaran antar-tahapan/sumber."""

from ..public_helpers import (
    finish_budget_comparison_hierarchy,
    flatten_budget_comparison_hierarchy,
)

from typing import Any
from urllib.parse import unquote

from flask import jsonify, request
from sqlalchemy import (
    and_,
    func,
    or_,
    select,
)

from ...tag_scope import match_condition
from ...models import (
    BudgetDetail,
    TaggingType,
    Activity,
    PackageGroup,
    Program,
    Account,
    Department,
    FundingSource,
    Subactivity,
    OrganizationalUnit,
    SubactivityTagging,
    Stage,
    Year,
)
from ..common import (
    APIError,
    get_search_filters,
    get_session,
    requested_year,
)
from . import public_blueprint


@public_blueprint.get("/perbandingan-anggaran")
def get_budget_comparison():
    """Compare selected budget stages or tagging sources."""
    export_format = request.args.get("format", "")
    if export_format not in {"", "all"}:
        raise APIError(400, "Format unduhan perbandingan anggaran tidak valid.")
    search = request.args.get("q", "").strip()
    try:
        limit = int(request.args.get("limit", "10"))
        offset = int(request.args.get("offset", "0"))
    except ValueError as error:
        raise APIError(
            400, "Parameter limit dan offset harus berupa bilangan bulat."
        ) from error
    if not 1 <= limit <= 500 or offset < 0:
        raise APIError(400, "Limit harus 1–500 dan offset tidak boleh negatif.")
    selection_values = request.args.getlist("selection")
    tagging_stage_values = request.args.getlist("tagging_tahapan")
    if not selection_values:
        raise APIError(400, "Pilih minimal satu tahapan atau jenis tagging.")

    with get_session() as session:
        fallback_year: int | None = None
        selections: list[dict[str, Any]] = []
        for selection_index, value in enumerate(selection_values):
            requested_tagging_stage = (
                tagging_stage_values[selection_index]
                if selection_index < len(tagging_stage_values)
                else ""
            )
            parts = value.split(":", 2)
            if len(parts) == 3:
                kind, year_value, identifier = parts
            elif len(parts) == 2:
                kind, identifier = parts
                if fallback_year is None:
                    fallback_year = requested_year(session)
                year_value = str(fallback_year)
            else:
                raise APIError(400, "Pilihan sumber perbandingan tidak valid.")
            if (
                kind not in {"stage", "tagging"}
                or not identifier
                or (year_value != "*" and not year_value.isdecimal())
            ):
                raise APIError(400, "Pilihan sumber perbandingan tidak valid.")
            if year_value == "*":
                name = unquote(identifier)
                if kind == "stage":
                    matches = session.execute(
                        select(Stage.id, Stage.name)
                        .join(BudgetDetail, BudgetDetail.stage_id == Stage.id)
                        .where(Stage.name == name)
                        .distinct()
                    ).all()
                    if not matches:
                        raise APIError(
                            404, "Tahapan tidak tersedia untuk semua tahun."
                        )
                    selections.append(
                        {
                            "kind": kind,
                            "id": name,
                            "label": name,
                            "filters": [
                                BudgetDetail.stage_id.in_(
                                    [item.id for item in matches]
                                )
                            ],
                            "year": None,
                            "display": f"Semua Tahun - {name}",
                        }
                    )
                else:
                    type_rows = session.execute(
                        select(TaggingType.year_id, TaggingType.code)
                        .join(
                            SubactivityTagging,
                            SubactivityTagging.tagging_type_id == TaggingType.id,
                        )
                        .where(TaggingType.name == name)
                        .distinct()
                    ).all()
                    if not type_rows:
                        raise APIError(
                            404, "Jenis tagging tidak tersedia untuk semua tahun."
                        )
                    year_stage_filters = []
                    for tagging_year_id, _ in type_rows:
                        year_name = session.scalar(
                            select(Year.name).where(Year.id == tagging_year_id)
                        )
                        if year_name is None:
                            continue
                        stage_statement = (
                            select(Stage.id, Stage.name)
                            .join(BudgetDetail, BudgetDetail.stage_id == Stage.id)
                            .where(BudgetDetail.year_id == tagging_year_id)
                        )
                        if requested_tagging_stage:
                            stage_statement = stage_statement.where(
                                Stage.name == requested_tagging_stage
                            )
                            stage = session.execute(stage_statement.limit(1)).first()
                        else:
                            stage = session.execute(
                                stage_statement.order_by(BudgetDetail.id.desc()).limit(1)
                            ).first()
                        if stage is None:
                            continue
                        year_stage_filters.append(
                            and_(
                                BudgetDetail.year_id == tagging_year_id,
                                BudgetDetail.stage_id == stage.id,
                            )
                        )
                    if not year_stage_filters:
                        raise APIError(
                            404,
                            "Jenis tagging tidak memiliki data anggaran.",
                        )
                    selections.append(
                        {
                            "kind": kind,
                            "id": name,
                            "label": name,
                            "filters": [or_(*year_stage_filters)],
                            "year": None,
                            "display": (
                                f"Semua Tahun - {requested_tagging_stage} - Tagging: {name}"
                                if requested_tagging_stage
                                else f"Semua Tahun - Tagging: {name}"
                            ),
                        }
                    )
                continue

            year = int(year_value)
            year_id = session.scalar(select(Year.id).where(Year.name == year))
            if year_id is None:
                raise APIError(404, f"Tahun {year} tidak tersedia.")
            if kind == "stage":
                if not identifier.isdecimal():
                    raise APIError(400, "Pilihan tahapan tidak valid.")
                selection = session.execute(
                    select(Stage.id, Stage.name)
                    .join(
                        BudgetDetail,
                        BudgetDetail.stage_id == Stage.id,
                    )
                    .where(
                        Stage.id == int(identifier),
                        Stage.year_id == year_id,
                        BudgetDetail.year_id == year_id,
                    )
                    .limit(1)
                ).first()
                if selection is None:
                    raise APIError(404, "Tahapan tidak tersedia untuk tahun tersebut.")
                selections.append(
                    {
                        "kind": kind,
                        "id": selection.id,
                        "label": selection.name,
                        "filters": [
                            BudgetDetail.year_id == year_id,
                            BudgetDetail.stage_id == selection.id,
                        ],
                        "year": year,
                        "display": f"{year} - {selection.name}",
                    }
                )
            else:
                if not identifier.isdecimal():
                    raise APIError(400, "Pilihan jenis tagging tidak valid.")
                selection = session.execute(
                    select(TaggingType.code, TaggingType.name).where(
                        TaggingType.code == int(identifier),
                        TaggingType.year_id == year_id,
                    )
                ).first()
                if selection is None:
                    raise APIError(
                        404, "Jenis tagging tidak tersedia untuk tahun tersebut."
                    )
                stage_statement = (
                    select(Stage.id, Stage.name)
                    .join(BudgetDetail, BudgetDetail.stage_id == Stage.id)
                    .where(
                        Stage.year_id == year_id,
                        BudgetDetail.year_id == year_id,
                    )
                )
                if requested_tagging_stage:
                    if not requested_tagging_stage.isdecimal():
                        raise APIError(400, "Pilihan tahapan untuk tagging tidak valid.")
                    stage_statement = stage_statement.where(
                        Stage.id == int(requested_tagging_stage)
                    )
                stage = session.execute(
                    stage_statement.order_by(BudgetDetail.id.desc()).limit(1)
                ).first()
                if stage is None:
                    raise APIError(
                        404, "Jenis tagging tidak memiliki data anggaran."
                    )
                selections.append(
                    {
                        "kind": kind,
                        "id": selection.code,
                        "label": selection.name,
                        "filters": [
                            BudgetDetail.year_id == year_id,
                            BudgetDetail.stage_id == stage.id,
                        ],
                        "year": year,
                        "display": (
                            f"{year} - {stage.name} - Tagging: {selection.name}"
                        ),
                    }
                )

        rows_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
        search_filters = get_search_filters(search)
        for index, selection in enumerate(selections):
            filters = list(selection["filters"])
            if search_filters:
                filters.append(or_(*search_filters))
            if selection["kind"] == "tagging":
                tag_year_condition = (
                    SubactivityTagging.year_id == BudgetDetail.year_id
                    if selection["year"] is None
                    else SubactivityTagging.year_id
                    == session.scalar(
                        select(Year.id).where(Year.name == selection["year"])
                    )
                )
                tagging_match = (
                    TaggingType.name == selection["id"]
                    if selection["year"] is None
                    else TaggingType.code == selection["id"]
                )
                matching_tag = (
                    select(SubactivityTagging.id)
                    .join(
                        TaggingType,
                        TaggingType.id == SubactivityTagging.tagging_type_id,
                    )
                    .where(
                        tag_year_condition,
                        SubactivityTagging.organizational_unit_id
                        == BudgetDetail.organizational_unit_id,
                        SubactivityTagging.subactivity_id
                        == BudgetDetail.subactivity_id,
                        tagging_match,
                        match_condition(),
                    )
                    .exists()
                )
                filters.append(matching_tag)

            dimensions = (
                Department.id,
                Department.code,
                Department.name,
                OrganizationalUnit.id,
                OrganizationalUnit.code,
                OrganizationalUnit.name,
                Program.id,
                Program.code,
                Program.name,
                Activity.id,
                Activity.code,
                Activity.name,
                Subactivity.id,
                Subactivity.code,
                Subactivity.name,
                PackageGroup.id,
                PackageGroup.name,
                Account.id,
                Account.code,
                Account.name,
            )
            result_rows = session.execute(
                select(
                    *dimensions,
                    FundingSource.name,
                    func.sum(func.coalesce(BudgetDetail.budget, 0)),
                )
                .join(BudgetDetail.department)
                .join(BudgetDetail.organizational_unit)
                .join(BudgetDetail.program)
                .join(BudgetDetail.activity)
                .join(BudgetDetail.subactivity)
                .outerjoin(BudgetDetail.package_group)
                .outerjoin(BudgetDetail.account)
                .outerjoin(BudgetDetail.funding_source)
                .where(*filters)
                .group_by(*dimensions, FundingSource.name)
                .order_by(
                    Department.name,
                    OrganizationalUnit.name,
                    Program.code,
                    Activity.code,
                    Subactivity.code,
                    PackageGroup.name,
                    Account.code,
                )
            ).all()
            for record in result_rows:
                key = (
                    record[1],
                    record[4],
                    record[7],
                    record[10],
                    record[13],
                    record[16],
                    record[18],
                )
                row = rows_by_key.get(key)
                if row is None:
                    # Rincian tanpa paket tetap diberi tingkat Paket/Kelompok agar
                    # rekeningnya tidak menempel langsung di bawah sub kegiatan.
                    package_label, package_key = record[16], record[16]
                    if not package_label and record[18]:
                        package_label, package_key = "(Tanpa paket/kelompok)", ""
                    hierarchy_parts = [
                        f"{record[2]} / {record[5]}",
                        record[8],
                        record[11],
                        record[14],
                        package_label,
                        record[19],
                    ]
                    hierarchy_keys = [
                        (record[1], record[4]),
                        record[7],
                        record[10],
                        record[13],
                        package_key,
                        record[18],
                    ]
                    hierarchy_codes = [
                        record[4],
                        record[7],
                        record[10],
                        record[13],
                        "",
                        record[18],
                    ]
                    hierarchy_entries = [
                        (depth, str(part), key, code or "")
                        for depth, (part, key, code) in enumerate(
                            zip(hierarchy_parts, hierarchy_keys, hierarchy_codes)
                        )
                        if part
                    ]
                    (
                        hierarchy_depths,
                        hierarchy_parts,
                        hierarchy_keys,
                        hierarchy_codes,
                    ) = zip(
                        *hierarchy_entries
                    )
                    row = {
                        "code": record[18] or record[13] or record[7],
                        "sub_unit_code": record[4],
                        "sub_unit_name": record[5],
                        "department_code": record[1],
                        "department_name": record[2],
                        "hierarchy": " / ".join(hierarchy_parts),
                        "hierarchy_parts": list(hierarchy_parts),
                        "hierarchy_keys": list(hierarchy_keys),
                        "hierarchy_depths": list(hierarchy_depths),
                        "hierarchy_codes": list(hierarchy_codes),
                        "amounts": [0 for _ in selections],
                        "sumber_dana": set(),
                        "present": set(),
                    }
                    rows_by_key[key] = row
                row["present"].add(index)
                if record[-2]:
                    row["sumber_dana"].add(record[-2])
                row["amounts"][index] += float(record[-1] or 0)

    comparison_rows = sorted(
        rows_by_key.values(),
        key=lambda item: (item["hierarchy"].casefold(), str(item["code"])),
    )
    # Rangkuman per sumber: anggaran dan jumlah unsur yang punya rincian (mengikuti pencarian).
    summaries = []
    for index, selection in enumerate(selections):
        keys = [key for key, row in rows_by_key.items() if index in row["present"]]
        summaries.append(
            {
                "display": selection["display"],
                "budget": sum(rows_by_key[key]["amounts"][index] for key in keys),
                "sub_unit_count": len({key[:2] for key in keys}),
                "program_count": len({key[2] for key in keys}),
                "kegiatan_count": len({key[3] for key in keys}),
                "sub_kegiatan_count": len({key[4] for key in keys}),
                "paket_count": len({(key[1], key[4], key[5]) for key in keys if key[5]}),
                "rekening_count": len({key[6] for key in keys if key[6]}),
            }
        )

    hierarchy_rows = []
    if export_format in {"", "all", "excel"}:
        roots: dict[tuple[Any, ...], dict[str, Any]] = {}
        level_names = [
            "skpd",
            "program",
            "kegiatan",
            "sub_kegiatan",
            "paket",
            "rekening",
        ]
        for item in comparison_rows:
            parts = item["hierarchy_parts"]
            keys = item["hierarchy_keys"]
            depths = item["hierarchy_depths"]
            codes = item["hierarchy_codes"]
            node_map = roots
            parent_path: list[Any] = []
            for name, key, depth, code in zip(parts, keys, depths, codes):
                node_key = (*parent_path, key)
                node = node_map.get(node_key)
                if node is None:
                    node = {
                        "code": code,
                        "name": name,
                        "hierarchy": " / ".join(parts[: depth + 1]),
                        "level": level_names[depth],
                        "depth": depth,
                        "sub_unit_code": item["sub_unit_code"],
                        "sub_unit_name": item["sub_unit_name"],
                        "department_code": item["department_code"],
                        "department_name": item["department_name"],
                        "amounts": [0 for _ in selections],
                        "sumber_dana": set(),
                        "children": [],
                        "_children_by_key": {},
                    }
                    node_map[node_key] = node
                node["amounts"] = [
                    total + amount
                    for total, amount in zip(node["amounts"], item["amounts"])
                ]
                node["sumber_dana"] |= item["sumber_dana"]
                parent_path.append(key)
                node_map = node["_children_by_key"]

        hierarchy_rows = finish_budget_comparison_hierarchy(roots)
        hierarchy_rows.sort(key=lambda item: item["name"].casefold())
    export_rows = flatten_budget_comparison_hierarchy(hierarchy_rows)
    hierarchy_total = len(hierarchy_rows)
    selected_years = {selection["year"] for selection in selections}
    year_label = (
        str(next(iter(selected_years)))
        if len(selected_years) == 1 and None not in selected_years
        else "lintas-tahun"
    )
    result = {
        "year": year_label,
        "selections": [
            {
                "kind": selection["kind"],
                "id": selection["id"],
                "label": selection["label"],
                "display": selection["display"],
            }
            for selection in selections
        ],
        "columns": [selection["display"] for selection in selections],
        "summary": summaries,
        "total": hierarchy_total,
        # Semua sub unit pada hasil (bukan hanya halaman ini), untuk pilihan unduhan.
        "units": sorted(
            (
                {"code": code, "name": name}
                for code, name in {
                    item["sub_unit_code"]: item["sub_unit_name"] for item in comparison_rows
                }.items()
            ),
            key=lambda unit: unit["name"].casefold(),
        ),
        "limit": limit,
        "offset": offset,
        "rows": hierarchy_rows[offset : offset + limit]
        if not export_format
        else export_rows,
    }
    return jsonify(result)

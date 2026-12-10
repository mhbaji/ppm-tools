"""Data referensi (tahun, sub unit, tahapan) dan API anggaran /api/anggaran."""

from ..excel_helpers import excel_safe
from ..public_helpers import create_budget_export_sheet

from collections import defaultdict
from io import BytesIO
from urllib.parse import quote

from flask import jsonify, request, send_file
from openpyxl import Workbook
from sqlalchemy import (
    func,
    or_,
    select,
    tuple_,
)
from sqlalchemy.orm import contains_eager

from ...models import (
    BudgetDetail,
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
    SubactivityTagging,
    Stage,
    Year,
)
from ..common import (
    APIError,
    build_hierarchy_rows,
    current_admin_id,
    escape_like,
    get_search_filters,
    get_session,
    requested_stage_id,
    requested_year,
)
from . import public_blueprint


def _rows_without_accounts(rows: list[dict]) -> list[dict]:
    """Drop account-level rows for public callers and refresh has_children flags."""
    visible = [row for row in rows if row.get("level") != "rekening"]
    parent_keys = {row.get("parent_key") for row in visible if row.get("parent_key")}
    for row in visible:
        if "has_children" in row:
            row["has_children"] = row.get("row_key") in parent_keys
    return visible


@public_blueprint.get("/years")
def get_years():
    """List years available to public data views."""
    with get_session() as session:
        years = session.scalars(
            select(Year.name).order_by(Year.name.desc())
        ).all()
    return jsonify({"years": years})


@public_blueprint.get("/sub-units")
def get_public_sub_units():
    """List subunits available for a selected year."""
    with get_session() as session:
        year = requested_year(session)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        sub_units = session.execute(
            select(OrganizationalUnit.code, OrganizationalUnit.name)
            .where(OrganizationalUnit.year_id == year_id)
            .order_by(OrganizationalUnit.name, OrganizationalUnit.code)
        ).all()
    return jsonify(
        {
            "year": year,
            "sub_units": [
                {"code": code, "name": name} for code, name in sub_units
            ],
        }
    )


@public_blueprint.get("/tahapan")
def get_stage():
    """Return budget stages and the default selection for a year."""
    with get_session() as session:
        year = requested_year(session)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        stages = session.execute(
            select(
                Stage.id,
                Stage.name,
                func.max(BudgetDetail.id).label("latest_anggaran_id"),
            )
            .join(BudgetDetail, BudgetDetail.stage_id == Stage.id)
            .where(BudgetDetail.year_id == year_id, Stage.year_id == year_id)
            .group_by(Stage.id, Stage.name)
            .order_by(func.max(BudgetDetail.id).desc(), Stage.id.desc())
        ).all()
    return jsonify(
        {
            "year": year,
            "default_tahapan_id": stages[0].id if stages else None,
            "tahapan": [
                {"id": stage.id, "name": stage.name} for stage in stages
            ],
        }
    )


@public_blueprint.get("/anggaran")
def get_budget():
    """Return hierarchical budget data or its Excel export."""
    search = request.args.get("q", "").strip()
    level_search = request.args.get("level_q", "").strip()
    search_level = request.args.get("search_level", "skpd")
    if search_level not in {
        "skpd",
        "program",
        "kegiatan",
        "sub_kegiatan",
        "paket",
        "kelompok",
        "paket_kelompok",
        "rekening",
    }:
        raise APIError(400, "Tingkat pencarian anggaran tidak valid.")
    if search and search_level == "skpd" and not level_search:
        level_search = search
        search = ""
    department_codes = request.args.getlist("skpd_code")
    if any(not code or len(code) > 100 for code in department_codes):
        raise APIError(400, "Parameter sub unit tidak valid.")
    department_codes = list(dict.fromkeys(department_codes))
    export_format = request.args.get("format", "")
    sheet_mode = request.args.get("sheet_mode", "single")
    if export_format not in {"", "all", "excel"}:
        raise APIError(400, "Format data anggaran tidak valid.")
    if sheet_mode not in {"single", "sub_unit"}:
        raise APIError(400, "Pilihan format sheet Excel tidak valid.")
    paginated = not bool(search or level_search or department_codes or export_format)

    with get_session() as session:
        year = requested_year(session)
        year_id = session.scalar(select(Year.id).where(Year.name == year))
        stage_id = requested_stage_id(session, year)
        if department_codes:
            valid_codes = set(
                session.scalars(
                    select(OrganizationalUnit.code).where(
                        OrganizationalUnit.year_id == year_id,
                        OrganizationalUnit.code.in_(department_codes),
                    )
                ).all()
            )
            if valid_codes != set(department_codes):
                raise APIError(400, "Sub unit tidak tersedia untuk tahun tersebut.")
        filters = [
            BudgetDetail.year_id == year_id,
            BudgetDetail.stage_id == stage_id,
        ]
        search_filters = get_search_filters(search)
        if search_filters:
            filters.append(or_(*search_filters))
        if level_search:
            pattern = f"%{escape_like(level_search)}%"
            if search_level == "skpd":
                filters.append(
                    or_(
                        BudgetDetail.department.has(
                            or_(
                                Department.code.ilike(pattern, escape="\\"),
                                Department.name.ilike(pattern, escape="\\"),
                                Department.aliases.any(
                                    DepartmentAlias.name.ilike(pattern, escape="\\")
                                ),
                            )
                        ),
                        BudgetDetail.organizational_unit.has(
                            or_(
                                OrganizationalUnit.code.ilike(pattern, escape="\\"),
                                OrganizationalUnit.name.ilike(pattern, escape="\\"),
                            )
                        ),
                    )
                )
            else:
                target = {
                    "program": BudgetDetail.program.has(
                        or_(
                            Program.code.ilike(pattern, escape="\\"),
                            Program.name.ilike(pattern, escape="\\"),
                        )
                    ),
                    "kegiatan": BudgetDetail.activity.has(
                        or_(
                            Activity.code.ilike(pattern, escape="\\"),
                            Activity.name.ilike(pattern, escape="\\"),
                        )
                    ),
                    "sub_kegiatan": BudgetDetail.subactivity.has(
                        or_(
                            Subactivity.code.ilike(pattern, escape="\\"),
                            Subactivity.name.ilike(pattern, escape="\\"),
                        )
                    ),
                    "paket_kelompok": BudgetDetail.package_group.has(
                        PackageGroup.name.ilike(pattern, escape="\\")
                    ),
                    "paket": BudgetDetail.package_group.has(
                        PackageGroup.name.ilike(pattern, escape="\\")
                    ),
                    "kelompok": BudgetDetail.package_group.has(
                        PackageGroup.name.ilike(pattern, escape="\\")
                    ),
                    "rekening": BudgetDetail.account.has(
                        or_(
                            Account.code.ilike(pattern, escape="\\"),
                            Account.name.ilike(pattern, escape="\\"),
                        )
                    ),
                }.get(search_level)
                if target is not None:
                    filters.append(target)

        if not search and not level_search and not department_codes and not export_format:
            try:
                limit = int(request.args.get("limit", "10"))
                offset = int(request.args.get("offset", "0"))
            except ValueError as error:
                raise APIError(
                    400, "Parameter limit dan offset harus berupa bilangan bulat."
                ) from error
            if not 1 <= limit <= 500 or offset < 0:
                raise APIError(
                    400, "Limit harus 1–500 dan offset tidak boleh negatif."
                )

            total_department = session.scalar(
                select(func.count()).select_from(
                    select(BudgetDetail.organizational_unit_id)
                    .where(*filters)
                    .distinct()
                    .subquery()
                )
            ) or 0
            summary_rows = session.execute(
                select(
                    OrganizationalUnit.code,
                    OrganizationalUnit.name,
                    func.sum(func.coalesce(BudgetDetail.budget, 0)),
                )
                .join(BudgetDetail, BudgetDetail.organizational_unit_id == OrganizationalUnit.id)
                .where(*filters)
                .group_by(OrganizationalUnit.code, OrganizationalUnit.name)
                .order_by(OrganizationalUnit.name.asc())
                .limit(limit)
                .offset(offset)
            ).all()
            rows = [
                {
                    "nomor": None,
                    "level": "skpd",
                    "code": code,
                    "skpd": name,
                    "name": name,
                    "row_key": f"skpd:{quote(code, safe='')}",
                    "parent_key": None,
                    "root_code": code,
                    "has_children": True,
                    "pagu": budget,
                    "sumber_dana": None,
                    "tagging": [],
                }
                for code, name, budget in summary_rows
            ]
            return jsonify(
                {
                    "year": year,
                    "tahapan_id": stage_id,
                    "total": total_department,
                    "paginated": True,
                    "limit": limit,
                    "offset": offset,
                    "rows": rows,
                }
            )

        if department_codes:
            filters.append(BudgetDetail.organizational_unit.has(OrganizationalUnit.code.in_(department_codes)))

        limit = 0
        offset = 0
        if paginated:
            try:
                limit = int(request.args.get("limit", "10"))
                offset = int(request.args.get("offset", "0"))
            except ValueError as error:
                raise APIError(
                    400, "Parameter limit dan offset harus berupa bilangan bulat."
                ) from error
            if not 1 <= limit <= 500 or offset < 0:
                raise APIError(
                    400, "Limit harus 1–500 dan offset tidak boleh negatif."
                )

        group_columns = (
            BudgetDetail.organizational_unit_id,
            BudgetDetail.program_id,
            BudgetDetail.activity_id,
            BudgetDetail.subactivity_id,
        )
        group_sort_columns = (
            OrganizationalUnit.name.asc(),
            Program.name.asc(),
            Activity.name.asc(),
            Subactivity.name.asc(),
            Subactivity.code.asc(),
        )
        if paginated:
            total_groups = session.scalar(
                select(func.count()).select_from(
                    select(*group_columns).where(*filters).distinct().subquery()
                )
            ) or 0
            group_keys = [
                tuple(row)
                for row in session.execute(
                    select(*group_columns)
                    .join(BudgetDetail.organizational_unit)
                    .join(BudgetDetail.program)
                    .join(BudgetDetail.activity)
                    .join(BudgetDetail.subactivity)
                    .where(*filters)
                    .distinct()
                    .order_by(*group_sort_columns)
                    .limit(limit)
                    .offset(offset)
                ).all()
            ]
            if group_keys:
                aggregate_budget = {
                    tuple(row[:-1]): row[-1]
                    for row in session.execute(
                        select(
                            *group_columns,
                            func.sum(func.coalesce(BudgetDetail.budget, 0)),
                        )
                        .where(
                            BudgetDetail.year_id == year_id,
                            BudgetDetail.stage_id == stage_id,
                            tuple_(*group_columns).in_(group_keys),
                        )
                        .group_by(*group_columns)
                    ).all()
                }
                filters.append(tuple_(*group_columns).in_(group_keys))
            else:
                aggregate_budget = {}
                filters.append(BudgetDetail.id == -1)
        else:
            total_groups = 0
            aggregate_budget = None

        sort_columns = (
            OrganizationalUnit.name.asc(),
            Program.name.asc(),
            Activity.name.asc(),
            Subactivity.name.asc(),
            PackageGroup.name.asc(),
            Account.name.asc(),
            FundingSource.name.asc(),
            BudgetDetail.id.asc(),
        )
        statement = (
            select(
                BudgetDetail,
                OrganizationalUnit,
                Program,
                Activity,
                Subactivity,
                Account,
                FundingSource,
            )
            .join(BudgetDetail.organizational_unit)
            .join(BudgetDetail.program)
            .join(BudgetDetail.activity)
            .join(BudgetDetail.subactivity)
            .outerjoin(BudgetDetail.package_group)
            .outerjoin(BudgetDetail.account)
            .outerjoin(BudgetDetail.funding_source)
            # package_group sudah di-join; isi relasinya dari join yang sama agar
            # build_hierarchy_rows tidak memicu satu query per paket (N+1).
            .options(contains_eager(BudgetDetail.package_group))
            .where(*filters)
            .order_by(*sort_columns)
        )
        result_rows = session.execute(statement).all()
        subactivity_keys: set[tuple[int, int]] = set()
        for row in result_rows:
            budget = row[0]
            subactivity_keys.add(
                (budget.organizational_unit_id, budget.subactivity_id)
            )
        tagging_by_subactivity: dict[
            tuple[int, int, int | None], set[str]
        ] = defaultdict(set)
        if subactivity_keys:
            tagging_rows = session.execute(
                select(
                    SubactivityTagging.organizational_unit_id,
                    SubactivityTagging.subactivity_id,
                    SubactivityTagging.package_group_id,
                    TaggingType.code,
                )
                .join(TaggingType)
                .where(
                    SubactivityTagging.year_id == year_id,
                    tuple_(
                        SubactivityTagging.organizational_unit_id,
                        SubactivityTagging.subactivity_id,
                    ).in_(subactivity_keys),
                )
            ).all()
            for (
                organizational_unit_id,
                subactivity_id,
                package_id,
                tagging_code,
            ) in tagging_rows:
                tagging_by_subactivity[
                    (organizational_unit_id, subactivity_id, package_id)
                ].add(str(tagging_code))
        rows, built_group_count = build_hierarchy_rows(
            result_rows,
            limit=limit,
            offset=0 if paginated else offset,
            paginated=paginated,
            aggregate_budget=aggregate_budget,
            number_offset=offset if paginated else 0,
            tagging_by_subactivity=tagging_by_subactivity,
        )
        if not paginated:
            total_groups = built_group_count

    if current_admin_id() is None:
        # Publik hanya sampai Paket/Kelompok; admin Sub Kegiatan tetap melihat rekening.
        rows = _rows_without_accounts(rows)

    if export_format == "excel":
        workbook = Workbook(write_only=True)
        headers = [
            "Kode",
            "SKPD / Program / Kegiatan / Subkegiatan / Paket/Kelompok",
            "Pagu",
            "Sumber Dana",
        ]
        indentation = {
            "skpd": 0,
            "program": 1,
            "kegiatan": 2,
            "sub_kegiatan": 3,
            "paket": 4,
        }
        worksheets = {}
        used_titles: set[str] = set()

        for item in rows:
            if item["level"] == "rekening":
                continue
            root_code = item.get("root_code") or "Tanpa Sub Unit"
            if sheet_mode == "single":
                worksheet = worksheets.get("all")
                if worksheet is None:
                    worksheet = create_budget_export_sheet(
                        workbook, "Anggaran APBD", used_titles, headers
                    )
                    worksheets["all"] = worksheet
            else:
                worksheet = worksheets.get(root_code)
                if worksheet is None:
                    title = item["name"] if item["level"] == "skpd" else root_code
                    worksheet = create_budget_export_sheet(
                        workbook, title, used_titles, headers
                    )
                    worksheets[root_code] = worksheet
            worksheet.append([
                excel_safe(item["code"]),
                excel_safe(
                    f"{' ' * indentation.get(item['level'], 0)}{item['name'].strip()}"
                ),
                item["pagu"],
                excel_safe(item["sumber_dana"]),
            ])
        if not worksheets:
            create_budget_export_sheet(
                workbook, "Anggaran APBD", used_titles, headers
            )

        output = BytesIO()
        workbook.save(output)
        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"apbd-budget-{year}.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    return jsonify(
        {
            "year": year,
            "tahapan_id": stage_id,
            "total": total_groups,
            "paginated": paginated,
            "limit": limit if paginated else None,
            "offset": offset if paginated else None,
            "rows": rows,
        }
    )

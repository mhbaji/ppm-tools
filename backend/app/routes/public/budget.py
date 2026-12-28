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
    escape_like,
    get_search_filters,
    get_session,
    requested_stage_id,
    requested_year,
)
from . import public_blueprint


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


# Tingkat rincian unduhan, dari yang paling ringkas ke yang paling rinci.
EXPORT_LEVELS = (
    "perangkat_daerah", "sub_unit", "program", "kegiatan", "sub_kegiatan", "paket", "rekening",
)


def _department_rows(session, filters) -> list[dict]:
    """Satu baris per perangkat daerah, untuk unduhan tingkat SKPD."""
    totals = session.execute(
        select(
            Department.code,
            Department.name,
            func.sum(func.coalesce(BudgetDetail.budget, 0)),
        )
        .join(BudgetDetail, BudgetDetail.department_id == Department.id)
        .where(*filters)
        .group_by(Department.code, Department.name)
        .order_by(Department.name.asc())
    ).all()
    return [
        {
            "nomor": None, "level": "skpd", "code": code, "skpd": name, "name": name,
            "row_key": f"skpd:{quote(code, safe='')}", "parent_key": None, "root_code": code,
            "has_children": False, "pagu": budget, "sumber_dana": None, "tagging": [],
        }
        for code, name, budget in totals
    ]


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
    level = request.args.get("level", "")
    if level and level not in EXPORT_LEVELS:
        raise APIError(400, "Tingkat rincian unduhan tidak valid.")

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

        # Tanpa filter/ekspor: hanya ringkasan SKPD berhalaman; selain itu hierarki penuh.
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
        # Hanya kolom yang dibaca build_hierarchy_rows; memuat 7 objek ORM penuh
        # per baris (plus pelacakan identitasnya) jauh lebih mahal.
        statement = (
            select(
                BudgetDetail.organizational_unit_id,
                BudgetDetail.program_id,
                BudgetDetail.activity_id,
                BudgetDetail.subactivity_id,
                BudgetDetail.package_group_id,
                BudgetDetail.budget,
                OrganizationalUnit.code.label("unit_code"),
                OrganizationalUnit.name.label("unit_name"),
                Program.code.label("program_code"),
                Program.name.label("program_name"),
                Activity.code.label("activity_code"),
                Activity.name.label("activity_name"),
                Subactivity.code.label("subactivity_code"),
                Subactivity.name.label("subactivity_name"),
                PackageGroup.name.label("package_name"),
                Account.code.label("account_code"),
                Account.name.label("account_name"),
                FundingSource.code.label("funding_source_code"),
                FundingSource.name.label("funding_source_name"),
            )
            .select_from(BudgetDetail)
            .join(BudgetDetail.organizational_unit)
            .join(BudgetDetail.program)
            .join(BudgetDetail.activity)
            .join(BudgetDetail.subactivity)
            .outerjoin(BudgetDetail.package_group)
            .outerjoin(BudgetDetail.account)
            .outerjoin(BudgetDetail.funding_source)
            .where(*filters)
            .order_by(*sort_columns)
        )
        result_rows = session.execute(statement).all()
        subactivity_keys: set[tuple[int, int]] = {
            (row.organizational_unit_id, row.subactivity_id) for row in result_rows
        }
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
                    # Lencana hanya untuk tagging sub kegiatan/paket utuh, bukan per rekening.
                    SubactivityTagging.account_id.is_(None),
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
        rows, total_groups = build_hierarchy_rows(
            result_rows, tagging_by_subactivity=tagging_by_subactivity
        )
        if level == "perangkat_daerah":
            rows = _department_rows(session, filters)
        elif level:
            depth = EXPORT_LEVELS.index(level)
            rows = [
                item for item in rows
                if EXPORT_LEVELS.index("sub_unit" if item["level"] == "skpd" else item["level"]) <= depth
            ]

    if export_format == "excel":
        # Baris rekening ikut diekspor hanya bila tabel sedang ditampilkan hingga Rekening Belanja.
        with_accounts = level == "rekening" if level else request.args.get("detail") == "rekening"
        workbook = Workbook(write_only=True)
        headers = [
            "Kode",
            "SKPD / Program / Kegiatan / Subkegiatan / Paket/Kelompok / Rekening Belanja",
            "Pagu",
            "Sumber Dana",
        ]
        indentation = {
            "skpd": 0,
            "program": 1,
            "kegiatan": 2,
            "sub_kegiatan": 3,
            "paket": 4,
            "rekening": 5,
        }
        worksheets = {}
        used_titles: set[str] = set()

        for item in rows:
            if item["level"] == "rekening" and not with_accounts:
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
            "paginated": False,
            "limit": None,
            "offset": None,
            "rows": rows,
        }
    )

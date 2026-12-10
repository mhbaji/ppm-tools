"""Impor tagging, jenis tagging, dan penandaan sub kegiatan."""

from ..admin_helpers import (
    _admin_upload_json,
    _save_admin_upload,
    _valid_year,
    _year_id,
)

from collections import defaultdict
from pathlib import Path

from flask import jsonify, request
from sqlalchemy import (
    delete,
    exists,
    func,
    or_,
    select,
    text,
)
from werkzeug.utils import secure_filename

from ...importing import (
    MAX_IMPORT_SIZE,
    MAX_IMPORT_SIZE_MESSAGE,
    parse_tagging_workbook,
)
from ...models import (
    BudgetDetail,
    TaggingType,
    PackageGroup,
    Department,
    Subactivity,
    OrganizationalUnit,
    SubactivityTagging,
    Year,
)
from ..common import (
    APIError,
    admin_required,
    escape_like,
    get_session,
    requested_stage_id,
    requested_year,
)
from . import admin_blueprint


@admin_blueprint.post("/admin/tagging-sub-kegiatan/import")
@admin_required
def import_admin_tagging():
    """Validate and import tagging assignments from a workbook."""
    upload = request.files.get("file")
    year_value = request.form.get("year", "")
    tagging_code_value = request.form.get("tagging_code", "")
    scope = request.form.get("scope", "both")
    filename = secure_filename(upload.filename or "") if upload else ""
    if upload is None or not filename or Path(filename).suffix.lower() != ".xlsx":
        raise APIError(400, "Pilih file Excel berformat .xlsx.")
    if (
        not year_value.isdecimal()
        or not tagging_code_value.isdecimal()
        or scope not in {"sub_kegiatan", "paket_kelompok", "both"}
    ):
        raise APIError(400, "Tahun dan jenis tagging wajib dipilih.")
    if request.content_length and request.content_length > MAX_IMPORT_SIZE + 1024 * 1024:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)
    year = int(year_value)
    tagging_code = int(tagging_code_value)

    file_bytes = upload.read(MAX_IMPORT_SIZE + 1)
    if len(file_bytes) > MAX_IMPORT_SIZE:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)
    try:
        import_rows = parse_tagging_workbook(file_bytes, scope)
    except ValueError as error:
        raise APIError(400, str(error)) from error

    with get_session() as database_session:
        with database_session.begin():
            year_id = _year_id(database_session, year)
            tagging_type = database_session.scalar(
                select(TaggingType).where(
                    TaggingType.code == tagging_code,
                    TaggingType.year_id == year_id,
                )
            )
            if tagging_type is None:
                raise APIError(400, "Jenis tagging tidak tersedia untuk tahun tersebut.")

            tagged_items: set[tuple[int, int, int | None]] = set()
            warnings: list[str] = []
            for import_row in import_rows:
                row_number = import_row["row_number"]
                unit_statement = select(OrganizationalUnit).where(OrganizationalUnit.year_id == year_id)
                if import_row["sub_unit_code"]:
                    unit_statement = unit_statement.where(
                        OrganizationalUnit.code == import_row["sub_unit_code"]
                    )
                else:
                    unit_statement = unit_statement.where(
                        func.lower(OrganizationalUnit.name)
                        == import_row["sub_unit_name"].casefold()
                    )
                units = database_session.scalars(unit_statement).all()
                if len(units) != 1:
                    warnings.append(
                        f"Baris {row_number}: sub unit "
                        f"{import_row['sub_unit_code'] or import_row['sub_unit_name']} "
                        "tidak ditemukan atau ambigu."
                    )
                    continue
                unit = units[0]
                if (
                    import_row["sub_unit_name"]
                    and unit.name.strip().casefold()
                    != import_row["sub_unit_name"].strip().casefold()
                ):
                    warnings.append(
                        f"Baris {row_number}: nama sub unit berbeda; kode sub unit digunakan."
                    )

                activity_statement = select(Subactivity).where(
                    Subactivity.year_id == year_id
                )
                if import_row["sub_kegiatan_code"]:
                    activity_statement = activity_statement.where(
                        Subactivity.code == import_row["sub_kegiatan_code"]
                    )
                else:
                    activity_statement = activity_statement.where(
                        func.lower(Subactivity.name)
                        == import_row["sub_kegiatan_name"].casefold()
                    )
                activities = database_session.scalars(activity_statement).all()
                if len(activities) != 1:
                    warnings.append(
                        f"Baris {row_number}: sub kegiatan "
                        f"{import_row['sub_kegiatan_code'] or import_row['sub_kegiatan_name']} "
                        "tidak ditemukan atau ambigu."
                    )
                    continue
                activity = activities[0]
                if (
                    import_row["sub_kegiatan_name"]
                    and activity.name.strip().casefold()
                    != import_row["sub_kegiatan_name"].strip().casefold()
                ):
                    warnings.append(
                        f"Baris {row_number}: nama sub kegiatan berbeda; "
                        "kode sub kegiatan digunakan."
                    )

                package_name = import_row["paket_kelompok_name"]
                include_package = scope in {"paket_kelompok", "both"} and bool(package_name)
                statement = (
                    select(BudgetDetail.package_group_id)
                    .where(
                        BudgetDetail.year_id == year_id,
                        BudgetDetail.organizational_unit_id == unit.id,
                        BudgetDetail.subactivity_id == activity.id,
                    )
                    .distinct()
                )
                if include_package:
                    statement = (
                        statement.join(
                            PackageGroup,
                            PackageGroup.id == BudgetDetail.package_group_id,
                        )
                        .where(PackageGroup.name == package_name)
                    )
                package_ids = database_session.scalars(statement).all()
                if not package_ids:
                    warnings.append(
                        f"Baris {row_number}: tidak ditemukan rincian anggaran untuk "
                        f"{unit.code}/{activity.code}"
                        + (f"/{package_name}" if include_package else "")
                        + "."
                    )
                    continue
                for package_id in package_ids:
                    if not include_package:
                        package_id = None
                    tagged_items.add((unit.id, activity.id, package_id))

            imported = 0
            ignored = 0
            for organizational_unit_id, subactivity_id, package_id in tagged_items:
                exact_match = database_session.scalar(
                    select(SubactivityTagging).where(
                        SubactivityTagging.year_id == year_id,
                        SubactivityTagging.organizational_unit_id == organizational_unit_id,
                        SubactivityTagging.subactivity_id == subactivity_id,
                        SubactivityTagging.tagging_type_id == tagging_type.id,
                        SubactivityTagging.package_group_id == package_id,
                    )
                )
                if exact_match is not None:
                    ignored += 1
                    continue
                base_match = database_session.scalar(
                    select(SubactivityTagging).where(
                        SubactivityTagging.year_id == year_id,
                        SubactivityTagging.organizational_unit_id == organizational_unit_id,
                        SubactivityTagging.subactivity_id == subactivity_id,
                        SubactivityTagging.tagging_type_id == tagging_type.id,
                        SubactivityTagging.package_group_id.is_(None),
                    )
                )
                if package_id is not None and base_match is not None:
                    base_match.package_group_id = package_id
                else:
                    database_session.add(
                        SubactivityTagging(
                            year_id=year_id,
                            organizational_unit_id=organizational_unit_id,
                            subactivity_id=subactivity_id,
                            tagging_type_id=tagging_type.id,
                            package_group_id=package_id,
                        )
                    )
                imported += 1
            metadata = _save_admin_upload(
                database_session,
                upload,
                file_bytes,
                "tagging_sub_kegiatan",
            )

    return jsonify(
        {
            "imported": imported,
            "ignored": ignored,
            "year": year,
            "tagging_code": tagging_code,
            "scope": scope,
            "warnings": warnings[:200],
            "file": _admin_upload_json(metadata),
        }
    ), 201


@admin_blueprint.get("/admin/tagging")
@admin_blueprint.get("/admin/tagging-sub-kegiatan")
@admin_required
def get_admin_tagging():
    """Return tagging assignments with filters and pagination."""
    try:
        limit = int(request.args.get("limit", "10"))
        offset = int(request.args.get("offset", "0"))
    except ValueError as error:
        raise APIError(400, "Parameter limit dan offset harus berupa bilangan bulat.") from error
    if not 1 <= limit <= 200 or offset < 0:
        raise APIError(400, "Limit harus 1–200 dan offset tidak boleh negatif.")

    search = request.args.get("q", "").strip()
    tagging_code_value = request.args.get("tagging_code", "")
    scope = request.args.get("scope", "sub_kegiatan")
    if scope not in {"sub_kegiatan", "paket_kelompok"}:
        raise APIError(400, "Parameter scope tidak valid.")
    if tagging_code_value and not tagging_code_value.isdecimal():
        raise APIError(400, "Parameter tagging_code harus berupa ID jenis tagging.")

    with get_session() as database_session:
        year = requested_year(database_session)
        year_id = _year_id(database_session, year)
        stage_id = requested_stage_id(database_session, year)
        filters = [
            BudgetDetail.year_id == year_id,
            BudgetDetail.stage_id == stage_id,
        ]
        if search:
            pattern = f"%{escape_like(search)}%"
            filters.append(
                or_(
                    Subactivity.code.ilike(pattern, escape="\\"),
                    Subactivity.name.ilike(pattern, escape="\\"),
                )
            )

        item_columns = [
            OrganizationalUnit.id,
            OrganizationalUnit.code,
            OrganizationalUnit.name,
            Subactivity.id,
            Subactivity.code,
            Subactivity.name,
            Department.name,
        ]
        item_statement = (
            select(*item_columns)
            .join(BudgetDetail, BudgetDetail.organizational_unit_id == OrganizationalUnit.id)
            .join(Subactivity, Subactivity.id == BudgetDetail.subactivity_id)
            .join(Department, Department.id == BudgetDetail.department_id)
            .where(*filters)
        )
        if scope == "paket_kelompok":
            item_statement = item_statement.add_columns(
                PackageGroup.id,
                PackageGroup.name,
            ).join(
                PackageGroup,
                PackageGroup.id == BudgetDetail.package_group_id,
            )

        if tagging_code_value:
            tagging_code = int(tagging_code_value)
            tagging_type = database_session.scalar(
                select(TaggingType).where(
                    TaggingType.code == tagging_code,
                    TaggingType.year_id == year_id,
                )
            )
            if tagging_type is None:
                raise APIError(400, "Jenis tagging tidak tersedia untuk tahun yang dipilih.")
            tag_exists = exists(
                select(1).where(
                    SubactivityTagging.year_id == year_id,
                    SubactivityTagging.tagging_type_id == tagging_type.id,
                    SubactivityTagging.organizational_unit_id == OrganizationalUnit.id,
                    SubactivityTagging.subactivity_id == Subactivity.id,
                    (
                        SubactivityTagging.package_group_id.is_not(None)
                        if scope == "paket_kelompok"
                        else SubactivityTagging.package_group_id.is_(None)
                    ),
                )
            )
            if scope == "paket_kelompok":
                tag_exists = exists(
                    select(1).where(
                        SubactivityTagging.year_id == year_id,
                        SubactivityTagging.tagging_type_id == tagging_type.id,
                        SubactivityTagging.organizational_unit_id == OrganizationalUnit.id,
                        SubactivityTagging.subactivity_id == Subactivity.id,
                        SubactivityTagging.package_group_id == PackageGroup.id,
                    )
                )
            item_statement = item_statement.where(tag_exists)

        item_statement = item_statement.distinct()
        total = database_session.scalar(
            select(func.count()).select_from(item_statement.subquery())
        ) or 0
        tagging_type = database_session.execute(
            select(TaggingType.code, TaggingType.name)
            .where(TaggingType.year_id == year_id)
            .order_by(TaggingType.name.asc(), TaggingType.code.asc())
        ).all()
        sort_columns = [OrganizationalUnit.name.asc(), Subactivity.name.asc()]
        if scope == "paket_kelompok":
            sort_columns.append(PackageGroup.name.asc())
        items = database_session.execute(
            item_statement.order_by(*sort_columns).limit(limit).offset(offset)
        ).all()

        organizational_unit_ids = [item[0] for item in items]
        subactivity_ids = [item[3] for item in items]
        tagging_rows = []
        if items:
            tag_statement = (
                select(
                    SubactivityTagging.organizational_unit_id,
                    SubactivityTagging.subactivity_id,
                    SubactivityTagging.package_group_id,
                    TaggingType.code,
                )
                .join(TaggingType)
                .where(
                    SubactivityTagging.year_id == year_id,
                    SubactivityTagging.organizational_unit_id.in_(organizational_unit_ids),
                    SubactivityTagging.subactivity_id.in_(subactivity_ids),
                    (
                        SubactivityTagging.package_group_id.is_not(None)
                        if scope == "paket_kelompok"
                        else SubactivityTagging.package_group_id.is_(None)
                    ),
                )
            )
            tagging_rows = database_session.execute(tag_statement).all()

    tags_by_item: dict[tuple[int, int, int | None], list[str]] = defaultdict(list)
    for organizational_unit_id, subactivity_id, package_id, tagging_code in tagging_rows:
        tags_by_item[(organizational_unit_id, subactivity_id, package_id)].append(
            str(tagging_code)
        )
    return jsonify(
        {
            "year": year,
            "tahapan_id": stage_id,
            "scope": scope,
            "total": total,
            "limit": limit,
            "offset": offset,
            "tagging_types": [
                {"code": str(code), "name": name} for code, name in tagging_type
            ],
            "items": [
                {
                    "sub_unit_id": item[0],
                    "sub_unit_code": item[1],
                    "sub_unit_name": item[2],
                    "sub_kegiatan_id": item[3],
                    "sub_kegiatan_code": item[4],
                    "sub_kegiatan_name": item[5],
                    "skpd_name": item[6],
                    "paket_kelompok_id": item[7] if scope == "paket_kelompok" else None,
                    "paket_kelompok_name": item[8] if scope == "paket_kelompok" else None,
                    "tagging_codes": sorted(
                        tags_by_item.get(
                            (
                                item[0],
                                item[3],
                                item[7] if scope == "paket_kelompok" else None,
                            ),
                            [],
                        )
                    ),
                }
                for item in items
            ],
        }
    )


@admin_blueprint.get("/admin/tagging-types")
@admin_required
def get_admin_tagging_types():
    """List tagging types available for admin management."""
    year_value = request.args.get("year")
    if year_value is not None and not year_value.isdecimal():
        raise APIError(400, "Parameter year harus berupa tahun yang valid.")

    with get_session() as database_session:
        statement = select(TaggingType)
        if year_value is not None:
            year_id = _year_id(database_session, int(year_value))
            statement = statement.where(TaggingType.year_id == year_id)
        tagging_type = database_session.execute(
            statement.order_by(
                TaggingType.year_id.desc(),
                TaggingType.name.asc(),
                TaggingType.code.asc(),
            )
        ).all()
        years_by_id = dict(
            database_session.execute(select(Year.id, Year.name)).all()
        )
    return jsonify(
        {
            "tagging_types": [
                {
                    "code": tagging_type.code,
                    "name": tagging_type.name,
                    "year": years_by_id[tagging_type.year_id],
                }
                for (tagging_type,) in tagging_type
            ]
        }
    )

@admin_blueprint.post("/admin/tagging-types")
@admin_required
def create_admin_tagging_type():
    """Create a tagging type after validating its code and name."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data jenis tagging tidak valid.")

    name = body.get("name")
    year = body.get("year")
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name.strip()) > 200
        or not _valid_year(year)
    ):
        raise APIError(
            400,
            "Nama dan tahun jenis tagging wajib diisi dengan format yang valid.",
        )

    name = name.strip()
    with get_session() as database_session:
        with database_session.begin():
            year_id = _year_id(database_session, year)
            if year_id is None:
                raise APIError(400, "Tahun belum tersedia.")
            duplicate = database_session.scalar(
                select(TaggingType.code)
                .where(
                    TaggingType.year_id == year_id,
                    func.lower(TaggingType.name) == name.lower(),
                )
                .limit(1)
            )
            if duplicate is not None:
                raise APIError(
                    409,
                    "Nama jenis tagging sudah digunakan pada tahun tersebut.",
                )
            last_id = database_session.scalar(
                text("SELECT seq FROM sqlite_sequence WHERE name='tagging_types'")
            ) or 0
            last_code = database_session.scalar(
                select(func.max(TaggingType.code))
            ) or 0
            next_code = max(last_id, last_code) + 1
            tagging_type = TaggingType(
                code=next_code,
                name=name,
                year_id=year_id,
            )
            database_session.add(tagging_type)
            database_session.flush()
            code = tagging_type.code

    return jsonify({"created": True, "code": code, "name": name, "year": year}), 201

@admin_blueprint.patch("/admin/tagging-types/<int:code>")
@admin_required
def update_admin_tagging_type(code: int):
    """Update a tagging type while preserving its references."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data jenis tagging tidak valid.")

    name = body.get("name")
    year = body.get("year")
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name.strip()) > 200
        or not isinstance(year, int)
        or isinstance(year, bool)
        or not 1900 <= year <= 2200
    ):
        raise APIError(
            400,
            "Nama dan tahun jenis tagging wajib diisi dengan format yang valid.",
        )

    name = name.strip()
    with get_session() as database_session:
        with database_session.begin():
            tagging_type = database_session.scalar(
                select(TaggingType).where(TaggingType.code == code)
            )
            if tagging_type is None:
                raise APIError(404, "Jenis tagging tidak ditemukan.")
            duplicate = database_session.scalar(
                select(TaggingType.code)
                .where(
                    TaggingType.year_id == _year_id(database_session, year),
                    func.lower(TaggingType.name) == name.lower(),
                    TaggingType.code != code,
                )
                .limit(1)
            )
            if duplicate is not None:
                raise APIError(
                    409,
                    "Nama jenis tagging sudah digunakan pada tahun tersebut.",
                )
            year_id = _year_id(database_session, year)
            if year_id is None:
                raise APIError(400, "Tahun belum tersedia.")
            if year_id != tagging_type.year_id:
                is_in_use = database_session.scalar(
                    select(SubactivityTagging.id)
                    .where(SubactivityTagging.tagging_type_id == tagging_type.id)
                    .limit(1)
                )
                if is_in_use is not None:
                    raise APIError(
                        409,
                        "Tahun tidak dapat diubah karena jenis tagging sudah digunakan.",
                    )

            tagging_type.name = name
            tagging_type.year_id = year_id
            result = {
                "updated": True,
                "code": tagging_type.code,
                "name": tagging_type.name,
                "year": year,
            }
    return jsonify(result)

@admin_blueprint.delete("/admin/tagging-types/<int:code>")
@admin_required
def delete_admin_tagging_type(code: int):
    """Delete a tagging type when it is no longer referenced."""
    with get_session() as database_session:
        with database_session.begin():
            tagging_type = database_session.scalar(
                select(TaggingType).where(TaggingType.code == code)
            )
            if tagging_type is None:
                raise APIError(404, "Jenis tagging tidak ditemukan.")
            database_session.execute(
                delete(SubactivityTagging).where(
                    SubactivityTagging.tagging_type_id == tagging_type.id,
                    SubactivityTagging.year_id == tagging_type.year_id,
                )
            )
            database_session.delete(tagging_type)
    return jsonify({"deleted": True, "code": code})

@admin_blueprint.put("/admin/tagging")
@admin_blueprint.put("/admin/tagging-sub-kegiatan")
@admin_required
def update_admin_tagging():
    """Save validated tagging assignments for the selected year."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data tagging tidak valid.")

    year = body.get("year")
    scope = body.get("scope", "sub_kegiatan")
    organizational_unit_id = body.get("sub_unit_id")
    subactivity_id = body.get("sub_kegiatan_id")
    package_id = body.get("paket_kelompok_id")
    tagging_codes = body.get("tagging_codes")
    if (
        not _valid_year(year)
        or scope not in {"sub_kegiatan", "paket_kelompok"}
        or not isinstance(organizational_unit_id, int)
        or isinstance(organizational_unit_id, bool)
        or not isinstance(subactivity_id, int)
        or isinstance(subactivity_id, bool)
        or (
            scope == "paket_kelompok"
            and (
                not isinstance(package_id, int)
                or isinstance(package_id, bool)
            )
        )
        or not isinstance(tagging_codes, list)
        or any(
            not isinstance(code, str) or not code.isdecimal()
            for code in tagging_codes
        )
        or len(tagging_codes) > 100
    ):
        raise APIError(400, "Data tagging tidak valid.")

    tagging_codes = list(dict.fromkeys(int(code) for code in tagging_codes))
    with get_session() as database_session:
        with database_session.begin():
            year_id = _year_id(database_session, year)
            availability_filters = [
                BudgetDetail.year_id == year_id,
                BudgetDetail.organizational_unit_id == organizational_unit_id,
                BudgetDetail.subactivity_id == subactivity_id,
            ]
            if scope == "paket_kelompok":
                availability_filters.append(
                    BudgetDetail.package_group_id == package_id
                )
            available_subactivity = database_session.scalar(
                select(BudgetDetail.id)
                .where(*availability_filters)
                .limit(1)
            )
            if available_subactivity is None:
                raise APIError(404, "Data tagging tidak tersedia pada tahun tersebut.")

            if tagging_codes:
                available_codes = set(
                    database_session.scalars(
                        select(TaggingType.code).where(
                            TaggingType.year_id == year_id,
                            TaggingType.code.in_(tagging_codes),
                        )
                    ).all()
                )
                if available_codes != set(tagging_codes):
                    raise APIError(400, "Terdapat jenis tagging yang tidak tersedia.")

            database_session.execute(
                delete(SubactivityTagging).where(
                    SubactivityTagging.year_id == year_id,
                    SubactivityTagging.organizational_unit_id == organizational_unit_id,
                    SubactivityTagging.subactivity_id == subactivity_id,
                    (
                        SubactivityTagging.package_group_id == package_id
                        if scope == "paket_kelompok"
                        else SubactivityTagging.package_group_id.is_(None)
                    ),
                )
            )
            database_session.add_all(
                [
                    SubactivityTagging(
                        year_id=year_id,
                        organizational_unit_id=organizational_unit_id,
                        subactivity_id=subactivity_id,
                        tagging_type_id=database_session.scalar(
                            select(TaggingType.id).where(
                                TaggingType.code == tagging_code,
                                TaggingType.year_id == year_id,
                            )
                        ),
                        package_group_id=(
                            package_id if scope == "paket_kelompok" else None
                        ),
                    )
                    for tagging_code in tagging_codes
                ]
            )

    return jsonify(
        {
            "saved": True,
            "year": year,
            "scope": scope,
            "sub_unit_id": organizational_unit_id,
            "sub_kegiatan_id": subactivity_id,
            "paket_kelompok_id": package_id if scope == "paket_kelompok" else None,
            "tagging_codes": tagging_codes,
        }
    )

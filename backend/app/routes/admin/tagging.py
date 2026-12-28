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
from ...tagging_subtypes import (
    delete_links_for_taggings,
    links_for_taggings,
    subtypes_by_name,
)
from ...models import (
    BudgetDetail,
    SubactivityTaggingSubtype,
    TaggingSubtype,
    Account,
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


def _link_subtypes(database_session, tagging_row, names, known_subtypes) -> int:
    """Tautkan baris tagging ke sub tagging bernama; yang sudah ada dilewati. Mengembalikan jumlah baru."""
    added = 0
    present = set(
        database_session.scalars(
            select(SubactivityTaggingSubtype.subtype_id).where(
                SubactivityTaggingSubtype.tagging_id == tagging_row.id
            )
        ).all()
    )
    for name in names:
        subtype = known_subtypes[name.casefold()]
        if subtype.id not in present:
            database_session.add(
                SubactivityTaggingSubtype(tagging_id=tagging_row.id, subtype_id=subtype.id)
            )
            present.add(subtype.id)
            added += 1
    return added


class _DryRun(Exception):
    """Membatalkan transaksi impor setelah pemeriksaan selesai."""


@admin_blueprint.post("/admin/tagging-sub-kegiatan/import")
@admin_required
def import_admin_tagging():
    """Validate and import tagging assignments from a workbook.

    ``dry_run=1`` menjalankan pemeriksaan yang sama lalu membatalkannya: tidak ada yang disimpan.
    """
    upload = request.files.get("file")
    year_value = request.form.get("year", "")
    tagging_code_value = request.form.get("tagging_code", "")
    scope = request.form.get("scope", "both")
    dry_run = request.form.get("dry_run", "0") == "1"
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

    result = {"year": year, "tagging_code": tagging_code, "scope": scope, "rows": len(import_rows)}
    try:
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

                tagged_items: dict[tuple[int, int, int | None, int | None], set[str]] = {}
                warnings: list[str] = []
                known_subtypes = subtypes_by_name(database_session, tagging_type.id)
                unknown_subtypes = sorted(
                    {
                        name
                        for import_row in import_rows
                        for name in import_row.get("subtagging_names", [])
                        if name.casefold() not in known_subtypes
                    },
                    key=str.casefold,
                )
                if unknown_subtypes:
                    raise APIError(
                        400,
                        "Sub tagging belum terdaftar pada jenis tagging ini: "
                        + ", ".join(unknown_subtypes[:10])
                        + ("…" if len(unknown_subtypes) > 10 else "")
                        + ". Tambahkan dulu di menu Tahapan dan Jenis Tagging atau perbaiki penulisannya.",
                    )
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
                    account_code = import_row["rekening_code"]
                    account_name = import_row["rekening_name"]
                    include_account = scope != "sub_kegiatan" and bool(account_code or account_name)
                    statement = (
                        select(BudgetDetail.package_group_id, BudgetDetail.account_id)
                        .where(
                            BudgetDetail.year_id == year_id,
                            BudgetDetail.organizational_unit_id == unit.id,
                            BudgetDetail.subactivity_id == activity.id,
                        )
                        .distinct()
                    )
                    if include_package:
                        statement = statement.join(
                            PackageGroup, PackageGroup.id == BudgetDetail.package_group_id
                        ).where(PackageGroup.name == package_name)
                    if include_account:
                        statement = statement.join(Account, Account.id == BudgetDetail.account_id).where(
                            Account.code == account_code
                            if account_code
                            else func.lower(Account.name) == account_name.casefold()
                        )
                    matches = database_session.execute(statement).all()
                    label = (
                        f"{unit.code}/{activity.code}"
                        + (f"/{package_name}" if include_package else "")
                        + (f"/{account_code or account_name}" if include_account else "")
                    )
                    if not matches:
                        warnings.append(f"Baris {row_number}: tidak ditemukan rincian anggaran untuk {label}.")
                        continue
                    if include_account:
                        account_ids = {account_id for _, account_id in matches}
                        if len(account_ids) > 1:
                            warnings.append(
                                f"Baris {row_number}: rekening {account_name} ambigu; isi KODE REKENING."
                            )
                            continue
                        account = database_session.get(Account, next(iter(account_ids)))
                        if account_name and account.name.strip().casefold() != account_name.strip().casefold():
                            warnings.append(
                                f"Baris {row_number}: nama rekening berbeda; kode rekening digunakan."
                            )
                    for package_id, account_id in matches:
                        if include_account:
                            key = (unit.id, activity.id, package_id, account_id)
                        else:
                            key = (unit.id, activity.id, package_id if include_package else None, None)
                        tagged_items.setdefault(key, set()).update(import_row.get("subtagging_names", []))

                imported = 0
                ignored = 0
                linked = 0

                def find_tagging(key):
                    unit_id, subactivity_id, package_id, account_id = key
                    return database_session.scalar(
                        select(SubactivityTagging).where(
                            SubactivityTagging.year_id == year_id,
                            SubactivityTagging.organizational_unit_id == unit_id,
                            SubactivityTagging.subactivity_id == subactivity_id,
                            SubactivityTagging.tagging_type_id == tagging_type.id,
                            SubactivityTagging.package_group_id == package_id,
                            SubactivityTagging.account_id == account_id,
                        ).limit(1)
                    )

                for key, subtype_names in tagged_items.items():
                    unit_id, subactivity_id, package_id, account_id = key
                    target = find_tagging(key)
                    if target is not None:
                        ignored += 1
                        linked += _link_subtypes(database_session, target, subtype_names, known_subtypes)
                        continue
                    # Impor yang lebih rinci menyempitkan tagging lama yang lebih luas,
                    # kecuali yang luas itu juga tertulis di file ini.
                    broader = []
                    if account_id is not None and package_id is not None:
                        broader.append((unit_id, subactivity_id, package_id, None))
                    if account_id is not None or package_id is not None:
                        broader.append((unit_id, subactivity_id, None, None))
                    for broad_key in broader:
                        if broad_key not in tagged_items:
                            target = find_tagging(broad_key)
                        if target is not None:
                            target.package_group_id = package_id
                            target.account_id = account_id
                            break
                    if target is None:
                        target = SubactivityTagging(
                            year_id=year_id,
                            organizational_unit_id=unit_id,
                            subactivity_id=subactivity_id,
                            tagging_type_id=tagging_type.id,
                            package_group_id=package_id,
                            account_id=account_id,
                        )
                        database_session.add(target)
                    database_session.flush()
                    linked += _link_subtypes(database_session, target, subtype_names, known_subtypes)
                    imported += 1
                if dry_run:
                    raise _DryRun
                metadata = _save_admin_upload(
                    database_session,
                    upload,
                    file_bytes,
                    "tagging_sub_kegiatan",
                )
    except _DryRun:
        metadata = None

    result.update(
        imported=imported,
        ignored=ignored,
        subtagging_links=linked,
        warnings=warnings[:200],
        warning_count=len(warnings),
    )
    if metadata is None:
        return jsonify({"dry_run": True, **result})
    return jsonify({"dry_run": False, "file": _admin_upload_json(metadata), **result}), 201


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
    if scope not in {"sub_kegiatan", "paket_kelompok", "rekening"}:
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
                    *(
                        [BudgetDetail.account.has(or_(
                            Account.code.ilike(pattern, escape="\\"),
                            Account.name.ilike(pattern, escape="\\"),
                        ))]
                        if scope == "rekening" else []
                    ),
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
        elif scope == "rekening":
            item_statement = (
                item_statement.add_columns(
                    PackageGroup.id, PackageGroup.name, Account.id, Account.code, Account.name
                )
                .join(Account, Account.id == BudgetDetail.account_id)
                .outerjoin(PackageGroup, PackageGroup.id == BudgetDetail.package_group_id)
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
            if scope == "paket_kelompok":
                level = (
                    SubactivityTagging.package_group_id == PackageGroup.id,
                    SubactivityTagging.account_id.is_(None),
                )
            elif scope == "rekening":
                level = (
                    SubactivityTagging.package_group_id.is_not_distinct_from(PackageGroup.id),
                    SubactivityTagging.account_id == Account.id,
                )
            else:
                level = (
                    SubactivityTagging.package_group_id.is_(None),
                    SubactivityTagging.account_id.is_(None),
                )
            tag_exists = exists(
                select(1).where(
                    SubactivityTagging.year_id == year_id,
                    SubactivityTagging.tagging_type_id == tagging_type.id,
                    SubactivityTagging.organizational_unit_id == OrganizationalUnit.id,
                    SubactivityTagging.subactivity_id == Subactivity.id,
                    *level,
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
        elif scope == "rekening":
            sort_columns.extend([PackageGroup.name.asc(), Account.code.asc()])
        items = database_session.execute(
            item_statement.order_by(*sort_columns).limit(limit).offset(offset)
        ).all()

        organizational_unit_ids = [item[0] for item in items]
        subactivity_ids = [item[3] for item in items]
        tagging_rows = []
        links: dict[int, list[int]] = {}
        subtypes_by_type: dict[str, list[dict]] = defaultdict(list)
        if items:
            tag_statement = (
                select(
                    SubactivityTagging.organizational_unit_id,
                    SubactivityTagging.subactivity_id,
                    SubactivityTagging.package_group_id,
                    TaggingType.code,
                    SubactivityTagging.id,
                    SubactivityTagging.account_id,
                )
                .join(TaggingType)
                .where(
                    SubactivityTagging.year_id == year_id,
                    SubactivityTagging.organizational_unit_id.in_(organizational_unit_ids),
                    SubactivityTagging.subactivity_id.in_(subactivity_ids),
                    SubactivityTagging.account_id.is_not(None)
                    if scope == "rekening"
                    else SubactivityTagging.account_id.is_(None),
                )
            )
            if scope != "rekening":
                tag_statement = tag_statement.where(
                    SubactivityTagging.package_group_id.is_not(None)
                    if scope == "paket_kelompok"
                    else SubactivityTagging.package_group_id.is_(None)
                )
            tagging_rows = database_session.execute(tag_statement).all()
        links = links_for_taggings(database_session, [row[4] for row in tagging_rows])
        subtypes_by_type: dict[str, list[dict]] = defaultdict(list)
        for subtype, type_code in database_session.execute(
            select(TaggingSubtype, TaggingType.code)
            .join(TaggingType, TaggingType.id == TaggingSubtype.tagging_type_id)
            .where(TaggingType.year_id == year_id)
            .order_by(TaggingSubtype.sort_order, TaggingSubtype.name)
        ).all():
            subtypes_by_type[str(type_code)].append({"id": subtype.id, "name": subtype.name})

    def item_key(item):
        """(sub unit, sub kegiatan, paket, rekening) sesuai cakupan daftar."""
        return (
            item[0],
            item[3],
            item[7] if scope in {"paket_kelompok", "rekening"} else None,
            item[9] if scope == "rekening" else None,
        )

    tags_by_item: dict[tuple, list[str]] = defaultdict(list)
    subtags_by_item: dict[tuple, dict[str, list[int]]] = defaultdict(dict)
    for organizational_unit_id, subactivity_id, package_id, tagging_code, row_id, account_id in tagging_rows:
        key = (organizational_unit_id, subactivity_id, package_id, account_id)
        tags_by_item[key].append(str(tagging_code))
        subtags_by_item[key][str(tagging_code)] = links.get(row_id, [])
    return jsonify(
        {
            "year": year,
            "tahapan_id": stage_id,
            "scope": scope,
            "total": total,
            "limit": limit,
            "offset": offset,
            "tagging_types": [
                {
                    "code": str(code),
                    "name": name,
                    "subtypes": subtypes_by_type.get(str(code), []),
                }
                for code, name in tagging_type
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
                    "paket_kelompok_id": item_key(item)[2],
                    "paket_kelompok_name": item[8] if scope in {"paket_kelompok", "rekening"} else None,
                    "rekening_id": item_key(item)[3],
                    "rekening_kode": item[10] if scope == "rekening" else None,
                    "rekening_nama": item[11] if scope == "rekening" else None,
                    "subtagging_ids": subtags_by_item.get(item_key(item), {}),
                    "tagging_codes": sorted(tags_by_item.get(item_key(item), [])),
                }
                for item in items
            ],
        }
    )


def next_tagging_code(database_session) -> int:
    """Kode jenis tagging berikutnya; kode yang pernah dipakai tidak dipakai lagi."""
    has_sequence_table = database_session.scalar(
        text("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'")
    )
    last_id = (
        database_session.scalar(text("SELECT seq FROM sqlite_sequence WHERE name='tagging_types'"))
        if has_sequence_table
        else 0
    ) or 0
    last_code = database_session.scalar(select(func.max(TaggingType.code))) or 0
    return max(last_id, last_code) + 1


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
            next_code = next_tagging_code(database_session)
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
            delete_links_for_taggings(
                database_session,
                select(SubactivityTagging.id).where(
                    SubactivityTagging.tagging_type_id == tagging_type.id,
                    SubactivityTagging.year_id == tagging_type.year_id,
                ),
            )
            database_session.execute(
                delete(SubactivityTagging).where(
                    SubactivityTagging.tagging_type_id == tagging_type.id,
                    SubactivityTagging.year_id == tagging_type.year_id,
                )
            )
            database_session.execute(
                delete(TaggingSubtype).where(TaggingSubtype.tagging_type_id == tagging_type.id)
            )
            database_session.delete(tagging_type)
    return jsonify({"deleted": True, "code": code})

@admin_blueprint.post("/admin/tagging-sub-kegiatan/delete-all")
@admin_required
def delete_all_admin_tagging():
    """Hapus semua penandaan tagging pada satu tahun (opsional satu jenis tagging).

    ``dry_run`` hanya menghitung. Jenis tagging, sub tagging, dan master anggaran
    tidak dihapus; hanya penandaan sub kegiatan/paket dan tautan sub taggingnya.
    """
    body = request.get_json(silent=True) or {}
    dry_run = body.get("dry_run") is True
    try:
        year = int(body.get("year"))
    except (TypeError, ValueError) as error:
        raise APIError(400, "Tahun wajib dipilih.") from error
    code = body.get("tagging_code")
    with get_session() as database_session:
        with database_session.begin():
            year_id = _year_id(database_session, year)
            if year_id is None:
                raise APIError(404, f"Tahun {year} tidak tersedia.")
            conditions = [SubactivityTagging.year_id == year_id]
            type_name = None
            if code not in (None, ""):
                try:
                    code_number = int(code)
                except (TypeError, ValueError) as error:
                    raise APIError(400, "Kode jenis tagging tidak valid.") from error
                tagging_type = database_session.scalar(
                    select(TaggingType).where(
                        TaggingType.code == code_number, TaggingType.year_id == year_id
                    )
                )
                if tagging_type is None:
                    raise APIError(404, "Jenis tagging tidak ditemukan pada tahun tersebut.")
                conditions.append(SubactivityTagging.tagging_type_id == tagging_type.id)
                type_name = tagging_type.name
            count = database_session.scalar(
                select(func.count()).select_from(SubactivityTagging).where(*conditions)
            ) or 0
            if not dry_run and count:
                delete_links_for_taggings(
                    database_session, select(SubactivityTagging.id).where(*conditions)
                )
                database_session.execute(delete(SubactivityTagging).where(*conditions))
    return jsonify(
        {"dry_run": dry_run, "year": year, "tagging_name": type_name, "deleted": 0 if dry_run else count, "count": count}
    )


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
    account_id = body.get("rekening_id") if scope == "rekening" else None
    tagging_codes = body.get("tagging_codes")
    subtagging_ids = body.get("subtagging_ids")
    if subtagging_ids is not None and (
        not isinstance(subtagging_ids, dict)
        or any(
            not isinstance(key, str)
            or not key.isdecimal()
            or not isinstance(value, list)
            or len(value) > 100
            or any(not isinstance(item, int) or isinstance(item, bool) for item in value)
            for key, value in subtagging_ids.items()
        )
    ):
        raise APIError(400, "Data sub tagging tidak valid.")
    if (
        not _valid_year(year)
        or scope not in {"sub_kegiatan", "paket_kelompok", "rekening"}
        or (scope == "rekening" and (not isinstance(account_id, int) or isinstance(account_id, bool)))
        or (scope == "rekening" and package_id is not None and not isinstance(package_id, int))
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
            elif scope == "rekening":
                availability_filters += [
                    BudgetDetail.package_group_id == package_id,
                    BudgetDetail.account_id == account_id,
                ]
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

            row_filters = (
                SubactivityTagging.year_id == year_id,
                SubactivityTagging.organizational_unit_id == organizational_unit_id,
                SubactivityTagging.subactivity_id == subactivity_id,
                SubactivityTagging.package_group_id == (None if scope == "sub_kegiatan" else package_id),
                SubactivityTagging.account_id == account_id,
            )
            # Sub tagging lama dipertahankan untuk jenis tagging yang tetap dipilih, kecuali
            # klien mengirim subtagging_ids untuk jenis tersebut.
            previous_links: dict[int, list[int]] = {}
            existing_rows = database_session.execute(
                select(SubactivityTagging.id, SubactivityTagging.tagging_type_id).where(*row_filters)
            ).all()
            existing_links = links_for_taggings(database_session, [row[0] for row in existing_rows])
            for row_id, type_id in existing_rows:
                previous_links[type_id] = existing_links.get(row_id, [])
            delete_links_for_taggings(
                database_session, select(SubactivityTagging.id).where(*row_filters)
            )
            database_session.execute(delete(SubactivityTagging).where(*row_filters))
            type_ids = {
                code: database_session.scalar(
                    select(TaggingType.id).where(
                        TaggingType.code == code, TaggingType.year_id == year_id
                    )
                )
                for code in tagging_codes
            }
            new_rows = []
            for tagging_code in tagging_codes:
                row = SubactivityTagging(
                    year_id=year_id,
                    organizational_unit_id=organizational_unit_id,
                    subactivity_id=subactivity_id,
                    tagging_type_id=type_ids[tagging_code],
                    package_group_id=None if scope == "sub_kegiatan" else package_id,
                    account_id=account_id,
                )
                database_session.add(row)
                new_rows.append((tagging_code, row))
            database_session.flush()
            for tagging_code, row in new_rows:
                if subtagging_ids is not None and str(tagging_code) in subtagging_ids:
                    wanted = list(dict.fromkeys(subtagging_ids[str(tagging_code)]))
                    valid = set(
                        database_session.scalars(
                            select(TaggingSubtype.id).where(
                                TaggingSubtype.tagging_type_id == row.tagging_type_id,
                                TaggingSubtype.id.in_(wanted),
                            )
                        ).all()
                    ) if wanted else set()
                    if valid != set(wanted):
                        raise APIError(400, "Terdapat sub tagging yang tidak tersedia pada jenis tagging itu.")
                else:
                    wanted = previous_links.get(row.tagging_type_id, [])
                for subtype_id in wanted:
                    database_session.add(
                        SubactivityTaggingSubtype(tagging_id=row.id, subtype_id=subtype_id)
                    )

    return jsonify(
        {
            "saved": True,
            "year": year,
            "scope": scope,
            "sub_unit_id": organizational_unit_id,
            "sub_kegiatan_id": subactivity_id,
            "paket_kelompok_id": None if scope == "sub_kegiatan" else package_id,
            "rekening_id": account_id,
            "tagging_codes": tagging_codes,
            "subtagging_ids": {
                str(code): sorted(
                    subtagging_ids[str(code)]
                    if subtagging_ids is not None and str(code) in subtagging_ids
                    else []
                )
                for code in tagging_codes
            } if subtagging_ids is not None else None,
        }
    )

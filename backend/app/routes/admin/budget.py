"""Tahun, tahapan, dan impor/riwayat data sub kegiatan (APBD)."""

from ..admin_helpers import (
    _admin_upload_json,
    _save_admin_upload,
    _valid_year,
    _year_has_data,
    _year_id,
)

from pathlib import Path

from flask import jsonify, request
from sqlalchemy import (
    delete,
    func,
    or_,
    select,
)
from werkzeug.utils import secure_filename

from ...importing import (
    MAX_IMPORT_SIZE,
    MAX_IMPORT_SIZE_MESSAGE,
    import_summary,
    parse_budget_workbook,
    save_budget_import,
)
from ...models import (
    BudgetDetail,
    DatasetInfo,
    OrganizationalUnit,
    Stage,
    Subactivity,
    SubactivityTagging,
    Year,
)
from ..common import (
    APIError,
    admin_required,
    get_session,
    requested_stage_id,
    requested_year,
)
from . import admin_blueprint


@admin_blueprint.get("/admin/sub-kegiatan/summary")
@admin_required
def get_admin_subactivity_summary():
    """Summarize imported subactivities for the admin interface."""
    with get_session() as database_session:
        year = requested_year(database_session)
        year_id = _year_id(database_session, year)
        stage_id = requested_stage_id(database_session, year)
        filters = (
            BudgetDetail.year_id == year_id,
            BudgetDetail.stage_id == stage_id,
        )
        summary = database_session.execute(
            select(
                func.count(func.distinct(BudgetDetail.department_id)),
                func.count(func.distinct(BudgetDetail.program_id)),
                func.count(func.distinct(BudgetDetail.activity_id)),
                func.count(func.distinct(BudgetDetail.subactivity_id)),
            ).where(*filters)
        ).one()
    return jsonify(
        {
            "year": year,
            "tahapan_id": stage_id,
            "skpd": summary[0],
            "program": summary[1],
            "kegiatan": summary[2],
            "sub_kegiatan": summary[3],
        }
    )


@admin_blueprint.delete("/admin/sub-kegiatan")
@admin_required
def delete_admin_subactivity():
    """Hapus anggaran satu sub kegiatan milik satu sub unit pada tahun dan tahapan tertentu."""
    unit_code = request.args.get("sub_unit_code", "")
    subactivity_code = request.args.get("sub_kegiatan_code", "")
    if not unit_code or not subactivity_code:
        raise APIError(400, "Sub unit dan sub kegiatan wajib diisi.")
    with get_session() as database_session:
        with database_session.begin():
            year = requested_year(database_session)
            year_id = _year_id(database_session, year)
            stage_id = requested_stage_id(database_session, year)
            removed = database_session.execute(
                delete(BudgetDetail).where(
                    BudgetDetail.year_id == year_id,
                    BudgetDetail.stage_id == stage_id,
                    BudgetDetail.organizational_unit_id.in_(
                        select(OrganizationalUnit.id).where(
                            OrganizationalUnit.year_id == year_id,
                            OrganizationalUnit.code == unit_code,
                        )
                    ),
                    BudgetDetail.subactivity_id.in_(
                        select(Subactivity.id).where(
                            Subactivity.year_id == year_id,
                            Subactivity.code == subactivity_code,
                        )
                    ),
                )
            ).rowcount
            if not removed:
                raise APIError(404, "Sub kegiatan tidak ada pada anggaran tahapan tersebut.")
            # Tahapan yang jadi kosong tidak lagi punya data impor.
            stage_empty = database_session.scalar(
                select(BudgetDetail.id).where(BudgetDetail.stage_id == stage_id).limit(1)
            ) is None
            if stage_empty:
                database_session.execute(delete(DatasetInfo).where(DatasetInfo.stage_id == stage_id))
    return jsonify({"deleted": True, "rows": removed, "stage_empty": stage_empty})


def _with_package_warning(summary: dict, rows: list[dict], replaced_packages: int) -> dict:
    """Beri tahu bila impor tanpa paket/kelompok menggantikan baris tahapan yang memuat paket."""
    if replaced_packages and not any(row.get("nama_paket_kelompok") for row in rows):
        summary["warnings"].append(
            f"Tahapan ini sebelumnya memuat {replaced_packages} baris dengan paket/kelompok; "
            "file ini tidak memiliki kolom paket/kelompok sehingga baris tersebut kini tanpa paket."
        )
    return summary


@admin_blueprint.post("/admin/sub-kegiatan/import")
@admin_required
def import_admin_subactivities():
    """Validate and import a budget workbook for subactivities."""
    upload = request.files.get("file")
    year_value = request.form.get("year", "")
    stage_value = request.form.get("tahapan_id", "")
    filename = secure_filename(upload.filename or "") if upload else ""
    if upload is None or not filename or Path(filename).suffix.lower() != ".xlsx":
        raise APIError(400, "Pilih file Excel berformat .xlsx.")
    if not year_value.isdecimal() or not 1900 <= int(year_value) <= 2200:
        raise APIError(400, "Tahun impor harus berupa tahun yang valid.")
    if not stage_value.isdecimal():
        raise APIError(400, "Pilih jenis tahapan yang tersedia.")
    if request.content_length and request.content_length > MAX_IMPORT_SIZE + 1024 * 1024:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)

    file_bytes = upload.read(MAX_IMPORT_SIZE + 1)
    if len(file_bytes) > MAX_IMPORT_SIZE:
        raise APIError(413, MAX_IMPORT_SIZE_MESSAGE)
    try:
        rows = parse_budget_workbook(file_bytes, int(year_value))
        with get_session() as database_session:
            with database_session.begin():
                stage = database_session.get(Stage, int(stage_value))
                if stage is None or stage.year.name != int(year_value):
                    raise APIError(400, "Jenis tahapan tidak tersedia untuk tahun tersebut.")
                replaced_packages = database_session.scalar(
                    select(func.count())
                    .select_from(BudgetDetail)
                    .where(
                        BudgetDetail.stage_id == int(stage_value),
                        BudgetDetail.package_group_id.is_not(None),
                    )
                ) or 0
                imported, stage_name = save_budget_import(
                    database_session,
                    rows,
                    int(year_value),
                    int(stage_value),
                )
                has_account_tags = database_session.scalar(
                    select(SubactivityTagging.id)
                    .where(
                        SubactivityTagging.year_id == stage.year_id,
                        SubactivityTagging.account_id.is_not(None),
                    )
                    .limit(1)
                ) is not None
                metadata = _save_admin_upload(
                    database_session,
                    upload,
                    file_bytes,
                    "sub_kegiatan",
                )
    except ValueError as error:
        raise APIError(400, str(error)) from error
    except OSError as error:
        raise APIError(500, "File impor tidak dapat disimpan ke storage.") from error

    summary = _with_package_warning(import_summary(rows), rows, replaced_packages)
    if has_account_tags:
        summary["warnings"].append(
            "Tahun ini punya tagging sampai rekening; terapkan lagi file aturan tagging "
            "agar paket/kelompok tahapan ini ikut tertandai."
        )
    return jsonify(
        {
            "imported": imported,
            "year": int(year_value),
            "tahapan_id": int(stage_value),
            "tahapan_name": stage_name,
            "summary": summary,
            "file": _admin_upload_json(metadata),
        }
    ), 201


@admin_blueprint.get("/admin/years")
@admin_required
def get_admin_years():
    """List years available for admin data management."""
    with get_session() as database_session:
        years = database_session.scalars(
            select(Year).order_by(Year.name.desc())
        ).all()
    return jsonify(
        {"years": [{"id": item.id, "year": item.name} for item in years]}
    )


@admin_blueprint.post("/admin/years")
@admin_required
def create_admin_year():
    """Create a supported calendar year."""
    body = request.get_json(silent=True)
    year = body.get("year") if isinstance(body, dict) else None
    if not _valid_year(year):
        raise APIError(400, "Tahun harus berupa angka antara 1900 dan 2200.")
    with get_session() as database_session:
        with database_session.begin():
            if _year_id(database_session, year) is not None:
                raise APIError(409, "Tahun tersebut sudah tersedia.")
            item = Year(name=year)
            database_session.add(item)
            database_session.flush()
            result = {"id": item.id, "year": item.name}
    return jsonify({"created": True, **result}), 201


@admin_blueprint.patch("/admin/years/<int:year_id>")
@admin_required
def update_admin_year(year_id: int):
    """Update an existing calendar year."""
    body = request.get_json(silent=True)
    year = body.get("year") if isinstance(body, dict) else None
    if not _valid_year(year):
        raise APIError(400, "Tahun harus berupa angka antara 1900 dan 2200.")
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(Year, year_id)
            if item is None:
                raise APIError(404, "Tahun tidak ditemukan.")
            duplicate = database_session.scalar(
                select(Year.id).where(Year.name == year, Year.id != year_id)
            )
            if duplicate is not None:
                raise APIError(409, "Tahun tersebut sudah tersedia.")
            if item.name != year and _year_has_data(database_session, year_id):
                raise APIError(409, "Tahun tidak dapat diubah karena sudah digunakan.")
            item.name = year
            result = {"id": item.id, "year": item.name}
    return jsonify({"updated": True, **result})


@admin_blueprint.delete("/admin/years/<int:year_id>")
@admin_required
def delete_admin_year(year_id: int):
    """Delete a year only when its data can be safely removed."""
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(Year, year_id)
            if item is None:
                raise APIError(404, "Tahun tidak ditemukan.")
            if _year_has_data(database_session, year_id):
                raise APIError(409, "Tahun tidak dapat dihapus karena sudah digunakan.")
            database_session.delete(item)
    return jsonify({"deleted": True, "id": year_id})


@admin_blueprint.get("/admin/tahapan")
@admin_required
def get_admin_stage():
    """List budget stages for the selected year."""
    year_value = request.args.get("year", "")
    if not year_value.isdecimal():
        raise APIError(400, "Parameter year harus berupa tahun yang valid.")
    with get_session() as database_session:
        year_id = _year_id(database_session, int(year_value))
        stages = database_session.scalars(
            select(Stage)
            .where(Stage.year_id == year_id)
            .order_by(Stage.code, Stage.name)
        ).all()
    return jsonify(
        {
            "tahapan": [
                {
                    "id": stage.id,
                    "code": stage.code,
                    "name": stage.name,
                    "year": int(year_value),
                }
                for stage in stages
            ]
        }
    )


@admin_blueprint.post("/admin/tahapan")
@admin_required
def create_admin_stage():
    """Create a budget stage for a selected year."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data tahapan tidak valid.")
    code = body.get("code")
    name = body.get("name")
    year = body.get("year")
    if (
        not isinstance(code, int)
        or isinstance(code, bool)
        or code < 0
        or not isinstance(name, str)
        or not name.strip()
        or len(name.strip()) > 200
        or not _valid_year(year)
    ):
        raise APIError(400, "Kode, nama, dan tahun tahapan wajib diisi dengan benar.")
    with get_session() as database_session:
        with database_session.begin():
            year_id = _year_id(database_session, year)
            if year_id is None:
                raise APIError(400, "Tahun belum tersedia.")
            duplicate = database_session.scalar(
                select(Stage.id).where(
                    Stage.year_id == year_id,
                    or_(
                        Stage.code == code,
                        func.lower(Stage.name) == name.strip().lower(),
                    ),
                )
            )
            if duplicate is not None:
                raise APIError(409, "Kode atau nama tahapan sudah digunakan.")
            stage = Stage(code=code, name=name.strip(), year_id=year_id)
            database_session.add(stage)
            database_session.flush()
            result = {"id": stage.id, "code": stage.code, "name": stage.name, "year": year}
    return jsonify({"created": True, **result}), 201


@admin_blueprint.patch("/admin/tahapan/<int:tahapan_id>")
@admin_required
def update_admin_stage(tahapan_id: int):
    """Update a budget stage and its year association."""
    stage_id = tahapan_id
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data tahapan tidak valid.")
    code = body.get("code")
    name = body.get("name")
    year = body.get("year")
    if (
        not isinstance(code, int)
        or isinstance(code, bool)
        or code < 0
        or not isinstance(name, str)
        or not name.strip()
        or len(name.strip()) > 200
        or not _valid_year(year)
    ):
        raise APIError(400, "Kode, nama, dan tahun tahapan wajib diisi dengan benar.")
    with get_session() as database_session:
        with database_session.begin():
            stage = database_session.get(Stage, stage_id)
            year_id = _year_id(database_session, year)
            if stage is None:
                raise APIError(404, "Tahapan tidak ditemukan.")
            if year_id is None:
                raise APIError(400, "Tahun belum tersedia.")
            duplicate = database_session.scalar(
                select(Stage.id).where(
                    Stage.year_id == year_id,
                    or_(
                        Stage.code == code,
                        func.lower(Stage.name) == name.strip().lower(),
                    ),
                    Stage.id != stage_id,
                )
            )
            if duplicate is not None:
                raise APIError(409, "Kode atau nama tahapan sudah digunakan.")
            has_budget = database_session.scalar(
                select(BudgetDetail.id).where(BudgetDetail.stage_id == stage_id).limit(1)
            )
            if has_budget is not None and stage.year_id != year_id:
                raise APIError(409, "Tahun tahapan tidak dapat diubah karena memiliki data anggaran.")
            stage.code = code
            stage.name = name.strip()
            stage.year_id = year_id
            result = {"id": stage.id, "code": stage.code, "name": stage.name, "year": year}
    return jsonify({"updated": True, **result})


@admin_blueprint.delete("/admin/tahapan/<int:tahapan_id>")
@admin_required
def delete_admin_stage(tahapan_id: int):
    """Delete a budget stage when it is safe to remove."""
    stage_id = tahapan_id
    with get_session() as database_session:
        with database_session.begin():
            stage = database_session.get(Stage, stage_id)
            if stage is None:
                raise APIError(404, "Tahapan tidak ditemukan.")
            has_budget = database_session.scalar(
                select(BudgetDetail.id).where(BudgetDetail.stage_id == stage_id).limit(1)
            )
            if has_budget is not None:
                raise APIError(409, "Tahapan tidak dapat dihapus karena memiliki data anggaran.")
            database_session.execute(
                delete(DatasetInfo).where(DatasetInfo.stage_id == stage_id)
            )
            database_session.delete(stage)
    return jsonify({"deleted": True, "id": stage_id})


@admin_blueprint.get("/admin/sub-kegiatan/imports")
@admin_required
def get_admin_imports():
    """List subactivity imports and their source workbooks."""
    year_value = request.args.get("year", "")
    if not year_value.isdecimal():
        raise APIError(400, "Parameter year harus berupa tahun yang valid.")
    with get_session() as database_session:
        year_id = _year_id(database_session, int(year_value))
        imports = database_session.execute(
            select(
                DatasetInfo.id,
                Stage.id,
                Stage.code,
                Stage.name,
                DatasetInfo.updated_at,
                func.count(BudgetDetail.id),
            )
            .join(Stage, Stage.id == DatasetInfo.stage_id)
            .outerjoin(
                BudgetDetail,
                (BudgetDetail.year_id == DatasetInfo.year_id)
                & (BudgetDetail.stage_id == DatasetInfo.stage_id),
            )
            .where(DatasetInfo.year_id == year_id)
            .group_by(
                DatasetInfo.id,
                Stage.id,
                Stage.code,
                Stage.name,
                DatasetInfo.updated_at,
            )
            .order_by(Stage.code, Stage.name)
        ).all()
    return jsonify(
        {
            "imports": [
                {
                    "id": row[0],
                    "tahapan_id": row[1],
                    "code": row[2],
                    "name": row[3],
                    "updated_at": row[4].isoformat(sep=" "),
                    "rows": row[5],
                    "year": int(year_value),
                }
                for row in imports
            ]
        }
    )


@admin_blueprint.delete("/admin/sub-kegiatan/imports/<int:tahapan_id>")
@admin_required
def delete_admin_import(tahapan_id: int):
    """Remove an imported subactivity dataset and its metadata."""
    stage_id = tahapan_id
    year_value = request.args.get("year", "")
    if not year_value.isdecimal():
        raise APIError(400, "Parameter year harus berupa tahun yang valid.")
    with get_session() as database_session:
        with database_session.begin():
            year_id = _year_id(database_session, int(year_value))
            if year_id is None:
                raise APIError(404, "Tahun tidak ditemukan.")
            info = database_session.scalar(
                select(DatasetInfo).where(
                    DatasetInfo.year_id == year_id,
                    DatasetInfo.stage_id == stage_id,
                )
            )
            removed = database_session.execute(
                delete(BudgetDetail).where(
                    BudgetDetail.year_id == year_id,
                    BudgetDetail.stage_id == stage_id,
                )
            ).rowcount
            # Data tanpa riwayat impor (atau sebaliknya) tetap bisa dibersihkan.
            if info is None and not removed:
                raise APIError(404, "Tidak ada data anggaran pada tahapan tersebut.")
            if info is not None:
                database_session.delete(info)
    return jsonify(
        {"deleted": True, "year": int(year_value), "tahapan_id": stage_id, "rows": removed}
    )

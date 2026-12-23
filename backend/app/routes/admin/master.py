"""Data master: katalog referensi, perangkat daerah, dan alias SKPD."""

from ..admin_helpers import (
    _catalog_item_used,
    _catalog_model,
    _master_item_used,
    _master_model,
    _master_year_id,
    _valid_name,
    _year_id,
)

from flask import jsonify, request
from sqlalchemy import func, select

from ...models import (
    Department,
    DepartmentAlias,
    OrganizationalUnit,
    PerformanceTarget,
    Year,
)
from ..common import APIError, admin_required, get_session
from . import admin_blueprint


@admin_blueprint.get("/admin/catalog/<catalog>")
@admin_required
def get_admin_catalog(catalog: str):
    """List values in a supported reference catalog."""
    model = _catalog_model(catalog)
    year_value = request.args.get("year", "")
    with get_session() as database_session:
        statement = select(model)
        if year_value:
            if not year_value.isdecimal():
                raise APIError(400, "Parameter year harus berupa tahun yang valid.")
            year_id = database_session.scalar(
                select(Year.id).where(Year.name == int(year_value))
            )
            if year_id is None:
                raise APIError(404, f"Tahun {year_value} tidak tersedia.")
            reference_column = {
                "indikator": PerformanceTarget.indicator_id,
                "satuan": PerformanceTarget.unit_id,
            }.get(catalog)
            if reference_column is not None:
                statement = (
                    statement.join(PerformanceTarget, reference_column == model.id)
                    .where(PerformanceTarget.year_id == year_id)
                    .distinct()
                )
        items = database_session.scalars(
            statement.order_by(func.lower(model.name), model.id)
        ).all()
    return jsonify({"items": [{"id": item.id, "name": item.name} for item in items]})


@admin_blueprint.post("/admin/catalog/<catalog>")
@admin_required
def create_admin_catalog_item(catalog: str):
    """Add a validated value to a reference catalog."""
    model = _catalog_model(catalog)
    body = request.get_json(silent=True)
    name = body.get("name") if isinstance(body, dict) else None
    if not _valid_name(name):
        raise APIError(400, "Nama wajib diisi (maksimal 200 karakter).")
    name = name.strip()
    with get_session() as database_session:
        with database_session.begin():
            duplicate = database_session.scalar(
                select(model.id).where(func.lower(model.name) == name.lower()).limit(1)
            )
            if duplicate is not None:
                raise APIError(409, "Nama tersebut sudah tersedia.")
            item = model(name=name)
            database_session.add(item)
            database_session.flush()
            result = {"id": item.id, "name": item.name}
    return jsonify({"created": True, **result}), 201


@admin_blueprint.patch("/admin/catalog/<catalog>/<int:item_id>")
@admin_required
def update_admin_catalog_item(catalog: str, item_id: int):
    """Update a reference value without breaking existing links."""
    model = _catalog_model(catalog)
    body = request.get_json(silent=True)
    name = body.get("name") if isinstance(body, dict) else None
    if not _valid_name(name):
        raise APIError(400, "Nama wajib diisi (maksimal 200 karakter).")
    name = name.strip()
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(model, item_id)
            if item is None:
                raise APIError(404, "Data referensi tidak ditemukan.")
            duplicate = database_session.scalar(
                select(model.id)
                .where(func.lower(model.name) == name.lower(), model.id != item_id)
                .limit(1)
            )
            if duplicate is not None:
                raise APIError(409, "Nama tersebut sudah tersedia.")
            item.name = name
            result = {"id": item.id, "name": item.name}
    return jsonify({"updated": True, **result})


@admin_blueprint.delete("/admin/catalog/<catalog>/<int:item_id>")
@admin_required
def delete_admin_catalog_item(catalog: str, item_id: int):
    """Delete a reference value only when it is unused."""
    model = _catalog_model(catalog)
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(model, item_id)
            if item is None:
                raise APIError(404, "Data referensi tidak ditemukan.")
            if _catalog_item_used(database_session, catalog, item_id):
                raise APIError(409, "Data referensi tidak dapat dihapus karena sudah digunakan.")
            database_session.delete(item)
    return jsonify({"deleted": True, "id": item_id})


@admin_blueprint.get("/admin/perangkat-daerah")
@admin_required
def get_admin_department():
    """Return departments, aliases, and organizational units for management."""
    year_value = request.args.get("year", "")
    if not year_value.isdecimal():
        raise APIError(400, "Parameter year harus berupa tahun yang valid.")
    year = int(year_value)
    with get_session() as database_session:
        year_id = _year_id(database_session, year)
        if year_id is None:
            raise APIError(404, f"Tahun {year} tidak tersedia.")
        department_items = database_session.scalars(
            select(Department).where(Department.year_id == year_id).order_by(Department.code)
        ).all()
        organizational_units = database_session.scalars(
            select(OrganizationalUnit).where(OrganizationalUnit.year_id == year_id).order_by(OrganizationalUnit.code)
        ).all()
        result = {
            "skpd": [
                {
                    "id": item.id,
                    "code": item.code,
                    "name": item.name,
                    "aliases": [
                        {"id": alias.id, "name": alias.name}
                        for alias in item.aliases
                    ],
                }
                for item in department_items
            ],
            "sub_units": [
                {"id": item.id, "code": item.code, "name": item.name}
                for item in organizational_units
            ],
        }
    return jsonify(result)


@admin_blueprint.post("/admin/perangkat-daerah/<resource>")
@admin_required
def create_admin_department_item(resource: str):
    """Create a department or organizational unit."""
    model = _master_model(resource)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data perangkat daerah tidak valid.")
    code = body.get("code")
    name = body.get("name")
    if not isinstance(code, str) or not code.strip() or len(code.strip()) > 100:
        raise APIError(400, "Kode wajib diisi (maksimal 100 karakter).")
    if not _valid_name(name):
        raise APIError(400, "Nama wajib diisi (maksimal 200 karakter).")
    with get_session() as database_session:
        with database_session.begin():
            year_id = _master_year_id(database_session, body.get("year"))
            code = code.strip()
            name = name.strip()
            duplicate = database_session.scalar(
                select(model.id)
                .where(model.year_id == year_id, model.code == code)
                .limit(1)
            )
            if duplicate is not None:
                raise APIError(409, "Kode sudah digunakan pada tahun tersebut.")
            item = model(code=code, name=name, year_id=year_id)
            database_session.add(item)
            database_session.flush()
            result = {"id": item.id, "code": item.code, "name": item.name}
    return jsonify({"created": True, **result}), 201


@admin_blueprint.patch("/admin/perangkat-daerah/<resource>/<int:item_id>")
@admin_required
def update_admin_department_item(resource: str, item_id: int):
    """Update a department or organizational unit."""
    model = _master_model(resource)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data perangkat daerah tidak valid.")
    code = body.get("code")
    name = body.get("name")
    if not isinstance(code, str) or not code.strip() or len(code.strip()) > 100:
        raise APIError(400, "Kode wajib diisi (maksimal 100 karakter).")
    if not _valid_name(name):
        raise APIError(400, "Nama wajib diisi (maksimal 200 karakter).")
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(model, item_id)
            if item is None:
                raise APIError(404, "Data perangkat daerah tidak ditemukan.")
            year_id = _master_year_id(database_session, body.get("year"))
            code = code.strip()
            name = name.strip()
            duplicate = database_session.scalar(
                select(model.id)
                .where(
                    model.year_id == year_id,
                    model.code == code,
                    model.id != item_id,
                )
                .limit(1)
            )
            if duplicate is not None:
                raise APIError(409, "Kode sudah digunakan pada tahun tersebut.")
            if (
                item.year_id != year_id
                and _master_item_used(database_session, resource, item_id)
            ):
                raise APIError(409, "Tahun tidak dapat diubah karena data sudah digunakan.")
            item.code = code
            item.name = name
            item.year_id = year_id
            result = {"id": item.id, "code": item.code, "name": item.name}
    return jsonify({"updated": True, **result})


@admin_blueprint.delete("/admin/perangkat-daerah/<resource>/<int:item_id>")
@admin_required
def delete_admin_department_item(resource: str, item_id: int):
    """Delete a department resource only when it is unused."""
    model = _master_model(resource)
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(model, item_id)
            if item is None:
                raise APIError(404, "Data perangkat daerah tidak ditemukan.")
            if _master_item_used(database_session, resource, item_id):
                raise APIError(409, "Data tidak dapat dihapus karena sudah digunakan.")
            database_session.delete(item)
    return jsonify({"deleted": True, "id": item_id})


@admin_blueprint.post("/admin/skpd/<int:skpd_id>/aliases")
@admin_required
def create_admin_department_alias(skpd_id: int):
    """Add an alternate name for a department."""
    department_id = skpd_id
    body = request.get_json(silent=True)
    name = body.get("name") if isinstance(body, dict) else None
    if not _valid_name(name):
        raise APIError(400, "Nama alias wajib diisi (maksimal 200 karakter).")
    name = name.strip()
    with get_session() as database_session:
        with database_session.begin():
            department = database_session.get(Department, department_id)
            if department is None:
                raise APIError(404, "SKPD tidak ditemukan.")
            duplicate = database_session.scalar(
                select(DepartmentAlias.id)
                .where(
                    DepartmentAlias.department_id == department_id,
                    func.lower(DepartmentAlias.name) == name.lower(),
                )
                .limit(1)
            )
            if duplicate is not None:
                raise APIError(409, "Alias sudah tersedia untuk SKPD tersebut.")
            alias = DepartmentAlias(department_id=department_id, name=name)
            database_session.add(alias)
            database_session.flush()
            result = {"id": alias.id, "name": alias.name}
    return jsonify({"created": True, **result}), 201


@admin_blueprint.patch("/admin/skpd-aliases/<int:alias_id>")
@admin_required
def update_admin_department_alias(alias_id: int):
    """Change an alternate department name."""
    body = request.get_json(silent=True)
    name = body.get("name") if isinstance(body, dict) else None
    if not _valid_name(name):
        raise APIError(400, "Nama alias wajib diisi (maksimal 200 karakter).")
    name = name.strip()
    with get_session() as database_session:
        with database_session.begin():
            alias = database_session.get(DepartmentAlias, alias_id)
            if alias is None:
                raise APIError(404, "Alias SKPD tidak ditemukan.")
            duplicate = database_session.scalar(
                select(DepartmentAlias.id)
                .where(
                    DepartmentAlias.department_id == alias.department_id,
                    func.lower(DepartmentAlias.name) == name.lower(),
                    DepartmentAlias.id != alias_id,
                )
                .limit(1)
            )
            if duplicate is not None:
                raise APIError(409, "Alias sudah tersedia untuk SKPD tersebut.")
            alias.name = name
            result = {"id": alias.id, "name": alias.name, "skpd_id": alias.department_id}
    return jsonify({"updated": True, **result})


@admin_blueprint.delete("/admin/skpd-aliases/<int:alias_id>")
@admin_required
def delete_admin_department_alias(alias_id: int):
    """Remove an alternate department name."""
    with get_session() as database_session:
        with database_session.begin():
            alias = database_session.get(DepartmentAlias, alias_id)
            if alias is None:
                raise APIError(404, "Alias SKPD tidak ditemukan.")
            database_session.delete(alias)
    return jsonify({"deleted": True, "id": alias_id})

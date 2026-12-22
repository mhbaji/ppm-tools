"""Sub tagging (mis. strategi pada tagging Kemiskinan) dan template Excel tagging."""

from io import BytesIO

from flask import jsonify, request, send_file
from sqlalchemy import func, select

from ...models import (
    SubactivityTagging,
    SubactivityTaggingSubtype,
    TaggingSubtype,
    TaggingType,
)
from ...tagging_subtypes import MAX_SUBTYPE_NAME, build_tagging_template
from ..admin_helpers import _year_id
from ..common import APIError, admin_required, get_session
from . import admin_blueprint

XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _tagging_type_by_code(session, code: int) -> TaggingType:
    tagging_type = session.scalar(select(TaggingType).where(TaggingType.code == code))
    if tagging_type is None:
        raise APIError(404, "Jenis tagging tidak ditemukan.")
    return tagging_type


def _subtype_json(item: TaggingSubtype, usage: int = 0) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "sort_order": item.sort_order,
        "tagging_code": item.tagging_type.code,
        "usage_count": usage,
    }


def _clean_name(value) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_SUBTYPE_NAME:
        raise APIError(400, f"Nama sub tagging wajib diisi (maksimal {MAX_SUBTYPE_NAME} karakter).")
    return " ".join(value.split())


def _clean_sort_order(value) -> int:
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 9999:
        raise APIError(400, "Urutan harus bilangan bulat 0–9999.")
    return value


@admin_blueprint.get("/admin/tagging-types/<int:code>/subtypes")
@admin_required
def list_tagging_subtypes(code: int):
    """Daftar sub tagging satu jenis tagging, dengan jumlah baris tagging yang memakainya."""
    with get_session() as session:
        tagging_type = _tagging_type_by_code(session, code)
        usage = dict(
            session.execute(
                select(
                    SubactivityTaggingSubtype.subtype_id,
                    func.count(SubactivityTaggingSubtype.tagging_id),
                ).group_by(SubactivityTaggingSubtype.subtype_id)
            ).all()
        )
        items = session.scalars(
            select(TaggingSubtype)
            .where(TaggingSubtype.tagging_type_id == tagging_type.id)
            .order_by(TaggingSubtype.sort_order, TaggingSubtype.name)
        ).all()
        return jsonify({"subtypes": [_subtype_json(item, usage.get(item.id, 0)) for item in items]})


@admin_blueprint.post("/admin/tagging-types/<int:code>/subtypes")
@admin_required
def create_tagging_subtype(code: int):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data sub tagging tidak valid.")
    name = _clean_name(body.get("name"))
    sort_order = _clean_sort_order(body.get("sort_order"))
    with get_session() as session:
        with session.begin():
            tagging_type = _tagging_type_by_code(session, code)
            duplicate = session.scalar(
                select(TaggingSubtype.id).where(
                    TaggingSubtype.tagging_type_id == tagging_type.id,
                    func.lower(TaggingSubtype.name) == name.lower(),
                )
            )
            if duplicate is not None:
                raise APIError(409, "Nama sub tagging sudah digunakan pada jenis tagging ini.")
            item = TaggingSubtype(
                tagging_type_id=tagging_type.id,
                year_id=tagging_type.year_id,
                name=name,
                sort_order=sort_order,
            )
            session.add(item)
            session.flush()
            result = _subtype_json(item)
    return jsonify({"created": True, **result}), 201


@admin_blueprint.patch("/admin/tagging-subtypes/<int:subtype_id>")
@admin_required
def update_tagging_subtype(subtype_id: int):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data sub tagging tidak valid.")
    with get_session() as session:
        with session.begin():
            item = session.get(TaggingSubtype, subtype_id)
            if item is None:
                raise APIError(404, "Sub tagging tidak ditemukan.")
            if "name" in body:
                name = _clean_name(body.get("name"))
                duplicate = session.scalar(
                    select(TaggingSubtype.id).where(
                        TaggingSubtype.tagging_type_id == item.tagging_type_id,
                        func.lower(TaggingSubtype.name) == name.lower(),
                        TaggingSubtype.id != item.id,
                    )
                )
                if duplicate is not None:
                    raise APIError(409, "Nama sub tagging sudah digunakan pada jenis tagging ini.")
                item.name = name
            if "sort_order" in body:
                item.sort_order = _clean_sort_order(body.get("sort_order"))
            result = _subtype_json(item)
    return jsonify({"updated": True, **result})


@admin_blueprint.delete("/admin/tagging-subtypes/<int:subtype_id>")
@admin_required
def delete_tagging_subtype(subtype_id: int):
    """Hapus sub tagging yang belum dipakai; yang sudah dipakai ditolak."""
    with get_session() as session:
        with session.begin():
            item = session.get(TaggingSubtype, subtype_id)
            if item is None:
                raise APIError(404, "Sub tagging tidak ditemukan.")
            used = session.scalar(
                select(func.count()).where(SubactivityTaggingSubtype.subtype_id == item.id)
            ) or 0
            if used:
                raise APIError(
                    409,
                    f"Sub tagging dipakai oleh {used} baris tagging. Lepaskan dari baris tersebut lebih dulu.",
                )
            session.delete(item)
    return jsonify({"deleted": True, "id": subtype_id})


@admin_blueprint.get("/admin/tagging-sub-kegiatan/template")
@admin_required
def download_tagging_template():
    """Template Excel impor tagging; ``isi=1`` memuat tagging yang sudah ada."""
    year_value = request.args.get("year", "")
    code_value = request.args.get("tagging_code", "")
    scope = request.args.get("scope", "both")
    if not year_value.isdecimal() or not code_value.isdecimal() or scope not in {
        "sub_kegiatan",
        "paket_kelompok",
        "rekening",
        "both",
    }:
        raise APIError(400, "Tahun dan jenis tagging wajib dipilih.")
    filled = request.args.get("isi") == "1"
    with get_session() as session:
        year_id = _year_id(session, int(year_value))
        tagging_type = session.scalar(
            select(TaggingType).where(
                TaggingType.code == int(code_value), TaggingType.year_id == year_id
            )
        )
        if year_id is None or tagging_type is None:
            raise APIError(404, "Jenis tagging tidak tersedia untuk tahun tersebut.")
        content = build_tagging_template(session, year_id, tagging_type, scope, filled)
    name = f"template-tagging-{tagging_type.code}-{year_value}{'-terisi' if filled else ''}.xlsx"
    return send_file(BytesIO(content), as_attachment=True, download_name=name, mimetype=XLSX_MIMETYPE)

"""Kelola jenis tagging indikator, indikator pembangunan, target, dan capaian."""

from decimal import Decimal, InvalidOperation

from flask import jsonify, request
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import selectinload

from ...models import (
    INDICATOR_LEVELS,
    INDICATOR_POLARITIES,
    INDICATOR_TAGGING_CATEGORIES,
    Department,
    DevelopmentIndicator,
    IndicatorAchievement,
    IndicatorTagging,
    IndicatorTaggingType,
    IndicatorTarget,
    Program,
    Unit,
    Year,
)
from ..admin_helpers import _valid_year
from ..common import APIError, admin_required, escape_like, get_session
from . import admin_blueprint

MAX_CODE_LENGTH = 50
MAX_NAME_LENGTH = 500
MAX_TEXT_LENGTH = 5000
MAX_VALUE_ROWS = 2000
VALUE_LIMIT = Decimal("1e16")


# ---------------------------------------------------------------------------
# Validasi umum
# ---------------------------------------------------------------------------


def _json_body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise APIError(400, "Data harus berupa objek JSON.")
    return body


def _required_text(body: dict, field: str, label: str, max_length: int) -> str:
    value = body.get(field)
    if not isinstance(value, str) or not value.strip():
        raise APIError(400, f"{label} wajib diisi.")
    value = value.strip()
    if len(value) > max_length:
        raise APIError(400, f"{label} maksimal {max_length} karakter.")
    return value


def _optional_text(body: dict, field: str, label: str, max_length: int = MAX_TEXT_LENGTH):
    value = body.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise APIError(400, f"{label} harus berupa teks.")
    value = value.strip()
    if len(value) > max_length:
        raise APIError(400, f"{label} maksimal {max_length} karakter.")
    return value or None


def _optional_int(body: dict, field: str, label: str):
    value = body.get(field)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise APIError(400, f"{label} tidak valid.")
    return value


def _year(value, label: str) -> int:
    if not _valid_year(value):
        raise APIError(400, f"{label} harus berupa tahun yang valid.")
    return value


def _number(value, label: str):
    """Terima angka atau teks angka (koma desimal boleh); kosong menjadi None."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise APIError(400, f"{label} harus berupa angka.")
    if isinstance(value, (int, float)):
        number = Decimal(str(value))
    elif isinstance(value, str):
        try:
            number = Decimal(value.strip().replace(",", "."))
        except InvalidOperation:
            raise APIError(400, f"{label} harus berupa angka.") from None
    else:
        raise APIError(400, f"{label} harus berupa angka.")
    if not number.is_finite() or abs(number) >= VALUE_LIMIT:
        raise APIError(400, f"{label} di luar batas.")
    return number.quantize(Decimal("0.0001"))


def _number_json(value):
    if value is None:
        return None
    number = Decimal(value)
    return int(number) if number == number.to_integral_value() else float(number)


def _department_exists(database_session, code: str) -> bool:
    return bool(database_session.scalar(select(exists().where(Department.code == code))))


def _program_exists(database_session, code: str) -> bool:
    return bool(database_session.scalar(select(exists().where(Program.code == code))))


# ---------------------------------------------------------------------------
# Jenis tagging indikator
# ---------------------------------------------------------------------------


def _tagging_type_json(item: IndicatorTaggingType, indicator_count: int | None = None) -> dict:
    data = {
        "id": item.id,
        "code": item.code,
        "name": item.name,
        "category": item.category,
        "year_start": item.year_start,
        "year_end": item.year_end,
        "department_code": item.department_code,
        "reference_tagging_type_id": item.reference_tagging_type_id,
        "description": item.description,
    }
    if indicator_count is not None:
        data["indicator_count"] = indicator_count
    return data


def _tagging_type_fields(database_session, body: dict, current_id: int | None = None) -> dict:
    """Validasi isian jenis tagging sesuai aturan dokumen perencanaan."""
    category = body.get("category")
    if category == "renja":
        raise APIError(
            400,
            "Renja tidak dibuat sebagai jenis tagging; datanya diambil dari "
            "target/capaian kinerja yang sudah diimpor.",
        )
    if category not in INDICATOR_TAGGING_CATEGORIES:
        raise APIError(
            400, "Kategori harus salah satu dari: " + ", ".join(INDICATOR_TAGGING_CATEGORIES) + "."
        )
    year_start = _year(body.get("year_start"), "Tahun awal")
    year_end = _year(body.get("year_end"), "Tahun akhir")
    if year_start > year_end:
        raise APIError(400, "Tahun awal tidak boleh melebihi tahun akhir.")
    if category == "rkpd" and year_start != year_end:
        raise APIError(400, "RKPD berlaku satu tahun; tahun awal dan akhir harus sama.")

    department_code = _optional_text(body, "department_code", "Kode perangkat daerah", 100)
    if category == "renstra" and not department_code:
        raise APIError(400, "Renstra wajib memilih perangkat daerah.")
    if department_code and not _department_exists(database_session, department_code):
        raise APIError(400, "Kode perangkat daerah tidak ditemukan pada data master.")

    reference_id = _optional_int(body, "reference_tagging_type_id", "Dokumen acuan")
    if reference_id is not None:
        if reference_id == current_id:
            raise APIError(400, "Dokumen acuan tidak boleh dirinya sendiri.")
        reference = database_session.get(IndicatorTaggingType, reference_id)
        if reference is None:
            raise APIError(400, "Dokumen acuan tidak ditemukan.")
        if reference.year_start > year_start or reference.year_end < year_end:
            raise APIError(
                400,
                f"Dokumen acuan {reference.code} ({reference.year_start}–"
                f"{reference.year_end}) tidak mencakup seluruh tahun berlaku.",
            )
        # Cegah rantai acuan melingkar (A → B → A).
        seen = {current_id} if current_id is not None else set()
        cursor = reference
        while cursor is not None:
            if cursor.id in seen:
                raise APIError(400, "Rantai dokumen acuan tidak boleh melingkar.")
            seen.add(cursor.id)
            cursor = cursor.reference

    return {
        "code": _required_text(body, "code", "Kode", MAX_CODE_LENGTH),
        "name": _required_text(body, "name", "Nama", MAX_NAME_LENGTH),
        "category": category,
        "year_start": year_start,
        "year_end": year_end,
        "department_code": department_code,
        "reference_tagging_type_id": reference_id,
        "description": _optional_text(body, "description", "Keterangan"),
    }


def _ensure_unique_code(database_session, model, code: str, current_id: int | None = None):
    query = select(model.id).where(func.lower(model.code) == code.lower())
    if current_id is not None:
        query = query.where(model.id != current_id)
    if database_session.scalar(query) is not None:
        raise APIError(409, f"Kode {code} sudah dipakai.")


@admin_blueprint.get("/admin/indicator-tagging-types")
@admin_required
def list_indicator_tagging_types():
    """Daftar jenis tagging indikator beserta jumlah indikatornya."""
    with get_session() as database_session:
        counts = dict(
            database_session.execute(
                select(IndicatorTagging.tagging_type_id, func.count())
                .group_by(IndicatorTagging.tagging_type_id)
            ).all()
        )
        items = database_session.scalars(
            select(IndicatorTaggingType).order_by(
                IndicatorTaggingType.year_start.desc(), IndicatorTaggingType.code
            )
        ).all()
        return jsonify(
            {
                "items": [_tagging_type_json(item, counts.get(item.id, 0)) for item in items],
                "categories": list(INDICATOR_TAGGING_CATEGORIES),
            }
        )


@admin_blueprint.post("/admin/indicator-tagging-types")
@admin_required
def create_indicator_tagging_type():
    """Tambah jenis tagging indikator (RPJPD/RPJMD/RKPD/Renstra/tematik)."""
    body = _json_body()
    with get_session() as database_session:
        with database_session.begin():
            fields = _tagging_type_fields(database_session, body)
            _ensure_unique_code(database_session, IndicatorTaggingType, fields["code"])
            item = IndicatorTaggingType(**fields)
            database_session.add(item)
            database_session.flush()
            result = _tagging_type_json(item, 0)
    return jsonify(result), 201


@admin_blueprint.put("/admin/indicator-tagging-types/<int:item_id>")
@admin_required
def update_indicator_tagging_type(item_id: int):
    """Ubah jenis tagging; rentang tahun tidak boleh membuang target atau acuan."""
    body = _json_body()
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(IndicatorTaggingType, item_id)
            if item is None:
                raise APIError(404, "Jenis tagging indikator tidak ditemukan.")
            fields = _tagging_type_fields(database_session, body, current_id=item.id)
            _ensure_unique_code(
                database_session, IndicatorTaggingType, fields["code"], current_id=item.id
            )
            outside = database_session.scalar(
                select(func.count())
                .select_from(IndicatorTarget)
                .where(
                    IndicatorTarget.tagging_type_id == item.id,
                    or_(
                        IndicatorTarget.year < fields["year_start"],
                        IndicatorTarget.year > fields["year_end"],
                    ),
                )
            )
            if outside:
                raise APIError(
                    409,
                    f"Ada {outside} target di luar rentang tahun baru; hapus dulu targetnya.",
                )
            dependent = database_session.scalars(
                select(IndicatorTaggingType).where(
                    IndicatorTaggingType.reference_tagging_type_id == item.id,
                    or_(
                        IndicatorTaggingType.year_start < fields["year_start"],
                        IndicatorTaggingType.year_end > fields["year_end"],
                    ),
                )
            ).first()
            if dependent is not None:
                raise APIError(
                    409,
                    f"Rentang tahun baru tidak lagi mencakup {dependent.code} "
                    "yang memakai dokumen ini sebagai acuan.",
                )
            for key, value in fields.items():
                setattr(item, key, value)
            database_session.flush()
            result = _tagging_type_json(item)
    return jsonify({"updated": True, "item": result})


@admin_blueprint.delete("/admin/indicator-tagging-types/<int:item_id>")
@admin_required
def delete_indicator_tagging_type(item_id: int):
    """Hapus jenis tagging yang belum dipakai indikator mana pun."""
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(IndicatorTaggingType, item_id)
            if item is None:
                raise APIError(404, "Jenis tagging indikator tidak ditemukan.")
            used = database_session.scalar(
                select(func.count())
                .select_from(IndicatorTagging)
                .where(IndicatorTagging.tagging_type_id == item.id)
            )
            if used:
                raise APIError(
                    409,
                    f"Jenis tagging masih dipakai {used} indikator; lepaskan indikatornya dulu.",
                )
            database_session.delete(item)
    return jsonify({"deleted": True, "id": item_id})


# ---------------------------------------------------------------------------
# Indikator pembangunan
# ---------------------------------------------------------------------------


def _indicator_json(item: DevelopmentIndicator, detail: bool = False) -> dict:
    data = {
        "id": item.id,
        "code": item.code,
        "name": item.name,
        "unit_id": item.unit_id,
        "unit": item.unit.name if item.unit else None,
        "level": item.level,
        "department_code": item.department_code,
        "program_code": item.program_code,
        "polarity": item.polarity,
        "definition": item.definition,
        "data_source": item.data_source,
        "taggings": [
            {
                "tagging_type_id": tagging.tagging_type_id,
                "tagging_code": tagging.tagging_type.code,
                "group_label": tagging.group_label,
                "sort_order": tagging.sort_order,
            }
            for tagging in sorted(item.taggings, key=lambda row: row.tagging_type.code)
        ],
    }
    if detail:
        data["targets"] = [
            {
                "tagging_type_id": target.tagging_type_id,
                "year": target.year,
                "value": _number_json(target.value),
                "text_value": target.text_value,
            }
            for target in sorted(item.targets, key=lambda row: (row.tagging_type_id, row.year))
        ]
        data["achievements"] = [
            {
                "year": achievement.year,
                "value": _number_json(achievement.value),
                "text_value": achievement.text_value,
                "note": achievement.note,
            }
            for achievement in sorted(item.achievements, key=lambda row: row.year)
        ]
    return data


def _indicator_fields(database_session, body: dict) -> dict:
    level = body.get("level")
    if level not in INDICATOR_LEVELS:
        raise APIError(400, "Level harus salah satu dari: " + ", ".join(INDICATOR_LEVELS) + ".")
    polarity = body.get("polarity", "positif")
    if polarity not in INDICATOR_POLARITIES:
        raise APIError(400, "Polaritas harus positif, negatif, atau netral.")
    unit_id = _optional_int(body, "unit_id", "Satuan")
    if unit_id is None or database_session.get(Unit, unit_id) is None:
        raise APIError(400, "Satuan wajib dipilih dari katalog satuan.")

    department_code = _optional_text(body, "department_code", "Kode perangkat daerah", 100)
    program_code = _optional_text(body, "program_code", "Kode program", 100)
    if level == "perangkat_daerah" and not department_code:
        raise APIError(400, "Indikator perangkat daerah wajib memilih perangkat daerah.")
    if level == "program" and not program_code:
        raise APIError(400, "Indikator program wajib memilih program.")
    if department_code and not _department_exists(database_session, department_code):
        raise APIError(400, "Kode perangkat daerah tidak ditemukan pada data master.")
    if program_code and not _program_exists(database_session, program_code):
        raise APIError(400, "Kode program tidak ditemukan pada data master.")

    return {
        "code": _required_text(body, "code", "Kode", MAX_CODE_LENGTH),
        "name": _required_text(body, "name", "Nama indikator", MAX_NAME_LENGTH),
        "unit_id": unit_id,
        "level": level,
        "department_code": department_code,
        "program_code": program_code,
        "polarity": polarity,
        "definition": _optional_text(body, "definition", "Definisi operasional"),
        "data_source": _optional_text(body, "data_source", "Sumber data", MAX_NAME_LENGTH),
    }


def _tagging_rows(database_session, body: dict):
    """Validasi daftar tagging; None berarti tidak diubah."""
    if "taggings" not in body:
        return None
    rows = body.get("taggings")
    if not isinstance(rows, list):
        raise APIError(400, "Tagging harus berupa daftar.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise APIError(400, "Setiap tagging harus berupa objek.")
        tagging_type_id = _optional_int(row, "tagging_type_id", "Jenis tagging")
        if tagging_type_id is None:
            raise APIError(400, "Jenis tagging wajib dipilih.")
        if tagging_type_id in result:
            raise APIError(400, "Jenis tagging tidak boleh dobel.")
        if database_session.get(IndicatorTaggingType, tagging_type_id) is None:
            raise APIError(400, f"Jenis tagging {tagging_type_id} tidak ditemukan.")
        sort_order = row.get("sort_order", 0)
        if not isinstance(sort_order, int) or isinstance(sort_order, bool):
            raise APIError(400, "Urutan harus berupa bilangan bulat.")
        result[tagging_type_id] = {
            "group_label": _optional_text(row, "group_label", "Label kelompok", MAX_NAME_LENGTH),
            "sort_order": sort_order,
        }
    return result


def _apply_taggings(database_session, item: DevelopmentIndicator, rows: dict) -> None:
    """Samakan tagging indikator; target dokumen yang dilepas ikut dihapus."""
    existing = {tagging.tagging_type_id: tagging for tagging in item.taggings}
    for tagging_type_id, tagging in existing.items():
        if tagging_type_id not in rows:
            item.taggings.remove(tagging)
    removed = set(existing) - set(rows)
    if removed:
        item.targets[:] = [
            target for target in item.targets if target.tagging_type_id not in removed
        ]
    for tagging_type_id, values in rows.items():
        tagging = existing.get(tagging_type_id)
        if tagging is None:
            item.taggings.append(
                IndicatorTagging(
                    tagging_type=database_session.get(IndicatorTaggingType, tagging_type_id),
                    **values,
                )
            )
        else:
            tagging.group_label = values["group_label"]
            tagging.sort_order = values["sort_order"]


def _load_indicator(database_session, item_id: int) -> DevelopmentIndicator:
    item = database_session.scalar(
        select(DevelopmentIndicator)
        .where(DevelopmentIndicator.id == item_id)
        .options(
            selectinload(DevelopmentIndicator.unit),
            selectinload(DevelopmentIndicator.taggings).selectinload(
                IndicatorTagging.tagging_type
            ),
            selectinload(DevelopmentIndicator.targets),
            selectinload(DevelopmentIndicator.achievements),
        )
    )
    if item is None:
        raise APIError(404, "Indikator tidak ditemukan.")
    return item


def _latest_master_names(database_session, model) -> list[dict]:
    """Kode master unik lintas tahun, memakai nama dari tahun terbaru."""
    rows = database_session.execute(
        select(model.code, model.name)
        .join(Year, Year.id == model.year_id)
        .order_by(model.code, Year.name.desc())
    ).all()
    result = {}
    for code, name in rows:
        result.setdefault(code, name)
    return [{"code": code, "name": name} for code, name in result.items()]


@admin_blueprint.get("/admin/development-indicators/options")
@admin_required
def development_indicator_options():
    """Pilihan form indikator: satuan, perangkat daerah, program, dan jenis tagging."""
    with get_session() as database_session:
        units = database_session.execute(
            select(Unit.id, Unit.name).order_by(func.lower(Unit.name), Unit.id)
        ).all()
        tagging_types = database_session.scalars(
            select(IndicatorTaggingType).order_by(
                IndicatorTaggingType.year_start.desc(), IndicatorTaggingType.code
            )
        ).all()
        return jsonify(
            {
                "units": [{"id": unit_id, "name": name} for unit_id, name in units],
                "departments": _latest_master_names(database_session, Department),
                "programs": _latest_master_names(database_session, Program),
                "tagging_types": [_tagging_type_json(item) for item in tagging_types],
                "categories": list(INDICATOR_TAGGING_CATEGORIES),
                "levels": list(INDICATOR_LEVELS),
                "polarities": list(INDICATOR_POLARITIES),
            }
        )


@admin_blueprint.get("/admin/development-indicators")
@admin_required
def list_development_indicators():
    """Daftar indikator dengan filter tagging, level, perangkat daerah, dan kata kunci."""
    tagging_type_id = request.args.get("tagging_type_id", type=int)
    level = request.args.get("level", "").strip()
    department_code = request.args.get("department_code", "").strip()
    search = request.args.get("q", "").strip()
    detail = request.args.get("detail") == "1"
    limit = min(max(request.args.get("limit", 100, type=int) or 100, 1), 500)
    offset = max(request.args.get("offset", 0, type=int) or 0, 0)

    query = select(DevelopmentIndicator)
    if tagging_type_id:
        query = query.where(
            DevelopmentIndicator.taggings.any(IndicatorTagging.tagging_type_id == tagging_type_id)
        )
    if level:
        if level not in INDICATOR_LEVELS:
            raise APIError(400, "Level tidak valid.")
        query = query.where(DevelopmentIndicator.level == level)
    if department_code:
        query = query.where(DevelopmentIndicator.department_code == department_code)
    if search:
        pattern = f"%{escape_like(search)}%"
        query = query.where(
            or_(
                DevelopmentIndicator.code.ilike(pattern, escape="\\"),
                DevelopmentIndicator.name.ilike(pattern, escape="\\"),
            )
        )

    options = [
        selectinload(DevelopmentIndicator.unit),
        selectinload(DevelopmentIndicator.taggings).selectinload(IndicatorTagging.tagging_type),
    ]
    if detail:
        options += [
            selectinload(DevelopmentIndicator.targets),
            selectinload(DevelopmentIndicator.achievements),
        ]

    with get_session() as database_session:
        total = database_session.scalar(select(func.count()).select_from(query.subquery()))
        items = database_session.scalars(
            query.options(*options)
            .order_by(DevelopmentIndicator.code)
            .limit(limit)
            .offset(offset)
        ).all()
        return jsonify(
            {
                "items": [_indicator_json(item, detail=detail) for item in items],
                "total": total,
                "limit": limit,
                "offset": offset,
                "levels": list(INDICATOR_LEVELS),
                "polarities": list(INDICATOR_POLARITIES),
            }
        )


@admin_blueprint.get("/admin/development-indicators/<int:item_id>")
@admin_required
def get_development_indicator(item_id: int):
    """Detail indikator beserta target dan capaiannya."""
    with get_session() as database_session:
        return jsonify(_indicator_json(_load_indicator(database_session, item_id), detail=True))


@admin_blueprint.post("/admin/development-indicators")
@admin_required
def create_development_indicator():
    """Tambah indikator pembangunan beserta tagging-nya."""
    body = _json_body()
    with get_session() as database_session:
        with database_session.begin():
            fields = _indicator_fields(database_session, body)
            _ensure_unique_code(database_session, DevelopmentIndicator, fields["code"])
            rows = _tagging_rows(database_session, body) or {}
            item = DevelopmentIndicator(**fields)
            database_session.add(item)
            _apply_taggings(database_session, item, rows)
            database_session.flush()
            result = _indicator_json(_load_indicator(database_session, item.id), detail=True)
    return jsonify(result), 201


@admin_blueprint.put("/admin/development-indicators/<int:item_id>")
@admin_required
def update_development_indicator(item_id: int):
    """Ubah indikator; daftar tagging diganti bila dikirim."""
    body = _json_body()
    with get_session() as database_session:
        with database_session.begin():
            item = _load_indicator(database_session, item_id)
            fields = _indicator_fields(database_session, body)
            _ensure_unique_code(
                database_session, DevelopmentIndicator, fields["code"], current_id=item.id
            )
            rows = _tagging_rows(database_session, body)
            for key, value in fields.items():
                setattr(item, key, value)
            if rows is not None:
                _apply_taggings(database_session, item, rows)
            database_session.flush()
            database_session.expire_all()
            result = _indicator_json(_load_indicator(database_session, item.id), detail=True)
    return jsonify({"updated": True, "item": result})


@admin_blueprint.delete("/admin/development-indicators/<int:item_id>")
@admin_required
def delete_development_indicator(item_id: int):
    """Hapus indikator beserta tagging, target, dan capaiannya."""
    with get_session() as database_session:
        with database_session.begin():
            item = database_session.get(DevelopmentIndicator, item_id)
            if item is None:
                raise APIError(404, "Indikator tidak ditemukan.")
            database_session.delete(item)
    return jsonify({"deleted": True, "id": item_id})


@admin_blueprint.put("/admin/development-indicators/<int:item_id>/values")
@admin_required
def update_development_indicator_values(item_id: int):
    """Simpan target per dokumen per tahun dan capaian per tahun.

    Baris yang angka dan teksnya kosong menghapus nilai yang tersimpan.
    """
    body = _json_body()
    targets = body.get("targets", [])
    achievements = body.get("achievements", [])
    if not isinstance(targets, list) or not isinstance(achievements, list):
        raise APIError(400, "Target dan capaian harus berupa daftar.")
    if len(targets) + len(achievements) > MAX_VALUE_ROWS:
        raise APIError(400, f"Maksimal {MAX_VALUE_ROWS} baris nilai per simpan.")

    with get_session() as database_session:
        with database_session.begin():
            item = _load_indicator(database_session, item_id)
            tagged = {tagging.tagging_type_id: tagging.tagging_type for tagging in item.taggings}

            target_rows = {}
            for row in targets:
                if not isinstance(row, dict):
                    raise APIError(400, "Setiap target harus berupa objek.")
                tagging_type_id = _optional_int(row, "tagging_type_id", "Jenis tagging")
                tagging_type = tagged.get(tagging_type_id)
                if tagging_type is None:
                    raise APIError(400, "Target hanya untuk dokumen yang di-tagging pada indikator ini.")
                year = _year(row.get("year"), "Tahun target")
                if not tagging_type.year_start <= year <= tagging_type.year_end:
                    raise APIError(
                        400,
                        f"Tahun {year} di luar masa berlaku {tagging_type.code} "
                        f"({tagging_type.year_start}–{tagging_type.year_end}).",
                    )
                key = (tagging_type_id, year)
                if key in target_rows:
                    raise APIError(400, f"Target {tagging_type.code} tahun {year} dobel.")
                target_rows[key] = (
                    _number(row.get("value"), "Nilai target"),
                    _optional_text(row, "text_value", "Target (teks)", MAX_NAME_LENGTH),
                )

            achievement_rows = {}
            for row in achievements:
                if not isinstance(row, dict):
                    raise APIError(400, "Setiap capaian harus berupa objek.")
                year = _year(row.get("year"), "Tahun capaian")
                if year in achievement_rows:
                    raise APIError(400, f"Capaian tahun {year} dobel.")
                achievement_rows[year] = (
                    _number(row.get("value"), "Nilai capaian"),
                    _optional_text(row, "text_value", "Capaian (teks)", MAX_NAME_LENGTH),
                    _optional_text(row, "note", "Catatan"),
                )

            existing_targets = {(row.tagging_type_id, row.year): row for row in item.targets}
            for key, (value, text_value) in target_rows.items():
                current = existing_targets.get(key)
                if value is None and text_value is None:
                    if current is not None:
                        item.targets.remove(current)
                elif current is None:
                    item.targets.append(
                        IndicatorTarget(
                            tagging_type_id=key[0], year=key[1], value=value, text_value=text_value
                        )
                    )
                else:
                    current.value = value
                    current.text_value = text_value

            existing_achievements = {row.year: row for row in item.achievements}
            for year, (value, text_value, note) in achievement_rows.items():
                current = existing_achievements.get(year)
                if value is None and text_value is None:
                    if current is not None:
                        item.achievements.remove(current)
                elif current is None:
                    item.achievements.append(
                        IndicatorAchievement(
                            year=year, value=value, text_value=text_value, note=note
                        )
                    )
                else:
                    current.value = value
                    current.text_value = text_value
                    current.note = note

            database_session.flush()
            database_session.expire_all()
            result = _indicator_json(_load_indicator(database_session, item.id), detail=True)
    return jsonify({"updated": True, "item": result})

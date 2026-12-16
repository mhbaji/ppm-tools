"""Supporting upload, validation, and serialization helpers used by admin routes."""

from datetime import datetime
import mimetypes
from pathlib import Path
from typing import Any
from uuid import uuid4

from flask import current_app
from sqlalchemy import and_, event, false, func, or_, select

from ..models import (
    BudgetDetail,
    AdminUpload,
    PerformanceResult,
    DatasetInfo,
    AffairField,
    Indicator,
    Activity,
    TaggingType,
    JobLevel,
    PackageGroup,
    Period,
    Program,
    RealizationUpload,
    Account,
    Unit,
    Department,
    FundingSource,
    Stage,
    Subactivity,
    OrganizationalUnit,
    SubactivityTagging,
    PerformanceTarget,
    Year,
    Affair,
    DirectoryLink,
)
from .common import (
    APIError,
    escape_like,
)

ADMIN_UPLOAD_KINDS = {"sub_kegiatan", "tagging_sub_kegiatan", "indikator_pembangunan"}

def _year_id(database_session, year: int) -> int | None:
    """Look up the database identifier for a calendar year."""
    return database_session.scalar(select(Year.id).where(Year.name == year))

def _valid_year(value) -> bool:
    """Reject booleans and years outside the supported range."""
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1900 <= value <= 2200
    )

def _save_admin_upload(database_session, upload, file_bytes: bytes, kind: str):
    """Persist an uploaded workbook and clean it up if its transaction rolls back."""
    original_filename = upload.filename or "unggah.xlsx"
    stored_filename = f"{uuid4().hex}{Path(original_filename).suffix.lower()}"
    url = f"/api/admin/uploads/{kind}/{stored_filename}"
    upload_directory = Path(current_app.config["ADMIN_UPLOAD_DIR"])
    stored_path = upload_directory / stored_filename
    try:
        upload_directory.mkdir(parents=True, exist_ok=True)
        stored_path.write_bytes(file_bytes)
    except OSError as error:
        try:
            stored_path.unlink(missing_ok=True)
        except OSError as cleanup_error:
            raise APIError(
                500,
                "File impor gagal disimpan dan file sementara gagal dibersihkan.",
            ) from cleanup_error
        raise APIError(500, "File impor tidak dapat disimpan ke storage.") from error

    def remove_file_after_rollback(session) -> None:
        """Remove the stored workbook when its metadata transaction fails."""
        stored_path.unlink(missing_ok=True)

    event.listen(
        database_session,
        "after_rollback",
        remove_file_after_rollback,
        once=True,
    )
    metadata = AdminUpload(
        kind=kind,
        original_filename=original_filename,
        file_type=(
            mimetypes.guess_type(original_filename)[0]
            or upload.mimetype
            or "application/octet-stream"
        ),
        file_size=len(file_bytes),
        url=url,
        uploaded_at=datetime.now(),
    )
    database_session.add(metadata)
    database_session.flush()
    return metadata

def _admin_upload_json(item: AdminUpload) -> dict[str, Any]:
    """Serialize upload metadata for the admin API response."""
    return {
        "id": item.id,
        "filename": item.original_filename,
        "file_type": item.file_type,
        "file_size": item.file_size,
        "uploaded_at": item.uploaded_at.isoformat(sep=" "),
        "url": item.url,
        "download_url": item.url,
    }

def _latest_budget_stage_id(session, year_id: int):
    """Return the stage of the newest budget row in a year, or None."""
    newest_id = (
        select(func.max(BudgetDetail.id))
        .where(BudgetDetail.year_id == year_id)
        .scalar_subquery()
    )
    return session.scalar(
        select(BudgetDetail.stage_id).where(BudgetDetail.id == newest_id)
    )

def _realization_statement(session, year_id: int, period_id: int, search: str):
    """Build the filtered query used to retrieve realization records."""
    work_code = func.coalesce(
        Program.code,
        Activity.code,
        Subactivity.code,
        OrganizationalUnit.code,
    )
    work_name = func.coalesce(
        Program.name,
        Activity.name,
        Subactivity.name,
        OrganizationalUnit.name,
    )
    normalized_level = func.lower(func.replace(JobLevel.name, "_", " "))
    # Tahapan terakhir dicari sekali per request (dulu subquery yang ikut
    # dievaluasi di setiap agregat dan setiap query count/summary).
    latest_stage_id = _latest_budget_stage_id(session, year_id)
    stage_condition = (
        BudgetDetail.stage_id == latest_stage_id
        if latest_stage_id is not None
        else false()
    )
    # Pagu tahapan terakhir dihitung sekali per kunci (GROUP BY) lalu di-join
    # sesuai tingkat pekerjaan; dulu correlated subquery yang jalan per baris.
    def budget_totals(*keys):
        return (
            select(*keys, func.sum(BudgetDetail.budget).label("total"))
            .where(
                BudgetDetail.year_id == year_id,
                stage_condition,
            )
            .group_by(*keys)
            .subquery()
        )

    unit_budget = budget_totals(BudgetDetail.organizational_unit_id)
    program_budget = budget_totals(
        BudgetDetail.organizational_unit_id, BudgetDetail.program_id
    )
    activity_budget = budget_totals(
        BudgetDetail.organizational_unit_id, BudgetDetail.activity_id
    )
    subactivity_budget = budget_totals(
        BudgetDetail.organizational_unit_id, BudgetDetail.subactivity_id
    )
    # Kondisi join saling eksklusif per tingkat, jadi paling banyak satu terisi.
    budget = func.coalesce(
        unit_budget.c.total,
        program_budget.c.total,
        activity_budget.c.total,
        subactivity_budget.c.total,
    ).label("budget")
    statement = (
        select(
            PerformanceTarget.id,
            OrganizationalUnit.code,
            OrganizationalUnit.name,
            JobLevel.name.label("level"),
            work_code,
            work_name,
            Indicator.name,
            Unit.name,
            PerformanceTarget.target,
            PerformanceResult.achievement.label("achievement"),
            PerformanceResult.achievement_percentage.label("achievement_percentage"),
            budget,
            PerformanceResult.realized_budget.label("realization"),
            PerformanceResult.target_period.label("target_period"),
            PerformanceResult.reported_budget.label("reported_budget"),
            PerformanceResult.note.label("note"),
            PerformanceResult.evidence_url.label("evidence_url"),
            PerformanceTarget.organizational_unit_id.label("unit_id"),
            PerformanceTarget.job_id.label("job_id"),
        )
        .join(OrganizationalUnit, OrganizationalUnit.id == PerformanceTarget.organizational_unit_id)
        .join(JobLevel, JobLevel.id == PerformanceTarget.job_level_id)
        .outerjoin(
            Program,
            and_(
                normalized_level == "program",
                Program.id == PerformanceTarget.job_id,
            ),
        )
        .outerjoin(
            Activity,
            and_(
                normalized_level == "kegiatan",
                Activity.id == PerformanceTarget.job_id,
            ),
        )
        .outerjoin(
            Subactivity,
            and_(
                normalized_level == "sub kegiatan",
                Subactivity.id == PerformanceTarget.job_id,
            ),
        )
        .outerjoin(Indicator, Indicator.id == PerformanceTarget.indicator_id)
        .outerjoin(Unit, Unit.id == PerformanceTarget.unit_id)
        .outerjoin(
            unit_budget,
            and_(
                normalized_level.in_(["sub unit", "subunit"]),
                unit_budget.c.organizational_unit_id
                == PerformanceTarget.organizational_unit_id,
            ),
        )
        .outerjoin(
            program_budget,
            and_(
                normalized_level == "program",
                program_budget.c.organizational_unit_id
                == PerformanceTarget.organizational_unit_id,
                program_budget.c.program_id == PerformanceTarget.job_id,
            ),
        )
        .outerjoin(
            activity_budget,
            and_(
                normalized_level == "kegiatan",
                activity_budget.c.organizational_unit_id
                == PerformanceTarget.organizational_unit_id,
                activity_budget.c.activity_id == PerformanceTarget.job_id,
            ),
        )
        .outerjoin(
            subactivity_budget,
            and_(
                normalized_level == "sub kegiatan",
                subactivity_budget.c.organizational_unit_id
                == PerformanceTarget.organizational_unit_id,
                subactivity_budget.c.subactivity_id == PerformanceTarget.job_id,
            ),
        )
        .outerjoin(
            PerformanceResult,
            and_(
                PerformanceResult.performance_target_id == PerformanceTarget.id,
                PerformanceResult.period_id == period_id,
            ),
        )
        .where(PerformanceTarget.year_id == year_id)
    )
    if search:
        pattern = f"%{escape_like(search)}%"
        statement = statement.where(
            or_(
                OrganizationalUnit.code.ilike(pattern, escape="\\"),
                OrganizationalUnit.name.ilike(pattern, escape="\\"),
                work_code.ilike(pattern, escape="\\"),
                work_name.ilike(pattern, escape="\\"),
                JobLevel.name.ilike(pattern, escape="\\"),
                Indicator.name.ilike(pattern, escape="\\"),
                Unit.name.ilike(pattern, escape="\\"),
            )
        )
    return statement.order_by(
        OrganizationalUnit.name,
        work_code,
        Indicator.name,
        Unit.name,
        PerformanceTarget.id,
    )

def _percentage(part, whole):
    """Persentase aman-nol; None bila salah satu belum ada atau pembagi nol."""
    if part is None or not whole:
        return None
    return round(float(part) / float(whole) * 100, 2)


def _rekap_realization(session, year_id: int, rows) -> dict:
    """Realisasi anggaran e-Rekap (budget_details.realization, tahapan terakhir).

    Dipakai sebagai cadangan bila laporan e-Monev belum mengisi realisasi anggaran.
    Kunci hasil: (tingkat, unit_id, job_id) -> jumlah.
    """
    stage_id = _latest_budget_stage_id(session, year_id)
    if stage_id is None:
        return {}
    wanted = {"program": {}, "kegiatan": {}, "sub kegiatan": {}, "sub unit": set()}
    for row in rows:
        level = str(row[3] or "").lower().replace("_", " ")
        if level == "subunit":
            level = "sub unit"
        if level == "sub unit":
            wanted["sub unit"].add(row[17])
        elif level in wanted:
            wanted[level].setdefault(row[17], set()).add(row[18])
    result = {}
    columns = {
        "program": BudgetDetail.program_id,
        "kegiatan": BudgetDetail.activity_id,
        "sub kegiatan": BudgetDetail.subactivity_id,
    }
    base = [BudgetDetail.year_id == year_id, BudgetDetail.stage_id == stage_id]
    if wanted["sub unit"]:
        for unit_id, total, count in session.execute(
            select(
                BudgetDetail.organizational_unit_id,
                func.sum(BudgetDetail.realization),
                func.count(BudgetDetail.realization),
            )
            .where(*base, BudgetDetail.organizational_unit_id.in_(wanted["sub unit"]))
            .group_by(BudgetDetail.organizational_unit_id)
        ):
            if count:
                result[("sub unit", unit_id, None)] = float(total or 0)
    for level, column in columns.items():
        by_unit = wanted[level]
        if not by_unit:
            continue
        job_ids = {job for jobs in by_unit.values() for job in jobs}
        for unit_id, job_id, total, count in session.execute(
            select(
                BudgetDetail.organizational_unit_id,
                column,
                func.sum(BudgetDetail.realization),
                func.count(BudgetDetail.realization),
            )
            .where(*base, column.in_(job_ids))
            .group_by(BudgetDetail.organizational_unit_id, column)
        ):
            if count:
                result[(level, unit_id, job_id)] = float(total or 0)
    return result


def _fill_from_children(parent: dict, children: list[dict]) -> None:
    """Baris ringkasan tanpa realisasi e-Rekap: jumlahkan realisasi anak (e-Monev)."""
    if not parent.get("synthetic") or parent["realization"] is not None:
        return
    values = [c["realization"] for c in children if c.get("realization") is not None]
    if values:
        parent["realization"] = sum(values)
        parent["realization_source"] = "anak"
        parent["realization_percentage"] = _percentage(parent["realization"], parent["budget"])


def _realization_tree(session, year_id: int, rows, extended: bool = False) -> list[dict]:
    """Susun baris realisasi menjadi pohon Program > Kegiatan > Sub Kegiatan per Sub Unit.

    Induk dibaca dari kolom induk hierarki (migrasi v11). Program/Kegiatan yang
    tidak punya target sendiri dibuatkan baris ringkasan (tanpa indikator) dengan
    anggaran dan realisasi e-Rekap dijumlah dari anaknya. ``depth``: 0 program,
    1 kegiatan, 2 sub kegiatan.
    """
    rekap = _rekap_realization(session, year_id, rows)
    items = _serialize_realization_rows(rows, extended=extended, rekap=rekap)

    def level_of(row):
        value = str(row[3] or "").lower().replace("_", " ")
        return "sub unit" if value == "subunit" else value

    sub_ids = {r[18] for r in rows if level_of(r) == "sub kegiatan"}
    act_ids = {r[18] for r in rows if level_of(r) == "kegiatan"}
    prog_ids = {r[18] for r in rows if level_of(r) == "program"}
    sub_parent = (
        dict(session.execute(select(Subactivity.id, Subactivity.activity_id).where(Subactivity.id.in_(sub_ids))).all())
        if sub_ids else {}
    )
    act_ids |= {a for a in sub_parent.values() if a}
    act_info = {
        aid: (code, name, parent)
        for aid, code, name, parent in session.execute(
            select(Activity.id, Activity.code, Activity.name, Activity.program_id).where(Activity.id.in_(act_ids))
        ).all()
    } if act_ids else {}
    prog_ids |= {v[2] for v in act_info.values() if v[2]}
    prog_info = {
        pid: (code, name)
        for pid, code, name in session.execute(
            select(Program.id, Program.code, Program.name).where(Program.id.in_(prog_ids))
        ).all()
    } if prog_ids else {}

    unit_ids = {r[17] for r in rows}
    totals = {"program": {}, "activity": {}}
    stage_id = _latest_budget_stage_id(session, year_id)
    if unit_ids and stage_id is not None:
        for unit_id, program_id, activity_id, budget, realization, count in session.execute(
            select(
                BudgetDetail.organizational_unit_id,
                BudgetDetail.program_id,
                BudgetDetail.activity_id,
                func.sum(BudgetDetail.budget),
                func.sum(BudgetDetail.realization),
                func.count(BudgetDetail.realization),
            )
            .where(
                BudgetDetail.year_id == year_id,
                BudgetDetail.stage_id == stage_id,
                BudgetDetail.organizational_unit_id.in_(unit_ids),
            )
            .group_by(
                BudgetDetail.organizational_unit_id,
                BudgetDetail.program_id,
                BudgetDetail.activity_id,
            )
        ).all():
            for bucket, key in (("program", (unit_id, program_id)), ("activity", (unit_id, activity_id))):
                entry = totals[bucket].setdefault(key, [0.0, 0.0, 0])
                entry[0] += float(budget or 0)
                entry[1] += float(realization or 0)
                entry[2] += int(count or 0)

    def synthetic(unit_item, level, code, name, bucket_key, bucket):
        entry = totals[bucket].get(bucket_key)
        budget = entry[0] if entry else None
        realization = entry[1] if entry and entry[2] else None
        return {
            "pagu_id": None,
            "subunit_code": unit_item["subunit_code"],
            "subunit_name": unit_item["subunit_name"],
            "level": level,
            "work_code": code,
            "work_name": name,
            "indicator": None,
            "unit": None,
            "target": None,
            "achievement": None,
            "achievement_percentage": None,
            "budget": budget,
            "realization": realization,
            "target_period": None,
            "realization_source": "rekap" if realization is not None else None,
            "realization_percentage": _percentage(realization, budget),
            **({"reported_budget": None, "note": None, "evidence_url": None} if extended else {}),
            "depth": None,
            "synthetic": True,
        }

    units: dict = {}
    order: list = []
    for row, item in zip(rows, items):
        unit_id = row[17]
        if unit_id not in units:
            units[unit_id] = {"item": item, "programs": {}, "loose": []}
            order.append(unit_id)
        unit = units[unit_id]
        level, job_id = level_of(row), row[18]
        if level == "sub kegiatan":
            activity_id = sub_parent.get(job_id)
            program_id = act_info.get(activity_id, (None, None, None))[2]
        elif level == "kegiatan":
            activity_id, program_id = job_id, act_info.get(job_id, (None, None, None))[2]
        elif level == "program":
            activity_id, program_id = None, job_id
        else:
            unit["loose"].append(item)
            continue
        node = unit["programs"].setdefault(program_id, {"row": None, "acts": {}})
        if level == "program":
            node["row"] = item
            item["depth"] = 0
            continue
        act = node["acts"].setdefault(activity_id, {"row": None, "subs": []})
        if level == "kegiatan":
            act["row"] = item
            item["depth"] = 1
        else:
            item["depth"] = 2
            act["subs"].append(item)

    result: list[dict] = []
    for unit_id in order:
        unit = units[unit_id]
        unit_item = unit["item"]
        for item in unit["loose"]:
            item["depth"] = 0
            result.append(item)
        for program_id in sorted(unit["programs"], key=lambda p: (prog_info.get(p, ("~", ""))[0] or "~")):
            node = unit["programs"][program_id]
            if node["row"] is None:
                info = prog_info.get(program_id)
                node["row"] = synthetic(
                    unit_item, "Program", info[0] if info else None,
                    info[1] if info else "(Tanpa program)", (unit_id, program_id), "program",
                )
                node["row"]["depth"] = 0
            result.append(node["row"])
            for activity_id in sorted(node["acts"], key=lambda a: (act_info.get(a, ("~",))[0] or "~")):
                act = node["acts"][activity_id]
                if act["row"] is None:
                    info = act_info.get(activity_id)
                    act["row"] = synthetic(
                        unit_item, "Kegiatan", info[0] if info else None,
                        info[1] if info else "(Tanpa kegiatan)", (unit_id, activity_id), "activity",
                    )
                    act["row"]["depth"] = 1
                _fill_from_children(act["row"], act["subs"])
                result.append(act["row"])
                result.extend(sorted(act["subs"], key=lambda s: (s["work_code"] or "", s["pagu_id"] or 0)))
            _fill_from_children(node["row"], [a["row"] for a in node["acts"].values()])
    return result


def _serialize_realization_rows(rows, extended: bool = False, rekap: dict | None = None):
    """Convert realization query results into API-ready records.

    ``extended`` menambah data laporan e-Monev (target triwulan, pagu laporan,
    keterangan, tautan bukti) dan hanya dipakai di admin.
    """
    records = [
        {
            "pagu_id": row[0],
            "subunit_code": row[1],
            "subunit_name": row[2],
            "level": row[3],
            "work_code": row[4],
            "work_name": row[5],
            "indicator": row[6],
            "unit": row[7],
            "target": float(row[8]) if row[8] is not None else None,
            "achievement": float(row[9]) if row[9] is not None else None,
            "achievement_percentage": float(row[10]) if row[10] is not None else None,
            "budget": float(row[11]) if row[11] is not None else None,
            "realization": float(row[12]) if row[12] is not None else None,
            "target_period": float(row[13]) if row[13] is not None else None,
            **(
                {
                    "reported_budget": float(row[14]) if row[14] is not None else None,
                    "note": row[15],
                    "evidence_url": row[16],
                }
                if extended
                else {}
            ),
        }
        for row in rows
    ]
    for record, row in zip(records, rows):
        record["realization_source"] = "emonev" if record["realization"] is not None else None
        if record["realization"] is None and rekap:
            level = str(row[3] or "").lower().replace("_", " ")
            level = "sub unit" if level == "subunit" else level
            key = (level, row[17], None if level == "sub unit" else row[18])
            if key in rekap:
                record["realization"] = rekap[key]
                record["realization_source"] = "rekap"
        record["realization_percentage"] = _percentage(
            record["realization"], record["budget"]
        )
    return records

def _year_has_data(database_session, year_id: int) -> bool:
    """Check whether a year is referenced by existing application data."""
    for model in (
        BudgetDetail,
        DatasetInfo,
        TaggingType,
        PackageGroup,
        Stage,
        SubactivityTagging,
        PerformanceTarget,
        RealizationUpload,
        Department,
        OrganizationalUnit,
        Affair,
        AffairField,
        Program,
        Activity,
        Subactivity,
        FundingSource,
        Account,
        DirectoryLink,
    ):
        if database_session.scalar(
            select(model.id).where(model.year_id == year_id).limit(1)
        ) is not None:
            return True
    return False

_CATALOG_MODELS = {
    "level-pekerjaan": JobLevel,
    "indikator": Indicator,
    "satuan": Unit,
    "periode": Period,
}

_CATALOG_DEPENDENCIES = {
    "level-pekerjaan": (PerformanceTarget,),
    "indikator": (PerformanceTarget,),
    "satuan": (PerformanceTarget,),
    "periode": (PerformanceResult, RealizationUpload),
}

def _catalog_model(catalog: str):
    """Resolve a supported reference catalog to its ORM model."""
    model = _CATALOG_MODELS.get(catalog)
    if model is None:
        raise APIError(404, "Jenis data referensi tidak ditemukan.")
    return model

def _valid_name(value) -> bool:
    """Validate a non-empty reference name within the allowed length."""
    return isinstance(value, str) and bool(value.strip()) and len(value.strip()) <= 200

def _catalog_item_used(database_session, catalog: str, item_id: int) -> bool:
    """Check whether a reference item is still linked to imported records."""
    foreign_key_name = {
        "level-pekerjaan": "level_pekerjaan_id",
        "indikator": "indikator_id",
        "satuan": "satuan_id",
        "periode": "periode_id",
    }[catalog]
    return any(
        database_session.scalar(
            select(model.id)
            .where(getattr(model, foreign_key_name) == item_id)
            .limit(1)
        )
        is not None
        for model in _CATALOG_DEPENDENCIES[catalog]
    )

def _master_model(resource: str):
    """Resolve a supported department resource to its ORM model."""
    model = {"skpd": Department, "sub-unit": OrganizationalUnit}.get(resource)
    if model is None:
        raise APIError(404, "Jenis perangkat daerah tidak ditemukan.")
    return model

def _master_item_used(database_session, resource: str, item_id: int) -> bool:
    """Check whether a department resource is referenced by application data."""
    if resource == "skpd":
        references = ((BudgetDetail, BudgetDetail.department_id),)
    else:
        references = (
            (BudgetDetail, BudgetDetail.organizational_unit_id),
            (SubactivityTagging, SubactivityTagging.organizational_unit_id),
            (PerformanceTarget, PerformanceTarget.organizational_unit_id),
        )
    return any(
        database_session.scalar(
            select(model.id).where(column == item_id).limit(1)
        )
        is not None
        for model, column in references
    )

def _master_year_id(database_session, year) -> int:
    """Validate a year and require its database record to exist."""
    if not _valid_year(year):
        raise APIError(400, "Tahun harus berupa angka antara 1900 dan 2200.")
    year_id = _year_id(database_session, year)
    if year_id is None:
        raise APIError(400, "Tahun belum tersedia.")
    return year_id

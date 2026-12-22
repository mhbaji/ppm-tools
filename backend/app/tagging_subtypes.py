"""Sub tagging: aturan, template Excel tagging, dan ringkasan anggaran per sub tagging."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .tag_scope import covers, effective_keys, emonev_realization, latest_value
from .models import (
    Account,
    BudgetDetail,
    OrganizationalUnit,
    PackageGroup,
    Subactivity,
    SubactivityTagging,
    SubactivityTaggingSubtype,
    TaggingSubtype,
    TaggingType,
)

SUBTAGGING_SEPARATOR = ";"
MAX_SUBTYPE_NAME = 200
MAX_REFERENCE_ROWS = 20_000
TEMPLATE_HEADERS = (
    "KODE SUB UNIT",
    "NAMA SUB UNIT",
    "KODE SUB KEGIATAN",
    "NAMA SUB KEGIATAN",
    "NAMA PAKET/KELOMPOK",
    "KODE REKENING",
    "NAMA REKENING",
    "SUB TAGGING",
)


def split_subtagging_names(value: Any) -> list[str]:
    """Pisahkan sel SUB TAGGING (dipisah titik koma) menjadi nama unik, urutan terjaga."""
    if value is None:
        return []
    names: dict[str, str] = {}
    for part in str(value).replace("\n", SUBTAGGING_SEPARATOR).split(SUBTAGGING_SEPARATOR):
        name = " ".join(part.split())
        if name:
            names.setdefault(name.casefold(), name)
    return list(names.values())


def subtypes_by_name(session: Session, tagging_type_id: int) -> dict[str, TaggingSubtype]:
    return {
        item.name.casefold(): item
        for item in session.scalars(
            select(TaggingSubtype).where(TaggingSubtype.tagging_type_id == tagging_type_id)
        ).all()
    }


def links_for_taggings(session: Session, tagging_ids: list[int]) -> dict[int, list[int]]:
    """Peta id baris tagging → daftar id sub tagging."""
    result: dict[int, list[int]] = {}
    if not tagging_ids:
        return result
    for tagging_id, subtype_id in session.execute(
        select(SubactivityTaggingSubtype.tagging_id, SubactivityTaggingSubtype.subtype_id)
        .where(SubactivityTaggingSubtype.tagging_id.in_(tagging_ids))
        .order_by(SubactivityTaggingSubtype.subtype_id)
    ).all():
        result.setdefault(tagging_id, []).append(subtype_id)
    return result


def delete_links_for_taggings(session: Session, tagging_ids_statement) -> None:
    """Hapus tautan sub tagging dari baris tagging yang akan dihapus (tanpa bergantung pada FK)."""
    session.execute(
        delete(SubactivityTaggingSubtype).where(
            SubactivityTaggingSubtype.tagging_id.in_(tagging_ids_statement)
        )
    )


def build_tagging_template(
    session: Session,
    year_id: int,
    tagging_type: TaggingType,
    scope: str,
    filled: bool,
) -> bytes:
    """Template Excel impor tagging untuk satu jenis tagging.

    Lembar "Tagging" berisi header (dan baris yang sudah ditag bila ``filled``),
    "Petunjuk" memuat aturan dan daftar sub tagging, "Referensi" memuat pasangan
    sub unit dan sub kegiatan yang ada pada anggaran tahun itu."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Tagging"
    sheet.append(list(TEMPLATE_HEADERS))
    required = {"KODE SUB UNIT", "KODE SUB KEGIATAN"}
    for index, header in enumerate(TEMPLATE_HEADERS, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F6FB2" if header in required else "5B6B82")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.column_dimensions[get_column_letter(index)].width = (18, 40, 24, 56, 36, 22, 40, 40)[index - 1]
    sheet.freeze_panes = "A2"
    sheet.row_dimensions[1].height = 30

    subtypes = session.scalars(
        select(TaggingSubtype)
        .where(TaggingSubtype.tagging_type_id == tagging_type.id)
        .order_by(TaggingSubtype.sort_order, TaggingSubtype.name)
    ).all()
    subtype_names = {item.id: item.name for item in subtypes}

    if filled:
        statement = (
            select(
                SubactivityTagging.id,
                OrganizationalUnit.code,
                OrganizationalUnit.name,
                Subactivity.code,
                Subactivity.name,
                PackageGroup.name,
                Account.code,
                Account.name,
            )
            .join(OrganizationalUnit, OrganizationalUnit.id == SubactivityTagging.organizational_unit_id)
            .join(Subactivity, Subactivity.id == SubactivityTagging.subactivity_id)
            .outerjoin(PackageGroup, PackageGroup.id == SubactivityTagging.package_group_id)
            .outerjoin(Account, Account.id == SubactivityTagging.account_id)
            .where(
                SubactivityTagging.year_id == year_id,
                SubactivityTagging.tagging_type_id == tagging_type.id,
            )
            .order_by(OrganizationalUnit.code, Subactivity.code, PackageGroup.name, Account.code)
        )
        if scope == "sub_kegiatan":
            statement = statement.where(
                SubactivityTagging.package_group_id.is_(None), SubactivityTagging.account_id.is_(None)
            )
        elif scope == "paket_kelompok":
            statement = statement.where(
                SubactivityTagging.package_group_id.is_not(None), SubactivityTagging.account_id.is_(None)
            )
        elif scope == "rekening":
            statement = statement.where(SubactivityTagging.account_id.is_not(None))
        rows = session.execute(statement).all()
        links = links_for_taggings(session, [row[0] for row in rows])
        for tagging_id, unit_code, unit_name, code, name, package, account_code, account_name in rows:
            names = [subtype_names[i] for i in links.get(tagging_id, []) if i in subtype_names]
            sheet.append(
                [unit_code, unit_name, code, name, package, account_code, account_name,
                 f"{SUBTAGGING_SEPARATOR} ".join(names) or None]
            )

    guide = workbook.create_sheet("Petunjuk")
    lines = [
        (f"Template tagging: {tagging_type.name}", True),
        ("", False),
        ("Isi lembar \"Tagging\" mulai baris 2. Satu baris = satu sub kegiatan, satu paket/kelompok, atau satu rekening belanja yang diberi tagging ini.", False),
        ("KODE SUB UNIT dan KODE SUB KEGIATAN wajib; nama boleh dikosongkan (kode yang dipakai). Salin dari lembar \"Referensi\".", False),
        ("NAMA PAKET/KELOMPOK diisi hanya untuk tagging tingkat paket/kelompok; kosongkan untuk tagging sub kegiatan.", False),
        ("KODE REKENING diisi hanya untuk tagging sampai rekening belanja (salin dari lembar \"Referensi Rekening\"). Bila paket dikosongkan, rekening itu ditag pada semua paket di sub kegiatan tersebut.", False),
        ("Mengisi paket/rekening untuk sub kegiatan yang sebelumnya ditag utuh akan mempersempit tagging lama itu.", False),
        (f"SUB TAGGING opsional. Untuk lebih dari satu sub tagging, pisahkan dengan titik koma ({SUBTAGGING_SEPARATOR}).", False),
        ("Sub kegiatan yang masuk beberapa sub tagging dihitung penuh di tiap sub tagging, dan sekali saja pada total jenis tagging.", False),
        ("Nama sub tagging harus sama dengan daftar di bawah. Nama yang tidak dikenal membuat impor ditolak (cegah salah ketik).", False),
        ("Impor bersifat menambah: baris yang sudah ada tidak dihapus.", False),
        ("", False),
        ("Sub tagging yang tersedia:", True),
    ]
    for text, bold in lines:
        guide.append([text])
        if bold:
            guide.cell(row=guide.max_row, column=1).font = Font(bold=True)
    if subtypes:
        for item in subtypes:
            guide.append([item.name])
    else:
        guide.append(["(belum ada sub tagging untuk jenis tagging ini)"])
    guide.column_dimensions["A"].width = 120

    reference = workbook.create_sheet("Referensi")
    reference.append(["KODE SUB UNIT", "NAMA SUB UNIT", "KODE SUB KEGIATAN", "NAMA SUB KEGIATAN"])
    for index in range(1, 5):
        reference.cell(row=1, column=index).font = Font(bold=True)
        reference.column_dimensions[get_column_letter(index)].width = (18, 40, 24, 70)[index - 1]
    reference.freeze_panes = "A2"
    pairs = session.execute(
        select(
            OrganizationalUnit.code,
            OrganizationalUnit.name,
            Subactivity.code,
            Subactivity.name,
        )
        .join(BudgetDetail, BudgetDetail.organizational_unit_id == OrganizationalUnit.id)
        .join(Subactivity, Subactivity.id == BudgetDetail.subactivity_id)
        .where(BudgetDetail.year_id == year_id)
        .group_by(OrganizationalUnit.id, Subactivity.id)
        .order_by(OrganizationalUnit.code, Subactivity.code)
        .limit(MAX_REFERENCE_ROWS)
    ).all()
    for pair in pairs:
        reference.append(list(pair))

    accounts_sheet = workbook.create_sheet("Referensi Rekening")
    accounts_sheet.append(
        ["KODE SUB UNIT", "KODE SUB KEGIATAN", "NAMA PAKET/KELOMPOK", "KODE REKENING", "NAMA REKENING"]
    )
    for index in range(1, 6):
        accounts_sheet.cell(row=1, column=index).font = Font(bold=True)
        accounts_sheet.column_dimensions[get_column_letter(index)].width = (18, 24, 44, 22, 56)[index - 1]
    accounts_sheet.freeze_panes = "A2"
    for row in session.execute(
        select(
            OrganizationalUnit.code,
            Subactivity.code,
            PackageGroup.name,
            Account.code,
            Account.name,
        )
        .select_from(BudgetDetail)
        .join(OrganizationalUnit, OrganizationalUnit.id == BudgetDetail.organizational_unit_id)
        .join(Subactivity, Subactivity.id == BudgetDetail.subactivity_id)
        .join(Account, Account.id == BudgetDetail.account_id)
        .outerjoin(PackageGroup, PackageGroup.id == BudgetDetail.package_group_id)
        .where(BudgetDetail.year_id == year_id)
        .group_by(OrganizationalUnit.id, Subactivity.id, PackageGroup.id, Account.id)
        .order_by(OrganizationalUnit.code, Subactivity.code, PackageGroup.name, Account.code)
        .limit(MAX_REFERENCE_ROWS)
    ).all():
        accounts_sheet.append(list(row))

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def subtagging_summary(
    session: Session,
    year_id: int,
    stage_id: int,
    tagging_type_id: int,
) -> dict[str, Any]:
    """Anggaran per sub tagging untuk satu jenis tagging.

    Tiap sub tagging menghitung anggaran PENUH tiap sub kegiatan (atau paket) yang masuk
    di dalamnya; satu sub kegiatan di beberapa sub tagging muncul penuh di masing-masing.
    Baris terakhir ("Tanpa sub tagging") memuat yang bertag tetapi tanpa sub tagging."""
    # Anggaran dan realisasi e-Rekap per rincian (paket, rekening) di tiap (sub unit, sub kegiatan).
    detail: dict[tuple[int, int], list[tuple]] = {}
    for unit_id, subactivity_id, package_id, account_id, budget, realization, count in session.execute(
        select(
            BudgetDetail.organizational_unit_id,
            BudgetDetail.subactivity_id,
            BudgetDetail.package_group_id,
            BudgetDetail.account_id,
            func.sum(func.coalesce(BudgetDetail.budget, 0)),
            func.sum(func.coalesce(BudgetDetail.realization, 0)),
            func.count(BudgetDetail.realization),
        )
        .where(BudgetDetail.year_id == year_id, BudgetDetail.stage_id == stage_id)
        .group_by(
            BudgetDetail.organizational_unit_id,
            BudgetDetail.subactivity_id,
            BudgetDetail.package_group_id,
            BudgetDetail.account_id,
        )
    ).all():
        detail.setdefault((unit_id, subactivity_id), []).append(
            (package_id, account_id, int(budget or 0), int(realization or 0), int(count or 0))
        )

    tagged = session.execute(
        select(
            SubactivityTagging.id,
            SubactivityTagging.organizational_unit_id,
            SubactivityTagging.subactivity_id,
            SubactivityTagging.package_group_id,
            SubactivityTagging.account_id,
        ).where(
            SubactivityTagging.year_id == year_id,
            SubactivityTagging.tagging_type_id == tagging_type_id,
        )
    ).all()
    links = links_for_taggings(session, [row[0] for row in tagged])
    subtypes = session.scalars(
        select(TaggingSubtype)
        .where(TaggingSubtype.tagging_type_id == tagging_type_id)
        .order_by(TaggingSubtype.sort_order, TaggingSubtype.name)
    ).all()

    keys_by_subtype: dict[int | None, set[tuple]] = {item.id: set() for item in subtypes}
    keys_by_subtype[None] = set()
    for tagging_id, unit_id, subactivity_id, package_id, account_id in tagged:
        if (unit_id, subactivity_id) not in detail:
            continue
        for subtype_id in links.get(tagging_id) or [None]:
            keys_by_subtype.setdefault(subtype_id, set()).add((unit_id, subactivity_id, package_id, account_id))
    emonev = emonev_realization(session, year_id, {(row[1], row[2]) for row in tagged})

    def summarize(keys: set[tuple]) -> dict[str, Any]:
        pairs: dict[tuple[int, int], set] = {}
        for unit, sub, package, account in keys:
            pairs.setdefault((unit, sub), set()).add((package, account))
        budget = 0
        realization = 0.0
        has_realization = False
        for pair, pair_keys in pairs.items():
            wanted = set(effective_keys(pair_keys))
            rows = [row for row in detail[pair] if covers(wanted, row[0], row[1])]
            budget += sum(row[2] for row in rows)
            # Sama dengan ringkasan utama: e-Monev sub kegiatan, bila tidak ada e-Rekap rincian.
            if emonev.get(pair):
                realization += latest_value(session, emonev[pair])
                has_realization = True
            elif any(row[4] > 0 for row in rows):
                realization += sum(row[3] for row in rows)
                has_realization = True
        return {
            "budget": budget,
            "realization": realization if has_realization else None,
            "subactivity_count": len(pairs),
        }

    items = [
        {"id": item.id, "name": item.name, **summarize(keys_by_subtype.get(item.id, set()))}
        for item in subtypes
    ]
    items.append({"id": None, "name": "Tanpa sub tagging", **summarize(keys_by_subtype[None])})
    # Total jenis tagging: tiap sub kegiatan/paket dihitung sekali (tanpa duplikat antar sub tagging).
    every_key = {key for keys in keys_by_subtype.values() for key in keys}
    pair_membership: dict[tuple[int, int], set[int]] = {}
    for subtype_id, keys in keys_by_subtype.items():
        if subtype_id is None:
            continue
        for unit, sub, _package, _account in keys:
            pair_membership.setdefault((unit, sub), set()).add(subtype_id)
    return {
        "items": items,
        "total": summarize(every_key),
        "overlap_count": sum(1 for members in pair_membership.values() if len(members) > 1),
        "has_subtypes": bool(subtypes),
    }

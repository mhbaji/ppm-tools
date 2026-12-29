"""Tagging dari daftar aturan (mis. lampiran OPPKPKE): daftar sub kegiatan dan daftar rekening.

Aturan tidak menyebut sub unit maupun paket. Sub kegiatan dicari di semua sub unit pada tahun itu,
lalu (bila lembar Rekening terisi) disaring per rekening pada tiap paket di semua tahapan."""

import json
import re
from collections import defaultdict
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import delete, func, select

from .importing import MAX_IMPORT_ROWS, ensure_xlsx_archive
from .models import (
    Account,
    BudgetDetail,
    OrganizationalUnit,
    Stage,
    Subactivity,
    SubactivityTagging,
    SubactivityTaggingSubtype,
    TaggingSubtype,
    TaggingType,
)
from .tagging_subtypes import delete_links_for_taggings

SUBACTIVITY_SHEET = "Sub Kegiatan"
ACCOUNT_SHEET = "Rekening"
SUBACTIVITY_HEADERS = ("KODE SUB KEGIATAN", "NAMA SUB KEGIATAN", "STRATEGI", "DAMPAK", "PENINGKATAN KAPASITAS")
ACCOUNT_HEADERS = ("KODE REKENING", "NAMA REKENING", "BERLAKU UNTUK", "KECUALI SEKRETARIAT DAERAH")
GENERAL, CAPACITY, BASIC = "umum", "peningkatan kapasitas", "layanan dasar"
GROUP_LABELS = {GENERAL: "Umum", CAPACITY: "Peningkatan Kapasitas", BASIC: "Layanan Dasar"}
# Pendidikan, Kesehatan, PU, Perumahan, Trantibumlinmas, Sosial; serta Kecamatan.
BASIC_AREAS = {"1.01", "1.02", "1.03", "1.04", "1.05", "1.06", "7.01"}


def normalize(value) -> str:
    """Bandingkan nama tanpa beda huruf besar, spasi ganda, spasi di sekitar - dan /, atau tanda *."""
    text = str(value or "").replace("*", " ").casefold()
    return " ".join(re.sub(r"\s*([-/])\s*", r"\1", text).split())


def _cell(value) -> str:
    return "" if value is None else " ".join(str(value).split())


def _sheet_rows(workbook, title: str, headers: tuple) -> list[dict]:
    if title not in workbook.sheetnames:
        return []
    rows = workbook[title].iter_rows(values_only=True)
    first = [_cell(value).upper() for value in next(rows, ())]
    columns = {header: first.index(header) for header in headers if header in first}
    if headers[0] not in columns or headers[1] not in columns:
        raise ValueError(f'Lembar "{title}" harus memiliki kolom {headers[0]} dan {headers[1]}.')
    result = []
    for number, values in enumerate(rows, start=2):
        if number > MAX_IMPORT_ROWS + 1:
            raise ValueError(f'Lembar "{title}" maksimal {MAX_IMPORT_ROWS:,} baris.')
        item = {
            header: _cell(values[index]) if index < len(values) else ""
            for header, index in columns.items()
        }
        if item[headers[0]] or item[headers[1]]:
            result.append({**item, "row": number})
    return result


def parse_rules(file_bytes: bytes) -> tuple[list[dict], list[dict]]:
    ensure_xlsx_archive(file_bytes)
    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as error:
        raise ValueError("File Excel tidak dapat dibaca.") from error
    try:
        subactivities = _sheet_rows(workbook, SUBACTIVITY_SHEET, SUBACTIVITY_HEADERS)
        accounts = _sheet_rows(workbook, ACCOUNT_SHEET, ACCOUNT_HEADERS)
    finally:
        workbook.close()
    if not subactivities:
        raise ValueError(f'Lembar "{SUBACTIVITY_SHEET}" tidak ada atau kosong. Gunakan template aturan tagging.')
    groups = {normalize(label): group for group, label in GROUP_LABELS.items()}
    for row in accounts:
        value = normalize(row.get("BERLAKU UNTUK")) or GENERAL
        if value not in groups:
            raise ValueError(
                f'Lembar "{ACCOUNT_SHEET}" baris {row["row"]}: BERLAKU UNTUK harus '
                + ", ".join(GROUP_LABELS.values()) + "."
            )
        row["group"] = groups[value]
    return subactivities, accounts


def _match(
    master: dict[str, str], code: str, name: str, listed: set[str], segments: int = 0,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Kode yang cocok pasti, dan kandidat (kode, alasan) yang harus dipilih admin.

    Kandidat lewat nama dilewati bila kodenya sudah tertulis di file (sudah ditangani barisnya
    sendiri) atau, bila ``segments`` > 0, berbeda awalan kode (nama umum berulang antar bidang)."""
    by_name = [item for item, title in master.items() if name and normalize(title) == normalize(name)]
    if not code:
        return by_name, []
    if code in master and (not name or normalize(master[code]) == normalize(name)):
        return [code], []
    candidates = [(code, "kode sama, nama berbeda")] if code in master else []
    candidates += [
        (item, "nama sama, kode berbeda") for item in by_name
        if item != code and item not in listed
        and item.split(".")[:segments] == code.split(".")[:segments]
    ]
    return [], candidates


def _areas(unit_code: str) -> set[str]:
    parts = unit_code.split(".")
    return {".".join(parts[index:index + 2]) for index in (0, 2, 4) if len(parts) > index + 1}


def plan_rules(session, year_id: int, tagging_type: TaggingType, file_bytes: bytes, accepted: set[str]) -> dict:
    """Hitung penandaan dari file aturan; tidak mengubah apa pun."""
    subactivity_rows, account_rows = parse_rules(file_bytes)
    sub_master = dict(session.execute(
        select(Subactivity.code, Subactivity.name).where(Subactivity.year_id == year_id)
    ).all())
    account_master = dict(session.execute(
        select(Account.code, Account.name).where(Account.year_id == year_id)
    ).all())
    confirmations: dict[str, dict] = {}

    listed_subactivities = {row.get("KODE SUB KEGIATAN", "") for row in subactivity_rows}
    listed_accounts: dict[str, set[str]] = defaultdict(set)
    for row in account_rows:
        # Hanya baris yang kode dan namanya cocok yang dianggap sudah menangani kodenya.
        code = row.get("KODE REKENING", "")
        if normalize(account_master.get(code)) == normalize(row.get("NAMA REKENING")):
            listed_accounts[row["group"]].add(code)

    def resolve(kind, master, row, code_key, name_key, group=""):
        listed = listed_accounts[group] if kind == "rekening" else listed_subactivities
        matched, candidates = _match(
            master, row.get(code_key, ""), row.get(name_key, ""), listed, 2 if kind == "sub_kegiatan" else 0
        )
        for code, reason in candidates:
            key = f"{kind}:{group}:{code}"
            confirmations.setdefault(key, {
                "key": key, "kind": kind, "group": GROUP_LABELS.get(group, ""), "reason": reason,
                "file_code": row.get(code_key, ""), "file_name": row.get(name_key, ""),
                "code": code, "name": master[code], "accepted": key in accepted,
            })
            if key in accepted:
                matched.append(code)
        return matched, bool(candidates)

    # kode sub kegiatan -> (strategi, peningkatan kapasitas)
    chosen: dict[str, dict] = {}
    missing_subactivities = 0
    for row in subactivity_rows:
        codes, asked = resolve("sub_kegiatan", sub_master, row, "KODE SUB KEGIATAN", "NAMA SUB KEGIATAN")
        missing_subactivities += not codes and not asked
        for code in codes:
            entry = chosen.setdefault(code, {"strategy": "", "impact": "", "capacity": False})
            entry["strategy"] = entry["strategy"] or row.get("STRATEGI", "")
            entry["impact"] = entry["impact"] or row.get("DAMPAK", "")
            entry["capacity"] |= normalize(row.get("PENINGKATAN KAPASITAS")) == "ya"

    rules: dict[str, dict[str, bool]] = {group: {} for group in GROUP_LABELS}
    missing_accounts = 0
    for row in account_rows:
        codes, asked = resolve("rekening", account_master, row, "KODE REKENING", "NAMA REKENING", row["group"])
        missing_accounts += not codes and not asked
        except_secretariat = normalize(row.get("KECUALI SEKRETARIAT DAERAH")) == "ya"
        for code in codes:
            rules[row["group"]][code] = except_secretariat

    details = session.execute(
        select(
            BudgetDetail.stage_id, BudgetDetail.organizational_unit_id, OrganizationalUnit.code,
            OrganizationalUnit.name, BudgetDetail.subactivity_id, Subactivity.code,
            BudgetDetail.package_group_id, Account.code, BudgetDetail.account_id,
            func.sum(func.coalesce(BudgetDetail.budget, 0)),
        )
        .join(OrganizationalUnit, OrganizationalUnit.id == BudgetDetail.organizational_unit_id)
        .join(Subactivity, Subactivity.id == BudgetDetail.subactivity_id)
        .outerjoin(Account, Account.id == BudgetDetail.account_id)
        .where(BudgetDetail.year_id == year_id)
        .group_by(
            BudgetDetail.stage_id, BudgetDetail.organizational_unit_id, BudgetDetail.subactivity_id,
            BudgetDetail.package_group_id, BudgetDetail.account_id,
        )
    ).all()
    secretariats = {
        ".".join(row[2].split(".")[:7]) for row in details if "sekretariat daerah" in row[3].casefold()
    }

    keys: dict[tuple, str] = {}  # (sub unit, sub kegiatan, paket, rekening) -> strategi
    totals: dict[int, int] = defaultdict(int)
    pairs, listed_pairs, basic_units = set(), set(), set()
    impacts: dict[int, str] = {}  # sub kegiatan -> dampak
    for stage_id, unit_id, unit_code, unit_name, sub_id, sub_code, package_id, account_code, account_id, amount in details:
        entry = chosen.get(sub_code)
        if entry is None:
            continue
        listed_pairs.add((unit_id, sub_id))
        impacts[sub_id] = entry["impact"]
        if account_rows:
            basic = bool(_areas(unit_code) & BASIC_AREAS)
            secretariat = ".".join(unit_code.split(".")[:7]) in secretariats
            groups = [GENERAL]
            if entry["capacity"]:
                groups.append(CAPACITY)
            if basic:
                groups.append(BASIC)
            allowed = [
                group for group in groups
                if account_code in rules[group] and not (rules[group][account_code] and secretariat)
            ]
            if not allowed:
                continue
            if BASIC in allowed:
                basic_units.add(unit_name)
            keys[(unit_id, sub_id, package_id, account_id)] = entry["strategy"]
        else:
            keys[(unit_id, sub_id, None, None)] = entry["strategy"]
        pairs.add((unit_id, sub_id))
        totals[stage_id] += int(amount or 0)

    stage_names = dict(session.execute(select(Stage.id, Stage.name).where(Stage.year_id == year_id)).all())
    existing = session.scalar(
        select(func.count()).select_from(SubactivityTagging).where(
            SubactivityTagging.year_id == year_id,
            SubactivityTagging.tagging_type_id == tagging_type.id,
        )
    ) or 0
    strategies = sorted({_strategy_name(value) for value in keys.values() if value})
    return {
        "keys": keys,
        "impacts": impacts,
        "report": {
            "subactivity_rows": len(subactivity_rows),
            "account_rows": len(account_rows),
            "subactivities_matched": len(chosen),
            "subactivities_missing": missing_subactivities,
            "accounts_missing": missing_accounts,
            "pairs": len(pairs),
            "pairs_without_account": len(listed_pairs - pairs),
            "taggings": len(keys),
            "replaced": existing,
            "strategies": strategies,
            "basic_units": sorted(basic_units),
            "stages": [
                {"id": stage_id, "name": name, "budget": totals.get(stage_id, 0)}
                for stage_id, name in sorted(stage_names.items(), key=lambda item: item[1])
                if any(row[0] == stage_id for row in details)
            ],
            "confirmations": sorted(confirmations.values(), key=lambda item: item["key"]),
        },
    }


def _strategy_name(value: str) -> str:
    """"3. Mengurangi jumlah ..." -> "Mengurangi jumlah ..."."""
    return re.sub(r"^\s*\d+\s*[.)]\s*", "", value).strip()


def apply_rules(session, year_id: int, tagging_type: TaggingType, keys: dict, impacts: dict) -> None:
    """Ganti seluruh penandaan jenis tagging ini dengan hasil aturan (sub tagging = strategi)."""
    conditions = (
        SubactivityTagging.year_id == year_id,
        SubactivityTagging.tagging_type_id == tagging_type.id,
    )
    delete_links_for_taggings(session, select(SubactivityTagging.id).where(*conditions))
    session.execute(delete(SubactivityTagging).where(*conditions))

    subtypes = {
        _strategy_name(item.name).casefold(): item
        for item in session.scalars(
            select(TaggingSubtype).where(TaggingSubtype.tagging_type_id == tagging_type.id)
        ).all()
    }
    for value in sorted(set(keys.values())):
        name = _strategy_name(value)
        if name and name.casefold() not in subtypes:
            number = re.match(r"\s*(\d+)", value)
            subtype = TaggingSubtype(
                year_id=year_id, tagging_type_id=tagging_type.id, name=name,
                sort_order=int(number.group(1)) if number else len(subtypes) + 1,
            )
            session.add(subtype)
            subtypes[name.casefold()] = subtype

    rows = []
    for (unit_id, sub_id, package_id, account_id), value in keys.items():
        row = SubactivityTagging(
            year_id=year_id, organizational_unit_id=unit_id, subactivity_id=sub_id,
            tagging_type_id=tagging_type.id, package_group_id=package_id, account_id=account_id,
            impact=impacts.get(sub_id) or None,
        )
        rows.append((row, _strategy_name(value).casefold()))
        session.add(row)
    session.flush()
    session.add_all(
        SubactivityTaggingSubtype(tagging_id=row.id, subtype_id=subtypes[name].id)
        for row, name in rows if name
    )


def accepted_keys(value: str) -> set[str]:
    try:
        items = json.loads(value or "[]")
    except json.JSONDecodeError as error:
        raise ValueError("Daftar pilihan tidak valid.") from error
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        raise ValueError("Daftar pilihan tidak valid.")
    return set(items)


def build_rules_workbook(subactivities=(), accounts=()) -> bytes:
    """Template aturan tagging; argumen mengisi lembarnya (dipakai untuk konversi lampiran)."""
    workbook = Workbook()

    def add_sheet(sheet, title, headers, widths, rows):
        sheet.title = title
        sheet.append(list(headers))
        for index, width in enumerate(widths, start=1):
            cell = sheet.cell(row=1, column=index)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F6FB2" if index <= 2 else "5B6B82")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            sheet.column_dimensions[get_column_letter(index)].width = width
        for row in rows:
            sheet.append(list(row))
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions

    add_sheet(workbook.active, SUBACTIVITY_SHEET, SUBACTIVITY_HEADERS, (22, 80, 46, 14, 18), subactivities)
    add_sheet(workbook.create_sheet(), ACCOUNT_SHEET, ACCOUNT_HEADERS, (22, 90, 24, 22), accounts)

    guide = workbook.create_sheet("Petunjuk")
    for line in (
        "Template aturan tagging: daftar sub kegiatan dan daftar rekening, tanpa sub unit dan paket.",
        f'Lembar "{SUBACTIVITY_SHEET}": isi kode (mis. 1.01.02.2.01.0004) dan nama. Sub kegiatan ditandai di semua sub unit yang memilikinya.',
        "STRATEGI (opsional) menjadi sub tagging; dibuat otomatis bila belum ada. DAMPAK (Langsung, Tidak langsung, Penunjang) dipakai pada unduhan Format OPPKPKE.",
        'PENINGKATAN KAPASITAS diisi "Ya" agar rekening berkelompok Peningkatan Kapasitas ikut berlaku.',
        f'Lembar "{ACCOUNT_SHEET}": hanya rekening di daftar ini yang tertandai. Bila lembar dikosongkan, sub kegiatan ditandai utuh.',
        "BERLAKU UNTUK: Umum (semua sub kegiatan), Peningkatan Kapasitas, atau Layanan Dasar "
        "(sub unit bidang pendidikan, kesehatan, PU, perumahan, trantibumlinmas, sosial, dan kecamatan).",
        'KECUALI SEKRETARIAT DAERAH diisi "Ya" bila rekening tidak berlaku untuk Sekretariat Daerah.',
        "Kode yang cocok tetapi namanya berbeda (atau sebaliknya) tidak ditandai sebelum dipilih saat Periksa.",
        "Terapkan MENGGANTI seluruh penandaan jenis tagging tersebut, termasuk yang dicentang manual.",
        "Setelah mengunggah tahapan anggaran baru, terapkan lagi file ini agar paket tahapan itu ikut tertandai.",
    ):
        guide.append([line])
        guide.cell(row=guide.max_row, column=1).alignment = Alignment(wrap_text=True, vertical="top")
    guide.column_dimensions["A"].width = 120

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()

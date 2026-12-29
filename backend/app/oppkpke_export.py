"""Unduhan "Format OPPKPKE": lembar Rangkuman per strategi dan Rincian per sub kegiatan per sub unit."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from .routes.excel_helpers import excel_safe
from .tag_scope import effective_keys

NO_STRATEGY = "Tanpa strategi"
HEADERS = (
    "No", "Strategi OPPKPKE", "Perangkat Daerah", "Kode", "Program", "Kegiatan", "Sub Kegiatan",
    "Aktivitas real", None, None, "Alokasi Anggaran \n(Rp)", "Sumber Pembiayaan", "Sifat bantuan",
    "Lokasi", "Jumlah Sasaran Penerima Manfaat", "Besaran Manfaat", "Jenis Bantuan",
    "Durasi Pemberian Bantuan", "Realisasi", None, None, None, None,
)
SUBHEADERS = {8: "Langsung", 9: "Tidak langsung", 10: "Penunjang", 19: "Triwulan I",
              20: "Triwulan II", 21: "Triwulan III", 22: "Triwulan IV", 23: "Total"}
WIDTHS = (5, 28, 34, 17, 60, 36, 38, 31, 23, 27, 20, 21, 22, 16, 24, 20, 14, 18, 14, 14, 14, 14, 17)
# Kolom Aktivitas real menurut dampak; dampak kosong masuk Penunjang.
IMPACT_COLUMNS = {"langsung": 8, "tidak langsung": 9}
SUPPORT_COLUMN = 10
QUARTERS = (("I", "1"), ("II", "2"), ("III", "3"), ("IV", "4"))

SIDE = Side(style="thin")
BORDER = Border(left=SIDE, right=SIDE, top=SIDE, bottom=SIDE)
HEAD_FILL = PatternFill("solid", fgColor="B4C6E7")
HEAD_FONT = Font(name="Times New Roman", size=11, bold=True)
BOLD = Font(bold=True)
MONEY = '_-* #,##0_-;\\-* #,##0_-;_-* "-"??_-;_-@'


def _unique(values) -> list:
    return list(dict.fromkeys(value for value in values if value))


def _covered(items: list[dict]) -> list[dict]:
    """Item yang tidak sudah tercakup tagging lain yang lebih luas (agar tidak terhitung dua kali)."""
    by_key = {(item["paket_kelompok_id"], item["rekening_id"]): item for item in items}
    return [by_key[key] for key in effective_keys(by_key)]


def _activities(item: dict) -> list[str]:
    """Nama paket/kelompok yang anggarannya ikut tertandai."""
    if item["rekening_id"] is None and item["paket_kelompok_id"] is None:
        return [child["paket_kelompok_name"] for child in item["children"]]
    return [item["paket_kelompok_name"]]


def _funding(item: dict) -> list[str]:
    accounts = list(item["accounts"])
    for child in item["children"]:
        accounts.extend(child.get("accounts", []))
    return [name for account in accounts for name in (account.get("sumber_dana") or "").split("; ")]


def _quarter_values(item: dict, periods: list[dict]) -> list:
    values = []
    for tokens in QUARTERS:
        period = next((
            entry for entry in periods
            if str(entry["label"] or entry["name"]).upper().split()[-1] in tokens
        ), None)
        values.append(item["realization_by_period"].get(period["name"]) if period else None)
    return values


def _row(items: list[dict], periods: list[dict], impacts: dict[int, str]) -> dict:
    covered = _covered(items)
    first = covered[0]
    activities: dict[int, list[str]] = {}
    for item in covered:
        impact = " ".join((impacts.get(item["id"]) or "").casefold().split())
        activities.setdefault(IMPACT_COLUMNS.get(impact, SUPPORT_COLUMN), []).extend(_activities(item))
    return {
        "unit": first["sub_unit_name"],
        "unit_code": first["sub_unit_code"],
        "code": first["sub_kegiatan_code"],
        "program": first["program_name"],
        "activity": first["kegiatan_name"],
        "subactivity": first["sub_kegiatan_name"],
        "activities": {column: "\n".join(_unique(names)) for column, names in activities.items()},
        "budget": sum(item["budget"] for item in covered),
        "funding": ", ".join(sorted(_unique(name for item in covered for name in _funding(item)))),
        "quarters": _quarter_values(first, periods),
        "total": first["realization_total"],
    }


def _group(items: list[dict], periods, impacts, order: list[str]) -> dict[str, list[dict]]:
    grouped: dict[str, dict[tuple, list]] = {name: {} for name in order}
    for item in items:
        for name in [entry["name"] for entry in item["subtaggings"]] or [NO_STRATEGY]:
            pair = (item["sub_unit_id"], item["sub_kegiatan_id"])
            grouped.setdefault(name, {}).setdefault(pair, []).append(item)
    return {
        name: sorted(
            (_row(values, periods, impacts) for values in pairs.values()),
            key=lambda row: (row["unit_code"], row["code"]),
        )
        for name, pairs in grouped.items()
    }


def _totals(rows: list[dict]) -> tuple[int, list]:
    """Anggaran dan realisasi (empat triwulan + total) dari sejumlah baris."""
    quarters = []
    for index in range(4):
        values = [row["quarters"][index] for row in rows if row["quarters"][index] is not None]
        quarters.append(sum(values) if values else None)
    return sum(row["budget"] for row in rows), [*quarters, sum(row["total"] or 0 for row in rows)]


def _write(sheet, number: int, values: dict, *, font=None, money=()) -> None:
    for column in range(1, len(HEADERS) + 1):
        value = values.get(column)
        cell = sheet.cell(number, column, excel_safe(value) if isinstance(value, str) else value)
        cell.border = BORDER
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        if font:
            cell.font = font
        if column in money:
            cell.number_format = MONEY


def _detail_sheet(sheet, grouped: dict[str, list[dict]], pairs: list[dict]) -> None:
    for column, width in enumerate(WIDTHS, 1):
        sheet.column_dimensions[sheet.cell(1, column).column_letter].width = width
    for column, label in enumerate(HEADERS, 1):
        for number, value in ((4, label), (5, SUBHEADERS.get(column)), (6, column if column <= 18 else None)):
            cell = sheet.cell(number, column, value)
            cell.border, cell.font, cell.fill = BORDER, HEAD_FONT, HEAD_FILL
            cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
        if column not in (8, 9, 10, 19, 20, 21, 22, 23):
            sheet.merge_cells(start_row=4, start_column=column, end_row=5, end_column=column)
    sheet.merge_cells("H4:J4")
    sheet.merge_cells("S4:W4")
    sheet.freeze_panes = "A7"

    money = (11, 19, 20, 21, 22, 23)
    number, sequence = 7, 0
    for strategy, rows in grouped.items():
        if not rows:  # sub tagging tanpa data cukup tampil di Rangkuman
            continue
        for row in rows:
            sequence += 1
            values = {
                1: sequence, 2: strategy, 3: row["unit"], 4: row["code"], 5: row["program"],
                6: row["activity"], 7: row["subactivity"], 11: row["budget"], 12: row["funding"],
                23: row["total"], **row["activities"],
            }
            values.update({19 + index: value for index, value in enumerate(row["quarters"])})
            _write(sheet, number, values, money=money)
            number += 1
        budget, realization = _totals(rows)
        values = {2: f"Jumlah {strategy}", 11: budget}
        values.update({19 + index: value for index, value in enumerate(realization)})
        _write(sheet, number, values, font=BOLD, money=money)
        number += 1
    budget, realization = _totals(pairs)
    values = {2: "Total", 11: budget}
    values.update({19 + index: value for index, value in enumerate(realization)})
    _write(sheet, number, values, font=BOLD, money=money)


def _summary_sheet(sheet, grouped: dict[str, list[dict]]) -> None:
    for column, width in zip("ABCDEF", (5, 45, 22, 20, 30, 22)):
        sheet.column_dimensions[column].width = width
    header = ["No", "Strategi", "Jumlah Sub Kegiatan", "Anggaran",
              "Persentase Jumlah Sub Kegiatan", "Persentase Anggaran"]
    counts = [(name, len(rows), _totals(rows)[0]) for name, rows in grouped.items()]
    total_count = sum(count for _, count, _ in counts)
    total_budget = sum(budget for _, _, budget in counts)
    table = [header] + [
        [index, excel_safe(name), count, budget,
         count / total_count if total_count else 0, budget / total_budget if total_budget else 0]
        for index, (name, count, budget) in enumerate(counts, 1)
    ] + [[None, "Jumlah", total_count, total_budget, None, None]]
    for row_number, row in enumerate(table, 2):
        for column, value in enumerate(row, 1):
            cell = sheet.cell(row_number, column, value)
            cell.border = BORDER
            if row_number == 2 or row_number == len(table) + 1:
                cell.font = BOLD
            elif column in (5, 6):
                cell.number_format = "0.00%"
            if column == 4:
                cell.number_format = "#,##0"


def build_oppkpke_workbook(items: list[dict], periods: list[dict], strategies: list[str],
                           impacts: dict[int, str]) -> bytes:
    """``items`` = seluruh item daftar tagging; ``strategies`` = nama sub tagging berurutan."""
    grouped = _group(items, periods, impacts, strategies)
    pairs: dict[tuple, list] = {}
    for item in items:
        pairs.setdefault((item["sub_unit_id"], item["sub_kegiatan_id"]), []).append(item)
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Rangkuman"
    _summary_sheet(summary, grouped)
    _detail_sheet(
        workbook.create_sheet("Rincian"), grouped,
        [_row(values, periods, impacts) for values in pairs.values()],
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()

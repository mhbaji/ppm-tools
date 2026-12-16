"""Impor laporan "Capaian Kinerja" hasil cetak e-Monev (satu perangkat daerah per berkas).

Berkas berupa SpreadsheetML (`.xls` berisi XML) atau `.xlsx` hasil ekspor yang sama.
Isinya: ringkasan tingkat capaian, tabel Tujuan/Sasaran, tabel Program/Kegiatan/
Sub Kegiatan (target tahun, target & capaian triwulan, anggaran, realisasi,
keterangan, tautan bukti), catatan, dan penandatangan. Semua bagian disimpan.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any

from lxml import etree
from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .importing import MAX_IMPORT_ROWS, MAX_IMPORT_SIZE, MAX_IMPORT_SIZE_MESSAGE, ensure_xlsx_archive
from .models import (
    OrganizationalUnit,
    PerformanceReport,
    Period,
    StrategicIndicator,
    StrategicResult,
    Year,
)
from .realization_importing import save_realization_import

SS = "urn:schemas-microsoft-com:office:spreadsheet"
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4}
CODE_PATTERN = re.compile(r"\d+(?:\.\d+)*")
WORK_CODE_LENGTHS = {7: "program", 12: "kegiatan", 17: "sub_kegiatan"}
URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)

Grid = list[dict[int, str]]


def is_emonev_bytes(file_bytes: bytes) -> bool:
    """True bila berkas tampak seperti SpreadsheetML XML e-Monev (bukan arsip xlsx)."""
    head = file_bytes[:4096].lstrip(b"\xef\xbb\xbf \r\n\t")
    return head.startswith(b"<?xml") or head.startswith(b"<Workbook")


# ---------------------------------------------------------------------------
# Membaca grid sel
# ---------------------------------------------------------------------------

def _grid_from_xml(file_bytes: bytes) -> Grid:
    if len(file_bytes) > MAX_IMPORT_SIZE:
        raise ValueError(MAX_IMPORT_SIZE_MESSAGE)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        root = etree.fromstring(file_bytes, parser)
    except etree.XMLSyntaxError as error:
        raise ValueError("File laporan e-Monev tidak dapat dibaca.") from error
    sheets = root.findall(f"{{{SS}}}Worksheet")
    if not sheets:
        raise ValueError("File laporan e-Monev tidak memiliki lembar kerja.")
    grid: Grid = []
    for row in sheets[0].iter(f"{{{SS}}}Row"):
        if len(grid) > MAX_IMPORT_ROWS:
            raise ValueError(f"File Excel maksimal {MAX_IMPORT_ROWS:,} baris data.")
        index_attr = row.get(f"{{{SS}}}Index")
        if index_attr and index_attr.isdecimal():
            while len(grid) < int(index_attr) - 1:
                grid.append({})
        values: dict[int, str] = {}
        position = 0
        for cell in row.findall(f"{{{SS}}}Cell"):
            index = cell.get(f"{{{SS}}}Index")
            if index and index.isdecimal():
                position = int(index) - 1
            data = cell.find(f"{{{SS}}}Data")
            text = "".join(data.itertext()).strip() if data is not None else ""
            href = cell.get(f"{{{SS}}}HRef") or ""
            if URL_PATTERN.fullmatch(href.strip()):
                text = href.strip()
            if text:
                values[position] = text
            merge = cell.get(f"{{{SS}}}MergeAcross")
            position += 1 + (int(merge) if merge and merge.isdecimal() else 0)
        grid.append(values)
    return grid


def _grid_from_worksheet(worksheet) -> Grid:
    grid: Grid = []
    for row in worksheet.iter_rows():
        if len(grid) > MAX_IMPORT_ROWS:
            raise ValueError(f"File Excel maksimal {MAX_IMPORT_ROWS:,} baris data.")
        values: dict[int, str] = {}
        for cell in row:
            if cell.value is None:
                continue
            text = str(cell.value).strip()
            link = getattr(cell.hyperlink, "target", None) if cell.hyperlink else None
            if link and URL_PATTERN.fullmatch(link.strip()):
                text = link.strip()
            if text:
                values[cell.column - 1] = text
        grid.append(values)
    return grid


def _grid_from_xlsx(file_bytes: bytes) -> Grid:
    ensure_xlsx_archive(file_bytes)
    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=False, data_only=True)
    except Exception as error:
        raise ValueError("File Excel tidak dapat dibaca.") from error
    try:
        return _grid_from_worksheet(workbook.worksheets[0])
    finally:
        workbook.close()


def emonev_grid(file_bytes: bytes) -> Grid:
    return _grid_from_xml(file_bytes) if is_emonev_bytes(file_bytes) else _grid_from_xlsx(file_bytes)


def looks_like_emonev(file_bytes: bytes) -> bool:
    """Berkas e-Monev: XML SpreadsheetML, atau xlsx yang sel A1-nya 'CAPAIAN KINERJA'."""
    if is_emonev_bytes(file_bytes):
        return True
    try:
        grid = _grid_from_xlsx(file_bytes)
    except ValueError:
        return False
    return bool(grid) and grid[0].get(0, "").strip().upper() == "CAPAIAN KINERJA"


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _number(value: str | None, label: str, row_number: int) -> Decimal | None:
    if value is None or not value.strip() or value.strip() == "-":
        return None
    try:
        number = Decimal(value.strip().replace(",", "."))
    except InvalidOperation as error:
        raise ValueError(f"Baris {row_number}: nilai {label} tidak valid ({value}).") from error
    if not number.is_finite():
        raise ValueError(f"Baris {row_number}: nilai {label} tidak valid.")
    return number


def _first(row: dict[int, str], columns: range | tuple[int, ...]) -> str | None:
    for column in columns:
        if row.get(column):
            return row[column]
    return None


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    return " ".join(value.split()) or None


def _is_url(value: str) -> bool:
    return URL_PATTERN.fullmatch(value.strip()) is not None


def parse_emonev_report(file_bytes: bytes) -> dict[str, Any]:
    grid = emonev_grid(file_bytes)
    if not grid or grid[0].get(0, "").strip().upper() != "CAPAIAN KINERJA":
        raise ValueError("File bukan laporan Capaian Kinerja e-Monev.")

    unit_name = _clean(grid[1].get(0)) if len(grid) > 1 else None
    period_text = grid[2].get(0, "") if len(grid) > 2 else ""
    match = re.search(r"TRIWULAN\s+(IV|III|II|I)\b\s+TAHUN\s+(\d{4})", period_text.upper())
    if not unit_name or not match:
        raise ValueError("Nama perangkat daerah atau periode laporan tidak ditemukan pada judul.")
    report: dict[str, Any] = {
        "unit_name": unit_name,
        "period": match.group(1),
        "year": int(match.group(2)),
        "summary": {},
        "strategic": [],
        "rows": [],
        "totals": {},
        "notes": {},
        "signer": {},
    }

    summary_keys = {
        "tujuan": "goal",
        "sasaran": "objective",
        "program": "program",
        "sub kegiatan": "subactivity",
        "serapan anggaran": "absorption",
    }
    section: str | None = None
    last_work: dict[str, Any] | None = None
    last_strategic: dict[str, Any] | None = None
    footer_labels = (
        ("faktor pendorong", "driving_factors"),
        ("faktor penghambat", "inhibiting_factors"),
        ("tindak lanjut yang diperlukan dalam renja", "follow_up_renja"),
        ("tindak lanjut yang diperlukan dalam triwulan", "follow_up"),
    )

    for index, row in enumerate(grid):
        row_number = index + 1
        if not row:
            continue
        first_text = row.get(0, "")
        label = first_text.strip().casefold()

        if label == "kode":
            heading = " ".join(row.values()).upper()
            if "TUJUAN" in heading:
                section = "strategic"
            elif "PROGRAM" in heading:
                section = "work"
            last_work = last_strategic = None
            continue
        if section is None and len(row) >= 2 and row.get(1, "").strip().casefold() in summary_keys:
            value = _number(_first(row, range(2, 12)), "tingkat capaian", row_number)
            report["summary"][summary_keys[row[1].strip().casefold()]] = value
            continue
        if section == "work" and any(v.strip().upper() == "TOTAL" for v in row.values()):
            report["totals"] = {
                "budget": _number(_first(row, (21, 22, 23, 24, 25, 26)), "total anggaran", row_number),
                "realization": _number(row.get(27), "total realisasi", row_number),
                "percentage": _number(row.get(30), "persentase total", row_number),
            }
            section = "after-total"
            continue
        if label.startswith("faktor") or label.startswith("tindak lanjut"):
            section = "footer"
            for prefix, key in footer_labels:
                if label.startswith(prefix):
                    text = " ".join(
                        value for column, value in sorted(row.items())
                        if column > 11 and value.strip() not in {":", "-"}
                    )
                    report["notes"][key] = _clean(text)
                    break
            continue
        if section in ("footer", "after-total"):
            if first_text.strip().startswith("at "):
                report["printed_at"] = _clean(first_text)
            elif 17 in row:
                text = row[17].strip()
                if re.match(r"^[A-Za-z .]+,\s*\d", text):
                    report["signer"]["place_date"] = text
                elif re.fullmatch(r"\d{10,}", text):
                    report["signer"]["id"] = text
                elif "name" not in report["signer"]:
                    report["signer"]["name"] = text
            continue

        if section == "strategic":
            code = row.get(0, "").strip()
            indicator = _clean(row.get(10))
            if indicator and indicator.isdecimal():  # baris penomoran kolom (1, 2, 4, 5 ...)
                continue
            if code and CODE_PATTERN.fullmatch(code) and indicator:
                goal_name = _clean(_first(row, range(2, 10))) or ""
                level = "tujuan" if "." not in code else "sasaran"
                item = {
                    "row_number": row_number,
                    "level": level,
                    "code": code,
                    "goal_name": goal_name,
                    "indicator": indicator,
                    "unit": _clean(row.get(15)),
                    "iku": _clean(_first(row, (20, 21))),
                    "target": _number(_first(row, (22, 23)), "target tahun", row_number),
                    "target_period": _number(row.get(24), "target triwulan", row_number),
                    "achievement": _number(row.get(26), "capaian triwulan", row_number),
                    "achievement_percentage": _number(row.get(28), "persentase capaian", row_number),
                }
                report["strategic"].append(item)
                last_strategic = item
            elif not code and indicator and last_strategic is not None:
                item = dict(last_strategic)
                item.update(
                    row_number=row_number,
                    indicator=indicator,
                    unit=_clean(row.get(15)),
                    iku=_clean(_first(row, (20, 21))),
                    target=_number(_first(row, (22, 23)), "target tahun", row_number),
                    target_period=_number(row.get(24), "target triwulan", row_number),
                    achievement=_number(row.get(26), "capaian triwulan", row_number),
                    achievement_percentage=_number(row.get(28), "persentase capaian", row_number),
                )
                report["strategic"].append(item)
            continue

        if section == "work":
            code = row.get(0, "").strip()
            if code and CODE_PATTERN.fullmatch(code) and len(code) in WORK_CODE_LENGTHS:
                work = {
                    "row_number": row_number,
                    "work_code": code,
                    "work_name": _clean(_first(row, range(2, 7))),
                    "work_level": WORK_CODE_LENGTHS[len(code)],
                    "indicator": _clean(row.get(7)),
                    "unit": _clean(row.get(12)),
                    "target": _number(row.get(13), "target tahun", row_number),
                    "target_period": _number(row.get(14), "target triwulan", row_number),
                    "achievement": _number(row.get(16), "capaian triwulan", row_number),
                    "achievement_percentage": _number(row.get(18), "persentase capaian", row_number),
                    "reported_budget": _number(row.get(25), "anggaran", row_number),
                    "realization": _number(row.get(27), "realisasi", row_number),
                    "realization_percentage": _number(row.get(30), "persentase realisasi", row_number),
                    "remarks": [],
                    "evidence_url": None,
                }
                report["rows"].append(work)
                last_work = work
            elif last_work is not None and 21 in row:
                text = row[21].strip()
                if _is_url(text):
                    last_work["evidence_url"] = text
                elif text and text != "-":
                    last_work["remarks"].append(text)
    if not report["rows"]:
        raise ValueError("Laporan e-Monev tidak berisi baris program/kegiatan/sub kegiatan.")
    for item in report["rows"]:
        item["note"] = "\n".join(item.pop("remarks")) or None
    return report


_strict_number = _number


# ---------------------------------------------------------------------------
# Berkas banyak sub unit: lembar "Daftar" + satu lembar per sub unit
# ---------------------------------------------------------------------------

DAFTAR_SHEET = "daftar"


def _open_workbook(file_bytes: bytes):
    ensure_xlsx_archive(file_bytes)
    try:
        return load_workbook(BytesIO(file_bytes), read_only=False, data_only=True)
    except Exception as error:
        raise ValueError("File Excel tidak dapat dibaca.") from error


def looks_like_emonev_workbook(file_bytes: bytes) -> bool:
    """xlsx dengan lembar "Daftar" dan lembar sub unit berjudul "CAPAIAN KINERJA TRIWULAN"."""
    if is_emonev_bytes(file_bytes):
        return False
    try:
        workbook = _open_workbook(file_bytes)
    except ValueError:
        return False
    try:
        names = [name.strip().casefold() for name in workbook.sheetnames]
        if DAFTAR_SHEET not in names or len(names) < 2:
            return False
        for worksheet in workbook.worksheets:
            if worksheet.title.strip().casefold() == DAFTAR_SHEET:
                continue
            title = str(worksheet.cell(row=2, column=1).value or "").upper()
            return title.startswith("CAPAIAN KINERJA")
        return False
    finally:
        workbook.close()


def parse_emonev_sheet(grid: Grid) -> dict[str, Any]:
    """Baca satu lembar sub unit (tata letak ringkas) menjadi laporan yang sama dengan parse_emonev_report."""
    unit_name = _clean(grid[0].get(0)) if grid else None
    period_text = grid[1].get(0, "") if len(grid) > 1 else ""
    match = re.search(r"TRIWULAN\s+(IV|III|II|I)\b\s+TAHUN\s+(\d{4})", period_text.upper())
    if not unit_name or not match:
        raise ValueError("Nama sub unit atau periode laporan tidak ditemukan pada judul lembar.")
    report: dict[str, Any] = {
        "unit_name": unit_name,
        "period": match.group(1),
        "year": int(match.group(2)),
        "summary": {},
        "strategic": [],
        "rows": [],
        "totals": {},
        "notes": {},
        "signer": {},
        "warnings": [],
    }

    def _number(value, label, row_number):
        """Angka dari sel; teks seperti "2 paket" dibaca angka depannya dan dicatat."""
        try:
            return _strict_number(value, label, row_number)
        except ValueError:
            found = re.match(r"\s*(-?\d+(?:[.,]\d+)?)", value or "")
            if found is None:
                report["warnings"].append(f'Baris {row_number}: nilai {label} "{value}" tidak dibaca.')
                return None
            report["warnings"].append(
                f'Baris {row_number}: nilai {label} "{value}" dibaca sebagai {found.group(1)}.'
            )
            return _strict_number(found.group(1), label, row_number)

    summary_keys = {
        "tujuan": "goal",
        "sasaran": "objective",
        "program": "program",
        "sub kegiatan": "subactivity",
        "serapan anggaran": "absorption",
    }
    footer_labels = (
        ("faktor pendorong", "driving_factors"),
        ("faktor penghambat", "inhibiting_factors"),
        ("tindak lanjut yang diperlukan dalam renja", "follow_up_renja"),
        ("tindak lanjut yang diperlukan dalam triwulan", "follow_up"),
    )
    section: str | None = None
    last_work: dict[str, Any] | None = None
    last_strategic: dict[str, Any] | None = None
    for index, row in enumerate(grid):
        row_number = index + 1
        if not row or index < 2:
            continue
        first = row.get(0, "").strip()
        second = row.get(1, "").strip()
        if first.casefold() == "kode":
            section = "strategic" if "TUJUAN" in second.upper() else "work"
            last_work = last_strategic = None
            continue
        if section is None and second.casefold() in summary_keys:
            report["summary"][summary_keys[second.casefold()]] = _number(
                row.get(2), "tingkat capaian", row_number
            )
            continue
        if second.upper() == "TOTAL" and section == "work":
            report["totals"] = {
                "budget": _number(row.get(5), "total anggaran", row_number),
                "realization": _number(row.get(10), "total realisasi", row_number),
                "percentage": _number(row.get(11), "persentase total", row_number),
            }
            section = "after-total"
            continue
        if section == "after-total" or section == "footer":
            if first.upper().startswith("TW") and second:
                section = "footer"
                label = second.casefold()
                for prefix, key in footer_labels:
                    if label.startswith(prefix):
                        report["notes"][key] = _clean(row.get(2))
                        break
            continue
        if section == "strategic":
            if not first and not row.get(2):
                continue
            if first and CODE_PATTERN.fullmatch(first) and row.get(2):
                last_strategic = {
                    "row_number": row_number,
                    "level": "tujuan" if "." not in first else "sasaran",
                    "code": first,
                    "goal_name": _clean(second) or "",
                }
            elif not first and row.get(2) and last_strategic is not None:
                last_strategic = dict(last_strategic, row_number=row_number)
            else:
                continue
            item = dict(last_strategic)
            item.update(
                indicator=_clean(row.get(2)),
                unit=_clean(row.get(3)),
                iku=_clean(row.get(4)),
                target=_number(row.get(5), "target tahun", row_number),
                target_period=_number(row.get(6), "target triwulan", row_number),
                achievement=_number(row.get(7), "capaian triwulan", row_number),
                achievement_percentage=_number(row.get(8), "persentase capaian", row_number),
            )
            report["strategic"].append(item)
            continue
        if section == "work":
            if first and CODE_PATTERN.fullmatch(first) and len(first) in WORK_CODE_LENGTHS:
                work = {
                    "row_number": row_number,
                    "work_code": first,
                    "work_name": _clean(second),
                    "work_level": WORK_CODE_LENGTHS[len(first)],
                    "indicator": _clean(row.get(2)),
                    "unit": _clean(row.get(3)),
                    "target": _number(row.get(4), "target tahun", row_number),
                    "target_period": _number(row.get(6), "target triwulan", row_number),
                    "achievement": _number(row.get(7), "capaian triwulan", row_number),
                    "achievement_percentage": _number(row.get(8), "persentase capaian", row_number),
                    "reported_budget": _number(row.get(5), "anggaran", row_number),
                    "realization": _number(row.get(10), "realisasi", row_number),
                    "realization_percentage": _number(row.get(11), "persentase realisasi", row_number),
                    "remarks": [],
                    "evidence_url": None,
                }
                keterangan = row.get(9, "").strip()
                if _is_url(keterangan):
                    work["evidence_url"] = keterangan
                elif keterangan and keterangan != "-":
                    work["remarks"].append(keterangan)
                report["rows"].append(work)
                last_work = work
            elif last_work is not None and not first and 9 in row:
                text = row[9].strip()
                if _is_url(text):
                    last_work["evidence_url"] = text
                elif text and text != "-":
                    last_work["remarks"].append(text)
    for item in report["rows"]:
        item["note"] = "\n".join(item.pop("remarks")) or None
    return report


def parse_emonev_workbook(file_bytes: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Baca semua lembar sub unit; kembalikan (laporan, peringatan).

    Lembar "Daftar" menentukan lembar mana yang dibaca: baris dengan kolom data
    selain "ada" dilewati dengan peringatan. Tanpa kolom itu semua lembar dibaca.
    """
    workbook = _open_workbook(file_bytes)
    try:
        skipped: set[str] = set()
        warnings: list[str] = []
        sheet_by_key = {name.strip().casefold(): name for name in workbook.sheetnames}
        daftar = workbook[sheet_by_key[DAFTAR_SHEET]]
        codes: dict[str, str] = {}
        columns: dict[str, int] = {}
        for number, row in enumerate(daftar.iter_rows(values_only=True)):
            if not row:
                continue
            if number == 0:
                # Kolom dibaca dari judulnya: "Kode", "Sheet", dan "Data TWx" (opsional);
                # urutannya berbeda antara berkas per kelompok dan berkas semua unit.
                for position, title in enumerate(row):
                    label = str(title or "").strip().casefold()
                    if label == "kode":
                        columns["code"] = position
                    elif label == "sheet":
                        columns["sheet"] = position
                    elif label.startswith("data"):
                        columns["status"] = position
                    elif label.startswith("nama"):
                        columns["name"] = position
                if "sheet" not in columns:
                    raise ValueError('Lembar "Daftar" tidak memiliki kolom "Sheet".')
                continue

            def cell(key):
                position = columns.get(key)
                return row[position] if position is not None and position < len(row) else None

            sheet_name = cell("sheet") or cell("name")
            status = str(cell("status") or "").strip().casefold()
            if sheet_name and cell("code"):
                codes[str(sheet_name).strip().casefold()] = str(cell("code")).strip()
            if sheet_name and "status" in columns and status and status != "ada":
                skipped.add(str(sheet_name).strip().casefold())
                warnings.append(f'Lembar "{sheet_name}" dilewati: data triwulan belum ada.')
        reports: list[dict[str, Any]] = []
        for worksheet in workbook.worksheets:
            key = worksheet.title.strip().casefold()
            if key == DAFTAR_SHEET or key in skipped:
                continue
            try:
                report = parse_emonev_sheet(_grid_from_worksheet(worksheet))
            except ValueError as error:
                raise ValueError(f'Lembar "{worksheet.title}": {error}') from error
            report["unit_code"] = codes.get(key)
            if not report["rows"]:
                warnings.append(f'Lembar "{worksheet.title}" dilewati: tidak ada baris program/kegiatan/sub kegiatan.')
                continue
            reports.append(report)
        if not reports:
            raise ValueError("Tidak ada lembar sub unit yang dapat diimpor.")
        names = [report["unit_name"].strip().casefold() for report in reports]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"Sub unit muncul di lebih dari satu lembar: {', '.join(duplicates)}.")
        return reports, warnings
    finally:
        workbook.close()


# ---------------------------------------------------------------------------
# Penyimpanan
# ---------------------------------------------------------------------------

def _normalized_unit_name(value: str) -> str:
    value = " ".join(value.casefold().split())
    return re.sub(r"\s+(kota|kabupaten)\s+[a-z .]+$", "", value)


def _resolve_unit(
    session: Session, year_id: int, unit_name: str, unit_code: str | None = None
) -> OrganizationalUnit:
    """Cari sub unit: kode (bila ada di berkas), nama persis, lalu nama tanpa awalan "BLUD"."""
    units = session.scalars(
        select(OrganizationalUnit).where(OrganizationalUnit.year_id == year_id)
    ).all()
    if unit_code:
        by_code = [unit for unit in units if unit.code == unit_code.strip()]
        if len(by_code) == 1:
            return by_code[0]
    wanted = _normalized_unit_name(unit_name)
    matches = [unit for unit in units if _normalized_unit_name(unit.name) == wanted]
    if len(matches) != 1:
        matches = [
            unit for unit in units
            if re.sub(r"^blud\s+", "", _normalized_unit_name(unit.name)) == wanted
        ]
    if len(matches) != 1:
        raise ValueError(
            f"Perangkat daerah '{unit_name}' tidak ditemukan atau ambigu di master sub unit tahun ini."
        )
    return matches[0]


def _percent(achievement: Decimal | None, target: Decimal | None) -> Decimal | None:
    if achievement is None or not target:
        return None
    return achievement * 100 / target


def save_emonev_import(
    session: Session,
    report: dict[str, Any],
    year: int,
    period: Period,
    upload_id: int | None = None,
) -> tuple[int, list[str]]:
    """Simpan seluruh isi laporan; kembalikan (jumlah baris kinerja, peringatan)."""
    if report["year"] != year:
        raise ValueError(f"Laporan untuk tahun {report['year']}, bukan tahun {year} yang dipilih.")
    period_label = period.name.strip().upper().removeprefix("TRIWULAN").strip()
    if ROMAN.get(report["period"]) != ROMAN.get(period_label):
        raise ValueError(
            f"Laporan untuk Triwulan {report['period']}, bukan periode {period.name} yang dipilih."
        )
    year_record = session.scalar(select(Year).where(Year.name == year))
    if year_record is None:
        raise ValueError(f"Tahun {year} tidak tersedia.")
    unit = _resolve_unit(session, year_record.id, report["unit_name"], report.get("unit_code"))

    warnings: list[str] = []
    without_indicator = 0
    rows: list[dict[str, Any]] = []
    for item in report["rows"]:
        if not item["indicator"]:
            without_indicator += 1
            continue
        rows.append(
            {
                "row_number": item["row_number"],
                "subunit_code": unit.code,
                "subunit_name": None,
                "work_code": item["work_code"],
                "work_name": item["work_name"],
                "work_level": item["work_level"],
                "indicator": item["indicator"],
                "unit": item["unit"],
                "target": item["target"],
                "achievement": item["achievement"],
                "achievement_percentage": item["achievement_percentage"],
                "realization": item["realization"],
                "budget": item["reported_budget"],
                "reported_budget": item["reported_budget"],
                "target_period": item["target_period"],
                "note": item["note"],
                "evidence_url": item["evidence_url"],
            }
        )
    for row in rows:
        if row["target"] is not None and not row["unit"]:
            raise ValueError(f"Baris {row['row_number']}: SATUAN wajib diisi jika TARGET tersedia.")
    imported, row_warnings = save_realization_import(session, rows, year, period.id)
    warnings.extend(row_warnings)
    if without_indicator:
        warnings.append(
            f"{without_indicator} baris kegiatan tanpa indikator tidak disimpan sebagai kinerja "
            "(nilainya adalah jumlah sub kegiatan di bawahnya)."
        )

    # Tujuan / Sasaran
    for order, item in enumerate(report["strategic"]):
        record = session.scalar(
            select(StrategicIndicator).where(
                StrategicIndicator.organizational_unit_id == unit.id,
                StrategicIndicator.year_id == year_record.id,
                StrategicIndicator.code == item["code"],
                func.lower(StrategicIndicator.indicator) == item["indicator"].casefold(),
            )
        )
        if record is None:
            record = StrategicIndicator(
                organizational_unit_id=unit.id,
                year_id=year_record.id,
                code=item["code"],
                indicator=item["indicator"],
                level=item["level"],
                goal_name=item["goal_name"],
            )
            session.add(record)
        record.level = item["level"]
        record.goal_name = item["goal_name"]
        record.unit = item["unit"]
        record.iku = item["iku"]
        if item["target"] is not None:
            record.target = item["target"]
        record.sort_order = order
        session.flush()
        result = session.scalar(
            select(StrategicResult).where(
                StrategicResult.strategic_indicator_id == record.id,
                StrategicResult.period_id == period.id,
            )
        )
        if result is None:
            result = StrategicResult(strategic_indicator_id=record.id, period_id=period.id)
            session.add(result)
        result.target_period = item["target_period"]
        result.achievement = item["achievement"]
        result.achievement_percentage = item["achievement_percentage"]
        if result.achievement_percentage is None:
            result.achievement_percentage = _percent(item["achievement"], item["target_period"])

    # Ringkasan laporan
    summary = report["summary"]
    totals = report["totals"]
    notes = report["notes"]
    signer = report["signer"]
    summary_record = session.scalar(
        select(PerformanceReport).where(
            PerformanceReport.organizational_unit_id == unit.id,
            PerformanceReport.year_id == year_record.id,
            PerformanceReport.period_id == period.id,
        )
    )
    if summary_record is None:
        summary_record = PerformanceReport(
            organizational_unit_id=unit.id, year_id=year_record.id, period_id=period.id
        )
        session.add(summary_record)
    summary_record.goal_percentage = summary.get("goal")
    summary_record.objective_percentage = summary.get("objective")
    summary_record.program_percentage = summary.get("program")
    summary_record.subactivity_percentage = summary.get("subactivity")
    summary_record.absorption_percentage = summary.get("absorption") or totals.get("percentage")
    summary_record.total_budget = totals.get("budget")
    summary_record.total_realization = totals.get("realization")
    summary_record.driving_factors = notes.get("driving_factors")
    summary_record.inhibiting_factors = notes.get("inhibiting_factors")
    summary_record.follow_up = notes.get("follow_up")
    summary_record.follow_up_renja = notes.get("follow_up_renja")
    summary_record.signer_name = signer.get("name")
    summary_record.signer_id = signer.get("id")
    summary_record.report_place_date = signer.get("place_date")
    summary_record.printed_at = report.get("printed_at")
    summary_record.upload_id = upload_id
    return imported, warnings[:200]

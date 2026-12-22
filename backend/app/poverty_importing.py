"""Baca rekap DTSEN triwulanan (Excel) menjadi angka keluarga dan individu per kelurahan.

Hanya angka rekap: file yang memuat kolom data perorangan (NIK/Nama/Alamat) ditolak agar
data BNBA tidak pernah tersimpan di server.
"""

from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import select

from .importing import ensure_xlsx_archive
from .models import StuntingReport, StuntingValue
from .stunting_catalog import POVERTY_GROUPS, POVERTY_METRICS, normalize_header, normalize_name
from .stunting_importing import MAX_DATA_ROWS, ParsedTable, parse_number

_PERSONAL_HEADER = re.compile(
    r"\b(nik|nkk|no kk|nomor kk|alamat|nama (kepala|lengkap|anggota|krt|art|individu|penduduk))\b"
)
_FILENAME_DATE = re.compile(r"(?<!\d)(\d{2})[-_. ]?(\d{2})[-_. ]?(20\d{2})(?!\d)")
_UNITS = {"keluarga": "households", "individu": "persons"}
# Kelompok yang bersama-sama membentuk jumlah seluruhnya (Nonaktif di luar jumlah).
_SUMMED_GROUPS = tuple(code for code, _, _ in POVERTY_GROUPS if code != "inactive")


def guess_period(filename: str) -> dict[str, Any]:
    """Usulan tahun & triwulan dari tanggal di nama file (mis. ``11112026- Rekap ...``)."""
    match = _FILENAME_DATE.search(filename or "")
    if not match:
        return {}
    try:
        day = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
    except ValueError:
        return {}
    return {"year": day.year, "quarter": (day.month - 1) // 3 + 1, "data_date": day.isoformat()}


def _rows(file_bytes: bytes) -> list[list[Any]]:
    ensure_xlsx_archive(file_bytes)
    workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    try:
        sheets = []
        for sheet in workbook.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                if len(rows) > MAX_DATA_ROWS + 50:
                    break
                rows.append(list(row))
            sheets.append(rows)
    finally:
        workbook.close()
    # Semua lembar diperiksa karena file aslinya ikut disimpan.
    for rows in sheets:
        for row in rows:
            for value in row:
                if isinstance(value, str):
                    text = normalize_header(value)
                    if text == "nama" or (len(text) <= 60 and _PERSONAL_HEADER.search(text)):
                        raise ValueError(
                            f"File memuat kolom data perorangan ('{value.strip()[:40]}'). "
                            "Unggah hanya rekap jumlah per kelurahan; data BNBA (nama/NIK) tidak boleh diunggah."
                        )
    return sheets[0]


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _columns(header: list, sub_header: list) -> tuple[dict[str, int], list[str]]:
    """Petakan header dua baris (grup, lalu Keluarga/Individu) ke kode metrik."""
    found: dict[tuple[str, str], int] = {}
    group = ""
    for column in range(max(len(header), len(sub_header))):
        top = normalize_header(header[column] if column < len(header) else None)
        sub = normalize_header(sub_header[column] if column < len(sub_header) else None)
        if top:
            group = top
        found.setdefault((group, sub), column)
    columns, missing = {}, []
    for code, unit in (("total", "households"), ("total", "persons")):
        label = "jumlah keluarga" if unit == "households" else "jumlah individu"
        if (label, "") in found:
            columns[f"dtsen_{code}_{unit}"] = found[(label, "")]
        else:
            missing.append(label.title())
    for code, name, header_text in POVERTY_GROUPS:
        for sub, unit in _UNITS.items():
            if (header_text, sub) in found:
                columns[f"dtsen_{code}_{unit}"] = found[(header_text, sub)]
            else:
                missing.append(f"{name} ({sub.title()})")
    return columns, missing


def parse_dtsen_workbook(file_bytes: bytes) -> ParsedTable:
    """Header dua baris, satu baris per kelurahan, ditutup baris TOTAL."""
    table = ParsedTable("poverty_bnba")
    rows = _rows(file_bytes)
    header_index = next(
        (
            index for index, row in enumerate(rows[:30])
            if {"kecamatan", "kelurahan"} <= {normalize_header(value) for value in row}
        ),
        None,
    )
    if header_index is None or header_index + 1 >= len(rows):
        raise ValueError("Header tidak ditemukan. Pastikan ada kolom 'KECAMATAN' dan 'KELURAHAN'.")
    header = [normalize_header(value) for value in rows[header_index]]
    district_column, name_column = header.index("kecamatan"), header.index("kelurahan")
    columns, missing = _columns(rows[header_index], rows[header_index + 1])
    if missing:
        raise ValueError("Kolom wajib tidak ditemukan: " + "; ".join(missing[:6]) + ".")
    table.title = "Rekap DTSEN per kelurahan"

    totals_row = None
    for index in range(header_index + 2, len(rows)):
        row, line = rows[index], index + 1
        cell = lambda column: row[column] if column < len(row) else None  # noqa: E731
        district, name = _text(cell(district_column)), _text(cell(name_column))
        if any(value.upper().startswith(("TOTAL", "JUMLAH")) for value in (district, name)):
            totals_row = (line, row)
            break
        if not name:
            if any(_text(value) for value in row):
                table.warnings.append(f"Baris {line} tanpa nama kelurahan diabaikan.")
            continue
        values = {}
        for code, column in columns.items():
            try:
                number = parse_number(cell(column))
                if number is None or number < 0 or number != int(number):
                    raise ValueError
            except ValueError:
                table.errors.append(
                    f"Baris {line} ({name}), kolom {_metric_name(code)}: '{_text(cell(column))}' bukan bilangan bulat."
                )
                number = 0
            values[code] = float(number)
        # Baris semu pembatas kecamatan ("Tegal Barat", "Margadana1", "Kota Tegal"): semua nol.
        key = normalize_name(name).rstrip("0123456789")
        if not any(values.values()) and key == normalize_name(district):
            continue
        if len(table.rows) >= MAX_DATA_ROWS:
            raise ValueError(f"File memuat lebih dari {MAX_DATA_ROWS} baris data.")
        for unit, label in (("households", "keluarga"), ("persons", "individu")):
            total = values[f"dtsen_total_{unit}"]
            parts = sum(values[f"dtsen_{code}_{unit}"] for code in _SUMMED_GROUPS)
            if parts != total:
                table.errors.append(
                    f"Baris {line} ({name}): jumlah {label} {total:g}, sedangkan desil 1 s.d. 10 "
                    f"ditambah belum pemeringkatan = {parts:g}."
                )
        table.rows.append({"line": line, "name": name, "district": district, "values": values})
    if not table.rows:
        raise ValueError("Tidak ada baris data kelurahan di bawah header.")
    if totals_row is None:
        table.warnings.append("Baris TOTAL tidak ditemukan; total tidak dicek silang.")
        return table
    line, row = totals_row
    for code, column in columns.items():
        try:
            total = parse_number(row[column] if column < len(row) else None)
        except ValueError:
            continue
        computed = sum(item["values"][code] for item in table.rows)
        if total is not None and computed != total:
            table.errors.append(
                f"Baris {line} (TOTAL), kolom {_metric_name(code)}: total di file {total:g}, "
                f"jumlah baris kelurahan {computed:g}."
            )
    return table


def _metric_name(code: str) -> str:
    return next(metric.name for metric in POVERTY_METRICS if metric.code == code)


def district_warnings(table: ParsedTable, villages, districts, aliases: dict[str, int]) -> None:
    """Peringatkan bila kecamatan di file berbeda dengan master (angka ikut master)."""
    parents = {village.id: village.parent_id for village in villages}
    names = {district.id: district.name for district in districts}
    for row in table.rows:
        parent = parents.get(aliases.get(normalize_name(row["name"])))
        if parent and row["district"] and normalize_name(row["district"]) != normalize_name(names[parent]):
            table.warnings.append(
                f"Baris {row['line']}: {row['name']} tertulis di Kec. {row['district']}, "
                f"di master Kec. {names[parent]} (dipakai master)."
            )


def dtsen_summary(values_by_region: dict[int, dict[str, float]], villages, districts) -> dict[str, Any]:
    """Susun angka per kecamatan → kelurahan beserta totalnya, mengikuti urutan master."""

    def add(items):
        total: dict[str, float] = {}
        for values in items:
            for code, value in values.items():
                total[code] = total.get(code, 0) + value
        return total

    result = []
    for district in districts:
        rows = [
            {"name": village.name, "values": values_by_region[village.id]}
            for village in villages
            if village.parent_id == district.id and village.id in values_by_region
        ]
        if rows:
            result.append({"name": district.name, "values": add(row["values"] for row in rows), "villages": rows})
    return {
        "groups": [{"code": code, "name": name} for code, name, _ in POVERTY_GROUPS],
        "districts": result,
        "total": add(item["values"] for item in result),
    }


def report_values(session, report_id: int) -> dict[int, dict[str, float]]:
    """Angka tersimpan satu laporan: {region_id: {kode_metrik: nilai}}."""
    values: dict[int, dict[str, float]] = {}
    for region_id, code, value in session.execute(
        select(StuntingValue.region_id, StuntingValue.metric_code, StuntingValue.value)
        .where(StuntingValue.report_id == report_id)
    ):
        values.setdefault(region_id, {})[code] = float(value)
    return values


def quarterly_reports(session) -> list[StuntingReport]:
    """Rekap DTSEN yang berisi angka, dari triwulan terlama ke terbaru."""
    return list(session.scalars(
        select(StuntingReport)
        .where(StuntingReport.source == "poverty_bnba", StuntingReport.row_count > 0)
        .order_by(StuntingReport.year, StuntingReport.period)
    ))

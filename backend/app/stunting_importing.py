"""Baca file data stunting (Excel bulanan Dinkes, form Bangda) menjadi angka per kelurahan.

Alur sama dengan impor indikator: parse → periksa (dry-run) → terapkan, semua-atau-tidak.
Header dicari berdasarkan teks, bukan posisi kolom, agar tahan terhadap geseran kolom.
"""

from __future__ import annotations

import email
import re
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
from typing import Any

from openpyxl import load_workbook

from .importing import ensure_xlsx_archive
from .stunting_catalog import (
    BANGDA_SERVICE_METRICS,
    METRICS_BY_SOURCE,
    MONTH_NAMES,
    NUTRITION_CHECK_COLUMNS,
    NUTRITION_METRICS,
    normalize_header,
    normalize_name,
)

MAX_DATA_ROWS = 500
PERCENT_TOLERANCE = 0.0005  # 0,05 poin persen
MAX_REPORTED_ERRORS = 200


@dataclass
class ParsedTable:
    """Hasil baca satu file: angka per nama kelurahan (sebelum dicocokkan ke master)."""

    source: str
    rows: list[dict[str, Any]] = field(default_factory=list)  # {line, name, health_center, values}
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    title: str | None = None
    month: int | None = None
    year: int | None = None
    pulled_at: datetime | None = None
    totals: dict[str, float] | None = None
    checks: list[dict[str, Any]] = field(default_factory=list)  # cek silang per baris
    unknown_names: list[dict[str, Any]] = field(default_factory=list)  # {line, name} untuk "jadikan alias"


# ---------------------------------------------------------------------------
# Angka
# ---------------------------------------------------------------------------
_THOUSANDS = re.compile(r"^-?\d{1,3}([.,]\d{3})+$")
_DECIMAL = re.compile(r"^-?\d+([.,]\d+)?$")


def parse_number(value) -> float | None:
    """Angka dari sel: numerik apa adanya; teks '14.146' / '4,821' = ribuan; kosong = None."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("bukan angka")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "").replace(" ", "")
    if text in {"", "-"}:
        return None
    if text.endswith("%"):
        raise ValueError("persen tidak diharapkan")
    if _THOUSANDS.match(text):
        return float(re.sub(r"[.,]", "", text))
    if _DECIMAL.match(text):
        return float(text.replace(",", "."))
    raise ValueError("bukan angka")


def _count(value, label: str, line: int, errors: list[str]) -> float:
    try:
        number = parse_number(value)
    except ValueError:
        errors.append(f"Baris {line}, kolom {label}: '{value}' bukan angka.")
        return 0.0
    if number is None:
        return 0.0
    if number < 0:
        errors.append(f"Baris {line}, kolom {label}: nilai tidak boleh negatif.")
    elif number != int(number):
        errors.append(f"Baris {line}, kolom {label}: harus bilangan bulat ({value}).")
    return number


# ---------------------------------------------------------------------------
# Excel umum
# ---------------------------------------------------------------------------
def _xlsx_rows(file_bytes: bytes) -> list[list[Any]]:
    try:
        ensure_xlsx_archive(file_bytes)
    except ValueError as error:
        raise ValueError(f"{error} Simpan ulang file sebagai .xlsx lalu unggah lagi.") from error
    workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    try:
        sheet = workbook.worksheets[0]
        rows = []
        for index, row in enumerate(sheet.iter_rows(values_only=True)):
            if index > MAX_DATA_ROWS + 50:
                break
            rows.append(list(row))
        return rows
    finally:
        workbook.close()


def _cell_text(value) -> str:
    return "" if value is None else str(value).strip()


# ---------------------------------------------------------------------------
# Bulanan: rekap status gizi baduta (e-PPGBM)
# ---------------------------------------------------------------------------
_MONTH_LOOKUP = {name.upper(): index for index, name in enumerate(MONTH_NAMES, start=1)}
_TITLE_MONTH = re.compile(r"BULAN\s+([A-Z]+)\s+(\d{4})")
_PULLED = re.compile(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?:\D+(\d{1,2})[.:](\d{2}))?")


def _parse_title(text: str, table: ParsedTable) -> None:
    upper = text.upper()
    match = _TITLE_MONTH.search(upper)
    if match and match.group(1) in _MONTH_LOOKUP:
        table.month = _MONTH_LOOKUP[match.group(1)]
        table.year = int(match.group(2))
    if "TARIKAN" in upper:
        pulled = _PULLED.search(upper[upper.index("TARIKAN"):])
        if pulled:
            day, month, year, hour, minute = pulled.groups()
            try:
                table.pulled_at = datetime(
                    int(year), int(month), int(day), int(hour or 0), int(minute or 0)
                )
            except ValueError:
                pass


def parse_nutrition_workbook(file_bytes: bytes) -> ParsedTable:
    """Baca rekap status gizi baduta: header 2 baris (grup + sub), data s.d. baris JUMLAH."""
    table = ParsedTable("nutrition_monthly")
    rows = _xlsx_rows(file_bytes)

    header_index = None
    for index, row in enumerate(rows[:30]):
        texts = [normalize_header(value) for value in row]
        if "puskesmas" in texts and any("kelurahan" in text or text == "desa" for text in texts):
            header_index = index
            break
        joined = " ".join(_cell_text(value) for value in row)
        if joined and table.title is None and "BULAN" in joined.upper():
            table.title = re.sub(r"\s+", " ", joined).strip()
            _parse_title(joined, table)
    if header_index is None:
        raise ValueError(
            "Header tidak ditemukan. Pastikan ada baris berisi kolom 'PUSKESMAS' dan 'Desa/Kelurahan'."
        )
    header = rows[header_index]
    sub_header = rows[header_index + 1] if header_index + 1 < len(rows) else []
    width = max(len(header), len(sub_header))

    columns: dict[str, int] = {}
    group = ""
    for column in range(width):
        top = normalize_header(header[column] if column < len(header) else None)
        sub = normalize_header(sub_header[column] if column < len(sub_header) else None)
        if top:
            group = top
        if sub:
            key = f"{group}|{sub}"
        elif top:
            key, group = f"|{top}", ""
        else:
            continue
        columns.setdefault(key, column)

    def find(name: str) -> int | None:
        return next((index for key, index in columns.items() if key.endswith(f"|{name}") or key == name), None)

    name_column = next(
        (index for key, index in columns.items() if "kelurahan" in key or key == "|desa"), None
    )
    health_center_column = find("puskesmas")
    metric_columns: dict[str, int] = {}
    missing = []
    for metric in NUTRITION_METRICS:
        column = next((columns[key] for key in metric.headers if key in columns), None)
        if column is None:
            missing.append(f"{metric.group + ' ' if metric.group else ''}{metric.name}")
        else:
            metric_columns[metric.code] = column
    if missing:
        raise ValueError("Kolom wajib tidak ditemukan: " + "; ".join(missing) + ".")
    check_columns = {key: columns[key] for key in NUTRITION_CHECK_COLUMNS if key in columns}

    totals_row = None
    data_start = header_index + 2
    for index in range(data_start, len(rows)):
        row = rows[index]
        line = index + 1
        cells = [_cell_text(value) for value in row[:4]]
        if any(cell.upper().startswith(("JUMLAH", "TOTAL")) for cell in cells):
            totals_row = (line, row)
            break
        name = _cell_text(row[name_column]) if name_column < len(row) else ""
        if not name:
            if any(_cell_text(value) for value in row):
                table.warnings.append(f"Baris {line} tanpa nama kelurahan diabaikan.")
            continue
        if len(table.rows) >= MAX_DATA_ROWS:
            raise ValueError(f"File memuat lebih dari {MAX_DATA_ROWS} baris data.")
        values = {
            code: _count(row[column] if column < len(row) else None, code, line, table.errors)
            for code, column in metric_columns.items()
        }
        table.rows.append(
            {
                "line": line,
                "name": name,
                "health_center": _cell_text(row[health_center_column])
                if health_center_column is not None and health_center_column < len(row)
                else "",
                "values": values,
            }
        )
        _cross_check(line, name, row, values, check_columns, table)
    if not table.rows:
        raise ValueError("Tidak ada baris data kelurahan di bawah header.")
    if totals_row is None:
        table.warnings.append("Baris JUMLAH tidak ditemukan; total tidak dicek silang.")
    else:
        line, row = totals_row
        totals = {}
        for code, column in metric_columns.items():
            try:
                number = parse_number(row[column] if column < len(row) else None)
            except ValueError:
                continue
            if number is not None:
                totals[code] = number
        table.totals = totals
        for code, total in totals.items():
            computed = sum(item["values"][code] for item in table.rows)
            if abs(computed - total) > 0.5:
                table.errors.append(
                    f"Baris {line} (JUMLAH), kolom {code}: total di file {total:g}, "
                    f"jumlah baris kelurahan {computed:g}."
                )
    return table


def _cross_check(line, name, row, values, check_columns, table: ParsedTable) -> None:
    for key, column in check_columns.items():
        raw = row[column] if column < len(row) else None
        try:
            in_file = parse_number(raw)
        except ValueError:
            continue
        if in_file is None:
            continue
        rule = NUTRITION_CHECK_COLUMNS[key]
        label = key.strip("|")
        if rule[0] == "sum":
            computed = sum(values[code] for code in rule[1])
            if abs(computed - in_file) > 0.5:
                table.errors.append(
                    f"Baris {line} ({name}), kolom {label}: di file {in_file:g}, "
                    f"hasil hitung {computed:g}."
                )
            continue
        if rule[0] == "ratio":
            numerator, denominator = values[rule[1]], values[rule[2]]
        else:
            numerator, denominator = sum(values[code] for code in rule[1]), values["measured"]
        if not denominator:
            continue
        computed = numerator / denominator
        fraction = in_file / 100 if in_file > 1.0001 else in_file
        if abs(computed - fraction) > PERCENT_TOLERANCE:
            table.errors.append(
                f"Baris {line} ({name}), kolom {label}: di file {fraction * 100:.2f}%, "
                f"hasil hitung {computed * 100:.2f}%."
            )


# ---------------------------------------------------------------------------
# Semesteran: form e-Monev Aksi Konvergensi Bangda (Excel ekspor, HTML, atau MHTML)
# ---------------------------------------------------------------------------
_NAME_HEADERS = {"nama desa", "desa", "nama desa/kelurahan", "desa/kelurahan", "kelurahan", "nama kelurahan"}
_IGNORED_HEADERS = {"no", "action", "aksi", "status", "keterangan"}
_NUMBER_PREFIX = re.compile(r"^(\d{2})\s*\D")


def _html_rows(file_bytes: bytes) -> list[list[list[str]]]:
    """Semua tabel di dokumen HTML/MHTML sebagai daftar baris teks."""
    from lxml import html as lxml_html

    payload = file_bytes
    head = file_bytes[:4096].lower()
    if b"mime-version" in head or b"multipart/related" in head:
        message = email.message_from_bytes(file_bytes)
        part = next(
            (item for item in message.walk() if item.get_content_type() == "text/html"),
            None,
        )
        if part is None:
            raise ValueError("File MHTML tidak memuat halaman HTML.")
        payload = part.get_payload(decode=True) or b""
    try:
        document = lxml_html.fromstring(payload)
    except Exception as error:  # lxml melempar beberapa jenis galat parser
        raise ValueError("File HTML tidak dapat dibaca.") from error
    tables = []
    for table in document.xpath("//table"):
        rows = []
        for tr in table.xpath(".//tr"):
            cells = [" ".join(cell.text_content().split()) for cell in tr.xpath("./th|./td")]
            if cells:
                rows.append(cells)
        tables.append(rows)
    return tables


def _detect_kind(file_bytes: bytes, filename: str) -> str:
    lower = filename.lower()
    if file_bytes[:2] == b"PK":
        return "xlsx"
    if file_bytes[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError("Format .xls lama tidak didukung. Simpan ulang sebagai .xlsx lalu unggah lagi.")
    if lower.endswith((".mhtml", ".mht", ".html", ".htm")):
        return "html"
    raise ValueError("File harus Excel (.xlsx) atau halaman simpanan Bangda (.mhtml/.html).")


def _header_match(source: str, header_text: str) -> str | None:
    normalized = normalize_header(header_text)
    if source == "bangda_services":
        match = _NUMBER_PREFIX.match(normalized + " ")
        if match:
            number = match.group(1)
            return next((m.code for m in BANGDA_SERVICE_METRICS if m.number == number), None)
        return None
    for metric in METRICS_BY_SOURCE[source]:
        if normalized in metric.headers:
            return metric.code
    return None


def _bangda_table(file_bytes: bytes, filename: str) -> tuple[list[list[Any]], int]:
    """Tabel Bangda (baris + indeks header): yang header-nya memuat 'Nama Desa' dan barisnya terbanyak."""
    kind = _detect_kind(file_bytes, filename)
    candidates = [_xlsx_rows(file_bytes)] if kind == "xlsx" else _html_rows(file_bytes)
    best = None
    for rows in candidates:
        for index, row in enumerate(rows[:30]):
            texts = [normalize_header(value) for value in row]
            if any(text in _NAME_HEADERS for text in texts):
                data_rows = len(rows) - index - 1
                if best is None or data_rows > best[2]:
                    best = (rows, index, data_rows)
                break
    if best is None:
        raise ValueError("Tabel dengan kolom 'Nama Desa' tidak ditemukan di file.")
    return best[0], best[1]


def guess_source(file_bytes: bytes, filename: str) -> dict[str, Any]:
    """Tebak jenis data dari isi file untuk form unggah (tanpa menyimpan apa pun).

    Rekap bulanan dikenali dari header PUSKESMAS + Desa/Kelurahan (bulan/tahun dari judul);
    form Bangda dari jumlah kolom yang cocok dengan katalog tiap form.
    """
    if file_bytes[:2] == b"PK":
        try:
            table = parse_nutrition_workbook(file_bytes)
        except ValueError:
            table = None
        if table is not None:
            return {"source": "nutrition_monthly", "year": table.year, "month": table.month, "title": table.title}
    rows, header_index = _bangda_table(file_bytes, filename)
    scores = {}
    for source in ("bangda_targets", "bangda_support", "bangda_services"):
        scores[source] = sum(
            1 for value in rows[header_index] if _header_match(source, _cell_text(value)) is not None
        )
    best = max(scores, key=scores.get)
    if not scores[best]:
        raise ValueError("Jenis form tidak dikenali dari kolom file. Pilih jenis data secara manual.")
    return {"source": best, "matched_columns": scores[best]}


def parse_bangda_file(file_bytes: bytes, filename: str, source: str) -> ParsedTable:
    """Baca satu form Bangda. Tabel dipilih yang header-nya memuat 'Nama Desa' dan punya data."""
    table = ParsedTable(source)
    rows, header_index = _bangda_table(file_bytes, filename)
    header = rows[header_index]

    name_column = next(
        index for index, value in enumerate(header) if normalize_header(value) in _NAME_HEADERS
    )
    metric_columns: dict[str, int] = {}
    for index, value in enumerate(header):
        text = normalize_header(value)
        if index == name_column or not text or text in _IGNORED_HEADERS:
            continue
        code = _header_match(source, _cell_text(value))
        if code is None:
            table.warnings.append(f"Kolom '{_cell_text(value)[:60]}' tidak dikenal, diabaikan.")
        elif code in metric_columns:
            table.errors.append(f"Kolom untuk '{code}' muncul dua kali.")
        else:
            metric_columns[code] = index
    expected = {metric.code for metric in METRICS_BY_SOURCE[source]}
    if not metric_columns:
        raise ValueError(
            "Tidak ada kolom yang dikenali untuk jenis form ini. Pastikan jenis form yang dipilih sesuai isi file."
        )
    missing = expected - set(metric_columns)
    if missing:
        names = [metric.name for metric in METRICS_BY_SOURCE[source] if metric.code in missing]
        table.warnings.append(f"{len(missing)} kolom tidak ada di file: " + "; ".join(names[:10]) + ".")

    for index in range(header_index + 1, len(rows)):
        row = rows[index]
        line = index + 1
        name = _cell_text(row[name_column]) if name_column < len(row) else ""
        if not name or normalize_header(name) in _NAME_HEADERS:
            continue
        if name.upper().startswith(("JUMLAH", "TOTAL")):
            continue
        if len(table.rows) >= MAX_DATA_ROWS:
            raise ValueError(f"File memuat lebih dari {MAX_DATA_ROWS} baris data.")
        values = {
            code: _count(row[column] if column < len(row) else None, code, line, table.errors)
            for code, column in metric_columns.items()
        }
        table.rows.append({"line": line, "name": name, "health_center": "", "values": values})
    if not table.rows:
        raise ValueError("Tidak ada baris data kelurahan di tabel.")
    return table


# ---------------------------------------------------------------------------
# Pencocokan kelurahan
# ---------------------------------------------------------------------------
def match_villages(table: ParsedTable, villages, aliases: dict[str, int], district_id: int | None):
    """Cocokkan nama baris ke kelurahan master. Mengembalikan {region_id: values}."""
    by_id = {village.id: village for village in villages}
    matched: dict[int, dict[str, float]] = {}
    for row in table.rows:
        region_id = aliases.get(normalize_name(row["name"]))
        if region_id is None or region_id not in by_id:
            table.unknown_names.append({"line": row["line"], "name": row["name"]})
            table.errors.append(
                f"Baris {row['line']}: kelurahan '{row['name']}' tidak dikenal. "
                "Tambahkan alias di bagian Wilayah, lalu periksa lagi."
            )
            continue
        village = by_id[region_id]
        if region_id in matched:
            table.errors.append(f"Baris {row['line']}: kelurahan {village.name} muncul dua kali.")
            continue
        if district_id is not None and village.parent_id != district_id:
            table.errors.append(
                f"Baris {row['line']}: kelurahan {village.name} bukan bagian dari kecamatan yang dipilih."
            )
            continue
        health_center = row.get("health_center") or ""
        if (
            health_center
            and village.health_center
            and normalize_name(health_center) != normalize_name(village.health_center)
        ):
            table.warnings.append(
                f"Baris {row['line']}: puskesmas di file '{health_center}', di master "
                f"'{village.health_center}' (master tidak diubah)."
            )
        matched[region_id] = row["values"]
    expected = [village for village in villages if district_id is None or village.parent_id == district_id]
    absent = [village.name for village in expected if village.id not in matched]
    if absent and matched:
        table.warnings.append(
            f"{len(absent)} kelurahan tidak ada di file: " + ", ".join(absent[:10]) + "."
        )
    return matched

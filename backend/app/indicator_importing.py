"""Template dan impor Excel indikator pembangunan untuk satu dokumen (jenis tagging).

Format sheet "Indikator" (baris 1 = header):
  Kode Indikator*, Nama Indikator*, Satuan*, Tingkat*, Polaritas, Kode Perangkat Daerah,
  Kode Program, Kelompok, Urutan, Definisi Operasional, Sumber Data,
  Capaian <tahun awal - 1> (baseline), lalu Target <tahun> dan Capaian <tahun> per tahun dokumen.

Sel nilai kosong = tidak diubah; "-" = hapus nilai yang tersimpan. Impor bersifat
semua-atau-tidak-sama-sekali: satu galat membatalkan seluruh perubahan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .importing import ensure_xlsx_archive
from .models import (
    INDICATOR_LEVELS,
    INDICATOR_POLARITIES,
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

SHEET_NAME = "Indikator"
META_SHEET = "_meta"
LIST_SHEET = "Daftar"
MAX_INDICATOR_ROWS = 5000
CLEAR_MARKER = "-"
VALUE_LIMIT = Decimal("1e16")
NUMBER_PATTERN = re.compile(r"^-?\d+([.,]\d+)?$")
NUMERIC_CHARS_PATTERN = re.compile(r"^[-\d.,\s]+$")
YEAR_HEADER_PATTERN = re.compile(r"^(target|capaian)\s+(\d{4})$")

BASE_HEADERS = (
    ("code", "Kode Indikator", True),
    ("name", "Nama Indikator", True),
    ("unit", "Satuan", True),
    ("level", "Tingkat", True),
    ("polarity", "Polaritas", False),
    ("department_code", "Kode Perangkat Daerah", False),
    ("program_code", "Kode Program", False),
    ("group_label", "Kelompok", False),
    ("sort_order", "Urutan", False),
    ("definition", "Definisi Operasional", False),
    ("data_source", "Sumber Data", False),
)
LEVEL_ALIASES = {
    "daerah": "daerah",
    "perangkat daerah": "perangkat_daerah",
    "perangkat_daerah": "perangkat_daerah",
    "pd": "perangkat_daerah",
    "program": "program",
}
TEXT_LIMITS = {"code": 50, "name": 500, "group_label": 500, "data_source": 500, "definition": 5000}


FORMULA_PREFIXES = ("=", "+", "-", "@")


def excel_safe(value):
    """Cegah teks tersimpan ditafsirkan sebagai rumus saat template dibuka.

    Sama dengan ``routes.excel_helpers.excel_safe``; disalin agar modul ini tidak
    mengimpor paket routes (impor melingkar).
    """
    if isinstance(value, str) and value.lstrip().startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _normalize_header(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _cell_text(value: Any) -> str | None:
    """Teks sel tanpa spasi tepi; apostrof pelindung rumus dari ekspor dibuang."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    if len(text) > 1 and text[0] == "'" and text[1] in "=+-@":
        text = text[1:]
    return text or None


def _value_json(value: Decimal | None):
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------


def _latest_masters(session: Session, model) -> list[tuple[str, str]]:
    rows = session.execute(
        select(model.code, model.name)
        .join(Year, Year.id == model.year_id)
        .order_by(model.code, Year.name.desc())
    ).all()
    result: dict[str, str] = {}
    for code, name in rows:
        result.setdefault(code, name)
    return list(result.items())


def _document_years(tagging_type: IndicatorTaggingType) -> list[int]:
    return list(range(tagging_type.year_start, tagging_type.year_end + 1))


def template_headers(tagging_type: IndicatorTaggingType) -> list[str]:
    headers = [label for _, label, _ in BASE_HEADERS]
    headers.append(f"Capaian {tagging_type.year_start - 1}")
    for year in _document_years(tagging_type):
        headers += [f"Target {year}", f"Capaian {year}"]
    return headers


def build_indicator_template(
    session: Session, tagging_type: IndicatorTaggingType, filled: bool
) -> bytes:
    """Buat workbook template; versi terisi memuat indikator yang sudah ditag."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = SHEET_NAME
    headers = template_headers(tagging_type)
    sheet.append(headers)
    required = {label for _, label, needed in BASE_HEADERS if needed}
    for index, header in enumerate(headers, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.font = Font(bold=True, color="FFFFFF")
        is_value = index > len(BASE_HEADERS)
        color = "1F6FB2" if header in required else ("2E7D4F" if is_value else "5B6B82")
        cell.fill = PatternFill("solid", fgColor=color)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        width = 14 if is_value else {1: 16, 2: 48, 10: 40, 11: 24}.get(index, 18)
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "C2"
    sheet.row_dimensions[1].height = 32

    if filled:
        indicators = session.scalars(
            select(DevelopmentIndicator)
            .join(IndicatorTagging)
            .where(IndicatorTagging.tagging_type_id == tagging_type.id)
            .options(
                selectinload(DevelopmentIndicator.unit),
                selectinload(DevelopmentIndicator.taggings),
                selectinload(DevelopmentIndicator.targets),
                selectinload(DevelopmentIndicator.achievements),
            )
        ).all()
        def sort_key(item):
            tagging = next(t for t in item.taggings if t.tagging_type_id == tagging_type.id)
            return (tagging.sort_order, item.code)

        for item in sorted(indicators, key=sort_key):
            tagging = next(t for t in item.taggings if t.tagging_type_id == tagging_type.id)
            targets = {
                row.year: row for row in item.targets if row.tagging_type_id == tagging_type.id
            }
            achievements = {row.year: row for row in item.achievements}

            def stored(row):
                if row is None:
                    return None
                return _value_json(row.value) if row.value is not None else excel_safe(row.text_value)

            values = [
                excel_safe(item.code), excel_safe(item.name), excel_safe(item.unit.name),
                item.level, item.polarity, item.department_code, item.program_code,
                excel_safe(tagging.group_label), tagging.sort_order,
                excel_safe(item.definition), excel_safe(item.data_source),
                stored(achievements.get(tagging_type.year_start - 1)),
            ]
            for year in _document_years(tagging_type):
                values += [stored(targets.get(year)), stored(achievements.get(year))]
            sheet.append(values)

    # Daftar pilihan untuk validasi (sheet tersembunyi agar tidak terkena batas 255 karakter).
    lists = workbook.create_sheet(LIST_SHEET)
    lists.append(["Satuan", "Kode Perangkat Daerah", "Nama Perangkat Daerah", "Kode Program", "Nama Program"])
    units = session.scalars(select(Unit.name).order_by(func.lower(Unit.name))).all()
    departments = _latest_masters(session, Department)
    programs = _latest_masters(session, Program)
    for index in range(max(len(units), len(departments), len(programs))):
        lists.append([
            excel_safe(units[index]) if index < len(units) else None,
            *(departments[index] if index < len(departments) else (None, None)),
            *(programs[index] if index < len(programs) else (None, None)),
        ])
    for column, width in zip("ABCDE", (24, 26, 48, 14, 60)):
        lists.column_dimensions[column].width = width
    lists.sheet_state = "hidden"

    last_row = MAX_INDICATOR_ROWS + 1
    validations = [
        ("C", f"{LIST_SHEET}!$A$2:$A${max(len(units), 1) + 1}", "Pilih satuan dari katalog."),
        ("D", '"' + ",".join(INDICATOR_LEVELS) + '"', "daerah, perangkat_daerah, atau program."),
        ("E", '"' + ",".join(INDICATOR_POLARITIES) + '"', "positif, negatif, atau netral."),
        ("F", f"{LIST_SHEET}!$B$2:$B${max(len(departments), 1) + 1}", "Kode perangkat daerah dari master."),
        ("G", f"{LIST_SHEET}!$D$2:$D${max(len(programs), 1) + 1}", "Kode program dari master."),
    ]
    for column, formula, message in validations:
        validation = DataValidation(
            type="list", formula1=formula, allow_blank=True,
            showErrorMessage=True, showInputMessage=True,
        )
        validation.error = message
        validation.errorTitle = "Isian tidak valid"
        validation.prompt = message
        validation.add(f"{column}2:{column}{last_row}")
        sheet.add_data_validation(validation)

    meta = workbook.create_sheet(META_SHEET)
    meta.append(["kode_dokumen", tagging_type.code])
    meta.sheet_state = "hidden"

    guide = workbook.create_sheet("Petunjuk")
    reference = tagging_type.reference
    lines = [
        f"Template indikator untuk dokumen {tagging_type.code} — {tagging_type.name} "
        f"({tagging_type.year_start}–{tagging_type.year_end}).",
        "Unggah kembali file ini lewat Admin > Indikator Pembangunan > Impor Excel, "
        "pilih dokumen yang sama, klik Periksa, lalu Terapkan.",
        "",
        "Kolom biru wajib diisi: Kode Indikator, Nama Indikator, Satuan, Tingkat.",
        "Kode Indikator adalah kunci: kode yang sudah ada akan diperbarui, kode baru akan ditambahkan.",
        "Tingkat: daerah, perangkat_daerah (wajib Kode Perangkat Daerah), atau program (wajib Kode Program).",
        "Polaritas: positif (makin tinggi makin baik, bawaan), negatif (makin rendah makin baik), atau netral (informasi, tidak dinilai).",
        "Satuan, kode perangkat daerah, dan kode program harus sesuai data master (lihat dropdown).",
        "Kelompok: label pengelompokan di dokumen ini, mis. 'Misi 1 / Sasaran 1.2'. Urutan: angka urut tampil.",
        "",
        "Kolom hijau berisi nilai. Capaian berlaku untuk semua dokumen (satu angka per tahun);"
        f" kolom Capaian {tagging_type.year_start - 1} adalah baseline.",
        "Isi angka sebagai angka (desimal boleh). Teks seperti 'Meningkat' juga boleh.",
        "Sel nilai KOSONG berarti tidak diubah. Ketik tanda minus saja (-) untuk menghapus nilai yang tersimpan.",
        "",
        "Bila ada satu saja galat, tidak ada data yang diubah; perbaiki baris yang disebut lalu unggah lagi.",
        "Ukuran file maksimal 5 MB; maksimal 5.000 baris indikator.",
    ]
    if reference is not None:
        lines.insert(
            11,
            f"Target kosong di dokumen ini mengikuti dokumen acuan {reference.code}.",
        )
    if tagging_type.department_code:
        lines.insert(
            6,
            f"Dokumen ini milik perangkat daerah {tagging_type.department_code}; "
            "Kode Perangkat Daerah yang kosong otomatis diisi kode itu.",
        )
    for line in lines:
        guide.append([line])
    guide.column_dimensions["A"].width = 120
    guide["A1"].font = Font(bold=True)

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


# ---------------------------------------------------------------------------
# Baca workbook
# ---------------------------------------------------------------------------


@dataclass
class ParsedValue:
    """Nilai sel: kosong (tidak diubah), hapus, angka, atau teks."""

    action: str  # "skip" | "clear" | "set"
    value: Decimal | None = None
    text_value: str | None = None


@dataclass
class ParsedRow:
    row_number: int
    fields: dict[str, Any]
    targets: dict[int, ParsedValue] = field(default_factory=dict)
    achievements: dict[int, ParsedValue] = field(default_factory=dict)


def _parse_value(raw: Any) -> ParsedValue:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return ParsedValue("skip")
    if isinstance(raw, bool):
        raise ValueError("bukan angka atau teks yang valid")
    if isinstance(raw, (int, float, Decimal)):
        number = Decimal(str(raw))
    else:
        text = _cell_text(raw)
        if text == CLEAR_MARKER:
            return ParsedValue("clear")
        if NUMBER_PATTERN.match(text):
            number = Decimal(text.replace(",", "."))
        elif NUMERIC_CHARS_PATTERN.match(text):
            raise ValueError(f"angka '{text}' tidak valid (tanpa pemisah ribuan)")
        else:
            if len(text) > 500:
                raise ValueError("teks nilai maksimal 500 karakter")
            return ParsedValue("set", text_value=text)
    if not number.is_finite() or abs(number) >= VALUE_LIMIT:
        raise ValueError("angka di luar batas")
    return ParsedValue("set", value=number.quantize(Decimal("0.0001")))


def parse_indicator_workbook(
    file_bytes: bytes, tagging_type: IndicatorTaggingType
) -> tuple[list[ParsedRow], list[str]]:
    """Baca sheet Indikator; kembalikan baris dan daftar galat (baris/kolom)."""
    ensure_xlsx_archive(file_bytes)
    try:
        workbook = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as error:  # noqa: BLE001 - openpyxl melempar banyak jenis galat
        raise ValueError("File Excel tidak dapat dibaca.") from error
    try:
        if META_SHEET in workbook.sheetnames:
            meta = {
                str(row[0]).strip(): row[1]
                for row in workbook[META_SHEET].iter_rows(min_row=1, max_col=2, values_only=True)
                if row and row[0]
            }
            code = _cell_text(meta.get("kode_dokumen"))
            if code and code.casefold() != tagging_type.code.casefold():
                raise ValueError(
                    f"Template ini untuk dokumen {code}, bukan {tagging_type.code}. "
                    "Pilih dokumen yang sesuai atau unduh template yang benar."
                )
        if SHEET_NAME not in workbook.sheetnames:
            raise ValueError(f"Sheet '{SHEET_NAME}' tidak ditemukan. Gunakan template dari halaman admin.")
        rows_iter = workbook[SHEET_NAME].iter_rows(values_only=True)
        header_row = next(rows_iter, None)
        if header_row is None:
            raise ValueError("Sheet Indikator kosong.")

        columns: dict[str, int] = {}
        value_columns: list[tuple[int, str, int]] = []
        base_by_label = {_normalize_header(label): key for key, label, _ in BASE_HEADERS}
        allowed_years = set(_document_years(tagging_type))
        baseline_year = tagging_type.year_start - 1
        errors: list[str] = []
        for index, header in enumerate(header_row):
            normalized = _normalize_header(header)
            if not normalized:
                continue
            if normalized in base_by_label:
                columns.setdefault(base_by_label[normalized], index)
                continue
            match = YEAR_HEADER_PATTERN.match(normalized)
            if match:
                kind, year = match.group(1), int(match.group(2))
                if year not in allowed_years and not (kind == "capaian" and year == baseline_year):
                    errors.append(
                        f"Kolom '{header}': tahun {year} di luar masa berlaku {tagging_type.code} "
                        f"({tagging_type.year_start}–{tagging_type.year_end})."
                    )
                    continue
                value_columns.append((index, kind, year))
        missing = [label for key, label, needed in BASE_HEADERS if needed and key not in columns]
        if missing:
            raise ValueError("Kolom wajib tidak ditemukan: " + ", ".join(missing) + ".")

        rows: list[ParsedRow] = []
        for row_number, raw in enumerate(rows_iter, start=2):
            if raw is None or all(value is None or str(value).strip() == "" for value in raw):
                continue
            if len(rows) >= MAX_INDICATOR_ROWS:
                raise ValueError(f"Maksimal {MAX_INDICATOR_ROWS:,} baris indikator.".replace(",", "."))

            def cell(index):
                return raw[index] if index is not None and index < len(raw) else None

            fields: dict[str, Any] = {}
            row_errors: list[str] = []
            for key, label, _ in BASE_HEADERS:
                if key == "sort_order":
                    continue
                text = _cell_text(cell(columns.get(key)))
                limit = TEXT_LIMITS.get(key, 200)
                if text and len(text) > limit:
                    row_errors.append(f"{label} maksimal {limit} karakter")
                fields[key] = text
            sort_raw = cell(columns.get("sort_order"))
            if sort_raw is None or str(sort_raw).strip() == "":
                fields["sort_order"] = None
            else:
                try:
                    number = Decimal(str(sort_raw).strip())
                    if number != number.to_integral_value() or abs(number) > 1_000_000:
                        raise InvalidOperation
                    fields["sort_order"] = int(number)
                except InvalidOperation:
                    row_errors.append("Urutan harus bilangan bulat")

            parsed = ParsedRow(row_number=row_number, fields=fields)
            for index, kind, year in value_columns:
                try:
                    value = _parse_value(cell(index))
                except ValueError as error:
                    row_errors.append(f"{kind.title()} {year}: {error}")
                    continue
                (parsed.targets if kind == "target" else parsed.achievements)[year] = value
            for message in row_errors:
                errors.append(f"Baris {row_number}: {message}.")
            rows.append(parsed)
        if not rows and not errors:
            raise ValueError("Tidak ada baris indikator di sheet Indikator.")
        return rows, errors
    finally:
        workbook.close()


# ---------------------------------------------------------------------------
# Terapkan
# ---------------------------------------------------------------------------


def _apply_value(collection, existing, parsed: ParsedValue, factory, counter: dict, key: str):
    if parsed.action == "skip":
        return
    if parsed.action == "clear":
        if existing is not None:
            collection.remove(existing)
            counter[f"{key}_cleared"] += 1
        return
    if existing is None:
        collection.append(factory(parsed))
        counter[f"{key}_set"] += 1
    elif existing.value != parsed.value or existing.text_value != parsed.text_value:
        existing.value = parsed.value
        existing.text_value = parsed.text_value
        counter[f"{key}_set"] += 1


def import_indicator_rows(
    session: Session, tagging_type: IndicatorTaggingType, rows: list[ParsedRow], errors: list[str]
) -> dict[str, Any]:
    """Validasi lalu terapkan baris ke sesi (pemanggil yang commit/rollback).

    Mengembalikan ringkasan; bila ada galat, sesi tidak diubah.
    """
    units = {
        name.casefold(): unit_id
        for unit_id, name in session.execute(select(Unit.id, Unit.name)).all()
    }
    departments = {code for (code,) in session.execute(select(Department.code).distinct())}
    programs = {code for (code,) in session.execute(select(Program.code).distinct())}
    seen: dict[str, int] = {}
    prepared = []
    for row in rows:
        fields = row.fields
        problems = []
        code = fields["code"]
        if not code:
            problems.append("Kode Indikator wajib diisi")
        elif code.casefold() in seen:
            problems.append(f"Kode {code} dobel dengan baris {seen[code.casefold()]}")
        else:
            seen[code.casefold()] = row.row_number
        if not fields["name"]:
            problems.append("Nama Indikator wajib diisi")
        unit_id = units.get((fields["unit"] or "").casefold())
        if unit_id is None:
            problems.append(
                f"Satuan '{fields['unit']}' tidak ada di katalog" if fields["unit"] else "Satuan wajib diisi"
            )
        level = LEVEL_ALIASES.get((fields["level"] or "").casefold())
        if level is None:
            problems.append("Tingkat harus daerah, perangkat_daerah, atau program")
        polarity = (fields["polarity"] or "positif").casefold()
        if polarity not in INDICATOR_POLARITIES:
            problems.append("Polaritas harus positif, negatif, atau netral")
        department_code = fields["department_code"] or tagging_type.department_code
        program_code = fields["program_code"]
        if department_code and department_code not in departments:
            problems.append(f"Kode Perangkat Daerah {department_code} tidak ada di master")
        if program_code and program_code not in programs:
            problems.append(f"Kode Program {program_code} tidak ada di master")
        if level == "perangkat_daerah" and not department_code:
            problems.append("Tingkat perangkat_daerah wajib Kode Perangkat Daerah")
        if level == "program" and not program_code:
            problems.append("Tingkat program wajib Kode Program")
        for message in problems:
            errors.append(f"Baris {row.row_number}: {message}.")
        prepared.append((row, {
            "code": code,
            "name": fields["name"],
            "unit_id": unit_id,
            "level": level,
            "polarity": polarity,
            "department_code": department_code,
            "program_code": program_code if level == "program" else program_code,
            "definition": fields["definition"],
            "data_source": fields["data_source"],
        }))

    summary = {
        "rows": len(rows),
        "indicators_created": 0,
        "indicators_updated": 0,
        "taggings_added": 0,
        "target_set": 0,
        "target_cleared": 0,
        "achievement_set": 0,
        "achievement_cleared": 0,
    }
    if errors:
        return summary

    existing = {
        item.code.casefold(): item
        for item in session.scalars(
            select(DevelopmentIndicator).options(
                selectinload(DevelopmentIndicator.taggings),
                selectinload(DevelopmentIndicator.targets),
                selectinload(DevelopmentIndicator.achievements),
            )
        ).all()
    }
    for row, values in prepared:
        item = existing.get(values["code"].casefold())
        if item is None:
            item = DevelopmentIndicator(**values)
            session.add(item)
            summary["indicators_created"] += 1
        else:
            changed = False
            for key, value in values.items():
                if key == "code":
                    continue
                if getattr(item, key) != value:
                    setattr(item, key, value)
                    changed = True
            if changed:
                summary["indicators_updated"] += 1

        tagging = next(
            (t for t in item.taggings if t.tagging_type_id == tagging_type.id), None
        )
        if tagging is None:
            tagging = IndicatorTagging(tagging_type=tagging_type, sort_order=0)
            item.taggings.append(tagging)
            summary["taggings_added"] += 1
        if row.fields["group_label"] is not None:
            tagging.group_label = row.fields["group_label"]
        if row.fields["sort_order"] is not None:
            tagging.sort_order = row.fields["sort_order"]

        targets = {t.year: t for t in item.targets if t.tagging_type_id == tagging_type.id}
        for year, parsed in row.targets.items():
            _apply_value(
                item.targets, targets.get(year), parsed,
                lambda p, year=year: IndicatorTarget(
                    tagging_type=tagging_type, year=year, value=p.value, text_value=p.text_value
                ),
                summary, "target",
            )
        achievements = {a.year: a for a in item.achievements}
        for year, parsed in row.achievements.items():
            _apply_value(
                item.achievements, achievements.get(year), parsed,
                lambda p, year=year: IndicatorAchievement(
                    year=year, value=p.value, text_value=p.text_value
                ),
                summary, "achievement",
            )
    session.flush()
    return summary

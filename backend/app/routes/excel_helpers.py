"""Helper bersama untuk file Excel ekspor (dipakai rute publik dan admin)."""

import re

from openpyxl.worksheet.worksheet import Worksheet

FORMULA_PREFIXES = ("=", "+", "-", "@")
MAX_SHEET_TITLE = 31


def excel_safe(value):
    """Cegah sel Excel menafsirkan teks tak tepercaya sebagai rumus."""
    if isinstance(value, str) and value.lstrip().startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


def safe_sheet_title(value: str, used: set[str], fallback: str = "Sub Unit") -> str:
    """Buat judul sheet unik sesuai batasan nama Excel (31 karakter, tanpa \\/*?:[])."""
    base = re.sub(r"[\\/*?:\[\]]", "_", value).strip("'")[:MAX_SHEET_TITLE] or fallback
    title = base
    suffix = 2
    while title.casefold() in used:
        ending = f" ({suffix})"
        title = f"{base[:MAX_SHEET_TITLE - len(ending)]}{ending}"
        suffix += 1
    used.add(title.casefold())
    return title


def format_export_sheet(worksheet: Worksheet, freeze_panes: str = "A2") -> None:
    """Terapkan freeze, filter, dan lebar kolom (12–60) yang seragam."""
    worksheet.freeze_panes = freeze_panes
    worksheet.auto_filter.ref = worksheet.dimensions
    for column in worksheet.columns:
        width = min(
            max(max(len(str(cell.value or "")) for cell in column) + 2, 12),
            60,
        )
        worksheet.column_dimensions[column[0].column_letter].width = width

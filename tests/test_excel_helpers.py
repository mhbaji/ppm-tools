"""Helper ekspor Excel bersama (excel_helpers)."""

from openpyxl import Workbook

from app.routes.excel_helpers import excel_safe, format_export_sheet, safe_sheet_title


def test_excel_safe_neutralizes_formulas():
    assert excel_safe("=SUM(A1)") == "'=SUM(A1)"
    assert excel_safe("  +62") == "'  +62"
    assert excel_safe("-x") == "'-x"
    assert excel_safe("@cmd") == "'@cmd"
    assert excel_safe("Dinas Pendidikan") == "Dinas Pendidikan"
    assert excel_safe(1500) == 1500
    assert excel_safe(None) is None


def test_safe_sheet_title_rules():
    used: set[str] = set()
    assert safe_sheet_title("a/b*c?d:e[f]g\\h", used) == "a_b_c_d_e_f_g_h"
    assert safe_sheet_title("'Dinas'", used) == "Dinas"
    long_name = "x" * 40
    assert safe_sheet_title(long_name, used) == "x" * 31
    assert safe_sheet_title(long_name, used) == "x" * 27 + " (2)"
    assert safe_sheet_title("X" * 40, used) == "X" * 27 + " (3)"  # unik tanpa beda huruf besar/kecil
    assert safe_sheet_title("", used) == "Sub Unit"
    assert safe_sheet_title("", used, fallback="Data") == "Data"


def test_format_export_sheet():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["No", "Nama"])
    sheet.append([1, "y" * 100])
    format_export_sheet(sheet)
    assert sheet.freeze_panes == "A2"
    assert sheet.auto_filter.ref == "A1:B2"
    assert sheet.column_dimensions["A"].width == 12
    assert sheet.column_dimensions["B"].width == 60
    format_export_sheet(sheet, "C2")
    assert sheet.freeze_panes == "C2"

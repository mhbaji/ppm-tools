"""Impor laporan Capaian Kinerja e-Monev (SpreadsheetML): semua bagian tersimpan."""

from io import BytesIO
from xml.sax.saxutils import escape

import pytest
from sqlalchemy import select

from app.emonev_importing import parse_emonev_report
from app.models import (
    JobLevel,
    Period,
    PerformanceReport,
    PerformanceResult,
    StrategicIndicator,
    StrategicResult,
)
from conftest import create_year_and_stage, import_budget

SUB_UNIT_NAME = "Sekretariat Dinas"
SUB = "1.01.01.2.01.0001"
SUB2 = "1.01.01.2.01.0002"


def _row(cells, row_index=None):
    xml = "<Row>"
    for column, value in cells:
        xml += f'<Cell ss:Index="{column + 1}"><Data ss:Type="String">{escape(str(value))}</Data></Cell>'
    return xml + "</Row>"


def make_report(period="I", year=2026, unit="SEKRETARIAT DINAS KOTA TEGAL"):
    rows = [
        _row([(0, "CAPAIAN KINERJA")]),
        _row([(0, unit)]),
        _row([(0, f"PERIODE PELAKSANAAN : TRIWULAN {period} TAHUN {year}")]),
        _row([]),
        _row([(0, "TINGKAT CAPAIAN KINERJA INDIKATOR (%)")]),
        _row([(0, "1"), (1, "Tujuan"), (6, "10.5")]),
        _row([(0, "6"), (1, "Serapan Anggaran"), (6, "33.3")]),
        _row([]),
        _row([(0, "KODE"), (2, "TUJUAN / SASARAN"), (10, "INDIKATOR")]),
        _row([(0, "1"), (2, "2"), (10, "4"), (15, "5")]),
        _row([(0, "1"), (2, "Meningkatnya Kualitas"), (10, "Indeks Sistem Merit"), (15, "Indeks"),
              (20, "IKU"), (22, "0.68"), (24, "0.1"), (26, "0.05"), (28, "50")]),
        _row([(0, "1.1"), (4, "Terwujudnya ASN Profesional"), (10, "Nilai Manajemen ASN"), (15, "Nilai"),
              (23, "240"), (24, "60"), (26, "30"), (28, "50")]),
        _row([]),
        _row([(0, "KODE"), (2, "PROGRAM / KEGIATAN SUB KEGIATAN"), (7, "INDIKATOR")]),
        _row([(0, "1"), (2, "2"), (7, "4"), (12, "5")]),
        _row([(0, "1.01.01"), (2, "Program 1.01.01"), (7, "Indeks Kematangan"), (12, "Indeks"),
              (13, "37"), (14, "9"), (16, "5"), (18, "55.5"), (25, "3500000"), (27, "1000000"), (30, "28.5")]),
        _row([(0, "1.01.01.2.01"), (3, "Kegiatan 1.01.01"), (25, "3500000"), (27, "1000000"), (30, "28.5")]),
        _row([(0, SUB), (5, "Sub Kegiatan 1"), (7, "Jumlah Dokumen"), (12, "Dokumen"),
              (13, "4"), (14, "1"), (16, "1"), (18, "100"), (25, "1000000"), (27, "400000"), (30, "40")]),
        _row([(21, "Selesai tepat waktu")]),
        _row([(21, "-")]),
        _row([]),
        _row([(21, "https://drive.google.com/drive/folders/abc")]),
        _row([(0, SUB2), (5, "Sub Kegiatan 2"), (7, "Jumlah Laporan"), (12, "Laporan"),
              (13, "2"), (14, "0"), (16, "0"), (18, "0"), (25, "2500000"), (27, "600000"), (30, "24")]),
        _row([(21, "-")]),
        _row([(21, "-")]),
        _row([]),
        _row([(21, "-")]),
        _row([(5, "TOTAL"), (21, "3500000"), (27, "1000000"), (30, "28.5")]),
        _row([(0, "Faktor pendorong keberhasilan kinerja:"), (11, ":"), (12, "Koordinasi baik")]),
        _row([(0, "Faktor penghambat pencapaian kinerja:"), (11, ":")]),
        _row([(0, "Tindak lanjut yang diperlukan dalam triwulan berikutnya"), (11, ":"), (12, "Percepat lelang")]),
        _row([(0, "Tindak lanjut yang diperlukan dalam Renja Perangkat Daerah berikutnya:"), (11, ":")]),
        _row([(17, "Tegal, 14 December 2026")]),
        _row([(17, "BUDI SANTOSO")]),
        _row([(17, "197903171997111001")]),
        _row([(0, "Dicetak dengan e-Monev")]),
        _row([(0, "at Dec 14, 2026 3:04 PM oleh Administrator")]),
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
        'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
        '<Worksheet ss:Name="Report"><Table>' + "".join(rows) + "</Table></Worksheet></Workbook>"
    ).encode("utf-8")


@pytest.fixture
def prepared(app, admin):
    stage_id = create_year_and_stage(admin)
    assert import_budget(admin, 2026, stage_id).status_code == 201
    with app.extensions["apbd_session_factory"]() as session:
        period = Period(name="I")
        session.add(period)
        for name in ("Program", "Kegiatan", "Sub Kegiatan"):
            session.add(JobLevel(name=name))
        session.commit()
        return period.id


def upload(admin, period_id, data, filename="laporan TW1.xls", year="2026"):
    return admin.post(
        "/api/admin/realisasi/import",
        data={"year": year, "period_id": str(period_id), "file": (BytesIO(data), filename)},
        content_type="multipart/form-data",
    )


def test_parser_reads_every_section():
    report = parse_emonev_report(make_report())
    assert (report["year"], report["period"]) == (2026, "I")
    assert str(report["summary"]["goal"]) == "10.5"
    assert [(s["level"], s["code"]) for s in report["strategic"]] == [("tujuan", "1"), ("sasaran", "1.1")]
    assert str(report["strategic"][0]["target"]) == "0.68"  # sel gabungan kolom 22-23
    assert report["strategic"][0]["iku"] == "IKU"
    assert str(report["strategic"][1]["target"]) == "240"
    sub = next(r for r in report["rows"] if r["work_code"] == SUB)
    assert sub["note"] == "Selesai tepat waktu"
    assert sub["evidence_url"] == "https://drive.google.com/drive/folders/abc"
    assert str(report["totals"]["budget"]) == "3500000"
    assert report["notes"]["driving_factors"] == "Koordinasi baik"
    assert report["signer"] == {
        "place_date": "Tegal, 14 December 2026",
        "name": "BUDI SANTOSO",
        "id": "197903171997111001",
    }


def test_parser_rejects_other_files():
    with pytest.raises(ValueError):
        parse_emonev_report(b'<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet><Table/></Worksheet></Workbook>')


def test_upload_saves_all_data(app, admin, prepared):
    response = upload(admin, prepared, make_report())
    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body["format"] == "e-Monev" and body["strategic_rows"] == 2
    assert body["imported_rows"] == 3  # program + 2 sub kegiatan; kegiatan tanpa indikator dilewati
    assert any("tanpa indikator" in w for w in body["warnings"])

    with app.extensions["apbd_session_factory"]() as session:
        results = {
            r.target_period: r for r in session.scalars(select(PerformanceResult)).all()
        }
        sub = next(r for r in results.values() if r.evidence_url)
        assert float(sub.target_period) == 1 and float(sub.realized_budget) == 400000
        assert float(sub.reported_budget) == 1000000 and sub.note == "Selesai tepat waktu"
        assert session.scalar(select(StrategicIndicator).where(StrategicIndicator.code == "1.1")).target == 240
        assert len(session.scalars(select(StrategicResult)).all()) == 2
        report = session.scalar(select(PerformanceReport))
        assert float(report.absorption_percentage) == 33.3
        assert report.signer_name == "BUDI SANTOSO" and report.follow_up == "Percepat lelang"
        assert report.upload_id == body["id"]


def test_reupload_updates_without_duplicates(app, admin, prepared):
    assert upload(admin, prepared, make_report()).status_code == 201
    assert upload(admin, prepared, make_report()).status_code == 201
    with app.extensions["apbd_session_factory"]() as session:
        assert len(session.scalars(select(PerformanceResult)).all()) == 3
        assert len(session.scalars(select(StrategicIndicator)).all()) == 2
        assert len(session.scalars(select(PerformanceReport)).all()) == 1


def test_admin_api_exposes_new_fields(admin, prepared):
    assert upload(admin, prepared, make_report()).status_code == 201
    rows = admin.get(f"/api/admin/realisasi?year=2026&period_id={prepared}&limit=100").get_json()["rows"]
    sub = next(r for r in rows if r["work_code"] == SUB)
    assert sub["target_period"] == 1 and sub["note"] == "Selesai tepat waktu"
    assert sub["evidence_url"].startswith("https://drive.google.com/")
    strategic = admin.get(f"/api/admin/realisasi/strategic?year=2026&period_id={prepared}").get_json()
    unit = strategic["units"][0]
    assert unit["subunit_name"] == SUB_UNIT_NAME
    assert unit["summary"]["absorption"] == 33.3 and len(unit["indicators"]) == 2


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"period": "II"}, "Triwulan II"),
        ({"year": 2025}, "tahun 2025"),
        ({"unit": "DINAS ENTAH KOTA TEGAL"}, "tidak ditemukan"),
    ],
)
def test_mismatch_is_rejected_and_nothing_saved(app, admin, prepared, kwargs, message):
    response = upload(admin, prepared, make_report(**kwargs))
    assert response.status_code == 400
    assert message in response.get_json()["error"]
    with app.extensions["apbd_session_factory"]() as session:
        assert session.scalars(select(PerformanceResult)).first() is None
        assert session.scalars(select(StrategicIndicator)).first() is None


def test_binary_xls_is_rejected(admin, prepared):
    response = upload(admin, prepared, b"\xd0\xcf\x11\xe0" + b"0" * 100)
    assert response.status_code == 400


# ---------------------------------------------------------------------------
# Berkas banyak sub unit: lembar "Daftar" + satu lembar per sub unit
# ---------------------------------------------------------------------------

def _unit_sheet(workbook, name, unit_name, target="12"):
    sheet = workbook.create_sheet(name)
    for row in [
        [unit_name],
        ["CAPAIAN KINERJA TRIWULAN I TAHUN 2026"],
        [],
        ["no", "INDIKATOR", "TW 1 (%)"],
        ["3", "Program", "100"],
        ["6", "Serapan Anggaran", "25.5"],
        [],
        [],
        ["Kode", "Tujuan / Sasaran", "Indikator", "Satuan", "IKU", "Target Tahun", "Triwulan I"],
        ["", "", "", "", "", "", "Target", "Realisasi", "%", "Ket"],
        ["1", "Tujuan satu", "Indeks A", "Indeks", "", "80", "80", "80", "100"],
        [],
        ["Kode", "PROGRAM / KEGIATAN / SUB KEGIATAN", "Indikator", "Satuan", "Target Tahun", "Anggaran",
         "Triwulan I"],
        ["", "", "", "", "", "", "Target", "Realisasi", "%", "Ket", "Realisasi Anggaran (Rp)",
         "Realisasi Anggaran (%)"],
        ["1.01.01", "Program 1", "Indeks Kematangan", "Indeks", "37", "1000", "9", "5", "55.5", "", "250", "25"],
        ["1.01.01.2.01", "Kegiatan 1", "", "", "", "1000", "", "", "", "", "250", "25"],
        ["1.01.01.2.01.0001", "Sub 1", "Jumlah Dokumen", "Dokumen", f"{target} paket", "1000", "1", "1", "100",
         "https://drive.google.com/drive/folders/abc", "250", "25"],
        ["", "TOTAL", "", "", "", "1000", "", "", "", "", "250", "25"],
        [],
        ["TW", "Catatan", "Isi"],
        ["TW 1", "Faktor pendorong keberhasilan kinerja:", "Koordinasi baik"],
    ]:
        sheet.append(row)


def make_multi_workbook(units, skipped=(), broken=None, all_units_layout=False):
    from openpyxl import Workbook

    workbook = Workbook()
    daftar = workbook.active
    daftar.title = "Daftar"
    if all_units_layout:
        # Berkas "semua unit": kolom Kategori + Kode + Sheet, tanpa kolom Data TW.
        daftar.append(["No", "Nama subunit", "Kategori", "Kode", "Sheet"])
        codes = {"Sekretariat Dinas": "1.01.0.00.0.00.01.0001", "Bidang Lain": "1.01.0.00.0.00.01.0002"}
        for number, name in enumerate(units, start=1):
            daftar.append([number, name, "OPD", codes[name], name])
    else:
        daftar.append(["No", "Nama subunit", "Kode", "Sheet", "Data TW1"])
        for number, name in enumerate(units, start=1):
            daftar.append([number, name, "x", name, "ada"])
        for name in skipped:
            daftar.append([0, name, "x", name, "belum"])
            _unit_sheet(workbook, name, name)
    for name in units:
        _unit_sheet(workbook, name, broken or name)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def two_units(app, admin):
    from conftest import budget_row, make_budget_workbook

    stage_id = create_year_and_stage(admin)
    rows = [
        budget_row("1.01.0.00.0.00.01.0001", "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 1_000),
        budget_row("1.01.0.00.0.00.01.0002", "Bidang Lain", "1.01.01", "1.01.01.2.01.0001", 2_000),
    ]
    assert import_budget(admin, 2026, stage_id, make_budget_workbook(rows)).status_code == 201
    with app.extensions["apbd_session_factory"]() as session:
        period = Period(name="I")
        session.add(period)
        for name in ("Program", "Kegiatan", "Sub Kegiatan"):
            session.add(JobLevel(name=name))
        session.commit()
        return period.id


def test_multi_sheet_workbook_imports_every_unit(app, admin, two_units):
    data = make_multi_workbook(["Sekretariat Dinas", "Bidang Lain"], skipped=["Belum Ada"])
    response = upload(admin, two_units, data, filename="OPD TW1 2026.xlsx")
    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body["units"] == 2 and body["imported_rows"] == 4  # program + sub kegiatan per sub unit
    assert any("Belum Ada" in w and "dilewati" in w for w in body["warnings"])
    assert any("dibaca sebagai 12" in w for w in body["warnings"])
    with app.extensions["apbd_session_factory"]() as session:
        assert len(session.scalars(select(PerformanceReport)).all()) == 2
        assert len(session.scalars(select(PerformanceResult)).all()) == 4
        sub = next(r for r in session.scalars(select(PerformanceResult)).all() if r.evidence_url)
        assert float(sub.reported_budget) == 1000 and float(sub.realized_budget) == 250


def test_multi_sheet_workbook_all_or_nothing(app, admin, two_units):
    data = make_multi_workbook(["Sekretariat Dinas", "Bidang Lain"])
    # Ubah nama sub unit pada satu lembar menjadi yang tidak dikenal.
    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(data))
    workbook["Bidang Lain"]["A1"] = "Sub Unit Tidak Dikenal"
    buffer = BytesIO()
    workbook.save(buffer)
    response = upload(admin, two_units, buffer.getvalue(), filename="OPD TW1 2026.xlsx")
    assert response.status_code == 400
    assert "Sub Unit Tidak Dikenal" in response.get_json()["error"]
    with app.extensions["apbd_session_factory"]() as session:
        assert session.scalars(select(PerformanceReport)).all() == []
        assert session.scalars(select(PerformanceResult)).all() == []


# ---------------------------------------------------------------------------
# Hapus unggahan dan hapus data realisasi
# ---------------------------------------------------------------------------

def test_delete_upload_removes_file_but_keeps_data(app, admin, prepared):
    body = upload(admin, prepared, make_report()).get_json()
    from pathlib import Path

    folder = Path(app.config["REALIZATION_UPLOAD_DIR"])
    assert any(folder.iterdir())
    assert admin.delete(f"/api/admin/realisasi/uploads/{body['id']}").status_code == 200
    assert not any(folder.iterdir())
    assert admin.delete(f"/api/admin/realisasi/uploads/{body['id']}").status_code == 404
    with app.extensions["apbd_session_factory"]() as session:
        assert len(session.scalars(select(PerformanceResult)).all()) == 3
        assert session.scalar(select(PerformanceReport)).upload_id is None


def test_delete_realization_data_dry_run_then_real(app, admin, prepared):
    assert upload(admin, prepared, make_report()).status_code == 201
    payload = {"year": 2026, "period_id": prepared}
    preview = admin.post("/api/admin/realisasi/delete", json={**payload, "dry_run": True}).get_json()
    assert preview["dry_run"] is True and preview["results"] == 3 and preview["reports"] == 1
    with app.extensions["apbd_session_factory"]() as session:
        assert len(session.scalars(select(PerformanceResult)).all()) == 3  # dry run tidak mengubah apa pun
    done = admin.post("/api/admin/realisasi/delete", json=payload).get_json()
    assert done["results"] == 3 and done["targets"] == 3 and done["strategic_indicators"] == 2
    with app.extensions["apbd_session_factory"]() as session:
        assert session.scalars(select(PerformanceResult)).all() == []
        assert session.scalars(select(PerformanceReport)).all() == []
        assert session.scalars(select(StrategicIndicator)).all() == []
    assert admin.post("/api/admin/realisasi/delete", json={"year": 2026}).status_code == 400


def test_all_units_layout_with_kode_before_sheet(app, admin, two_units):
    """Berkas "semua unit": Daftar tanpa kolom Data TW; sub unit dicari lewat kolom Kode."""
    data = make_multi_workbook(["Sekretariat Dinas", "Bidang Lain"], all_units_layout=True)
    response = upload(admin, two_units, data, filename="Semua Unit TW1 2026.xlsx")
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["units"] == 2 and response.get_json()["imported_rows"] == 4

"""Template dan impor Excel indikator pembangunan."""

from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select

from app.models import AdminUpload, DevelopmentIndicator, IndicatorAchievement, IndicatorTarget, Unit

DEPARTMENT = "1.01.0.00.0.00.01.0000"
PROGRAM = "1.01.02"
TYPES_URL = "/api/admin/indicator-tagging-types"
INDICATORS_URL = "/api/admin/development-indicators"


@pytest.fixture
def document(admin, app, seeded):
    with app.extensions["apbd_session_factory"]() as session:
        session.add_all([Unit(name="Persen Indikator"), Unit(name="Indeks")])
        session.commit()
    response = admin.post(TYPES_URL, json={
        "code": "RPJMD-2025", "name": "RPJMD", "category": "rpjmd", "year_start": 2025, "year_end": 2027,
    })
    return response.get_json()


def count(app, model, *filters):
    with app.extensions["apbd_session_factory"]() as session:
        return session.scalar(select(func.count()).select_from(model).where(*filters))


def template(admin, document_id, filled=False):
    response = admin.get(f"{TYPES_URL}/{document_id}/template" + ("?isi=1" if filled else ""))
    assert response.status_code == 200
    return load_workbook(BytesIO(response.data))


def workbook_bytes(workbook):
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def filled_rows(document_id, admin, rows):
    """Template kosong dari server + baris yang diberikan."""
    workbook = template(admin, document_id)
    sheet = workbook["Indikator"]
    for row in rows:
        sheet.append(row)
    return workbook_bytes(workbook)


def upload(admin, document_id, content, dry_run=True, filename="indikator.xlsx"):
    return admin.post(
        f"{TYPES_URL}/{document_id}/import",
        data={"file": (BytesIO(content), filename), "dry_run": "1" if dry_run else "0"},
        content_type="multipart/form-data",
    )


# Kolom: kode, nama, satuan, tingkat, polaritas, PD, program, kelompok, urutan, definisi, sumber,
# Capaian 2024, Target 2025, Capaian 2025, Target 2026, Capaian 2026, Target 2027, Capaian 2027
ROW_IPM = ["IKU-01", "Indeks Pembangunan Manusia", "Indeks", "daerah", None, None, None,
           "Misi 1", 1, "-dari BPS", "BPS", 70.1, 71, 71.2, "72,5", None, "Meningkat", None]
ROW_PROGRAM = ["IKP-01", "Angka partisipasi", "persen indikator", "Program", "negatif",
               DEPARTMENT, PROGRAM, None, 2, None, None, None, 10, None, None, None, None, None]


def test_template_layout(admin, document):
    workbook = template(admin, document["id"])
    assert workbook.sheetnames == ["Indikator", "Daftar", "_meta", "Petunjuk"]
    headers = [cell.value for cell in workbook["Indikator"][1]]
    assert headers[:4] == ["Kode Indikator", "Nama Indikator", "Satuan", "Tingkat"]
    assert headers[11:] == ["Capaian 2024", "Target 2025", "Capaian 2025", "Target 2026",
                            "Capaian 2026", "Target 2027", "Capaian 2027"]
    assert workbook["Indikator"].max_row == 1
    assert workbook["_meta"]["B1"].value == "RPJMD-2025"
    assert workbook["Daftar"].sheet_state == "hidden"
    ranges = {str(item.sqref).split(":")[0]: item.formula1 for item in
              workbook["Indikator"].data_validations.dataValidation}
    assert ranges["D2"] == '"daerah,perangkat_daerah,program"'
    assert ranges["C2"].startswith("Daftar!$A$2")


def test_template_requires_login_and_existing_document(client, admin, document):
    assert client.get(f"{TYPES_URL}/{document['id']}/template").status_code == 401
    assert admin.get(f"{TYPES_URL}/999/template").status_code == 404


def test_dry_run_then_apply(admin, app, document):
    content = filled_rows(document["id"], admin, [ROW_IPM, ROW_PROGRAM])

    preview = upload(admin, document["id"], content)
    assert preview.status_code == 200, preview.get_json()
    report = preview.get_json()
    assert report["dry_run"] is True
    assert report["summary"] == {
        "rows": 2, "indicators_created": 2, "indicators_updated": 0, "taggings_added": 2,
        "target_set": 4, "target_cleared": 0, "achievement_set": 2, "achievement_cleared": 0,
    }
    assert count(app, DevelopmentIndicator) == 0

    applied = upload(admin, document["id"], content, dry_run=False)
    assert applied.status_code == 200
    assert applied.get_json()["upload"]["filename"] == "indikator.xlsx"
    assert count(app, AdminUpload, AdminUpload.kind == "indikator_pembangunan") == 1
    assert admin.get("/api/admin/uploads?kind=indikator_pembangunan").status_code == 200

    items = admin.get(f"{INDICATORS_URL}?detail=1").get_json()["items"]
    ipm = next(item for item in items if item["code"] == "IKU-01")
    assert ipm["definition"] == "-dari BPS"
    assert ipm["taggings"][0]["group_label"] == "Misi 1"
    assert [(t["year"], t["value"], t["text_value"]) for t in ipm["targets"]] == [
        (2025, 71, None), (2026, 72.5, None), (2027, None, "Meningkat"),
    ]
    assert [(a["year"], a["value"]) for a in ipm["achievements"]] == [(2024, 70.1), (2025, 71.2)]
    program = next(item for item in items if item["code"] == "IKP-01")
    assert (program["level"], program["polarity"], program["unit"]) == ("program", "negatif", "Persen Indikator")


def test_filled_template_round_trip_and_clear(admin, app, document):
    upload(admin, document["id"], filled_rows(document["id"], admin, [ROW_IPM]), dry_run=False)

    workbook = template(admin, document["id"], filled=True)
    sheet = workbook["Indikator"]
    assert sheet.max_row == 2
    row = [cell.value for cell in sheet[2]]
    assert row[0] == "IKU-01" and row[9] == "'-dari BPS" and row[12] == 71 and row[16] == "Meningkat"

    unchanged = upload(admin, document["id"], workbook_bytes(workbook)).get_json()["summary"]
    assert unchanged["indicators_updated"] == 0
    assert unchanged["target_set"] == unchanged["achievement_set"] == 0

    # Sel kosong = tidak diubah; "-" = hapus.
    for column in range(12, 19):
        sheet.cell(row=2, column=column).value = None
    sheet.cell(row=2, column=13).value = "-"   # Target 2025
    sheet.cell(row=2, column=14).value = "-"   # Capaian 2025
    result = upload(admin, document["id"], workbook_bytes(workbook), dry_run=False).get_json()
    assert result["summary"]["target_cleared"] == 1
    assert result["summary"]["achievement_cleared"] == 1
    assert count(app, IndicatorTarget) == 2
    assert count(app, IndicatorAchievement) == 1


def test_row_errors_change_nothing(admin, app, document):
    rows = [
        ROW_IPM,
        ["IKU-01", "Dobel", "Indeks", "daerah"],
        ["IKU-02", "", "Kilogram", "nasional"],
        ["IKU-03", "PD tanpa kode", "Indeks", "perangkat_daerah", "netral"],
        ["IKU-04", "Program salah", "Indeks", "program", None, "9.99", "9.99.99"],
        ["IKU-05", "Angka salah", "Indeks", "daerah", None, None, None, None, "1,5",
         None, None, None, "1.234,5"],
    ]
    response = upload(admin, document["id"], filled_rows(document["id"], admin, rows), dry_run=False)
    assert response.status_code == 400
    report = response.get_json()
    errors = "\n".join(report["errors"])
    for expected in [
        "Baris 3: Kode IKU-01 dobel dengan baris 2",
        "Baris 4: Nama Indikator wajib diisi",
        "Baris 4: Satuan 'Kilogram' tidak ada di katalog",
        "Baris 4: Tingkat harus",
        "Baris 5: Polaritas harus",
        "Baris 5: Tingkat perangkat_daerah wajib Kode Perangkat Daerah",
        "Baris 6: Kode Perangkat Daerah 9.99 tidak ada",
        "Baris 6: Kode Program 9.99.99 tidak ada",
        "Baris 7: Urutan harus bilangan bulat",
        "Baris 7: Target 2025: angka '1.234,5' tidak valid",
    ]:
        assert expected in errors
    assert "tidak ada data yang diubah" in report["error"]
    assert count(app, DevelopmentIndicator) == 0
    assert count(app, AdminUpload, AdminUpload.kind == "indikator_pembangunan") == 0


def test_renstra_document_fills_department(admin, app, document):
    renstra = admin.post(TYPES_URL, json={
        "code": "RENSTRA-DIK", "name": "Renstra Dinas", "category": "renstra",
        "year_start": 2025, "year_end": 2026, "department_code": DEPARTMENT,
    }).get_json()
    row = ["IKD-01", "Rasio guru", "Indeks", "perangkat_daerah"]
    response = upload(admin, renstra["id"], filled_rows(renstra["id"], admin, [row]), dry_run=False)
    assert response.status_code == 200, response.get_json()
    item = admin.get(INDICATORS_URL).get_json()["items"][0]
    assert item["department_code"] == DEPARTMENT


@pytest.mark.parametrize(
    "build, status, message",
    [
        ("wrong_document", 400, "Template ini untuk dokumen RPJMD-2025, bukan LAIN"),
        ("missing_column", 400, "Kolom wajib tidak ditemukan: Satuan"),
        ("year_outside", 400, "di luar masa berlaku"),
        ("empty", 400, "Tidak ada baris indikator"),
        ("not_xlsx", 400, "bukan workbook Excel"),
        ("wrong_extension", 400, "Pilih file Excel"),
    ],
)
def test_file_level_errors(admin, document, build, status, message):
    target_id = document["id"]
    filename = "indikator.xlsx"
    if build == "wrong_document":
        content = filled_rows(document["id"], admin, [ROW_IPM])
        target_id = admin.post(TYPES_URL, json={
            "code": "LAIN", "name": "Lain", "category": "tematik", "year_start": 2025, "year_end": 2027,
        }).get_json()["id"]
    elif build in {"missing_column", "year_outside"}:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Indikator"
        headers = ["Kode Indikator", "Nama Indikator", "Tingkat"]
        if build == "year_outside":
            headers = ["Kode Indikator", "Nama Indikator", "Satuan", "Tingkat", "Target 2030"]
        sheet.append(headers)
        sheet.append(["X", "Y", "Indeks", "daerah", 1])
        content = workbook_bytes(workbook)
    elif build == "empty":
        content = filled_rows(document["id"], admin, [])
    elif build == "not_xlsx":
        content = b"bukan excel"
    else:
        content, filename = b"a,b", "indikator.csv"
    response = upload(admin, target_id, content, filename=filename)
    assert response.status_code == status
    body = response.get_json()
    assert message in body["error"] + "\n".join(body.get("errors", []))


def test_upload_limits_and_auth(client, admin, document):
    url = f"{TYPES_URL}/{document['id']}/import"
    big = b"0" * (5 * 1024 * 1024 + 10)
    response = upload(admin, document["id"], big)
    assert response.status_code == 413
    no_csrf = admin.raw.post(url, data={"file": (BytesIO(b"x"), "a.xlsx")},
                             content_type="multipart/form-data")
    assert no_csrf.status_code == 403
    assert client.post(url).status_code in {401, 403}

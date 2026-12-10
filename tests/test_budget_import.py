"""Budget workbook import through the admin API."""

from conftest import budget_row, create_year_and_stage, import_budget, make_budget_workbook


def root_total(client, stage_id):
    body = client.get(f"/api/anggaran?year=2026&tahapan_id={stage_id}").get_json()
    return sum(row["pagu"] for row in body["rows"] if row["parent_key"] is None)


def test_import_stores_rows_and_upload_metadata(app, seeded):
    admin = seeded["admin"]
    uploads = admin.get("/api/admin/uploads?kind=sub_kegiatan").get_json()
    assert uploads["total"] == 1
    stored = list((app.config["ADMIN_UPLOAD_DIR"]).rglob("*.xlsx"))
    assert len(stored) == 1


def test_import_into_new_stage_keeps_other_stage(client, seeded):
    admin = seeded["admin"]
    second_stage = create_year_and_stage(admin, code=2, name="Pergeseran I")
    rows = [budget_row("1.01.0.00.0.00.01.0001", "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 9_000_000)]
    response = import_budget(admin, 2026, second_stage, make_budget_workbook(rows))
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["imported"] == 1
    assert root_total(client, seeded["stage_id"]) == 7_500_000
    assert root_total(client, second_stage) == 9_000_000


def test_reimport_same_stage_replaces_its_rows(client, seeded):
    rows = [budget_row("1.01.0.00.0.00.01.0001", "Sekretariat Dinas", "1.01.01", "1.01.01.2.01.0001", 123)]
    response = import_budget(seeded["admin"], 2026, seeded["stage_id"], make_budget_workbook(rows))
    assert response.status_code == 201
    assert root_total(client, seeded["stage_id"]) == 123


def test_import_rejects_non_xlsx_extension(seeded):
    response = import_budget(seeded["admin"], 2026, seeded["stage_id"], filename="apbd.csv")
    assert response.status_code == 400


def test_import_rejects_unreadable_workbook(seeded):
    response = import_budget(seeded["admin"], 2026, seeded["stage_id"], b"bukan excel")
    assert response.status_code == 400


def test_import_rejects_missing_columns(seeded):
    from io import BytesIO
    from openpyxl import Workbook

    workbook = Workbook()
    workbook.active.append(["KODE SUB UNIT", "PAGU"])
    workbook.active.append(["1", 10])
    output = BytesIO()
    workbook.save(output)
    response = import_budget(seeded["admin"], 2026, seeded["stage_id"], output.getvalue())
    assert response.status_code == 400
    assert "Kolom Excel tidak lengkap" in response.get_json()["error"]


def test_import_rejects_stage_from_other_year(seeded):
    admin = seeded["admin"]
    other_stage = create_year_and_stage(admin, year=2027, code=1, name="RKPD")
    response = import_budget(admin, 2026, other_stage)
    assert response.status_code == 400


def test_import_requires_admin(client, seeded):
    response = import_budget(client, 2026, seeded["stage_id"])
    assert response.status_code == 401

"""Sub tagging: CRUD, penyimpanan banyak sub tagging per baris, ringkasan anggaran, impor, template."""

from io import BytesIO

from openpyxl import Workbook, load_workbook

from conftest import create_year_and_stage


def make_type(admin, name="Kemiskinan"):
    response = admin.post("/api/admin/tagging-types", json={"name": name, "year": 2026})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["code"]


def make_subtype(admin, code, name):
    response = admin.post(f"/api/admin/tagging-types/{code}/subtypes", json={"name": name})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def admin_items(admin, stage_id):
    body = admin.get(f"/api/admin/tagging?year=2026&tahapan_id={stage_id}&limit=50").get_json()
    return {item["sub_kegiatan_code"]: item for item in body["items"]}


def tag(admin, item, code, subtype_ids=None):
    body = {
        "year": 2026,
        "sub_unit_id": item["sub_unit_id"],
        "sub_kegiatan_id": item["sub_kegiatan_id"],
        "tagging_codes": [str(code)],
    }
    if subtype_ids is not None:
        body["subtagging_ids"] = {str(code): subtype_ids}
    response = admin.put("/api/admin/tagging", json=body)
    assert response.status_code == 200, response.get_json()


def public(client, stage_id, query):
    return client.get(f"/api/tagging?year=2026&tahapan_id={stage_id}&{query}").get_json()


def test_subtype_crud_rules(seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    first = make_subtype(admin, code, "Strategi 1")
    duplicate = admin.post(f"/api/admin/tagging-types/{code}/subtypes", json={"name": "strategi 1"})
    assert duplicate.status_code == 409
    assert admin.post(f"/api/admin/tagging-types/{code}/subtypes", json={"name": "  "}).status_code == 400
    renamed = admin.patch(f"/api/admin/tagging-subtypes/{first}", json={"name": "Strategi Satu", "sort_order": 3})
    assert renamed.status_code == 200 and renamed.get_json()["name"] == "Strategi Satu"
    listing = admin.get(f"/api/admin/tagging-types/{code}/subtypes").get_json()["subtypes"]
    assert [item["name"] for item in listing] == ["Strategi Satu"]
    assert admin.delete(f"/api/admin/tagging-subtypes/{first}").status_code == 200
    assert admin.get(f"/api/admin/tagging-types/{code}/subtypes").get_json()["subtypes"] == []


def test_used_subtype_cannot_be_deleted(seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    strategy = make_subtype(admin, code, "Strategi 1")
    items = admin_items(admin, seeded["stage_id"])
    tag(admin, items["1.01.01.2.01.0001"], code, [strategy])
    response = admin.delete(f"/api/admin/tagging-subtypes/{strategy}")
    assert response.status_code == 409 and "dipakai" in response.get_json()["error"]


def test_subtype_requires_admin(client, seeded):
    code = make_type(seeded["admin"])
    assert client.get(f"/api/admin/tagging-types/{code}/subtypes").status_code == 401


def test_full_budget_in_each_subtype_but_total_counts_once(client, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    s1 = make_subtype(admin, code, "Strategi 1")
    s2 = make_subtype(admin, code, "Strategi 2")
    items = admin_items(admin, seeded["stage_id"])
    both = items["1.01.01.2.01.0002"]  # pagu 2.500.000 — masuk dua strategi
    only_first = items["1.01.02.2.01.0001"]  # pagu 4.000.000
    tag(admin, both, code, [s1, s2])
    tag(admin, only_first, code, [s1])
    data = public(client, seeded["stage_id"], f"tagging_code={code}")
    by = data["summary"]["by_subtagging"]
    budgets = {item["name"]: item["budget"] for item in by["items"]}
    assert budgets["Strategi 1"] == 6_500_000
    assert budgets["Strategi 2"] == 2_500_000
    assert budgets["Tanpa sub tagging"] == 0
    assert by["total"]["budget"] == 6_500_000  # tanpa duplikat
    assert by["total"]["subactivity_count"] == 2
    assert by["overlap_count"] == 1
    assert data["summary"]["budget"] == 6_500_000
    # Filter per sub tagging
    filtered = public(client, seeded["stage_id"], f"tagging_code={code}&subtagging_id={s2}")
    assert filtered["total"] == 1 and filtered["summary"]["budget"] == 2_500_000
    names = {entry["name"] for entry in filtered["items"][0]["subtaggings"]}
    assert names == {"Strategi 1", "Strategi 2"}


def test_untagged_by_subtype_goes_to_none_bucket(client, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    s1 = make_subtype(admin, code, "Strategi 1")
    items = admin_items(admin, seeded["stage_id"])
    tag(admin, items["1.01.01.2.01.0002"], code, [s1])
    tag(admin, items["1.01.02.2.01.0001"], code)  # tanpa sub tagging
    by = public(client, seeded["stage_id"], f"tagging_code={code}")["summary"]["by_subtagging"]
    budgets = {item["name"]: item["budget"] for item in by["items"]}
    assert budgets == {"Strategi 1": 2_500_000, "Tanpa sub tagging": 4_000_000}
    only_none = public(client, seeded["stage_id"], f"tagging_code={code}&subtagging_id=none")
    assert only_none["total"] == 1


def test_resaving_without_subtagging_keeps_existing_links(client, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    s1 = make_subtype(admin, code, "Strategi 1")
    items = admin_items(admin, seeded["stage_id"])
    target = items["1.01.01.2.01.0002"]
    tag(admin, target, code, [s1])
    tag(admin, target, code)  # klien lama tanpa subtagging_ids
    refreshed = admin_items(admin, seeded["stage_id"])["1.01.01.2.01.0002"]
    assert refreshed["subtagging_ids"][str(code)] == [s1]
    tag(admin, target, code, [])  # dikosongkan secara eksplisit
    assert admin_items(admin, seeded["stage_id"])["1.01.01.2.01.0002"]["subtagging_ids"][str(code)] == []


def test_subtype_of_other_type_is_rejected(seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    other = make_type(admin, "Stunting")
    foreign = make_subtype(admin, other, "Milik lain")
    item = admin_items(admin, seeded["stage_id"])["1.01.01.2.01.0002"]
    response = admin.put(
        "/api/admin/tagging",
        json={
            "year": 2026, "sub_unit_id": item["sub_unit_id"], "sub_kegiatan_id": item["sub_kegiatan_id"],
            "tagging_codes": [str(code)], "subtagging_ids": {str(code): [foreign]},
        },
    )
    assert response.status_code == 400


def tagging_workbook(rows):
    book = Workbook()
    book.active.append(["KODE SUB UNIT", "NAMA SUB UNIT", "KODE SUB KEGIATAN", "NAMA SUB KEGIATAN", "SUB TAGGING"])
    for row in rows:
        book.active.append(row)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def import_tagging(admin, code, content):
    return admin.post(
        "/api/admin/tagging-sub-kegiatan/import",
        data={"year": "2026", "tagging_code": str(code), "scope": "sub_kegiatan", "file": (BytesIO(content), "tag.xlsx")},
        content_type="multipart/form-data",
    )


def test_import_with_subtagging_column(client, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    make_subtype(admin, code, "Strategi 1")
    make_subtype(admin, code, "Strategi 2")
    unit = "1.01.0.00.0.00.01.0001"
    content = tagging_workbook([[unit, "", "1.01.01.2.01.0002", "", "Strategi 1; strategi 2"]])
    response = import_tagging(admin, code, content)
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["subtagging_links"] == 2
    by = public(client, seeded["stage_id"], f"tagging_code={code}")["summary"]["by_subtagging"]
    budgets = {item["name"]: item["budget"] for item in by["items"]}
    assert budgets["Strategi 1"] == budgets["Strategi 2"] == 2_500_000
    assert by["total"]["budget"] == 2_500_000


def test_import_rejects_unknown_subtagging_and_changes_nothing(client, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    make_subtype(admin, code, "Strategi 1")
    unit = "1.01.0.00.0.00.01.0001"
    content = tagging_workbook([[unit, "", "1.01.01.2.01.0002", "", "Strategi 9"]])
    response = import_tagging(admin, code, content)
    assert response.status_code == 400 and "Strategi 9" in response.get_json()["error"]
    assert public(client, seeded["stage_id"], f"tagging_code={code}")["total"] == 0


def test_import_dry_run_reports_without_saving(client, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    content = tagging_workbook([
        ["1.01.0.00.0.00.01.0001", "", "1.01.01.2.01.0002", "", ""],
        ["9.99", "", "1.01.01.2.01.0002", "", ""],
    ])

    def send(**extra):
        data = {"year": "2026", "tagging_code": str(code), "file": (BytesIO(content), "tag.xlsx"), **extra}
        return admin.post("/api/admin/tagging-sub-kegiatan/import", data=data, content_type="multipart/form-data")

    checked = send(dry_run="1")
    assert checked.status_code == 200, checked.get_json()
    body = checked.get_json()
    assert body["rows"] == 2 and body["imported"] == 1 and body["warning_count"] == 1 and "file" not in body
    assert public(client, seeded["stage_id"], f"tagging_code={code}")["total"] == 0
    applied = send()
    assert applied.status_code == 201 and applied.get_json()["imported"] == 1
    assert public(client, seeded["stage_id"], f"tagging_code={code}")["total"] > 0


def test_template_download_has_headers_instructions_and_reference(seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    make_subtype(admin, code, "Strategi 1")
    response = admin.get(f"/api/admin/tagging-sub-kegiatan/template?year=2026&tagging_code={code}")
    assert response.status_code == 200
    assert "spreadsheetml" in response.headers["Content-Type"]
    book = load_workbook(BytesIO(response.data))
    assert book.sheetnames == ["Tagging", "Petunjuk", "Referensi", "Referensi Rekening"]
    assert [cell.value for cell in book["Tagging"][1]] == [
        "KODE SUB UNIT", "NAMA SUB UNIT", "KODE SUB KEGIATAN", "NAMA SUB KEGIATAN",
        "NAMA PAKET/KELOMPOK", "KODE REKENING", "NAMA REKENING", "SUB TAGGING",
    ]
    assert any(row[0].value == "Strategi 1" for row in book["Petunjuk"].iter_rows())
    assert book["Referensi"].max_row >= 4  # header + pasangan sub unit/sub kegiatan dari anggaran


def test_filled_template_roundtrips_into_import(client, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    s1 = make_subtype(admin, code, "Strategi 1")
    s2 = make_subtype(admin, code, "Strategi 2")
    item = admin_items(admin, seeded["stage_id"])["1.01.01.2.01.0002"]
    tag(admin, item, code, [s1, s2])
    response = admin.get(f"/api/admin/tagging-sub-kegiatan/template?year=2026&tagging_code={code}&isi=1")
    book = load_workbook(BytesIO(response.data))
    rows = [[cell.value for cell in row] for row in book["Tagging"].iter_rows(min_row=2)]
    assert rows[0][2] == "1.01.01.2.01.0002" and rows[0][7] == "Strategi 1; Strategi 2"
    # File yang sama diimpor ulang: tidak ada yang baru, tidak ada galat.
    again = admin.post(
        "/api/admin/tagging-sub-kegiatan/import",
        data={"year": "2026", "tagging_code": str(code), "scope": "both", "file": (BytesIO(response.data), "t.xlsx")},
        content_type="multipart/form-data",
    )
    assert again.status_code == 201, again.get_json()
    assert again.get_json()["imported"] == 0 and again.get_json()["subtagging_links"] == 0


def test_template_requires_valid_type(seeded):
    response = seeded["admin"].get("/api/admin/tagging-sub-kegiatan/template?year=2026&tagging_code=9999")
    assert response.status_code == 404


def test_deleting_tagging_type_removes_its_subtypes(app, seeded):
    admin = seeded["admin"]
    code = make_type(admin)
    s1 = make_subtype(admin, code, "Strategi 1")
    item = admin_items(admin, seeded["stage_id"])["1.01.01.2.01.0002"]
    tag(admin, item, code, [s1])
    assert admin.delete(f"/api/admin/tagging-types/{code}").status_code == 200
    engine = app.extensions["apbd_engine"]
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM tagging_subtypes").scalar() == 0
        assert connection.exec_driver_sql("SELECT count(*) FROM subactivity_tagging_subtypes").scalar() == 0


def test_delete_all_tagging_dry_run_then_real(seeded):
    """Hapus semua penandaan pada satu tahun; jenis tagging dan sub tagging tetap."""
    admin, app = seeded["admin"], seeded["app"] if "app" in seeded else None
    code = make_type(admin)
    strategy = make_subtype(admin, code, "Strategi 1")
    other = make_type(admin, "Stunting")
    items = admin_items(admin, seeded["stage_id"])
    tag(admin, items["1.01.01.2.01.0001"], code, [strategy])
    tag(admin, items["1.01.01.2.01.0002"], other)
    only = admin.post(
        "/api/admin/tagging-sub-kegiatan/delete-all",
        json={"year": 2026, "tagging_code": other, "dry_run": True},
    ).get_json()
    assert only["count"] == 1 and only["deleted"] == 0
    preview = admin.post(
        "/api/admin/tagging-sub-kegiatan/delete-all", json={"year": 2026, "dry_run": True}
    ).get_json()
    assert preview["count"] == 2 and preview["deleted"] == 0
    one = admin.post(
        "/api/admin/tagging-sub-kegiatan/delete-all", json={"year": 2026, "tagging_code": other}
    ).get_json()
    assert one["deleted"] == 1
    done = admin.post("/api/admin/tagging-sub-kegiatan/delete-all", json={"year": 2026}).get_json()
    assert done["deleted"] == 1
    again = admin.post("/api/admin/tagging-sub-kegiatan/delete-all", json={"year": 2026}).get_json()
    assert again["count"] == 0
    # Jenis tagging dan sub tagging tetap ada.
    assert [s["name"] for s in admin.get(f"/api/admin/tagging-types/{code}/subtypes").get_json()["subtypes"]] == ["Strategi 1"]
    assert admin.post("/api/admin/tagging-sub-kegiatan/delete-all", json={}).status_code == 400

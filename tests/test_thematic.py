"""Data tematik multi-modul: modul Kemiskinan memakai mesin stunting tanpa bercampur datanya."""

from io import BytesIO

from test_stunting import admin_headers, login, seed_budget  # noqa: F401 (fixture)

PDF = b"%PDF-1.4\n%uji\n"


def upload_document(client, headers, module, title, is_public="1"):
    data = {"role": "document", "title": title, "category": "laporan", "is_public": is_public,
            "file": (BytesIO(PDF), f"{title}.pdf")}
    if module:
        data["module"] = module
    return client.post("/api/admin/stunting/files", data=data, headers=headers)


def test_module_is_validated(client, admin_headers):
    assert client.get("/api/admin/stunting/overview?module=bencana").status_code == 400
    assert client.get("/api/admin/stunting/files?module=x").status_code == 400
    assert upload_document(client, admin_headers, "x", "A").status_code == 400


def test_documents_are_separated_per_module(client, admin_headers):
    assert upload_document(client, admin_headers, None, "Perwal stunting").status_code == 201
    created = upload_document(client, admin_headers, "poverty", "SK TKPK")
    assert created.status_code == 201
    poverty_file = created.get_json()
    assert poverty_file["module"] == "poverty"
    assert poverty_file["download_url"].startswith("/api/admin/stunting/files/")

    titles = lambda module: [item["title"] for item in client.get(  # noqa: E731
        f"/api/admin/stunting/files?role=document&limit=10{'&module=' + module if module else ''}"
    ).get_json()["items"]]
    assert titles(None) == ["Perwal stunting"]
    assert titles("poverty") == ["SK TKPK"]

    # Situs publik stunting tidak menampilkan atau melayani file modul lain.
    public = client.get("/api/stunting/files").get_json()
    assert [item["title"] for group in public["groups"] for item in group["items"]] == ["Perwal stunting"]
    assert client.get(f"/api/stunting/files/{poverty_file['id']}/download").status_code == 404


def test_official_pdf_only_for_stunting(client, admin_headers):
    response = client.post(
        "/api/admin/stunting/files",
        data={"role": "official_pdf", "module": "poverty", "source": "nutrition_monthly", "year": "2026",
              "period": "2", "file": (BytesIO(PDF), "a.pdf")},
        headers=admin_headers,
    )
    assert response.status_code == 400


def test_poverty_overview_and_budget_setting(client, admin_headers, app):
    data = client.get("/api/admin/stunting/overview?year=2026&module=poverty").get_json()
    assert data["module"] == "poverty"
    assert [item["label"] for item in data["quarters"]] == ["Triwulan I", "Triwulan II", "Triwulan III", "Triwulan IV"]
    assert all(item["report"] is None for item in data["quarters"])
    assert data["budget"]["state"] == "no_budget" and data["thematic"] is None
    assert {item["code"] for item in data["modules"]} == {"stunting", "poverty"}

    tagging_id = seed_budget(app, tag_name="Penanggulangan Kemiskinan")
    # Nama memuat "miskin" → otomatis dipakai modul kemiskinan, tidak untuk stunting.
    assert client.get("/api/admin/stunting/overview?year=2026&module=poverty").get_json()["budget"]["state"] == "ok"
    assert client.get("/api/admin/stunting/overview?year=2026").get_json()["budget"]["state"] == "no_tagging_type"

    # Pilihan eksplisit disimpan per modul.
    response = client.put(
        "/api/admin/stunting/budget-tagging",
        json={"year": 2026, "tagging_type_id": tagging_id, "module": "stunting"}, headers=admin_headers,
    )
    assert response.status_code == 200
    stunting = client.get("/api/admin/stunting/budget-tagging").get_json()
    poverty = client.get("/api/admin/stunting/budget-tagging?module=poverty").get_json()
    assert stunting["years"][0]["selected_id"] == tagging_id
    assert poverty["years"][0]["selected_id"] is None
    assert poverty["years"][0]["effective"]["id"] == tagging_id and poverty["keyword"] == "miskin"
    assert client.get("/api/stunting/budget?year=2026").get_json()["total"] == 300_000


def test_thematic_admin_page(client, admin_headers):
    page = client.get("/admin/tematik")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'id="module-select"' in html and "stunting-admin.js" in html
    # URL lama tetap jalan.
    assert client.get("/admin/stunting").status_code == 200

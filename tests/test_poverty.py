"""Modul Kemiskinan: polaritas netral, penyiapan indikator KMS, API publik tahunan/anggaran/file."""

from io import BytesIO

from test_stunting import admin_headers, seed_budget  # noqa: F401 (fixture)

from app.indicator_rules import achievement_percentage

PDF = b"%PDF-1.4\n%uji\n"


def setup(client, headers, **body):
    return client.post("/api/admin/stunting/poverty-indicators", json=body, headers=headers)


def test_neutral_polarity_is_not_scored():
    assert achievement_percentage(10, 12, "netral") is None
    assert str(achievement_percentage(10, 8, "negatif")) == "125.00"


def test_setup_creates_eight_indicators_once(client, admin_headers):
    first = setup(client, admin_headers)
    assert first.status_code == 201
    data = first.get_json()
    assert data["document_created"] and len(data["created"]) == 8 and len(data["linked"]) == 8
    assert data["document"]["name"] == "Kemiskinan"
    again = setup(client, admin_headers)
    assert again.status_code == 200
    assert again.get_json()["created"] == [] and again.get_json()["linked"] == []
    assert setup(client, admin_headers, year_start=2030, year_end=2026).status_code == 400

    overview = client.get("/api/admin/stunting/overview?year=2026&module=poverty").get_json()
    assert overview["annual"]["ready"] and len(overview["annual"]["items"]) == 8
    assert overview["thematic"]["code"] == "KMS"
    assert [item["polarity"] for item in overview["annual"]["items"]].count("netral") == 1


def fill(client, headers, code, year, value):
    indicator = next(
        item for item in client.get("/api/admin/development-indicators?limit=100").get_json()["items"]
        if item["code"] == code
    )
    response = client.put(
        f"/api/admin/development-indicators/{indicator['id']}/values",
        json={"achievements": [{"year": year, "value": value}]}, headers=headers,
    )
    assert response.status_code == 200, response.get_json()


def test_public_annual_summary_and_excel(client, admin_headers):
    assert client.get("/api/kemiskinan/annual").get_json()["ready"] is False
    setup(client, admin_headers)
    fill(client, admin_headers, "KMS-01", 2024, 5.0)
    fill(client, admin_headers, "KMS-01", 2025, 4.6)
    fill(client, admin_headers, "KMS-03", 2024, 500000)
    fill(client, admin_headers, "KMS-03", 2025, 530000)

    annual = client.get("/api/kemiskinan/annual").get_json()
    assert annual["ready"] and annual["years"] == [2024, 2025]
    assert [item["code"] for item in annual["indicators"]][:2] == ["KMS-01", "KMS-02"]
    cards = {card["code"]: card for card in client.get("/api/kemiskinan/summary").get_json()["annual"]["cards"]}
    assert cards["KMS-01"]["value"] == 4.6 and cards["KMS-01"]["trend"] == "better"
    assert cards["KMS-03"]["delta"] == 30000 and cards["KMS-03"]["trend"] is None  # netral
    assert cards["KMS-02"]["value"] is None

    excel = client.get("/api/kemiskinan/annual?format=excel")
    assert excel.status_code == 200 and excel.data[:2] == b"PK"


def test_public_budget_and_files_are_poverty_only(client, admin_headers, app):
    seed_budget(app, tag_name="Penanggulangan Kemiskinan")
    budget = client.get("/api/kemiskinan/budget").get_json()
    assert budget["total"] == 300_000 and budget["series"][-1]["year"] == 2026
    assert client.get("/api/stunting/budget").get_json()["total"] != 300_000
    assert client.get("/api/kemiskinan/budget?format=excel").status_code == 200

    for module, title in (("poverty", "SK TKPK"), ("stunting", "Perwal")):
        client.post(
            "/api/admin/stunting/files",
            data={"role": "document", "module": module, "title": title, "category": "regulasi",
                  "is_public": "1", "file": (BytesIO(PDF), f"{title}.pdf")},
            headers=admin_headers,
        )
    files = client.get("/api/kemiskinan/files").get_json()
    assert [item["title"] for item in files["groups"][0]["items"]] == ["SK TKPK"]
    item = files["groups"][0]["items"][0]
    assert item["download_url"] == f"/api/kemiskinan/files/{item['id']}/download"
    assert client.get(item["download_url"]).status_code == 200
    stunting_file = client.get("/api/stunting/files").get_json()["groups"][2]["items"][0]
    assert client.get(f"/api/kemiskinan/files/{stunting_file['id']}/download").status_code == 404
    assert client.get("/api/kemiskinan/options").get_json()["quarterly"]["ready"] is False


def test_poverty_site_pages_and_redirect(client):
    for path, marker in [
        ("/kemiskinan", "poverty-dashboard.js"),
        ("/kemiskinan/statistik", "poverty-statistics.js"),
        ("/kemiskinan/anggaran", "stunting-budget.js"),
        ("/kemiskinan/data-dukung", "stunting-files.js"),
    ]:
        html = client.get(path).get_data(as_text=True)
        assert marker in html and 'data-module="poverty"' in html
        assert "Kemiskinan Kota Tegal" in html and "partial:" not in html
        # Sub-menu kemiskinan menandai tepat satu halaman; menu publik menandai Tematik.
        sub = html.split('aria-label="Navigasi kemiskinan"')[1].split("</nav>")[0]
        assert sub.count('aria-current="page"') == 1
    for old, new in [("/poverty", "/kemiskinan"), ("/poverty/statistik?tab=triwulanan", "/kemiskinan/statistik?tab=triwulanan"),
                     ("/poverty/statistik", "/kemiskinan/statistik")]:
        response = client.get(old)
        assert response.status_code == 301 and response.headers["Location"] == new
    assert client.get("/poverty//evil.example").status_code == 404  # tidak pernah mengalihkan keluar situs
    # Halaman stunting tidak berubah modul.
    assert 'data-module' not in client.get("/stunting/anggaran").get_data(as_text=True)

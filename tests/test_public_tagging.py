"""Ringkasan publik /api/tagging: field yang dipakai rangkuman tagging dan anggaran tematik."""

from test_stunting import seed_budget


def tagging(client, query):
    stage_id = client.get("/api/stunting/budget").get_json()["stage_id"]
    return client.get(f"/api/tagging?year=2026&tahapan_id={stage_id}&{query}").get_json()


def test_tagging_summary_has_department_program_and_share(client, app):
    seed_budget(app)  # 2026: sub kegiatan bertanda 300.000 dari total APBD 1.000.000
    data = tagging(client, "tagging_code=11")
    summary = data["summary"]
    assert summary["department_count"] == 1 and summary["program_count"] == 1
    assert summary["subactivity_count"] == 1 and summary["budget"] == 300_000
    assert summary["total_apbd"] == 1_000_000 and summary["share_percent"] == 30.0
    assert summary["sub_unit_count"] == 1 and "package_count" in summary


def test_tagging_summary_without_tagging_is_empty(client, app):
    seed_budget(app)
    data = tagging(client, "tagging_code=999")
    summary = data["summary"]
    assert summary["budget"] == 0 and summary["department_count"] == 0 and summary["program_count"] == 0
    assert summary["share_percent"] == 0.0


def test_thematic_budget_pages_use_shared_tagging_view(client):
    for path in ("/stunting/anggaran", "/kemiskinan/anggaran"):
        html = client.get(path).get_data(as_text=True)
        assert "tagging-view.js" in html and 'id="tagging-summary"' in html and 'id="tagging-rows"' in html
        # Tanpa pilihan tahun/tahapan dan tanpa perkembangan antar tahun.
        for removed in ('id="budget-year"', 'id="budget-stage"', 'id="budget-series"', "Perkembangan antar tahun"):
            assert removed not in html


def test_dashboard_has_stunting_and_poverty_promo_cards(client):
    html = client.get("/").get_data(as_text=True)
    assert 'href="/stunting"' in html and 'href="/kemiskinan"' in html
    assert "portal-tematik.js" in html and "portal-stunting.js" not in html
    assert 'id="stunting-promo-stats"' in html and 'id="poverty-promo-stats"' in html


def test_tagging_items_carry_program_and_kegiatan(client, app):
    seed_budget(app)
    data = tagging(client, "tagging_code=11")
    item = data["items"][0]
    for key in ("program_id", "program_code", "program_name", "kegiatan_id", "kegiatan_code", "kegiatan_name"):
        assert item[key] not in (None, ""), key
    assert item["sub_kegiatan_code"].startswith(item["kegiatan_code"])
    assert data["summary"]["kegiatan_count"] == 1

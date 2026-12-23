"""Tagging sampai rekening belanja, realisasi sub tagging (e-Monev), dan rangkuman perbandingan."""

from io import BytesIO

import inspect
import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import select, text

from app.models import Indicator, JobLevel, Period, PerformanceResult, PerformanceTarget, Unit, Year
from conftest import budget_row, create_year_and_stage, import_budget, make_budget_workbook

UNIT = "1.01.0.00.0.00.01.0001"
ACTIVITY = "1.01.01.2.01.0001"
ATK, MAMIN = "5.1.02.01.01.0001", "5.1.02.01.01.0052"


def account_row(account, name, package, pagu):
    row = budget_row(UNIT, "Sekretariat Dinas", "1.01.01", ACTIVITY, pagu, package)
    row[16], row[17] = account, name
    return row


@pytest.fixture
def prepared(admin):
    stage_id = create_year_and_stage(admin)
    rows = [
        account_row(ATK, "Belanja ATK", "Paket A", 100),
        account_row(MAMIN, "Belanja Makan Minum", "Paket A", 200),
        account_row(ATK, "Belanja ATK", "Paket B", 400),
        account_row(MAMIN, "Belanja Makan Minum", None, 800),
    ]
    assert import_budget(admin, 2026, stage_id, make_budget_workbook(rows)).status_code == 201
    code = admin.post("/api/admin/tagging-types", json={"name": "Kemiskinan", "year": 2026}).get_json()["code"]
    strategy = admin.post(f"/api/admin/tagging-types/{code}/subtypes", json={"name": "Strategi 1"}).get_json()["id"]
    return {"admin": admin, "stage_id": stage_id, "code": code, "strategy": strategy}


def upload(prepared, rows, **extra):
    book = Workbook()
    book.active.append([
        "KODE SUB UNIT", "KODE SUB KEGIATAN", "NAMA PAKET/KELOMPOK",
        "KODE REKENING", "NAMA REKENING", "SUB TAGGING",
    ])
    for row in rows:
        book.active.append([UNIT, ACTIVITY, *row])
    output = BytesIO()
    book.save(output)
    data = {
        "file": (BytesIO(output.getvalue()), "tagging.xlsx"),
        "year": "2026", "tagging_code": str(prepared["code"]), "scope": "both", **extra,
    }
    response = prepared["admin"].post(
        "/api/admin/tagging-sub-kegiatan/import", data=data, content_type="multipart/form-data"
    )
    assert response.status_code in {200, 201}, response.get_json()
    return response.get_json()


def listing(client, prepared):
    return client.get(
        f"/api/tagging?year=2026&tahapan_id={prepared['stage_id']}&tagging_code={prepared['code']}&limit=50"
    ).get_json()


def admin_list(prepared, scope):
    return prepared["admin"].get(
        f"/api/admin/tagging?year=2026&tahapan_id={prepared['stage_id']}&scope={scope}&limit=50"
        f"&tagging_code={prepared['code']}"
    ).get_json()["items"]


def test_import_account_level(client, prepared):
    body = upload(prepared, [
        ["Paket A", ATK, None, "Strategi 1"],
        [None, None, "Belanja Makan Minum", None],
    ])
    # Baris kedua tanpa paket: rekening itu pada semua paket (Paket A dan tanpa paket).
    assert body["imported"] == 3 and body["warning_count"] == 0, body
    result = listing(client, prepared)
    assert result["total"] == 3
    assert result["summary"]["budget"] == 100 + 200 + 800
    assert {(i["paket_kelompok_name"], i["rekening_kode"]) for i in result["items"]} == {
        ("Paket A", ATK), ("Paket A", MAMIN), (None, MAMIN),
    }
    assert all(len(item["accounts"]) == 1 and not item["children"] for item in result["items"])
    items = admin_list(prepared, "rekening")
    assert len(items) == 3 and all(item["rekening_id"] for item in items)
    assert admin_list(prepared, "paket_kelompok") == []
    assert admin_list(prepared, "sub_kegiatan") == []


def test_account_import_narrows_whole_tag_and_unknown_account_warns(client, prepared):
    upload(prepared, [[None, None, None, None]])
    assert listing(client, prepared)["summary"]["budget"] == 1500
    body = upload(prepared, [["Paket B", ATK, None, None], [None, "9.9.9", None, None]])
    assert body["imported"] == 1 and body["warning_count"] == 1
    result = listing(client, prepared)
    assert result["total"] == 1 and result["summary"]["budget"] == 400


def test_overlapping_levels_are_counted_once(client, prepared):
    upload(prepared, [["Paket A", None, None, None], ["Paket A", ATK, None, None]])
    result = listing(client, prepared)
    assert result["total"] == 2 and result["summary"]["budget"] == 300
    assert result["summary"]["by_subtagging"]["total"]["budget"] == 300


def test_admin_save_account(client, prepared):
    admin = prepared["admin"]
    everything = admin.get(
        f"/api/admin/tagging?year=2026&tahapan_id={prepared['stage_id']}&scope=rekening&limit=50"
    ).get_json()["items"]
    assert len(everything) == 4
    item = next(i for i in everything if i["paket_kelompok_name"] == "Paket B")
    body = {
        "year": 2026, "scope": "rekening", "sub_unit_id": item["sub_unit_id"],
        "sub_kegiatan_id": item["sub_kegiatan_id"], "paket_kelompok_id": item["paket_kelompok_id"],
        "rekening_id": item["rekening_id"], "tagging_codes": [str(prepared["code"])],
    }
    assert admin.put("/api/admin/tagging", json=body).status_code == 200
    assert listing(client, prepared)["summary"]["budget"] == 400
    assert admin.put("/api/admin/tagging", json={**body, "rekening_id": None}).status_code == 400
    assert admin.put("/api/admin/tagging", json={**body, "tagging_codes": []}).status_code == 200
    assert listing(client, prepared)["total"] == 0


def test_filled_template_roundtrip_keeps_account(prepared):
    upload(prepared, [["Paket A", ATK, None, "Strategi 1"]])
    response = prepared["admin"].get(
        f"/api/admin/tagging-sub-kegiatan/template?year=2026&tagging_code={prepared['code']}&isi=1&scope=rekening"
    )
    book = load_workbook(BytesIO(response.data))
    assert [cell.value for cell in book["Tagging"][2]][4:] == ["Paket A", ATK, "Belanja ATK", "Strategi 1"]
    assert book["Referensi Rekening"].max_row == 5


def test_subtagging_realization_from_emonev_and_comparison_summary(app, client, prepared):
    upload(prepared, [["Paket A", ATK, None, "Strategi 1"]])
    item = listing(client, prepared)["items"][0]
    with app.extensions["apbd_session_factory"]() as session:
        level = session.scalar(select(JobLevel).where(JobLevel.name == "Sub Kegiatan"))
        indicator, unit, period = Indicator(name="i"), Unit(name="u"), Period(name="I")
        session.add_all([indicator, unit, period])
        session.flush()
        target = PerformanceTarget(
            organizational_unit_id=item["sub_unit_id"],
            year_id=session.scalar(select(Year.id).where(Year.name == 2026)),
            job_id=item["sub_kegiatan_id"], job_level_id=level.id,
            indicator_id=indicator.id, unit_id=unit.id, target=1,
        )
        session.add(target)
        session.flush()
        session.add(PerformanceResult(performance_target_id=target.id, period_id=period.id, realized_budget=75))
        session.commit()
    summary = listing(client, prepared)["summary"]["by_subtagging"]
    assert summary["items"][0]["realization"] == 75 and summary["total"]["realization"] == 75

    result = client.get(
        f"/api/perbandingan-anggaran?selection=stage:2026:{prepared['stage_id']}"
        f"&selection=tagging:2026:{prepared['code']}&tagging_tahapan=&tagging_tahapan={prepared['stage_id']}"
    ).get_json()
    assert [entry["budget"] for entry in result["summary"]] == [1500, 100]
    assert [entry["rekening_count"] for entry in result["summary"]] == [2, 1]
    assert [entry["paket_count"] for entry in result["summary"]] == [2, 1]


def test_comparison_keeps_package_level_for_rows_without_package(client, prepared):
    rows = client.get(
        f"/api/perbandingan-anggaran?selection=stage:2026:{prepared['stage_id']}&tagging_tahapan="
    ).get_json()["rows"]

    def walk(nodes, parents=()):
        for node in nodes:
            if node["level"] == "rekening":
                assert parents[-1] == "paket", node
            yield node["name"]
            yield from walk(node["children"], (*parents, node["level"]))

    assert "(Tanpa paket/kelompok)" in set(walk(rows))


def test_manual_tree_tags_any_level(client, prepared):
    admin, stage = prepared["admin"], prepared["stage_id"]
    base = f"/api/admin/tagging-tree?year=2026&tahapan_id={stage}"
    unit = admin.get(base).get_json()["sub_units"][0]["id"]
    query = f"{base}&sub_unit_id={unit}&tagging_code={prepared['code']}"
    tree = admin.get(query).get_json()
    item = tree["items"][0]
    packages = {pack["name"]: pack for pack in item["packages"]}
    assert set(packages) == {None, "Paket A", "Paket B"} and item["budget"] == 1500 and item["tags"] == []
    paket_a, account = packages["Paket A"]["id"], packages["Paket B"]["accounts"][0]["id"]
    body = {
        "year": 2026, "tahapan_id": stage, "tagging_code": prepared["code"],
        "sub_unit_id": unit, "sub_kegiatan_id": item["id"],
        "selections": [
            {"paket_kelompok_id": paket_a, "rekening_id": None, "subtagging_ids": [prepared["strategy"]]},
            {"paket_kelompok_id": packages["Paket B"]["id"], "rekening_id": account},
        ],
    }
    assert admin.put("/api/admin/tagging-tree", json=body).get_json() == {"saved": True, "count": 2}
    assert listing(client, prepared)["summary"]["budget"] == 700
    tags = admin.get(query).get_json()["items"][0]["tags"]
    assert sorted(tag["subtagging_ids"] for tag in tags) == [[], [prepared["strategy"]]]

    bad = {**body, "selections": [{"paket_kelompok_id": paket_a, "rekening_id": 9999}]}
    assert admin.put("/api/admin/tagging-tree", json=bad).status_code == 400
    wrong = {**body, "selections": [{"paket_kelompok_id": paket_a, "subtagging_ids": [9999]}]}
    assert admin.put("/api/admin/tagging-tree", json=wrong).status_code == 400
    assert listing(client, prepared)["summary"]["budget"] == 700

    whole = {**body, "selections": [{}, {"paket_kelompok_id": paket_a}]}
    assert admin.put("/api/admin/tagging-tree", json=whole).get_json()["count"] == 1
    assert listing(client, prepared)["summary"]["budget"] == 1500
    assert admin.put("/api/admin/tagging-tree", json={**body, "selections": []}).status_code == 200
    assert listing(client, prepared)["total"] == 0
    assert client.get(base).status_code == 401


def test_manual_tree_without_unit_lists_every_unit(prepared):
    admin, stage = prepared["admin"], prepared["stage_id"]
    base = f"/api/admin/tagging-tree?year=2026&tahapan_id={stage}&tagging_code={prepared['code']}"
    items = admin.get(base).get_json()["items"]
    assert items and all(item["sub_unit_id"] and item["sub_unit_name"] for item in items)


def test_delete_one_subactivity_from_stage(client, prepared):
    admin, stage = prepared["admin"], prepared["stage_id"]
    rows = client.get(f"/api/anggaran?year=2026&tahapan_id={stage}&format=all").get_json()["rows"]
    target = next(row for row in rows if row["level"] == "sub_kegiatan")
    url = (f"/api/admin/sub-kegiatan?year=2026&tahapan_id={stage}"
           f"&sub_unit_code={target['root_code']}&sub_kegiatan_code={target['code']}")
    assert client.delete(url).status_code == 401
    assert admin.delete(url).status_code == 200
    # Satu-satunya sub kegiatan: tahapan jadi kosong beserta riwayat impornya.
    assert client.get("/api/tahapan?year=2026").get_json()["tahapan"] == []
    assert admin.get("/api/admin/sub-kegiatan/imports?year=2026").get_json()["imports"] == []
    assert admin.delete(url).status_code != 200

    workbook = make_budget_workbook([account_row(ATK, "Belanja ATK", "Paket A", 100)])
    assert import_budget(admin, 2026, stage, workbook).status_code == 201
    assert admin.delete(f"/api/admin/sub-kegiatan/imports/{stage}?year=2026").status_code == 200
    assert client.get("/api/tahapan?year=2026").get_json()["tahapan"] == []


def test_route_arguments_match_view_signatures(client):
    """Konverter rute yang namanya tidak ada di fungsi view membuat permintaan gagal 500."""
    app = client.application
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        parameters = inspect.signature(app.view_functions[rule.endpoint]).parameters
        assert rule.arguments <= set(parameters), rule.rule


def test_delete_stage_data_without_import_history(client, prepared):
    admin, stage = prepared["admin"], prepared["stage_id"]
    with client.application.extensions["apbd_engine"].begin() as connection:
        connection.execute(text("DELETE FROM dataset_info"))
    url = f"/api/admin/sub-kegiatan/imports/{stage}?year=2026"
    assert admin.delete(url).get_json()["rows"] == 4
    assert client.get("/api/tahapan?year=2026").get_json()["tahapan"] == []
    assert admin.delete(url).status_code == 404

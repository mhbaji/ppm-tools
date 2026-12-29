"""Tagging dari daftar aturan: sub kegiatan di semua sub unit, disaring rekening."""

import json
from io import BytesIO

from openpyxl import load_workbook

from app.tagging_rules import build_rules_workbook
from test_tagging_account import ACTIVITY, ATK, MAMIN, listing, prepared  # noqa: F401


def send(prepared, subactivities, accounts, dry_run=True, accepted=()):
    data = {
        "file": (BytesIO(build_rules_workbook(subactivities, accounts)), "aturan.xlsx"),
        "year": "2026", "tagging_code": str(prepared["code"]),
        "dry_run": "1" if dry_run else "0", "accepted": json.dumps(list(accepted)),
    }
    return prepared["admin"].post(
        "/api/admin/tagging-rules/import", data=data, content_type="multipart/form-data"
    )


def test_rules_filter_accounts_and_replace(client, prepared):
    subactivities = [[ACTIVITY, "", "1. Mengurangi beban"]]
    accounts = [[ATK, "Belanja ATK", "Umum"], ["9.9.99", "Belanja Makan Minum", "Umum"]]
    report = send(prepared, subactivities, accounts).get_json()
    assert report["subactivities_matched"] == 1 and report["replaced"] == 0
    assert [stage["budget"] for stage in report["stages"]] == [500]
    pending = report["confirmations"]
    assert [item["code"] for item in pending] == [MAMIN] and listing(client, prepared)["total"] == 0

    assert send(prepared, subactivities, accounts, dry_run=False).status_code == 201
    assert listing(client, prepared)["summary"]["budget"] == 500
    applied = send(prepared, subactivities, accounts, False, [pending[0]["key"]]).get_json()
    assert applied["replaced"] == 2 and applied["strategies"] == ["Mengurangi beban"]
    assert listing(client, prepared)["summary"]["budget"] == 1500

    whole = send(prepared, subactivities, [], dry_run=False).get_json()
    assert whole["taggings"] == 1
    assert listing(client, prepared)["summary"]["budget"] == 1500


def test_rules_never_wipe_when_nothing_matches(client, prepared):
    assert send(prepared, [[ACTIVITY, ""]], [], dry_run=False).status_code == 201
    response = send(prepared, [["9.99.99.9.99.9999", "Tidak ada"]], [], dry_run=False)
    assert response.status_code == 400
    assert listing(client, prepared)["total"] == 1


def test_rules_template_download(client, prepared):
    assert client.get("/api/admin/tagging-rules/template").status_code == 401
    response = prepared["admin"].get("/api/admin/tagging-rules/template")
    book = load_workbook(BytesIO(response.data), read_only=True)
    assert book.sheetnames == ["Sub Kegiatan", "Rekening", "Petunjuk"]


def test_oppkpke_download(client, prepared):
    subactivities = [[ACTIVITY, "", "1. Mengurangi beban", "Langsung"]]
    assert send(prepared, subactivities, [], dry_run=False).status_code == 201
    query = f"/api/tagging?format=oppkpke&year=2026&tahapan_id={prepared['stage_id']}&tagging_code={prepared['code']}"
    response = client.get(query)
    assert response.status_code == 200, response.get_json(silent=True)
    book = load_workbook(BytesIO(response.data))
    assert book.sheetnames == ["Rangkuman", "Rincian"]
    total = listing(client, prepared)["summary"]["budget"]
    summary = list(book["Rangkuman"].values)
    assert ("Mengurangi beban", 1, total) in [row[1:4] for row in summary]
    rows = list(book["Rincian"].values)
    assert rows[3][:2] == ("No", "Strategi OPPKPKE")
    data = rows[6]
    assert data[:2] == (1, "Mengurangi beban") and data[10] == total
    assert data[7] and not data[9]  # dampak Langsung
    assert rows[7][1] == "Jumlah Mengurangi beban" and rows[-1][1] == "Total" and rows[-1][10] == total
    assert client.get("/api/tagging?format=oppkpke").status_code == 400

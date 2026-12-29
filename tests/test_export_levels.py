"""Unduhan bisa dibatasi sampai tingkat SKPD, Sub Unit, ... atau Rekening Belanja."""

from io import BytesIO

from openpyxl import load_workbook

from test_tagging_account import prepared  # noqa: F401


def test_budget_export_levels(client, prepared):
    def fetch(level, fmt="all"):
        return client.get(f"/api/anggaran?year=2026&tahapan_id={stage}&format={fmt}&level={level}")

    stage = client.get("/api/tahapan?year=2026").get_json()["tahapan"][0]["id"]
    units = fetch("sub_unit").get_json()["rows"]
    departments = fetch("perangkat_daerah").get_json()["rows"]
    assert {row["level"] for row in units} == {"skpd"}
    assert sum(row["pagu"] for row in departments) == sum(row["pagu"] for row in units)
    assert "rekening" in {row["level"] for row in fetch("rekening").get_json()["rows"]}
    sheet = load_workbook(BytesIO(fetch("program", "excel").data)).worksheets[0]
    assert sheet.max_row == 1 + len(fetch("program").get_json()["rows"])
    assert fetch("desa").status_code == 400


def test_comparison_lists_units_for_export(client, prepared):
    stage = client.get("/api/tahapan?year=2026").get_json()["tahapan"][0]["id"]
    result = client.get(f"/api/perbandingan-anggaran?selection=stage:2026:{stage}&format=all").get_json()
    assert result["units"]
    assert {row["sub_unit_code"] for row in result["rows"]} == {unit["code"] for unit in result["units"]}


def test_account_rows_carry_funding_source(client, prepared):
    stage = client.get("/api/tahapan?year=2026").get_json()["tahapan"][0]["id"]
    rows = client.get(
        f"/api/perbandingan-anggaran?selection=stage:2026:{stage}&format=all"
    ).get_json()["rows"]
    assert all("sumber_dana" in row for row in rows)
    items = client.get(f"/api/tagging?year=2026&tahapan_id={stage}").get_json()["items"]
    assert all("sumber_dana" in account for item in items for account in item["accounts"])

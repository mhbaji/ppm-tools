"""Public read APIs used by the Dashboard."""

import pytest
from openpyxl import load_workbook
from io import BytesIO

TOTAL_PAGU = 1_000_000 + 2_500_000 + 4_000_000


def test_years_and_stages(client, seeded):
    assert client.get("/api/years").get_json() == {"years": [2026]}
    body = client.get("/api/tahapan?year=2026").get_json()
    assert body["default_tahapan_id"] == seeded["stage_id"]
    assert [item["id"] for item in body["tahapan"]] == [seeded["stage_id"]]


def test_public_lookup_responses_are_briefly_cacheable(client, seeded):
    assert client.get("/api/years").headers["Cache-Control"] == "public, max-age=30"


@pytest.mark.parametrize(
    ("query", "status"),
    [
        ("year=abc&tahapan_id=1", 400),
        ("year=1999&tahapan_id=1", 404),
        ("year=2026&tahapan_id=x", 400),
        ("year=2026&tahapan_id=9999", 404),
        ("year=2026&tahapan_id={stage}&format=pdf", 400),
        ("year=2026&tahapan_id={stage}&search_level=salah", 400),
        ("year=2026&tahapan_id={stage}&skpd_code=9.99", 400),
    ],
)
def test_budget_rejects_invalid_parameters(client, seeded, query, status):
    response = client.get("/api/anggaran?" + query.format(stage=seeded["stage_id"]))
    assert response.status_code == status
    assert "error" in response.get_json()


def test_budget_paginated_root_rows_sum_to_total(client, seeded):
    body = client.get(f"/api/anggaran?year=2026&tahapan_id={seeded['stage_id']}").get_json()
    assert body["paginated"] is True
    roots = [row for row in body["rows"] if row["parent_key"] is None]
    assert roots, body
    assert sum(row["pagu"] for row in roots) == TOTAL_PAGU


def test_budget_search_filters_rows(client, seeded):
    url = f"/api/anggaran?year=2026&tahapan_id={seeded['stage_id']}&q=Sekolah+Dasar"
    body = client.get(url).get_json()
    assert body["paginated"] is False
    roots = [row for row in body["rows"] if row["parent_key"] is None]
    assert sum(row["pagu"] for row in roots) == 4_000_000


def test_budget_public_rows_include_accounts(client, seeded):
    url = f"/api/anggaran?year=2026&tahapan_id={seeded['stage_id']}&format=all"
    rows = client.get(url).get_json()["rows"]
    accounts = [row for row in rows if row["level"] == "rekening"]
    assert accounts and all(row["code"] and row["name"] for row in accounts)
    keys_with_children = {row["parent_key"] for row in rows if row["parent_key"]}
    for row in rows:
        assert row["has_children"] == (row["row_key"] in keys_with_children)


def test_budget_excel_includes_accounts_only_when_requested(client, seeded):
    def codes(extra):
        url = f"/api/anggaran?year=2026&tahapan_id={seeded['stage_id']}&format=excel{extra}"
        sheet = load_workbook(BytesIO(client.get(url).data), read_only=True).worksheets[0]
        return [row[0] for row in sheet.iter_rows(values_only=True)]

    assert len(codes("&detail=rekening")) > len(codes(""))


def test_budget_excel_export(client, seeded):
    url = f"/api/anggaran?year=2026&tahapan_id={seeded['stage_id']}&format=excel"
    response = client.get(url)
    assert response.status_code == 200
    assert response.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    workbook = load_workbook(BytesIO(response.data), read_only=True)
    assert workbook.sheetnames


def test_sub_units_for_year(client, seeded):
    codes = {item["code"] for item in client.get("/api/sub-units?year=2026").get_json()["sub_units"]}
    assert codes == {"1.01.0.00.0.00.01.0001", "1.01.0.00.0.00.01.0002"}

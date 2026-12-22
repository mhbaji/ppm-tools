"""Rekap DTSEN triwulanan: parser, Periksa → Terapkan, kelengkapan, dan penolakan data perorangan."""

from io import BytesIO

from openpyxl import Workbook

from test_stunting import admin_headers  # noqa: F401 (fixture)

from app.poverty_importing import guess_period
from app.stunting_catalog import POVERTY_GROUPS, REGION_SEED

NAME = "11112026- Rekap DTSEN Kota Tegal.xls"


def make_workbook(extra_header=None, broken_total=False) -> bytes:
    """Tiru format asli: dua baris header, baris semu per kecamatan, lalu TOTAL."""
    workbook = Workbook()
    sheet = workbook.active
    top = ["KECAMATAN", "KELURAHAN", "JUMLAH KELUARGA", "JUMLAH INDIVIDU"]
    sub = [None] * 4
    for _, _, header in POVERTY_GROUPS:
        top += [header.upper().replace("6 10", "6 - 10"), None]
        sub += ["KELUARGA", "INDIVIDU"]
    if extra_header:
        top.append(extra_header)
    sheet.append(top)
    sheet.append(sub)
    zero = [0] * (2 + 2 * len(POVERTY_GROUPS))
    # Tiap kelompok 1 keluarga / 3 individu; 7 kelompok membentuk jumlah, Nonaktif di luar.
    village_values = [7, 21] + [1, 3] * len(POVERTY_GROUPS)
    count = 0
    sheet.append(["Kota Tegal", "Kota Tegal", *zero])
    for _, district, villages in REGION_SEED:
        sheet.append([district, "Margadana1" if district == "Margadana" else district, *zero])
        for _, village, _ in villages:
            sheet.append([district, village, *village_values])
            count += 1
    totals = [value * count for value in village_values]
    if broken_total:
        totals[0] += 1
    sheet.append(["TOTAL", None, *totals])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def send(client, headers, content, dry_run="1", **fields):
    data = {
        "module": "poverty", "source": "poverty_bnba", "year": "2026", "period": "4",
        "dry_run": dry_run, "file": (BytesIO(content), NAME), **fields,
    }
    return client.post("/api/admin/stunting/import", data=data, headers=headers)


def test_guess_period_from_filename():
    assert guess_period(NAME) == {"year": 2026, "quarter": 4, "data_date": "2026-11-11"}
    assert guess_period("rekap.xlsx") == {}


def test_check_then_apply_and_view(client, admin_headers):
    detect = client.post(
        "/api/admin/stunting/detect",
        data={"module": "poverty", "file": (BytesIO(make_workbook()), NAME)}, headers=admin_headers,
    ).get_json()
    assert detect["source"] == "poverty_bnba" and detect["quarter"] == 4

    checked = send(client, admin_headers, make_workbook())
    assert checked.status_code == 200, checked.get_json()
    body = checked.get_json()
    assert body["summary"]["villages"] == 27 and body["preview"]["total"]["dtsen_total_households"] == 189
    overview = "/api/admin/stunting/overview?year=2026&module=poverty"
    assert client.get(overview).get_json()["quarters"][3]["report"] is None

    applied = send(client, admin_headers, make_workbook(), dry_run="0").get_json()
    assert applied["file"]["is_public"] is False and applied["file"]["filename"].endswith(".xlsx")
    assert send(client, admin_headers, make_workbook(), dry_run="0").status_code == 200  # ganti data

    report = client.get(overview).get_json()["quarters"][3]["report"]
    assert report["has_data"] and report["total"]["dtsen_d1_persons"] == 81
    assert report["source_file"] and report["data_pulled_at"].startswith("2026-11-11")
    detail = client.get(f"/api/admin/stunting/reports/{report['id']}/dtsen").get_json()
    assert [len(item["villages"]) for item in detail["districts"]] == [8, 5, 7, 7]

    files = client.get("/api/admin/stunting/files?module=poverty&role=source_data&current=1").get_json()
    assert files["total"] == 1
    assert client.get("/api/kemiskinan/files").get_json()["total"] == 0
    stunting = client.get("/api/admin/stunting/overview?year=2026").get_json()
    assert "poverty_bnba" not in [item["code"] for item in stunting["sources"]]


def test_public_quarterly(client, admin_headers):
    assert client.get("/api/kemiskinan/quarterly").status_code == 404
    assert client.get("/api/kemiskinan/summary").get_json()["quarterly"] == {"ready": False}
    send(client, admin_headers, make_workbook(), dry_run="0")
    send(client, admin_headers, make_workbook(), dry_run="0", period="3")
    summary = client.get("/api/kemiskinan/summary").get_json()["quarterly"]
    assert summary["ready"] and summary["quarter"] == 4 and summary["total"]["dtsen_d1_households"] == 27
    data = client.get("/api/kemiskinan/quarterly?year=2026&quarter=3").get_json()
    assert data["quarter"] == 3 and len(data["periods"]) == 2 and len(data["trend"]) == 2
    assert [item["quarter"] for item in data["trend"]] == [3, 4]
    assert len(data["trend"][0]["districts"]) == 4 and data["trend"][0]["districts"][0]["villages"]
    excel = client.get("/api/kemiskinan/quarterly?format=excel")
    assert excel.status_code == 200 and excel.data[:2] == b"PK"


def test_rejects_bad_files(client, admin_headers):
    wrong_total = send(client, admin_headers, make_workbook(broken_total=True), dry_run="0")
    assert wrong_total.status_code == 400 and "TOTAL" in wrong_total.get_json()["errors"][0]
    personal = send(client, admin_headers, make_workbook(extra_header="NIK"))
    assert personal.status_code == 400 and "perorangan" in personal.get_json()["error"]
    assert send(client, admin_headers, make_workbook(), period="5").status_code == 400
    assert send(client, admin_headers, make_workbook(), module="stunting").status_code == 400

"""Modul Stunting: seed wilayah, impor bulanan & Bangda, file, API publik."""

from io import BytesIO

import pytest
from openpyxl import Workbook

from app.models import (
    BudgetDetail,
    DevelopmentIndicator,
    IndicatorAchievement,
    IndicatorTagging,
    IndicatorTaggingType,
    IndicatorTarget,
    PackageGroup,
    Unit,
    Department,
    Activity,
    Affair,
    AffairField,
    OrganizationalUnit,
    Program,
    Stage,
    StuntingRegion,
    Subactivity,
    SubactivityTagging,
    TaggingType,
    Year,
)
from app.stunting_importing import parse_number

from conftest import csrf_token

VILLAGES = [
    ("TEGAL SELATAN", "DEBONG KULON"), ("TEGAL SELATAN", "DEBONG TENGAH"), ("TEGAL SELATAN", "RANDUGUNTING"),
    ("BANDUNG", "KALINYAMAT WETAN"), ("BANDUNG", "BANDUNG"), ("BANDUNG", "DEBONG KIDUL"),
    ("BANDUNG", "TUNON"), ("BANDUNG", "KETUREN"),
    ("TEGAL TIMUR", "PANGGUNG"), ("TEGAL TIMUR", "MANGKUKUSUMAN"), ("TEGAL TIMUR", "MINTARAGEN"),
    ("SLEROK", "KEJAMBON"), ("SLEROK", "SLEROK"),
    ("TEGAL BARAT", "KRATON"), ("TEGAL BARAT", "TEGALSARI"), ("TEGAL BARAT", "MUARAREJA"),
    ("DEBONG LOR", "PESURUNGAN KIDUL"), ("DEBONG LOR", "DEBONG LOR"), ("DEBONG LOR", "KEMANDUNGAN"),
    ("DEBONG LOR", "PEKAUMAN"),
    ("MARGADANA", "MARGADANA"), ("MARGADANA", "KALINYAMAT KULON"), ("MARGADANA", "SUMURPANGGANG"),
    ("MARGADANA", "PESURUNGAN LOR"),
    ("KALIGANGSA", "KALIGANGSA"), ("KALIGANGSA", "KRANDON"), ("KALIGANGSA", "CABAWAN"),
]


def village_counts(index):
    """Angka sintetis yang konsisten: S=100, D=98; TB/U 1 sangat pendek + 4 pendek."""
    bbu = [1, 9, 84, 4, 0]
    tbu = [1, 4, 92, 1, 0]
    bbtb = [0, 6, 88, 3, 1, 0]
    if index == 0:
        tbu = [2, 6, 89, 1, 0]
    return 100, bbu, tbu, bbtb, 98


def make_monthly_workbook(month_name="FEBRUARI", year=2026, villages=VILLAGES, break_total=False,
                          wrong_percent=False, drop_column=None, bad_value=None, balita=False):
    """``balita=True`` meniru rekap e-PPGBM 0-59 bulan: kolom "Sasaran", "entry", "%entry"."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.append([f"HASIL PENIMBANGAN {'BALITA (0-59' if balita else 'BADUTA (0-23'} BULAN) BULAN {month_name} {year} "
                  f"( Data Tarikan Tanggal : 15-03-{year} pukul 13.07 )"])
    sheet.append([])
    top = ["No", "PUSKESMAS", "Desa/Kelurahan", "Sasaran (S)", "BB/U", None, None, None, None,
           "TB/U", None, None, None, None, "BB/TB", None, None, None, None, None,
           "D", "% D/S", "underweight", "%underweight", "stunting", "%stunting", "Wasting", "%wasting"]
    if balita:
        top[3], top[20], top[21] = "Sasaran", "entry", "%entry"
    sub = [None, None, None, None, "Sangat Kurang", "Kurang", "Berat Badan Normal", "Risiko Lebih", "Outlier",
           "Sangat Pendek", "Pendek", "Normal", "Tinggi", "Outlier",
           "Gizi Buruk", "Gizi Kurang", "Normal", "Risiko Gizi Lebih", "Gizi Lebih", "Obesitas"] + [None] * 8
    if drop_column is not None:
        sub[drop_column] = "Kolom Lain"
    sheet.append(top)
    sheet.append(sub)
    totals = [0] * 18
    for index, (health_center, name) in enumerate(villages):
        target, bbu, tbu, bbtb, measured = village_counts(index)
        values = [target, *bbu, *tbu, *bbtb, measured]
        totals = [a + b for a, b in zip(totals, values)]
        if bad_value is not None and index == 1:
            values[2] = bad_value  # kolom BB/U Kurang
        stunting = tbu[0] + tbu[1]
        percent = stunting / measured + (0.01 if wrong_percent and index == 2 else 0)
        sheet.append([index + 1, health_center, name, *values, measured / target,
                      bbu[0] + bbu[1], (bbu[0] + bbu[1]) / measured, stunting, percent,
                      bbtb[0] + bbtb[1], (bbtb[0] + bbtb[1]) / measured])
    if break_total:
        totals[0] += 1
    sheet.append(["JUMLAH", None, None, *totals])
    sheet.append([None, "Kepala Dinas Kesehatan"])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


BANGDA_HTML = """<html><body>
<table><thead><tr><th>No</th><th>Nama Desa</th><th>Jumlah Penduduk</th><th>Jumlah Ibu Hamil</th>
<th>Jumlah Ibu Hamil KEK</th><th>Action</th></tr></thead></table>
<table><thead><tr><th>No</th><th>Nama Desa</th><th>Jumlah Penduduk</th><th>Jumlah Ibu Hamil</th>
<th>Jumlah Ibu Hamil KEK</th><th>Action</th></tr></thead>
<tbody>
<tr><td>1</td><td>Kejambon</td><td>14.146</td><td>76</td><td>15</td><td>Approved</td></tr>
<tr><td>2</td><td>Slerok</td><td>19.472</td><td>119</td><td>36</td><td>Approved</td></tr>
</tbody></table></body></html>"""

SERVICES_HTML = """<html><body><table>
<tr><th>No</th><th>Nama Desa</th><th>01Jumlah ibu hamil KEK yang mendapatkan tambahan asupan gizi</th>
<th>28Kepemilikan Jaminan Kesehatan Nasional</th><th>31Jumlah Desa/kelurahan yang memiliki program</th></tr>
<tr><td>1</td><td>Kejambon</td><td>8</td><td>11,931</td><td>1</td></tr>
</table></body></html>"""


def login(client, app):
    token = csrf_token(client)
    from conftest import ADMIN_PASSWORD, ADMIN_USERNAME

    response = client.post(
        "/api/auth/login",
        json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200
    return {"X-CSRF-Token": csrf_token(client)}


@pytest.fixture
def admin_headers(client, app):
    return login(client, app)


def post_import(client, headers, content, filename="rekap.xlsx", **fields):
    data = {"source": "nutrition_monthly", "year": "2026", "period": "2", "dry_run": "1", **fields}
    data["file"] = (BytesIO(content), filename)
    return client.post("/api/admin/stunting/import", data=data, headers=headers)


def test_regions_seeded(app):
    with app.extensions["apbd_session_factory"]() as session:
        regions = session.query(StuntingRegion).all()
    districts = [item for item in regions if item.level == "district"]
    villages = [item for item in regions if item.level == "village"]
    assert len(districts) == 4 and len(villages) == 27
    margadana = {item.code for item in regions if item.name == "Margadana"}
    assert margadana == {"kec-margadana", "kel-margadana"}
    by_name = {item.name: item for item in regions}
    assert by_name["Pesurungan Lor"].parent_id == by_name["Sumurpanggang"].parent_id


@pytest.mark.parametrize(
    "raw, expected",
    [("14.146", 14146), ("4,821", 4821), (12, 12), ("12,5", 12.5), (None, None), ("", None), ("-", None)],
)
def test_parse_number(raw, expected):
    assert parse_number(raw) == expected


def test_import_requires_admin_and_csrf(client, admin_headers):
    anonymous = client.application.test_client()
    assert post_import(anonymous, {}, make_monthly_workbook()).status_code == 401
    assert post_import(client, {}, make_monthly_workbook()).status_code == 403


def test_monthly_dry_run_then_apply(client, admin_headers):
    content = make_monthly_workbook()
    response = post_import(client, admin_headers, content)
    report = response.get_json()
    assert response.status_code == 200, report
    assert report["summary"]["villages"] == 27
    assert report["summary"]["pulled_at"] == "2026-03-15 13:07"
    total = report["preview"]["total"]["derived"]
    assert total["stunting"]["count"] == 27 * 5 + 3
    # Belum diterapkan: publik belum punya data.
    assert client.get("/api/stunting/monthly?year=2026&month=2").status_code == 404

    response = post_import(client, admin_headers, content, dry_run="0")
    assert response.status_code == 200
    data = client.get("/api/stunting/monthly?year=2026&month=2&level=district").get_json()
    assert [row["name"] for row in data["rows"]] == ["Tegal Selatan", "Tegal Timur", "Tegal Barat", "Margadana"]
    assert data["total"]["derived"]["stunting"]["percent"] == round(138 / (27 * 98) * 100, 2)
    assert data["report"]["status"] == "draft"
    by_health_center = client.get("/api/stunting/monthly?year=2026&month=2&level=health_center").get_json()
    assert len(by_health_center["rows"]) == 8

    # Unggah ulang mengganti angka; Excel lama jadi riwayat privat.
    post_import(client, admin_headers, content, dry_run="0")
    files = client.get("/api/admin/stunting/files?role=source_data").get_json()["items"]
    assert len(files) == 2 and sum(item["is_current"] for item in files) == 1
    assert all(not item["is_public"] for item in files)


def test_monthly_balita_file_with_entry_columns(client, admin_headers):
    """Rekap balita 0-59 bulan memakai "entry"/"%entry" untuk D dan D/S, dan tetap terbaca."""
    content = make_monthly_workbook(month_name="JUNI", balita=True)
    report = post_import(client, admin_headers, content, period="6").get_json()
    assert report["summary"]["villages"] == 27, report
    assert report["errors"] == []
    assert report["preview"]["total"]["derived"]["coverage"]["denominator"] == 27 * 100


def test_monthly_errors_block_everything(client, admin_headers):
    response = post_import(client, admin_headers, make_monthly_workbook(break_total=True), dry_run="0")
    assert response.status_code == 400
    assert any("JUMLAH" in message for message in response.get_json()["errors"])

    response = post_import(client, admin_headers, make_monthly_workbook(wrong_percent=True))
    assert response.status_code == 400
    assert any("%stunting" in message for message in response.get_json()["errors"])

    villages = list(VILLAGES)
    villages[0] = ("TEGAL SELATAN", "DESA ANTAH")
    response = post_import(client, admin_headers, make_monthly_workbook(villages=villages))
    assert response.status_code == 400
    assert "tidak dikenal" in response.get_json()["errors"][0]

    response = post_import(client, admin_headers, make_monthly_workbook(drop_column=10))
    assert response.status_code == 400
    assert "Kolom wajib" in response.get_json()["error"]
    assert client.get("/api/admin/stunting/overview?year=2026").get_json()["months"][1]["report"] is None


def test_monthly_alias_and_month_warning(client, admin_headers):
    villages = list(VILLAGES)
    villages[0] = ("TEGAL SELATAN", "KEL. DEBONG KULON")
    response = post_import(client, admin_headers, make_monthly_workbook(villages=villages))
    assert response.status_code == 200  # awalan "KEL." dibuang saat normalisasi

    response = post_import(client, admin_headers, make_monthly_workbook(month_name="MARET"))
    assert response.status_code == 200
    assert "Maret 2026" in response.get_json()["warnings"][0]

    regions = client.get("/api/admin/stunting/regions").get_json()
    village = next(item for item in regions["villages"] if item["name"] == "Debong Kulon")
    response = client.post(
        f"/api/admin/stunting/regions/{village['id']}/aliases", json={"alias": "Ds Antah"}, headers=admin_headers
    )
    assert response.status_code == 201
    villages[0] = ("TEGAL SELATAN", "DESA ANTAH")
    assert post_import(client, admin_headers, make_monthly_workbook(villages=villages)).status_code == 200


def test_xls_and_future_month_rejected(client, admin_headers):
    response = post_import(client, admin_headers, b"\xd0\xcf\x11\xe0" + b"0" * 100, filename="rekap.xls")
    assert response.status_code == 400
    assert ".xlsx" in response.get_json()["error"]
    response = post_import(client, admin_headers, make_monthly_workbook(), year="2099")
    assert response.status_code == 400


def test_bangda_html_import_and_semester_api(client, admin_headers):
    response = post_import(
        client, admin_headers, BANGDA_HTML.encode(), filename="Data Sasaran.mhtml",
        source="bangda_targets", year="2025", period="1", district="kec-tegal-timur", dry_run="0",
    )
    report = response.get_json()
    assert response.status_code == 200, report
    assert report["summary"]["villages"] == 2
    data = client.get("/api/stunting/semester?year=2025&semester=1&source=bangda_targets").get_json()
    assert data["totals"]["population"] == 14146 + 19472
    assert data["districts_missing"] == ["Tegal Selatan", "Tegal Barat", "Margadana"]

    # Kelurahan di luar kecamatan terpilih ditolak.
    response = post_import(
        client, admin_headers, BANGDA_HTML.encode(), filename="x.html",
        source="bangda_targets", year="2025", period="1", district="kec-margadana",
    )
    assert response.status_code == 400

    # Cakupan kota tidak boleh dicampur dengan per kecamatan.
    response = post_import(
        client, admin_headers, BANGDA_HTML.encode(), filename="x.html",
        source="bangda_targets", year="2025", period="1", dry_run="0",
    )
    assert response.status_code == 409

    response = post_import(
        client, admin_headers, SERVICES_HTML.encode(), filename="capaian.html",
        source="bangda_services", year="2025", period="1", district="kec-tegal-timur", dry_run="0",
    )
    assert response.status_code == 200
    services = client.get("/api/stunting/semester?year=2025&semester=1&source=bangda_services").get_json()
    assert services["totals"]["service_28"] == 11931
    assert services["totals"]["service_31"] == 1

    files = client.get("/api/stunting/files?group=semester").get_json()
    assert len(files["groups"][0]["items"]) == 2
    download = client.get(files["groups"][0]["items"][0]["download_url"])
    assert download.status_code == 200
    assert download.mimetype == "application/octet-stream"
    assert "attachment" in download.headers["Content-Disposition"]


def test_pdf_and_documents(client, admin_headers):
    post_import(client, admin_headers, make_monthly_workbook(), dry_run="0")
    fields = {"role": "official_pdf", "source": "nutrition_monthly", "year": "2026", "period": "2"}
    bad = client.post(
        "/api/admin/stunting/files",
        data={**fields, "file": (BytesIO(b"<html>bukan pdf"), "a.pdf")},
        headers=admin_headers,
    )
    assert bad.status_code == 400
    response = client.post(
        "/api/admin/stunting/files",
        data={**fields, "file": (BytesIO(b"%PDF-1.4\n%uji\n"), "feb.pdf")},
        headers=admin_headers,
    )
    assert response.status_code == 201
    assert client.get("/api/stunting/monthly?year=2026&month=2").get_json()["report"]["status"] == "final"

    document = client.post(
        "/api/admin/stunting/files",
        data={"role": "document", "title": "SK TPPS", "category": "regulasi", "year": "2026",
              "is_public": "0", "file": (BytesIO(b"%PDF-1.4\n%sk\n"), "sk.pdf")},
        headers=admin_headers,
    ).get_json()
    public = client.get("/api/stunting/files").get_json()
    assert public["total"] == 1  # PDF bulanan saja; dokumen privat dan Excel bulanan tidak tampil
    assert client.get(f"/api/stunting/files/{document['id']}/download").status_code == 404
    client.patch(f"/api/admin/stunting/files/{document['id']}", json={"is_public": True}, headers=admin_headers)
    assert client.get(f"/api/stunting/files/{document['id']}/download").status_code == 200

    too_big = b"%PDF-1.4\n" + b"0" * (21 * 1024 * 1024)
    response = client.post(
        "/api/admin/stunting/files",
        data={**fields, "file": (BytesIO(too_big), "besar.pdf")},
        headers=admin_headers,
    )
    assert response.status_code == 413

    assert client.delete(f"/api/admin/stunting/files/{document['id']}", headers=admin_headers).status_code == 200
    assert client.get(f"/api/admin/stunting/files/{document['id']}/download").status_code == 404


def test_draft_hidden_when_disabled(client, admin_headers, app):
    post_import(client, admin_headers, make_monthly_workbook(), dry_run="0")
    app.config["STUNTING_SHOW_DRAFT"] = False
    assert client.get("/api/stunting/monthly?year=2026&month=2").status_code == 404
    assert client.get("/api/stunting/summary").get_json()["latest"] is None


def test_summary_trend_and_annual(client, admin_headers):
    post_import(client, admin_headers, make_monthly_workbook(), dry_run="0")
    post_import(client, admin_headers, make_monthly_workbook(month_name="JANUARI"), period="1", dry_run="0")
    summary = client.get("/api/stunting/summary").get_json()
    assert summary["latest"]["report"]["period_label"] == "Februari 2026"
    assert summary["latest"]["previous"]["label"] == "Januari 2026"
    assert len(summary["trend"]) == 2
    assert summary["latest"]["top_villages"][0]["name"] == "Debong Kulon"
    annual = client.get("/api/stunting/annual").get_json()["recap"][0]
    assert annual["february"]["label"] == "Februari" and annual["august"] is None
    excel = client.get("/api/stunting/monthly?year=2026&month=2&level=village&format=excel")
    assert excel.status_code == 200 and excel.mimetype.endswith("sheet")


def seed_budget(app, tag_name="Stunting"):
    with app.extensions["apbd_session_factory"].begin() as session:
        year = Year(name=2026)
        session.add(year)
        session.flush()
        stage = Stage(code=1, name="Penetapan APBD", year_id=year.id)
        department = Department(code="1.02", name="Dinas Kesehatan", year_id=year.id)
        unit = OrganizationalUnit(code="1.02.01", name="Dinas Kesehatan", year_id=year.id)
        affair = Affair(code="1", name="Wajib", year_id=year.id)
        field = AffairField(code="1.02", name="Kesehatan", year_id=year.id)
        program = Program(code="1.02.02", name="Program Pemenuhan Upaya Kesehatan", year_id=year.id)
        activity = Activity(code="1.02.02.2.01", name="Kegiatan", year_id=year.id)
        tagged = Subactivity(code="1.02.02.2.01.0001", name="Gizi masyarakat", year_id=year.id)
        other = Subactivity(code="1.02.02.2.01.0002", name="Lainnya", year_id=year.id)
        session.add_all([stage, department, unit, affair, field, program, activity, tagged, other])
        session.flush()
        for subactivity, amount in ((tagged, 300_000), (other, 700_000)):
            session.add(BudgetDetail(
                year_id=year.id, stage_id=stage.id, department_id=department.id,
                organizational_unit_id=unit.id, affair_id=affair.id, affair_field_id=field.id,
                program_id=program.id, activity_id=activity.id, subactivity_id=subactivity.id, budget=amount,
            ))
        tagging = TaggingType(code=11, name=tag_name, year_id=year.id)
        session.add(tagging)
        session.flush()
        session.add(SubactivityTagging(
            year_id=year.id, organizational_unit_id=unit.id, subactivity_id=tagged.id, tagging_type_id=tagging.id,
        ))
        return tagging.id


def test_budget_from_tagging(client, admin_headers, app):
    tagging_id = seed_budget(app, tag_name="Percepatan Penurunan Prevalensi")
    data = client.get("/api/stunting/budget?year=2026").get_json()
    assert data["tagging"] is None and data["total"] == 0  # nama tidak memuat "stunting"

    response = client.put(
        "/api/admin/stunting/budget-tagging", json={"year": 2026, "tagging_type_id": tagging_id}, headers=admin_headers
    )
    assert response.status_code == 200
    data = client.get("/api/stunting/budget?year=2026").get_json()
    assert data["total"] == 300_000 and data["total_budget_all"] == 1_000_000
    assert data["share_percent"] == 30.0
    assert data["departments"][0]["name"] == "Dinas Kesehatan"
    assert "series" not in data and data["stage"] == "Penetapan APBD"
    assert data["department_count"] == 1 and data["program_count"] == 1 and data["reason"] == "ok"
    assert client.get("/api/stunting/budget?year=2026&format=excel").status_code == 200


def test_budget_auto_detects_stunting_name(client, app):
    seed_budget(app)
    assert client.get("/api/stunting/budget").get_json()["total"] == 300_000


def test_delete_report_removes_files(client, admin_headers, app):
    post_import(client, admin_headers, make_monthly_workbook(), dry_run="0")
    overview = client.get("/api/admin/stunting/overview?year=2026").get_json()
    report_id = overview["months"][1]["report"]["id"]
    storage = app.config["STUNTING_FILE_DIR"]
    assert any(storage.rglob("*.xlsx"))
    assert client.delete(f"/api/admin/stunting/reports/{report_id}", headers=admin_headers).status_code == 200
    assert not any(storage.rglob("*.xlsx"))
    assert client.get("/api/stunting/monthly?year=2026&month=2").status_code == 404


def test_public_pages_served(client):
    for path in ("/stunting", "/stunting/statistik", "/stunting/anggaran", "/stunting/data-dukung", "/admin/stunting"):
        assert client.get(path).status_code == 200, path


@pytest.mark.parametrize("bad_value, message", [("sembilan", "bukan angka"), (-3, "negatif"), (2.5, "bilangan bulat")])
def test_monthly_rejects_bad_numbers(client, admin_headers, bad_value, message):
    response = post_import(client, admin_headers, make_monthly_workbook(bad_value=bad_value))
    assert response.status_code == 400
    assert any(message in error and "Baris" in error for error in response.get_json()["errors"])


def test_unknown_names_listed_for_alias(client, admin_headers):
    villages = list(VILLAGES)
    villages[3] = ("BANDUNG", "KALINYAMAT WTN")
    response = post_import(client, admin_headers, make_monthly_workbook(villages=villages))
    assert response.status_code == 400
    unknown = response.get_json()["unknown_names"]
    assert [item["name"] for item in unknown] == ["KALINYAMAT WTN"] and unknown[0]["line"] > 4
    regions = client.get("/api/admin/stunting/regions").get_json()["villages"]
    target = next(item for item in regions if item["name"] == "Kalinyamat Wetan")
    response = client.post(
        f"/api/admin/stunting/regions/{target['id']}/aliases", json={"alias": unknown[0]["name"]}, headers=admin_headers
    )
    assert response.status_code == 201
    response = post_import(client, admin_headers, make_monthly_workbook(villages=villages))
    assert response.status_code == 200 and response.get_json()["unknown_names"] == []


def test_overview_budget_notice(client, admin_headers, app):
    notice = client.get("/api/admin/stunting/overview?year=2026").get_json()["budget"]
    assert notice["state"] == "no_budget"
    seed_budget(app, tag_name="Prioritas Daerah")
    notice = client.get("/api/admin/stunting/overview?year=2026").get_json()["budget"]
    assert notice["state"] == "no_tagging_type"
    with app.extensions["apbd_session_factory"].begin() as session:
        year_id = session.query(Year.id).filter(Year.name == 2026).scalar()
        session.add(TaggingType(code=12, name="Stunting", year_id=year_id))
    notice = client.get("/api/admin/stunting/overview?year=2026").get_json()["budget"]
    assert notice["state"] == "no_tagged_subactivity" and notice["stage"] == "Penetapan APBD"


def test_summary_thematic_target(client, app):
    assert client.get("/api/stunting/summary").get_json()["thematic_target"] is None
    with app.extensions["apbd_session_factory"].begin() as session:
        unit = Unit(name="persen")
        document = IndicatorTaggingType(code="STUNTING", name="Tematik Stunting", category="tematik",
                                        year_start=2025, year_end=2029)
        other = DevelopmentIndicator(code="IND-1", name="Cakupan imunisasi", unit=unit, level="daerah",
                                     polarity="positif")
        main = DevelopmentIndicator(code="IND-2", name="Prevalensi stunting (SSGI/SKI)", unit=unit, level="daerah",
                                    polarity="negatif")
        session.add_all([unit, document, other, main])
        session.flush()
        session.add_all([
            IndicatorTagging(indicator_id=other.id, tagging_type_id=document.id, sort_order=1),
            IndicatorTagging(indicator_id=main.id, tagging_type_id=document.id, sort_order=2),
            IndicatorTarget(indicator_id=main.id, tagging_type_id=document.id, year=2025, value=18),
            IndicatorTarget(indicator_id=main.id, tagging_type_id=document.id, year=2026, value=16.5),
            IndicatorAchievement(indicator_id=main.id, year=2024, value=19.8, note="SKI 2024"),
        ])
    target = client.get("/api/stunting/summary").get_json()["thematic_target"]
    assert target["indicator"] == "Prevalensi stunting (SSGI/SKI)"
    assert target["year"] == 2026 and target["target"]["value"] == 16.5
    assert target["achievement"] == {"year": 2024, "value": 19.8, "text": None, "note": "SKI 2024"}
    assert target["document"]["code"] == "STUNTING"


def test_budget_package_group_tagging(client, app):
    """Tagging per paket/kelompok hanya menghitung paket itu; tagging tanpa paket menghitung semuanya."""
    seed_budget(app)
    with app.extensions["apbd_session_factory"].begin() as session:
        detail = session.query(BudgetDetail).filter(BudgetDetail.budget == 700_000).one()
        tagging = session.query(SubactivityTagging).one()
        group_a = PackageGroup(name="Paket A", year_id=detail.year_id)
        group_b = PackageGroup(name="Paket B", year_id=detail.year_id)
        session.add_all([group_a, group_b])
        session.flush()
        fields = {key: getattr(detail, key) for key in (
            "year_id", "stage_id", "department_id", "organizational_unit_id", "affair_id", "affair_field_id",
            "program_id", "activity_id", "subactivity_id")}
        detail.package_group_id = group_a.id
        session.add(BudgetDetail(**fields, package_group_id=group_b.id, budget=50_000))
        session.add(SubactivityTagging(
            year_id=detail.year_id, organizational_unit_id=detail.organizational_unit_id,
            subactivity_id=detail.subactivity_id, package_group_id=group_b.id, tagging_type_id=tagging.tagging_type_id,
        ))
    data = client.get("/api/stunting/budget?year=2026").get_json()
    assert data["total"] == 350_000 and data["subactivity_count"] == 2
    assert [row["budget"] for row in data["rows"]] == [300_000, 50_000]


def test_dashboard_budget_empty_when_nothing_tagged(client, app):
    seed_budget(app)
    with app.extensions["apbd_session_factory"].begin() as session:
        session.query(SubactivityTagging).delete()
    assert client.get("/api/stunting/summary").get_json()["budget"] is None
    assert client.get("/api/stunting/budget").get_json()["reason"] == "no_tagged_subactivity"


def post_detect(client, headers, content, filename):
    return client.post(
        "/api/admin/stunting/detect", data={"file": (BytesIO(content), filename)}, headers=headers
    )


def test_detect_recognises_files_without_saving(client, admin_headers, app):
    monthly = post_detect(client, admin_headers, make_monthly_workbook("MARET", 2026), "rekap.xlsx")
    assert monthly.status_code == 200
    assert monthly.get_json() | {"title": None} == {
        "kind": "data", "source": "nutrition_monthly", "source_label": monthly.get_json()["source_label"],
        "year": 2026, "month": 3, "title": None,
    }
    bangda = post_detect(client, admin_headers, BANGDA_HTML.encode(), "Data Sasaran.mhtml").get_json()
    assert (bangda["kind"], bangda["source"]) == ("data", "bangda_targets")
    assert post_detect(client, admin_headers, b"%PDF-1.4\n%uji\n", "resmi.pdf").get_json() == {"kind": "pdf"}
    unknown = post_detect(client, admin_headers, b"bukan apa-apa", "catatan.txt")
    assert unknown.status_code == 400
    # Tidak ada laporan atau file yang tersimpan.
    assert client.get("/api/admin/stunting/files?limit=10").get_json()["total"] == 0


def test_detect_requires_admin(client):
    response = client.post(
        "/api/admin/stunting/detect",
        data={"file": (BytesIO(b"%PDF-1.4"), "a.pdf")},
        headers={"X-CSRF-Token": csrf_token(client)},
    )
    assert response.status_code == 401


def test_files_list_accepts_several_roles(client, admin_headers):
    post_import(client, admin_headers, make_monthly_workbook(), dry_run="0")
    client.post(
        "/api/admin/stunting/files",
        data={"role": "document", "title": "Perwal", "category": "regulasi", "is_public": "1",
              "file": (BytesIO(b"%PDF-1.4\n%uji\n"), "perwal.pdf")},
        headers=admin_headers,
    )
    reports = client.get("/api/admin/stunting/files?role=source_data,official_pdf&limit=10").get_json()
    assert {item["role"] for item in reports["items"]} == {"source_data"}
    documents = client.get("/api/admin/stunting/files?role=document&limit=10").get_json()
    assert [item["title"] for item in documents["items"]] == ["Perwal"]
    assert client.get("/api/admin/stunting/files?role=source_data,salah").status_code == 400


def add_stage_year(app, year_name, stage_name, tag_name="Stunting", tagged=True):
    """Tahun tambahan dengan satu tahapan dan (opsional) satu sub kegiatan bertanda."""
    with app.extensions["apbd_session_factory"].begin() as session:
        year = Year(name=year_name)
        session.add(year)
        session.flush()
        stage = Stage(code=1, name=stage_name, year_id=year.id)
        department = Department(code="1.02", name="Dinas Kesehatan", year_id=year.id)
        unit = OrganizationalUnit(code="1.02.01", name="Dinas Kesehatan", year_id=year.id)
        affair = Affair(code="1", name="Wajib", year_id=year.id)
        field = AffairField(code="1.02", name="Kesehatan", year_id=year.id)
        program = Program(code="1.02.02", name="Program", year_id=year.id)
        activity = Activity(code="1.02.02.2.01", name="Kegiatan", year_id=year.id)
        sub = Subactivity(code="1.02.02.2.01.0001", name="Gizi", year_id=year.id)
        session.add_all([stage, department, unit, affair, field, program, activity, sub])
        session.flush()
        session.add(BudgetDetail(
            year_id=year.id, stage_id=stage.id, department_id=department.id, organizational_unit_id=unit.id,
            affair_id=affair.id, affair_field_id=field.id, program_id=program.id, activity_id=activity.id,
            subactivity_id=sub.id, budget=500_000,
        ))
        tagging = TaggingType(code=1000 + year_name, name=tag_name, year_id=year.id)
        session.add(tagging)
        session.flush()
        if tagged:
            session.add(SubactivityTagging(
                year_id=year.id, organizational_unit_id=unit.id, subactivity_id=sub.id, tagging_type_id=tagging.id,
            ))


def test_budget_uses_penetapan_apbd_stage_not_latest_year(client, app):
    seed_budget(app)  # 2026, Penetapan APBD, bertanda
    add_stage_year(app, 2027, "RKPD Awal")  # tahun lebih baru tanpa Penetapan APBD
    data = client.get("/api/stunting/budget").get_json()
    assert data["year"] == 2026 and data["stage"] == "Penetapan APBD" and data["total"] == 300_000


def test_budget_ignores_perubahan_and_pergeseran_stage(client, app):
    add_stage_year(app, 2026, "Penetapan Perubahan APBD")
    data = client.get("/api/stunting/budget").get_json()
    assert data["year"] is None and data["reason"] == "no_penetapan" and data["rows"] == []
    add_stage_year(app, 2025, "  penetapan   APBD ", tagged=False)  # tanpa beda huruf/spasi
    data = client.get("/api/stunting/budget").get_json()
    assert data["year"] == 2025 and data["stage"].strip() and data["reason"] == "no_tagged_subactivity"


def test_budget_prefers_year_with_tagged_rows(client, app):
    add_stage_year(app, 2027, "Penetapan APBD", tagged=False)
    add_stage_year(app, 2026, "Penetapan APBD")
    assert client.get("/api/stunting/budget").get_json()["year"] == 2026


def test_budget_without_any_data(client):
    data = client.get("/api/stunting/budget").get_json()
    assert data["year"] is None and data["rows"] == [] and data["reason"] == "no_penetapan"
    assert client.get("/api/kemiskinan/budget").get_json()["rows"] == []

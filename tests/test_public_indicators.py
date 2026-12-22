"""API publik indikator pembangunan (/api/indikator)."""

from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.models import (
    Indicator,
    JobLevel,
    OrganizationalUnit,
    PerformanceResult,
    PerformanceTarget,
    Period,
    Program,
    Unit,
    Year,
)

TYPES_URL = "/api/admin/indicator-tagging-types"
INDICATORS_URL = "/api/admin/development-indicators"
SUB_UNIT = "1.01.0.00.0.00.01.0001"


@pytest.fixture
def data(admin, app, seeded):
    """RPJMD 2025–2027 + RKPD 2026 (acuan RPJMD) dengan tiga indikator."""
    with app.extensions["apbd_session_factory"]() as session:
        unit = Unit(name="Persen Indikator")
        session.add(unit)
        session.commit()
        unit_id = unit.id
    rpjmd = admin.post(TYPES_URL, json={
        "code": "RPJMD-2025", "name": "RPJMD", "category": "rpjmd", "year_start": 2025, "year_end": 2027,
    }).get_json()
    rkpd = admin.post(TYPES_URL, json={
        "code": "RKPD-2026", "name": "RKPD 2026", "category": "rkpd", "year_start": 2026,
        "year_end": 2026, "reference_tagging_type_id": rpjmd["id"],
    }).get_json()

    def indicator(code, name, polarity="positif", rkpd_too=True, group="Misi 1", order=0):
        taggings = [{"tagging_type_id": rpjmd["id"], "group_label": group, "sort_order": order}]
        if rkpd_too:
            taggings.append({"tagging_type_id": rkpd["id"]})
        return admin.post(INDICATORS_URL, json={
            "code": code, "name": name, "unit_id": unit_id, "level": "daerah",
            "polarity": polarity, "taggings": taggings,
        }).get_json()["id"]

    ipm = indicator("IKU-01", "Indeks Pembangunan Manusia", order=1)
    poverty = indicator("IKU-02", "Angka Kemiskinan", polarity="negatif", order=2)
    text = indicator("IKU-03", "Opini BPK", rkpd_too=False, group="Misi 2", order=3)
    admin.put(f"{INDICATORS_URL}/{ipm}/values", json={
        "targets": [
            {"tagging_type_id": rpjmd["id"], "year": 2025, "value": 70},
            {"tagging_type_id": rpjmd["id"], "year": 2026, "value": 80},
        ],
        "achievements": [{"year": 2024, "value": 68}, {"year": 2025, "value": 70},
                         {"year": 2026, "value": 76, "note": "angka sementara"}],
    })
    admin.put(f"{INDICATORS_URL}/{poverty}/values", json={
        "targets": [
            {"tagging_type_id": rpjmd["id"], "year": 2026, "value": 10},
            {"tagging_type_id": rkpd["id"], "year": 2026, "value": 8},
        ],
        "achievements": [{"year": 2026, "value": 20}],
    })
    admin.put(f"{INDICATORS_URL}/{text}/values", json={
        "targets": [{"tagging_type_id": rpjmd["id"], "year": 2026, "text_value": "WTP"}],
        "achievements": [{"year": 2026, "text_value": "WTP"}],
    })
    return {"rpjmd": rpjmd, "rkpd": rkpd}


def seed_renja(app):
    """Satu target tingkat Program untuk SUB_UNIT dengan capaian triwulan I dan II."""
    with app.extensions["apbd_session_factory"]() as session:
        year_id = session.scalar(select(Year.id).where(Year.name == 2026))
        unit_id = session.scalar(select(OrganizationalUnit.id).where(
            OrganizationalUnit.code == SUB_UNIT, OrganizationalUnit.year_id == year_id))
        program_id = session.scalar(select(Program.id).where(
            Program.code == "1.01.01", Program.year_id == year_id))
        level = session.scalar(select(JobLevel).where(JobLevel.name == "Program"))
        indicator = Indicator(name="Persentase sekolah terakreditasi")
        unit = Unit(name="Persen Renja")
        periods = [Period(name="I"), Period(name="II")]
        session.add_all([level, indicator, unit, *periods])
        session.flush()
        target = PerformanceTarget(
            organizational_unit_id=unit_id, year_id=year_id, job_id=program_id,
            job_level_id=level.id, indicator_id=indicator.id, unit_id=unit.id, target=100,
        )
        session.add(target)
        session.flush()
        session.add_all([
            PerformanceResult(performance_target_id=target.id, period_id=periods[0].id, achievement=50),
            PerformanceResult(performance_target_id=target.id, period_id=periods[1].id, achievement=80),
        ])
        session.commit()


def test_options_public(client, data):
    options = client.get("/api/indikator/options").get_json()
    codes = [(d["code"], d["indicator_count"], d["reference_code"]) for d in options["documents"]]
    assert ("RPJMD-2025", 3, None) in codes and ("RKPD-2026", 2, "RPJMD-2025") in codes
    assert options["renja"] is None


def test_year_report_inherits_reference_and_scores(client, data):
    report = client.get("/api/indikator?tagging=rkpd-2026&tahun=2026").get_json()
    assert report["mode"] == "year" and report["document"]["reference_code"] == "RPJMD-2025"
    rows = {row["code"]: row for row in report["rows"]}
    assert list(rows) == ["IKU-01", "IKU-02"]

    ipm = rows["IKU-01"]
    assert ipm["target"] == {"value": 80, "text": None, "inherited_from": "RPJMD-2025"}
    assert ipm["achievement"] == {"value": 76, "text": None, "note": "angka sementara"}
    assert ipm["percentage"] == 95 and ipm["category"]["code"] == "sangat_tinggi"
    assert ipm["previous_achievement"]["value"] == 70
    assert ipm["documents"] == ["RPJMD-2025"]

    poverty = rows["IKU-02"]  # negatif: 8 / 20 = 40%
    assert poverty["target"]["inherited_from"] is None
    assert poverty["percentage"] == 40 and poverty["category"]["code"] == "sangat_rendah"
    assert report["summary"]["total"] == 2
    assert report["summary"]["good"] == 1 and report["summary"]["attention"] == 1


def test_text_values_have_no_percentage(client, data):
    report = client.get("/api/indikator?tagging=RPJMD-2025&tahun=2026&q=opini").get_json()
    [row] = report["rows"]
    assert row["target"]["text"] == "WTP" and row["percentage"] is None and row["category"] is None
    assert row["group"] == "Misi 2"
    assert report["summary"]["no_data"] == 1


def test_series_report(client, data):
    report = client.get("/api/indikator?tagging=RPJMD-2025&tahun=all").get_json()
    assert report["mode"] == "series" and report["years"] == [2025, 2026, 2027]
    ipm = report["rows"][0]
    assert ipm["baseline"]["value"] == 68
    assert [cell["percentage"] for cell in ipm["years"]] == [100, 95, None]
    assert ipm["latest"]["year"] == 2026
    assert report["summary"]["total"] == 3 and report["summary"]["no_data"] == 1


@pytest.mark.parametrize(
    "query, status, message",
    [
        ("tahun=2026", 400, "Dokumen wajib"),
        ("tagging=TIDAK-ADA&tahun=2026", 404, "Dokumen tidak ditemukan"),
        ("tagging=RPJMD-2025&tahun=2030", 400, "di luar masa berlaku"),
        ("tagging=RPJMD-2025", 400, "Tahun wajib"),
        ("tagging=RPJMD-2025&tahun=abc", 400, "Tahun tidak valid"),
        ("tagging=RPJMD-2025&tahun=2026&format=pdf", 400, "Format"),
        ("tagging=RENJA&tahun=2026", 400, "Pilih perangkat daerah"),
    ],
)
def test_report_validation(client, data, query, status, message):
    response = client.get(f"/api/indikator?{query}")
    assert response.status_code == status
    assert message in response.get_json()["error"]


def test_excel_exports(client, data):
    response = client.get("/api/indikator?tagging=RKPD-2026&tahun=2026&format=excel")
    assert response.status_code == 200
    assert "indikator-RKPD-2026-2026.xlsx" in response.headers["Content-Disposition"]
    sheet = load_workbook(BytesIO(response.data)).active
    assert sheet["A1"].value.startswith("RKPD-2026")
    assert [cell.value for cell in sheet[4]][:3] == ["Kelompok", "Kode", "Indikator"]
    assert [cell.value for cell in sheet[5]][6:12] == [80, "RPJMD-2025", 76, "angka sementara", 95, "Sangat tinggi"]

    series = client.get("/api/indikator?tagging=RPJMD-2025&tahun=all&format=excel")
    sheet = load_workbook(BytesIO(series.data)).active
    headers = [cell.value for cell in sheet[4]]
    assert headers[5:9] == ["Baseline 2024", "Target 2025", "Capaian 2025", "% 2025"]
    assert headers[-1] == "Kategori terakhir"


def test_detail(client, data):
    detail = client.get("/api/indikator/detail/iku-01").get_json()
    assert detail["code"] == "IKU-01"
    documents = {d["code"]: d for d in detail["documents"]}
    assert documents["RKPD-2026"]["years"][0]["target"]["inherited_from"] == "RPJMD-2025"
    assert [a["year"] for a in detail["achievements"]] == [2024, 2025, 2026, 2027]
    assert client.get("/api/indikator/detail/TIDAK-ADA").status_code == 404


def test_renja_from_realization(client, app, data):
    seed_renja(app)
    options = client.get("/api/indikator/options").get_json()
    assert options["renja"] == {"code": "RENJA", "years": [2026]}
    units = client.get("/api/indikator/renja-units?tahun=2026").get_json()["units"]
    assert [unit["code"] for unit in units] == [SUB_UNIT]

    report = client.get(f"/api/indikator?tagging=RENJA&tahun=2026&unit={SUB_UNIT}").get_json()
    [row] = report["rows"]
    assert row["target"]["value"] == 100
    assert row["achievement"] == {"value": 80, "text": None, "period": "s.d. triwulan II"}
    assert row["percentage"] == 80 and row["category"]["code"] == "tinggi"
    assert row["group"].startswith("1.01.01")
    assert report["document"]["department_name"] == "Sekretariat Dinas"
    empty = client.get("/api/indikator?tagging=RENJA&tahun=2026&unit=X&q=apa").get_json()
    assert empty["rows"] == [] and empty["summary"]["total"] == 0


def test_dashboard_summary(client, app, data):
    summary = client.get("/api/indikator/summary?tahun=2026").get_json()
    assert summary["year"] == 2026 and summary["renja"] is None
    documents = {item["code"]: item["summary"] for item in summary["documents"]}
    assert [item["code"] for item in summary["documents"]] == ["RPJMD-2025", "RKPD-2026"]
    rpjmd = documents["RPJMD-2025"]  # IPM 95% (baik), kemiskinan 50% (perhatian), teks belum dinilai
    assert (rpjmd["total"], rpjmd["good"], rpjmd["attention"], rpjmd["no_data"]) == (3, 1, 1, 1)
    assert documents["RKPD-2026"]["total"] == 2

    later = client.get("/api/indikator/summary?tahun=2027").get_json()
    assert [item["code"] for item in later["documents"]] == ["RPJMD-2025"]
    assert later["documents"][0]["summary"]["no_data"] == 3
    assert client.get("/api/indikator/summary?tahun=2024").get_json()["documents"] == []

    seed_renja(app)
    renja = client.get("/api/indikator/summary?tahun=2026").get_json()["renja"]
    assert renja["code"] == "RENJA" and renja["unit_count"] == 1
    assert (renja["summary"]["total"], renja["summary"]["good"]) == (1, 1)


@pytest.mark.parametrize("query", ["", "?tahun=abc"])
def test_dashboard_summary_validation(client, data, query):
    assert client.get(f"/api/indikator/summary{query}").status_code == 400

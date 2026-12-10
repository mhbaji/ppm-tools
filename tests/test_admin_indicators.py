"""API admin indikator pembangunan: jenis tagging, indikator, target, capaian."""

import pytest
from sqlalchemy import func, select

from app.models import IndicatorTarget, Unit

DEPARTMENT = "1.01.0.00.0.00.01.0000"
PROGRAM = "1.01.02"
TYPES_URL = "/api/admin/indicator-tagging-types"
INDICATORS_URL = "/api/admin/development-indicators"


@pytest.fixture
def unit_id(app, seeded):
    with app.extensions["apbd_session_factory"]() as session:
        unit = Unit(name="Persen Indikator")
        session.add(unit)
        session.commit()
        return unit.id


def make_type(admin, **overrides):
    body = {
        "code": "RPJMD-2025",
        "name": "RPJMD 2025–2029",
        "category": "rpjmd",
        "year_start": 2025,
        "year_end": 2029,
    }
    body.update(overrides)
    return admin.post(TYPES_URL, json=body)


def make_indicator(admin, default_unit_id, **overrides):
    body = {
        "code": "IKU-01",
        "name": "Indeks Pembangunan Manusia",
        "unit_id": default_unit_id,
        "level": "daerah",
    }
    body.update(overrides)
    return admin.post(INDICATORS_URL, json=body)


def count_rows(app, model):
    with app.extensions["apbd_session_factory"]() as session:
        return session.scalar(select(func.count()).select_from(model))


# --- autentikasi -----------------------------------------------------------


def test_requires_login(client):
    assert client.get(TYPES_URL).status_code == 401
    assert client.get(INDICATORS_URL).status_code == 401


def test_mutation_requires_csrf(admin):
    response = admin.raw.post(
        TYPES_URL,
        json={"code": "X", "name": "X", "category": "tematik", "year_start": 2026, "year_end": 2026},
    )
    assert response.status_code == 403


# --- jenis tagging ---------------------------------------------------------


def test_tagging_type_crud(admin, seeded):
    created = make_type(admin)
    assert created.status_code == 201
    type_id = created.get_json()["id"]

    listing = admin.get(TYPES_URL).get_json()
    assert [item["code"] for item in listing["items"]] == ["RPJMD-2025"]
    assert listing["items"][0]["indicator_count"] == 0
    assert "renja" not in listing["categories"]

    updated = admin.put(
        f"{TYPES_URL}/{type_id}",
        json={"code": "RPJMD-2025", "name": "RPJMD baru", "category": "rpjmd",
              "year_start": 2025, "year_end": 2030},
    )
    assert updated.status_code == 200
    assert updated.get_json()["item"]["year_end"] == 2030

    assert admin.delete(f"{TYPES_URL}/{type_id}").get_json() == {"deleted": True, "id": type_id}
    assert admin.delete(f"{TYPES_URL}/{type_id}").status_code == 404


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"category": "renja"}, "Renja"),
        ({"category": "lainnya"}, "Kategori"),
        ({"year_start": 2030, "year_end": 2025}, "Tahun awal"),
        ({"year_start": True}, "Tahun awal"),
        ({"category": "rkpd", "year_start": 2026, "year_end": 2027}, "RKPD"),
        ({"category": "renstra"}, "Renstra"),
        ({"category": "renstra", "department_code": "9.99"}, "perangkat daerah"),
        ({"code": "  "}, "Kode"),
        ({"reference_tagging_type_id": 999}, "acuan"),
    ],
)
def test_tagging_type_validation(admin, seeded, overrides, message):
    response = make_type(admin, **overrides)
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_tagging_type_duplicate_code(admin, seeded):
    assert make_type(admin).status_code == 201
    response = make_type(admin, code="rpjmd-2025")
    assert response.status_code == 409


def test_renstra_with_department(admin, seeded):
    response = make_type(admin, code="RENSTRA-DIK", category="renstra", department_code=DEPARTMENT)
    assert response.status_code == 201
    assert response.get_json()["department_code"] == DEPARTMENT


def test_reference_must_cover_years(admin, seeded):
    rpjmd_id = make_type(admin).get_json()["id"]
    ok = make_type(admin, code="RKPD-2026", category="rkpd", year_start=2026, year_end=2026,
                   reference_tagging_type_id=rpjmd_id)
    assert ok.status_code == 201
    outside = make_type(admin, code="RKPD-2031", category="rkpd", year_start=2031,
                        year_end=2031, reference_tagging_type_id=rpjmd_id)
    assert outside.status_code == 400
    assert "tidak mencakup" in outside.get_json()["error"]

    # Mempersempit RPJMD hingga RKPD 2026 keluar dari cakupan ditolak.
    shrink = admin.put(f"{TYPES_URL}/{rpjmd_id}", json={
        "code": "RPJMD-2025", "name": "x", "category": "rpjmd", "year_start": 2027, "year_end": 2029,
    })
    assert shrink.status_code == 409
    assert "RKPD-2026" in shrink.get_json()["error"]


def test_reference_cycle_rejected(admin, seeded):
    first = make_type(admin, code="A", category="tematik").get_json()["id"]
    second = make_type(admin, code="B", category="tematik",
                       reference_tagging_type_id=first).get_json()["id"]
    response = admin.put(f"{TYPES_URL}/{first}", json={
        "code": "A", "name": "A", "category": "tematik", "year_start": 2025, "year_end": 2029,
        "reference_tagging_type_id": second,
    })
    assert response.status_code == 400
    assert "melingkar" in response.get_json()["error"]


def test_delete_used_tagging_type_rejected(admin, unit_id):
    type_id = make_type(admin).get_json()["id"]
    make_indicator(admin, unit_id, taggings=[{"tagging_type_id": type_id}])
    response = admin.delete(f"{TYPES_URL}/{type_id}")
    assert response.status_code == 409
    assert admin.get(TYPES_URL).get_json()["items"][0]["indicator_count"] == 1


# --- indikator -------------------------------------------------------------


def test_indicator_crud_with_taggings(admin, unit_id):
    type_id = make_type(admin).get_json()["id"]
    created = make_indicator(
        admin, unit_id, level="program", department_code=DEPARTMENT, program_code=PROGRAM,
        polarity="negatif",
        taggings=[{"tagging_type_id": type_id, "group_label": "Misi 1", "sort_order": 2}],
    )
    assert created.status_code == 201
    data = created.get_json()
    assert data["unit"] == "Persen Indikator"
    assert data["polarity"] == "negatif"
    assert data["taggings"] == [
        {"tagging_type_id": type_id, "tagging_code": "RPJMD-2025",
         "group_label": "Misi 1", "sort_order": 2}
    ]

    listing = admin.get(f"{INDICATORS_URL}?tagging_type_id={type_id}&q=manusia").get_json()
    assert listing["total"] == 1
    assert admin.get(f"{INDICATORS_URL}?level=daerah").get_json()["total"] == 0
    assert admin.get(f"{INDICATORS_URL}?level=salah").status_code == 400

    updated = admin.put(f"{INDICATORS_URL}/{data['id']}", json={
        "code": "IKU-01", "name": "IPM", "unit_id": unit_id, "level": "daerah",
    })
    assert updated.status_code == 200
    # Tagging tidak dikirim → tidak berubah.
    assert len(updated.get_json()["item"]["taggings"]) == 1

    assert admin.delete(f"{INDICATORS_URL}/{data['id']}").status_code == 200
    assert admin.get(f"{INDICATORS_URL}/{data['id']}").status_code == 404


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"level": "nasional"}, "Level"),
        ({"polarity": "netral"}, "Polaritas"),
        ({"unit_id": 9999}, "Satuan"),
        ({"unit_id": None}, "Satuan"),
        ({"level": "perangkat_daerah"}, "perangkat daerah"),
        ({"level": "program"}, "program"),
        ({"department_code": "9.99"}, "perangkat daerah"),
        ({"level": "program", "program_code": "9.99.99"}, "program"),
        ({"name": ""}, "Nama"),
        ({"taggings": [{"tagging_type_id": 999}]}, "tidak ditemukan"),
        ({"taggings": "x"}, "daftar"),
    ],
)
def test_indicator_validation(admin, unit_id, overrides, message):
    response = make_indicator(admin, unit_id, **overrides)
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_indicator_duplicate_code(admin, unit_id):
    assert make_indicator(admin, unit_id).status_code == 201
    assert make_indicator(admin, unit_id, code="iku-01").status_code == 409


# --- target dan capaian ----------------------------------------------------


def test_values_upsert_and_clear(admin, app, unit_id):
    type_id = make_type(admin).get_json()["id"]
    indicator_id = make_indicator(
        admin, unit_id, taggings=[{"tagging_type_id": type_id}]
    ).get_json()["id"]
    url = f"{INDICATORS_URL}/{indicator_id}/values"

    saved = admin.put(url, json={
        "targets": [
            {"tagging_type_id": type_id, "year": 2025, "value": 72.5},
            {"tagging_type_id": type_id, "year": 2026, "value": "73,10"},
            {"tagging_type_id": type_id, "year": 2027, "text_value": "Meningkat"},
        ],
        "achievements": [{"year": 2025, "value": 71, "note": "BPS"}],
    })
    assert saved.status_code == 200
    item = saved.get_json()["item"]
    assert [(row["year"], row["value"], row["text_value"]) for row in item["targets"]] == [
        (2025, 72.5, None), (2026, 73.1, None), (2027, None, "Meningkat"),
    ]
    assert item["achievements"] == [{"year": 2025, "value": 71, "text_value": None, "note": "BPS"}]

    cleared = admin.put(url, json={
        "targets": [
            {"tagging_type_id": type_id, "year": 2025, "value": 74},
            {"tagging_type_id": type_id, "year": 2026, "value": None},
        ],
        "achievements": [{"year": 2025, "value": ""}],
    }).get_json()["item"]
    assert [(row["year"], row["value"]) for row in cleared["targets"]] == [
        (2025, 74), (2027, None),
    ]
    assert cleared["achievements"] == []

    # Shrinking the tagging type's years past existing targets is rejected.
    shrink = admin.put(f"{TYPES_URL}/{type_id}", json={
        "code": "RPJMD-2025", "name": "x", "category": "rpjmd", "year_start": 2026, "year_end": 2029,
    })
    assert shrink.status_code == 409

    # Removing the tagging deletes that document's targets for this indicator.
    admin.put(f"{INDICATORS_URL}/{indicator_id}", json={
        "code": "IKU-01", "name": "IPM", "unit_id": unit_id, "level": "daerah", "taggings": [],
    })
    assert count_rows(app, IndicatorTarget) == 0


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"targets": [{"tagging_type_id": "TYPE", "year": 2031, "value": 1}]}, "di luar masa berlaku"),
        ({"targets": [{"tagging_type_id": 999, "year": 2026, "value": 1}]}, "di-tagging"),
        ({"targets": [{"tagging_type_id": "TYPE", "year": 2026, "value": "abc"}]}, "angka"),
        ({"targets": [{"tagging_type_id": "TYPE", "year": 2026, "value": True}]}, "angka"),
        ({"targets": [{"tagging_type_id": "TYPE", "year": 2026, "value": 1e20}]}, "batas"),
        ({"targets": [{"tagging_type_id": "TYPE", "year": 2026, "value": 1},
                      {"tagging_type_id": "TYPE", "year": 2026, "value": 2}]}, "dobel"),
        ({"achievements": [{"year": 1800, "value": 1}]}, "Tahun capaian"),
        ({"achievements": "x"}, "daftar"),
    ],
)
def test_values_validation(admin, unit_id, payload, message):
    type_id = make_type(admin).get_json()["id"]
    indicator_id = make_indicator(
        admin, unit_id, taggings=[{"tagging_type_id": type_id}]
    ).get_json()["id"]
    for row in payload.get("targets", []):
        if row["tagging_type_id"] == "TYPE":
            row["tagging_type_id"] = type_id
    response = admin.put(f"{INDICATORS_URL}/{indicator_id}/values", json=payload)
    assert response.status_code == 400
    assert message in response.get_json()["error"]


# --- pilihan form dan daftar dengan nilai ----------------------------------


def test_options_and_list_detail(admin, unit_id):
    type_id = make_type(admin).get_json()["id"]
    indicator_id = make_indicator(
        admin, unit_id, taggings=[{"tagging_type_id": type_id}]
    ).get_json()["id"]
    admin.put(f"{INDICATORS_URL}/{indicator_id}/values", json={
        "targets": [{"tagging_type_id": type_id, "year": 2026, "value": 5}],
        "achievements": [{"year": 2024, "value": 4}],
    })

    options = admin.get(f"{INDICATORS_URL}/options").get_json()
    assert {"id": unit_id, "name": "Persen Indikator"} in options["units"]
    assert [row["code"] for row in options["departments"]] == [DEPARTMENT]
    assert PROGRAM in [row["code"] for row in options["programs"]]
    assert [row["code"] for row in options["tagging_types"]] == ["RPJMD-2025"]

    plain = admin.get(INDICATORS_URL).get_json()["items"][0]
    assert "targets" not in plain
    detailed = admin.get(f"{INDICATORS_URL}?detail=1&tagging_type_id={type_id}").get_json()
    item = detailed["items"][0]
    assert item["targets"][0]["value"] == 5
    assert item["achievements"][0]["year"] == 2024

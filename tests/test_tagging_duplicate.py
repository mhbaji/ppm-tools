"""Duplikat jenis tagging beserta sub taggingnya ke tahun lain."""

from test_tagging_account import listing, prepared  # noqa: F401


def test_duplicate_type_with_subtypes(client, prepared):
    admin, code = prepared["admin"], prepared["code"]
    base = f"/api/admin/tagging-types/{code}"
    admin.post(f"{base}/subtypes", json={"name": "Strategi A", "sort_order": 1})
    source = len(admin.get(f"{base}/subtypes").get_json()["subtypes"])
    assert admin.post("/api/admin/years", json={"year": 2027}).status_code == 201

    same_year = admin.post(f"{base}/duplicate", json={"name": "Salinan", "year": 2026})
    assert same_year.status_code == 400

    first = admin.post(f"{base}/duplicate", json={"name": "Salinan", "year": 2027}).get_json()
    assert first["merged"] is False and first["subtypes_added"] == source and first["code"] != code

    admin.post(f"{base}/subtypes", json={"name": "Strategi B"})
    again = admin.post(f"{base}/duplicate", json={"name": "salinan", "year": 2027}).get_json()
    assert again["merged"] is True and again["code"] == first["code"]
    assert again["subtypes_added"] == 1
    items = admin.get(f"/api/admin/tagging-types/{first['code']}/subtypes").get_json()["subtypes"]
    assert {"Strategi A", "Strategi B"} <= {item["name"] for item in items}
    assert len(items) == source + 1
    assert all(item["usage_count"] == 0 for item in items)

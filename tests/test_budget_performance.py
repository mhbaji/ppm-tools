"""/api/anggaran: jumlah query tidak tumbuh per paket (N+1) dan query hierarki memilih kolom, bukan objek ORM."""

import re

from sqlalchemy import event

from conftest import budget_row, create_year_and_stage, import_budget, make_budget_workbook

PACKAGES = 40


def count_queries(app, client, url):
    statements = []
    engine = app.extensions["apbd_engine"]

    def record(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get(url)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.get_json()
    return response, statements


def test_budget_hierarchy_does_not_lazy_load_packages(app, admin, client):
    stage_id = create_year_and_stage(admin)
    rows = [
        budget_row("1.01.0.00.0.00.01.0001", "Sekretariat Dinas", "1.01.01",
                   f"1.01.01.2.01.{index:04d}", 1000 + index, f"Paket {index:02d}")
        for index in range(PACKAGES)
    ]
    assert import_budget(admin, 2026, stage_id, make_budget_workbook(rows)).status_code == 201

    for suffix in ("format=all", "q=Paket", "format=excel"):
        response, statements = count_queries(
            app, client, f"/api/anggaran?year=2026&tahapan_id={stage_id}&{suffix}"
        )
        package_lookups = [s for s in statements if "FROM package_groups" in s and "WHERE package_groups.id" in s]
        assert package_lookups == [], f"{suffix}: {len(package_lookups)} query per paket (N+1)"
        hierarchy = [s for s in statements if "FROM budget_details JOIN organizational_units" in s
                     and "ORDER BY organizational_units.name" in s]
        assert hierarchy, f"{suffix}: query hierarki tidak ditemukan"
        # Proyeksi kolom (O2): objek ORM penuh akan ikut memilih kolom seperti id/created_at.
        for statement in hierarchy:
            selected = re.split(r"\sFROM\s", statement, maxsplit=1)[0]
            assert "budget_details.id" not in selected, f"{suffix}: memuat objek BudgetDetail penuh"
            assert "organizational_units.id" not in selected, f"{suffix}: memuat objek SKPD penuh"
        assert len(statements) < 20, f"{suffix}: {len(statements)} query"
    names = [row["name"] for row in client.get(
        f"/api/anggaran?year=2026&tahapan_id={stage_id}&format=all").get_json()["rows"] if row["level"] == "paket"]
    assert len(names) == PACKAGES

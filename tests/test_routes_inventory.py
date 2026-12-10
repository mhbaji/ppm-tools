"""Guard the public URL contract: routes may only change deliberately.

Regenerate after an intentional change with:
    python -m pytest tests/test_routes_inventory.py --update-routes
"""

from pathlib import Path

SNAPSHOT = Path(__file__).with_name("routes_snapshot.txt")


def current_routes(app):
    lines = []
    for rule in app.url_map.iter_rules():
        methods = ",".join(sorted(rule.methods - {"HEAD", "OPTIONS"}))
        lines.append(f"{rule.rule} {methods} {rule.endpoint}")
    return sorted(lines)


def test_routes_match_snapshot(app, request):
    routes = current_routes(app)
    if request.config.getoption("--update-routes"):
        SNAPSHOT.write_text("\n".join(routes) + "\n", encoding="utf-8")
    expected = SNAPSHOT.read_text(encoding="utf-8").splitlines()
    assert routes == expected

"""Skrip yang memakai window.PPM harus memuat common.js lebih dulu."""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
SCRIPT = re.compile(r'<script src="/js/([\w-]+\.js)(?:\?v=\d+)?"')


def uses_common(name: str) -> bool:
    return "window.PPM" in (FRONTEND / "js" / name).read_text(encoding="utf-8")


def test_common_js_loaded_before_dependent_scripts():
    problems = []
    for page in sorted((FRONTEND / "pages").glob("*.html")):
        scripts = SCRIPT.findall(page.read_text(encoding="utf-8"))
        for index, name in enumerate(scripts):
            if name != "common.js" and uses_common(name) and "common.js" not in scripts[:index]:
                problems.append(f"{page.name}: {name}")
    assert problems == []


def test_no_local_fetch_json_copies_left():
    leftovers = [
        path.name
        for path in (FRONTEND / "js").glob("*.js")
        if path.name not in {"common.js", "dynamic-budget.js"}  # dynamic-budget dihapus di Tahap 6
        and re.search(r"async function (fetchJson|requestJson)\b", path.read_text(encoding="utf-8"))
    ]
    assert leftovers == []

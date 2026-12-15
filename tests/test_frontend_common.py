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
        if path.name != "common.js"
        and re.search(r"async function (fetchJson|requestJson)\b", path.read_text(encoding="utf-8"))
    ]
    assert leftovers == []


def test_logout_handled_only_in_common_js():
    """Tombol Keluar diikat sekali oleh common.js; halaman tidak boleh punya salinan sendiri."""
    leftovers = [
        path.name
        for path in (FRONTEND / "js").glob("*.js")
        if path.name != "common.js"
        and "/api/auth/logout" in path.read_text(encoding="utf-8")
    ]
    assert leftovers == []


def test_admin_pages_with_logout_button_load_common_js():
    """Halaman admin memakai sidebar bersama (tombol Keluar disisipkan server); common.js wajib ada."""
    problems = []
    for page in sorted((FRONTEND / "pages").glob("*.html")):
        text = page.read_text(encoding="utf-8")
        if "admin-sidebar" in text or 'data-partial="admin-sidebar"' in text:
            if "/js/common.js" not in text:
                problems.append(page.name)
    assert problems == []


def test_busy_effect_wired_in_common_and_stylesheet():
    common = (FRONTEND / "js" / "common.js").read_text(encoding="utf-8")
    css = (FRONTEND / "css" / "apbd.css").read_text(encoding="utf-8")
    assert "beginBusy" in common and "is-busy" in common
    assert "button.is-busy" in css and "prefers-reduced-motion" in css


def test_paginated_pages_use_shared_pager():
    """Setiap skrip yang menulis "Halaman X dari Y" memakai PPM.attachPager (Awal/Akhir/Ke halaman)."""
    missing = [
        path.name
        for path in (FRONTEND / "js").glob("*.js")
        if path.name != "common.js"
        and "Halaman ${" in path.read_text(encoding="utf-8")
        and "attachPager" not in path.read_text(encoding="utf-8")
    ]
    assert missing == []

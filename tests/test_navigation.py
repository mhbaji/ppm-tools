"""Menu terpusat (app/navigation.py) dan versi aset otomatis (routes/pages.py)."""

import re
from pathlib import Path

import pytest

from app.navigation import ADMIN_MENU, PUBLIC_MENU, Group, render_partial

PAGES_DIR = Path(__file__).resolve().parent.parent / "frontend" / "pages"
# Halaman pengalih lama tanpa menu (tidak didaftarkan di pages.py).
REDIRECT_STUBS: set[str] = set()

PUBLIC_PATHS = [
    "/", "/rincian-program", "/tagging", "/perbandingan-anggaran", "/realisasi",
    "/indikator", "/tautan", "/shortlink", "/t/contoh", "/stunting",
    "/stunting/statistik", "/stunting/anggaran", "/stunting/data-dukung", "/login",
    "/kemiskinan", "/kemiskinan/statistik", "/kemiskinan/anggaran", "/kemiskinan/data-dukung",
]
ADMIN_PATHS = [
    "/admin", "/admin/dashboard", "/admin/statistics", "/admin/tautan", "/admin/shortlinks",
    "/admin/sub-kegiatan", "/admin/tagging-sub-kegiatan", "/admin/realisasi",
    "/admin/indikator-pembangunan", "/admin/stunting", "/admin/tematik", "/admin/tematik/stunting",
    "/admin/tematik/kemiskinan", "/admin/tahapan",
    "/admin/tagging-types", "/admin/perangkat-daerah", "/admin/level-pekerjaan",
    "/admin/referensi", "/admin/indikator", "/admin/satuan",
]
VERSIONED = re.compile(r'(?:href|src)="/(?:css|js)/[\w.-]+\.(?:css|js)\?v=[0-9a-f]{10}"')
UNVERSIONED = re.compile(r'(?:href|src)="/(?:css|js)/[\w.-]+\.(?:css|js)"')


def test_every_page_uses_menu_marker():
    missing = []
    for page in sorted(PAGES_DIR.glob("*.html")):
        if page.name in REDIRECT_STUBS:
            continue
        html = page.read_text(encoding="utf-8")
        if "<!-- partial:public-header -->" not in html and "<!-- partial:admin-sidebar -->" not in html:
            missing.append(page.name)
        if 'class="public-navigation"' in html or 'class="admin-navigation"' in html:
            missing.append(f"{page.name}: menu masih ditulis langsung")
    assert missing == []


@pytest.mark.parametrize("path", PUBLIC_PATHS)
def test_public_pages_render_menu_with_one_current_link(client, path):
    response = client.get(path)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "partial:" not in html
    nav = re.search(r'<nav id="public-navigation".*?</nav>', html, re.S).group(0)
    assert nav.count('aria-current="page"') == 1
    assert '<script src="/js/nav.js?v=' in html
    assert UNVERSIONED.search(html) is None
    assert VERSIONED.search(html)


@pytest.mark.parametrize("path", ADMIN_PATHS)
def test_admin_pages_render_sidebar_with_one_current_link(client, path):
    html = client.get(path).get_data(as_text=True)
    assert "partial:" not in html
    # Menu admin terlipat di HP lewat kotak centang (tanpa JS): label harus menunjuk ke kotaknya.
    assert 'id="admin-menu-state"' in html and 'for="admin-menu-state"' in html
    nav = re.search(r'<nav class="admin-navigation".*?</nav>', html, re.S).group(0)
    assert nav.count('aria-current="page"') == 1
    assert 'id="logout-button"' in html


def test_stunting_pages_mark_group_and_subsite_link(client):
    html = client.get("/stunting/anggaran").get_data(as_text=True)
    assert '<div class="nav-group is-active" data-nav-group><button class="nav-link nav-group-toggle" type="button" aria-expanded="false" aria-controls="nav-menu-tematik">' in html
    sub = re.search(r'<nav class="stunting-navigation".*?</nav>', html, re.S).group(0)
    assert re.search(r'href="/stunting/anggaran" aria-current="page"', sub)
    main = re.search(r'<nav id="public-navigation".*?</nav>', html, re.S).group(0)
    assert re.search(r'href="/stunting" aria-current="page"', main)


def test_link_hub_keeps_data_attribute(client):
    html = client.get("/shortlink").get_data(as_text=True)
    assert re.search(r'href="/tautan" data-link-hub aria-current="page"', html)


def test_page_etag_allows_304(client):
    first = client.get("/")
    assert first.headers["Cache-Control"] == "no-cache"
    again = client.get("/", headers={"If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304


def test_versioned_asset_is_cached_long(client):
    html = client.get("/").get_data(as_text=True)
    url = re.search(r'href="(/css/apbd\.css\?v=[0-9a-f]{10})"', html).group(1)
    response = client.get(url)
    assert response.status_code == 200
    assert "immutable" in response.headers["Cache-Control"]


def test_menu_links_point_to_registered_pages(client):
    hrefs = []
    for item in PUBLIC_MENU:
        hrefs += [link.href for link in item.links] if isinstance(item, Group) else [item.href]
    for group in ADMIN_MENU:
        hrefs += [link.href for link in group.links]
    assert all(client.get(href).status_code == 200 for href in hrefs)


def test_unknown_partial_is_an_error():
    with pytest.raises(KeyError):
        render_partial("tidak-ada", "/")


CSS_DIR = PAGES_DIR.parent / "css"


def test_theme_script_runs_before_stylesheets_and_toggles_exist(client, admin):
    html = client.get("/rincian-program").get_data(as_text=True)
    assert html.index('<script src="/js/theme.js?v=') < html.index('<link rel="stylesheet"')
    assert 'data-theme-toggle' in re.search(r'<nav id="public-navigation".*?</nav>', html, re.S).group(0)
    admin_html = admin.get("/admin/dashboard").get_data(as_text=True)
    assert 'class="button button-secondary admin-theme-toggle theme-toggle" type="button" data-theme-toggle' in admin_html


def test_stylesheets_use_tokens_only():
    raw = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(\s*\d")
    offenders = []
    for name in ("apbd.css", "admin.css", "stunting.css"):
        for number, line in enumerate((CSS_DIR / name).read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("{", 1)[-1] if "{" in line else line
            if raw.search(code):
                offenders.append(f"{name}:{number}: {line.strip()}")
    assert offenders == []


def test_dark_theme_covers_every_light_token():
    text = (CSS_DIR / "tokens.css").read_text(encoding="utf-8")
    light_block = text.split(":root {", 1)[1].split("\n}", 1)[0]
    dark_block = text.split(':root[data-theme="dark"] {', 1)[1].split("\n}", 1)[0]
    # Warna transparan (rgba putih/teal di atas latar berwarna) sama di kedua tema.
    light = {name for name, value in re.findall(r"^\s*(--[\w-]+):\s*([^;]+);", light_block, re.M)
             if not value.startswith("rgba(")}
    dark = set(re.findall(r"^\s*(--[\w-]+):", dark_block, re.M))
    assert light - dark == set()


def _admin_groups(html):
    nav = re.search(r'<nav class="admin-navigation".*?</nav>', html, re.S).group(0)
    return {
        match.group(2): match.group(1) or ""
        for match in re.finditer(r'<details class="admin-nav-group is-collapsible"( open)?><summary[^>]*>([^<]+)', nav)
    }, nav


def test_admin_groups_with_more_than_two_links_are_collapsible(client, admin):
    html = admin.get("/admin/dashboard").get_data(as_text=True)
    groups, nav = _admin_groups(html)
    expected = {group.label for group in ADMIN_MENU if len(group.links) > 2}
    assert set(groups) == expected and expected  # Anggaran dan Pengaturan
    # Grup kecil tetap terbuka tanpa <details>.
    for group in ADMIN_MENU:
        if len(group.links) <= 2:
            assert f'<p class="admin-nav-heading">{group.label}</p>' in nav
    # Halaman Dashboard tidak berada di grup terlipat: semuanya tertutup.
    assert all(state == "" for state in groups.values())


def test_collapsible_group_with_current_page_is_open(client, admin):
    groups, _ = _admin_groups(admin.get("/admin/sub-kegiatan").get_data(as_text=True))
    assert groups["Anggaran"] == " open" and groups["Pengaturan"] == ""
    groups, _ = _admin_groups(admin.get("/admin/perangkat-daerah").get_data(as_text=True))
    assert groups["Pengaturan"] == " open" and groups["Anggaran"] == ""


def test_admin_has_single_thematic_menu_and_tabs_instead_of_section_select(client, admin):
    for path in ("/admin/tematik", "/admin/tematik/stunting", "/admin/tematik/kemiskinan", "/admin/stunting"):
        html = admin.get(path).get_data(as_text=True)
        nav = re.search(r'<nav class="admin-navigation".*?</nav>', html, re.S).group(0)
        assert nav.count('href="/admin/tematik') == 1 and "Kemiskinan</a>" not in nav
        assert nav.count('aria-current="page"') == 1
        assert 'id="stunting-mode"' not in html and 'role="tablist"' in html
        for section in ("overview", "upload", "document", "regions", "budget"):
            assert f'data-section="{section}"' in html and f'role="tabpanel" aria-labelledby="tab-{section}"' in html

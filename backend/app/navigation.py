"""Single source for the public and admin menus.

Pages contain markers such as ``<!-- partial:public-header -->``; ``render_partial``
returns the matching HTML with the current page marked (``aria-current="page"``).
Menus live here (not in each HTML file) so a new page means one edit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

THEME_TOGGLE = (
    '<button class="{cls} theme-toggle" type="button" data-theme-toggle aria-pressed="false" '
    'title="Mode gelap"><span class="theme-icon" aria-hidden="true"></span>'
    '<span class="theme-label">Mode gelap</span></button>'
)


@dataclass(frozen=True)
class Link:
    label: str
    href: str
    attrs: str = ""
    # Other paths that should mark this link as current.
    also: tuple[str, ...] = ()


@dataclass(frozen=True)
class Group:
    label: str
    key: str
    links: tuple[Link, ...] = field(default_factory=tuple)

    @property
    def collapsible(self) -> bool:
        """Grup dengan lebih dari 2 tautan terlipat di menu admin (klik judulnya untuk membuka)."""
        return len(self.links) > COLLAPSE_AFTER


COLLAPSE_AFTER = 2

PUBLIC_MENU: tuple[Link | Group, ...] = (
    Link("Beranda", "/"),
    Group("Anggaran", "anggaran", (
        Link("Rincian Program", "/rincian-program"),
        Link("Tagging", "/tagging"),
        Link("Perbandingan Anggaran", "/perbandingan-anggaran"),
    )),
    Group("Kinerja", "kinerja", (
        Link("Realisasi dan Capaian", "/realisasi"),
        Link("Indikator Pembangunan", "/indikator"),
    )),
    Group("Tematik", "tematik", (
        Link("Stunting", "/stunting", also=("/stunting/",)),
        Link("Kemiskinan", "/kemiskinan", also=("/kemiskinan/",)),
    )),
    Link("Tautan", "/tautan", 'data-link-hub', also=("/shortlink", "/t/", "/tautan/")),
)

ADMIN_MENU: tuple[Group, ...] = (
    Group("Ringkasan", "ringkasan", (
        Link("Dashboard", "/admin/dashboard"),
        Link("Statistik Pengunjung", "/admin/statistics"),
    )),
    Group("Anggaran", "anggaran", (
        Link("Sub Kegiatan", "/admin/sub-kegiatan"),
        Link("Tagging Sub Kegiatan", "/admin/tagging-sub-kegiatan", also=("/admin",)),
        Link("Realisasi Anggaran dan Kinerja", "/admin/realisasi"),
    )),
    Group("Perencanaan", "perencanaan", (
        Link("Indikator Pembangunan", "/admin/indikator-pembangunan"),
    )),
    Group("Data Tematik", "tematik", (
        # Satu menu: pilihan Stunting/Kemiskinan ada di dalam halaman (dropdown modul).
        Link("Tematik", "/admin/tematik",
             also=("/admin/stunting", "/admin/tematik/stunting", "/admin/tematik/kemiskinan")),
    )),
    Group("Pengaturan", "pengaturan", (
        Link("Tahapan dan Jenis Tagging", "/admin/tahapan", also=("/admin/tagging-types",)),
        Link("Perangkat Daerah", "/admin/perangkat-daerah"),
        Link("Level Pekerjaan", "/admin/level-pekerjaan"),
        Link("Indikator Kinerja dan Satuan", "/admin/referensi",
             also=("/admin/indikator", "/admin/satuan")),
        Link("Tautan dan Pendekin", "/admin/tautan", also=("/admin/shortlinks",)),
    )),
)

STUNTING_MENU: tuple[Link, ...] = (
    Link("Dashboard", "/stunting"),
    Link("Statistik", "/stunting/statistik"),
    Link("Anggaran", "/stunting/anggaran"),
    Link("Data Dukung", "/stunting/data-dukung"),
)


POVERTY_MENU: tuple[Link, ...] = (
    Link("Dashboard", "/kemiskinan"),
    Link("Statistik", "/kemiskinan/statistik"),
    Link("Anggaran", "/kemiskinan/anggaran"),
    Link("Data Dukung", "/kemiskinan/data-dukung"),
)


def _matches(link: Link, path: str) -> bool:
    if path == link.href:
        return True
    for other in link.also:
        if other.endswith("/") and path.startswith(other):
            return True
        if path == other:
            return True
    return False


def _link_html(link: Link, path: str, css_class: str) -> str:
    current = ' aria-current="page"' if _matches(link, path) else ""
    extra = f" {link.attrs}" if link.attrs else ""
    return (
        f'<a class="{css_class}" href="{escape(link.href)}"{extra}{current}>'
        f"{escape(link.label)}</a>"
    )


def _public_nav(path: str) -> str:
    parts = []
    for item in PUBLIC_MENU:
        if isinstance(item, Link):
            parts.append(_link_html(item, path, "nav-link"))
            continue
        active = any(_matches(link, path) for link in item.links)
        menu_id = f"nav-menu-{item.key}"
        links = "".join(_link_html(link, path, "nav-menu-link") for link in item.links)
        parts.append(
            f'<div class="nav-group{" is-active" if active else ""}" data-nav-group>'
            f'<button class="nav-link nav-group-toggle" type="button" aria-expanded="false" '
            f'aria-controls="{menu_id}">{escape(item.label)}'
            f'<span class="nav-caret" aria-hidden="true"></span></button>'
            f'<div class="nav-menu" id="{menu_id}">{links}</div></div>'
        )
    admin = Link("Admin", "/login")
    parts.append(THEME_TOGGLE.format(cls="nav-link"))
    parts.append(_link_html(admin, path, "nav-link nav-admin header-login"))
    return "".join(parts)


def public_header(path: str) -> str:
    return (
        '<header class="site-header" data-site-header>'
        '<a class="brand" href="/" aria-label="PPM Tools">'
        '<span class="brand-mark" aria-hidden="true">P</span>'
        "<span><strong>PPM Tools</strong><small>Portal data publik</small></span></a>"
        '<button class="nav-toggle" type="button" aria-expanded="false" '
        'aria-controls="public-navigation">Menu</button>'
        '<nav id="public-navigation" class="public-navigation" aria-label="Navigasi publik">'
        f"{_public_nav(path)}</nav></header>"
    )


def stunting_nav(path: str) -> str:
    links = "".join(
        _link_html(link, path, "button button-secondary") for link in STUNTING_MENU
    )
    return (
        '<div class="subsite-bar stunting-header">'
        '<a class="subsite-title" href="/stunting">'
        '<span class="brand-mark" aria-hidden="true">S</span>'
        "<span><strong>Stunting Kota Tegal</strong>"
        "<small>Data percepatan penurunan stunting</small></span></a>"
        '<nav class="stunting-navigation" aria-label="Navigasi stunting">'
        f"{links}</nav></div>"
    )


def poverty_nav(path: str) -> str:
    links = "".join(
        _link_html(link, path, "button button-secondary") for link in POVERTY_MENU
    )
    return (
        '<div class="subsite-bar stunting-header">'
        '<a class="subsite-title" href="/kemiskinan">'
        '<span class="brand-mark" aria-hidden="true">K</span>'
        "<span><strong>Kemiskinan Kota Tegal</strong>"
        "<small>Data penanggulangan kemiskinan</small></span></a>"
        '<nav class="stunting-navigation" aria-label="Navigasi kemiskinan">'
        f"{links}</nav></div>"
    )


def _admin_group(group: Group, path: str) -> str:
    links = "".join(_link_html(link, path, "") for link in group.links)
    links = links.replace('<a class="" ', "<a ")
    label = escape(group.label)
    if not group.collapsible:
        return (
            f'<div class="admin-nav-group"><p class="admin-nav-heading">{label}</p>'
            f'<div class="admin-nav-links">{links}</div></div>'
        )
    # Grup yang berisi halaman aktif terbuka; yang lain tertutup sampai judulnya diklik.
    opened = " open" if any(_matches(link, path) for link in group.links) else ""
    return (
        f'<details class="admin-nav-group is-collapsible"{opened}>'
        f'<summary class="admin-nav-heading">{label}'
        f'<span class="admin-nav-caret" aria-hidden="true"></span></summary>'
        f'<div class="admin-nav-links">{links}</div></details>'
    )


def admin_sidebar(path: str) -> str:
    groups = [_admin_group(group, path) for group in ADMIN_MENU]
    return (
        '<aside class="admin-sidebar">'
        '<a class="brand" href="/" aria-label="PPM Tools">'
        '<span class="brand-mark" aria-hidden="true">P</span>'
        "<span><strong>PPM Tools</strong><small>Panel admin</small></span></a>"
        '<input type="checkbox" id="admin-menu-state" class="admin-menu-state">'
        '<label for="admin-menu-state" class="button button-secondary admin-menu-toggle">'
        '<span aria-hidden="true">☰</span> Menu admin</label>'
        '<nav class="admin-navigation" aria-label="Navigasi admin">'
        f'{"".join(groups)}</nav>'
        + THEME_TOGGLE.format(cls="button button-secondary admin-theme-toggle")
        + '<button id="logout-button" class="button button-secondary logout-button" '
        'type="button">Keluar</button></aside>'
    )


PARTIALS = {
    "public-header": public_header,
    "stunting-nav": stunting_nav,
    "poverty-nav": poverty_nav,
    "admin-sidebar": admin_sidebar,
}


def render_partial(name: str, path: str) -> str:
    """Return the HTML for a partial marker, or raise KeyError for an unknown name."""
    return PARTIALS[name](path)

"""Global browser-hardening headers and frontend asset integrity."""

import re
from pathlib import Path

import pytest

from conftest import create_app

PAGES_DIR = Path(__file__).resolve().parent.parent / "frontend" / "pages"
PAGE_URLS = ["/", "/rincian-program", "/indikator", "/tagging", "/realisasi", "/tautan", "/perbandingan-anggaran", "/login",
             "/admin/dashboard", "/admin/tagging-sub-kegiatan", "/admin/sub-kegiatan",
             "/admin/indikator-pembangunan"]


@pytest.mark.parametrize("url", ["/", "/api/years", "/css/apbd.css?v=1", "/tidak-ada", "/api/tidak-ada"])
def test_security_headers_present_everywhere(client, url):
    headers = client.get(url).headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert headers["X-Frame-Options"] == "DENY"
    csp = headers["Content-Security-Policy-Report-Only"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "Content-Security-Policy" not in headers


def test_csp_can_be_enforced(tmp_path):
    application = create_app({"SECRET_KEY": "x", "DATABASE_PATH": tmp_path / "c.sqlite3", "CSP_ENFORCE": True})
    try:
        headers = application.test_client().get("/").headers
        assert "script-src 'self'" in headers["Content-Security-Policy"]
        assert "Content-Security-Policy-Report-Only" not in headers
    finally:
        application.extensions["apbd_engine"].dispose()


def test_security_headers_keep_existing_cache_control(client):
    assert client.get("/css/apbd.css?v=1").headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert client.get("/api/years").headers["Cache-Control"] == "public, max-age=30"


def test_every_page_asset_exists(client):
    """Each local <script src> / <link href> in every HTML page must load."""
    missing = []
    for page in sorted(PAGES_DIR.glob("*.html")):
        html = page.read_text(encoding="utf-8")
        for asset in re.findall(r'(?:src|href)="(/(?:js|css)/[^"]+)"', html):
            if client.get(asset).status_code != 200:
                missing.append(f"{page.name}: {asset}")
    assert missing == []


@pytest.mark.parametrize("url", PAGE_URLS)
def test_pages_have_no_inline_script_or_style(client, url):
    """Keeps the strict CSP enforceable: no inline <script>, style= or on*= handlers."""
    html = client.get(url).get_data(as_text=True)
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert not re.search(r'\sstyle="', html)
    assert not re.search(r'\son[a-z]+="', html)

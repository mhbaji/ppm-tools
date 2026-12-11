"""Serve frontend pages and static assets through Flask routes.

Pages are rendered from ``frontend/pages`` with two small transformations:
``<!-- partial:name -->`` markers become the shared menus from ``app.navigation``
(current page marked), and every ``/css/*.css`` / ``/js/*.js`` reference gets
``?v=<content hash>`` so browsers reload assets exactly when they change.
"""

import hashlib
import re
from pathlib import Path

from flask import Blueprint, Response, abort, redirect, request

from ..navigation import render_partial

PARTIAL_MARKER = re.compile(r"<!--\s*partial:([a-z-]+)\s*-->")
ASSET_REFERENCE = re.compile(r'(["\'])(/(?:css|js)/[\w.-]+\.(?:css|js))(?:\?v=[^"\']*)?\1')
NAV_SCRIPT = '<script src="/js/nav.js" defer></script>'
THEME_SCRIPT = '<script src="/js/theme.js"></script>'


class PageRenderer:
    """Render page templates; files are re-read only when their mtime changes."""

    def __init__(self, frontend_dir: Path):
        self.frontend_dir = frontend_dir
        self.pages_dir = frontend_dir / "pages"
        self._pages: dict[str, tuple[float, str]] = {}
        self._hashes: dict[str, tuple[float, str]] = {}

    def asset_version(self, url_path: str) -> str | None:
        """Return a short content hash for a frontend asset, or None if missing."""
        file_path = self.frontend_dir / url_path.lstrip("/")
        try:
            mtime = file_path.stat().st_mtime
        except OSError:
            return None
        cached = self._hashes.get(url_path)
        if cached and cached[0] == mtime:
            return cached[1]
        digest = hashlib.sha256(file_path.read_bytes()).hexdigest()[:10]
        self._hashes[url_path] = (mtime, digest)
        return digest

    def template(self, name: str) -> str:
        file_path = self.pages_dir / name
        try:
            mtime = file_path.stat().st_mtime
        except OSError:
            abort(404)
        cached = self._pages.get(name)
        if cached and cached[0] == mtime:
            return cached[1]
        html = file_path.read_text(encoding="utf-8")
        if THEME_SCRIPT not in html and "<link rel=\"stylesheet\"" in html:
            # Before the stylesheets so the theme is set before first paint.
            html = html.replace('<link rel="stylesheet"', f'{THEME_SCRIPT}\n    <link rel="stylesheet"', 1)
        if PARTIAL_MARKER.search(html) and NAV_SCRIPT not in html:
            html = html.replace("</head>", f"{NAV_SCRIPT}\n  </head>", 1)
        self._pages[name] = (mtime, html)
        return html

    def render(self, name: str, path: str) -> str:
        html = PARTIAL_MARKER.sub(lambda m: render_partial(m.group(1), path), self.template(name))

        def version(match: re.Match) -> str:
            quote, url = match.group(1), match.group(2)
            digest = self.asset_version(url)
            return f"{quote}{url}?v={digest}{quote}" if digest else match.group(0)

        return ASSET_REFERENCE.sub(version, html)


def pages_blueprint(frontend_dir: Path) -> Blueprint:
    """Register page and static-file routes for the frontend directory."""
    renderer = PageRenderer(frontend_dir)
    blueprint = Blueprint(
        "pages",
        __name__,
        static_folder=str(frontend_dir),
        static_url_path="",
    )

    @blueprint.after_request
    def cache_versioned_assets(response):
        """Cache explicitly versioned frontend assets for one year."""
        if (
            request.endpoint == "pages.static"
            and response.status_code == 200
            and request.args.get("v")
            and request.path.startswith(("/js/", "/css/"))
            and request.path.endswith((".js", ".css"))
        ):
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable"
            )
        return response

    def send_page(name: str) -> Response:
        """Render one page for the current path (menus marked, assets versioned)."""
        html = renderer.render(name, request.path)
        response = Response(html, mimetype="text/html")
        response.headers["Cache-Control"] = "no-cache"
        response.set_etag(hashlib.sha256(html.encode("utf-8")).hexdigest()[:16])
        return response.make_conditional(request)

    @blueprint.get("/")
    def index():
        """Serve the public dashboard page."""
        return send_page("index.html")

    @blueprint.get("/indikator")
    def public_indicator_page():
        """Serve the public development-indicator page."""
        return send_page("public-indicators.html")

    @blueprint.get("/stunting")
    def public_stunting_dashboard_page():
        """Serve the public stunting dashboard (summary)."""
        return send_page("stunting-dashboard.html")

    @blueprint.get("/stunting/statistik")
    def public_stunting_statistics_page():
        """Serve public stunting statistics (monthly, semester, annual)."""
        return send_page("stunting-statistics.html")

    @blueprint.get("/stunting/anggaran")
    def public_stunting_budget_page():
        """Serve the public stunting budget summary from budget tagging."""
        return send_page("stunting-budget.html")

    @blueprint.get("/stunting/data-dukung")
    def public_stunting_files_page():
        """Serve the public list of downloadable stunting supporting files."""
        return send_page("stunting-files.html")

    @blueprint.get("/rincian-program")
    def public_budget_details_page():
        """Serve the public budget hierarchy (program details) page."""
        return send_page("budget-details.html")

    @blueprint.get("/tagging")
    def public_tagging_page():
        """Serve the public tagging page."""
        return send_page("tagging.html")

    @blueprint.get("/realisasi")
    def public_realization_page():
        """Serve the public realization and achievement page."""
        return send_page("public-realization.html")

    @blueprint.get("/tautan")
    def public_link_directory_page():
        """Serve the combined public link directory and shortlink page."""
        return send_page("link-directory.html")

    @blueprint.get("/t/<alias>")
    @blueprint.get("/tautan/<alias>")
    def public_link_directory_alias_page(alias: str):
        """Serve the public directory page for a current or legacy topic alias."""
        return send_page("link-directory.html")

    @blueprint.get("/shortlink")
    def public_shortlink_page():
        """Serve the combined public link directory and shortlink page."""
        return send_page("link-directory.html")

    @blueprint.get("/perbandingan-anggaran")
    def public_budget_comparison_page():
        """Serve the public budget-comparison page."""
        return send_page("budget-comparison.html")

    @blueprint.get("/login")
    def login_page():
        """Serve the administrator login page."""
        return send_page("login.html")

    @blueprint.get("/admin")
    def admin_page():
        """Serve the default admin tagging page."""
        return send_page("subactivity-tagging.html")

    @blueprint.get("/admin/dashboard")
    def admin_dashboard_page():
        """Serve the admin dashboard page."""
        return send_page("admin-dashboard.html")

    @blueprint.get("/admin/statistics")
    def admin_statistics_page():
        """Serve the web and API statistics page."""
        return send_page("web-api-statistics.html")

    @blueprint.get("/admin/shortlinks")
    def admin_shortlinks_page():
        """Serve combined link and shortlink management for administrators."""
        return send_page("shortlinks-admin.html")

    @blueprint.get("/admin/tagging-sub-kegiatan")
    def tagging_subactivity_page():
        """Serve the subactivity-tagging management page."""
        return send_page("subactivity-tagging.html")

    @blueprint.get("/admin/sub-kegiatan")
    def admin_subactivity_page():
        """Serve the subactivity import and management page."""
        return send_page("subactivities.html")

    @blueprint.get("/admin/realisasi")
    def admin_realization_page():
        """Serve the realization management page."""
        return send_page("realization.html")

    @blueprint.get("/admin/tagging-types")
    def admin_tagging_types_page():
        """Serve the tagging-type management page."""
        return send_page("stages.html")

    @blueprint.get("/admin/tahapan")
    def admin_stage_page():
        """Serve the budget-stage management page."""
        return send_page("stages.html")

    @blueprint.get("/admin/tautan")
    def admin_link_directory_page():
        """Serve combined link and shortlink management for administrators."""
        return send_page("shortlinks-admin.html")

    @blueprint.get("/admin/indikator-pembangunan")
    def admin_development_indicator_page():
        """Serve development-indicator management (documents, indicators, values)."""
        return send_page("development-indicators.html")

    @blueprint.get("/kemiskinan")
    def public_poverty_dashboard_page():
        """Serve the public poverty dashboard (annual indicators, budget, files)."""
        return send_page("poverty-dashboard.html")

    @blueprint.get("/kemiskinan/statistik")
    def public_poverty_statistics_page():
        """Serve public poverty statistics (annual indicators, quarterly BNBA recap)."""
        return send_page("poverty-statistics.html")

    @blueprint.get("/kemiskinan/anggaran")
    def public_poverty_budget_page():
        """Serve the public poverty budget summary from budget tagging."""
        return send_page("poverty-budget.html")

    @blueprint.get("/kemiskinan/data-dukung")
    def public_poverty_files_page():
        """Serve the public list of downloadable poverty supporting files."""
        return send_page("poverty-files.html")

    @blueprint.get("/poverty", defaults={"rest": ""})
    @blueprint.get("/poverty/<path:rest>")
    def poverty_redirect(rest: str):
        """The English-looking URL goes to the Indonesian site (same sub-path)."""
        target = "/kemiskinan" + (f"/{rest}" if rest else "")
        query = request.query_string.decode("latin-1")
        return redirect(f"{target}?{query}" if query else target, code=301)

    @blueprint.get("/admin/stunting")
    @blueprint.get("/admin/tematik")
    @blueprint.get("/admin/tematik/stunting")
    @blueprint.get("/admin/tematik/kemiskinan")
    def admin_thematic_page():
        """Serve thematic data management (Stunting/Kemiskinan); the module comes from the path."""
        return send_page("stunting-admin.html")

    @blueprint.get("/admin/perangkat-daerah")
    def admin_department_page():
        """Serve the department management page."""
        return send_page("departments.html")

    @blueprint.get("/admin/level-pekerjaan")
    @blueprint.get("/admin/referensi")
    @blueprint.get("/admin/indikator")
    @blueprint.get("/admin/satuan")
    def admin_master_catalog_page():
        """Serve the master-reference catalog management page."""
        return send_page("master-catalog.html")

    return blueprint

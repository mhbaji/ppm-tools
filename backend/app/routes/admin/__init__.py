"""Route admin (blueprint `admin_api`, prefiks /api), dipecah per fitur."""

from flask import Blueprint

admin_blueprint = Blueprint("admin_api", __name__, url_prefix="/api")

# Impor submodul mendaftarkan route ke blueprint di atas (nama endpoint tetap).
from . import statistics, shortlinks, uploads, realization, budget, tagging, auth, master, links, indicators, indicator_import, stunting, tagging_subtypes, tagging_tree, tagging_rules  # noqa: E402,F401

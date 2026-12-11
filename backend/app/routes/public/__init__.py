"""Route publik (blueprint `public_api` prefiks /api, dan `shortlink_redirect`), dipecah per fitur."""

from flask import Blueprint

public_blueprint = Blueprint("public_api", __name__, url_prefix="/api")
shortlink_redirect_blueprint = Blueprint("shortlink_redirect", __name__)

# Impor submodul mendaftarkan route ke blueprint di atas (nama endpoint tetap).
from . import shortlinks, budget, realization, links, tagging, comparison, indicators, stunting, poverty  # noqa: E402,F401

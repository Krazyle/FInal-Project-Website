"""Business admin pages: all-location dashboard and management (built on Day 5)."""
from flask import Blueprint, render_template

from .auth import roles_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/")
@roles_required("admin")
def home():
    return render_template("placeholder.html", heading="Business admin",
                           message="The dashboard for all locations and the management pages are built on Day 5.")

"""
Location manager pages (built on Day 4).

Every query here must be limited to g.user["location_id"]. The location
always comes from the logged-in account, never from the URL, so a
manager can't see another location by editing the address bar.
"""
from flask import Blueprint, g, render_template

from .auth import roles_required
from .db import get_db

bp = Blueprint("manager", __name__, url_prefix="/manager")


@bp.route("/")
@roles_required("manager")
def home():
    location = get_db().execute("SELECT name FROM locations WHERE id = ?",
                                (g.user["location_id"],)).fetchone()
    return render_template("placeholder.html", heading=f"Manager · {location['name']}",
                           message="Your location's dashboard and management pages are built on Day 4.")

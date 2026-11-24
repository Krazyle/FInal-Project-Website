"""Front desk pages: today's check-in list and walk-ins (built on Day 4)."""
from flask import Blueprint, g, render_template

from .auth import roles_required
from .db import get_db

bp = Blueprint("desk", __name__, url_prefix="/desk")


@bp.route("/")
@roles_required("front_desk")
def home():
    location = get_db().execute("SELECT name FROM locations WHERE id = ?",
                                (g.user["location_id"],)).fetchone()
    return render_template("placeholder.html", heading=f"Front desk · {location['name']}",
                           message="Today's check-in list and walk-in bookings are built on Day 4.")

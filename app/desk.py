"""Front desk pages: today's check-in list and walk-ins (built on Day 4)."""
from flask import Blueprint, g, render_template

from . import venues
from .auth import roles_required
from .db import get_db

bp = Blueprint("desk", __name__, url_prefix="/desk")


@bp.route("/")
@roles_required("front_desk")
def home():
    location = venues.location_name(get_db(), g.user["location_id"])
    return render_template("placeholder.html", heading=f"Front desk · {location}",
                           message="Today's check-in list and walk-in bookings are built on Day 4.")

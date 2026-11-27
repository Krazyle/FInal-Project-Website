"""
Location manager pages (built on Day 4).

Every query here must be limited to g.user["location_id"]. The location
always comes from the logged-in account, never from the URL, so a
manager can't see another location by editing the address bar.
"""
from flask import Blueprint, g, render_template

from . import venues
from .auth import roles_required
from .db import get_db

bp = Blueprint("manager", __name__, url_prefix="/manager")


@bp.route("/")
@roles_required("manager")
def home():
    location = venues.location_name(get_db(), g.user["location_id"])
    return render_template("placeholder.html", heading=f"Manager · {location}",
                           message="Managing your courts, events, coupons and front desk accounts comes in Day 6 step 4.")

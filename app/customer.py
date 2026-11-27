"""
Public and customer pages: home, locations, search, booking (Day 5).
Visitors can browse everything here without an account; only booking
needs a verified login.

Pages are thin (CLAUDE.md rule 1): each one calls a service function and
hands the result to a template. No SQL here.
"""
from flask import Blueprint, abort, render_template

from . import locations
from .booking import hour_label
from .db import get_db

bp = Blueprint("customer", __name__)


@bp.route("/")
def index():
    return render_template("customer/index.html", locations=locations.list_locations(get_db()))


@bp.route("/locations/<int:location_id>")
def location(location_id):
    details = locations.location_details(get_db(), location_id)
    if details is None:
        abort(404)
    return render_template("customer/location.html", **details, hour_label=hour_label)

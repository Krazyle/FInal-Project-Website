"""
Public and customer pages: home, locations, search, booking (Day 5).
Visitors can browse everything here without an account; only booking
needs a verified login.

Pages are thin (CLAUDE.md rule 1): each one calls a service function and
hands the result to a template. No SQL here.
"""
from flask import Blueprint, abort, render_template, request

from . import booking, timeutil, venues
from .booking import hour_label
from .db import get_db

bp = Blueprint("customer", __name__)


@bp.route("/")
def index():
    return render_template("customer/index.html", locations=venues.list_locations(get_db()))


@bp.route("/locations/<int:location_id>")
def location(location_id):
    details = venues.location_details(get_db(), location_id)
    if details is None:
        abort(404)
    return render_template("customer/location.html", **details, hour_label=hour_label)


SPORTS = ("tennis", "pickleball")


@bp.route("/locations/<int:location_id>/availability")
def availability(location_id):
    """The grid for one day. ?date=YYYY-MM-DD picks the day; ?sport= shows one sport."""
    now = timeutil.now()
    day, date_notice = booking.choose_day(request.args.get("date"), now)
    grid = booking.day_availability(get_db(), location_id, day, now)
    if grid is None:
        abort(404)
    sport = request.args.get("sport")
    return render_template("customer/availability.html", **grid, today=now.date(),
                           date_notice=date_notice,
                           sport=sport if sport in SPORTS else None, hour_label=hour_label)

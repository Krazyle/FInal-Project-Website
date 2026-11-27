"""
Public and customer pages: home, locations, search, booking (Day 5).
Visitors can browse everything here without an account; only booking
needs a verified login.

Pages are thin (CLAUDE.md rule 1): each one calls a service function and
hands the result to a template. No SQL here.
"""
from datetime import date

from flask import Blueprint, abort, render_template, request

from . import booking, config, timeutil, venues
from .booking import hour_label
from .db import get_db
from .errors import BookingError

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


def _whole_number(text):
    """'18' -> 18; anything else -> None (the service then says what's missing)."""
    return int(text) if text and text.isdigit() else None


@bp.route("/search")
def search():
    """
    Free courts at every location for one date, time and length.
    The form uses GET, so a search can be bookmarked or shared like any page.
    With no search yet, only the form is shown.
    """
    db, now = get_db(), timeutil.now()
    args = request.args
    asked = {"date": args.get("date", ""), "start": _whole_number(args.get("start")),
             "hours": _whole_number(args.get("hours")) or 1,
             "sport": args.get("sport") if args.get("sport") in SPORTS else None}
    day, results, error = None, None, None
    if "date" in args:
        try:
            day = date.fromisoformat(asked["date"])
        except ValueError:
            error = "Please choose a date."
        else:
            try:
                results = booking.find_free_courts(db, day, asked["start"], asked["hours"], now,
                                                   sport=asked["sport"])
            except BookingError as e:
                error = str(e)
    return render_template("customer/search.html", asked=asked, day=day, results=results, error=error,
                           days=booking.bookable_days(now), today=now.date(),
                           start_hours=venues.search_start_hours(db),
                           max_hours=config.MAX_BOOKING_HOURS, hour_label=hour_label)

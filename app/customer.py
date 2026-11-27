"""
Public and customer pages: home, locations, search, booking (Day 5).
Visitors can browse everything here without an account; only booking
needs a verified login.

Pages are thin (CLAUDE.md rule 1): each one calls a service function and
hands the result to a template. No SQL here.
"""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import booking, cancellations, config, customer_bookings, timeutil, venues
from .auth import roles_required, verified_required
from .booking import hour_label
from .db import get_db
from .errors import BookingError, RuleError
from .filters import peso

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


# --- Checkout (Day 5 step 4) ---------------------------------------------------------

def _booking_request(fields):
    """The booking being asked for, read from the address (GET) or the form (POST)."""
    try:
        day = date.fromisoformat(fields.get("date", ""))
    except ValueError:
        day = None
    return {"court_id": _whole_number(fields.get("court")), "day": day,
            "start": _whole_number(fields.get("start")),
            "hours": _whole_number(fields.get("hours")) or 1,
            "coupon": (fields.get("coupon") or "").strip()}


def _checkout_page(asked, error=None, status=200):
    """Show the checkout page for `asked`, with an error message if one is given."""
    summary, back_url = None, url_for("customer.index")
    if asked["court_id"] is not None:
        # If the booking can't go ahead, send them back to that day's grid to pick again.
        court = booking.get_court(get_db(), asked["court_id"])
        if court is not None:
            back_url = url_for("customer.availability", location_id=court["location_id"],
                               date=asked["day"].isoformat() if asked["day"] else None)
    if asked["court_id"] is None or asked["day"] is None:
        error = error or "That booking link isn't complete. Please pick a time from a court's grid."
    else:
        try:
            summary = booking.checkout_summary(get_db(), g.user, asked["court_id"], asked["day"],
                                               asked["start"], asked["hours"], timeutil.now(),
                                               coupon_code=asked["coupon"])
        except BookingError as e:
            error = error or str(e)
    return render_template("customer/checkout.html", asked=asked, summary=summary, error=error,
                           back_url=back_url,
                           max_hours=config.MAX_BOOKING_HOURS, hour_label=hour_label,
                           full_refund_hours=config.FULL_REFUND_NOTICE_HOURS,
                           late_refund_percent=config.LATE_CANCEL_REFUND_PERCENT), status


@bp.route("/book", methods=("GET", "POST"))
@verified_required
@roles_required("customer")
def checkout():
    """
    GET: the booking's details and price, a coupon box, and how to pay.
    POST: make the booking. On success, go to its confirmation page (so
    refreshing it can't book twice); otherwise show checkout again with why.
    """
    if request.method == "GET":
        return _checkout_page(_booking_request(request.args))

    asked = _booking_request(request.form)
    if asked["court_id"] is None or asked["day"] is None:
        return _checkout_page(asked, status=422)          # explains the link is incomplete
    choice = request.form.get("payment_method", "")
    new_method = None
    if choice == "new":
        new_method = (request.form.get("provider", ""), request.form.get("number", ""))
    try:
        booking_id, _ = booking.create_booking(
            get_db(), g.user, asked["court_id"], asked["day"], asked["start"], asked["hours"],
            timeutil.now(), coupon_code=asked["coupon"],
            payment_method_id=_whole_number(choice), new_method=new_method,
            expected_total_cents=_whole_number(request.form.get("expected_total_cents")))
    except RuleError as e:
        return _checkout_page(asked, error=str(e), status=422)
    flash("You're booked! The details are below.", "success")
    return redirect(url_for("customer.booking_details", booking_id=booking_id))


# --- My bookings and cancelling (Day 5 step 5) -----------------------------------------

@bp.route("/my-bookings")
@roles_required("customer")
def my_bookings():
    lists = customer_bookings.my_bookings(get_db(), g.user, timeutil.now())
    return render_template("customer/my_bookings.html", **lists, hour_label=hour_label)


@bp.route("/bookings/<int:booking_id>")
@roles_required("customer")
def booking_details(booking_id):
    receipt = customer_bookings.receipt(get_db(), g.user, booking_id, timeutil.now())
    if receipt is None:
        abort(404)              # not found, or someone else's: don't say which
    return render_template("customer/booking.html", **receipt, hour_label=hour_label)


@bp.route("/bookings/<int:booking_id>/cancel", methods=("GET", "POST"))
@roles_required("customer")
def cancel(booking_id):
    """
    GET: "You'll get ₱X back as credit. Cancel?" POST: cancel it. The refund
    shown is sent back with the form, so a different refund is refused
    (cancellations.check_expected_refund) instead of quietly given.
    """
    db, now = get_db(), timeutil.now()
    receipt = customer_bookings.receipt(db, g.user, booking_id, now)
    if receipt is None:
        abort(404)
    error, status = None, 200
    if request.method == "POST":
        try:
            refund = cancellations.cancel_booking(
                db, booking_id, g.user, now, reason=request.form.get("reason"),
                expected_refund_cents=_whole_number(request.form.get("expected_refund_cents")))
        except RuleError as e:
            error, status = str(e), 422
            receipt = customer_bookings.receipt(db, g.user, booking_id, now)   # the new figures
        else:
            flash(f"Booking cancelled. {peso(refund['refund_cents'])} was added to your credit."
                  if refund["refund_cents"] else "Booking cancelled.", "success")
            return redirect(url_for("customer.booking_details", booking_id=booking_id))
    return render_template("customer/cancel.html", **receipt, error=error, hour_label=hour_label,
                           full_refund_hours=config.FULL_REFUND_NOTICE_HOURS), status

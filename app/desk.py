"""
Front desk pages (Day 6 step 1): today's list with check-in, walk-in
bookings paid in cash, finding a booking, and cancelling.

Front desk staff and managers use these pages, each at their own location.
The location always comes from the logged-in account (g.user), never from
the address or a form. The services check it again (frontdesk.py,
cancellations.py), so a booking number from another location is refused
even if typed into the address bar.

Pages are thin (CLAUDE.md rule 1): no SQL or rules here.

Customer details (names, emails, phone numbers) are only ever sent in POST
forms, never in the page address, so they don't end up in browser history
or the server's logs.
"""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import booking, cancellations, config, frontdesk, timeutil, venues
from .auth import roles_required
from .booking import hour_label
from .db import get_db
from .errors import RuleError
from .filters import peso

bp = Blueprint("desk", __name__, url_prefix="/desk")

DESK_PAGE_ROLES = ("front_desk", "manager")
SOURCE_LABELS = {"staff_for_customer": "The customer asked to cancel",
                 "business": "Business reason (rain, repairs, a mistake)"}


def _whole_number(text):
    """'18' -> 18; anything else -> None (the service then says what's missing)."""
    return int(text) if text and text.isdigit() else None


def _location_name():
    return venues.location_name(get_db(), g.user["location_id"])


# --- Today's list, check-in -------------------------------------------------------------

@bp.route("/")
@roles_required(*DESK_PAGE_ROLES)
def home():
    now = timeutil.now()
    bookings = frontdesk.todays_bookings(get_db(), g.user["location_id"], now)
    return render_template("desk/today.html", location_name=_location_name(), bookings=bookings,
                           today=now.date(), hour_label=hour_label,
                           check_in_minutes=config.CHECK_IN_OPENS_MINUTES_BEFORE)


def _back_to_list(booking_id):
    """Back to today's list, scrolled to the booking just changed."""
    return redirect(url_for("desk.home") + f"#booking-{booking_id}")


@bp.route("/bookings/<int:booking_id>/check-in", methods=("POST",))
@roles_required(*DESK_PAGE_ROLES)
def check_in(booking_id):
    try:
        frontdesk.check_in(get_db(), booking_id, g.user, timeutil.now())
        flash("Checked in.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return _back_to_list(booking_id)


@bp.route("/bookings/<int:booking_id>/undo-check-in", methods=("POST",))
@roles_required(*DESK_PAGE_ROLES)
def undo_check_in(booking_id):
    try:
        frontdesk.undo_check_in(get_db(), booking_id, g.user, timeutil.now())
        flash("Check-in undone.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return _back_to_list(booking_id)


# --- Finding a booking ------------------------------------------------------------------

@bp.route("/find", methods=("GET", "POST"))
@roles_required(*DESK_PAGE_ROLES)
def find():
    """GET: the search box. POST: the matching bookings (POST keeps names out of the address)."""
    text, results, error = "", None, None
    if request.method == "POST":
        text = request.form.get("q", "")
        try:
            results = frontdesk.find_bookings(get_db(), g.user, text, timeutil.now())
        except RuleError as e:
            error = str(e)
    return render_template("desk/find.html", location_name=_location_name(), text=text,
                           results=results, error=error, limit=frontdesk.MATCHES_SHOWN,
                           hour_label=hour_label)


# --- Walk-ins ---------------------------------------------------------------------------

@bp.route("/walk-in")
@roles_required(*DESK_PAGE_ROLES)
def walk_in_grid():
    """Today's courts at this location; tap a free hour to book it at the counter."""
    now = timeutil.now()
    grid = booking.day_availability(get_db(), g.user["location_id"], now.date(), now,
                                    at_counter=True)
    if grid is None:
        abort(404)
    return render_template("desk/walk_in_grid.html", **grid, hour_label=hour_label)


def _walk_in_request(fields):
    """The walk-in being asked for: the slot from the address, the rest from the form."""
    return {"court_id": _whole_number(fields.get("court")),
            "start": _whole_number(fields.get("start")),
            "hours": _whole_number(fields.get("hours")) or 1,
            "has_account": fields.get("has_account") == "yes",
            "account": (fields.get("account") or "").strip(),
            "name": (fields.get("walk_in_name") or "").strip(),
            "phone": (fields.get("walk_in_phone") or "").strip(),
            "coupon": (fields.get("coupon") or "").strip()}


def _walk_in_page(asked, error=None, status=200):
    """
    The walk-in form with its price. For a customer with an account, the
    price includes their credit and coupon once the account is found.
    """
    db, now = get_db(), timeutil.now()
    customer, account_error, summary = None, None, None
    if asked["has_account"] and asked["account"]:
        try:
            customer = frontdesk.find_customer(db, asked["account"])
        except RuleError as e:
            account_error = str(e)
    if asked["court_id"] is None or asked["start"] is None:
        error = error or "Pick a court and time from today's grid."
    else:
        try:
            summary = frontdesk.walk_in_summary(db, g.user, asked["court_id"], asked["start"],
                                                asked["hours"], now, customer=customer,
                                                coupon_code=asked["coupon"] if customer else None)
        except RuleError as e:
            error = error or str(e)
    return render_template("desk/walk_in.html", asked=asked, summary=summary, customer=customer,
                           account_error=account_error, error=error, today=now.date(),
                           max_hours=config.MAX_BOOKING_HOURS, hour_label=hour_label), status


@bp.route("/walk-in/new", methods=("GET", "POST"))
@roles_required(*DESK_PAGE_ROLES)
def walk_in():
    """
    GET ?court=&start=: the form for that slot, priced for a walk-in without an account.
    POST action=update: show the price again (length, account, coupon changed).
    POST action=book: book it and take the cash. The total shown is sent back,
    so a different total is refused (booking.check_expected_total).
    """
    if request.method == "GET":
        return _walk_in_page(_walk_in_request(request.args))

    asked = _walk_in_request(request.form)
    if request.form.get("action") != "book":
        return _walk_in_page(asked)
    db = get_db()
    try:
        customer = frontdesk.find_customer(db, asked["account"]) if asked["has_account"] else None
        booking_id, breakdown = frontdesk.book_walk_in(
            db, g.user, asked["court_id"], asked["start"], asked["hours"], timeutil.now(),
            customer=customer, walk_in_name=asked["name"], walk_in_phone=asked["phone"],
            coupon_code=asked["coupon"] if customer else None,
            expected_total_cents=_whole_number(request.form.get("expected_total_cents")))
    except RuleError as e:
        return _walk_in_page(asked, error=str(e), status=422)
    cash = breakdown["cash_cents"]
    flash(f"Booked (#{booking_id}). " + (f"Collect {peso(cash)} in cash." if cash
                                         else "Nothing to collect: paid with their credit."),
          "success")
    return _back_to_list(booking_id)


# --- Cancelling -------------------------------------------------------------------------

@bp.route("/bookings/<int:booking_id>/cancel", methods=("GET", "POST"))
@roles_required(*DESK_PAGE_ROLES)
def cancel(booking_id):
    """
    GET: the booking, and the refund for each reason staff can give.
    POST: cancel it with the chosen reason. The refund shown for that reason
    is sent back, so a different refund is refused, not quietly given.
    """
    db, now = get_db(), timeutil.now()
    row = frontdesk.booking_for_desk(db, g.user, booking_id)
    if row is None:
        abort(404)              # not found, or at another location: don't say which
    error, status, chosen = None, 200, request.form.get("source")
    if request.method == "POST":
        try:
            refund = cancellations.cancel_booking(
                db, booking_id, g.user, now, reason=request.form.get("reason"), source=chosen,
                expected_refund_cents=_whole_number(request.form.get(f"expected_{chosen}")))
        except RuleError as e:
            error, status = str(e), 422
        else:
            given = refund["refund_cents"]
            back = ("Nothing refunded." if not given else
                    f"Hand back {peso(given)} in cash." if refund["refund_type"] == "cash" else
                    f"{peso(given)} was added to the customer's credit.")
            flash(f"Booking #{booking_id} cancelled. {back}", "success")
            return redirect(url_for("desk.home"))
    return render_template("desk/cancel.html", booking=row, chosen=chosen,
                           options=cancellations.staff_options(db, booking_id, g.user, now),
                           source_labels=SOURCE_LABELS, form=request.form, error=error,
                           hour_label=hour_label), status

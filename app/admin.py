"""
Business admin pages (Day 6 step 5): courts & prices (+ history, on/off),
holidays & local events, coupons (+ moving scope & history), give credit,
manager & front desk staff accounts, and finding/cancelling bookings across
all locations.

Every route requires the admin role; pages stay thin and keep all SQL and
business rules in the service modules (CLAUDE.md rule 1).
"""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import (cancellations, coupons, courts, credits, events, frontdesk, pricing, timeutil,
               users, venues)
from .auth import roles_required
from .booking import hour_label
from .db import get_db
from .errors import AccountError, CreditError, EventError, RuleError
from .filters import peso

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _whole_number(text):
    raw = (text or "").strip()
    return int(raw) if raw.isdigit() else None


def _parse_date(text):
    try:
        return date.fromisoformat((text or "").strip())
    except ValueError:
        return None


def _parse_number(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return raw          # events._clean turns non-numbers into EventError


def _parse_optional_location(raw, err_cls):
    text = (raw or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    raise err_cls("Choose a valid location.")


# --- Courts & prices --------------------------------------------------------------------

@bp.route("/")
@roles_required("admin")
def home():
    db = get_db()
    location_id = _whole_number(request.args.get("location"))
    rows = courts.list_courts(db, location_id=location_id)
    return render_template("admin/courts.html", courts=rows,
                           locations=venues.all_location_names(db),
                           selected_location=location_id)


@bp.route("/courts/new", methods=("GET", "POST"))
@roles_required("admin")
def new_court():
    db, now = get_db(), timeutil.now()
    form = {"location_id": "", "name": "", "sport": "tennis", "is_indoor": "0",
            "weekday_rate": "", "weekend_rate": ""}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            loc_id = _whole_number(form["location_id"])
            weekday = courts.parse_rate(form["weekday_rate"])
            weekend = courts.parse_rate(form["weekend_rate"])
            courts.add_court(db, g.user, loc_id, form["name"], form["sport"],
                             form["is_indoor"] == "1", weekday, weekend, now)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Added court “{form['name'].strip()}”.", "success")
            return redirect(url_for("admin.home"))
    return render_template("admin/court_form.html", title="Add court", submit_label="Add court",
                           locations=venues.active_location_names(db),
                           form=form, error=error, court=None), status


@bp.route("/courts/<int:court_id>/edit", methods=("GET", "POST"))
@roles_required("admin")
def edit_court(court_id):
    db, now = get_db(), timeutil.now()
    court = courts.court_for(db, g.user, court_id)
    if court is None:
        abort(404)
    form = {
        "name": court["name"],
        "weekday_rate": pricing.format_pesos_input(court["weekday_rate_cents"]),
        "weekend_rate": pricing.format_pesos_input(court["weekend_rate_cents"]),
    }
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            weekday = courts.parse_rate(form["weekday_rate"])
            weekend = courts.parse_rate(form["weekend_rate"])
            courts.update_court(db, g.user, court_id, now, name=form["name"],
                                weekday_rate_cents=weekday, weekend_rate_cents=weekend)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Updated {form['name'].strip()}.", "success")
            return redirect(url_for("admin.home"))
    return render_template("admin/court_form.html", title=f"Edit {court['name']}",
                           submit_label="Save changes", locations=(), form=form,
                           error=error, court=court), status


@bp.route("/courts/<int:court_id>/history")
@roles_required("admin")
def court_history(court_id):
    db = get_db()
    court = courts.court_for(db, g.user, court_id)
    if court is None:
        abort(404)
    entries = courts.describe_history(courts.history(db, court_id),
                                      location_names=venues.location_name_map(db))
    return render_template("admin/court_history.html", court=court, entries=entries)


@bp.route("/courts/<int:court_id>/off", methods=("GET", "POST"))
@roles_required("admin")
def turn_off_court(court_id):
    db, now = get_db(), timeutil.now()
    preview = courts.turn_off_preview(db, g.user, court_id, now)
    if preview is None:
        abort(404)
    error, status = None, 200
    if request.method == "POST":
        try:
            result = courts.turn_off_court(db, g.user, court_id, request.form.get("reason"), now)
        except RuleError as e:
            error, status = str(e), 422
        else:
            name = preview["court"]["name"]
            if result["cancelled"]:
                n = result["cancelled"]
                note = (f"{n} upcoming booking{'s' if n != 1 else ''} cancelled "
                        f"({peso(result['refunded_cents'])} refunded).")
            else:
                note = "No upcoming bookings were affected."
            flash(f"{name} turned off. {note}", "success")
            return redirect(url_for("admin.home"))
    return render_template("admin/turn_off.html", preview=preview, form=request.form,
                           error=error, hour_label=hour_label), status


@bp.route("/courts/<int:court_id>/on", methods=("POST",))
@roles_required("admin")
def turn_on_court(court_id):
    db, now = get_db(), timeutil.now()
    court = courts.court_for(db, g.user, court_id)
    if court is None:
        abort(404)
    try:
        courts.turn_on_court(db, g.user, court_id, now, reason=request.form.get("reason"))
        flash(f"{court['name']} is open again.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.home"))


# --- Holidays & local events ------------------------------------------------------------

@bp.route("/events")
@roles_required("admin")
def events_list():
    db = get_db()
    include_past = bool(request.args.get("past"))
    scope = (request.args.get("scope") or "").strip()
    holidays_only = scope == "holidays"
    location_id = None if holidays_only else _whole_number(scope)
    rows = events.list_for(db, g.user, timeutil.now(), include_past=include_past,
                           location_id=location_id, holidays_only=holidays_only)
    return render_template("admin/events.html", events=rows, include_past=include_past,
                           locations=venues.all_location_names(db), selected_scope=scope)


@bp.route("/events/new", methods=("GET", "POST"))
@roles_required("admin")
def new_event():
    db, now = get_db(), timeutil.now()
    form = {"location_id": "", "name": "", "start_date": "", "end_date": "", "multiplier": ""}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            loc_id = _parse_optional_location(form["location_id"], EventError)
            events.create(db, g.user, form["name"], _parse_date(form["start_date"]),
                          _parse_date(form["end_date"]), _parse_number(form["multiplier"]),
                          now, location_id=loc_id)
        except RuleError as e:
            error, status = str(e), 422
        else:
            kind = "holiday" if loc_id is None else "local event"
            flash(f"Added {kind} “{form['name'].strip()}”.", "success")
            return redirect(url_for("admin.events_list"))
    return render_template("admin/event_form.html", title="Add holiday or local event",
                           submit_label="Add", locations=venues.all_location_names(db),
                           form=form, error=error, event=None), status


@bp.route("/events/<int:event_id>/edit", methods=("GET", "POST"))
@roles_required("admin")
def edit_event(event_id):
    db, now = get_db(), timeutil.now()
    row = events.get_for(db, g.user, event_id, now)
    if row is None:
        abort(404)
    if not row["can_edit"]:
        flash("Only upcoming holidays and events can be edited. One in progress can only be ended early.",
              "error")
        return redirect(url_for("admin.events_list"))
    form = {"name": row["name"], "start_date": row["start_date"],
            "end_date": row["end_date"], "multiplier": f"{row['multiplier']:g}"}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            events.update(db, g.user, event_id, form["name"], _parse_date(form["start_date"]),
                          _parse_date(form["end_date"]), _parse_number(form["multiplier"]), now)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Updated “{form['name'].strip()}”.", "success")
            return redirect(url_for("admin.events_list"))
    return render_template("admin/event_form.html", title=f"Edit {row['name']}",
                           submit_label="Save changes", locations=(), form=form,
                           error=error, event=row), status


@bp.route("/events/<int:event_id>/end", methods=("POST",))
@roles_required("admin")
def end_event(event_id):
    db, now = get_db(), timeutil.now()
    row = events.get_for(db, g.user, event_id, now)
    if row is None:
        abort(404)
    try:
        events.end_early(db, g.user, event_id, now)
        flash(f"“{row['name']}” will end today.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.events_list"))


@bp.route("/events/<int:event_id>/delete", methods=("POST",))
@roles_required("admin")
def delete_event(event_id):
    db, now = get_db(), timeutil.now()
    row = events.get_for(db, g.user, event_id, now)
    if row is None:
        abort(404)
    try:
        events.remove(db, g.user, event_id, now)
        flash(f"Removed “{row['name']}”.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.events_list"))


# --- Coupons (all locations + moving scope) ---------------------------------------------

@bp.route("/coupons")
@roles_required("admin")
def coupons_list():
    db = get_db()
    scope = (request.args.get("scope") or "").strip()
    all_locations_only = scope == "business"
    location_id = None if all_locations_only else _whole_number(scope)
    rows = coupons.list_for(db, g.user, location_id=location_id,
                            all_locations_only=all_locations_only)
    return render_template("admin/coupons.html", coupons=rows,
                           locations=venues.all_location_names(db), selected_scope=scope)


@bp.route("/coupons/new", methods=("GET", "POST"))
@roles_required("admin")
def new_coupon():
    db, now = get_db(), timeutil.now()
    form = coupons.form_defaults()
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            fields, eligible_ids = coupons.parse_form(db, form, include_location=True)
            coupons.create_coupon(db, g.user, now, eligible_user_ids=eligible_ids, **fields)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Created coupon {form['code'].strip().upper()}.", "success")
            return redirect(url_for("admin.coupons_list"))
    return render_template("admin/coupon_form.html", title="Add coupon",
                           submit_label="Create coupon",
                           locations=venues.all_location_names(db),
                           form=form, error=error, coupon=None), status


@bp.route("/coupons/<int:coupon_id>/edit", methods=("GET", "POST"))
@roles_required("admin")
def edit_coupon(coupon_id):
    db, now = get_db(), timeutil.now()
    row = coupons.get_for(db, g.user, coupon_id)
    if row is None:
        abort(404)
    form = coupons.form_defaults(row)
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            fields, eligible_ids = coupons.parse_form(db, form, include_location=True)
            coupons.save_edits(db, g.user, coupon_id, now, eligible_ids, **fields)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Updated coupon {form['code'].strip().upper()}.", "success")
            return redirect(url_for("admin.coupons_list"))
    return render_template("admin/coupon_form.html", title=f"Edit {row['code']}",
                           submit_label="Save changes",
                           locations=venues.all_location_names(db),
                           form=form, error=error, coupon=row), status


@bp.route("/coupons/<int:coupon_id>/toggle", methods=("POST",))
@roles_required("admin")
def toggle_coupon(coupon_id):
    db, now = get_db(), timeutil.now()
    row = coupons.get_for(db, g.user, coupon_id)
    if row is None:
        abort(404)
    active = request.form.get("active") == "1"
    try:
        coupons.set_coupon_active(db, g.user, coupon_id, active, now,
                                  reason=request.form.get("reason"))
        state = "turned back on" if active else "turned off"
        flash(f"Coupon {row['code']} {state}.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.coupons_list"))


@bp.route("/coupons/<int:coupon_id>/history")
@roles_required("admin")
def coupon_history(coupon_id):
    db = get_db()
    row = coupons.get_for(db, g.user, coupon_id)
    if row is None:
        abort(404)
    entries = coupons.describe_history(
        coupons.history(db, g.user, coupon_id), row["discount_type"],
        location_names=venues.location_name_map(db),
    )
    return render_template("admin/coupon_history.html", coupon=row, entries=entries)


# --- Give credit (whole business or one location) ---------------------------------------

@bp.route("/credits", methods=("GET", "POST"))
@roles_required("admin")
def credits_page():
    db, now = get_db(), timeutil.now()
    form = {"customer": "", "amount": "", "location_id": "", "note": ""}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            customer = frontdesk.find_customer(db, form["customer"])
            try:
                amount_cents = pricing.parse_pesos(form["amount"])
            except ValueError as e:
                raise CreditError(str(e)) from None
            loc_id = _parse_optional_location(form["location_id"], CreditError)
            credits.give_staff_credit(db, g.user, customer["id"], amount_cents, form["note"],
                                      now, location_id=loc_id)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Added {peso(amount_cents)} credit to {customer['full_name']}.", "success")
            return redirect(url_for("admin.credits_page"))
    recent = credits.recent_staff_credits(db, location_id=None)
    return render_template("admin/credits.html", locations=venues.all_location_names(db),
                           form=form, error=error, recent=recent), status


# --- Manager & front desk staff accounts ------------------------------------------------

@bp.route("/staff", methods=("GET", "POST"))
@roles_required("admin")
def staff_list():
    db, now = get_db(), timeutil.now()
    selected_location = _whole_number(request.args.get("location"))
    form = {"role": "manager", "location_id": "", "full_name": "", "email": "", "phone": ""}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            loc_id = _whole_number(form["location_id"])
            if loc_id is None:
                raise AccountError("Choose an open location.")
            users.create_staff_account(db, g.user, form["role"], form["full_name"], form["email"],
                                       loc_id, now, phone=form["phone"])
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Invited {form['full_name'].strip()} ({form['email'].strip().lower()}). "
                  "They can set their password on the Forgot password page using the demo code.",
                  "success")
            return redirect(url_for("admin.staff_list"))
    rows = users.list_staff(db, g.user, location_id=selected_location)
    return render_template("admin/staff.html", staff=rows,
                           active_locations=venues.active_location_names(db),
                           all_locations=venues.all_location_names(db),
                           selected_location=selected_location,
                           form=form, error=error), status


@bp.route("/staff/<int:user_id>/toggle", methods=("POST",))
@roles_required("admin")
def toggle_staff(user_id):
    db = get_db()
    target = users.staff_for(db, g.user, user_id)
    if target is None:
        abort(404)
    active = request.form.get("active") == "1"
    try:
        users.set_staff_active(db, g.user, user_id, active)
        state = "reactivated" if active else "deactivated"
        flash(f"{target['full_name']} {state}.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.staff_list"))


# --- Find & cancel bookings across all locations ----------------------------------------

@bp.route("/bookings", methods=("GET", "POST"))
@roles_required("admin")
def bookings():
    """POST keeps customer names and phone numbers out of the address bar."""
    db = get_db()
    text, selected_location, results, error = "", None, None, None
    if request.method == "POST":
        text = request.form.get("q", "")
        selected_location = _whole_number(request.form.get("location_id"))
        try:
            results = frontdesk.find_bookings(db, g.user, text, timeutil.now(),
                                              location_id=selected_location)
        except RuleError as e:
            error = str(e)
    return render_template("admin/bookings.html", text=text, results=results, error=error,
                           locations=venues.all_location_names(db),
                           selected_location=selected_location,
                           limit=frontdesk.MATCHES_SHOWN, hour_label=hour_label)


@bp.route("/bookings/<int:booking_id>/cancel", methods=("GET", "POST"))
@roles_required("admin")
def cancel_booking(booking_id):
    db, now = get_db(), timeutil.now()
    row = frontdesk.booking_for_desk(db, g.user, booking_id)
    if row is None:
        abort(404)
    error, status, chosen = None, 200, request.form.get("source")
    if request.method == "POST":
        try:
            custom_pct = cancellations.parse_refund_percent(request.form.get("refund_percent"))
            expected = None if custom_pct is not None else _whole_number(request.form.get(f"expected_{chosen}"))
            refund = cancellations.cancel_booking(
                db, booking_id, g.user, now, reason=request.form.get("reason"), source=chosen,
                refund_percent=custom_pct, expected_refund_cents=expected)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Booking #{booking_id} cancelled. {cancellations.refund_summary(refund)}", "success")
            return redirect(url_for("admin.bookings"))
    return render_template("desk/cancel.html", booking=row, chosen=chosen,
                           options=cancellations.staff_options(db, booking_id, g.user, now),
                           source_labels=cancellations.SOURCE_LABELS, can_set_refund=True,
                           back_url=url_for("admin.bookings"), form=request.form, error=error,
                           hour_label=hour_label), status

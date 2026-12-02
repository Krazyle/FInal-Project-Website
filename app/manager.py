"""
Location manager pages (Day 6 step 4): courts on/off, local events,
coupons (+ history), give credit, front desk accounts, and finding/cancelling
bookings with any refund %.

Every query and action here is scoped to g.user["location_id"]. The location
always comes from the logged-in account, never from the URL or form, and
each service enforces it again. Pages stay thin (CLAUDE.md rule 1).
"""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import (cancellations, coupons, courts, credits, events, frontdesk, pricing, timeutil,
               users, venues)
from .auth import roles_required
from .booking import hour_label
from .db import get_db
from .errors import CouponError, CreditError, RuleError
from .filters import peso

bp = Blueprint("manager", __name__, url_prefix="/manager")


def _whole_number(text):
    return int(text) if text and text.isdigit() else None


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


def _location_name():
    return venues.location_name(get_db(), g.user["location_id"])


# --- Courts on/off ----------------------------------------------------------------------

@bp.route("/")
@roles_required("manager")
def home():
    rows = courts.list_courts(get_db(), g.user["location_id"])
    return render_template("manager/courts.html", location_name=_location_name(), courts=rows)


@bp.route("/courts/<int:court_id>/off", methods=("GET", "POST"))
@roles_required("manager")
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
            return redirect(url_for("manager.home"))
    return render_template("manager/turn_off.html", location_name=_location_name(),
                           preview=preview, form=request.form, error=error,
                           hour_label=hour_label), status


@bp.route("/courts/<int:court_id>/on", methods=("POST",))
@roles_required("manager")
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
    return redirect(url_for("manager.home"))


# --- Local events -----------------------------------------------------------------------

@bp.route("/events")
@roles_required("manager")
def events_list():
    include_past = bool(request.args.get("past"))
    rows = events.list_for(get_db(), g.user, timeutil.now(), include_past=include_past)
    return render_template("manager/events.html", location_name=_location_name(),
                           events=rows, include_past=include_past)


@bp.route("/events/new", methods=("GET", "POST"))
@roles_required("manager")
def new_event():
    db, now = get_db(), timeutil.now()
    form = {"name": "", "start_date": "", "end_date": "", "multiplier": ""}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            events.create(db, g.user, form["name"], _parse_date(form["start_date"]),
                          _parse_date(form["end_date"]), _parse_number(form["multiplier"]), now)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Added local event “{form['name'].strip()}”.", "success")
            return redirect(url_for("manager.events_list"))
    return render_template("manager/event_form.html", location_name=_location_name(),
                           title="Add local event", submit_label="Add event",
                           form=form, error=error, today=now.date()), status


@bp.route("/events/<int:event_id>/edit", methods=("GET", "POST"))
@roles_required("manager")
def edit_event(event_id):
    db, now = get_db(), timeutil.now()
    row = events.get_for(db, g.user, event_id, now)
    if row is None:
        abort(404)
    if not row["can_edit"]:
        flash("Only upcoming events can be edited. One in progress can only be ended early.", "error")
        return redirect(url_for("manager.events_list"))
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
            return redirect(url_for("manager.events_list"))
    return render_template("manager/event_form.html", location_name=_location_name(),
                           title=f"Edit {row['name']}", submit_label="Save changes",
                           form=form, error=error, today=now.date()), status


@bp.route("/events/<int:event_id>/end", methods=("POST",))
@roles_required("manager")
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
    return redirect(url_for("manager.events_list"))


@bp.route("/events/<int:event_id>/delete", methods=("POST",))
@roles_required("manager")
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
    return redirect(url_for("manager.events_list"))


# --- Finding and cancelling bookings (with custom refund %) -----------------------------

@bp.route("/bookings", methods=("GET", "POST"))
@roles_required("manager")
def bookings():
    """POST keeps customer names and phone numbers out of the address bar."""
    text, results, error = "", None, None
    if request.method == "POST":
        text = request.form.get("q", "")
        try:
            results = frontdesk.find_bookings(get_db(), g.user, text, timeutil.now())
        except RuleError as e:
            error = str(e)
    return render_template("manager/bookings.html", location_name=_location_name(), text=text,
                           results=results, error=error, limit=frontdesk.MATCHES_SHOWN,
                           hour_label=hour_label)


@bp.route("/bookings/<int:booking_id>/cancel", methods=("GET", "POST"))
@roles_required("manager")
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
            return redirect(url_for("manager.bookings"))
    return render_template("desk/cancel.html", booking=row, chosen=chosen,
                           options=cancellations.staff_options(db, booking_id, g.user, now),
                           source_labels=cancellations.SOURCE_LABELS, can_set_refund=True,
                           back_url=url_for("manager.bookings"), form=request.form, error=error,
                           hour_label=hour_label), status


# --- Location coupons (step 4b) ---------------------------------------------------------

def _parse_int_or_raw(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return raw          # service validation turns non-ints into CouponError


def _parse_optional_date(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise CouponError("Enter valid start and end dates, or leave them blank.") from None


def _parse_pesos_as(text, err_cls):
    try:
        return pricing.parse_pesos(text)
    except ValueError as e:
        raise err_cls(str(e)) from None


def _coupon_form_defaults(row=None):
    if row is None:
        return {"code": "", "description": "", "discount_type": "percent", "discount_value": "",
                "max_discount": "", "min_spend": "", "valid_from": "", "valid_until": "",
                "max_total_uses": "", "max_uses_per_customer": "", "eligible_customers": ""}
    is_pct = row["discount_type"] == "percent"
    return {
        "code": row["code"],
        "description": row["description"] or "",
        "discount_type": row["discount_type"],
        "discount_value": str(row["discount_value"]) if is_pct else pricing.format_pesos_input(row["discount_value"]),
        "max_discount": pricing.format_pesos_input(row["max_discount_cents"]),
        "min_spend": pricing.format_pesos_input(row["min_spend_cents"]),
        "valid_from": row["valid_from"] or "",
        "valid_until": row["valid_until"] or "",
        "max_total_uses": "" if row["max_total_uses"] is None else str(row["max_total_uses"]),
        "max_uses_per_customer": "" if row["max_uses_per_customer"] is None else str(row["max_uses_per_customer"]),
        "eligible_customers": "\n".join(u["email"] or u["phone"] for u in row["eligible"]),
    }


def _parse_coupon_fields(db, form):
    kind = form["discount_type"]
    value = (_parse_int_or_raw(form["discount_value"]) if kind == "percent"
             else _parse_pesos_as(form["discount_value"], CouponError))
    fields = {
        "code": form["code"],
        "description": form["description"],
        "discount_type": kind,
        "discount_value": value,
        "max_discount_cents": _parse_pesos_as(form["max_discount"], CouponError),
        "min_spend_cents": _parse_pesos_as(form["min_spend"], CouponError),
        "valid_from": _parse_optional_date(form["valid_from"]),
        "valid_until": _parse_optional_date(form["valid_until"]),
        "max_total_uses": _parse_int_or_raw(form["max_total_uses"]),
        "max_uses_per_customer": _parse_int_or_raw(form["max_uses_per_customer"]),
    }
    eligible_ids = coupons.resolve_customers(db, form["eligible_customers"])
    return fields, eligible_ids


@bp.route("/coupons")
@roles_required("manager")
def coupons_list():
    rows = coupons.list_for(get_db(), g.user)
    return render_template("manager/coupons.html", location_name=_location_name(), coupons=rows)


@bp.route("/coupons/new", methods=("GET", "POST"))
@roles_required("manager")
def new_coupon():
    db, now = get_db(), timeutil.now()
    form = _coupon_form_defaults()
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            fields, eligible_ids = _parse_coupon_fields(db, form)
            coupons.create_coupon(db, g.user, now, eligible_user_ids=eligible_ids, **fields)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Created coupon {form['code'].strip().upper()}.", "success")
            return redirect(url_for("manager.coupons_list"))
    return render_template("manager/coupon_form.html", location_name=_location_name(),
                           title="Add location coupon", submit_label="Create coupon",
                           form=form, error=error), status


@bp.route("/coupons/<int:coupon_id>/edit", methods=("GET", "POST"))
@roles_required("manager")
def edit_coupon(coupon_id):
    db, now = get_db(), timeutil.now()
    row = coupons.get_for(db, g.user, coupon_id)
    if row is None or not row["can_edit"]:
        abort(404)
    form = _coupon_form_defaults(row)
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            fields, eligible_ids = _parse_coupon_fields(db, form)
            coupons.save_edits(db, g.user, coupon_id, now, eligible_ids, **fields)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Updated coupon {form['code'].strip().upper()}.", "success")
            return redirect(url_for("manager.coupons_list"))
    return render_template("manager/coupon_form.html", location_name=_location_name(),
                           title=f"Edit {row['code']}", submit_label="Save changes",
                           form=form, error=error, coupon=row), status


@bp.route("/coupons/<int:coupon_id>/toggle", methods=("POST",))
@roles_required("manager")
def toggle_coupon(coupon_id):
    db, now = get_db(), timeutil.now()
    row = coupons.get_for(db, g.user, coupon_id)
    if row is None or not row["can_edit"]:
        abort(404)
    active = request.form.get("active") == "1"
    try:
        coupons.set_coupon_active(db, g.user, coupon_id, active, now,
                                  reason=request.form.get("reason"))
        state = "turned back on" if active else "turned off"
        flash(f"Coupon {row['code']} {state}.", "success")
    except RuleError as e:
        flash(str(e), "error")
    return redirect(url_for("manager.coupons_list"))


@bp.route("/coupons/<int:coupon_id>/history")
@roles_required("manager")
def coupon_history(coupon_id):
    db = get_db()
    row = coupons.get_for(db, g.user, coupon_id)
    if row is None:
        abort(404)
    entries = coupons.describe_history(coupons.history(db, g.user, coupon_id), row["discount_type"])
    return render_template("manager/coupon_history.html", location_name=_location_name(),
                           coupon=row, entries=entries)


# --- Give credit (step 4b) --------------------------------------------------------------

@bp.route("/credits", methods=("GET", "POST"))
@roles_required("manager")
def credits_page():
    db, now = get_db(), timeutil.now()
    form = {"customer": "", "amount": "", "note": ""}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            customer = frontdesk.find_customer(db, form["customer"])
            amount_cents = _parse_pesos_as(form["amount"], CreditError)
            credits.give_staff_credit(db, g.user, customer["id"], amount_cents, form["note"], now)
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Added {peso(amount_cents)} credit to {customer['full_name']}.", "success")
            return redirect(url_for("manager.credits_page"))
    recent = credits.recent_staff_credits(db, location_id=g.user["location_id"])
    return render_template("manager/credits.html", location_name=_location_name(),
                           form=form, error=error, recent=recent), status


# --- Front desk accounts (step 4b) ------------------------------------------------------

@bp.route("/staff", methods=("GET", "POST"))
@roles_required("manager")
def staff_list():
    db, now = get_db(), timeutil.now()
    form = {"full_name": "", "email": "", "phone": ""}
    error, status = None, 200
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            users.create_staff_account(db, g.user, "front_desk", form["full_name"], form["email"],
                                       g.user["location_id"], now, phone=form["phone"])
        except RuleError as e:
            error, status = str(e), 422
        else:
            flash(f"Invited {form['full_name'].strip()} ({form['email'].strip().lower()}). "
                  "They can set their password on the Forgot password page using the demo code.",
                  "success")
            return redirect(url_for("manager.staff_list"))
    rows = users.list_staff(db, g.user)
    return render_template("manager/staff.html", location_name=_location_name(),
                           staff=rows, form=form, error=error), status


@bp.route("/staff/<int:user_id>/toggle", methods=("POST",))
@roles_required("manager")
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
    return redirect(url_for("manager.staff_list"))

"""
Coupons: using them, and managing them.

USING (checks at checkout): can THIS customer use THIS code for THIS
booking, right now? Use counts aren't stored on the coupon. They're counted
from bookings that used it and aren't cancelled, so cancelling a booking
gives the use back automatically (see the coupons table in schema.sql).

MANAGING (Day 4 step 6c): coupons can be created and changed AT ANY TIME,
including ones already in use, for flexibility in emergencies:
  * the admin manages every coupon, and may move one between a location
    and the whole business; a manager manages only their own location's
    coupons, which always stay at their location
  * every field can be edited; customers can be added or removed
    ("re-distributing" it); it can be turned off and on (never deleted, so
    past bookings and reports keep pointing at it)
  * every change is logged in coupon_changes with who, when, and each
    field's old and new value
  * bookings saved their discount when they were made, so editing a coupon
    never changes what anyone already paid; lowering a limit below the uses
    so far just stops further uses
"""
import json
import re
from datetime import date

from . import pricing
from .db import write_transaction
from .errors import CouponError
from .filters import peso
from .timeutil import format_ts
from .users import find_user

CODE_PATTERN = re.compile(r"[A-Z0-9]{3,20}")
EDITABLE = ("code", "description", "discount_type", "discount_value", "max_discount_cents",
            "min_spend_cents", "location_id", "valid_from", "valid_until",
            "max_total_uses", "max_uses_per_customer")


def find(db, code):
    """Look up a coupon by code. Codes ignore upper/lower case (COLLATE NOCASE)."""
    code = (code or "").strip()
    if not code:
        return None
    return db.execute("SELECT * FROM coupons WHERE code = ?", (code,)).fetchone()


def uses(db, coupon_id, user_id=None):
    """Times the coupon was used on bookings that aren't cancelled (optionally by one customer)."""
    sql = "SELECT COUNT(*) FROM bookings WHERE coupon_id = ? AND status <> 'cancelled'"
    params = [coupon_id]
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(user_id)
    return db.execute(sql, params).fetchone()[0]


def validate(db, code, user, location_id, subtotal_cents, now):
    """
    Return the coupon row if it can be used, otherwise raise CouponError
    with the reason. Dates are checked against today's date.
    """
    if user["role"] == "walk_in":
        raise CouponError("Coupons can't be used for walk-ins without an account.")
    coupon = find(db, code)
    if coupon is None:
        raise CouponError("That coupon code doesn't exist.")
    if not coupon["is_active"]:
        raise CouponError("That coupon is no longer active.")

    today = now.date().isoformat()
    if coupon["valid_from"] and today < coupon["valid_from"]:
        raise CouponError(f"That coupon can be used from {coupon['valid_from']}.")
    if coupon["valid_until"] and today > coupon["valid_until"]:
        raise CouponError("That coupon has expired.")

    if coupon["location_id"] is not None and coupon["location_id"] != location_id:
        place = db.execute("SELECT name FROM locations WHERE id = ?",
                           (coupon["location_id"],)).fetchone()["name"]
        raise CouponError(f"That coupon only works at {place}.")

    if coupon["min_spend_cents"] and subtotal_cents < coupon["min_spend_cents"]:
        raise CouponError(f"That coupon needs a booking of at least {peso(coupon['min_spend_cents'])}.")

    eligible = db.execute("SELECT user_id FROM coupon_eligible_users WHERE coupon_id = ?",
                          (coupon["id"],)).fetchall()
    if eligible and user["id"] not in {row["user_id"] for row in eligible}:
        raise CouponError("That coupon isn't available for your account.")

    if coupon["max_total_uses"] is not None and uses(db, coupon["id"]) >= coupon["max_total_uses"]:
        raise CouponError("That coupon has been fully used.")
    if (coupon["max_uses_per_customer"] is not None
            and uses(db, coupon["id"], user["id"]) >= coupon["max_uses_per_customer"]):
        raise CouponError("You've already used that coupon as many times as it allows.")

    return coupon


# =====================================================================================
# Managing coupons
# =====================================================================================

def _can_manage(actor, location_id):
    if actor["role"] == "admin":
        return True
    return actor["role"] == "manager" and location_id is not None and location_id == actor["location_id"]


def _positive_or_none(value, label):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CouponError(f"{label} must be a positive whole number, or empty for no limit.")
    return value


def _validated(db, data):
    """Check a whole coupon (after an edit, the edited fields plus the rest) and clean it up."""
    code = (data.get("code") or "").strip().upper()
    if not CODE_PATTERN.fullmatch(code):
        raise CouponError("Codes are 3–20 letters or numbers, e.g. WELCOME100.")
    kind = data.get("discount_type")
    if kind not in ("percent", "fixed"):
        raise CouponError("Choose a percent or a fixed peso discount.")
    value = data.get("discount_value")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CouponError("The discount must be a positive whole number.")
    if kind == "percent" and value > 100:
        raise CouponError("A percent discount can't be more than 100%.")
    if kind == "fixed" and data.get("max_discount_cents") is not None:
        raise CouponError("A maximum discount only applies to percent coupons.")
    valid_from, valid_until = data.get("valid_from"), data.get("valid_until")
    if valid_from and valid_until and valid_until < valid_from:
        raise CouponError("The end date must be on or after the start date.")
    location_id = data.get("location_id")
    if location_id is not None and db.execute(
            "SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone() is None:
        raise CouponError("That location doesn't exist.")
    return {
        "code": code,
        "description": (data.get("description") or "").strip() or None,
        "discount_type": kind,
        "discount_value": value,
        "max_discount_cents": _positive_or_none(data.get("max_discount_cents"), "The maximum discount"),
        "min_spend_cents": _positive_or_none(data.get("min_spend_cents"), "The minimum spend"),
        "location_id": location_id,
        # dates may come in as date objects or ISO text; stored as ISO text
        "valid_from": valid_from.isoformat() if hasattr(valid_from, "isoformat") else valid_from,
        "valid_until": valid_until.isoformat() if hasattr(valid_until, "isoformat") else valid_until,
        "max_total_uses": _positive_or_none(data.get("max_total_uses"), "The total use limit"),
        "max_uses_per_customer": _positive_or_none(data.get("max_uses_per_customer"),
                                                   "The per-customer limit"),
    }


def _check_code_free(db, code, coupon_id=None):
    taken = db.execute("SELECT id FROM coupons WHERE code = ? AND id IS NOT ?", (code, coupon_id)).fetchone()
    if taken:
        raise CouponError(f"The code {code} is already used by another coupon.")


def _log(db, coupon_id, action, details, actor, now):
    db.execute(
        """INSERT INTO coupon_changes (coupon_id, action, details, changed_by, changed_at)
           VALUES (?, ?, ?, ?, ?)""",
        (coupon_id, action, json.dumps(details, ensure_ascii=False, sort_keys=True), actor["id"],
         format_ts(now)),
    )


def creation_details(fields):
    """The log entry for a new coupon: every field, from nothing to its value."""
    return {key: [None, value] for key, value in fields.items() if value is not None}


def _customer_ids(db, user_ids):
    """Check every id is a customer account; return them sorted, without repeats."""
    ids = sorted(set(user_ids or ()))
    for user_id in ids:
        row = db.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None or row["role"] != "customer":
            raise CouponError("Coupons can only be given to customer accounts.")
    return ids


def create_coupon(db, actor, now, eligible_user_ids=(), **fields):
    """
    Create a coupon. fields: any of EDITABLE (money in centavos, dates as
    date or ISO text, None = no limit). A manager's coupons always belong to
    their own location. eligible_user_ids: limit it to these customers.
    Returns the new coupon's id.
    """
    if actor["role"] not in ("admin", "manager"):
        raise CouponError("You can't manage coupons.")
    if actor["role"] == "manager":
        fields["location_id"] = actor["location_id"]
    unknown = set(fields) - set(EDITABLE)
    if unknown:
        raise CouponError(f"Unknown coupon fields: {', '.join(sorted(unknown))}.")

    with write_transaction(db):
        data = _validated(db, fields)
        _check_code_free(db, data["code"])
        columns = ", ".join(EDITABLE)
        cur = db.execute(
            f"""INSERT INTO coupons ({columns}, is_active, created_by, created_at)
                VALUES ({", ".join("?" for _ in EDITABLE)}, 1, ?, ?)""",
            [data[key] for key in EDITABLE] + [actor["id"], format_ts(now)],
        )
        coupon_id = cur.lastrowid
        customers = _customer_ids(db, eligible_user_ids)
        db.executemany("INSERT INTO coupon_eligible_users (coupon_id, user_id) VALUES (?, ?)",
                       [(coupon_id, uid) for uid in customers])
        details = creation_details(data)
        if customers:
            details["customers"] = [None, customers]
        _log(db, coupon_id, "created", details, actor, now)
    return coupon_id


def _load_for(db, actor, coupon_id):
    coupon = db.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    if coupon is None:
        raise CouponError("That coupon wasn't found.")
    if not _can_manage(actor, coupon["location_id"]):
        raise CouponError("You can't change that coupon.")
    return coupon


def update_coupon(db, actor, coupon_id, now, **changes):
    """
    Change any fields of a coupon, at any time. Only the fields given are
    changed; the result must still be a valid coupon. A manager can't move a
    coupon away from their location. Logs each changed field's old and new
    value. Returns the logged changes.
    """
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise CouponError(f"Unknown coupon fields: {', '.join(sorted(unknown))}.")
    with write_transaction(db):
        coupon = _load_for(db, actor, coupon_id)
        if actor["role"] == "manager" and "location_id" in changes \
                and changes["location_id"] != actor["location_id"]:
            raise CouponError("Your coupons stay at your own location.")
        before = {key: coupon[key] for key in EDITABLE}
        after = _validated(db, {**before, **changes})
        _check_code_free(db, after["code"], coupon_id)
        diff = {key: [before[key], after[key]] for key in EDITABLE if before[key] != after[key]}
        if not diff:
            raise CouponError("Nothing was changed.")
        db.execute(
            f"UPDATE coupons SET {', '.join(f'{key} = ?' for key in diff)} WHERE id = ?",
            [after[key] for key in diff] + [coupon_id],
        )
        _log(db, coupon_id, "edited", diff, actor, now)
    return diff


def set_coupon_active(db, actor, coupon_id, active, now, reason=None):
    """Turn a coupon off (customers can't use it) or back on. Logged, with an optional reason."""
    with write_transaction(db):
        coupon = _load_for(db, actor, coupon_id)
        if bool(coupon["is_active"]) == bool(active):
            raise CouponError("That coupon is already " + ("on." if active else "off."))
        db.execute("UPDATE coupons SET is_active = ? WHERE id = ?", (int(active), coupon_id))
        details = {"is_active": [int(not active), int(active)]}
        if (reason or "").strip():
            details["reason"] = reason.strip()
        _log(db, coupon_id, "reactivated" if active else "deactivated", details, actor, now)


def set_eligible_customers(db, actor, coupon_id, user_ids, now):
    """
    Re-distribute a coupon: replace the list of customers who may use it.
    An empty list means anyone can use it. Logs who was added and removed.
    """
    with write_transaction(db):
        _load_for(db, actor, coupon_id)
        new = _customer_ids(db, user_ids)
        old = sorted(r["user_id"] for r in db.execute(
            "SELECT user_id FROM coupon_eligible_users WHERE coupon_id = ?", (coupon_id,)))
        if new == old:
            raise CouponError("Nothing was changed.")
        db.execute("DELETE FROM coupon_eligible_users WHERE coupon_id = ?", (coupon_id,))
        db.executemany("INSERT INTO coupon_eligible_users (coupon_id, user_id) VALUES (?, ?)",
                       [(coupon_id, uid) for uid in new])
        _log(db, coupon_id, "customers_changed",
             {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new))},
             actor, now)


def list_for(db, actor, location_id=None, all_locations_only=False):
    """
    The coupons this person sees, with their uses so far: the admin every
    coupon (optionally narrowed to business-wide or one location); a manager
    the business-wide ones (view only) and their own location's (can_edit).
    """
    if actor["role"] == "admin":
        if all_locations_only:
            scope, params = "cp.location_id IS NULL", []
        elif location_id is not None:
            scope, params = "cp.location_id = ?", [location_id]
        else:
            scope, params = "1 = 1", []
    elif actor["role"] == "manager":
        scope, params = "(cp.location_id IS NULL OR cp.location_id = ?)", [actor["location_id"]]
    else:
        raise CouponError("You can't manage coupons.")
    rows = db.execute(
        f"""SELECT cp.*, COALESCE(l.name, 'All locations') AS location_name,
                   (SELECT COUNT(*) FROM bookings b
                    WHERE b.coupon_id = cp.id AND b.status <> 'cancelled') AS uses,
                   (SELECT COUNT(*) FROM coupon_eligible_users e WHERE e.coupon_id = cp.id)
                       AS eligible_customers
            FROM coupons cp LEFT JOIN locations l ON l.id = cp.location_id
            WHERE {scope}
            ORDER BY cp.is_active DESC, cp.code""",
        params,
    ).fetchall()
    return [dict(r, can_edit=_can_manage(actor, r["location_id"])) for r in rows]


def history(db, actor, coupon_id):
    """Every logged change to one coupon, newest first, with who made it."""
    coupon = db.execute("SELECT location_id FROM coupons WHERE id = ?", (coupon_id,)).fetchone()
    if coupon is None:
        raise CouponError("That coupon wasn't found.")
    if actor["role"] == "manager" and coupon["location_id"] not in (None, actor["location_id"]):
        raise CouponError("You can't see that coupon.")
    if actor["role"] not in ("admin", "manager"):
        raise CouponError("You can't manage coupons.")
    return [dict(r, details=json.loads(r["details"])) for r in db.execute(
        """SELECT ch.action, ch.details, ch.changed_at, u.full_name AS changed_by_name, u.role
           FROM coupon_changes ch JOIN users u ON u.id = ch.changed_by
           WHERE ch.coupon_id = ?
           ORDER BY ch.changed_at DESC, ch.id DESC""",
        (coupon_id,),
    )]


def get_for(db, actor, coupon_id):
    """
    One coupon with its location name, uses, can_edit flag, and eligible
    customers if `actor` may view it (admin: any; manager: business-wide or
    own location); otherwise None so the page returns 404.
    """
    if actor["role"] not in ("admin", "manager"):
        return None
    row = db.execute(
        """SELECT cp.*, COALESCE(l.name, 'All locations') AS location_name,
                  (SELECT COUNT(*) FROM bookings b
                   WHERE b.coupon_id = cp.id AND b.status <> 'cancelled') AS uses
           FROM coupons cp LEFT JOIN locations l ON l.id = cp.location_id
           WHERE cp.id = ?""",
        (coupon_id,),
    ).fetchone()
    if row is None:
        return None
    if actor["role"] == "manager" and row["location_id"] not in (None, actor["location_id"]):
        return None
    eligible = db.execute(
        """SELECT u.id, u.full_name, u.email, u.phone
           FROM coupon_eligible_users e JOIN users u ON u.id = e.user_id
           WHERE e.coupon_id = ?
           ORDER BY u.full_name, u.id""",
        (coupon_id,),
    ).fetchall()
    return dict(row, can_edit=_can_manage(actor, row["location_id"]), eligible=eligible)


def resolve_customers(db, raw_text):
    """
    Turn comma- or newline-separated emails/mobile numbers into active customer
    user IDs. Blank text -> [] (anyone can use the coupon).
    """
    entries = [part.strip() for part in re.split(r"[\n,]+", raw_text or "") if part.strip()]
    ids = []
    for entry in entries:
        found = find_user(db, entry)
        if found is None or found["role"] != "customer" or not found["is_active"]:
            raise CouponError(f"No customer account found for “{entry}”.")
        ids.append(found["id"])
    return sorted(set(ids))


def save_edits(db, actor, coupon_id, now, eligible_user_ids, **changes):
    """
    Update a coupon's fields and/or its eligible customers list from one form.
    Raises CouponError('Nothing was changed.') if neither changed.
    """
    coupon = _load_for(db, actor, coupon_id)
    new_customers = _customer_ids(db, eligible_user_ids)
    old_customers = sorted(r["user_id"] for r in db.execute(
        "SELECT user_id FROM coupon_eligible_users WHERE coupon_id = ?", (coupon_id,)))
    before = {key: coupon[key] for key in EDITABLE}
    after = _validated(db, {**before, **changes})
    fields_changed = any(before[key] != after[key] for key in EDITABLE)
    customers_changed = new_customers != old_customers
    if not fields_changed and not customers_changed:
        raise CouponError("Nothing was changed.")
    if fields_changed:
        update_coupon(db, actor, coupon_id, now, **changes)
    if customers_changed:
        set_eligible_customers(db, actor, coupon_id, new_customers, now)


def _parse_int_or_raw(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return raw          # _validated turns non-ints into CouponError


def _parse_optional_date(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise CouponError("Enter valid start and end dates, or leave them blank.") from None


def _parse_pesos(text):
    try:
        return pricing.parse_pesos(text)
    except ValueError as e:
        raise CouponError(str(e)) from None


def form_defaults(row=None):
    """Initial string values for the coupon create/edit form (shared by manager and admin pages)."""
    if row is None:
        return {"code": "", "description": "", "discount_type": "percent", "discount_value": "",
                "max_discount": "", "min_spend": "", "valid_from": "", "valid_until": "",
                "max_total_uses": "", "max_uses_per_customer": "", "eligible_customers": "",
                "location_id": ""}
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
        "location_id": "" if row["location_id"] is None else str(row["location_id"]),
    }


def parse_form(db, form, include_location=False):
    """
    Parse raw coupon form strings into (fields_dict, eligible_user_ids).
    include_location: True on the admin page (blank -> None for all locations).
    """
    kind = form.get("discount_type", "")
    value = (_parse_int_or_raw(form.get("discount_value")) if kind == "percent"
             else _parse_pesos(form.get("discount_value")))
    fields = {
        "code": form.get("code", ""),
        "description": form.get("description", ""),
        "discount_type": kind,
        "discount_value": value,
        "max_discount_cents": _parse_pesos(form.get("max_discount")),
        "min_spend_cents": _parse_pesos(form.get("min_spend")),
        "valid_from": _parse_optional_date(form.get("valid_from")),
        "valid_until": _parse_optional_date(form.get("valid_until")),
        "max_total_uses": _parse_int_or_raw(form.get("max_total_uses")),
        "max_uses_per_customer": _parse_int_or_raw(form.get("max_uses_per_customer")),
    }
    if include_location:
        raw_loc = (form.get("location_id") or "").strip()
        if not raw_loc:
            fields["location_id"] = None
        elif raw_loc.isdigit():
            fields["location_id"] = int(raw_loc)
        else:
            raise CouponError("Choose a valid location.")
    eligible_ids = resolve_customers(db, form.get("eligible_customers", ""))
    return fields, eligible_ids


FIELD_LABELS = {
    "code": "Code", "description": "Description", "discount_type": "Type",
    "discount_value": "Discount", "max_discount_cents": "Max discount",
    "min_spend_cents": "Min spend", "location_id": "Location",
    "valid_from": "Valid from", "valid_until": "Valid until",
    "max_total_uses": "Total use limit", "max_uses_per_customer": "Per-customer limit",
    "is_active": "Active", "customers": "Eligible customers",
}


def _fmt_field(key, value, discount_type, location_names=None):
    if key == "location_id":
        if value is None:
            return "All locations"
        if location_names is not None:
            return location_names.get(value, f"Location #{value}")
        return str(value)
    if value is None:
        return "none"
    if key in ("max_discount_cents", "min_spend_cents"):
        return peso(value)
    if key == "discount_value":
        return f"{value}%" if discount_type == "percent" else peso(value)
    if key == "is_active":
        return "yes" if value else "no"
    if key == "customers":
        return ", ".join(f"#{uid}" for uid in value)
    return str(value)


def describe_history(entries, current_type, location_names=None):
    """Format coupon history rows into readable bullet lines (no money maths in templates)."""
    out = []
    for entry in entries:
        details = entry["details"]
        kind = details.get("discount_type", [None, current_type])[1] or current_type
        lines = []
        if entry["action"] == "customers_changed":
            if details.get("added"):
                lines.append("Added customers: " + ", ".join(f"#{u}" for u in details["added"]))
            if details.get("removed"):
                lines.append("Removed customers: " + ", ".join(f"#{u}" for u in details["removed"]))
        else:
            for key, value in details.items():
                if key == "reason":
                    lines.append(f"Reason: {value}")
                elif isinstance(value, list) and len(value) == 2:
                    label = FIELD_LABELS.get(key, key)
                    old_val, new_val = value
                    if old_val is None and not (entry["action"] == "edited" and key == "location_id"):
                        lines.append(f"{label}: {_fmt_field(key, new_val, kind, location_names)}")
                    else:
                        old_kind = details.get("discount_type", [kind, kind])[0] or kind
                        lines.append(
                            f"{label}: {_fmt_field(key, old_val, old_kind, location_names)} → "
                            f"{_fmt_field(key, new_val, kind, location_names)}"
                        )
        out.append({**entry, "lines": lines})
    return out

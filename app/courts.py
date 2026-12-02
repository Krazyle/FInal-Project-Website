"""
Managing courts: adding them, names and prices (Day 4 step 6d), and turning
them off and back on (Day 3 step 5).

Adding courts and changing prices: the admin only (PLAN.md).
  * a new court opens now (created_at), so the statistics only count its
    hours from now on
  * a court's NAME and PRICES can be changed at any time. New bookings use
    the new prices; bookings already made keep the price they were made at.
  * its SPORT, LOCATION and INDOOR/OUTDOOR can't be changed: that would
    silently rewrite its history in the statistics (e.g. a court switched
    to indoor would make its whole past count as indoor in the rainy-season
    comparison). If a court really changes, add a new court and turn the
    old one off, so the history stays honest.
  * every change is logged in court_changes (who, when, old and new value)

Turning a court off (repairs, resurfacing, a storm-damaged net...):
  * the court disappears from the availability grid and search, and
    can't be booked (booking.py only uses active courts)
  * every booking on it that hasn't STARTED yet is cancelled as a
    business cancellation with a 100% refund, with the reason given
  * games already in progress are left to finish
All of this happens in one transaction: either the court is off and every
upcoming booking is cancelled and refunded, or nothing changes at all.

Who: managers for courts at their own location (they're the first to know
about a broken net or a flooded court), and the admin for any court.
"""
import json

from . import pricing
from .cancellations import cancel_within_transaction
from .db import write_transaction
from .errors import CourtError
from .filters import peso
from .timeutil import format_ts

CAN_TURN_COURTS_ON_OFF = ("manager", "admin")
LOGGED_FIELDS = ("location_id", "name", "sport", "is_indoor", "weekday_rate_cents", "weekend_rate_cents")
EDITABLE = ("name", "weekday_rate_cents", "weekend_rate_cents")
FIXED = ("sport", "location_id", "is_indoor")     # can't change after the court is added
FIELD_LABELS = {
    "location_id": "Location",
    "name": "Name",
    "sport": "Sport",
    "is_indoor": "Setting",
    "weekday_rate_cents": "Weekday rate",
    "weekend_rate_cents": "Weekend rate",
}


# --- Adding courts, names and prices (admin only) ----------------------------------------

def creation_details(fields):
    """The log entry for a new court: every field, from nothing to its value."""
    return {key: [None, value] for key, value in fields.items()}


def _log(db, court_id, action, details, actor, now):
    db.execute(
        """INSERT INTO court_changes (court_id, action, details, changed_by, changed_at)
           VALUES (?, ?, ?, ?, ?)""",
        (court_id, action, json.dumps(details, ensure_ascii=False, sort_keys=True), actor["id"],
         format_ts(now)),
    )


def _check_rate(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CourtError(f"The {label} rate must be a positive amount.")


def _check_name_free(db, location_id, name, court_id=None):
    taken = db.execute("SELECT 1 FROM courts WHERE location_id = ? AND name = ? AND id IS NOT ?",
                       (location_id, name, court_id)).fetchone()
    if taken:
        raise CourtError(f"This location already has a court called {name}.")


def add_court(db, actor, location_id, name, sport, is_indoor, weekday_rate_cents,
              weekend_rate_cents, now):
    """Add a court to a location; it can be booked from now on. Returns its id."""
    if actor["role"] != "admin":
        raise CourtError("Only the admin can add courts.")
    name = (name or "").strip()
    if not name:
        raise CourtError("Give the court a name, e.g. Pickleball 4.")
    if sport not in ("tennis", "pickleball"):
        raise CourtError("Choose tennis or pickleball.")
    _check_rate(weekday_rate_cents, "weekday")
    _check_rate(weekend_rate_cents, "weekend")
    with write_transaction(db):
        location = db.execute("SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone()
        if location is None:
            raise CourtError("That location doesn't exist.")
        _check_name_free(db, location_id, name)
        fields = {"location_id": location_id, "name": name, "sport": sport,
                  "is_indoor": int(bool(is_indoor)), "weekday_rate_cents": weekday_rate_cents,
                  "weekend_rate_cents": weekend_rate_cents}
        cur = db.execute(
            """INSERT INTO courts (location_id, name, sport, is_indoor, weekday_rate_cents,
                                   weekend_rate_cents, created_at)
               VALUES (:location_id, :name, :sport, :is_indoor, :weekday_rate_cents,
                       :weekend_rate_cents, :created_at)""",
            {**fields, "created_at": format_ts(now)},
        )
        _log(db, cur.lastrowid, "created", creation_details(fields), actor, now)
    return cur.lastrowid


def update_court(db, actor, court_id, now, **changes):
    """
    Change a court's name and/or prices (admin only). Returns the logged
    changes, e.g. {"weekday_rate_cents": [50000, 55000]}.
    """
    if actor["role"] != "admin":
        raise CourtError("Only the admin can change court names and prices.")
    fixed = set(changes) & set(FIXED)
    if fixed:
        raise CourtError("A court's sport, location and indoor/outdoor can't be changed: add a new "
                         "court and turn this one off instead, so its history stays correct.")
    unknown = set(changes) - set(EDITABLE)
    if unknown:
        raise CourtError(f"Unknown court fields: {', '.join(sorted(unknown))}.")
    if "name" in changes:
        changes["name"] = (changes["name"] or "").strip()
        if not changes["name"]:
            raise CourtError("Give the court a name.")
    for field, label in (("weekday_rate_cents", "weekday"), ("weekend_rate_cents", "weekend")):
        if field in changes:
            _check_rate(changes[field], label)

    with write_transaction(db):
        court = db.execute("SELECT * FROM courts WHERE id = ?", (court_id,)).fetchone()
        if court is None:
            raise CourtError("That court wasn't found.")
        diff = {key: [court[key], value] for key, value in changes.items() if court[key] != value}
        if not diff:
            raise CourtError("Nothing was changed.")
        if "name" in diff:
            _check_name_free(db, court["location_id"], changes["name"], court_id)
        # Column names come from EDITABLE (checked above), never from the visitor.
        db.execute(f"UPDATE courts SET {', '.join(f'{key} = ?' for key in diff)} WHERE id = ?",
                   [changes[key] for key in diff] + [court_id])
        _log(db, court_id, "edited", diff, actor, now)
    return diff


def history(db, court_id):
    """Every change to a court, newest first: adding/editing it and turning it off/on."""
    edits = [dict(r, details=json.loads(r["details"])) for r in db.execute(
        """SELECT ch.action, ch.details, ch.changed_at, u.full_name AS changed_by_name
           FROM court_changes ch JOIN users u ON u.id = ch.changed_by
           WHERE ch.court_id = ?""", (court_id,))]
    switches = [{"action": "turned on" if r["is_active"] else "turned off",
                 "details": {"reason": r["reason"]} if r["reason"] else {},
                 "changed_at": r["changed_at"], "changed_by_name": r["changed_by_name"]}
                for r in db.execute(
        """SELECT s.is_active, s.reason, s.changed_at, u.full_name AS changed_by_name
           FROM court_status_changes s JOIN users u ON u.id = s.changed_by
           WHERE s.court_id = ?""", (court_id,))]
    return sorted(edits + switches, key=lambda r: r["changed_at"], reverse=True)


def parse_rate(text):
    """Turn a typed hourly peso rate into integer centavos, or None if blank; raises CourtError."""
    try:
        return pricing.parse_pesos(text)
    except ValueError as e:
        raise CourtError(str(e)) from None


def _fmt_field(key, value, location_names):
    if value is None:
        return "none"
    if key in ("weekday_rate_cents", "weekend_rate_cents"):
        return f"{peso(value)}/hr"
    if key == "is_indoor":
        return "Indoor" if value else "Outdoor"
    if key == "sport":
        return str(value).capitalize()
    if key == "location_id" and location_names is not None:
        return location_names.get(value, f"Location #{value}")
    return str(value)


def describe_history(entries, location_names=None):
    """Format court history rows into readable bullet lines (no money maths in templates)."""
    out = []
    for entry in entries:
        details = entry["details"]
        lines = []
        if "reason" in details:
            lines.append(f"Reason: {details['reason']}")
        for key, value in details.items():
            if key == "reason" or not (isinstance(value, list) and len(value) == 2):
                continue
            label = FIELD_LABELS.get(key, key)
            old_val, new_val = value
            if entry["action"] == "created" or old_val is None:
                lines.append(f"{label}: {_fmt_field(key, new_val, location_names)}")
            else:
                lines.append(
                    f"{label}: {_fmt_field(key, old_val, location_names)} → "
                    f"{_fmt_field(key, new_val, location_names)}"
                )
        out.append({**entry, "lines": lines})
    return out


def list_courts(db, location_id=None):
    """Courts (one location, or all), with their location name, for the management pages."""
    return db.execute(
        """SELECT c.*, l.name AS location_name FROM courts c JOIN locations l ON l.id = c.location_id
           WHERE (? IS NULL OR c.location_id = ?)
           ORDER BY l.name, c.sport DESC, c.name""",
        (location_id, location_id),
    ).fetchall()


# --- Turning courts off and on (managers at their location, and the admin) ----------------


def _load_court_for(db, actor, court_id):
    """The court row, if `actor` may turn it on or off; raises CourtError otherwise."""
    if actor["role"] not in CAN_TURN_COURTS_ON_OFF:
        raise CourtError("Only managers and admins can turn courts on or off.")
    court = db.execute("SELECT * FROM courts WHERE id = ?", (court_id,)).fetchone()
    if court is None:
        raise CourtError("That court wasn't found.")
    if actor["role"] == "manager" and court["location_id"] != actor["location_id"]:
        raise CourtError("You can only turn courts on or off at your own location.")
    return court


def court_for(db, actor, court_id):
    """
    One court (with location_name) if `actor` may turn it on or off; otherwise
    None, so a page can return 404 without confirming another location's court.
    """
    if actor["role"] not in CAN_TURN_COURTS_ON_OFF:
        return None
    row = db.execute(
        """SELECT c.*, l.name AS location_name
           FROM courts c JOIN locations l ON l.id = c.location_id
           WHERE c.id = ?""",
        (court_id,),
    ).fetchone()
    if row is None:
        return None
    if actor["role"] == "manager" and row["location_id"] != actor["location_id"]:
        return None
    return row


def upcoming_bookings(db, court_id, now):
    """Confirmed bookings on this court that haven't started yet, soonest first."""
    return db.execute(
        """
        SELECT b.id, b.user_id, b.total_cents, b.booking_date, b.start_hour, b.end_hour,
               COALESCE(b.walk_in_name, u.full_name) AS customer_name
        FROM bookings b
        JOIN users u ON u.id = b.user_id
        WHERE b.court_id = ? AND b.status = 'confirmed'
          AND b.booking_date || ' ' || printf('%02d:00:00', b.start_hour) > ?
        ORDER BY b.booking_date, b.start_hour
        """,
        (court_id, format_ts(now)),
    ).fetchall()


def turn_off_preview(db, actor, court_id, now):
    """
    What the turn-off confirmation page shows: the court, its upcoming bookings
    that will be cancelled, and their total refund in centavos. None if the
    court isn't found or isn't at the manager's location.
    """
    court = court_for(db, actor, court_id)
    if court is None:
        return None
    bookings = upcoming_bookings(db, court_id, now)
    return {
        "court": court,
        "bookings": bookings,
        "total_refund_cents": sum(b["total_cents"] for b in bookings),
    }


def turn_off_court(db, actor, court_id, reason, now):
    """
    Turn a court off and cancel its upcoming bookings (100% refunds).
    Returns {"cancelled": number of bookings, "refunded_cents": total refunded}.
    The page should show upcoming_bookings() first, so staff see who will
    be affected before confirming.
    """
    reason = (reason or "").strip()
    with write_transaction(db):
        court = _load_court_for(db, actor, court_id)
        if not reason:
            raise CourtError("Please give a reason for turning the court off.")
        if not court["is_active"]:
            raise CourtError("That court is already off.")

        _set_active(db, court_id, False, actor, now, reason)
        refunded = 0
        bookings = upcoming_bookings(db, court_id, now)
        for b in bookings:
            refund = cancel_within_transaction(db, b["id"], actor, now,
                                               reason=f"Court closed: {reason}", source="business")
            refunded += refund["refund_cents"]
    return {"cancelled": len(bookings), "refunded_cents": refunded}


def turn_on_court(db, actor, court_id, now, reason=None):
    """Make a court bookable again. Cancelled bookings stay cancelled."""
    with write_transaction(db):
        court = _load_court_for(db, actor, court_id)
        if court["is_active"]:
            raise CourtError("That court is already on.")
        _set_active(db, court_id, True, actor, now, (reason or "").strip() or None)


def _set_active(db, court_id, active, actor, now, reason):
    """
    THE only place a court's on/off state changes. It updates both records
    together: courts.is_active (its state now) and a court_status_changes
    row (its state over time). The caller's write_transaction makes them
    succeed or fail as one, so they can't disagree.
    """
    db.execute("UPDATE courts SET is_active = ? WHERE id = ?", (int(active), court_id))
    db.execute(
        """INSERT INTO court_status_changes (court_id, is_active, changed_at, changed_by, reason)
           VALUES (?, ?, ?, ?, ?)""",
        (court_id, int(active), format_ts(now), actor["id"], reason),
    )


def status_mismatches(db):
    """
    Courts whose is_active disagrees with their latest history row (or, with
    no history, isn't on). Should always be empty; tests check it.
    """
    return db.execute(
        """
        SELECT c.id, c.is_active,
               COALESCE((SELECT s.is_active FROM court_status_changes s
                         WHERE s.court_id = c.id
                         ORDER BY s.changed_at DESC, s.id DESC LIMIT 1), 1) AS history_says
        FROM courts c
        WHERE c.is_active <> COALESCE((SELECT s.is_active FROM court_status_changes s
                                       WHERE s.court_id = c.id
                                       ORDER BY s.changed_at DESC, s.id DESC LIMIT 1), 1)
        """
    ).fetchall()

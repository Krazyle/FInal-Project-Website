"""
Holidays and local events: date-based price changes (pricing_adjustments).

  holiday      all locations (location_id NULL); the admin manages them
  local event  one location; the admin, or that location's manager

The price on those dates = the normal rate × multiplier (pricing.py).
Rules (Day 4 step 6b):
  * multiplier: any number of 0 or more. 0 makes it free; there's no upper
    limit, and staff are responsible for typing it carefully. Only negative
    numbers are refused (they'd mean paying people to play).
  * no overlaps within the same scope: two holidays, or two events at one
    location, can't cover the same day, or it would be unclear which price
    applies. A local event MAY overlap a holiday; the local event wins.
  * only UPCOMING ones (starting after today) can be edited or removed. One
    in progress can only be ENDED EARLY: today becomes its last day. Past
    ones are locked, so the records keep showing which price was in effect.
    (Bookings save their price when made, so none of this ever changes what
    anyone already paid.)
  * new ones can't start in the past.
"""
import math
from datetime import date

from .db import write_transaction
from .errors import EventError
from .timeutil import format_ts


def _can_manage(actor, location_id):
    """Admins manage everything; a manager only events at their own location."""
    if actor["role"] == "admin":
        return True
    return actor["role"] == "manager" and location_id is not None and location_id == actor["location_id"]


def _clean(name, start_date, end_date, multiplier):
    name = (name or "").strip()
    if not name:
        raise EventError("Give the holiday or event a name.")
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise EventError("Choose a start and an end date.")
    if end_date < start_date:
        raise EventError("The end date must be on or after the start date.")
    if (isinstance(multiplier, bool) or not isinstance(multiplier, (int, float))
            or not math.isfinite(multiplier)):
        raise EventError("Enter the price change as a number, e.g. 1.25 for 25% more.")
    if multiplier < 0:
        raise EventError("The price change can't be negative. Use 0 for free.")
    return name, float(multiplier)


def _check_no_overlap(db, location_id, start_date, end_date, ignore_id=None):
    """Refuse a date range that overlaps another one of the same scope."""
    clash = db.execute(
        """SELECT name, start_date, end_date FROM pricing_adjustments
           WHERE location_id IS ? AND id IS NOT ?
             AND start_date <= ? AND end_date >= ?
           LIMIT 1""",
        (location_id, ignore_id, end_date.isoformat(), start_date.isoformat()),
    ).fetchone()
    if clash:
        kind = "holiday" if location_id is None else "event at this location"
        raise EventError(f"That overlaps another {kind}: {clash['name']} "
                         f"({clash['start_date']} to {clash['end_date']}).")


def _load(db, actor, adjustment_id):
    row = db.execute("SELECT * FROM pricing_adjustments WHERE id = ?", (adjustment_id,)).fetchone()
    if row is None:
        raise EventError("That holiday or event wasn't found.")
    if not _can_manage(actor, row["location_id"]):
        raise EventError("You can't change that holiday or event.")
    return row


def create(db, actor, name, start_date, end_date, multiplier, now, location_id=None):
    """
    Add a holiday (location_id None, admin only) or a local event.
    A manager's events are always at their own location. Returns the id.
    """
    if actor["role"] not in ("admin", "manager"):
        raise EventError("You can't manage holidays or events.")
    if actor["role"] == "manager":
        location_id = actor["location_id"]          # managers: always their own location
    name, multiplier = _clean(name, start_date, end_date, multiplier)
    if start_date < now.date():
        raise EventError("A new holiday or event can't start in the past.")
    with write_transaction(db):
        if location_id is not None and db.execute(
                "SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone() is None:
            raise EventError("That location doesn't exist.")
        _check_no_overlap(db, location_id, start_date, end_date)
        cur = db.execute(
            """INSERT INTO pricing_adjustments (name, location_id, start_date, end_date, multiplier,
                                                created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, location_id, start_date.isoformat(), end_date.isoformat(), multiplier,
             actor["id"], format_ts(now)),
        )
    return cur.lastrowid


def _check_upcoming(row, now, action):
    if row["start_date"] <= now.date().isoformat():
        raise EventError(f"Only upcoming holidays and events can be {action}. "
                         "One that has started can only be ended early.")


def update(db, actor, adjustment_id, name, start_date, end_date, multiplier, now):
    """Change an upcoming one's name, dates or price change (not its location)."""
    name, multiplier = _clean(name, start_date, end_date, multiplier)
    if start_date < now.date():
        raise EventError("It can't be moved to start in the past.")
    with write_transaction(db):
        row = _load(db, actor, adjustment_id)
        _check_upcoming(row, now, "edited")
        _check_no_overlap(db, row["location_id"], start_date, end_date, ignore_id=adjustment_id)
        db.execute(
            """UPDATE pricing_adjustments SET name = ?, start_date = ?, end_date = ?, multiplier = ?
               WHERE id = ?""",
            (name, start_date.isoformat(), end_date.isoformat(), multiplier, adjustment_id),
        )


def remove(db, actor, adjustment_id, now):
    """Delete an upcoming one (it never applied to anything, so nothing is lost)."""
    with write_transaction(db):
        row = _load(db, actor, adjustment_id)
        _check_upcoming(row, now, "removed")
        db.execute("DELETE FROM pricing_adjustments WHERE id = ?", (adjustment_id,))


def end_early(db, actor, adjustment_id, now):
    """Stop one that's in progress: today becomes its last day."""
    today = now.date().isoformat()
    with write_transaction(db):
        row = _load(db, actor, adjustment_id)
        if not row["start_date"] <= today <= row["end_date"]:
            raise EventError("Only a holiday or event that's happening now can be ended early.")
        if row["end_date"] == today:
            raise EventError("It already ends today.")
        db.execute("UPDATE pricing_adjustments SET end_date = ? WHERE id = ?", (today, adjustment_id))


def get_for(db, actor, adjustment_id, now):
    """
    One holiday or event if `actor` may manage it, with status/can_edit flags;
    otherwise None, so a page can return 404 without exposing other locations.
    """
    row = db.execute(
        """SELECT a.*, COALESCE(l.name, 'All locations') AS location_name
           FROM pricing_adjustments a
           LEFT JOIN locations l ON l.id = a.location_id
           WHERE a.id = ?""",
        (adjustment_id,),
    ).fetchone()
    if row is None or not _can_manage(actor, row["location_id"]):
        return None
    today = now.date().isoformat()
    item = dict(row)
    item["can_edit"] = row["start_date"] > today
    item["can_end_early"] = row["start_date"] <= today < row["end_date"]
    return item


def list_for(db, actor, now, include_past=False, location_id=None, holidays_only=False):
    """
    What this person sees: the admin everything (optionally narrowed to
    holidays only or one location), a manager the holidays plus their own
    location's events. Each row says what they may do with it now.
    """
    today = now.date().isoformat()
    if actor["role"] == "admin":
        if holidays_only:
            scope, params = "a.location_id IS NULL", []
        elif location_id is not None:
            scope, params = "a.location_id = ?", [location_id]
        else:
            scope, params = "1 = 1", []
    elif actor["role"] == "manager":
        scope, params = "(a.location_id IS NULL OR a.location_id = ?)", [actor["location_id"]]
    else:
        raise EventError("You can't manage holidays or events.")
    if not include_past:
        scope += " AND a.end_date >= ?"
        params.append(today)
    rows = db.execute(
        f"""SELECT a.*, COALESCE(l.name, 'All locations') AS location_name,
                   u.full_name AS created_by_name
            FROM pricing_adjustments a
            LEFT JOIN locations l ON l.id = a.location_id
            JOIN users u ON u.id = a.created_by
            WHERE {scope}
            ORDER BY a.start_date, a.location_id IS NOT NULL, location_name""",
        params,
    ).fetchall()
    result = []
    for r in rows:
        item = dict(r)
        mine = _can_manage(actor, r["location_id"])
        upcoming = r["start_date"] > today
        happening = r["start_date"] <= today <= r["end_date"]
        item["can_edit"] = mine and upcoming
        item["can_end_early"] = mine and happening and r["end_date"] != today
        item["status"] = "upcoming" if upcoming else ("happening" if happening else "past")
        result.append(item)
    return result

"""
The dashboard's choices and headline figures (Day 6 step 2a).

One dashboard for managers and the admin (PLAN.md, decided 27 Nov):
  * a manager always sees their own location; the location comes from
    their account, never from the address
  * the admin sees the whole business, or one location they pick

What's on it decides here; how each figure is counted stays in
app/analytics/ (revenue, utilization, customers, losses), which this file
only calls. It sits above the analytics package (like a page would), so the
package's own layer rules are untouched.
"""
from datetime import date

from . import venues
from .analytics import customers, losses, revenue, utilization
from .analytics.periods import CHOICES, Period, PeriodError, get_period

DEFAULT_RANGE = "30d"          # PLAN.md: dashboards open on the last 30 days

# The headline tiles, in order: (section, figure, label, kind, better).
#   kind:   money (centavos), count, rate (a fraction; its change is in points)
#   better: "up" or "down", which way counts as an improvement, so the page
#           can colour the change. Lower cancellations are good news.
SECTIONS = {"revenue": "Revenue", "utilization": "How full the courts are",
            "customers": "Customers", "losses": "Cancellations and no-shows"}
TILES = (
    ("revenue", "revenue_cents", "Revenue", "money", "up"),
    ("revenue", "played_bookings", "Bookings played", "count", "up"),
    ("revenue", "avg_booking_cents", "Average booking", "money", "up"),
    ("utilization", "occupancy_rate", "Occupancy", "rate", "up"),
    ("utilization", "peak_rate", "Peak-hours occupancy", "rate", "up"),
    ("utilization", "occupied_hours", "Hours booked", "count", "up"),
    ("customers", "active_customers", "Active customers", "count", "up"),
    ("customers", "new_customers", "New customers", "count", "up"),
    ("customers", "repeat_rate", "Played more than once", "rate", "up"),
    ("losses", "cancellation_rate", "Cancellation rate", "rate", "down"),
    ("losses", "no_show_rate", "No-show rate", "rate", "down"),
    ("losses", "refunded_cents", "Refunded", "money", "down"),
)
COMPARERS = {"revenue": revenue.compare, "utilization": utilization.compare,
             "customers": customers.compare, "losses": losses.compare}


# --- Whose figures -----------------------------------------------------------------------

def scope(db, user, asked_location=None):
    """
    Which location's figures this user sees:
      {"location_id": id or None (whole business), "name": ..., "choices": [...]}
    Managers: always their own location (asked_location is ignored).
    Admin: the whole business, or asked_location if it's a real location.
    choices: the locations the admin can pick from (empty for managers).
    Raises PermissionError for anyone else.
    """
    if user["role"] == "manager":
        return {"location_id": user["location_id"],
                "name": venues.location_name(db, user["location_id"]), "choices": []}
    if user["role"] != "admin":
        raise PermissionError("Only managers and the admin see dashboards.")
    choices = venues.all_location_names(db)
    names = {row["id"]: row["name"] for row in choices}
    if asked_location in names:
        return {"location_id": asked_location, "name": names[asked_location], "choices": choices}
    return {"location_id": None, "name": "All locations", "choices": choices}


# --- Which dates --------------------------------------------------------------------------

def _parse_date(text):
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def choose_period(key, start_text, end_text, today):
    """
    The period asked for in the filter, as (period, notice). Nothing asked
    for: the last 30 days. A range that can't be used (unknown choice, a
    custom range with missing or backwards dates, longer than two years)
    also falls back to the last 30 days, and the notice says why.
    """
    key = key or DEFAULT_RANGE
    try:
        return get_period(key, today, _parse_date(start_text), _parse_date(end_text)), None
    except PeriodError as e:
        return get_period(DEFAULT_RANGE, today), f"{e} Showing the last 30 days instead."


def range_choices():
    """The filter's options: [(key, label)], in order."""
    return list(CHOICES.items())


# --- The headline figures --------------------------------------------------------------------

def _trend(change, better):
    """'good', 'bad' or 'flat' for the change's direction; None when there's nothing to compare."""
    if change is None:
        return None
    if change == 0:
        return "flat"
    return "good" if (change > 0) == (better == "up") else "bad"


def headline(db, period: Period, location_id=None):
    """
    The headline tiles for a period, grouped by section:
      [{"section": "Revenue", "tiles": [{label, kind, current, previous,
         change, change_unit ("%" or "points"), trend}, ...]}, ...]
    Each figure is compared with the previous period of the same length
    (analytics.common.compare_figures: rates in percentage points).
    """
    figures = {name: compare(db, period, location_id) for name, compare in COMPARERS.items()}
    sections = {}
    for section, key, label, kind, better in TILES:
        figure = figures[section][key]
        is_rate = "change_points" in figure
        change = figure["change_points"] if is_rate else figure["change_pct"]
        sections.setdefault(section, []).append({
            "label": label, "kind": kind,
            "current": figure["current"], "previous": figure["previous"],
            "change": change, "change_unit": "points" if is_rate else "%",
            "trend": _trend(change, better),
        })
    return [{"section": SECTIONS[name], "tiles": tiles} for name, tiles in sections.items()]

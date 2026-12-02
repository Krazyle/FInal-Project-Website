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
from .analytics import (channels, customers, export, locations, losses, promotions, revenue,
                        trends, utilization)
from .analytics.common import GROUPINGS
from .analytics.periods import CHOICES, Period, PeriodError, get_period

DEFAULT_RANGE = "30d"          # PLAN.md: dashboards open on the last 30 days
SLOW_DAYS = 90                 # longer ranges (or whole-business views) show the loading popup
RAW_EXPORT = ("bookings", "All bookings (raw data)")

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


def parse_period(key, start_text, end_text, today):
    """Build the requested period (defaulting to 30 days); raises PeriodError if unusable."""
    return get_period(key or DEFAULT_RANGE, today, _parse_date(start_text), _parse_date(end_text))


def choose_period(key, start_text, end_text, today):
    """
    The period asked for in the filter, as (period, notice). Nothing asked
    for: the last 30 days. A range that can't be used (unknown choice, a
    custom range with missing or backwards dates, longer than two years)
    also falls back to the last 30 days, and the notice says why.
    """
    try:
        return parse_period(key, start_text, end_text, today), None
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


def headline(db, period: Period, location_id=None, utilization_summary=None):
    """
    The headline tiles for a period, grouped by section:
      [{"section": "Revenue", "tiles": [{label, kind, current, previous,
         change, change_unit ("%" or "points"), trend}, ...]}, ...]
    Each figure is compared with the previous period of the same length
    (analytics.common.compare_figures: rates in percentage points).
    utilization_summary: utilization.report()["summary"] if it's already been
    worked out (it's the slow one), so it isn't worked out twice.
    """
    figures = {name: (utilization_summary if name == "utilization" and utilization_summary
                      else compare(db, period, location_id))
               for name, compare in COMPARERS.items()}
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


# --- The charts (step 2b) --------------------------------------------------------------------

def choose_group(asked, period: Period):
    """
    How the over-time chart groups dates: what was asked for if it's valid,
    otherwise by day up to 31 days, by week up to 26 weeks, then by month,
    so a chart never has hundreds of bars.
    """
    if asked in GROUPINGS:
        return asked
    if period.days <= 31:
        return "day"
    return "week" if period.days <= 182 else "month"


def _heat_step(rate):
    """A heatmap cell's shade, 0 (empty) to 4 (full): five even steps of occupancy."""
    if rate is None:
        return None
    return min(int(rate * 5), 4)


def charts(db, period: Period, location_id=None, group="day"):
    """
    Everything below the headline figures, in display order. Money stays in
    centavos (the page formats it). Returns
      {"tiles": headline sections, "over_time", "group", "by_place", "places_are",
       "by_sport", "heatmap", "channels", "payment_mix", "coupons", "coupon_totals",
       "credit_flow", "seasons", "rankings"}
    by_place is revenue by court at one location, or by location for the
    whole business (the admin), where rankings is the location comparison.
    """
    util = utilization.report(db, period, location_id, group)
    sport_revenue = revenue.by_sport(db, period, location_id)
    whole_business = location_id is None
    rankings = locations.report(db, period)["locations"] if whole_business else None
    if whole_business:
        by_place = [{"name": r["name"], "revenue_cents": r["revenue_cents"]} for r in rankings]
    else:
        by_place = [{"name": r["court_name"], "revenue_cents": r["revenue_cents"]}
                    for r in revenue.by_court(db, period, location_id)]
    heatmap = [{"day": row["day"],
                "cells": [{**cell, "step": _heat_step(cell["rate"])} for cell in row["cells"]]}
               for row in util["heatmap"]]
    money = channels.report(db, period, location_id)
    promos = promotions.report(db, period, location_id)
    seasons = trends.report(db, period, location_id)["seasons"]
    return {
        "tiles": headline(db, period, location_id, utilization_summary=util["summary"]),
        "group": group,
        "over_time": revenue.over_time(db, period, location_id, group),
        "places_are": "locations" if whole_business else "courts",
        "by_place": sorted(by_place, key=lambda r: -r["revenue_cents"]),
        "by_sport": [{"sport": sport, **sport_revenue[sport], **util["by_sport"][sport]}
                     for sport in ("tennis", "pickleball")],
        "heatmap": heatmap,
        "heat_hours": [cell["hour"] for cell in heatmap[0]["cells"]] if heatmap else [],
        "channels": money["by_channel"],
        "payment_mix": money["payment_mix"],
        "coupons": promos["coupons"],
        "coupon_totals": promos["coupon_totals"],
        "credit_flow": promos["credit_flow"],
        # Only worth showing when the period has open hours in both seasons.
        "seasons": seasons if len({r["season"] for r in seasons["rows"] if r["open_hours"]}) == 2
                   else None,
        "rankings": rankings,
    }


# --- CSV exports (step 3) --------------------------------------------------------------------

def export_choices(location_id):
    """Section CSV exports available for this scope: [(name, title)]."""
    return [(name, title) for name, (title, _, _) in export.SECTIONS.items()
            if location_id is None or name != "locations"]


def check_export(user, sc, name, period: Period):
    """
    Validate that this user and scope may export `name`, and return the filename.
    Raises PermissionError (admin-only), LookupError (unknown), or ExportError
    (location comparison narrowed to one location).
    """
    if name == "bookings":
        pass
    elif name in export.SECTIONS:
        if name == "locations":
            if user["role"] != "admin":
                raise PermissionError("Only the admin can export the location comparison.")
            if sc["location_id"] is not None:
                raise export.ExportError("The location comparison is for the whole business only.")
    else:
        raise LookupError("Unknown export.")
    place = sc["name"] if sc["location_id"] is not None else None
    return export.filename(name, period, place)


def export_lines(db, name, period: Period, location_id=None):
    """Streaming CSV lines for a validated export name."""
    if name == "bookings":
        return export.bookings_csv(db, period, location_id)
    return export.section_csv(db, name, period, location_id)


def export_csv(db, user, name, period: Period, asked_location=None):
    """
    Validate access and build a streaming CSV export: (lines_generator, filename).
    Managers always export their own location; the location comparison is
    admin-only (whole business).
    """
    sc = scope(db, user, asked_location)
    fname = check_export(user, sc, name, period)
    return export_lines(db, name, period, sc["location_id"]), fname

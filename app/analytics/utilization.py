"""
Utilization: how full the courts are.

Topic file: imports only `common` and `periods` (see PLAN.md). The rule
(what counts as booked, what counts as open) lives in common.py:
  occupancy  = occupied hours ÷ open hours   (completed + no-show + confirmed)
  attendance = attended hours ÷ open hours   (completed only)
The gap between them is the effect of no-shows.

Rates are fractions (0.42 means 42%). A change in a rate is reported in
PERCENTAGE POINTS (42% -> 45% is +3 points), not as a % of a %, which is
the usual way to compare rates and avoids "up 7.1%" confusion.

Speed: everything is built from two inputs, capacity() and booked_hours(),
which take most of the time. A dashboard should call report(), which works
them out ONCE and builds every section from them. The single-section
functions (summary, heatmap...) are there for anything that needs only one.
"""
from .common import (GROUPINGS, booked_hours, bucket_start, capacity, is_peak,
                     percent_change, rate)

WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")   # Monday = 0


def _inputs(db, period, location_id):
    return capacity(db, period, location_id), booked_hours(db, period, location_id)


def _court_info(db, location_id):
    return db.execute(
        """SELECT c.id, c.name, c.sport, c.is_indoor, c.is_active, l.name AS location_name
           FROM courts c JOIN locations l ON l.id = c.location_id
           WHERE (? IS NULL OR c.location_id = ?)""",
        (location_id, location_id),
    ).fetchall()


# --- One call for the whole dashboard ------------------------------------------------

def report(db, period, location_id=None, group="day"):
    """Every utilization section for one period, from a single calculation."""
    cap, booked = _inputs(db, period, location_id)
    previous = _summary(*_inputs(db, period.previous(), location_id))
    current = _summary(cap, booked)
    courts = _by_court(cap, booked, _court_info(db, location_id))
    heat = _heatmap(cap, booked)
    return {
        "summary": _compare(current, previous),
        "heatmap": heat,
        "busiest_and_quietest": _busiest_and_quietest(heat),
        "over_time": _over_time(cap, booked, period, group),
        "by_court": courts,
        "by_sport": _by_sport(courts),
    }


# --- Single sections -------------------------------------------------------------------

def summary(db, period, location_id=None):
    """The headline utilization figures for a period."""
    return _summary(*_inputs(db, period, location_id))


def compare(db, period, location_id=None):
    """
    Each figure next to the previous period of the same length.
    Hours get change_pct (% change); rates get change_points (percentage points).
    """
    return _compare(summary(db, period, location_id), summary(db, period.previous(), location_id))


def heatmap(db, period, location_id=None):
    """
    One row per weekday (Mon–Sun), one cell per opening hour:
    {"weekday": 0, "day": "Mon", "cells": [{"hour": 6, "open": .., "occupied": ..,
                                            "rate": .., "is_peak": ..}, ...]}
    `open` is how many court-hours were available in that cell over the whole
    period, so cells stay comparable even when the period has, say, five
    Mondays but four Sundays.
    """
    return _heatmap(*_inputs(db, period, location_id))


def busiest_and_quietest(db, period, location_id=None, count=5):
    """The `count` fullest and emptiest weekday-hour cells (only cells that were open)."""
    return _busiest_and_quietest(heatmap(db, period, location_id), count)


def over_time(db, period, location_id=None, group="day"):
    """Occupancy per day, week (from Monday) or month, every bucket listed."""
    cap, booked = _inputs(db, period, location_id)
    return _over_time(cap, booked, period, group)


def by_court(db, period, location_id=None):
    """Every court with its open, occupied and attended hours, fullest first."""
    cap, booked = _inputs(db, period, location_id)
    return _by_court(cap, booked, _court_info(db, location_id))


def by_sport(db, period, location_id=None):
    """{"tennis": {...}, "pickleball": {...}} with open/occupied hours and occupancy."""
    return _by_sport(by_court(db, period, location_id))


# --- Building blocks (no database access) ------------------------------------------------

def _peak_split(by_weekday_hour):
    peak = sum(n for (weekday, hour), n in by_weekday_hour.items() if is_peak(weekday, hour))
    return peak, sum(by_weekday_hour.values()) - peak


def _summary(cap, booked):
    peak_open, off_peak_open = cap.peak_split()
    peak_occupied, off_peak_occupied = _peak_split(booked.occupied_by_weekday_hour)
    return {
        "open_hours": cap.total,
        "closed_hours": cap.closed,                 # lost to courts being turned off
        "occupied_hours": booked.occupied,
        "attended_hours": booked.attended,
        "occupancy_rate": rate(booked.occupied, cap.total),
        "attendance_rate": rate(booked.attended, cap.total),
        "peak_open_hours": peak_open,
        "peak_occupied_hours": peak_occupied,
        "peak_rate": rate(peak_occupied, peak_open),
        "off_peak_open_hours": off_peak_open,
        "off_peak_occupied_hours": off_peak_occupied,
        "off_peak_rate": rate(off_peak_occupied, off_peak_open),
    }


def _compare(current, previous):
    result = {}
    for key, value in current.items():
        before = previous[key]
        entry = {"current": value, "previous": before}
        if key.endswith("_rate"):
            both = value is not None and before is not None
            entry["change_points"] = round((value - before) * 100, 1) if both else None
        else:
            entry["change_pct"] = percent_change(value, before)
        result[key] = entry
    return result


def _heatmap(cap, booked):
    hours = sorted({hour for (_, hour) in cap.by_weekday_hour}) or list(range(6, 22))
    rows = []
    for weekday, name in enumerate(WEEKDAY_NAMES):
        cells = []
        for hour in hours:
            open_hours = cap.by_weekday_hour.get((weekday, hour), 0)
            occupied = booked.occupied_by_weekday_hour.get((weekday, hour), 0)
            cells.append({"hour": hour, "open": open_hours, "occupied": occupied,
                          "rate": rate(occupied, open_hours), "is_peak": is_peak(weekday, hour)})
        rows.append({"weekday": weekday, "day": name, "cells": cells})
    return rows


def _busiest_and_quietest(heat, count=5):
    cells = [dict(cell, weekday=row["weekday"], day=row["day"])
             for row in heat for cell in row["cells"] if cell["open"]]
    ranked = sorted(cells, key=lambda c: (c["rate"], -c["weekday"], -c["hour"]), reverse=True)
    return {"busiest": ranked[:count], "quietest": ranked[::-1][:count]}


def _over_time(cap, booked, period, group):
    if group not in GROUPINGS:
        raise ValueError(f"group must be one of {GROUPINGS}")
    buckets = {}
    for day in period.dates():
        b = buckets.setdefault(bucket_start(day, group).isoformat(), {"open": 0, "occupied": 0})
        b["open"] += cap.by_date.get(day, 0)
        b["occupied"] += booked.occupied_by_date.get(day, 0)
    return [{"bucket": key, "open_hours": b["open"], "occupied_hours": b["occupied"],
             "occupancy_rate": rate(b["occupied"], b["open"])} for key, b in buckets.items()]


def _by_court(cap, booked, courts):
    result = []
    for c in courts:
        open_hours = cap.by_court.get(c["id"], 0)
        occupied = booked.occupied_by_court.get(c["id"], 0)
        result.append({"court_id": c["id"], "court_name": c["name"], "location_name": c["location_name"],
                       "sport": c["sport"], "is_indoor": c["is_indoor"], "is_active": c["is_active"],
                       "open_hours": open_hours, "occupied_hours": occupied,
                       "attended_hours": booked.attended_by_court.get(c["id"], 0),
                       "occupancy_rate": rate(occupied, open_hours)})
    # Fullest first; courts with no open hours (None) go last.
    result.sort(key=lambda r: (r["occupancy_rate"] is None, -(r["occupancy_rate"] or 0),
                               r["location_name"], r["court_name"]))
    return result


def _by_sport(courts):
    totals = {sport: {"open_hours": 0, "occupied_hours": 0} for sport in ("tennis", "pickleball")}
    for row in courts:
        totals[row["sport"]]["open_hours"] += row["open_hours"]
        totals[row["sport"]]["occupied_hours"] += row["occupied_hours"]
    for t in totals.values():
        t["occupancy_rate"] = rate(t["occupied_hours"], t["open_hours"])
    return totals

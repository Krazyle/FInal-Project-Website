"""
Trends: the rainy season's effect on indoor and outdoor courts.

Topic file: imports only `common` and `periods` (see PLAN.md).

Rainy season = config.RAINY_MONTHS (June–October); every other month is dry.
For each season × setting (indoor / outdoor): open hours, occupied hours,
occupancy and revenue, using the same utilization and revenue rules as
everywhere else (common.capacity, common.booked_hours, common.KEPT_REVENUE).

If the period doesn't include a season, that season's figures are 0 and its
occupancy is None (nothing to compare), rather than a misleading 0%.
"""
from datetime import date

from .common import FROM_BOOKINGS, KEPT_REVENUE, booked_hours, capacity, is_rainy, rate, where

SEASONS = ("rainy", "dry")
SETTINGS = ("indoor", "outdoor")


def seasons(db, period, location_id=None):
    """
    [{"season": "rainy", "setting": "outdoor", "open_hours", "occupied_hours",
      "occupancy_rate", "revenue_cents"}, ...] for all 4 combinations, plus
    the effect: outdoor occupancy in the rainy season minus in the dry season,
    in percentage points (the same for indoor).
    """
    cap = capacity(db, period, location_id)
    booked = booked_hours(db, period, location_id)
    indoor = {r["id"]: bool(r["is_indoor"]) for r in db.execute("SELECT id, is_indoor FROM courts")}

    where_sql, params = where(period, location_id)
    revenue = {}
    for r in db.execute(
        f"""SELECT b.court_id, b.booking_date, SUM({KEPT_REVENUE}) AS revenue
            {FROM_BOOKINGS} {where_sql} GROUP BY b.court_id, b.booking_date""",
        params,
    ):
        revenue[(r["court_id"], date.fromisoformat(r["booking_date"]))] = r["revenue"]

    totals = {(s, t): {"open_hours": 0, "occupied_hours": 0, "revenue_cents": 0}
              for s in SEASONS for t in SETTINGS}

    def key(court_id, day):
        return ("rainy" if is_rainy(day) else "dry", "indoor" if indoor[court_id] else "outdoor")

    for (court_id, day), hours in cap.by_court_date.items():
        totals[key(court_id, day)]["open_hours"] += hours
    for (court_id, day), hours in booked.occupied_by_court_date.items():
        totals[key(court_id, day)]["occupied_hours"] += hours
    for (court_id, day), cents in revenue.items():
        totals[key(court_id, day)]["revenue_cents"] += cents

    rows = [{"season": s, "setting": t, **v, "occupancy_rate": rate(v["occupied_hours"], v["open_hours"])}
            for (s, t), v in totals.items()]
    by = {(r["season"], r["setting"]): r["occupancy_rate"] for r in rows}

    def effect(setting):
        rainy, dry = by[("rainy", setting)], by[("dry", setting)]
        return round((rainy - dry) * 100, 1) if rainy is not None and dry is not None else None

    return {"rows": rows, "rain_effect_points": {t: effect(t) for t in SETTINGS}}


def report(db, period, location_id=None):
    return {"seasons": seasons(db, period, location_id)}

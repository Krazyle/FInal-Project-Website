"""
Locations: the admin's side-by-side comparison of all locations.

Topic file: imports only `common` and `periods` (see PLAN.md). It can't call
revenue.py, utilization.py and the others (topic files never import each
other), so it builds the same figures from the same shared rules in
common.py (KEPT_REVENUE, PLAYED, capacity, booked_hours...). A test checks
that every location's row equals what revenue, utilization, losses and
customers report for that location, so they can't drift apart.

For the whole business only: a manager sees their own location's
dashboard, not this comparison.
"""
from .common import (FROM_BOOKINGS_AND_OWNER, IS_CUSTOMER_ACCOUNT, KEPT_REVENUE, PLAYED,
                     booked_hours, capacity, rate, where)

# Figures that get a rank (1 = best). For cancellations and no-shows lower is better.
RANKED = {"revenue_cents": "high", "occupancy_rate": "high", "active_customers": "high",
          "cancellation_rate": "low", "no_show_rate": "low"}


def compare(db, period):
    """One row per location with its key figures and ranks, highest revenue first."""
    where_sql, params = where(period)
    stats = {r["location_id"]: r for r in db.execute(
        f"""
        SELECT c.location_id,
               COUNT(*)                                       AS scheduled,
               SUM(b.status = 'cancelled')                    AS cancelled,
               SUM(b.status = 'no_show')                      AS no_shows,
               SUM({PLAYED})                                  AS played,
               SUM({KEPT_REVENUE})                            AS revenue,
               SUM(CASE WHEN {PLAYED} THEN b.total_cents END) AS played_cents,
               COUNT(DISTINCT CASE WHEN {PLAYED} AND {IS_CUSTOMER_ACCOUNT} THEN b.user_id END)
                                                              AS active_customers
        {FROM_BOOKINGS_AND_OWNER} {where_sql}
        GROUP BY c.location_id
        """,
        params,
    )}

    # Open and occupied hours per location, from the same capacity rules.
    cap = capacity(db, period)
    booked = booked_hours(db, period)
    court_location = {r["id"]: r["location_id"] for r in db.execute("SELECT id, location_id FROM courts")}
    open_hours, occupied = {}, {}
    for court_id, hours in cap.by_court.items():
        open_hours[court_location[court_id]] = open_hours.get(court_location[court_id], 0) + hours
    for court_id, hours in booked.occupied_by_court.items():
        occupied[court_location[court_id]] = occupied.get(court_location[court_id], 0) + hours

    rows = []
    for loc in db.execute("SELECT id, name, barangay FROM locations ORDER BY name"):
        s = stats.get(loc["id"])
        played = s["played"] if s else 0
        rows.append({
            "location_id": loc["id"], "name": loc["name"], "barangay": loc["barangay"],
            "revenue_cents": s["revenue"] if s else 0,
            "played_bookings": played,
            "avg_booking_cents": round(s["played_cents"] / played) if played else 0,
            "occupancy_rate": rate(occupied.get(loc["id"], 0), open_hours.get(loc["id"], 0)),
            "active_customers": s["active_customers"] if s else 0,
            "cancellation_rate": rate(s["cancelled"], s["scheduled"]) if s else None,
            "no_show_rate": rate(s["no_shows"], played) if s else None,
        })

    total = sum(r["revenue_cents"] for r in rows)
    for r in rows:
        r["revenue_share"] = rate(r["revenue_cents"], total)
    _add_ranks(rows)
    rows.sort(key=lambda r: (-r["revenue_cents"], r["name"]))
    return rows


def _add_ranks(rows):
    """rank_<figure> = 1 for the best location. Locations with no value aren't ranked."""
    for figure, better in RANKED.items():
        valued = [r for r in rows if r[figure] is not None]
        valued.sort(key=lambda r: r[figure], reverse=(better == "high"))
        for r in rows:
            r[f"rank_{figure}"] = None
        for position, r in enumerate(valued, start=1):
            r[f"rank_{figure}"] = position


def report(db, period):
    return {"locations": compare(db, period)}

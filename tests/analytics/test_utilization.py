"""
Utilization (app/analytics/utilization.py and the capacity/booked-hours
rules in common.py) on a hand-made week, so every number can be checked.

Period: Mon 16 – Sun 22 Nov 2026, Alpha only (location 1), open 6 AM–10 PM
(16 hours a day). Court 3 has been off since 1 Oct, so only courts 1 and 2
are open:   open hours = 2 courts × 7 days × 16 = 224.
Court 3's 7 × 16 = 112 hours count as "closed".

  booking  court  day       hours   status      counts as
  b1       1      Mon 16    6–9 PM  completed   occupied + attended, peak (Mon 18, 19, 20)
  b2       2      Mon 16    6–7 PM  no-show     occupied, peak (Mon 18)
  b3       1      Sun 22    8–10 AM completed   occupied + attended, peak (Sun 8, 9)
  b4       2      Wed 18    12–1 PM cancelled   nothing (the court was freed)
  b5       1      Sat 21    9–10 AM completed   occupied + attended, peak (Sat 9)
  b6       2      Tue 17    2–3 PM  confirmed   occupied, off-peak

  occupied 8 hours, attended 6.  Peak hours open: weekdays 5 days × 5 h × 2
  courts = 50, weekends 2 × 5 × 2 = 20 -> 70; peak occupied 7. Off-peak:
  154 open, 1 occupied.
"""
from datetime import date, datetime

import pytest

from app import courts
from app.analytics import revenue, utilization
from app.analytics.periods import get_period
from conftest import add_booking, user

WEEK = get_period("custom", date(2026, 11, 26), date(2026, 11, 16), date(2026, 11, 22))
ALPHA = 1
ADMIN, ANA, BEN = 1, 2, 3


@pytest.fixture
def week(db):
    add_booking(db, ANA, 1, "2026-11-16", 18, 21, "completed")
    add_booking(db, BEN, 2, "2026-11-16", 18, 19, "no_show")
    add_booking(db, ANA, 1, "2026-11-22", 8, 10, "completed")
    add_booking(db, BEN, 2, "2026-11-18", 12, 13, "cancelled")
    add_booking(db, ANA, 1, "2026-11-21", 9, 10, "completed")
    add_booking(db, BEN, 2, "2026-11-17", 14, 15, "confirmed")
    return db


def test_summary(week):
    s = utilization.summary(week, WEEK, ALPHA)
    assert (s["open_hours"], s["closed_hours"]) == (224, 112)
    assert (s["occupied_hours"], s["attended_hours"]) == (8, 6)
    assert s["occupancy_rate"] == pytest.approx(8 / 224)
    assert s["attendance_rate"] == pytest.approx(6 / 224)
    assert (s["peak_open_hours"], s["peak_occupied_hours"], s["peak_rate"]) == (70, 7, 0.1)
    assert (s["off_peak_open_hours"], s["off_peak_occupied_hours"]) == (154, 1)


def test_compare_reports_rates_in_percentage_points(week):
    c = utilization.compare(week, WEEK, ALPHA)               # the week before was empty
    assert c["occupancy_rate"]["change_points"] == 3.6      # 0% -> 3.57%
    assert c["occupied_hours"]["change_pct"] is None        # can't compare with 0
    assert "change_pct" not in c["occupancy_rate"]


def test_heatmap_splits_bookings_into_hours_and_puts_sunday_last(week):
    rows = utilization.heatmap(week, WEEK, ALPHA)
    assert [r["day"] for r in rows] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    cell = {(r["weekday"], c["hour"]): c for r in rows for c in r["cells"]}
    assert [cell[(0, h)]["occupied"] for h in (18, 19, 20, 21)] == [2, 1, 1, 0]   # 3-hour booking
    assert (cell[(0, 18)]["open"], cell[(0, 18)]["rate"]) == (2, 1.0)
    assert cell[(6, 8)]["occupied"] == 1 and cell[(5, 8)]["occupied"] == 0       # Sunday, not Saturday
    assert cell[(2, 12)]["occupied"] == 0                                        # cancelled
    assert cell[(0, 18)]["is_peak"] and not cell[(1, 14)]["is_peak"]
    assert sum(c["open"] for r in rows for c in r["cells"]) == 224               # adds up to the total


def test_busiest_and_quietest(week):
    result = utilization.busiest_and_quietest(week, WEEK, ALPHA, count=2)
    assert [(c["day"], c["hour"]) for c in result["busiest"]] == [("Mon", 18), ("Mon", 19)]
    assert all(c["rate"] == 0 for c in result["quietest"])


def test_over_time_by_day(week):
    days = utilization.over_time(week, WEEK, ALPHA, group="day")
    assert len(days) == 7
    assert (days[0]["bucket"], days[0]["open_hours"], days[0]["occupied_hours"]) == ("2026-11-16", 32, 4)


def test_by_court_puts_a_court_with_no_open_hours_last(week):
    rows = utilization.by_court(week, WEEK, ALPHA)
    assert [(r["court_id"], r["open_hours"], r["occupied_hours"]) for r in rows] == [
        (1, 112, 6), (2, 112, 2), (3, 0, 0)]
    assert rows[2]["occupancy_rate"] is None


def test_by_sport(week):
    s = utilization.by_sport(week, WEEK, ALPHA)
    assert (s["tennis"]["open_hours"], s["tennis"]["occupied_hours"]) == (112, 6)   # court 3 adds 0
    assert (s["pickleball"]["open_hours"], s["pickleball"]["occupied_hours"]) == (112, 2)


def test_report_matches_the_single_section_functions(week):
    """report() calculates once; it must give exactly what the separate functions give."""
    r = utilization.report(week, WEEK, ALPHA, group="day")
    assert r["summary"] == utilization.compare(week, WEEK, ALPHA)
    assert r["heatmap"] == utilization.heatmap(week, WEEK, ALPHA)
    assert r["busiest_and_quietest"] == utilization.busiest_and_quietest(week, WEEK, ALPHA)
    assert r["over_time"] == utilization.over_time(week, WEEK, ALPHA, group="day")
    assert r["by_court"] == utilization.by_court(week, WEEK, ALPHA)
    assert r["by_sport"] == utilization.by_sport(week, WEEK, ALPHA)


def test_agrees_with_revenue_hours(week):
    """Cross-file check: occupied hours minus not-yet-played = revenue's hours sold."""
    confirmed_hours = 1                                    # b6
    occupied = utilization.summary(week, WEEK, ALPHA)["occupied_hours"]
    assert occupied - confirmed_hours == revenue.summary(week, WEEK, ALPHA)["hours_sold"]


# --- Closures and new courts --------------------------------------------------------

def test_a_closure_removes_exactly_the_hours_the_court_was_off(db):
    """Court 1 off Wed 18 at 2 PM, back on Thu 19 at 10 AM: Wed 2–10 PM (8 h) + Thu 6–10 AM (4 h)."""
    courts.turn_off_court(db, user(db, ADMIN), 1, "Net broke", datetime(2026, 11, 18, 14))
    courts.turn_on_court(db, user(db, ADMIN), 1, datetime(2026, 11, 19, 10))
    s = utilization.summary(db, WEEK, ALPHA)
    assert (s["open_hours"], s["closed_hours"]) == (224 - 12, 112 + 12)
    days = {d["bucket"]: d["open_hours"] for d in utilization.over_time(db, WEEK, ALPHA)}
    assert (days["2026-11-18"], days["2026-11-19"]) == (32 - 8, 32 - 4)


def test_a_court_added_mid_week_only_counts_from_when_it_opened(db):
    db.execute("""INSERT INTO courts (id, location_id, name, sport, is_indoor, weekday_rate_cents,
                      weekend_rate_cents, created_at)
                  VALUES (5, 1, 'Pickleball 2', 'pickleball', 1, 40000, 55000, '2026-11-19 12:00:00')""")
    db.commit()
    s = utilization.summary(db, WEEK, ALPHA)
    assert s["open_hours"] == 224 + 10 + 3 * 16          # Thu from noon (10 h), then Fri–Sun
    assert s["closed_hours"] == 112                       # not open yet isn't "closed"


def test_occupancy_can_never_pass_100_percent(week):
    for row in utilization.heatmap(week, WEEK):
        for cell in row["cells"]:
            assert cell["occupied"] <= cell["open"]
    for row in utilization.by_court(week, WEEK):
        assert row["occupied_hours"] <= row["open_hours"]

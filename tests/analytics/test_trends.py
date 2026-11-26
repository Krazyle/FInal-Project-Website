"""
Trends (app/analytics/trends.py): rainy vs dry season, indoor vs outdoor.

Period: 26 Oct – 8 Nov 2026 at Alpha: 26–31 Oct are rainy (6 days), 1–8 Nov
dry (8 days). Court 1 is outdoor, court 2 indoor (court 3 is off), open
16 h a day: rainy 6 × 16 = 96 open hours per court, dry 8 × 16 = 128.

  court 1 (outdoor)  27 Oct  2 h  ₱1,000      rainy outdoor: 2 h, ₱1,000
  court 1 (outdoor)   3 Nov  3 h  ₱1,500      dry outdoor:   6 h, ₱3,000
  court 1 (outdoor)   4 Nov  3 h  ₱1,500
  court 2 (indoor)   28 Oct  2 h  ₱800        rainy indoor:  2 h, ₱800
  court 2 (indoor)    5 Nov  1 h  ₱400        dry indoor:    1 h, ₱400

  rain effect, outdoor: (2/96 − 6/128) × 100 = −2.6 points
  rain effect, indoor:  (2/96 − 1/128) × 100 = +1.3 points
"""
from datetime import date

import pytest

from app.analytics import revenue, trends, utilization
from app.analytics.periods import get_period
from conftest import add_booking

PERIOD = get_period("custom", date(2026, 11, 26), date(2026, 10, 26), date(2026, 11, 8))
ANA = 2


@pytest.fixture
def data(db):
    add_booking(db, ANA, 1, "2026-10-27", 18, 20, "completed", total=100000)
    add_booking(db, ANA, 1, "2026-11-03", 18, 21, "completed", total=150000)
    add_booking(db, ANA, 1, "2026-11-04", 18, 21, "completed", total=150000)
    add_booking(db, ANA, 2, "2026-10-28", 18, 20, "completed", total=80000)
    add_booking(db, ANA, 2, "2026-11-05", 18, 19, "completed", total=40000)
    return db


def test_season_by_setting(data):
    result = trends.seasons(data, PERIOD, location_id=1)
    rows = {(r["season"], r["setting"]): (r["open_hours"], r["occupied_hours"], r["revenue_cents"])
            for r in result["rows"]}
    assert rows == {("rainy", "indoor"): (96, 2, 80000), ("rainy", "outdoor"): (96, 2, 100000),
                    ("dry", "indoor"): (128, 1, 40000), ("dry", "outdoor"): (128, 6, 300000)}
    assert result["rain_effect_points"] == {"indoor": 1.3, "outdoor": -2.6}


def test_seasons_add_up_to_utilization_and_revenue(data):
    rows = trends.seasons(data, PERIOD)["rows"]
    u = utilization.summary(data, PERIOD)
    assert sum(r["open_hours"] for r in rows) == u["open_hours"]
    assert sum(r["occupied_hours"] for r in rows) == u["occupied_hours"]
    assert sum(r["revenue_cents"] for r in rows) == revenue.summary(data, PERIOD)["revenue_cents"]


def test_a_period_with_only_one_season(data):
    dry_only = get_period("custom", date(2026, 11, 26), date(2026, 11, 1), date(2026, 11, 8))
    result = trends.seasons(data, dry_only, location_id=1)
    rainy = [r for r in result["rows"] if r["season"] == "rainy"]
    assert all(r["occupancy_rate"] is None for r in rainy)          # not a misleading 0%
    assert result["rain_effect_points"] == {"indoor": None, "outdoor": None}

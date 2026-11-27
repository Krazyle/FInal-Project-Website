"""
Day 5, step 2: the availability grid page, and the additions to
booking.day_availability it needs (hourly prices, closed courts, dates).

"Now" is Thu 26 Nov 2026, 10:00 (conftest.py). The booking window is that day
to Thu 10 Dec (14 days ahead). Alpha's open courts: Tennis 1 (₱500 weekdays /
₱650 weekends) and Pickleball 1 (₱400 / ₱550); Tennis 2 is turned off.
Mon 30 Nov has Alpha Promo ×0.80 at Alpha (it beats Bonifacio Day ×1.25),
so Tennis 1 costs ₱500 × 0.80 = ₱400 that day.
"""
from datetime import date

import pytest

from app import booking, create_app, timeutil
from conftest import NOW, add_booking

THU, FRI, SAT, MON = date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 30)
LAST_DAY = date(2026, 12, 10)


@pytest.fixture
def client(db, db_path, monkeypatch):
    monkeypatch.setattr(timeutil, "now", lambda: NOW)       # the page sees the same "now" as the tests
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    return app.test_client()


def prices(grid):
    return {row["court"]["name"]: row["hour_price_cents"] for row in grid["courts"]}


# --- The service additions -------------------------------------------------------------

@pytest.mark.parametrize("day, expected", [
    (FRI, {"Tennis 1": 50000, "Pickleball 1": 40000}),           # weekday rates
    (SAT, {"Tennis 1": 65000, "Pickleball 1": 55000}),           # weekend rates
    (MON, {"Tennis 1": 40000, "Pickleball 1": 32000}),           # Alpha Promo ×0.80
])
def test_grid_shows_each_courts_price_per_hour_for_that_day(db, day, expected):
    assert prices(booking.day_availability(db, 1, day, NOW)) == expected


def test_grid_price_matches_a_one_hour_quote(db):
    """The grid's price and the checkout's price come from the same pricing code."""
    for row in booking.day_availability(db, 1, MON, NOW)["courts"]:
        assert row["hour_price_cents"] == booking.quote(db, row["court"], MON, 1)["subtotal_cents"]


def test_grid_names_the_closed_courts(db):
    assert booking.day_availability(db, 1, FRI, NOW)["closed_courts"] == ["Tennis 2"]
    assert booking.day_availability(db, 2, FRI, NOW)["closed_courts"] == []


def test_bookable_days_are_today_to_14_days_ahead(db):
    days = booking.bookable_days(NOW)
    assert (len(days), days[0], days[-1]) == (15, THU, LAST_DAY)


@pytest.mark.parametrize("text, expected", [
    (None, (THU, None)),                                   # nothing asked for: today, quietly
    ("", (THU, None)),
    ("2026-11-26", (THU, None)),
    ("2026-11-27", (FRI, None)),
    ("2026-12-10", (LAST_DAY, None)),
    ("2026-11-25", (THU, "Nov 25 has passed, so here's today.")),
    ("2026-12-11", (THU, "Bookings open 14 days ahead (up to Dec 10), so here's today.")),
    ("2026-13-45", (THU, "We didn't recognise that date, so here's today.")),
    ("not-a-date", (THU, "We didn't recognise that date, so here's today.")),
])
def test_choose_day_says_when_it_replaced_the_date(text, expected):
    assert booking.choose_day(text, NOW) == expected


# --- The page ----------------------------------------------------------------------------

def test_page_opens_on_today_with_past_hours_blocked(client):
    html = client.get("/locations/1/availability").get_data(as_text=True)
    assert "Thursday, November 26" in html
    assert html.count('class="slot slot-unavailable"') == 2 * 5      # 6–10 AM, both open courts
    assert html.count('class="slot slot-free"') == 2 * 11            # 11 AM – 9 PM


def test_page_shows_bookings_prices_and_closed_courts(db, client):
    add_booking(db, 2, 1, "2026-11-27", 18, 20)                      # Ana, Tennis 1, 6–8 PM
    html = client.get("/locations/1/availability?date=2026-11-27").get_data(as_text=True)
    assert html.count('class="slot slot-booked"') == 2
    assert "₱500/hr" in html and "₱400/hr" in html
    assert "Temporarily closed: Tennis 2." in html
    assert "Ana" not in html                                          # never whose booking it is


def test_page_mentions_holiday_or_event_prices(client):
    html = client.get("/locations/1/availability?date=2026-11-30").get_data(as_text=True)
    assert "Alpha Promo" in html and "₱400/hr" in html


def test_sport_filter(client):
    html = client.get("/locations/1/availability?date=2026-11-27&sport=pickleball").get_data(as_text=True)
    assert "Pickleball 1" in html and "Tennis 1" not in html
    unknown = client.get("/locations/1/availability?sport=badminton").get_data(as_text=True)
    assert "Tennis 1" in unknown and "Pickleball 1" in unknown        # ignored: all courts


def test_date_picker_lists_the_15_bookable_days(client):
    html = client.get("/locations/1/availability").get_data(as_text=True)
    picker = html.split('class="day-picker"')[1].split("</nav>")[0]
    assert picker.count("date=2026-") == 15
    assert "date=2026-12-11" not in html


def test_an_old_link_shows_today_with_a_notice(client):
    html = client.get("/locations/1/availability?date=2026-11-25").get_data(as_text=True)
    assert "Nov 25 has passed, so here&#39;s today." in html       # Jinja escapes the apostrophe
    assert "Thursday, November 26" in html


def test_no_notice_on_a_normal_visit(client):
    for url in ("/locations/1/availability", "/locations/1/availability?date=2026-11-27"):
        assert 'class="alert alert-info" role="status"' not in client.get(url).get_data(as_text=True)


def test_unknown_location_is_a_404(client):
    assert client.get("/locations/99/availability").status_code == 404


def test_location_page_links_to_the_grid(client):
    assert 'href="/locations/1/availability"' in client.get("/locations/1").get_data(as_text=True)

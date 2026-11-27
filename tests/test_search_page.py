"""
Day 5, step 3: the search page (find a free court at any location).

The search itself (booking.find_free_courts) is tested in test_booking_rules.py;
these tests check the page shows its results and errors correctly.
"Now" is Thu 26 Nov 2026, 10:00. Open courts: Alpha Tennis 1 (₱500 weekdays),
Alpha Pickleball 1 (₱400), Bravo Pickleball 1 (₱450). Alpha Tennis 2 is off.
Mon 30 Nov: Alpha Promo ×0.80 at Alpha, Bonifacio Day ×1.25 at Bravo.
"""
import pytest

from app import create_app, timeutil, venues
from conftest import NOW, add_booking


@pytest.fixture
def client(db, db_path, monkeypatch):
    monkeypatch.setattr(timeutil, "now", lambda: NOW)
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    return app.test_client()


def page(client, query=""):
    return client.get("/search" + query).get_data(as_text=True)


# --- The start times offered --------------------------------------------------------------

def test_start_hours_cover_every_locations_opening_hours(db):
    assert venues.search_start_hours(db) == list(range(6, 22))          # 6 AM to 9 PM starts
    db.execute("UPDATE locations SET open_hour = 7, close_hour = 23 WHERE id = 2")
    assert venues.search_start_hours(db) == list(range(6, 23))


# --- The page ---------------------------------------------------------------------------------

def test_first_visit_shows_only_the_form(client):
    html = page(client)
    assert "Choose a time" in html and 'id="results-heading"' not in html
    assert html.count('<option value="2026-') == 15                      # the bookable days
    assert '<option value="21"' in html and '<option value="22"' not in html


def test_results_are_grouped_by_location_with_the_whole_bookings_price(db, client):
    add_booking(db, 3, 1, "2026-11-27", 19, 20)                         # Tennis 1 taken at 7 PM
    html = page(client, "?date=2026-11-27&start=18&hours=2")
    assert "2 courts free at 2 locations" in html
    assert "Fri, Nov 27, 6 PM to 8 PM" in html
    assert "₱800" in html and "₱900" in html                            # ₱400 × 2, ₱450 × 2
    assert "Tennis 1" not in html
    assert 'href="/locations/1/availability?date=2026-11-27"' in html


def test_holiday_and_event_prices_are_shown_and_explained(client):
    html = page(client, "?date=2026-11-30&start=18&hours=1&sport=tennis")
    assert "1 court free at 1 location" in html
    assert "Alpha Promo" in html and "₱400" in html                     # ₱500 × 0.80


def test_sport_filter_and_the_form_remembers_the_choices(client):
    html = page(client, "?date=2026-11-27&start=18&hours=2&sport=tennis")
    assert "1 court free at 1 location" in html
    assert '<option value="tennis" selected>' in html
    assert '<option value="18" selected>' in html and '<option value="2" selected>' in html


def test_nothing_free(client):
    html = page(client, "?date=2026-11-27&start=21&hours=2")            # would end at 11 PM
    assert "No courts are free then" in html


@pytest.mark.parametrize("query, message", [
    ("?date=2026-11-27&hours=1", "Please choose a start time."),
    ("?date=2026-11-27&start=abc&hours=1", "Please choose a start time."),
    ("?date=2026-11-26&start=9&hours=1", "That time has already started or passed."),
    ("?date=2026-12-11&start=9&hours=1", "You can book up to 14 days ahead."),
    ("?date=2026-11-27&start=9&hours=4", "Bookings can be 1 to 3 hours long."),
    ("?date=nonsense&start=9&hours=1", "Please choose a date."),
])
def test_bad_searches_explain_what_is_wrong(client, query, message):
    html = page(client, query)
    assert 'class="alert alert-error"' in html and message in html
    assert 'id="results-heading"' not in html


def test_search_is_linked_from_the_home_page_and_menu(client):
    assert page(client, "").count('href="/search"') == 1                # the menu
    assert client.get("/").get_data(as_text=True).count('href="/search"') == 2   # menu + button

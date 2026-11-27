"""
Day 5, step 1: locations as customers see them (app/locations.py), the
home page and the location page.

conftest.py data: Alpha has Tennis 1 (outdoor, ₱500/₱650), Pickleball 1
(indoor, ₱400/₱550) and Tennis 2, which is OFF, so customers see 1 tennis
and 1 pickleball court there, from ₱400. Bravo has one Pickleball 1 (₱450).
"""
from datetime import date

import pytest

from app import booking, courts, create_app, locations
from conftest import NOW, user

ADMIN = 1
FRI = date(2026, 11, 27)


@pytest.fixture
def client(db, db_path):
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    return app.test_client()


def ids(rows):
    return [r["id"] for r in rows]


# --- The service ---------------------------------------------------------------------

def test_list_locations_counts_only_courts_customers_can_book(db):
    rows = [dict(r) for r in locations.list_locations(db)]
    assert [(r["name"], r["tennis_courts"], r["pickleball_courts"], r["from_rate_cents"])
            for r in rows] == [("Alpha", 1, 1, 40000), ("Bravo", 0, 1, 45000)]


def test_location_details_hide_turned_off_courts(db):
    details = locations.location_details(db, 1)
    assert details["location"]["name"] == "Alpha"
    assert [c["name"] for c in details["courts"]] == ["Tennis 1", "Pickleball 1"]   # not Tennis 2


def test_a_location_with_every_court_off_disappears_everywhere(db):
    courts.turn_off_court(db, user(db, ADMIN), 4, "Flooded", NOW)    # Bravo's only court
    assert [r["name"] for r in locations.list_locations(db)] == ["Alpha"]
    assert locations.location_details(db, 2) is None


def test_closed_or_unknown_locations_are_not_shown(db):
    db.execute("UPDATE locations SET is_active = 0 WHERE id = 2")
    assert locations.location_details(db, 2) is None
    assert locations.location_details(db, 99) is None


def test_location_page_grid_and_search_list_the_same_courts(db):
    """The rule "which courts can be booked" must agree in all three places."""
    page = ids(locations.location_details(db, 1)["courts"])
    grid = [row["court"]["id"] for row in booking.day_availability(db, 1, FRI, NOW)["courts"]]
    found = booking.find_free_courts(db, FRI, 18, 1, NOW)     # nothing is booked, so all are free
    search = [c["court"]["id"] for loc in found if loc["location_id"] == 1 for c in loc["courts"]]
    assert page == grid == search == [1, 2]


# --- The pages -------------------------------------------------------------------------

def test_home_page_links_to_each_location(client):
    html = client.get("/").get_data(as_text=True)
    assert 'href="/locations/1"' in html and 'href="/locations/2"' in html
    assert "From <strong>₱400</strong>/hour" in html


def test_location_page_shows_courts_and_prices_without_logging_in(client):
    response = client.get("/locations/1")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Tennis 1" in html and "Pickleball 1" in html and "Tennis 2" not in html
    assert "₱500/hour" in html and "₱650/hour" in html and "₱550/hour" in html
    assert "Outdoor" in html and "Indoor" in html
    assert "Open 6 AM to 10 PM" in html


def test_a_location_with_no_tennis_shows_no_tennis_section(client):
    html = client.get("/locations/2").get_data(as_text=True)
    assert "Pickleball courts" in html and "Tennis courts" not in html


def test_unknown_location_is_a_404(client):
    assert client.get("/locations/99").status_code == 404

"""
Day 5, step 1: locations as customers see them (app/venues.py), the home
page and the location page.

conftest.py data: Alpha has Tennis 1 (outdoor, ₱500/₱650), Pickleball 1
(indoor, ₱400/₱550) and Tennis 2, which is OFF. Customers see all three,
with Tennis 2 marked "temporarily closed": 2 tennis + 1 pickleball, 2 open,
from ₱400. Bravo has one Pickleball 1 (₱450), open.
"""
from datetime import date

import pytest

from app import booking, courts, create_app, venues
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

def test_list_locations_counts_closed_courts_but_prices_only_open_ones(db):
    rows = [dict(r) for r in venues.list_locations(db)]
    assert [(r["name"], r["tennis_courts"], r["pickleball_courts"], r["open_courts"],
             r["from_rate_cents"]) for r in rows] == [("Alpha", 2, 1, 2, 40000),
                                                     ("Bravo", 0, 1, 1, 45000)]


def test_location_details_list_closed_courts_too(db):
    details = venues.location_details(db, 1)
    assert details["location"]["name"] == "Alpha"
    assert [(c["name"], c["is_active"]) for c in details["courts"]] == \
        [("Tennis 1", 1), ("Tennis 2", 0), ("Pickleball 1", 1)]


def test_only_open_courts_can_be_booked(db):
    assert ids(venues.bookable_courts(db, 1)) == [1, 2]                 # not Tennis 2 (id 3)


def test_a_location_with_every_court_off_is_shown_as_closed(db):
    courts.turn_off_court(db, user(db, ADMIN), 4, "Flooded", NOW)    # Bravo's only court
    bravo = dict(venues.list_locations(db)[1])
    assert (bravo["name"], bravo["open_courts"], bravo["from_rate_cents"]) == ("Bravo", 0, None)
    assert venues.location_details(db, 2)["courts"][0]["is_active"] == 0
    assert venues.bookable_courts(db, 2) == []


def test_closed_or_unknown_locations_are_not_shown(db):
    db.execute("UPDATE locations SET is_active = 0 WHERE id = 2")
    assert [r["name"] for r in venues.list_locations(db)] == ["Alpha"]
    assert venues.location_details(db, 2) is None
    assert venues.location_details(db, 99) is None


def test_location_page_grid_and_search_agree_on_which_courts_can_be_booked(db):
    """The rule "which courts can be booked" must agree in all three places."""
    page = [c["id"] for c in venues.location_details(db, 1)["courts"] if c["is_active"]]
    grid = [row["court"]["id"] for row in booking.day_availability(db, 1, FRI, NOW)["courts"]]
    found = booking.find_free_courts(db, FRI, 18, 1, NOW)     # nothing is booked, so all are free
    search = [c["court"]["id"] for loc in found if loc["location_id"] == 1 for c in loc["courts"]]
    assert page == grid == search == [1, 2]


# --- The pages -------------------------------------------------------------------------

def test_home_page_links_to_each_location_and_mentions_closed_courts(client):
    html = client.get("/").get_data(as_text=True)
    assert 'href="/locations/1"' in html and 'href="/locations/2"' in html
    assert "From <strong>₱400</strong>/hour" in html
    assert "1 court temporarily closed" in html                       # Alpha's Tennis 2


def test_home_page_marks_a_fully_closed_location(db, client):
    courts.turn_off_court(db, user(db, ADMIN), 4, "Flooded", NOW)
    html = client.get("/").get_data(as_text=True)
    assert html.count("Temporarily closed") == 1 and "₱450" not in html


def test_location_page_shows_courts_and_prices_without_logging_in(client):
    response = client.get("/locations/1")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Tennis 1" in html and "Pickleball 1" in html
    assert "₱500/hour" in html and "₱650/hour" in html and "₱550/hour" in html
    assert "Outdoor" in html and "Indoor" in html
    assert "Open 6 AM to 10 PM" in html


def test_location_page_marks_the_closed_court_without_the_staff_reason(client):
    html = client.get("/locations/1").get_data(as_text=True)
    assert 'card is-closed' in html and html.count("Temporarily closed") == 1
    assert "Resurfacing" not in html                  # conftest's reason for turning it off


def test_a_location_with_no_tennis_shows_no_tennis_section(client):
    html = client.get("/locations/2").get_data(as_text=True)
    assert "Pickleball courts" in html and "Tennis courts" not in html


def test_unknown_location_is_a_404(client):
    assert client.get("/locations/99").status_code == 404


def test_every_location_photo_has_phone_and_desktop_webp_files(client):
    from pathlib import Path
    img_dir = Path(__file__).resolve().parent.parent / "app" / "static" / "img"
    slugs = {venues.DEFAULT_PHOTO["slug"]} | {p["slug"] for p in venues.LOCATION_PHOTOS.values()}
    for slug in slugs:
        assert (img_dir / f"{slug}-sm.webp").is_file()
        assert (img_dir / f"{slug}-lg.webp").is_file()
    # Unknown fixture names fall back to hero cleanly.
    assert venues.photo_for("Alpha")["slug"] == "hero"
    assert "/static/img/hero-sm.webp" in client.get("/").get_data(as_text=True)

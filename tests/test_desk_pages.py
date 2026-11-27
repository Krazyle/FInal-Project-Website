"""
Day 6 step 1: the front desk pages (desk.py).

conftest.py: "now" is Thu 26 Nov 2026, 10:00. Front desk (6) and manager Mia (7)
work at Alpha (Tennis 1 = court 1, ₱500/hour; Pickleball 1 = court 2, ₱400);
Max (8) manages Bravo (court 4). Ana (2) is ana@t.example. Admin is 1.
Refunds on a ₱500 booking: Fri 2 PM is 28 hours away, so 100% either way;
"for the customer" on Thu 4 PM (6 hours away) would be 50%.
"""
import re

import pytest

from app import create_app, timeutil
from conftest import NOW, add_booking, add_credit, count, user

ADMIN, ANA, BEN, WALK_IN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 5, 6, 7, 8
THU, FRI = "2026-11-26", "2026-11-27"


@pytest.fixture
def app(db, db_path, monkeypatch):
    monkeypatch.setattr(timeutil, "now", lambda: NOW)
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    return app


def client_for(app, user_id=None):
    client = app.test_client()
    if user_id:
        with client.session_transaction() as session:
            session["user_id"] = user_id
    return client


def html(response):
    """The page's HTML with runs of spaces and line breaks as one space, as a reader sees it."""
    return re.sub(r"\s+", " ", response.get_data(as_text=True))


def post(client, url, data, token_from="/desk/"):
    """Open a desk page for the CSRF token, then post the form."""
    token = re.search(r'name="csrf_token" value="([^"]+)"', html(client.get(token_from))).group(1)
    return client.post(url, data={**data, "csrf_token": token})


def newest_booking(db):
    return db.execute("SELECT * FROM bookings ORDER BY id DESC LIMIT 1").fetchone()


DESK_PAGES = ["/desk/", "/desk/find", "/desk/walk-in", "/desk/walk-in/new?court=1&start=15"]


# --- Who can open the desk pages ---------------------------------------------------------------

@pytest.mark.parametrize("page", DESK_PAGES)
@pytest.mark.parametrize("user_id, status", [(DESK, 200), (MGR_ALPHA, 200), (ANA, 403), (ADMIN, 403)])
def test_front_desk_and_managers_only(app, page, user_id, status):
    assert client_for(app, user_id).get(page).status_code == status


def test_visitors_are_asked_to_log_in(app):
    assert client_for(app).get("/desk/").headers["Location"].startswith("/login")


def test_managers_get_a_front_desk_link(app):
    assert 'href="/desk/"' in html(client_for(app, MGR_ALPHA).get("/dashboard/"))
    assert 'href="/desk/"' not in html(client_for(app, ANA).get("/"))


# --- Today's list and check-in ---------------------------------------------------------------

def test_todays_list_is_for_your_own_location(db, app):
    add_booking(db, ANA, 1, THU, 10, 11)
    add_booking(db, BEN, 4, THU, 10, 11)                            # Bravo
    page = html(client_for(app, DESK).get("/desk/"))
    assert "Front desk · Alpha" in page and "Ana" in page and "Ben" not in page
    assert "1 booking today · 0 checked in · 1 still to arrive" in page
    assert "Check-in opens 30 minutes before" in page
    assert "Ben" in html(client_for(app, MGR_BRAVO).get("/desk/"))


def test_check_in_and_undo(db, app):
    b = add_booking(db, ANA, 1, THU, 10, 11)
    client = client_for(app, DESK)
    assert ">Check in</button>" in html(client.get("/desk/"))
    response = post(client, f"/desk/bookings/{b}/check-in", {})
    assert response.headers["Location"] == f"/desk/#booking-{b}"
    page = html(client.get("/desk/"))
    assert "Checked in." in page and "Undo check-in" in page and "1 checked in" in page
    post(client, f"/desk/bookings/{b}/undo-check-in", {})
    assert db.execute("SELECT checked_in_at FROM bookings WHERE id = ?", (b,)).fetchone()[0] is None


def test_checking_in_too_early_explains_why(db, app):
    b = add_booking(db, ANA, 1, THU, 15, 16)
    client = client_for(app, DESK)
    post(client, f"/desk/bookings/{b}/check-in", {})
    assert "Check-in opens at 2:30 PM." in html(client.get("/desk/"))


def test_another_locations_booking_cannot_be_checked_in(db, app):
    b = add_booking(db, ANA, 4, THU, 10, 11)                        # Bravo
    client = client_for(app, DESK)
    post(client, f"/desk/bookings/{b}/check-in", {})
    assert "your own location" in html(client.get("/desk/"))
    assert db.execute("SELECT checked_in_at FROM bookings WHERE id = ?", (b,)).fetchone()[0] is None


# --- Walk-ins ------------------------------------------------------------------------------

def test_the_walk_in_grid_links_the_hour_under_way(app):
    page = html(client_for(app, DESK).get("/desk/walk-in"))
    assert 'href="/desk/walk-in/new?court=1&amp;start=10"' in page          # 10-11 started at 10:00
    assert "start=9" not in page                                             # 9-10 is over
    assert "Temporarily closed: Tennis 2." in page


def test_the_walk_in_form_shows_the_cash_to_collect(app):
    page = html(client_for(app, DESK).get("/desk/walk-in/new?court=1&start=15"))
    assert "Cash to collect" in page and "Book and collect ₱500 cash" in page
    assert 'name="expected_total_cents" value="50000"' in page
    assert 'method="post"' in page                     # customers' details never go in the address


def test_booking_a_walk_in_without_an_account(db, app):
    form = {"court": "1", "start": "15", "hours": "2", "has_account": "no", "walk_in_name": "Juan",
            "walk_in_phone": "0917 555 0001", "expected_total_cents": "100000", "action": "book"}
    response = post(client_for(app, DESK), "/desk/walk-in/new", form)
    b = newest_booking(db)
    assert response.headers["Location"] == f"/desk/#booking-{b['id']}"
    assert (b["user_id"], b["walk_in_name"], b["start_hour"], b["end_hour"], b["total_cents"]) == \
        (WALK_IN, "Juan", 15, 17, 100000)


def test_the_cash_message_is_shown_after_booking(db, app):
    client = client_for(app, DESK)
    form = {"court": "1", "start": "15", "has_account": "no", "walk_in_name": "Juan",
            "expected_total_cents": "50000", "action": "book"}
    post(client, "/desk/walk-in/new", form)
    assert "Collect ₱500 in cash." in html(client.get("/desk/"))


def test_a_walk_in_needs_a_name(db, app):
    form = {"court": "1", "start": "15", "has_account": "no", "walk_in_name": " ",
            "expected_total_cents": "50000", "action": "book"}
    response = post(client_for(app, DESK), "/desk/walk-in/new", form)
    assert response.status_code == 422 and "Enter the walk-in customer&#39;s name." in html(response)
    assert count(db, "bookings") == 0


def test_a_walk_in_with_an_account_uses_their_credit(db, app):
    add_credit(db, ANA, 30000)
    client = client_for(app, DESK)
    form = {"court": "1", "start": "15", "has_account": "yes", "account": "ana@t.example"}
    page = html(post(client, "/desk/walk-in/new", {**form, "action": "update"}))
    assert "Booking for <strong>Ana</strong>" in page
    assert "Book and collect ₱200 cash" in page                  # ₱500 − ₱300 credit
    assert 'name="expected_total_cents" value="50000"' in page    # the total, not the cash
    post(client, "/desk/walk-in/new", {**form, "expected_total_cents": "50000", "action": "book"})
    assert newest_booking(db)["user_id"] == ANA
    assert "Collect ₱200 in cash." in html(client.get("/desk/"))


def test_an_unknown_account_is_explained(db, app):
    form = {"court": "1", "start": "15", "has_account": "yes", "account": "nobody@t.example"}
    page = html(post(client_for(app, DESK), "/desk/walk-in/new", {**form, "action": "update"}))
    assert "No customer account has that email or mobile number." in page
    response = post(client_for(app, DESK), "/desk/walk-in/new",
                    {**form, "expected_total_cents": "50000", "action": "book"})
    assert response.status_code == 422 and count(db, "bookings") == 0


def test_a_changed_price_is_refused(db, app):
    form = {"court": "1", "start": "15", "has_account": "no", "walk_in_name": "Juan",
            "expected_total_cents": "40000", "action": "book"}             # page showed ₱400
    response = post(client_for(app, DESK), "/desk/walk-in/new", form)
    assert response.status_code == 422 and "The price changed" in html(response)
    assert count(db, "bookings") == 0


def test_walk_ins_only_on_your_own_locations_courts(db, app):
    form = {"court": "4", "start": "15", "has_account": "no", "walk_in_name": "Juan",
            "expected_total_cents": "45000", "action": "book"}             # Bravo's court
    response = post(client_for(app, DESK), "/desk/walk-in/new", form)
    assert response.status_code == 422 and count(db, "bookings") == 0


# --- Finding a booking ----------------------------------------------------------------------

def test_finding_a_booking(db, app):
    b = add_booking(db, ANA, 1, FRI, 14, 15)
    client = client_for(app, DESK)
    assert "match" not in html(client.get("/desk/find"))                 # just the box
    page = html(post(client, "/desk/find", {"q": "ana"}))
    assert "1 match" in page and f'id="booking-{b}"' in page and "Friday, November 27" in page
    assert "Type a booking number" in html(post(client, "/desk/find", {"q": ""}))
    assert "No upcoming bookings here match" in html(post(client, "/desk/find", {"q": "zed"}))


# --- Cancelling -----------------------------------------------------------------------------

def test_the_cancel_page_shows_each_reasons_refund(db, app):
    b = add_booking(db, ANA, 1, THU, 16, 17)                          # 6 hours away
    page = html(client_for(app, DESK).get(f"/desk/bookings/{b}/cancel"))
    assert "Refund ₱250 (50%)" in page and "Refund ₱500 (100%)" in page
    assert 'name="expected_staff_for_customer" value="25000"' in page
    assert 'name="expected_business" value="50000"' in page


def test_cancelling_for_a_business_reason(db, app):
    b = add_booking(db, ANA, 1, THU, 16, 17)
    client = client_for(app, DESK)
    form = {"source": "business", "reason": "Court flooded", "expected_business": "50000"}
    response = post(client, f"/desk/bookings/{b}/cancel", form)
    assert response.headers["Location"] == "/desk/"
    row = db.execute("SELECT * FROM bookings WHERE id = ?", (b,)).fetchone()
    assert (row["status"], row["cancel_source"], row["cancel_reason"], row["cancelled_by"]) == \
        ("cancelled", "business", "Court flooded", DESK)
    assert "₱500 was added to the customer&#39;s credit." in html(client.get("/desk/"))


def test_a_walk_in_is_refunded_in_cash(db, app):
    client = client_for(app, DESK)
    post(client, "/desk/walk-in/new", {"court": "1", "start": "15", "has_account": "no",
                                       "walk_in_name": "Juan", "expected_total_cents": "50000",
                                       "action": "book"})
    b = newest_booking(db)["id"]
    post(client, f"/desk/bookings/{b}/cancel",
         {"source": "business", "reason": "Booked by mistake", "expected_business": "50000"})
    assert "Hand back ₱500 in cash." in html(client.get("/desk/"))


@pytest.mark.parametrize("form, message", [
    ({"source": "business", "expected_business": "50000"}, "Please give a reason"),
    ({"reason": "x"}, "Choose whether you"),
    ({"source": "staff_for_customer", "reason": "x", "expected_staff_for_customer": "50000"},
     "The refund changed"),                                       # page showed 100%, now 50%
])
def test_cancelling_problems_are_explained(db, app, form, message):
    b = add_booking(db, ANA, 1, THU, 16, 17)
    response = post(client_for(app, DESK), f"/desk/bookings/{b}/cancel", form)
    assert response.status_code == 422 and message in html(response).replace("&#39;", "'")
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (b,)).fetchone()[0] == "confirmed"


def test_another_locations_booking_is_not_found(db, app):
    b = add_booking(db, ANA, 4, FRI, 14, 15)                         # Bravo
    assert client_for(app, DESK).get(f"/desk/bookings/{b}/cancel").status_code == 404
    response = post(client_for(app, DESK), f"/desk/bookings/{b}/cancel",
                    {"source": "business", "reason": "x", "expected_business": "50000"})
    assert response.status_code == 404


def test_a_finished_booking_says_so_once(db, app):
    """8-9 AM is over, so the page request has already marked it a no-show."""
    b = add_booking(db, ANA, 1, THU, 8, 9)
    page = html(client_for(app, DESK).get(f"/desk/bookings/{b}/cancel"))
    assert page.count("already no-show") == 1 and 'name="source"' not in page

"""
Day 5, step 5: "My bookings" and cancelling from the website.

"Now" is Thu 26 Nov 2026, 10:00. Every test booking costs ₱500 (conftest add_booking).
Ana's bookings in `ana_bookings`:
  in progress   Thu 26 Nov 9–11 AM     started, so it can't be cancelled
  today         Thu 26 Nov 6–7 PM      8 hours away  -> 50% back  = ₱250
  saturday      Sat 28 Nov 6–8 PM      56 hours away -> 100% back = ₱500
  played        Fri 20 Nov             completed
  cancelled     Fri 27 Nov             cancelled earlier
Ben has one booking too, which Ana must never see.
"""
import re
from datetime import datetime

import pytest

from app import cancellations, create_app, credits, customer_bookings, timeutil
from app.errors import BookingError
from conftest import NOW, add_booking, count, user

ANA, BEN, DESK = 2, 3, 6


@pytest.fixture
def ana_bookings(db):
    return {
        "in_progress": add_booking(db, ANA, 1, "2026-11-26", 9, 11),
        "today": add_booking(db, ANA, 1, "2026-11-26", 18, 19),
        "saturday": add_booking(db, ANA, 2, "2026-11-28", 18, 20),
        "played": add_booking(db, ANA, 1, "2026-11-20", 8, 9, status="completed"),
        "cancelled": add_booking(db, ANA, 1, "2026-11-27", 8, 9, status="cancelled"),
        "bens": add_booking(db, BEN, 4, "2026-11-28", 8, 9),
    }


@pytest.fixture
def clock(monkeypatch):
    """The time pages see; a test can move it forward with clock["now"] = ..."""
    clock = {"now": NOW}
    monkeypatch.setattr(timeutil, "now", lambda: clock["now"])
    return clock


@pytest.fixture
def app(db, db_path, clock):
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
    return response.get_data(as_text=True)


def token_from(page):
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


# --- The service ----------------------------------------------------------------------------

def test_upcoming_soonest_first_with_what_cancelling_would_give(db, ana_bookings):
    lists = customer_bookings.my_bookings(db, user(db, ANA), NOW)
    upcoming = [(i["booking"]["id"], i["cancel_offer"] and i["cancel_offer"]["refund_cents"])
                for i in lists["upcoming"]]
    b = ana_bookings
    assert upcoming == [(b["in_progress"], None), (b["today"], 25000), (b["saturday"], 50000)]


def test_past_newest_first_and_never_someone_elses(db, ana_bookings):
    lists = customer_bookings.my_bookings(db, user(db, ANA), NOW)
    assert [r["id"] for r in lists["past"]] == [ana_bookings["cancelled"], ana_bookings["played"]]
    assert lists["past_count"] == 2


def test_a_finished_game_not_yet_closed_counts_as_past(db):
    """Finished bookings are marked completed/no-show within a minute (the request
    hook in app/__init__.py); until then the list must still treat them as past."""
    yesterday = add_booking(db, ANA, 1, "2026-11-25", 8, 9)        # still "confirmed"
    lists = customer_bookings.my_bookings(db, user(db, ANA), NOW)
    assert lists["upcoming"] == [] and [r["id"] for r in lists["past"]] == [yesterday]


def test_only_the_most_recent_past_bookings_are_listed(db):
    for day in range(1, 26):                                       # 25 games in November
        add_booking(db, ANA, 1, f"2026-11-{day:02d}", 8, 9, status="completed")
    lists = customer_bookings.my_bookings(db, user(db, ANA), NOW)
    assert (len(lists["past"]), lists["past_count"]) == (customer_bookings.PAST_SHOWN, 25)
    assert lists["past"][0]["booking_date"] == "2026-11-25"


def test_a_changed_refund_is_refused_not_given(db, ana_bookings):
    later = datetime(2026, 11, 26, 18, 30)                         # "today" has started
    with pytest.raises(BookingError, match="already started"):
        cancellations.cancel_booking(db, ana_bookings["today"], user(db, ANA), later,
                                     expected_refund_cents=25000)
    starts_tomorrow = add_booking(db, ANA, 2, "2026-11-27", 10, 11)  # exactly 24 h away: 100%
    with pytest.raises(BookingError, match=r"now ₱250 \(50%\) instead of ₱500"):
        cancellations.cancel_booking(db, starts_tomorrow, user(db, ANA), datetime(2026, 11, 26, 10, 1),
                                     expected_refund_cents=50000)
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (starts_tomorrow,)).fetchone()[0] \
        == "confirmed"


# --- Who can see the pages ------------------------------------------------------------------

def test_visitors_log_in_and_staff_are_turned_away(app):
    assert client_for(app).get("/my-bookings").headers["Location"].startswith("/login")
    assert client_for(app, DESK).get("/my-bookings").status_code == 403


def test_menu_shows_my_bookings_to_customers(app):
    assert 'href="/my-bookings"' in html(client_for(app, ANA).get("/"))
    assert 'href="/my-bookings"' not in html(client_for(app).get("/"))


# --- My bookings page -------------------------------------------------------------------------

def test_my_bookings_page(app, ana_bookings):
    page = html(client_for(app, ANA).get("/my-bookings"))
    assert "Cancel now for ₱500 back as credit (100%)" in page
    assert "Cancel now for ₱250 back as credit (50%)" in page
    assert "Under way: it can no longer be cancelled." in page
    assert "Saturday, November 28, 6 PM to 8 PM" in page
    assert page.count('class="badge status-') == 2                  # played + cancelled
    assert f'/bookings/{ana_bookings["bens"]}"' not in page


# --- Cancelling ----------------------------------------------------------------------------------

def test_cancelling_shows_the_refund_then_gives_it(db, app, ana_bookings):
    client = client_for(app, ANA)
    url = f"/bookings/{ana_bookings['saturday']}/cancel"
    page = html(client.get(url))
    assert "You'll get <strong>₱500</strong> back as credit" in page
    assert 'name="expected_refund_cents" value="50000"' in page
    response = client.post(url, data={"csrf_token": token_from(page), "expected_refund_cents": "50000",
                                      "reason": "Rain forecast"})
    assert response.headers["Location"] == f"/bookings/{ana_bookings['saturday']}"
    assert credits.balance(db, ANA) == 50000
    after = html(client.get(response.headers["Location"]))
    assert "₱500 was added to your credit" in after and "Refunded as credit (100%)" in after
    assert "Cancel booking" not in after


def test_a_refund_that_changed_before_confirming_is_shown_again(db, app, clock):
    starts_tomorrow = add_booking(db, ANA, 2, "2026-11-27", 10, 11)
    client = client_for(app, ANA)
    page = html(client.get(f"/bookings/{starts_tomorrow}/cancel"))           # ₱500 (100%)
    clock["now"] = datetime(2026, 11, 26, 10, 5)                             # now under 24 h
    response = client.post(f"/bookings/{starts_tomorrow}/cancel",
                           data={"csrf_token": token_from(page), "expected_refund_cents": "50000"})
    assert response.status_code == 422
    assert "it&#39;s now ₱250 (50%) instead of ₱500" in html(response)
    assert 'name="expected_refund_cents" value="25000"' in html(response)   # confirm the new one
    assert credits.balance(db, ANA) == 0


def test_a_booking_under_way_cannot_be_cancelled(app, ana_bookings):
    client = client_for(app, ANA)
    url = f"/bookings/{ana_bookings['in_progress']}/cancel"
    page = html(client.get(url))
    assert "can't be cancelled any more" in page and "Yes, cancel it" not in page
    response = client.post(url, data={"csrf_token": token_from(page)})
    assert response.status_code == 422 and "already started" in html(response)


def test_nobody_can_cancel_someone_elses_booking(db, app, ana_bookings):
    client = client_for(app, BEN)
    page = html(client.get("/my-bookings"))
    url = f"/bookings/{ana_bookings['saturday']}/cancel"
    assert client.get(url).status_code == 404
    assert client.post(url, data={"csrf_token": token_from(page)}).status_code == 404
    assert count(db, "credit_transactions") == 0

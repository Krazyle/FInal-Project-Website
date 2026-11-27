"""
Day 5, step 4: checkout and the booking confirmation page.

conftest.py: "now" is Thu 26 Nov 2026, 10:00. Ana (2) is verified and has
GCash •••• 4567 (method 1, default). Ben (3) is verified with no saved method.
Cara (4) isn't verified. User 6 is front desk staff.
The booking used throughout: Alpha Tennis 1 (court 1, ₱500/hour on weekdays),
Fri 27 Nov, 6–8 PM, so 2 × ₱500 = ₱1,000.
"""
import re
from datetime import date

import pytest

from app import booking, courts, create_app, customer_bookings, timeutil
from app.errors import PaymentMethodError
from conftest import NOW, add_booking, add_coupon, add_credit, count, user

ANA, BEN, CARA, DESK, ADMIN = 2, 3, 4, 6, 1
FRI = date(2026, 11, 27)
FRI_6PM_2H = "/book?court=1&date=2026-11-27&start=18&hours=2"
FORM = {"court": "1", "date": "2026-11-27", "start": "18", "hours": "2",
        "expected_total_cents": "100000"}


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
    return response.get_data(as_text=True)


def book(client, **changes):
    """Open checkout (for the CSRF token), then press "Book" with FORM + changes."""
    page = html(client.get(FRI_6PM_2H))
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    return client.post("/book", data={**FORM, "csrf_token": token, **changes})


def newest_booking(db):
    return db.execute("SELECT * FROM bookings ORDER BY id DESC LIMIT 1").fetchone()


# --- Who can use checkout ----------------------------------------------------------------

def test_visitors_log_in_first_and_come_back(app):
    response = client_for(app).get(FRI_6PM_2H)
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login?next=/book")


def test_unverified_customers_verify_first(app):
    response = client_for(app, CARA).get(FRI_6PM_2H)
    assert response.headers["Location"].startswith("/verify?next=/book")


def test_staff_cannot_use_customer_checkout(app):
    assert client_for(app, DESK).get(FRI_6PM_2H).status_code == 403


def test_signing_up_keeps_the_way_back_to_checkout(app):
    client = client_for(app)
    signup_url = "/signup?next=" + FRI_6PM_2H.replace("&", "%26").replace("?", "%3F")
    token = re.search(r'name="csrf_token" value="([^"]+)"', html(client.get(signup_url))).group(1)
    response = client.post(signup_url, data={"full_name": "Dan", "email": "dan@t.example",
                                             "password": "pw", "csrf_token": token})
    assert "next=/book" in response.headers["Location"]


# --- What checkout shows ------------------------------------------------------------------

def test_checkout_shows_the_booking_and_price(app):
    page = html(client_for(app, ANA).get(FRI_6PM_2H))
    assert "Alpha · Tennis 1" in page and "Friday, November 27" in page
    assert "6 PM to 8 PM" in page and "₱500 × 2 hours" in page
    assert "Book and pay ₱1,000" in page
    assert "GCash •••• 4567" in page and 'name="expected_total_cents" value="100000"' in page


def test_length_and_coupon_update_the_price_by_themselves(app):
    page = html(client_for(app, ANA).get(FRI_6PM_2H))
    assert 'action="/book#price" data-auto-update' in page        # main.js submits it on change
    assert 'class="btn btn-secondary no-js-only"' in page         # the button only without JS


def test_a_good_coupon_lowers_the_price(db, app):
    add_coupon(db, "SAVE", "percent", 10)
    page = html(client_for(app, ANA).get(FRI_6PM_2H + "&coupon=save"))
    assert "Coupon SAVE" in page and "−₱100" in page and "Book and pay ₱900" in page


def test_a_bad_coupon_is_explained_and_the_full_price_shown(app):
    page = html(client_for(app, ANA).get(FRI_6PM_2H + "&coupon=NOPE"))
    assert 'class="field-error"' in page and "Book and pay ₱1,000" in page
    assert 'name="coupon" value=""' in page            # not sent along with "Book"


def test_credit_is_used_first(db, app):
    add_credit(db, ANA, 30000)
    page = html(client_for(app, ANA).get(FRI_6PM_2H))
    assert "Your credit" in page and "−₱300" in page and "Book and pay ₱700" in page


def test_a_booking_that_isnt_allowed_is_explained_before_paying(db, app):
    add_booking(db, BEN, 1, "2026-11-27", 19, 20)
    page = html(client_for(app, ANA).get(FRI_6PM_2H))
    assert "already booked for part of that time" in page and "Book and pay" not in page
    assert 'href="/locations/1/availability?date=2026-11-27"' in page     # back to pick again


def test_an_incomplete_link_is_explained(app):
    page = html(client_for(app, ANA).get("/book?court=1"))
    assert "isn&#39;t complete" in page and "Book and pay" not in page


# --- Booking ---------------------------------------------------------------------------------

def test_booking_with_a_saved_method(db, app):
    client = client_for(app, ANA)
    response = book(client, payment_method="1")
    b = newest_booking(db)
    assert response.headers["Location"] == f"/bookings/{b['id']}"
    assert (b["user_id"], b["total_cents"], b["start_hour"], b["end_hour"]) == (ANA, 100000, 18, 20)
    page = html(client.get(response.headers["Location"]))
    assert "You&#39;re booked!" in page and "Paid with GCash •••• 4567" in page and "₱1,000" in page


def test_booking_paid_fully_with_credit_needs_no_payment_method(db, app):
    add_credit(db, BEN, 200000)
    client = client_for(app, BEN)
    assert "Book (paid with your credit)" in html(client.get(FRI_6PM_2H))
    response = book(client)
    assert response.status_code == 302 and count(db, "payments") == 0
    assert "Paid with credit" in html(client.get(response.headers["Location"]))


def test_first_checkout_adds_a_payment_method(db, app):
    client = client_for(app, BEN)
    assert 'value="new" checked' in html(client.get(FRI_6PM_2H))
    response = book(client, payment_method="new", provider="gcash", number="0917 765 4321")
    assert response.status_code == 302
    method = db.execute("SELECT * FROM payment_methods WHERE user_id = ?", (BEN,)).fetchone()
    assert method["display_label"] == "GCash •••• 4321" and method["is_default"] == 1
    assert db.execute("SELECT payment_method_id FROM payments").fetchone()[0] == method["id"]


def test_a_bad_new_number_saves_nothing(db, app):
    response = book(client_for(app, BEN), payment_method="new", provider="gcash", number="123")
    assert response.status_code == 422 and "11-digit mobile number" in html(response)
    assert count(db, "bookings") == 0
    assert count(db, "payment_methods") == 1                  # still only Ana's GCash


def test_a_price_change_before_booking_is_refused_with_the_new_price(db, app):
    client = client_for(app, ANA)
    page = html(client.get(FRI_6PM_2H))                         # shows ₱1,000
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    courts.update_court(db, user(db, ADMIN), 1, NOW, weekday_rate_cents=60000)
    response = client.post("/book", data={**FORM, "csrf_token": token, "payment_method": "1"})
    assert response.status_code == 422
    assert "it&#39;s now ₱1,200 instead of ₱1,000" in html(response)
    assert "Book and pay ₱1,200" in html(response)               # the new price to confirm
    assert count(db, "bookings") == 0


def test_a_court_taken_meanwhile_is_refused(db, app):
    client = client_for(app, ANA)
    html(client.get(FRI_6PM_2H))
    add_booking(db, BEN, 1, "2026-11-27", 18, 19)
    response = book(client, payment_method="1")
    assert response.status_code == 422 and "already booked" in html(response)


def test_someone_elses_method_cannot_be_charged(db, app):
    response = book(client_for(app, BEN), payment_method="1")       # Ana's GCash
    assert response.status_code == 422 and "payment method wasn&#39;t found" in html(response)


# --- The booking page ------------------------------------------------------------------------

def test_customers_only_see_their_own_bookings(db, app):
    b = add_booking(db, ANA, 1, "2026-11-27", 18, 20)
    assert client_for(app, ANA).get(f"/bookings/{b}").status_code == 200
    assert client_for(app, BEN).get(f"/bookings/{b}").status_code == 404
    assert client_for(app, ANA).get("/bookings/999").status_code == 404


# --- The services behind it ------------------------------------------------------------------

def test_receipt_reports_credit_and_payment(db):
    add_credit(db, ANA, 30000)
    booking_id, _ = booking.create_booking(db, user(db, ANA), 1, FRI, 18, 2, NOW)
    r = customer_bookings.receipt(db, user(db, ANA), booking_id, NOW)
    assert (r["credits_used_cents"], r["charged_cents"], r["payment_label"]) == \
        (30000, 70000, "GCash •••• 4567")
    assert customer_bookings.receipt(db, user(db, BEN), booking_id, NOW) is None


def test_payment_method_errors_are_rule_errors():
    from app.errors import RuleError
    assert issubclass(PaymentMethodError, RuleError)


def test_checkout_summary_keeps_going_when_the_coupon_fails(db):
    s = booking.checkout_summary(db, user(db, ANA), 1, FRI, 18, 2, NOW,
                                 coupon_code="NOPE")
    assert s["coupon_error"] and s["breakdown"]["total_cents"] == 100000
    assert [m["id"] for m in s["payment_methods"]] == [1]


# --- Links into checkout ------------------------------------------------------------------------

def test_grid_and_search_link_to_checkout(app):
    client = client_for(app)
    grid = html(client.get("/locations/1/availability?date=2026-11-27"))
    assert 'href="/book?court=1&amp;date=2026-11-27&amp;start=18"' in grid
    found = html(client.get("/search?date=2026-11-27&start=18&hours=2"))
    assert 'href="/book?court=1&amp;date=2026-11-27&amp;start=18&amp;hours=2"' in found

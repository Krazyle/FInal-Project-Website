"""
Day 5, step 6: the customer's account pages (profile, payment methods,
credit and spending) and customer_bookings.spending.

"Now" is Thu 26 Nov 2026, 10:00. Every test booking costs ₱500 (conftest).
Ana's bookings in `history`:
  completed at Alpha       ₱500 kept
  no-show at Alpha         ₱500 kept (a no-show is paid for, like revenue)
  completed at Bravo       ₱500 kept
  cancelled, 50% refunded  ₱250 kept (the other ₱250 came back as credit)
  upcoming (confirmed)     ₱500, not counted as spent until played
so Ana spent ₱1,750 on 3 games, has ₱500 upcoming, and Alpha is her favourite (2 games).
"""
import re
from datetime import date

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app, customer_bookings, timeutil
from app.analytics import revenue
from app.analytics.periods import get_period
from conftest import NOW, add_booking, add_credit, user

ANA, BEN, DESK = 2, 3, 6


@pytest.fixture
def history(db):
    add_booking(db, ANA, 1, "2026-11-20", 8, 9, status="completed")
    add_booking(db, ANA, 2, "2026-11-21", 8, 9, status="no_show")
    add_booking(db, ANA, 4, "2026-11-22", 8, 9, status="completed")
    add_booking(db, ANA, 1, "2026-11-23", 8, 9, status="cancelled", refund_percent=50)
    add_booking(db, ANA, 1, "2026-11-28", 8, 9)
    add_booking(db, BEN, 4, "2026-11-20", 9, 10, status="completed")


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


def post(client, page_url, url, data):
    token = re.search(r'name="csrf_token" value="([^"]+)"', html(client.get(page_url))).group(1)
    return client.post(url, data={**data, "csrf_token": token})


# --- Spending ------------------------------------------------------------------------------

def test_spending_follows_the_revenue_rule(db, history):
    s = customer_bookings.spending(db, user(db, ANA))
    assert (s["kept_cents"], s["games_played"], s["upcoming_cents"]) == (175000, 3, 50000)
    assert s["favourite"] == {"name": "Alpha", "games": 2}


def test_everyones_spending_adds_up_to_the_dashboard_revenue(db, history):
    """Reconciliation: customers' "spent" figures and the business revenue must agree."""
    november = get_period("mtd", date(2026, 11, 30))
    everyone = sum(customer_bookings.spending(db, user(db, uid))["kept_cents"] for uid in (ANA, BEN))
    assert everyone == revenue.summary(db, november)["revenue_cents"] == 225000


def test_a_new_customer_has_spent_nothing(db):
    s = customer_bookings.spending(db, user(db, BEN))
    assert (s["kept_cents"], s["games_played"], s["upcoming_cents"], s["favourite"]) == (0, 0, 0, None)


# --- Who can open the pages ------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/account", "/account/payment-methods", "/account/credit"])
def test_customers_only(app, url):
    assert client_for(app).get(url).headers["Location"].startswith("/login")
    assert client_for(app, DESK).get(url).status_code == 403
    assert client_for(app, ANA).get(url).status_code == 200


# --- Profile ----------------------------------------------------------------------------------

def test_change_name(db, app):
    client = client_for(app, ANA)
    post(client, "/account", "/account/name", {"full_name": "  Ana Cruz "})
    assert user(db, ANA)["full_name"] == "Ana Cruz"
    post(client, "/account", "/account/name", {"full_name": " "})
    assert "Enter your name." in html(client.get("/account"))


def test_adding_a_phone_sends_a_code_and_goes_to_verify(db, app):
    response = post(client_for(app, ANA), "/account", "/account/contact/sms", {"value-sms": "0917 555 1234"})
    assert response.headers["Location"].startswith("/verify?channel=sms&next=/account")
    ana = user(db, ANA)
    assert (ana["phone"], ana["phone_verified_at"]) == ("09175551234", None)


def test_the_only_contact_cannot_be_removed_and_isnt_offered(db, app):
    client = client_for(app, ANA)                                      # email only
    assert "Remove this email" not in html(client.get("/account"))
    post(client, "/account", "/account/contact/email", {"remove": "1"})
    assert user(db, ANA)["email"] == "ana@t.example"
    assert "can&#39;t remove your only contact" in html(client.get("/account"))


def test_an_empty_change_does_not_remove_the_contact(db, app):
    db.execute("UPDATE users SET phone = '09170000000' WHERE id = ?", (ANA,))    # so removal is possible
    db.commit()
    client = client_for(app, ANA)
    post(client, "/account", "/account/contact/email", {"value-email": "  "})
    assert user(db, ANA)["email"] == "ana@t.example"
    assert "Enter the new email." in html(client.get("/account"))
    post(client, "/account", "/account/contact/email", {"remove": "1"})          # the real Remove button
    assert user(db, ANA)["email"] is None


def test_change_password(db, app):
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash("old"), ANA))
    db.commit()
    client = client_for(app, ANA)
    post(client, "/account", "/account/password",
         {"current_password": "old", "new_password": "new", "confirm_password": "typo"})
    assert "don&#39;t match" in html(client.get("/account"))
    post(client, "/account", "/account/password",
         {"current_password": "wrong", "new_password": "new", "confirm_password": "new"})
    assert "current password is incorrect" in html(client.get("/account"))
    post(client, "/account", "/account/password",
         {"current_password": "old", "new_password": "new", "confirm_password": "new"})
    assert check_password_hash(user(db, ANA)["password_hash"], "new")


# --- Payment methods ---------------------------------------------------------------------------

def methods(db, user_id):
    return [(m["display_label"], m["is_default"]) for m in db.execute(
        "SELECT * FROM payment_methods WHERE user_id = ? AND is_active = 1 ORDER BY id", (user_id,))]


def test_add_make_default_and_remove(db, app):
    client = client_for(app, ANA)
    url = "/account/payment-methods"
    post(client, url, url, {"action": "add", "provider": "card", "number": "4242 4242 4242 4242"})
    assert methods(db, ANA) == [("GCash •••• 4567", 1), ("Visa •••• 4242", 0)]
    post(client, url, url, {"action": "default", "method_id": "2"})
    assert methods(db, ANA) == [("GCash •••• 4567", 0), ("Visa •••• 4242", 1)]
    post(client, url, url, {"action": "remove", "method_id": "2"})
    assert methods(db, ANA) == [("GCash •••• 4567", 1)]               # the default moves back
    assert "Payment method removed." in html(client.get(url))


def test_a_bad_number_is_explained(db, app):
    client = client_for(app, BEN)
    url = "/account/payment-methods"
    post(client, url, url, {"action": "add", "provider": "card", "number": "1234"})
    assert "card number isn&#39;t valid" in html(client.get(url)) and methods(db, BEN) == []


def test_nobody_can_change_someone_elses_methods(db, app):
    url = "/account/payment-methods"
    post(client_for(app, BEN), url, url, {"action": "remove", "method_id": "1"})   # Ana's GCash
    assert methods(db, ANA) == [("GCash •••• 4567", 1)]


# --- Credit and spending page ---------------------------------------------------------------

def test_credit_page(db, app, history):
    add_credit(db, ANA, 30000)
    page = html(client_for(app, ANA).get("/account/credit"))
    assert "₱300" in page and "Given by staff" in page and "test credit" in page
    assert "₱1,750" in page and "3 games played" in page
    assert "Alpha" in page and "2 games played there" in page


def test_account_page_links_and_menu(app):
    page = html(client_for(app, ANA).get("/account"))
    assert 'href="/account/payment-methods"' in page and "Payment methods (1)" in page
    assert 'href="/account/credit"' in page and 'href="/account"' in page

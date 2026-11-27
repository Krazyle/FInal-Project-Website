"""
Sign up, verify, forgot password and reset password: the account pages in
auth.py, whose database work moved into users.py on Day 5 (step 7) so that
pages contain no SQL. These tests pin down how the pages behave.

conftest.py: Ana (2) has ana@t.example, verified. Codes are config.DEMO_VERIFICATION_CODE.
"""
import re

import pytest
from werkzeug.security import check_password_hash

from app import config, create_app, timeutil, users
from app.errors import AccountError
from conftest import NOW, count, user

CODE = config.DEMO_VERIFICATION_CODE


@pytest.fixture
def client(db, db_path, monkeypatch):
    monkeypatch.setattr(timeutil, "now", lambda: NOW)
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    return app.test_client()


def html(response):
    return response.get_data(as_text=True)


def post(client, url, data):
    token = re.search(r'name="csrf_token" value="([^"]+)"', html(client.get(url))).group(1)
    return client.post(url, data={**data, "csrf_token": token})


def newest_user(db):
    return db.execute("SELECT * FROM users ORDER BY id DESC LIMIT 1").fetchone()


# --- Sign up --------------------------------------------------------------------------------

def test_signup_creates_an_unverified_customer_and_sends_a_code(db, client):
    response = post(client, "/signup", {"full_name": " Dan ", "email": "Dan@T.example", "password": "pw"})
    assert response.headers["Location"] == "/verify?channel=email"
    dan = newest_user(db)
    assert (dan["full_name"], dan["email"], dan["role"], dan["email_verified_at"]) == \
        ("Dan", "dan@t.example", "customer", None)
    sent = db.execute("SELECT channel, destination, purpose FROM verification_requests "
                      "WHERE user_id = ?", (dan["id"],)).fetchone()
    assert tuple(sent) == ("email", "dan@t.example", "verify_email")
    assert "Dan" in html(client.get("/"))                                  # logged in


def test_signup_with_a_phone_only_sends_a_text(db, client):
    response = post(client, "/signup", {"full_name": "Eva", "phone": "+63 917 222 3333", "password": "pw"})
    assert response.headers["Location"] == "/verify?channel=sms"
    assert newest_user(db)["phone"] == "09172223333"


@pytest.mark.parametrize("form, message", [
    ({"email": "x@t.example", "password": "pw"}, "Please enter your name."),
    ({"full_name": "X", "password": "pw"}, "Enter an email, a mobile number, or both."),
    ({"full_name": "X", "email": "nope", "password": "pw"}, "That email doesn&#39;t look right."),
    ({"full_name": "X", "email": "ANA@t.example", "password": "pw"}, "An account with this email already exists."),
    ({"full_name": "X", "phone": "12345", "password": "pw"}, "Use an 11-digit mobile number"),
    ({"full_name": "X", "email": "x@t.example"}, "Please enter a password."),
])
def test_signup_problems_are_shown_and_nothing_is_saved(db, client, form, message):
    before = count(db, "users")
    response = post(client, "/signup", form)
    assert response.status_code == 200 and message in html(response)
    assert count(db, "users") == before


def test_two_signups_racing_for_one_email_are_caught(db):
    """signup_errors passed for both, then the first one saved: the second is refused."""
    with pytest.raises(AccountError, match="already exists"):
        users.create_customer(db, "Copycat", "ana@t.example", None, "pw", NOW)


# --- Verify ---------------------------------------------------------------------------------

def test_verifying_with_the_right_code(db, client):
    post(client, "/signup", {"full_name": "Dan", "email": "dan@t.example", "password": "pw"})
    assert "That code is incorrect." in html(post(client, "/verify?channel=email", {"code": "000000"}))
    response = post(client, "/verify?channel=email&next=/my-bookings", {"code": CODE})
    assert response.headers["Location"] == "/my-bookings"
    assert newest_user(db)["email_verified_at"] == "2026-11-26 10:00:00"


def test_an_expired_code_and_resending(db, client):
    post(client, "/signup", {"full_name": "Dan", "email": "dan@t.example", "password": "pw"})
    db.execute("UPDATE verification_requests SET created_at = '2026-01-01 00:00:00', "
               "expires_at = '2026-01-01 00:15:00'")                      # sent long ago
    db.commit()
    assert "expired" in html(post(client, "/verify?channel=email", {"code": CODE}))
    post(client, "/verify?channel=email", {"action": "resend"})
    post(client, "/verify?channel=email", {"code": CODE})
    assert newest_user(db)["email_verified_at"] is not None


# --- Forgot and reset password ----------------------------------------------------------------

def test_forgot_password_looks_the_same_for_unknown_accounts(db, client):
    for identifier in ("ana@t.example", "nobody@t.example"):
        response = post(client, "/forgot-password", {"identifier": identifier})
        assert response.headers["Location"] == "/reset-password"
    rows = db.execute("SELECT user_id, destination FROM verification_requests ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [(2, "ana@t.example"), (None, "nobody@t.example")]


def test_forgot_password_needs_something_typed(client):
    assert "Enter the email or mobile number" in html(post(client, "/forgot-password", {"identifier": " "}))


def test_reset_password(db, client):
    post(client, "/forgot-password", {"identifier": "ana@t.example"})
    wrong = post(client, "/reset-password", {"code": "000000", "password": "new", "confirm_password": "new"})
    assert "That code is incorrect or has expired." in html(wrong)
    right = post(client, "/reset-password", {"code": CODE, "password": "new", "confirm_password": "new"})
    assert right.headers["Location"] == "/login"
    assert check_password_hash(user(db, 2)["password_hash"], "new")


def test_reset_for_an_unknown_account_gives_the_same_answer(db, client):
    post(client, "/forgot-password", {"identifier": "nobody@t.example"})
    response = post(client, "/reset-password", {"code": CODE, "password": "new", "confirm_password": "new"})
    assert "That code is incorrect or has expired." in html(response)

"""
Day 4, step 6a: staff accounts (invite flow) and profile changes.
Users in conftest.py: 1 admin, 2 Ana (customer, email only), 6 front desk at
Alpha, 7 Mia (manager, Alpha), 8 Max (manager, Bravo).
"""
import re

import pytest
from werkzeug.security import check_password_hash

from app import config, create_app, users
from app.errors import AccountError
from conftest import NOW, user

ADMIN, ANA, BEN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 6, 7, 8


def create(db, actor, role="front_desk", email="new@t.example", location_id=1, **kw):
    return users.create_staff_account(db, user(db, actor), role, kw.pop("name", "New Person"),
                                      email, location_id, NOW, **kw)


# --- Creating staff accounts ------------------------------------------------------------

def test_admin_creates_managers_and_front_desk_anywhere(db):
    m = create(db, ADMIN, "manager", "m2@t.example", location_id=2)
    f = create(db, ADMIN, "front_desk", "f2@t.example", location_id=2)
    assert [(user(db, i)["role"], user(db, i)["location_id"]) for i in (m, f)] == \
        [("manager", 2), ("front_desk", 2)]


def test_manager_creates_front_desk_only_at_their_own_location(db):
    new = create(db, MGR_ALPHA, location_id=2)               # asks for Bravo...
    assert user(db, new)["location_id"] == 1                 # ...but it's always their own
    with pytest.raises(AccountError, match="can't create that kind"):
        create(db, MGR_ALPHA, "manager", "x@t.example")


@pytest.mark.parametrize("actor", [DESK, ANA])
def test_front_desk_and_customers_cannot_create_staff(db, actor):
    with pytest.raises(AccountError, match="can't create"):
        create(db, actor)


def test_invite_instead_of_a_password(db):
    """Nobody chooses the new person's password: it's random, and an invite code is 'sent'."""
    new = create(db, ADMIN, email="Invitee@T.example")
    row = user(db, new)
    assert row["email"] == "invitee@t.example" and row["email_verified_at"] is not None
    for guess in ("", "courts2026", "password", config.DEMO_VERIFICATION_CODE):
        assert not check_password_hash(row["password_hash"], guess)
    invite = db.execute("SELECT channel, destination, purpose FROM verification_requests "
                        "WHERE user_id = ?", (new,)).fetchone()
    assert tuple(invite) == ("email", "invitee@t.example", "password_reset")


@pytest.mark.parametrize("kw, message", [
    ({"name": "  "}, "Enter the person's name"),
    ({"email": "not-an-email"}, "valid email"),
    ({"email": "ANA@t.example"}, "already exists"),            # taken, in any letter case
    ({"phone": "123"}, "11-digit"),
    ({"location_id": 99}, "open location"),
])
def test_staff_account_checks(db, kw, message):
    with pytest.raises(AccountError, match=message):
        create(db, ADMIN, **kw)
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 8     # nothing added


# --- Deactivating, and listing ------------------------------------------------------------

def test_manager_deactivates_and_reactivates_their_front_desk(db):
    users.set_staff_active(db, user(db, MGR_ALPHA), DESK, False)
    assert user(db, DESK)["is_active"] == 0
    with pytest.raises(AccountError, match="already deactivated"):
        users.set_staff_active(db, user(db, MGR_ALPHA), DESK, False)
    users.set_staff_active(db, user(db, MGR_ALPHA), DESK, True)


@pytest.mark.parametrize("actor, target, message", [
    (MGR_BRAVO, DESK, "your own location"),
    (MGR_ALPHA, MGR_BRAVO, "can't manage"),
    (ADMIN, ADMIN, "wasn't found"),                # the admin isn't a staff account here
    (ADMIN, ANA, "wasn't found"),                  # customers aren't staff
    (DESK, DESK, "can't manage"),
])
def test_who_can_deactivate_whom(db, actor, target, message):
    with pytest.raises(AccountError, match=message):
        users.set_staff_active(db, user(db, actor), target, False)


def test_staff_lists(db):
    assert [r["full_name"] for r in users.list_staff(db, user(db, MGR_ALPHA))] == ["Desk"]
    assert sorted(r["full_name"] for r in users.list_staff(db, user(db, ADMIN))) == ["Desk", "Max", "Mia"]
    with pytest.raises(AccountError):
        users.list_staff(db, user(db, DESK))


# --- The whole invite journey, through the website ---------------------------------------

def test_invited_staff_set_their_own_password_and_lose_access_when_deactivated(db, db_path):
    new = create(db, MGR_ALPHA, email="newdesk@t.example")
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    client = app.test_client()

    def post(url, data):
        page = client.get(url).get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        return client.post(url, data={**data, "csrf_token": token})

    assert post("/login", {"identifier": "newdesk@t.example", "password": ""}).status_code == 200  # refused
    post("/forgot-password", {"identifier": "newdesk@t.example"})
    post("/reset-password", {"code": config.DEMO_VERIFICATION_CODE,
                             "password": "my own pick", "confirm_password": "my own pick"})
    assert post("/login", {"identifier": "newdesk@t.example", "password": "my own pick"}) \
        .headers["Location"] == "/desk/"
    assert client.get("/desk/").status_code == 200

    users.set_staff_active(db, user(db, MGR_ALPHA), new, False)
    assert client.get("/desk/").status_code == 302                          # logged out
    assert post("/login", {"identifier": "newdesk@t.example", "password": "my own pick"}).status_code == 200


# --- Profile changes -------------------------------------------------------------------

def test_update_name(db):
    users.update_name(db, user(db, ANA), "  Ana Santos ")
    assert user(db, ANA)["full_name"] == "Ana Santos"
    with pytest.raises(AccountError, match="Enter your name"):
        users.update_name(db, user(db, ANA), " ")


def test_adding_a_phone_sends_a_code_and_it_starts_unverified(db):
    masked = users.change_contact(db, user(db, ANA), "sms", "0917 555 0101", NOW)
    row = user(db, ANA)
    assert (row["phone"], row["phone_verified_at"], masked) == ("09175550101", None, "0917****101")
    assert row["email_verified_at"] is not None            # the email stays verified


def test_changing_your_email_makes_it_unverified_again(db):
    users.change_contact(db, user(db, ANA), "email", "ana.new@t.example", NOW)
    row = user(db, ANA)
    assert (row["email"], row["email_verified_at"]) == ("ana.new@t.example", None)
    assert not users.is_verified(row)                     # can't book until she verifies


@pytest.mark.parametrize("channel, value, message", [
    ("email", "BEN@t.example", "already exists"),
    ("email", "ana@t.example", "already on your account"),
    ("sms", "12345", "11-digit"),
    ("email", "", "only contact"),                        # Ana has no phone
])
def test_contact_change_checks(db, channel, value, message):
    with pytest.raises(AccountError, match=message):
        users.change_contact(db, user(db, ANA), channel, value, NOW)


def test_removing_one_of_two_contacts(db):
    users.change_contact(db, user(db, ANA), "sms", "09175550101", NOW)
    assert users.change_contact(db, user(db, ANA), "sms", "", NOW) is None
    assert user(db, ANA)["phone"] is None


def test_change_password_needs_the_current_one(db):
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
               (users.generate_password_hash("old secret"), ANA))
    db.commit()
    with pytest.raises(AccountError, match="current password is incorrect"):
        users.change_password(db, user(db, ANA), "wrong", "new secret")
    with pytest.raises(AccountError, match="enter a new password"):
        users.change_password(db, user(db, ANA), "old secret", "")
    users.change_password(db, user(db, ANA), "old secret", "new secret")
    assert check_password_hash(user(db, ANA)["password_hash"], "new secret")

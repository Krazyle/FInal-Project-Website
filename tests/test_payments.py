"""
Day 3, step 2: saved payment methods. Ana (user 2) starts with
GCash •••• 4567 as her default; Ben (user 3) has none.
"""
import pytest

from app import payments
from app.payments import PaymentMethodError
from conftest import NOW

ANA, BEN = 2, 3


def labels(db, user_id):
    return [(m["display_label"], m["is_default"]) for m in payments.list_methods(db, user_id)]


def test_first_method_becomes_default_and_number_is_masked(db):
    payments.add_method(db, BEN, "gcash", "+63 917 123 9876", NOW)
    assert labels(db, BEN) == [("GCash •••• 9876", 1)]


def test_full_number_is_never_stored(db):
    payments.add_method(db, BEN, "card", "4242 4242 4242 4242", NOW)
    stored = " ".join(str(v) for row in db.execute("SELECT * FROM payment_methods") for v in row)
    assert "4242424242424242" not in stored


@pytest.mark.parametrize("number, label", [
    ("4242 4242 4242 4242", "Visa •••• 4242"),
    ("5555-5555-5555-4444", "Mastercard •••• 4444"),
])
def test_card_brands(db, number, label):
    payments.add_method(db, BEN, "card", number, NOW)
    assert labels(db, BEN)[0][0] == label


@pytest.mark.parametrize("provider, number, message", [
    ("card", "4242 4242 4242 4241", "isn't valid"),       # one digit wrong: fails the Luhn check
    ("card", "1234", "isn't valid"),
    ("maya", "12345", "11-digit mobile number of your Maya"),
    ("paypal", "x", "Choose GCash, Maya or a card"),
])
def test_bad_details_rejected(db, provider, number, message):
    with pytest.raises(PaymentMethodError, match=message):
        payments.add_method(db, BEN, provider, number, NOW)


def test_new_default_replaces_old_one(db):
    payments.add_method(db, ANA, "maya", "09181112222", NOW, make_default=True)
    assert labels(db, ANA) == [("Maya •••• 2222", 1), ("GCash •••• 4567", 0)]


def test_removing_the_default_promotes_another(db):
    payments.add_method(db, ANA, "maya", "09181112222", NOW)
    payments.remove_method(db, ANA, 1)
    assert labels(db, ANA) == [("Maya •••• 2222", 1)]
    hidden = db.execute("SELECT is_active FROM payment_methods WHERE id = 1").fetchone()[0]
    assert hidden == 0                                  # kept for old payments, just hidden


def test_cannot_touch_someone_elses_method(db):
    with pytest.raises(PaymentMethodError, match="wasn't found"):
        payments.remove_method(db, BEN, 1)
    with pytest.raises(PaymentMethodError, match="wasn't found"):
        payments.set_default(db, BEN, 1)

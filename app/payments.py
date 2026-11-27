"""
Saved payment methods and the (fake) charge.

Nothing is sent to GCash, Maya or a card network. Adding a method only
checks that the number looks right and saves a label like
"GCash •••• 4567". The full number is NEVER stored. A "charge" always
succeeds and saves a payments row with a made-up reference number.

These helpers don't commit; the calling code does.
"""
import re

from .db import write_transaction
from .errors import PaymentMethodError  # noqa: F401  (raised here; pages may import it from here)
from .timeutil import format_ts

PROVIDER_NAMES = {"gcash": "GCash", "maya": "Maya", "card": "Card"}


def _passes_luhn(digits):
    """
    The Luhn check digit: the standard way to catch a mistyped card number.
    Every second digit from the right is doubled (subtract 9 if over 9);
    a valid number's digits add up to a multiple of 10.
    """
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _card_brand(digits):
    if digits.startswith("4"):
        return "Visa"
    if 51 <= int(digits[:2]) <= 55 or 2221 <= int(digits[:4]) <= 2720:
        return "Mastercard"
    return "Card"


def make_label(provider, number):
    """Check the number for this provider and return the label to save."""
    digits = re.sub(r"\D", "", number or "")
    if provider in ("gcash", "maya"):
        if digits.startswith("63") and len(digits) == 12:
            digits = "0" + digits[2:]
        if not re.fullmatch(r"09\d{9}", digits):
            raise PaymentMethodError(f"Enter the 11-digit mobile number of your {PROVIDER_NAMES[provider]} account.")
        return f"{PROVIDER_NAMES[provider]} •••• {digits[-4:]}"
    if provider == "card":
        if not 13 <= len(digits) <= 19 or not _passes_luhn(digits):
            raise PaymentMethodError("That card number isn't valid. Please check it.")
        return f"{_card_brand(digits)} •••• {digits[-4:]}"
    raise PaymentMethodError("Choose GCash, Maya or a card.")


def list_methods(db, user_id):
    """The customer's saved methods, default first."""
    return db.execute(
        """SELECT * FROM payment_methods WHERE user_id = ? AND is_active = 1
           ORDER BY is_default DESC, created_at DESC, id DESC""",
        (user_id,),
    ).fetchall()


def get_method(db, user_id, method_id):
    """One saved method, only if it belongs to this customer and isn't removed."""
    return db.execute(
        "SELECT * FROM payment_methods WHERE id = ? AND user_id = ? AND is_active = 1",
        (method_id, user_id),
    ).fetchone()


def get_default(db, user_id):
    methods = list_methods(db, user_id)
    return methods[0] if methods else None


def add_method(db, user_id, provider, number, now, make_default=False):
    """Save a new method. The first one saved becomes the default automatically."""
    label = make_label(provider, number)
    first = get_default(db, user_id) is None
    cur = db.execute(
        """INSERT INTO payment_methods (user_id, provider, display_label, is_default, created_at)
           VALUES (?, ?, ?, 0, ?)""",
        (user_id, provider, label, format_ts(now)),
    )
    if first or make_default:
        set_default(db, user_id, cur.lastrowid)
    return cur.lastrowid


def set_default(db, user_id, method_id):
    """Make one method the default; every other method of the customer stops being it."""
    if get_method(db, user_id, method_id) is None:
        raise PaymentMethodError("That payment method wasn't found.")
    db.execute("UPDATE payment_methods SET is_default = (id = ?) WHERE user_id = ?",
               (method_id, user_id))


def remove_method(db, user_id, method_id):
    """
    Hide a method (is_active = 0) instead of deleting it: past payments
    still point to it. If it was the default, the newest remaining
    method becomes the default.
    """
    method = get_method(db, user_id, method_id)
    if method is None:
        raise PaymentMethodError("That payment method wasn't found.")
    db.execute("UPDATE payment_methods SET is_active = 0, is_default = 0 WHERE id = ?",
               (method_id,))
    if method["is_default"]:
        replacement = get_default(db, user_id)
        if replacement:
            set_default(db, user_id, replacement["id"])


def charge(db, booking_id, method_id, amount_cents, now):
    """Record a (fake, always successful) charge to a saved method."""
    db.execute(
        """INSERT INTO payments (booking_id, payment_method_id, amount_cents, reference_no, paid_at)
           VALUES (?, ?, ?, ?, ?)""",
        (booking_id, method_id, amount_cents, f"MOCK-{booking_id:08d}", format_ts(now)),
    )


# --- For the "Payment methods" page: each change is its own transaction -----------------
# (add_method etc. above don't commit, because checkout also calls them inside
# the booking's transaction.)

def save_method(db, user_id, provider, number, now, make_default=False):
    with write_transaction(db):
        return add_method(db, user_id, provider, number, now, make_default)


def save_default(db, user_id, method_id):
    with write_transaction(db):
        set_default(db, user_id, method_id)


def delete_method(db, user_id, method_id):
    with write_transaction(db):
        remove_method(db, user_id, method_id)

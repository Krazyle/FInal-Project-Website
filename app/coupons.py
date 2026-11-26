"""
Coupon checks: can THIS customer use THIS code for THIS booking, right now?

Use counts aren't stored on the coupon. They're counted from bookings
that used it and aren't cancelled, so cancelling a booking gives the use
back automatically (see the coupons table in schema.sql).
"""
from .errors import CouponError
from .filters import peso


def find(db, code):
    """Look up a coupon by code. Codes ignore upper/lower case (COLLATE NOCASE)."""
    code = (code or "").strip()
    if not code:
        return None
    return db.execute("SELECT * FROM coupons WHERE code = ?", (code,)).fetchone()


def uses(db, coupon_id, user_id=None):
    """Times the coupon was used on bookings that aren't cancelled (optionally by one customer)."""
    sql = "SELECT COUNT(*) FROM bookings WHERE coupon_id = ? AND status <> 'cancelled'"
    params = [coupon_id]
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(user_id)
    return db.execute(sql, params).fetchone()[0]


def validate(db, code, user, location_id, subtotal_cents, now):
    """
    Return the coupon row if it can be used, otherwise raise CouponError
    with the reason. Dates are checked against today's date.
    """
    if user["role"] == "walk_in":
        raise CouponError("Coupons can't be used for walk-ins without an account.")
    coupon = find(db, code)
    if coupon is None:
        raise CouponError("That coupon code doesn't exist.")
    if not coupon["is_active"]:
        raise CouponError("That coupon is no longer active.")

    today = now.date().isoformat()
    if coupon["valid_from"] and today < coupon["valid_from"]:
        raise CouponError(f"That coupon can be used from {coupon['valid_from']}.")
    if coupon["valid_until"] and today > coupon["valid_until"]:
        raise CouponError("That coupon has expired.")

    if coupon["location_id"] is not None and coupon["location_id"] != location_id:
        place = db.execute("SELECT name FROM locations WHERE id = ?",
                           (coupon["location_id"],)).fetchone()["name"]
        raise CouponError(f"That coupon only works at {place}.")

    if coupon["min_spend_cents"] and subtotal_cents < coupon["min_spend_cents"]:
        raise CouponError(f"That coupon needs a booking of at least {peso(coupon['min_spend_cents'])}.")

    eligible = db.execute("SELECT user_id FROM coupon_eligible_users WHERE coupon_id = ?",
                          (coupon["id"],)).fetchall()
    if eligible and user["id"] not in {row["user_id"] for row in eligible}:
        raise CouponError("That coupon isn't available for your account.")

    if coupon["max_total_uses"] is not None and uses(db, coupon["id"]) >= coupon["max_total_uses"]:
        raise CouponError("That coupon has been fully used.")
    if (coupon["max_uses_per_customer"] is not None
            and uses(db, coupon["id"], user["id"]) >= coupon["max_uses_per_customer"]):
        raise CouponError("You've already used that coupon as many times as it allows.")

    return coupon

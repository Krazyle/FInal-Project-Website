"""
Day 4, step 6c: managing coupons (app/coupons.py), with every change logged.
"Now" is Thu 26 Nov 2026, 10:00. Mia (7) manages Alpha, Max (8) Bravo.
Ana (2) has a saved GCash; Ben (3) is given one below where needed.
Alpha Tennis 1 costs ₱500/hour on weekdays.
"""
from datetime import date, datetime

import pytest

from app import booking, coupons, payments
from app.errors import CouponError
from conftest import NOW, user

ADMIN, ANA, BEN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 6, 7, 8
FRI, SAT = date(2026, 11, 27), date(2026, 11, 28)
LATER = datetime(2026, 11, 26, 11, 0)


def new(db, actor=ADMIN, code="SAVE10", **fields):
    fields = {"discount_type": "percent", "discount_value": 10, **fields}
    return coupons.create_coupon(db, user(db, actor), NOW, code=code, **fields)


def coupon(db, coupon_id):
    return db.execute("SELECT * FROM coupons WHERE id = ?", (coupon_id,)).fetchone()


def log(db, coupon_id):
    return [(h["action"], h["details"]) for h in coupons.history(db, user(db, ADMIN), coupon_id)][::-1]


def book(db, user_id, code, day=FRI, start=18, court=1):
    _, b = booking.create_booking(db, user(db, user_id), court, day, start, 1, NOW, coupon_code=code)
    return b


# --- Creating ---------------------------------------------------------------------------

def test_admin_creates_a_coupon_and_it_is_logged(db):
    c = new(db, code="  welcome50 ", discount_type="fixed", discount_value=5000)
    assert coupon(db, c)["code"] == "WELCOME50"                      # stored in capitals
    assert log(db, c) == [("created", {"code": [None, "WELCOME50"], "discount_type": [None, "fixed"],
                                       "discount_value": [None, 5000]})]


def test_managers_coupons_always_belong_to_their_location(db):
    c = new(db, MGR_ALPHA, location_id=2)
    assert coupon(db, c)["location_id"] == 1


@pytest.mark.parametrize("actor", [DESK, ANA])
def test_front_desk_and_customers_cannot_create_coupons(db, actor):
    with pytest.raises(CouponError, match="can't manage"):
        new(db, actor)


@pytest.mark.parametrize("fields, message", [
    ({"code": "AB"}, "3–20 letters or numbers"),
    ({"code": "SAVE 10"}, "3–20 letters or numbers"),
    ({"discount_value": 150}, "more than 100%"),
    ({"discount_value": 0}, "positive whole number"),
    ({"discount_type": "fixed", "discount_value": 5000, "max_discount_cents": 100}, "only applies to percent"),
    ({"max_total_uses": 0}, "total use limit must be"),
    ({"valid_from": date(2026, 12, 5), "valid_until": date(2026, 12, 1)}, "on or after the start"),
    ({"location_id": 99}, "doesn't exist"),
])
def test_creation_checks(db, fields, message):
    with pytest.raises(CouponError, match=message):
        new(db, **{"code": "GOOD1", **fields})
    assert db.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0


def test_codes_are_unique_in_any_letter_case(db):
    new(db, code="SAVE10")
    with pytest.raises(CouponError, match="already used by another coupon"):
        new(db, code="save10")


# --- Changing a coupon at any time ---------------------------------------------------------

def test_editing_a_used_coupon_changes_future_bookings_only(db):
    c = new(db)
    first = book(db, ANA, "SAVE10")                                    # 10% of ₱500
    diff = coupons.update_coupon(db, user(db, ADMIN), c, LATER, discount_value=50)
    assert diff == {"discount_value": [10, 50]}
    second = book(db, ANA, "SAVE10", day=SAT, court=2)                 # 50% of ₱550
    assert (first["discount_cents"], second["discount_cents"]) == (5000, 27500)
    saved = db.execute("SELECT discount_cents FROM bookings ORDER BY id").fetchall()
    assert [r[0] for r in saved] == [5000, 27500]                     # Ana's first booking untouched
    assert [a for a, _ in log(db, c)] == ["created", "edited"]


def test_lowering_a_limit_below_the_uses_so_far_just_stops_further_uses(db):
    c = new(db, max_total_uses=5)
    book(db, ANA, "SAVE10")
    coupons.update_coupon(db, user(db, ADMIN), c, LATER, max_total_uses=1)
    payments.add_method(db, BEN, "gcash", "09170000003", NOW)
    db.commit()
    with pytest.raises(CouponError, match="fully used"):
        book(db, BEN, "SAVE10", court=2)
    assert db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 1   # the first use stays


def test_renaming_the_code_keeps_past_bookings_linked(db):
    c = new(db)
    book(db, ANA, "SAVE10")
    coupons.update_coupon(db, user(db, ADMIN), c, LATER, code="RAINY10")
    assert coupons.find(db, "SAVE10") is None and coupons.find(db, "rainy10")["id"] == c
    assert db.execute("SELECT coupon_id FROM bookings").fetchone()[0] == c
    assert log(db, c)[-1] == ("edited", {"code": ["SAVE10", "RAINY10"]})


def test_an_edit_must_still_make_a_valid_coupon(db):
    c = new(db, discount_type="fixed", discount_value=20000)
    with pytest.raises(CouponError, match="more than 100%"):
        coupons.update_coupon(db, user(db, ADMIN), c, LATER, discount_type="percent")   # 20000%
    with pytest.raises(CouponError, match="Nothing was changed"):
        coupons.update_coupon(db, user(db, ADMIN), c, LATER, discount_value=20000)


# --- Who may change what ------------------------------------------------------------------

def test_manager_edits_only_their_own_locations_coupons(db):
    business_wide = new(db, code="ALLSAVE")
    bravo = new(db, MGR_BRAVO, code="BRAVO10")
    alpha = new(db, MGR_ALPHA, code="ALPHA10")
    coupons.update_coupon(db, user(db, MGR_ALPHA), alpha, LATER, discount_value=15)
    for other in (business_wide, bravo):
        with pytest.raises(CouponError, match="can't change that coupon"):
            coupons.update_coupon(db, user(db, MGR_ALPHA), other, LATER, discount_value=15)
    with pytest.raises(CouponError, match="stay at your own location"):
        coupons.update_coupon(db, user(db, MGR_ALPHA), alpha, LATER, location_id=None)


def test_admin_can_move_a_coupon_between_locations_and_business_wide(db):
    c = new(db, MGR_ALPHA)
    coupons.update_coupon(db, user(db, ADMIN), c, LATER, location_id=None)
    coupons.update_coupon(db, user(db, ADMIN), c, LATER, location_id=2)
    assert [d for _, d in log(db, c)][1:] == [{"location_id": [1, None]}, {"location_id": [None, 2]}]


# --- Turning off and on, and re-distributing -------------------------------------------------

def test_turning_a_coupon_off_and_on_is_logged_with_the_reason(db):
    c = new(db)
    coupons.set_coupon_active(db, user(db, ADMIN), c, False, LATER, reason="Being abused")
    with pytest.raises(CouponError, match="no longer active"):
        book(db, ANA, "SAVE10")
    with pytest.raises(CouponError, match="already off"):
        coupons.set_coupon_active(db, user(db, ADMIN), c, False, LATER)
    coupons.set_coupon_active(db, user(db, ADMIN), c, True, LATER)
    book(db, ANA, "SAVE10")
    assert log(db, c)[1:] == [("deactivated", {"is_active": [1, 0], "reason": "Being abused"}),
                              ("reactivated", {"is_active": [0, 1]})]


def test_re_distributing_a_coupon_to_other_customers(db):
    c = new(db, eligible_user_ids=[ANA])
    payments.add_method(db, BEN, "gcash", "09170000003", NOW)
    db.commit()
    with pytest.raises(CouponError, match="isn't available for your account"):
        book(db, BEN, "SAVE10", court=2)
    coupons.set_eligible_customers(db, user(db, ADMIN), c, [BEN], LATER)
    book(db, BEN, "SAVE10", court=2)
    with pytest.raises(CouponError, match="isn't available for your account"):
        book(db, ANA, "SAVE10")
    coupons.set_eligible_customers(db, user(db, ADMIN), c, [], LATER)          # anyone again
    book(db, ANA, "SAVE10")
    assert [d for a, d in log(db, c) if a == "customers_changed"] == [
        {"added": [BEN], "removed": [ANA]}, {"added": [], "removed": [BEN]}]


def test_coupons_only_go_to_customer_accounts(db):
    with pytest.raises(CouponError, match="customer accounts"):
        new(db, eligible_user_ids=[DESK])


# --- Lists and history -------------------------------------------------------------------

def test_manager_list_shows_business_wide_coupons_as_view_only(db):
    new(db, code="ALLSAVE")
    new(db, MGR_ALPHA, code="ALPHA10")
    new(db, MGR_BRAVO, code="BRAVO10")
    book(db, ANA, "ALPHA10")
    rows = coupons.list_for(db, user(db, MGR_ALPHA))
    assert [(r["code"], r["can_edit"], r["uses"]) for r in rows] == [
        ("ALLSAVE", False, 0), ("ALPHA10", True, 1)]


def test_history_is_private_to_the_right_people(db):
    bravo = new(db, MGR_BRAVO, code="BRAVO10")
    with pytest.raises(CouponError, match="can't see that coupon"):
        coupons.history(db, user(db, MGR_ALPHA), bravo)
    assert coupons.history(db, user(db, MGR_BRAVO), bravo)[0]["changed_by_name"] == "Max"

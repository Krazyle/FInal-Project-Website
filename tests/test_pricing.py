"""Rounding in pricing.py: money always rounds half UP to the centavo."""
from datetime import datetime

from app import pricing


def test_refund_rounds_half_up():
    assert pricing.refund_cents(12345, 50) == 6173        # 6172.5 -> 6173, not 6172


def test_percent_discount_rounds_half_up_and_respects_cap():
    coupon = {"discount_type": "percent", "discount_value": 15, "max_discount_cents": None}
    assert pricing.discount_cents(coupon, 10010) == 1502   # 1501.5 -> 1502
    coupon["max_discount_cents"] = 1000
    assert pricing.discount_cents(coupon, 10010) == 1000


def test_subtotal_with_multiplier():
    assert pricing.subtotal_cents(45000, 1, 1.25) == 56250
    assert pricing.subtotal_cents(55000, 3, 1.15) == 189750


def test_refund_percent_boundaries():
    start = datetime(2026, 11, 27, 18, 0)
    assert pricing.refund_percent(start, datetime(2026, 11, 26, 18, 0)) == 100   # exactly 24 h
    assert pricing.refund_percent(start, datetime(2026, 11, 26, 18, 1)) == 50
    assert pricing.refund_percent(start, datetime(2026, 11, 27, 18, 0)) == 0     # at the start
    assert pricing.refund_percent(start, datetime(2026, 11, 27, 17, 0), by_staff=True) == 100

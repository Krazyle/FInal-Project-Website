"""
Pricing and refund rules, shared by the website and seed.py.

This file does not use Flask, so the seed script can import it without
starting the app, and the seeded data follows the exact same rules as
real bookings.

All amounts are INTEGER centavos. Decimal is used for the in-between
maths (multipliers, percentages) so rounding is exact and always
"half up" (₱0.50 rounds up), the way people expect money to round.
Python's built-in round() would round 0.5 to the nearest EVEN number.
"""
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from . import config


def parse_pesos(text):
    """
    Turn a typed peso amount into integer centavos using Decimal (never floats):
      '150' -> 15000, '150.50' -> 15050, '1,500' -> 150000, '' -> None.
    Raises ValueError for non-numbers or more than two decimal places.
    """
    raw = (text or "").strip().replace("₱", "").replace(",", "")
    if not raw:
        return None
    try:
        dec = Decimal(raw)
    except InvalidOperation:
        raise ValueError("Enter a peso amount, e.g. 150 or 150.50.") from None
    if not dec.is_finite():
        raise ValueError("Enter a peso amount, e.g. 150 or 150.50.")
    cents = dec * 100
    if cents != cents.to_integral_value():
        raise ValueError("Use at most two decimal places, e.g. 150.50.")
    return int(cents)


def format_pesos_input(cents):
    """50000 -> '500', 15050 -> '150.50', None -> ''. Integer maths only."""
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    whole, centavos = divmod(abs(int(cents)), 100)
    return f"{sign}{whole}.{centavos:02d}" if centavos else f"{sign}{whole}"


def _round_cents(value):
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def is_weekend(day: date) -> bool:
    return day.weekday() in config.WEEKEND_DAYS


def hourly_rate(court, day: date) -> int:
    """The court's weekday or weekend rate for that day, in centavos."""
    return court["weekend_rate_cents"] if is_weekend(day) else court["weekday_rate_cents"]


def pick_adjustment(adjustments, location_id, day_iso):
    """
    From a list of pricing adjustments, return the one that applies to this
    location on this day, or None.

    Rule: a location-specific event beats an all-locations holiday.
    If two adjustments of the same kind overlap, the newest one (highest id) wins.
    """
    matches = [
        a for a in adjustments
        if a["start_date"] <= day_iso <= a["end_date"]
        and a["location_id"] in (None, location_id)
    ]
    if not matches:
        return None
    return max(matches, key=lambda a: (a["location_id"] is not None, a["id"]))


def get_adjustment(db, location_id, day_iso):
    """Database version of pick_adjustment(), for use inside the website."""
    rows = db.execute(
        """
        SELECT id, name, location_id, start_date, end_date, multiplier
        FROM pricing_adjustments
        WHERE ? BETWEEN start_date AND end_date
          AND (location_id IS NULL OR location_id = ?)
        """,
        (day_iso, location_id),
    ).fetchall()
    return pick_adjustment(rows, location_id, day_iso)


def subtotal_cents(rate_cents, hours, multiplier) -> int:
    """hourly rate × hours × holiday/event multiplier, rounded to the centavo."""
    return _round_cents(Decimal(rate_cents) * hours * Decimal(str(multiplier)))


def discount_cents(coupon, subtotal) -> int:
    """
    How much a coupon takes off. Never more than the subtotal, so the
    total can't go negative. This only does the maths; checking whether
    the customer may use the coupon (dates, use limits) happens elsewhere.
    """
    if coupon["discount_type"] == "percent":
        amount = _round_cents(Decimal(subtotal) * coupon["discount_value"] / 100)
        if coupon["max_discount_cents"] is not None:
            amount = min(amount, coupon["max_discount_cents"])
    else:  # 'fixed'
        amount = coupon["discount_value"]
    return min(amount, subtotal)


def booking_start(booking_date_iso, start_hour) -> datetime:
    return datetime.combine(date.fromisoformat(booking_date_iso), time(start_hour))


def refund_percent(start: datetime, cancelled_at: datetime, by_staff=False) -> int:
    """
    Cancellation policy:
      cancelled by staff (rain, repairs)  -> 100% back as credit, always
      24+ hours before the start          -> 100% back as credit
      less than 24 hours before           -> 50%  back as credit
      at or after the start               -> 0%   (the website hides the cancel button by then)
    """
    if by_staff:
        return 100
    if cancelled_at >= start:
        return 0
    if start - cancelled_at >= timedelta(hours=config.FULL_REFUND_NOTICE_HOURS):
        return 100
    return config.LATE_CANCEL_REFUND_PERCENT


def refund_cents(paid_cents, percent) -> int:
    return _round_cents(Decimal(paid_cents) * percent / 100)

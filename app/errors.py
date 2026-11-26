"""
Errors for rule violations, kept in their own module so booking.py and
coupons.py can both use them without importing each other.

Their messages are written for customers, so pages can show them as-is.
"""


class BookingError(Exception):
    """A booking request breaks a rule."""


class CouponError(BookingError):
    """A coupon can't be used. A BookingError too, so `except BookingError`
    catches both, while a page can still catch this one separately to show
    the message next to the coupon field."""

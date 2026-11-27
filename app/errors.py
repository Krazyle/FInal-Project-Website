"""
Errors for rule violations, kept in their own module so the service modules
(booking.py, coupons.py, credits.py, courts.py...) can share them without
importing each other.

Their messages are written for the person using the site, so pages can show
them as-is. Every one is a RuleError, so a page can catch them all with
`except RuleError`, or catch a specific one to show it next to a form field.
"""


class RuleError(Exception):
    """Something the site's rules don't allow."""


class BookingError(RuleError):
    """A booking, cancellation or check-in request breaks a rule."""


class CouponError(BookingError):
    """A coupon can't be used. A BookingError too, so `except BookingError`
    catches both, while a page can still catch this one separately to show
    the message next to the coupon field."""


class CreditError(RuleError):
    """Staff can't give this credit."""


class CourtError(RuleError):
    """A change to a court isn't allowed."""


class AccountError(RuleError):
    """An account change isn't allowed (staff accounts, profile changes)."""


class EventError(RuleError):
    """A holiday or local event (price change) can't be saved."""


class PaymentMethodError(RuleError):
    """Payment details can't be accepted (e.g. a card number that isn't valid)."""

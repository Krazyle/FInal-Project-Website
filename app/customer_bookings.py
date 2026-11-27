"""
A customer's own bookings, as they see them (Day 5).

Read-only. Step 4: one booking's receipt, for the confirmation page.
Step 5 adds the "my bookings" list.

Every function takes the customer and only returns THEIR bookings, so a
page can never show someone else's booking by changing the number in the
address.
"""
from .booking import get_booking


def receipt(db, user, booking_id):
    """
    One of the customer's bookings with how it was paid, or None if it
    doesn't exist or belongs to someone else:
      booking        get_booking() row (court, location, prices)
      credits_used_cents, charged_cents, payment_label, reference_no
    """
    booking = get_booking(db, booking_id)
    if booking is None or booking["user_id"] != user["id"]:
        return None
    # Credits spent are stored as a negative amount (see schema.sql).
    credits_used = -db.execute(
        """SELECT COALESCE(SUM(amount_cents), 0) FROM credit_transactions
           WHERE booking_id = ? AND reason = 'booking_payment'""",
        (booking_id,),
    ).fetchone()[0]
    payment = db.execute(
        """SELECT p.amount_cents, p.reference_no, m.display_label
           FROM payments p LEFT JOIN payment_methods m ON m.id = p.payment_method_id
           WHERE p.booking_id = ?""",
        (booking_id,),
    ).fetchone()
    return {
        "booking": booking,
        "credits_used_cents": credits_used,
        "charged_cents": payment["amount_cents"] if payment else 0,
        "payment_label": payment["display_label"] if payment else None,
        "reference_no": payment["reference_no"] if payment else None,
    }

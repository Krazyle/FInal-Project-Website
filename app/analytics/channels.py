"""
Channels: where bookings come from, and how they're paid.

Topic file: imports only `common` and `periods` (see PLAN.md).

Booking channels (for bookings played in the period):
  online           the customer booked it themselves
  counter_account  booked at the counter under the customer's own account
  walk_in          booked at the counter under the shared walk-in account
The three add up to total revenue (a test checks it).

Payment mix: how the money for those bookings was PAID: GCash, Maya,
card, cash at the counter, or credits. This is money paid, not revenue:
refunds go back as credit and aren't split by how the booking was paid,
so the mix adds up to what was paid (the bookings' totals), not to
revenue. Both are useful; they answer different questions.
"""
from .common import FROM_BOOKINGS_AND_OWNER, KEPT_REVENUE, PLAYED, rate, where

CHANNELS = ("online", "counter_account", "walk_in")
CHANNEL_LABELS = {"online": "Online", "counter_account": "Counter (own account)",
                  "walk_in": "Walk-in (no account)"}
METHODS = ("gcash", "maya", "card", "cash", "credits")
METHOD_LABELS = {"gcash": "GCash", "maya": "Maya", "card": "Card", "cash": "Cash",
                 "credits": "Credits"}

_CHANNEL_SQL = """(CASE WHEN b.created_by = b.user_id THEN 'online'
                        WHEN u.role = 'walk_in'       THEN 'walk_in'
                        ELSE 'counter_account' END)"""


def by_channel(db, period, location_id=None):
    """Bookings, played bookings and revenue per channel, with each one's share of revenue."""
    where_sql, params = where(period, location_id)
    found = {r["channel"]: r for r in db.execute(
        f"""SELECT {_CHANNEL_SQL} AS channel, COUNT(*) AS bookings,
                   SUM({PLAYED}) AS played_bookings, SUM({KEPT_REVENUE}) AS revenue_cents
            {FROM_BOOKINGS_AND_OWNER} {where_sql}
            GROUP BY channel""",
        params,
    )}
    total = sum(r["revenue_cents"] for r in found.values())
    result = []
    for ch in CHANNELS:
        r = found.get(ch)
        revenue = r["revenue_cents"] if r else 0
        result.append({"channel": ch, "label": CHANNEL_LABELS[ch],
                       "bookings": r["bookings"] if r else 0,
                       "played_bookings": r["played_bookings"] if r else 0,
                       "revenue_cents": revenue, "revenue_share": rate(revenue, total)})
    return result


def payment_mix(db, period, location_id=None):
    """How the bookings in the period were paid, per method, with shares."""
    where_sql, params = where(period, location_id)
    amounts = dict.fromkeys(METHODS, 0)
    for r in db.execute(
        f"""SELECT COALESCE(pm.provider, 'cash') AS method, SUM(p.amount_cents) AS amount
            {FROM_BOOKINGS_AND_OWNER}
            JOIN payments p ON p.booking_id = b.id
            LEFT JOIN payment_methods pm ON pm.id = p.payment_method_id
            {where_sql}
            GROUP BY method""",
        params,
    ):
        amounts[r["method"]] = r["amount"]
    amounts["credits"] = db.execute(
        f"""SELECT COALESCE(-SUM(ct.amount_cents), 0)
            {FROM_BOOKINGS_AND_OWNER}
            JOIN credit_transactions ct ON ct.booking_id = b.id AND ct.reason = 'booking_payment'
            {where_sql}""",
        params,
    ).fetchone()[0]
    total = sum(amounts.values())
    return {"total_paid_cents": total,
            "methods": [{"method": m, "label": METHOD_LABELS[m], "amount_cents": amounts[m],
                         "share": rate(amounts[m], total)} for m in METHODS]}


def report(db, period, location_id=None):
    """Every channels section for the dashboard."""
    return {"by_channel": by_channel(db, period, location_id),
            "payment_mix": payment_mix(db, period, location_id)}

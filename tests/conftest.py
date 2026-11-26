"""
Shared test setup.

Each test gets a brand-new database file in a temporary folder, with a
small, hand-made dataset (NOT the seed data), so every expected number in
a test can be worked out by hand. Nothing touches instance/courts.db.
(A file rather than an in-memory database, so a test can open a second
connection to it, like two people's requests at the same time.)

The pretend "now" is Thursday 26 Nov 2026, 10:00 AM, Manila time.
Booking functions take `now` as a parameter for exactly this reason:
tests give the same answer no matter when they're run.

Test data
  Alpha (location 1), open 6–22
    court 1  Tennis 1      outdoor  ₱500 weekday / ₱650 weekend
    court 2  Pickleball 1  indoor   ₱400 / ₱550
    court 3  Tennis 2      TURNED OFF on 1 Oct 2026 (history row by the admin)
  Bravo (location 2), open 6–22
  All courts opened 1 Jan 2026, 00:00.
    court 4  Pickleball 1  outdoor  ₱450 / ₱600
  Pricing adjustments on Mon 30 Nov 2026
    all locations: "Bonifacio Day" ×1.25
    Alpha only:    "Alpha Promo"   ×0.80   (location-specific wins at Alpha)
  Users
    1 admin, 2 Ana (verified), 3 Ben (verified),
    4 Cara (NOT verified), 5 the shared walk-in account, 6 front desk at Alpha,
    7 manager at Alpha, 8 manager at Bravo
  Payment methods
    Ana has GCash •••• 4567 (id 1, default). Ben has none.
"""
from datetime import datetime

import pytest

from app.db import connect, init_db

NOW = datetime(2026, 11, 26, 10, 0)
TS = "2026-11-01 09:00:00"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def db(db_path):
    conn = connect(db_path)
    init_db(conn)
    conn.executescript(f"""
        INSERT INTO locations (id, name, barangay, address, created_at) VALUES
            (1, 'Alpha', 'Poblacion', '1 Test St.', '{TS}'),
            (2, 'Bravo', 'Bel-Air',   '2 Test St.', '{TS}');
        INSERT INTO courts (id, location_id, name, sport, is_indoor,
                            weekday_rate_cents, weekend_rate_cents, is_active, created_at) VALUES
            (1, 1, 'Tennis 1',     'tennis',     0, 50000, 65000, 1, '2026-01-01 00:00:00'),
            (2, 1, 'Pickleball 1', 'pickleball', 1, 40000, 55000, 1, '2026-01-01 00:00:00'),
            (3, 1, 'Tennis 2',     'tennis',     0, 50000, 65000, 0, '2026-01-01 00:00:00'),
            (4, 2, 'Pickleball 1', 'pickleball', 0, 45000, 60000, 1, '2026-01-01 00:00:00');
        INSERT INTO users (id, email, password_hash, full_name, role, location_id,
                           email_verified_at, created_at) VALUES
            (1, 'admin@t.example', 'x', 'Admin', 'admin',      NULL, '{TS}', '{TS}'),
            (2, 'ana@t.example',   'x', 'Ana',   'customer',   NULL, '{TS}', '{TS}'),
            (3, 'ben@t.example',   'x', 'Ben',   'customer',   NULL, '{TS}', '{TS}'),
            (4, 'cara@t.example',  'x', 'Cara',  'customer',   NULL, NULL,   '{TS}'),
            (6, 'desk@t.example',  'x', 'Desk',  'front_desk', 1,    '{TS}', '{TS}'),
            (7, 'mgr.a@t.example', 'x', 'Mia',   'manager',    1,    '{TS}', '{TS}'),
            (8, 'mgr.b@t.example', 'x', 'Max',   'manager',    2,    '{TS}', '{TS}');
        INSERT INTO users (id, email, full_name, role, created_at) VALUES
            (5, 'walkin@t.example', 'Walk-in customer', 'walk_in', '{TS}');
        INSERT INTO pricing_adjustments (name, location_id, start_date, end_date,
                                         multiplier, created_by, created_at) VALUES
            ('Bonifacio Day', NULL, '2026-11-30', '2026-11-30', 1.25, 1, '{TS}'),
            ('Alpha Promo',   1,    '2026-11-30', '2026-11-30', 0.80, 1, '{TS}');
        INSERT INTO payment_methods (id, user_id, provider, display_label, is_default, created_at)
        VALUES (1, 2, 'gcash', 'GCash •••• 4567', 1, '{TS}');
        INSERT INTO court_status_changes (court_id, is_active, changed_at, changed_by, reason)
        VALUES (3, 0, '2026-10-01 00:00:00', 1, 'Resurfacing');
    """)
    yield conn
    conn.close()


def add_coupon(db, code="SAVE", discount_type="percent", value=10, **limits):
    """Insert a coupon. `limits` can set any other coupons column; returns its id."""
    columns = {"code": code, "discount_type": discount_type, "discount_value": value,
               "created_by": 1, "created_at": TS, **limits}
    eligible = columns.pop("eligible", [])
    names = ", ".join(columns)
    marks = ", ".join("?" for _ in columns)
    cur = db.execute(f"INSERT INTO coupons ({names}) VALUES ({marks})", list(columns.values()))
    for user_id in eligible:
        db.execute("INSERT INTO coupon_eligible_users VALUES (?, ?)", (cur.lastrowid, user_id))
    db.commit()
    return cur.lastrowid


def add_credit(db, user_id, amount_cents):
    """Give a customer credit (as a staff credit)."""
    db.execute(
        """INSERT INTO credit_transactions (user_id, amount_cents, reason, note, created_by, created_at)
           VALUES (?, ?, 'staff_credit', 'test credit', 1, ?)""",
        (user_id, amount_cents, TS),
    )
    db.commit()


def count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def add_booking(db, user_id, court_id, day, start, end, status="confirmed", coupon_id=None,
                created_by=None, total=50000, discount=0, refund_percent=100, created_at=TS,
                cancelled_at=TS, cancelled_by=None, cancel_source="customer", cancel_reason=None):
    """
    Insert a booking directly (bypassing the rules) to set up a test.
    Total is ₱500 unless given. created_by defaults to the customer (an
    online booking); pass a staff id for a counter booking. A cancelled test
    booking is cancelled by the customer unless cancelled_by / cancel_source
    say otherwise (staff need a cancel_reason), with refund_percent refunded.
    Returns the id.
    """
    if status == "cancelled":
        cancelled = (cancelled_at, cancelled_by or user_id, cancel_reason, cancel_source,
                     refund_percent)
    else:
        cancelled = (None,) * 5
    cur = db.execute(
        """INSERT INTO bookings (user_id, court_id, booking_date, start_hour, end_hour, status,
               hourly_rate_cents, subtotal_cents, coupon_id, discount_cents, total_cents,
               created_at, created_by, cancelled_at, cancelled_by, cancel_reason,
               cancel_source, refund_percent)
           VALUES (?, ?, ?, ?, ?, ?, 50000, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        # A discount needs a coupon (schema.sql enforces it): pass coupon_id with it.
        (user_id, court_id, day, start, end, status, total + discount, coupon_id, discount,
         total, created_at, created_by or user_id, *cancelled),
    )
    db.commit()
    return cur.lastrowid


def user(db, user_id):
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

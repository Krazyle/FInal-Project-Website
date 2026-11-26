"""
Shared test setup.

Each test gets a brand-new in-memory database with a small, hand-made
dataset (NOT the seed data), so every expected number in a test can be
worked out by hand. Nothing touches instance/courts.db.

The pretend "now" is Thursday 26 Nov 2026, 10:00 AM, Manila time.
Booking functions take `now` as a parameter for exactly this reason:
tests give the same answer no matter when they're run.

Test data
  Alpha (location 1), open 6–22
    court 1  Tennis 1      outdoor  ₱500 weekday / ₱650 weekend
    court 2  Pickleball 1  indoor   ₱400 / ₱550
    court 3  Tennis 2      TURNED OFF
  Bravo (location 2), open 6–22
    court 4  Pickleball 1  outdoor  ₱450 / ₱600
  Pricing adjustments on Mon 30 Nov 2026
    all locations: "Bonifacio Day" ×1.25
    Alpha only:    "Alpha Promo"   ×0.80   (location-specific wins at Alpha)
  Users
    1 admin, 2 Ana (verified), 3 Ben (verified),
    4 Cara (NOT verified), 5 the shared walk-in account, 6 front desk at Alpha
"""
from datetime import datetime

import pytest

from app.db import connect, init_db

NOW = datetime(2026, 11, 26, 10, 0)
TS = "2026-11-01 09:00:00"


@pytest.fixture
def db():
    conn = connect(":memory:")
    init_db(conn)
    conn.executescript(f"""
        INSERT INTO locations (id, name, barangay, address, created_at) VALUES
            (1, 'Alpha', 'Poblacion', '1 Test St.', '{TS}'),
            (2, 'Bravo', 'Bel-Air',   '2 Test St.', '{TS}');
        INSERT INTO courts (id, location_id, name, sport, is_indoor,
                            weekday_rate_cents, weekend_rate_cents, is_active) VALUES
            (1, 1, 'Tennis 1',     'tennis',     0, 50000, 65000, 1),
            (2, 1, 'Pickleball 1', 'pickleball', 1, 40000, 55000, 1),
            (3, 1, 'Tennis 2',     'tennis',     0, 50000, 65000, 0),
            (4, 2, 'Pickleball 1', 'pickleball', 0, 45000, 60000, 1);
        INSERT INTO users (id, email, password_hash, full_name, role, location_id,
                           email_verified_at, created_at) VALUES
            (1, 'admin@t.example', 'x', 'Admin', 'admin',      NULL, '{TS}', '{TS}'),
            (2, 'ana@t.example',   'x', 'Ana',   'customer',   NULL, '{TS}', '{TS}'),
            (3, 'ben@t.example',   'x', 'Ben',   'customer',   NULL, '{TS}', '{TS}'),
            (4, 'cara@t.example',  'x', 'Cara',  'customer',   NULL, NULL,   '{TS}'),
            (6, 'desk@t.example',  'x', 'Desk',  'front_desk', 1,    '{TS}', '{TS}');
        INSERT INTO users (id, email, full_name, role, created_at) VALUES
            (5, 'walkin@t.example', 'Walk-in customer', 'walk_in', '{TS}');
        INSERT INTO pricing_adjustments (name, location_id, start_date, end_date,
                                         multiplier, created_by, created_at) VALUES
            ('Bonifacio Day', NULL, '2026-11-30', '2026-11-30', 1.25, 1, '{TS}'),
            ('Alpha Promo',   1,    '2026-11-30', '2026-11-30', 0.80, 1, '{TS}');
    """)
    yield conn
    conn.close()


def add_booking(db, user_id, court_id, day, start, end, status="confirmed"):
    """Insert a booking directly (bypassing the rules) to set up a test."""
    cancelled = (TS, user_id) if status == "cancelled" else (None, None)
    db.execute(
        """INSERT INTO bookings (user_id, court_id, booking_date, start_hour, end_hour, status,
               hourly_rate_cents, subtotal_cents, total_cents, created_at, created_by,
               cancelled_at, cancelled_by)
           VALUES (?, ?, ?, ?, ?, ?, 50000, 50000, 50000, ?, ?, ?, ?)""",
        (user_id, court_id, day, start, end, status, TS, user_id, *cancelled),
    )


def user(db, user_id):
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

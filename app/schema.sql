-- =====================================================================
-- Court Rentals Makati — database schema (SQLite)
-- =====================================================================
-- Conventions used throughout:
--   * Money is stored as INTEGER centavos (₱150.50 -> 15050).
--     Floating-point numbers can't represent some decimals exactly
--     (0.1 + 0.2 != 0.3), which causes rounding errors when adding up money.
--     Whole-number centavos avoid this. Payment companies like Stripe do the same.
--   * Dates are TEXT in ISO format ('2026-11-24'), and timestamps are
--     TEXT 'YYYY-MM-DD HH:MM:SS' in Manila time. SQLite has no DATE type,
--     but its date functions (date(), strftime()) work on ISO text, and
--     ISO text also sorts correctly.
--   * Timestamps have NO default value. The hosting server's clock runs on
--     UTC, not Manila time, so Python always supplies the time (in Manila
--     time). Forgetting to supply it fails loudly instead of silently
--     saving a time that is 8 hours off.
--   * Booleans are INTEGER 0/1 (SQLite has no BOOLEAN type).
--   * A NULL location_id means "applies to ALL locations". This rule is
--     used for users (admins/customers), pricing adjustments and coupons.
--   * Foreign keys are only enforced if each connection runs
--     PRAGMA foreign_keys = ON; that is done in db.py.
-- =====================================================================

-- Drop in reverse dependency order so the script can rebuild the DB.
DROP TABLE IF EXISTS credit_transactions;
DROP TABLE IF EXISTS cash_refunds;
DROP TABLE IF EXISTS payments;
DROP TABLE IF EXISTS bookings;
DROP TABLE IF EXISTS coupon_changes;
DROP TABLE IF EXISTS coupon_eligible_users;
DROP TABLE IF EXISTS coupons;
DROP TABLE IF EXISTS pricing_adjustments;
DROP TABLE IF EXISTS payment_methods;
DROP TABLE IF EXISTS verification_requests;
DROP TABLE IF EXISTS court_status_changes;
DROP TABLE IF EXISTS court_changes;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS courts;
DROP TABLE IF EXISTS locations;


-- ---------------------------------------------------------------------
-- locations: the 10 branches.
-- open/close hours are per location even though all start as 6–22,
-- so one branch could change its hours without changing the code.
-- ---------------------------------------------------------------------
CREATE TABLE locations (
    id          INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL UNIQUE,
    barangay    TEXT    NOT NULL,
    address     TEXT    NOT NULL,
    open_hour   INTEGER NOT NULL DEFAULT 6  CHECK (open_hour  BETWEEN 0 AND 23),
    close_hour  INTEGER NOT NULL DEFAULT 22 CHECK (close_hour BETWEEN 1 AND 24),
    is_active   INTEGER NOT NULL DEFAULT 1  CHECK (is_active IN (0, 1)),
    created_at  TEXT    NOT NULL,
    CHECK (close_hour > open_hour)
);


-- ---------------------------------------------------------------------
-- courts: each location has at least 2 tennis + 2 pickleball courts
-- (the seed script makes sure of this; SQL can't easily require
-- a minimum number of rows).
-- Turning a court off (is_active = 0) cancels its upcoming bookings
-- with a 100% refund; that is done in Python.
-- is_active is the court's state NOW (fast to check when booking);
-- court_status_changes below is its state OVER TIME (for statistics).
-- Only courts.py changes them, always both in the same transaction, and
-- a test checks they agree.
-- created_at: when the court opened. Statistics count its hours from then,
-- so a court added later doesn't make past months look emptier.
-- ---------------------------------------------------------------------
CREATE TABLE courts (
    id                   INTEGER PRIMARY KEY,
    location_id          INTEGER NOT NULL REFERENCES locations(id),
    name                 TEXT    NOT NULL,              -- e.g. 'Tennis 1'
    sport                TEXT    NOT NULL CHECK (sport IN ('tennis', 'pickleball')),
    is_indoor            INTEGER NOT NULL DEFAULT 0 CHECK (is_indoor IN (0, 1)),
    weekday_rate_cents   INTEGER NOT NULL CHECK (weekday_rate_cents > 0),  -- per hour
    weekend_rate_cents   INTEGER NOT NULL CHECK (weekend_rate_cents > 0),  -- per hour
    is_active            INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at           TEXT    NOT NULL,
    UNIQUE (location_id, name)
);


-- ---------------------------------------------------------------------
-- users: every type of account in one table, told apart by `role`.
--   customer    signs up with an email OR a phone number (or both)
--   front_desk  belongs to one location
--   manager     belongs to one location
--   admin       whole business
--   walk_in     ONE shared account for walk-in customers without an
--               account. It can't log in (no password). Dashboards
--               count its bookings in revenue and utilization, but
--               leave it out of customer statistics.
-- A customer counts as verified once ANY contact (email or phone) is
-- verified; unverified customers can browse but not book.
-- Passwords are stored only as a hash (werkzeug.security), never plain text.
-- Nobody, not even an admin, can set another user's password.
-- ---------------------------------------------------------------------
CREATE TABLE users (
    id                 INTEGER PRIMARY KEY,
    email              TEXT    UNIQUE COLLATE NOCASE,
    phone              TEXT    UNIQUE,
    password_hash      TEXT,
    full_name          TEXT    NOT NULL,
    role               TEXT    NOT NULL
                       CHECK (role IN ('customer', 'front_desk', 'manager', 'admin', 'walk_in')),
    location_id        INTEGER REFERENCES locations(id),
    email_verified_at  TEXT,
    phone_verified_at  TEXT,
    is_active          INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at         TEXT    NOT NULL,
    CHECK (email IS NOT NULL OR phone IS NOT NULL),
    CHECK (email_verified_at IS NULL OR email IS NOT NULL),
    CHECK (phone_verified_at IS NULL OR phone IS NOT NULL),
    CHECK ((role = 'walk_in') = (password_hash IS NULL)),
    CHECK (
        (role IN ('front_desk', 'manager')           AND location_id IS NOT NULL) OR
        (role IN ('customer', 'admin', 'walk_in')    AND location_id IS NULL)
    )
);


-- ---------------------------------------------------------------------
-- court_changes: the log of every other change to a court (adding it,
-- renaming it, changing its prices): who, when, and each field's old and
-- new value as JSON, e.g. {"weekday_rate_cents": [50000, 55000]}.
-- Rows are only added. (Turning a court off and on is logged in
-- court_status_changes below, because the statistics read that one.)
-- ---------------------------------------------------------------------
CREATE TABLE court_changes (
    id          INTEGER PRIMARY KEY,
    court_id    INTEGER NOT NULL REFERENCES courts(id),
    action      TEXT    NOT NULL CHECK (action IN ('created', 'edited')),
    details     TEXT    NOT NULL,
    changed_by  INTEGER NOT NULL REFERENCES users(id),
    changed_at  TEXT    NOT NULL
);


-- ---------------------------------------------------------------------
-- court_status_changes: every time a court was turned off or back on,
-- by whom and why. Together with courts.created_at it tells the
-- statistics which hours each court was actually open, so a closure
-- doesn't look like empty courts, and utilization can't pass 100%.
-- A court with no rows here has been on since it was created.
-- ---------------------------------------------------------------------
CREATE TABLE court_status_changes (
    id          INTEGER PRIMARY KEY,
    court_id    INTEGER NOT NULL REFERENCES courts(id),
    is_active   INTEGER NOT NULL CHECK (is_active IN (0, 1)),   -- the state it changed TO
    changed_at  TEXT    NOT NULL,
    changed_by  INTEGER NOT NULL REFERENCES users(id),
    reason      TEXT,
    CHECK (is_active = 1 OR reason IS NOT NULL)                -- turning off needs a reason
);


-- ---------------------------------------------------------------------
-- verification_requests: the "sent" emails and text messages.
-- Nothing is actually sent. Each request is recorded here, and the user
-- types the demo code from config.py (DEMO_VERIFICATION_CODE).
-- A real system would generate a random code per request and store
-- only its hash.
--   purpose 'verify_email' / 'verify_phone'  -> after sign-up or adding a contact
--   purpose 'password_reset'                 -> "forgot password"
-- user_id is NULL when someone asks for a reset for an account that
-- doesn't exist. The page shows the same message either way, so it
-- doesn't reveal which emails/phones are registered.
-- ---------------------------------------------------------------------
CREATE TABLE verification_requests (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER REFERENCES users(id),
    channel      TEXT    NOT NULL CHECK (channel IN ('email', 'sms')),
    destination  TEXT    NOT NULL,                      -- the email or phone it was "sent" to
    purpose      TEXT    NOT NULL
                 CHECK (purpose IN ('verify_email', 'verify_phone', 'password_reset')),
    created_at   TEXT    NOT NULL,
    expires_at   TEXT    NOT NULL,
    used_at      TEXT,                                  -- when the code was entered
    CHECK (expires_at > created_at)
);


-- ---------------------------------------------------------------------
-- payment_methods: the customer's saved (mock) payment services.
-- We NEVER store card numbers. Only a display label like
-- 'GCash •••• 4821' is stored, which is what real apps show you.
-- Removing a method only sets is_active = 0, because old payments
-- still point to it.
-- Cash is not a saved method; see payments.
-- ---------------------------------------------------------------------
CREATE TABLE payment_methods (
    id             INTEGER PRIMARY KEY,
    user_id        INTEGER NOT NULL REFERENCES users(id),
    provider       TEXT    NOT NULL CHECK (provider IN ('gcash', 'maya', 'card')),
    display_label  TEXT    NOT NULL,
    is_default     INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at     TEXT    NOT NULL
);


-- ---------------------------------------------------------------------
-- pricing_adjustments: holidays (location_id NULL, admin-created) and
-- local events (location_id set, admin or that location's manager).
-- multiplier > 1 raises the price, < 1 discounts it, 0 makes it free.
-- If a location-specific row and an all-locations row both cover a
-- date, the location-specific row wins (handled in pricing.py).
-- Two rows of the SAME scope (two all-location holidays, or two events at
-- one location) may not overlap; events.py checks this.
-- ---------------------------------------------------------------------
CREATE TABLE pricing_adjustments (
    id           INTEGER PRIMARY KEY,
    name         TEXT    NOT NULL,                      -- 'Christmas Day', 'Bel-Air Open'
    location_id  INTEGER REFERENCES locations(id),      -- NULL = all locations
    start_date   TEXT    NOT NULL,
    end_date     TEXT    NOT NULL,
    multiplier   REAL    NOT NULL CHECK (multiplier >= 0),   -- 0 = free; no upper limit (decided)
    created_by   INTEGER NOT NULL REFERENCES users(id),
    created_at   TEXT    NOT NULL,
    CHECK (end_date >= start_date)
);


-- ---------------------------------------------------------------------
-- coupons: each limit is optional; NULL means "no limit".
--   discount_type 'percent' -> discount_value is 1–100 (percent)
--   discount_type 'fixed'   -> discount_value is centavos off
-- "First 20 customers" = max_total_uses 20.
-- Use counts are NOT stored here. They are counted from bookings
-- that used the coupon and are not cancelled, so a cancellation
-- automatically gives the use back.
-- ---------------------------------------------------------------------
CREATE TABLE coupons (
    id                     INTEGER PRIMARY KEY,
    code                   TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    description            TEXT,
    discount_type          TEXT    NOT NULL CHECK (discount_type IN ('percent', 'fixed')),
    discount_value         INTEGER NOT NULL CHECK (discount_value > 0),
    max_discount_cents     INTEGER CHECK (max_discount_cents > 0),   -- cap for percent coupons
    min_spend_cents        INTEGER CHECK (min_spend_cents > 0),
    location_id            INTEGER REFERENCES locations(id),         -- NULL = all locations
    valid_from             TEXT,
    valid_until            TEXT,
    max_total_uses         INTEGER CHECK (max_total_uses > 0),
    max_uses_per_customer  INTEGER CHECK (max_uses_per_customer > 0),
    is_active              INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_by             INTEGER NOT NULL REFERENCES users(id),
    created_at             TEXT    NOT NULL,
    CHECK (discount_type = 'fixed' OR discount_value <= 100),
    CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from)
);

-- If a coupon has ANY rows here, only these customers may use it.
-- No rows = anyone can use it.
CREATE TABLE coupon_eligible_users (
    coupon_id  INTEGER NOT NULL REFERENCES coupons(id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (coupon_id, user_id)
);

-- coupon_changes: the log of every change to a coupon. Coupons can be
-- edited at any time (decided for flexibility in emergencies), so this
-- records who did what and when, with each changed field's old and new
-- value as JSON, e.g. {"discount_value": [10, 20]}. Rows are only added.
--   action: created / edited / deactivated / reactivated / customers_changed
-- Bookings save their discount when made, so editing a coupon never
-- changes what anyone already paid.
CREATE TABLE coupon_changes (
    id          INTEGER PRIMARY KEY,
    coupon_id   INTEGER NOT NULL REFERENCES coupons(id),
    action      TEXT    NOT NULL
                CHECK (action IN ('created', 'edited', 'deactivated', 'reactivated', 'customers_changed')),
    details     TEXT    NOT NULL,                       -- JSON: {"field": [old, new], ...}
    changed_by  INTEGER NOT NULL REFERENCES users(id),
    changed_at  TEXT    NOT NULL
);


-- ---------------------------------------------------------------------
-- bookings: one row per reservation.
-- The price breakdown is saved AT BOOKING TIME. This is a record of what
-- was charged, not duplicated data: court rates and holidays can change
-- later, but this booking's price must not.
--   subtotal_cents = hourly rate × hours × multiplier
--   total_cents    = subtotal_cents − discount_cents   (what the customer owes)
-- How the total was paid is NOT stored here (no duplicates):
--   credit portion -> credit_transactions (reason 'booking_payment')
--   the rest       -> payments (saved method, or cash at the counter)
--
-- Who made it:   created_by = user_id when the customer booked online;
--                a front desk user when it was booked at the counter.
-- Walk-ins:      booked under the shared walk_in account, with the
--                person's name/phone saved in walk_in_name/walk_in_phone.
-- Cancellations: cancelled_by = who clicked cancel. cancel_source = WHY:
--                  'customer'            the customer cancelled it themselves
--                  'staff_for_customer'  staff cancelled it because the customer asked
--                  'business'            staff cancelled it for a business reason
--                                        (rain, repairs, court turned off, a mistake)
--                refund_percent = the share of the total that was refunded
--                (0–100). Managers and admins may set it to any value; the
--                rules in cancellations.py decide it otherwise. Staff must
--                always give a cancel_reason.
-- Check-in:      checked_in_at/by are cleared again if a check-in is undone.
--
-- Booking limits (max 3 hrs, max 2 upcoming, no double-booking) are
-- checked in Python, because the numbers live in config.py and SQLite
-- can't enforce "no overlapping time ranges" with a constraint.
-- ---------------------------------------------------------------------
CREATE TABLE bookings (
    id                  INTEGER PRIMARY KEY,
    user_id             INTEGER NOT NULL REFERENCES users(id),
    court_id            INTEGER NOT NULL REFERENCES courts(id),
    booking_date        TEXT    NOT NULL,
    start_hour          INTEGER NOT NULL CHECK (start_hour BETWEEN 0 AND 23),
    end_hour            INTEGER NOT NULL CHECK (end_hour   BETWEEN 1 AND 24),
    status              TEXT    NOT NULL DEFAULT 'confirmed'
                        CHECK (status IN ('confirmed', 'completed', 'cancelled', 'no_show')),

    hourly_rate_cents   INTEGER NOT NULL,                       -- rate used (weekday/weekend)
    multiplier          REAL    NOT NULL DEFAULT 1.0,           -- from pricing_adjustments
    subtotal_cents      INTEGER NOT NULL CHECK (subtotal_cents >= 0),
    coupon_id           INTEGER REFERENCES coupons(id),
    discount_cents      INTEGER NOT NULL DEFAULT 0 CHECK (discount_cents >= 0),
    total_cents         INTEGER NOT NULL CHECK (total_cents >= 0),

    walk_in_name        TEXT,
    walk_in_phone       TEXT,

    created_at          TEXT    NOT NULL,
    created_by          INTEGER NOT NULL REFERENCES users(id),
    cancelled_at        TEXT,
    cancelled_by        INTEGER REFERENCES users(id),
    cancel_reason       TEXT,
    cancel_source       TEXT CHECK (cancel_source IN ('customer', 'staff_for_customer', 'business')),
    refund_percent      INTEGER CHECK (refund_percent BETWEEN 0 AND 100),
    checked_in_at       TEXT,
    checked_in_by       INTEGER REFERENCES users(id),

    CHECK (end_hour > start_hour),
    CHECK (total_cents = subtotal_cents - discount_cents),
    CHECK (coupon_id IS NOT NULL OR discount_cents = 0),
    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancelled_by IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancel_source IS NOT NULL)),
    CHECK ((status = 'cancelled') = (refund_percent IS NOT NULL)),
    -- "cancelled by the customer" exactly when the customer clicked it
    CHECK (cancel_source IS NULL OR (cancel_source = 'customer') = (cancelled_by = user_id)),
    CHECK (cancelled_by IS NULL OR cancelled_by = user_id OR cancel_reason IS NOT NULL),
    CHECK ((checked_in_at IS NULL) = (checked_in_by IS NULL))
);


-- ---------------------------------------------------------------------
-- payments: the part of a booking NOT covered by credits.
--   paid online  -> payment_method_id is set (mock GCash/Maya/card)
--   paid in cash -> payment_method_id is NULL, received_by is the
--                   front desk user who took the cash
-- Only created when credits didn't cover the whole total.
-- Refunds go back as credit, never to the card or e-wallet. The one
-- exception is cash_refunds below. Either way, a payment never changes
-- after it is recorded.
-- ---------------------------------------------------------------------
CREATE TABLE payments (
    id                 INTEGER PRIMARY KEY,
    booking_id         INTEGER NOT NULL UNIQUE REFERENCES bookings(id),
    payment_method_id  INTEGER REFERENCES payment_methods(id),
    received_by        INTEGER REFERENCES users(id),
    amount_cents       INTEGER NOT NULL CHECK (amount_cents > 0),
    reference_no       TEXT    NOT NULL UNIQUE,                 -- fake gateway ref / receipt no.
    paid_at            TEXT    NOT NULL,
    CHECK ((payment_method_id IS NULL) = (received_by IS NOT NULL))
);


-- ---------------------------------------------------------------------
-- cash_refunds: cash handed back at the counter.
-- Only for bookings under the shared walk_in account, which staff
-- cancel when the booking was made by mistake. Credit can't be used
-- there, because credit on the shared account would belong to nobody.
-- At most one refund per booking. Revenue kept from a cancelled booking
-- = total − credit refunded − cash refunded.
-- ---------------------------------------------------------------------
CREATE TABLE cash_refunds (
    id            INTEGER PRIMARY KEY,
    booking_id    INTEGER NOT NULL UNIQUE REFERENCES bookings(id),
    amount_cents  INTEGER NOT NULL CHECK (amount_cents > 0),
    refunded_by   INTEGER NOT NULL REFERENCES users(id),        -- front desk / manager
    refunded_at   TEXT    NOT NULL
);


-- ---------------------------------------------------------------------
-- credit_transactions: a running record of every credit change.
-- A customer's balance = SUM(amount_cents) of their rows.
--   positive: credit added (cancellation refund, staff credit)
--   negative: credit spent (paying for a booking)
-- Rows are only ever added, never edited, so every balance can be traced.
-- Staff credits (managers and admins, no maximum) must say who gave
-- them and why. location_id records where they were given; it is NULL
-- for credits given by an admin for the whole business.
-- ---------------------------------------------------------------------
CREATE TABLE credit_transactions (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id),
    amount_cents  INTEGER NOT NULL CHECK (amount_cents <> 0),
    reason        TEXT    NOT NULL
                  CHECK (reason IN ('cancellation_refund', 'booking_payment', 'staff_credit')),
    booking_id    INTEGER REFERENCES bookings(id),
    location_id   INTEGER REFERENCES locations(id),
    note          TEXT,
    created_by    INTEGER REFERENCES users(id),
    created_at    TEXT    NOT NULL,
    CHECK (reason = 'staff_credit' OR booking_id IS NOT NULL),
    CHECK (reason <> 'staff_credit' OR (created_by IS NOT NULL AND note IS NOT NULL AND amount_cents > 0)),
    CHECK (reason <> 'booking_payment'     OR amount_cents < 0),
    CHECK (reason <> 'cancellation_refund' OR amount_cents > 0)
);


-- ---------------------------------------------------------------------
-- Indexes: speed up the lookups and dashboard queries we run most.
-- (Primary keys and UNIQUE columns already get an index automatically.)
-- ---------------------------------------------------------------------
CREATE INDEX idx_courts_location        ON courts(location_id);
CREATE INDEX idx_court_status_court     ON court_status_changes(court_id, changed_at);
CREATE INDEX idx_court_changes_court    ON court_changes(court_id, changed_at);
CREATE INDEX idx_coupon_changes_coupon  ON coupon_changes(coupon_id, changed_at);
CREATE INDEX idx_users_location         ON users(location_id);
CREATE INDEX idx_bookings_court_date    ON bookings(court_id, booking_date);  -- availability check
CREATE INDEX idx_bookings_date          ON bookings(booking_date);            -- dashboards, date search
-- "My bookings", and "has this customer played before?" for the customer
-- statistics (analytics/customers.py): one customer's bookings in date order.
-- It also does everything an index on user_id alone would, so there isn't one.
CREATE INDEX idx_bookings_user_date     ON bookings(user_id, booking_date, status);
CREATE INDEX idx_bookings_coupon        ON bookings(coupon_id);               -- coupon usage counts
-- Dashboard reports per court (analytics/revenue.by_court). It holds every
-- column those queries read, so SQLite answers from the index alone instead
-- of fetching ~90k booking rows one by one: a year's report went 474 ms -> 36 ms.
CREATE INDEX idx_bookings_court_report  ON bookings(court_id, booking_date, status, total_cents,
                                                    refund_percent, discount_cents, start_hour, end_hour);
CREATE INDEX idx_pricing_adj_dates      ON pricing_adjustments(start_date, end_date);
CREATE INDEX idx_credit_tx_user         ON credit_transactions(user_id);
CREATE INDEX idx_payment_methods_user   ON payment_methods(user_id);
CREATE INDEX idx_verification_user      ON verification_requests(user_id);

"""
App settings and business rules.

Every rule the business might change (booking limits, refund policy)
lives here, so changing a rule means editing one line, not hunting
through the code.

Flask loads every UPPERCASE name in this file into app.config.
Other modules (pricing.py, seed.py) import this file directly, so they
work without a running Flask app.

Times: everything is stored in Manila time (TIMEZONE below). The hosting
server's clock runs on UTC, so code must never rely on the server's
local time. Get the current time in Manila time instead.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "instance" / "courts.db"

# --- Flask settings -------------------------------------------------------
# SECRET_KEY signs the login session cookie. "dev" is fine for a local demo;
# a real deployment would set the SECRET_KEY environment variable.
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
DATABASE = str(DATABASE_PATH)
# Login cookie: not readable by JavaScript (Flask's default), and not sent
# along when another site posts to ours. On the live https site, set the
# environment variable SECURE_COOKIES=1 so it is only ever sent over https.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = os.environ.get("SECURE_COOKIES") == "1"

# --- Business -------------------------------------------------------------
BUSINESS_NAME = "Court Rentals Makati"
CURRENCY_SYMBOL = "₱"
TIMEZONE = "Asia/Manila"

# --- Accounts ------------------------------------------------------------
# No real emails or text messages are sent. Each "sent" code is recorded
# in verification_requests, and users type this demo code (listed in the
# README for graders). A real system would send a random code instead.
DEMO_VERIFICATION_CODE = "123456"
VERIFICATION_CODE_EXPIRY_MINUTES = 15
MIN_PASSWORD_LENGTH = 1        # only blocks empty passwords, for now

# --- Booking rules ----------------------------------------------------------
# Opening hours are stored per location in the database (default 6:00–22:00).
MAX_BOOKING_HOURS = 3          # longest single booking
MAX_UPCOMING_BOOKINGS = 2      # bookings a customer may hold at once
BOOKING_WINDOW_DAYS = 14       # how far ahead customers can book
WEEKEND_DAYS = (5, 6)          # Saturday, Sunday (Python: Monday = 0)

# Peak hours, for the statistics only (prices use weekday/weekend rates).
# (first hour, end hour): an hour counts as peak if first <= hour < end.
# A business decision: change here if the business defines peak differently.
PEAK_HOURS = {
    "weekday": (17, 22),       # 5 PM – 10 PM, after work
    "weekend": (7, 12),        # 7 AM – 12 PM, weekend mornings
}

# The Philippine rainy season (June–October), for the seasonal statistics.
# seed.py uses the same months, so the fake data and the statistics agree.
RAINY_MONTHS = (6, 7, 8, 9, 10)

# Front desk can check customers in from this many minutes before the
# start until the end of the slot, and undo a check-in until the slot ends.
CHECK_IN_OPENS_MINUTES_BEFORE = 30

# --- Cancellation rules -----------------------------------------------------
# These apply when the CUSTOMER cancels. When staff cancel (rain, repairs,
# or a court being turned off) the customer always gets 100% back.
# Cancel at least this many hours before the start -> 100% back as credit.
FULL_REFUND_NOTICE_HOURS = 24
# Cancel later than that (but before the start) -> this percent back as credit.
LATE_CANCEL_REFUND_PERCENT = 50

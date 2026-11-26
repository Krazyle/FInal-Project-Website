"""
Fill the database with realistic fake data for the demo.

    python seed.py        (DELETES and rebuilds instance/courts.db)

What it creates
  * 10 locations in Makati, each with 2–3 tennis and 2–5 pickleball courts
  * 1 admin, and per location: 1 manager + 2 front desk staff
  * ~2,000 customers who signed up with an email, a phone, or both
    (a few never verified), with saved mock payment methods
  * the shared walk-in account
  * verification and password-reset request history
  * Philippine holidays, local events at some locations, and coupons
  * 12 months of booking history plus the next 14 days of upcoming
    bookings: online and walk-in bookings, card/e-wallet and cash
    payments, customer and staff cancellations, credits, check-ins
    and no-shows

Patterns built into the data, so the dashboards have something to find
  * evenings and weekend mornings are the busiest hours
  * outdoor courts lose bookings in the rainy season (June–October)
  * pickleball demand grows over the year; tennis stays flat
  * Christmas, New Year and Holy Week are quiet; events and promos are busy
  * a small group of regular customers makes most of the bookings

The random generator uses a fixed seed, so every run produces the same
data (relative to today's date).

How bookings are made (two passes)
  1. Walk through every day, court and hour and decide whether a booking
     starts there. This places bookings without overlaps and sets their
     price, customer, status and timestamps.
  2. Replay every booking creation and cancellation in time order. Coupon
     use limits ("first 20") and credit balances depend on what happened
     BEFORE each moment, so they can only be worked out in time order.

Known simplification: the "max 2 upcoming bookings per customer" rule is
not applied to the generated history. It only changes which fake customer
gets a booking, not any dashboard totals. The website enforces it.
"""
import bisect
import itertools
import json
import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from werkzeug.security import generate_password_hash

from app import config, pricing, timeutil
from app import coupons as coupon_rules     # "coupons" is already a variable name in this file
from app import courts as court_rules       # "courts" too
from app.cancellations import SOURCE_NOTE
from app.db import connect, init_db
from app.timeutil import format_ts as ts

RANDOM_SEED = 42
HISTORY_DAYS = 365
NUM_CUSTOMERS = 2000
NUM_STAFF_CREDITS = 60
NUM_PASSWORD_RESETS = 150

# Every demo account uses this password (test value, see README.md).
DEMO_PASSWORD = "courts2026"
STAFF_EMAIL_DOMAIN = "courtrentals.example"   # .example is reserved for fake data
CUSTOMER_EMAIL_DOMAIN = "example.com"

# (location name, barangay, street address). Barangays and streets are real;
# the street numbers are made up. BGC is left out because it is now in Taguig.
LOCATIONS = [
    ("Poblacion",   "Poblacion",       "128 P. Burgos St."),
    ("Salcedo",     "Bel-Air",         "45 Tordesillas St., Salcedo Village"),
    ("Legaspi",     "San Lorenzo",     "210 V.A. Rufino St., Legaspi Village"),
    ("Urdaneta",    "Urdaneta",        "77 Sen. Gil Puyat Ave."),
    ("Magallanes",  "Magallanes",      "15 Paseo de Magallanes"),
    ("Dasmariñas",  "Dasmariñas",      "32 Arnaiz Ave."),
    ("San Antonio", "San Antonio",     "1450 Chino Roces Ave."),
    ("Palanan",     "Palanan",         "980 P. Ocampo St."),
    ("Guadalupe",   "Guadalupe Nuevo", "560 Kalayaan Ave."),
    ("Bangkal",     "Bangkal",         "301 Evangelista St."),
]

FIRST_NAMES = [
    "Juan", "Jose", "Mark", "John", "Paolo", "Miguel", "Gabriel", "Rafael", "Carlo", "Angelo",
    "Joshua", "Christian", "Kenneth", "Jerome", "Adrian", "Daniel", "Patrick", "Luis", "Marco",
    "Enzo", "Maria", "Ana", "Angela", "Kristine", "Patricia", "Camille", "Nicole", "Bea",
    "Andrea", "Sofia", "Isabel", "Katrina", "Jasmine", "Bianca", "Trisha", "Denise", "Erika",
    "Carmela", "Janelle", "Alyssa", "Ramon", "Eduardo", "Teresa", "Lourdes", "Rosario",
]
LAST_NAMES = [
    "Santos", "Reyes", "Cruz", "Bautista", "Ocampo", "Garcia", "Mendoza", "Torres", "Tomas",
    "Andrada", "Castillo", "Flores", "Villanueva", "Ramos", "Castro", "Rivera", "Aquino",
    "Navarro", "Salazar", "Mercado", "Dela Cruz", "Gonzales", "Lopez", "Hernandez", "Aguilar",
    "Pascual", "Domingo", "Soriano", "Fernandez", "Valdez", "Lim", "Tan", "Go", "Sy", "Chua",
    "Yap", "Uy", "Ong", "Manalo", "Dizon", "Del Rosario", "Panganiban", "Macaraeg", "Lacson",
]

# Chance that a booking STARTS at a free hour, by hour of day.
WEEKDAY_CURVE = {
    6: .45, 7: .50, 8: .35, 9: .20, 10: .15, 11: .15, 12: .15, 13: .15,
    14: .18, 15: .25, 16: .40, 17: .60, 18: .75, 19: .80, 20: .70, 21: .45,
}
WEEKEND_CURVE = {
    6: .60, 7: .70, 8: .70, 9: .60, 10: .45, 11: .35, 12: .25, 13: .25,
    14: .30, 15: .40, 16: .50, 17: .60, 18: .60, 19: .55, 20: .45, 21: .30,
}
# Chance of a 1-, 2- or 3-hour booking.
DURATION_WEIGHTS = {"tennis": (40, 45, 15), "pickleball": (50, 40, 10)}
RAINY_MONTHS = config.RAINY_MONTHS   # June to October, shared with the statistics

# Booking mix
WALK_IN_RATE = 0.08                 # share of already-started bookings made at the counter
WALK_IN_WITH_ACCOUNT_RATE = 0.25    # of those, share booked under the person's own account
CUSTOMER_CANCEL_RATE = {"past": 0.08, "upcoming": 0.05}
STAFF_CANCEL_RATE = 0.01            # rain / maintenance cancellations by managers
WALK_IN_MISTAKE_RATE = 0.01         # shared walk-in bookings cancelled as a mistake
VIA_FRONT_DESK_RATE = 0.15          # customer cancellations done by the front desk for them
MANAGER_GOODWILL_RATE = 0.2         # of those, a manager instead, refunding 100% anyway
NO_SHOW_RATE = 0.045

# How a holiday changes demand (not price). Family holidays are quiet.
QUIET_HOLIDAYS = {"Christmas Eve", "Christmas Day", "New Year's Eve", "New Year's Day"}
QUIET_DEMAND, HOLY_WEEK_DEMAND, OTHER_HOLIDAY_DEMAND = 0.5, 0.55, 1.2

# (location, event name, starts N days from today, length in days, price multiplier, demand effect)
LOCAL_EVENTS = [
    ("Poblacion", "Poblacion Night League",    -200, 14, 1.10, 1.25),
    ("Salcedo",   "Salcedo Pickleball Open",   -120,  3, 1.20, 1.50),
    ("Bangkal",   "Bangkal Anniversary Promo",  -60,  7, 0.80, 1.35),
    ("Legaspi",   "Legaspi Weekend Promo",        5,  4, 0.85, 1.20),
]

STAFF_CREDIT_NOTES = [
    "Goodwill credit for a court maintenance issue",
    "Lights went out during the booking",
    "Apology for double-booking at the counter",
    "Loyalty thank-you",
    "Compensation for a long wait at check-in",
]


# --- Small helpers -----------------------------------------------------------

def random_time_between(start, end):
    seconds = max(0, int((end - start).total_seconds()))
    return start + timedelta(seconds=random.randint(0, seconds))


def slug(text):
    return text.lower().replace("ñ", "n").replace(" ", "")


def pesos(amount):
    return amount * 100   # pesos -> centavos


_used_phones = set()


def random_phone():
    """A unique Philippine mobile number like 09171234567."""
    while True:
        phone = "09" + "".join(random.choices("0123456789", k=9))
        if phone not in _used_phones:
            _used_phones.add(phone)
            return phone


def random_name():
    return f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"


def easter_sunday(year):
    """Date of Easter (anonymous Gregorian algorithm). Holy Week moves every year."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


class CustomerPool:
    """
    Picks a random customer, weighted so regulars are picked more often,
    from only the customers who had already signed up at a given time.
    Customers are sorted by sign-up time, so "who had signed up by then"
    is a prefix of the list, found with a binary search (bisect).
    """

    def __init__(self, customers):
        self.customers = sorted(customers, key=lambda c: c["created"])
        self.signup_times = [c["created"] for c in self.customers]
        self.cumulative_weights = list(itertools.accumulate(c["weight"] for c in self.customers))

    def pick(self, signed_up_before):
        count = bisect.bisect_right(self.signup_times, signed_up_before)
        if count == 0:
            return None
        r = random.random() * self.cumulative_weights[count - 1]
        return self.customers[bisect.bisect_right(self.cumulative_weights, r, 0, count)]


class VerificationLog:
    """Collects verification_requests rows, inserted in one go at the end."""

    def __init__(self):
        self.rows = []

    def add(self, user_id, channel, destination, purpose, created, used=True):
        expires = created + timedelta(minutes=config.VERIFICATION_CODE_EXPIRY_MINUTES)
        used_at = created + timedelta(seconds=random.randint(30, 600)) if used else None
        self.rows.append((user_id, channel, destination, purpose,
                          ts(created), ts(expires), ts(used_at)))
        return used_at


# --- Steps that insert reference data --------------------------------------

def insert_locations(conn, created):
    locations = []
    for name, barangay, address in LOCATIONS:
        cur = conn.execute(
            "INSERT INTO locations (name, barangay, address, created_at) VALUES (?, ?, ?, ?)",
            (name, barangay, address, ts(created)),
        )
        locations.append({
            "id": cur.lastrowid, "name": name, "open_hour": 6, "close_hour": 22,
            "popularity": random.uniform(0.75, 1.2),
        })
    return locations


def _add_court(conn, location_id, name, sport, indoor, weekday_pesos, weekend_pesos, opened, admin_id):
    court = {
        "location_id": location_id, "name": name, "sport": sport, "is_indoor": int(indoor),
        "weekday_rate_cents": pesos(weekday_pesos), "weekend_rate_cents": pesos(weekend_pesos),
        "created_at": ts(opened),
    }
    cur = conn.execute(
        """INSERT INTO courts (location_id, name, sport, is_indoor,
                               weekday_rate_cents, weekend_rate_cents, created_at)
           VALUES (:location_id, :name, :sport, :is_indoor,
                   :weekday_rate_cents, :weekend_rate_cents, :created_at)""",
        court,
    )
    # The change log starts with the court being added (same format as courts.py).
    details = court_rules.creation_details({k: court[k] for k in court_rules.LOGGED_FIELDS})
    conn.execute(
        """INSERT INTO court_changes (court_id, action, details, changed_by, changed_at)
           VALUES (?, 'created', ?, ?, ?)""",
        (cur.lastrowid, json.dumps(details, ensure_ascii=False, sort_keys=True), admin_id, ts(opened)),
    )
    # Used by this script only: when the court exists, and when it was off.
    court.update(id=cur.lastrowid, opened=opened, closures=[])
    return court


def insert_courts(conn, locations, opened, admin_id):
    courts = []
    for loc in locations:
        counts = {"tennis": random.randint(2, 3), "pickleball": random.randint(2, 5)}
        for sport, count in counts.items():
            for number in range(1, count + 1):
                indoor = random.random() < (0.3 if sport == "tennis" else 0.45)
                weekday = random.choice([500, 550, 600, 650, 700] if sport == "tennis"
                                        else [400, 450, 500, 550, 600])
                if indoor:
                    weekday += 100
                weekend = weekday + random.choice([150, 200])
                courts.append(_add_court(conn, loc["id"], f"{sport.title()} {number}", sport,
                                         indoor, weekday, weekend, opened, admin_id))
    return courts


def add_new_court(conn, locations, courts, today, admin_id):
    """
    One court opened 120 days ago (pickleball's growth), so the statistics
    show a court that only counts from the day it opened.
    """
    loc = next(l for l in locations if l["name"] == "Bangkal")
    number = 1 + sum(1 for c in courts if c["location_id"] == loc["id"] and c["sport"] == "pickleball")
    opened = datetime.combine(today - timedelta(days=120), time(6))
    courts.append(_add_court(conn, loc["id"], f"Pickleball {number}", "pickleball", True, 550, 700,
                             opened, admin_id))


def add_court_closure(conn, locations, courts, staff, today):
    """
    One court closed for two weeks of resurfacing in the rainy season,
    turned off and back on by its location's manager (history rows written
    directly here, as courts.py would; no bookings exist in that time
    because place_bookings() skips closed hours).
    """
    loc = next(l for l in locations if l["name"] == "Salcedo")
    court = next(c for c in courts if c["location_id"] == loc["id"] and c["name"] == "Tennis 1")
    off = datetime.combine(today - timedelta(days=110), time(6))
    on = off + timedelta(days=14)
    manager = staff[loc["id"]]["manager"]
    conn.executemany(
        """INSERT INTO court_status_changes (court_id, is_active, changed_at, changed_by, reason)
           VALUES (?, ?, ?, ?, ?)""",
        [(court["id"], 0, ts(off), manager, "Resurfacing"),
         (court["id"], 1, ts(on), manager, "Resurfacing finished")],
    )
    court["closures"].append((off, on))


def court_open_at(court, moment):
    """True if the court existed and wasn't closed at `moment`."""
    return moment >= court["opened"] and not any(off <= moment < on for off, on in court["closures"])


def insert_staff(conn, locations, password_hash, created):
    """Returns (admin_id, walk_in_id, {location_id: {"manager": id, "front_desk": [ids]}})."""
    def add(email, role, location_id, name=None):
        cur = conn.execute(
            """INSERT INTO users (email, phone, password_hash, full_name, role, location_id,
                                  email_verified_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (email, random_phone(), password_hash, name or random_name(), role, location_id,
             ts(created), ts(created)),
        )
        return cur.lastrowid

    admin_id = add(f"admin@{STAFF_EMAIL_DOMAIN}", "admin", None)
    staff = {}
    for loc in locations:
        s = slug(loc["name"])
        staff[loc["id"]] = {
            "manager": add(f"manager.{s}@{STAFF_EMAIL_DOMAIN}", "manager", loc["id"]),
            "front_desk": [add(f"frontdesk{n}.{s}@{STAFF_EMAIL_DOMAIN}", "front_desk", loc["id"])
                           for n in (1, 2)],
        }

    # The shared walk-in account: no password (can't log in), no verification needed.
    cur = conn.execute(
        """INSERT INTO users (email, full_name, role, created_at)
           VALUES (?, 'Walk-in customer', 'walk_in', ?)""",
        (f"walkin@{STAFF_EMAIL_DOMAIN}", ts(created)),
    )
    return admin_id, cur.lastrowid, staff


def insert_customers(conn, locations, password_hash, window_start, now, verifications):
    """
    Sign-up mix: 60% email + phone, 25% email only, 15% phone only.
    The contact they signed up with is verified a few minutes later; the
    other one is verified later by 70% of them. 3% never verify, so they
    can't book (they are left out of the booking pools).
    """
    customers = []
    loc_ids = [loc["id"] for loc in locations]
    loc_weights = [loc["popularity"] for loc in locations]
    for n in range(1, NUM_CUSTOMERS + 1):
        first, last = random.choice(FIRST_NAMES), random.choice(LAST_NAMES)
        if random.random() < 0.3:
            # existing customers from before the 12-month window
            created = window_start - timedelta(days=random.uniform(1, 365))
        else:
            # sign-ups grow over time: random() ** 0.7 leans toward recent dates
            created = window_start + (now - window_start) * (random.random() ** 0.7)
        created = created.replace(microsecond=0)

        mix = random.random()
        email = f"{slug(first)}.{slug(last)}{n}@{CUSTOMER_EMAIL_DOMAIN}" if mix < 0.85 else None
        phone = random_phone() if mix < 0.60 or mix >= 0.85 else None
        signup_channel = "email" if email else "sms"
        verified = random.random() >= 0.03

        cur = conn.execute(
            """INSERT INTO users (email, phone, password_hash, full_name, role, created_at)
               VALUES (?, ?, ?, ?, 'customer', ?)""",
            (email, phone, password_hash, f"{first} {last}", ts(created)),
        )
        user_id = cur.lastrowid

        # the code "sent" at sign-up
        destination = email if signup_channel == "email" else phone
        purpose = "verify_email" if signup_channel == "email" else "verify_phone"
        if random.random() < 0.05:   # some let the first code expire and ask again
            verifications.add(user_id, signup_channel, destination, purpose, created, used=False)
            created_code = created + timedelta(minutes=20)
        else:
            created_code = created
        email_verified = phone_verified = None
        if verified:
            used_at = verifications.add(user_id, signup_channel, destination, purpose, created_code)
            if signup_channel == "email":
                email_verified = used_at
            else:
                phone_verified = used_at
            # the second contact, verified later by most
            if email and phone and random.random() < 0.7:
                later = min(created_code + timedelta(days=random.uniform(0, 30)), now)
                used_at = verifications.add(user_id, "sms", phone, "verify_phone", later)
                phone_verified = used_at
        else:
            verifications.add(user_id, signup_channel, destination, purpose, created_code, used=False)

        conn.execute(
            "UPDATE users SET email_verified_at = ?, phone_verified_at = ? WHERE id = ?",
            (ts(email_verified), ts(phone_verified), user_id),
        )
        customers.append({
            "id": user_id, "created": created, "email": email, "phone": phone,
            "verified_at": email_verified or phone_verified,
            "home_location": random.choices(loc_ids, weights=loc_weights)[0],
            # Pareto weights: most customers book rarely, a few book a lot
            "weight": min(random.paretovariate(1.3), 40),
        })
    return customers


def insert_password_resets(customers, window_start, now, verifications):
    """Some customers used "forgot password"; a few requests were for accounts that don't exist."""
    for _ in range(NUM_PASSWORD_RESETS):
        c = random.choice(customers)
        when = random_time_between(max(c["created"], window_start), now)
        channel, destination = ("email", c["email"]) if c["email"] else ("sms", c["phone"])
        verifications.add(c["id"], channel, destination, "password_reset", when,
                          used=random.random() < 0.8)
    for n in range(15):
        when = random_time_between(window_start, now)
        verifications.add(None, "email", f"unknown{n}@{CUSTOMER_EMAIL_DOMAIN}",
                          "password_reset", when, used=False)


def insert_payment_methods(conn, customers):
    """Every verified customer has a default method; 30% saved a second one,
    and some of those later removed it (is_active = 0)."""
    labels = {"gcash": "GCash", "maya": "Maya", "card": None}
    for c in customers:
        if not c["verified_at"]:
            continue
        count = 2 if random.random() < 0.3 else 1
        for i in range(count):
            provider = random.choices(["gcash", "maya", "card"], weights=[55, 20, 25])[0]
            brand = labels[provider] or random.choice(["Visa", "Mastercard"])
            label = f"{brand} •••• {random.randint(1000, 9999)}"
            removed = i == 1 and random.random() < 0.2   # only never-used second methods
            cur = conn.execute(
                """INSERT INTO payment_methods (user_id, provider, display_label, is_default,
                                                is_active, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (c["id"], provider, label, int(i == 0), int(not removed), ts(c["verified_at"])),
            )
            if i == 0:
                c["payment_method_id"] = cur.lastrowid


def holiday_list(first_day, last_day):
    """(name, start, end, price multiplier, demand effect) for holidays in the date range."""
    holidays = []
    for year in range(first_day.year, last_day.year + 1):
        fixed = [
            (1, 1, "New Year's Day", 1.25), (4, 9, "Araw ng Kagitingan", 1.25),
            (5, 1, "Labor Day", 1.25), (6, 12, "Independence Day", 1.25),
            (8, 21, "Ninoy Aquino Day", 1.15), (11, 1, "All Saints' Day", 1.15),
            (11, 30, "Bonifacio Day", 1.25), (12, 8, "Feast of the Immaculate Conception", 1.15),
            (12, 24, "Christmas Eve", 1.15), (12, 25, "Christmas Day", 1.25),
            (12, 30, "Rizal Day", 1.25), (12, 31, "New Year's Eve", 1.15),
        ]
        for month, day, name, multiplier in fixed:
            d = date(year, month, day)
            demand = QUIET_DEMAND if name in QUIET_HOLIDAYS else OTHER_HOLIDAY_DEMAND
            holidays.append((name, d, d, multiplier, demand))

        # National Heroes Day: last Monday of August
        heroes = date(year, 8, 31)
        heroes -= timedelta(days=heroes.weekday())
        holidays.append(("National Heroes Day", heroes, heroes, 1.25, OTHER_HOLIDAY_DEMAND))

        # Holy Week: Maundy Thursday to Black Saturday. Many people leave the
        # city, so it's a discount (0.85) to attract the ones who stay.
        easter = easter_sunday(year)
        holidays.append(("Holy Week", easter - timedelta(days=3), easter - timedelta(days=1),
                         0.85, HOLY_WEEK_DEMAND))

    return [h for h in holidays if h[2] >= first_day and h[1] <= last_day]


def insert_pricing_adjustments(conn, locations, admin_id, staff, first_day, last_day, today):
    """Returns adjustments as dicts, with an extra 'demand' key used only by this script."""
    loc_by_name = {loc["name"]: loc for loc in locations}
    rows = [(name, None, start, end, mult, demand, admin_id)
            for name, start, end, mult, demand in holiday_list(first_day, last_day)]
    for loc_name, name, offset, length, mult, demand in LOCAL_EVENTS:
        loc = loc_by_name[loc_name]
        start = today + timedelta(days=offset)
        rows.append((name, loc["id"], start, start + timedelta(days=length - 1),
                     mult, demand, staff[loc["id"]]["manager"]))

    adjustments = []
    for name, location_id, start, end, mult, demand, created_by in rows:
        created = datetime.combine(start - timedelta(days=30), time(9))
        cur = conn.execute(
            """INSERT INTO pricing_adjustments
                   (name, location_id, start_date, end_date, multiplier, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, location_id, start.isoformat(), end.isoformat(), mult, created_by, ts(created)),
        )
        adjustments.append({
            "id": cur.lastrowid, "name": name, "location_id": location_id,
            "start_date": start.isoformat(), "end_date": end.isoformat(),
            "multiplier": mult, "demand": demand,
        })
    return adjustments


def insert_coupons(conn, locations, admin_id, staff, customers, first_day, today):
    loc_by_name = {loc["name"]: loc for loc in locations}
    rainy_year = today.year if date(today.year, 6, 1) <= today else today.year - 1
    first20_start = first_day + timedelta(days=200)
    top_customers = sorted(customers, key=lambda c: c["weight"], reverse=True)[:30]

    def d(x):
        return x.isoformat() if x else None

    # code, description, type, value, max_discount, min_spend, location, from, until,
    # max total uses, max per customer, active, created_by, eligible customer ids
    specs = [
        ("WELCOME100", "₱100 off your first booking", "fixed", pesos(100), None, None,
         None, None, None, None, 1, 1, admin_id, []),
        ("RAINYDAYS", "20% off during the rainy season (max ₱250)", "percent", 20, pesos(250), None,
         None, date(rainy_year, 6, 1), date(rainy_year, 10, 31), None, 3, 1, admin_id, []),
        ("FIRST20", "50% off for the first 20 bookings (max ₱500)", "percent", 50, pesos(500), None,
         None, first20_start, first20_start + timedelta(days=30), 20, 1, 1, admin_id, []),
        ("HOLIDAY10", "10% off for the holidays", "percent", 10, None, None,
         None, date(first_day.year, 12, 1), date(first_day.year + 1, 1, 6), None, 2, 1, admin_id, []),
        ("VIPTHANKS", "25% off for our most loyal players", "percent", 25, None, None,
         None, None, None, None, 3, 1, admin_id, [c["id"] for c in top_customers]),
        ("POBLA15", "15% off at Poblacion", "percent", 15, None, None,
         loc_by_name["Poblacion"]["id"], today - timedelta(days=90), today - timedelta(days=30),
         None, 2, 1, staff[loc_by_name["Poblacion"]["id"]]["manager"], []),
        ("BANGKAL200", "₱200 off bookings of ₱1,000 or more at Bangkal", "fixed", pesos(200),
         None, pesos(1000), loc_by_name["Bangkal"]["id"], today - timedelta(days=150), None,
         None, None, 1, staff[loc_by_name["Bangkal"]["id"]]["manager"], []),
        ("SUMMER2025", "Old summer promo (turned off)", "percent", 30, None, None,
         None, None, None, None, None, 0, admin_id, []),
    ]

    coupons = []
    for (code, desc, dtype, value, max_disc, min_spend, loc_id, valid_from, valid_until,
         max_total, max_per_customer, active, created_by, eligible) in specs:
        created = datetime.combine((valid_from or first_day) - timedelta(days=7), time(10))
        cur = conn.execute(
            """INSERT INTO coupons (code, description, discount_type, discount_value,
                   max_discount_cents, min_spend_cents, location_id, valid_from, valid_until,
                   max_total_uses, max_uses_per_customer, is_active, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (code, desc, dtype, value, max_disc, min_spend, loc_id, d(valid_from), d(valid_until),
             max_total, max_per_customer, active, created_by, ts(created)),
        )
        conn.executemany(
            "INSERT INTO coupon_eligible_users (coupon_id, user_id) VALUES (?, ?)",
            [(cur.lastrowid, uid) for uid in eligible],
        )
        # The change log starts with the coupon's creation (same format as coupons.py).
        details = coupon_rules.creation_details({
            "code": code, "description": desc, "discount_type": dtype, "discount_value": value,
            "max_discount_cents": max_disc, "min_spend_cents": min_spend, "location_id": loc_id,
            "valid_from": d(valid_from), "valid_until": d(valid_until), "max_total_uses": max_total,
            "max_uses_per_customer": max_per_customer})
        if eligible:
            details["customers"] = [None, sorted(eligible)]
        log = [(cur.lastrowid, "created", json.dumps(details, ensure_ascii=False, sort_keys=True),
                created_by, ts(created))]
        if not active:
            log.append((cur.lastrowid, "deactivated",
                        json.dumps({"is_active": [1, 0], "reason": "Promo ended"}),
                        created_by, ts(created + timedelta(days=60))))
        conn.executemany(
            """INSERT INTO coupon_changes (coupon_id, action, details, changed_by, changed_at)
               VALUES (?, ?, ?, ?, ?)""",
            log,
        )
        coupons.append({
            "id": cur.lastrowid, "code": code, "discount_type": dtype, "discount_value": value,
            "max_discount_cents": max_disc, "min_spend_cents": min_spend, "location_id": loc_id,
            "valid_from": d(valid_from), "valid_until": d(valid_until),
            "max_total_uses": max_total, "max_uses_per_customer": max_per_customer,
            "is_active": active, "eligible": set(eligible),
        })
    return coupons


# --- Pass 1: place bookings ------------------------------------------------

def online_created_at(start, customer, now):
    """When an online booking was made. Most book 1–2 days ahead, never more than 14."""
    window = timedelta(days=config.BOOKING_WINDOW_DAYS)
    earliest = max(customer["verified_at"], start - window)
    if start > now:
        # upcoming booking: it must have been made before now
        if earliest > now:
            return None   # too far ahead to have been booked yet
        return random_time_between(max(earliest, now - timedelta(days=3)), now)
    lead = timedelta(hours=random.expovariate(1 / 36))
    lead = min(max(lead, timedelta(minutes=15)), window - timedelta(minutes=1))
    return max(start - lead, earliest)


def customer_cancel_time(created, start, now):
    """Most customer cancellations come early enough for a full refund; the rest are late."""
    latest = min(start - timedelta(minutes=1), now)
    full_refund_cutoff = start - timedelta(hours=config.FULL_REFUND_NOTICE_HOURS)
    if full_refund_cutoff > created and random.random() < 0.65:
        return random_time_between(created, min(full_refund_cutoff, latest))
    return random_time_between(max(created, min(full_refund_cutoff, latest)), latest)


def staff_cancel_reason(court, day):
    if not court["is_indoor"] and day.month in RAINY_MONTHS and random.random() < 0.7:
        return "Heavy rain: outdoor court closed"
    return random.choice(["Court maintenance", "Net and lights repair", "Private event at the venue"])


def place_bookings(courts, locations, pools, adjustments, staff, walk_in_id,
                   first_day, last_day, now):
    loc_by_id = {loc["id"]: loc for loc in locations}
    total_days = (last_day - first_day).days
    bookings = []

    for offset in range(total_days + 1):
        day = first_day + timedelta(days=offset)
        iso = day.isoformat()
        progress = offset / total_days                   # 0 at the start, 1 at the end
        curve = WEEKEND_CURVE if pricing.is_weekend(day) else WEEKDAY_CURVE
        rainy = day.month in RAINY_MONTHS
        days_ahead = (day - now.date()).days
        # Upcoming days fill up over time, so far-off days have fewer bookings so far.
        ahead_factor = 1.0 if days_ahead <= 0 else max(0.1, 1 - days_ahead / config.BOOKING_WINDOW_DAYS)
        daily_noise = {loc["id"]: random.uniform(0.85, 1.15) for loc in locations}
        adjustment = {loc["id"]: pricing.pick_adjustment(adjustments, loc["id"], iso)
                      for loc in locations}

        for court in courts:
            loc = loc_by_id[court["location_id"]]
            front_desk = staff[loc["id"]]["front_desk"]
            adj = adjustment[loc["id"]]
            multiplier = adj["multiplier"] if adj else 1.0
            factor = loc["popularity"] * daily_noise[loc["id"]] * ahead_factor
            factor *= adj["demand"] if adj else 1.0
            if court["sport"] == "pickleball":
                factor *= 0.75 + 0.45 * progress          # pickleball keeps growing
            if rainy:
                factor *= 1.1 if court["is_indoor"] else 0.6
            rate = pricing.hourly_rate(court, day)

            hour = loc["open_hour"]
            while hour < loc["close_hour"]:
                if not court_open_at(court, datetime.combine(day, time(hour))):
                    hour += 1                              # not built yet, or closed
                    continue
                chance = curve[hour] * factor
                if day.weekday() == 4 and hour >= 17:
                    chance *= 1.15                         # Friday nights
                if random.random() >= min(chance, 0.95):
                    hour += 1
                    continue

                hours = random.choices(range(1, config.MAX_BOOKING_HOURS + 1),
                                       weights=DURATION_WEIGHTS[court["sport"]])[0]
                hours = min(hours, loc["close_hour"] - hour)
                # don't run into a closure that starts partway through
                while hours > 1 and not court_open_at(court, datetime.combine(day, time(hour + hours - 1))):
                    hours -= 1
                start = datetime.combine(day, time(hour))
                end = start + timedelta(hours=hours)
                booking = {
                    "court_id": court["id"], "location_id": loc["id"],
                    "booking_date": iso, "start_hour": hour, "end_hour": hour + hours,
                    "start": start, "hourly_rate_cents": rate, "multiplier": multiplier,
                    "subtotal_cents": pricing.subtotal_cents(rate, hours, multiplier),
                    "coupon_id": None, "discount_cents": 0,
                    "walk_in_name": None, "walk_in_phone": None,
                    "cancelled_at": None, "cancelled_by": None, "cancel_reason": None,
                    "cancel_source": None, "refund_override": None,
                    "checked_in_at": None, "checked_in_by": None, "is_counter": False,
                }

                if start <= now and random.random() < WALK_IN_RATE:
                    # --- walk-in at the counter, today only, paid in cash ---
                    desk = random.choice(front_desk)
                    created = start - timedelta(minutes=random.randint(0, 90))
                    member = None
                    if random.random() < WALK_IN_WITH_ACCOUNT_RATE:
                        member = pools[loc["id"]].pick(created) or pools[None].pick(created)
                    if member:
                        booking["user_id"] = member["id"]
                    else:
                        booking.update(user_id=walk_in_id, walk_in_name=random_name(),
                                       walk_in_phone=random_phone())
                    booking.update(created_at=created, created_by=desk, is_counter=True,
                                   status="confirmed")
                    if not member and random.random() < WALK_IN_MISTAKE_RATE:
                        booking.update(status="cancelled", cancelled_by=desk,
                                       cancel_reason="Entered by mistake", cancel_source="business",
                                       cancelled_at=min(created + timedelta(minutes=random.randint(1, 10)), now))
                    else:
                        booking["checked_in_at"] = max(created, start - timedelta(minutes=random.randint(0, 10)))
                        booking["checked_in_by"] = desk
                        booking["status"] = "completed" if end <= now else "confirmed"
                else:
                    # --- booked online by a verified customer ---
                    pool = pools[loc["id"]] if random.random() < 0.8 else pools[None]
                    signed_up_by = start - timedelta(hours=1)
                    customer = pool.pick(signed_up_by) or pools[None].pick(signed_up_by)
                    created = online_created_at(start, customer, now) if customer else None
                    if created is None:
                        hour += 1
                        continue
                    booking.update(user_id=customer["id"], created_at=created,
                                   created_by=customer["id"], status="confirmed")

                    r = random.random()
                    cancel_rate = CUSTOMER_CANCEL_RATE["past" if start < now else "upcoming"]
                    if r < STAFF_CANCEL_RATE:
                        when = random_time_between(created, min(start - timedelta(minutes=30), now))
                        booking.update(status="cancelled", cancelled_at=max(when, created),
                                       cancelled_by=staff[loc["id"]]["manager"],
                                       cancel_reason=staff_cancel_reason(court, day),
                                       cancel_source="business")
                    elif r < STAFF_CANCEL_RATE + cancel_rate:
                        booking.update(status="cancelled",
                                       cancelled_at=customer_cancel_time(created, start, now))
                        if random.random() >= VIA_FRONT_DESK_RATE:
                            booking.update(cancelled_by=customer["id"], cancel_source="customer")
                        elif random.random() >= MANAGER_GOODWILL_RATE:
                            booking.update(cancelled_by=random.choice(front_desk),
                                           cancel_source="staff_for_customer",
                                           cancel_reason="Customer called to cancel")
                        else:   # a manager waives the late-cancellation cut
                            booking.update(cancelled_by=staff[loc["id"]]["manager"],
                                           cancel_source="staff_for_customer",
                                           cancel_reason="Goodwill: family emergency",
                                           refund_override=100)
                    elif end <= now:
                        booking["status"] = "no_show" if random.random() < NO_SHOW_RATE else "completed"

                    if start <= now and booking["status"] in ("completed", "confirmed"):
                        booking["checked_in_at"] = min(start + timedelta(minutes=random.randint(-15, 10)), now)
                        booking["checked_in_by"] = random.choice(front_desk)

                bookings.append(booking)
                hour += hours

    # IDs in creation order, the way AUTOINCREMENT would number them
    bookings.sort(key=lambda b: b["created_at"])
    for i, b in enumerate(bookings, start=1):
        b["id"] = i
    return bookings


# --- Pass 2: coupons, credits and payments in time order ---------------------

def coupon_applies(coupon, booking, uses, uses_by_customer):
    """Same checks the website will run when a coupon code is entered."""
    redeemed_on = booking["created_at"].date().isoformat()
    user = booking["user_id"]
    return (
        coupon["is_active"]
        and coupon["location_id"] in (None, booking["location_id"])
        and (coupon["valid_from"] is None or redeemed_on >= coupon["valid_from"])
        and (coupon["valid_until"] is None or redeemed_on <= coupon["valid_until"])
        and (coupon["min_spend_cents"] is None or booking["subtotal_cents"] >= coupon["min_spend_cents"])
        and (coupon["max_total_uses"] is None or uses[coupon["id"]] < coupon["max_total_uses"])
        and (coupon["max_uses_per_customer"] is None
             or uses_by_customer[coupon["id"], user] < coupon["max_uses_per_customer"])
        and (not coupon["eligible"] or user in coupon["eligible"])
    )


def choose_coupon(booking, coupons, uses, uses_by_customer, is_first_booking):
    usable = [c for c in coupons if coupon_applies(c, booking, uses, uses_by_customer)]
    welcome = next((c for c in usable if c["code"] == "WELCOME100"), None)
    if is_first_booking and welcome and random.random() < 0.6:
        return welcome
    others = [c for c in usable if c is not welcome]
    if others and random.random() < 0.15:
        return random.choice(others)
    return None


def settle_money(bookings, customers, coupons, admin_id, staff, walk_in_id, window_start, now):
    """Replays creations, cancellations and staff credits in time order."""
    customer_by_id = {c["id"]: c for c in customers}
    bookable = [c for c in customers if c["verified_at"]]
    events = []
    for b in bookings:
        events.append((b["created_at"], 0, "create", b))
        if b["cancelled_at"]:
            events.append((b["cancelled_at"], 1, "cancel", b))
    for _ in range(NUM_STAFF_CREDITS):
        c = random.choice(bookable)
        when = random_time_between(max(c["verified_at"], window_start), now)
        if random.random() < 0.7:   # a manager, at their own location
            location_id = random.choice(list(staff))
            given_by = staff[location_id]["manager"]
        else:                       # the admin, for the whole business
            location_id, given_by = None, admin_id
        events.append((when, 2, "staff_credit", {
            "user_id": c["id"], "amount": pesos(random.choice([100, 150, 200, 300, 500])),
            "location_id": location_id, "created_by": given_by,
        }))
    events.sort(key=lambda e: (e[0], e[1]))

    balance = defaultdict(int)
    uses = defaultdict(int)
    uses_by_customer = defaultdict(int)
    bookings_made = defaultdict(int)
    payments, credits, cash_refunds = [], [], []

    for when, _, kind, item in events:
        user = item["user_id"]
        if kind == "create":
            b = item
            shared_walk_in = user == walk_in_id
            # walk-ins under the shared account can't use coupons
            if not shared_walk_in:
                coupon = choose_coupon(b, coupons, uses, uses_by_customer, bookings_made[user] == 0)
                if coupon:
                    b["coupon_id"] = coupon["id"]
                    b["discount_cents"] = pricing.discount_cents(coupon, b["subtotal_cents"])
                    uses[coupon["id"]] += 1
                    uses_by_customer[coupon["id"], user] += 1
            b["total_cents"] = b["subtotal_cents"] - b["discount_cents"]
            bookings_made[user] += 1

            # credits first (never for the shared account), then the rest
            from_credit = 0 if shared_walk_in else min(balance[user], b["total_cents"])
            if from_credit:
                balance[user] -= from_credit
                credits.append((user, -from_credit, "booking_payment", b["id"], None, None,
                                None, ts(when)))
            rest = b["total_cents"] - from_credit
            if rest and b["is_counter"]:      # cash at the counter
                payments.append((b["id"], None, b["created_by"], rest,
                                 f"CASH-{b['id']:08d}", ts(when)))
            elif rest:                         # the customer's saved method
                payments.append((b["id"], customer_by_id[user]["payment_method_id"], None, rest,
                                 f"MOCK-{b['id']:08d}", ts(when)))

        elif kind == "cancel":
            b = item
            if b["coupon_id"]:   # a cancelled booking gives the coupon use back
                uses[b["coupon_id"]] -= 1
                uses_by_customer[b["coupon_id"], user] -= 1
            # Same refund rules as app/cancellations.py
            rule = 100 if b["cancel_source"] == "business" else pricing.refund_percent(b["start"], when)
            percent = rule if b["refund_override"] is None else b["refund_override"]
            b["refund_percent"] = percent
            refund = pricing.refund_cents(b["total_cents"], percent)
            if not refund:
                continue
            if user == walk_in_id:
                # shared walk-in account: the cash is handed back, no credit
                cash_refunds.append((b["id"], refund, b["cancelled_by"], ts(when)))
                continue
            balance[user] += refund
            note = f"{percent}% refund{SOURCE_NOTE[b['cancel_source']]}"
            if percent != rule:
                note += f", set by the manager (rule: {rule}%)"
            credits.append((user, refund, "cancellation_refund", b["id"], b["location_id"],
                            note, b["cancelled_by"], ts(when)))

        else:  # staff_credit
            balance[user] += item["amount"]
            credits.append((user, item["amount"], "staff_credit", None, item["location_id"],
                            random.choice(STAFF_CREDIT_NOTES), item["created_by"], ts(when)))

    return payments, credits, cash_refunds


def insert_bookings(conn, bookings, payments, credits, cash_refunds):
    conn.executemany(
        """INSERT INTO bookings (id, user_id, court_id, booking_date, start_hour, end_hour, status,
               hourly_rate_cents, multiplier, subtotal_cents, coupon_id, discount_cents, total_cents,
               walk_in_name, walk_in_phone, created_at, created_by, cancelled_at, cancelled_by,
               cancel_reason, cancel_source, refund_percent, checked_in_at, checked_in_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [(b["id"], b["user_id"], b["court_id"], b["booking_date"], b["start_hour"], b["end_hour"],
          b["status"], b["hourly_rate_cents"], b["multiplier"], b["subtotal_cents"], b["coupon_id"],
          b["discount_cents"], b["total_cents"], b["walk_in_name"], b["walk_in_phone"],
          ts(b["created_at"]), b["created_by"], ts(b["cancelled_at"]), b["cancelled_by"],
          b["cancel_reason"], b["cancel_source"], b.get("refund_percent"),
          ts(b["checked_in_at"]), b["checked_in_by"]) for b in bookings],
    )
    conn.executemany(
        """INSERT INTO payments (booking_id, payment_method_id, received_by, amount_cents,
               reference_no, paid_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        payments,
    )
    conn.executemany(
        """INSERT INTO cash_refunds (booking_id, amount_cents, refunded_by, refunded_at)
           VALUES (?, ?, ?, ?)""",
        cash_refunds,
    )
    conn.executemany(
        """INSERT INTO credit_transactions (user_id, amount_cents, reason, booking_id, location_id,
               note, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        credits,
    )


# --- Main ---------------------------------------------------------------------

def main():
    random.seed(RANDOM_SEED)
    now = timeutil.now()
    today = now.date()
    first_day = today - timedelta(days=HISTORY_DAYS)
    last_day = today + timedelta(days=config.BOOKING_WINDOW_DAYS)
    window_start = datetime.combine(first_day, time(0))
    business_opened = window_start - timedelta(days=400)

    config.DATABASE_PATH.parent.mkdir(exist_ok=True)
    conn = connect(config.DATABASE_PATH)
    init_db(conn)
    print(f"Rebuilding {config.DATABASE_PATH} with data from {first_day} to {last_day}...")

    # Hashing is deliberately slow, so hash the shared demo password once.
    password_hash = generate_password_hash(DEMO_PASSWORD)
    verifications = VerificationLog()

    with conn:   # one transaction: much faster, and all-or-nothing
        locations = insert_locations(conn, business_opened)
        # Staff first: the admin is recorded as the one who added the courts.
        admin_id, walk_in_id, staff = insert_staff(conn, locations, password_hash, business_opened)
        courts = insert_courts(conn, locations, business_opened, admin_id)
        add_new_court(conn, locations, courts, today, admin_id)
        add_court_closure(conn, locations, courts, staff, today)
        customers = insert_customers(conn, locations, password_hash, window_start, now, verifications)
        insert_password_resets(customers, window_start, now, verifications)
        insert_payment_methods(conn, customers)
        adjustments = insert_pricing_adjustments(conn, locations, admin_id, staff,
                                                 first_day, last_day, today)
        coupons = insert_coupons(conn, locations, admin_id, staff, customers, first_day, today)

        # Only verified customers can book. Pools pick by verification time.
        bookable = [dict(c, created=c["verified_at"]) for c in customers if c["verified_at"]]
        pools = {loc["id"]: CustomerPool([c for c in bookable if c["home_location"] == loc["id"]])
                 for loc in locations}
        pools[None] = CustomerPool(bookable)   # any customer, for the 20% who travel

        bookings = place_bookings(courts, locations, pools, adjustments, staff, walk_in_id,
                                  first_day, last_day, now)
        payments, credits, cash_refunds = settle_money(bookings, customers, coupons, admin_id,
                                                       staff, walk_in_id, window_start, now)
        insert_bookings(conn, bookings, payments, credits, cash_refunds)
        conn.executemany(
            """INSERT INTO verification_requests (user_id, channel, destination, purpose,
                   created_at, expires_at, used_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            verifications.rows,
        )

    for table in ("locations", "courts", "court_status_changes", "users", "verification_requests",
                  "payment_methods",
                  "pricing_adjustments", "coupons", "bookings", "payments", "cash_refunds",
                  "credit_transactions"):
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<22}{count:>8,}")
    conn.close()
    print("Done.")


if __name__ == "__main__":
    main()

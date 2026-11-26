"""
CSV export of the dashboard data.

The TOP layer of the analytics package (see PLAN.md): the only file that may
use the topic files, because it exports their results. Nothing imports it
except the pages.

Two kinds of export:
  * section tables: the rows behind one dashboard section (SECTIONS below)
  * raw bookings:   one row per booking, for analysis in Excel or Jupyter

How values are written (agreed for Day 4 step 5):
  * money: pesos with two decimals and no ₱ sign ("1500.50"), so Excel
    reads them as numbers. Converted from centavos with integer maths
    (// and %), never with floats, so the text is exact.
  * rates: decimals ("0.4213" = 42.13%)
  * dates and times: ISO ("2026-11-26", "2026-11-26 18:00:00")
  * customers: ID only. No names, emails or phone numbers, so a shared
    file can't leak personal details. Staff names do appear (staff credits).

Two safety measures:
  * the file starts with a UTF-8 "BOM" marker, otherwise Excel on Windows
    shows "Dasmariñas" as "DasmariÃ±as"
  * CSV/formula injection: a text value starting with = + - @ (or a tab or
    carriage return) could be run as a formula when the file is opened in
    Excel. Such values get a leading ' so Excel shows them as plain text.
    Only text is changed; numbers we format (like "-20.50") are left alone.

Files are produced as a generator of lines, so the page can stream a large
export (a year of raw bookings is ~90,000 rows) without holding it all in
memory on the single-worker server.
"""
import csv
import io

from . import channels, customers, locations, losses, promotions, revenue, trends, utilization
from .common import FROM_BOOKINGS, IS_ONLINE, KEPT_REVENUE, REFUND_SQL, WEEKDAY_SQL, where

BOM = "﻿"
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class ExportError(ValueError):
    """An export that can't be made (unknown section, or admin-only)."""


# --- Formatting one value -------------------------------------------------------------

def money(cents):
    """150050 -> '1500.50', -2050 -> '-20.50', None -> ''. Integer maths only."""
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    pesos, centavos = divmod(abs(int(cents)), 100)
    return f"{sign}{pesos}.{centavos:02d}"


def decimal_rate(value):
    """0.421337 -> '0.4213', None -> ''."""
    return "" if value is None else f"{value:.4f}"


def safe_text(value):
    """Text for a CSV cell, with a leading ' if Excel could treat it as a formula."""
    if value is None:
        return ""
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


FORMATTERS = {
    "text": safe_text,
    "int": lambda v: "" if v is None else str(int(v)),
    "money": money,
    "rate": decimal_rate,
    "number": lambda v: "" if v is None else str(v),      # e.g. a multiplier like 1.25
}


def csv_lines(columns, rows):
    """
    Yield the CSV file line by line: the BOM and header first, then one line
    per row. columns: [(header, key, kind)], kind is a FORMATTERS key.
    rows: dicts (or sqlite rows) with those keys; can be a generator.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")     # \r\n: what Excel expects

    def line(values):
        buffer.seek(0)
        buffer.truncate()
        writer.writerow(values)
        return buffer.getvalue()

    yield BOM + line([header for header, _, _ in columns])
    for row in rows:
        yield line([FORMATTERS[kind](row[key]) for _, key, kind in columns])


# --- Section exports -------------------------------------------------------------------

def _heatmap_rows(db, period, location_id):
    for row in utilization.heatmap(db, period, location_id):
        for cell in row["cells"]:
            yield dict(cell, day=row["day"])


def _season_rows(db, period, location_id):
    return trends.seasons(db, period, location_id)["rows"]


def _locations(db, period, location_id):
    if location_id is not None:
        raise ExportError("The location comparison is for the whole business only.")
    return locations.compare(db, period)


# name: (title, function giving rows, columns). Customers appear by ID only.
SECTIONS = {
    "revenue_by_day": ("Revenue by day", lambda db, p, loc: revenue.over_time(db, p, loc, "day"),
        [("date", "bucket", "text"), ("tennis", "tennis_cents", "money"),
         ("pickleball", "pickleball_cents", "money"), ("revenue", "revenue_cents", "money")]),
    "revenue_by_court": ("Revenue by court", revenue.by_court,
        [("location", "location_name", "text"), ("court", "court_name", "text"), ("sport", "sport", "text"),
         ("indoor", "is_indoor", "int"), ("revenue", "revenue_cents", "money"),
         ("played_bookings", "played_bookings", "int")]),
    "utilization_by_day": ("Utilization by day", lambda db, p, loc: utilization.over_time(db, p, loc, "day"),
        [("date", "bucket", "text"), ("open_hours", "open_hours", "int"),
         ("occupied_hours", "occupied_hours", "int"), ("occupancy_rate", "occupancy_rate", "rate")]),
    "utilization_by_court": ("Utilization by court", utilization.by_court,
        [("location", "location_name", "text"), ("court", "court_name", "text"), ("sport", "sport", "text"),
         ("indoor", "is_indoor", "int"), ("open_hours", "open_hours", "int"),
         ("occupied_hours", "occupied_hours", "int"), ("attended_hours", "attended_hours", "int"),
         ("occupancy_rate", "occupancy_rate", "rate")]),
    "heatmap": ("Busy hours (weekday × hour)", _heatmap_rows,
        [("day", "day", "text"), ("hour", "hour", "int"), ("open_hours", "open", "int"),
         ("occupied_hours", "occupied", "int"), ("occupancy_rate", "rate", "rate"), ("peak", "is_peak", "int")]),
    "top_spenders": ("Top customers", lambda db, p, loc: customers.top_spenders(db, p, loc, limit=100),
        [("customer_id", "user_id", "int"), ("played_bookings", "played_bookings", "int"),
         ("spend", "spend_cents", "money"), ("last_played", "last_played", "text")]),
    "cancellations_by_cause": ("Cancellations by cause", losses.by_source,
        [("cause", "label", "text"), ("cancellations", "cancellations", "int"),
         ("refunded", "refunded_cents", "money"), ("avg_refund_percent", "avg_refund_percent", "number")]),
    "business_reasons": ("Business cancellation reasons", lambda db, p, loc: losses.business_reasons(db, p, loc, 50),
        [("reason", "reason", "text"), ("cancellations", "cancellations", "int"),
         ("refunded", "refunded_cents", "money")]),
    "coupons": ("Coupons", promotions.coupons,
        [("code", "code", "text"), ("uses", "uses", "int"), ("discount", "discount_cents", "money"),
         ("revenue", "revenue_cents", "money"), ("new_customers", "new_customers", "int")]),
    "staff_credits": ("Staff credits", promotions.staff_credits,
        [("staff", "staff_name", "text"), ("role", "role", "text"), ("location", "location_name", "text"),
         ("credits", "credits", "int"), ("amount", "amount_cents", "money")]),
    "channels": ("Booking channels", channels.by_channel,
        [("channel", "label", "text"), ("bookings", "bookings", "int"),
         ("played_bookings", "played_bookings", "int"), ("revenue", "revenue_cents", "money"),
         ("revenue_share", "revenue_share", "rate")]),
    "payment_mix": ("How bookings were paid", lambda db, p, loc: channels.payment_mix(db, p, loc)["methods"],
        [("method", "label", "text"), ("amount", "amount_cents", "money"), ("share", "share", "rate")]),
    "seasons": ("Rainy vs dry season", _season_rows,
        [("season", "season", "text"), ("setting", "setting", "text"), ("open_hours", "open_hours", "int"),
         ("occupied_hours", "occupied_hours", "int"), ("occupancy_rate", "occupancy_rate", "rate"),
         ("revenue", "revenue_cents", "money")]),
    "locations": ("Location comparison (whole business)", _locations,
        [("location", "name", "text"), ("revenue", "revenue_cents", "money"),
         ("revenue_share", "revenue_share", "rate"), ("played_bookings", "played_bookings", "int"),
         ("avg_booking", "avg_booking_cents", "money"), ("occupancy_rate", "occupancy_rate", "rate"),
         ("active_customers", "active_customers", "int"), ("cancellation_rate", "cancellation_rate", "rate"),
         ("no_show_rate", "no_show_rate", "rate")]),
}


def section_csv(db, name, period, location_id=None):
    """Lines of the CSV for one dashboard section."""
    if name not in SECTIONS:
        raise ExportError("Unknown export.")
    _, rows_for, columns = SECTIONS[name]
    return csv_lines(columns, rows_for(db, period, location_id))


# --- Raw bookings ------------------------------------------------------------------------

BOOKING_COLUMNS = [
    ("booking_id", "booking_id", "int"),
    ("booking_date", "booking_date", "text"),
    ("weekday", "weekday", "text"),
    ("start_hour", "start_hour", "int"),
    ("end_hour", "end_hour", "int"),
    ("hours", "hours", "int"),
    ("location", "location", "text"),
    ("court", "court", "text"),
    ("sport", "sport", "text"),
    ("indoor", "is_indoor", "int"),
    ("status", "status", "text"),
    ("channel", "channel", "text"),
    ("customer_id", "customer_id", "int"),           # empty for the shared walk-in account
    ("created_at", "created_at", "text"),
    ("booked_hours_ahead", "booked_hours_ahead", "number"),
    ("subtotal", "subtotal_cents", "money"),
    ("price_multiplier", "multiplier", "number"),
    ("coupon_code", "coupon_code", "text"),
    ("discount", "discount_cents", "money"),
    ("total", "total_cents", "money"),
    ("cancel_cause", "cancel_source", "text"),
    ("cancel_reason", "cancel_reason", "text"),
    ("cancelled_at", "cancelled_at", "text"),
    ("refund_percent", "refund_percent", "int"),
    ("refunded", "refunded_cents", "money"),
    ("revenue", "revenue_cents", "money"),            # what this booking adds to revenue
    ("checked_in", "checked_in", "int"),
]


def booking_rows(db, period, location_id=None):
    """
    One dict per booking played (scheduled) in the period, oldest first.
    The revenue and refunded columns use the same rules as the dashboards,
    so summing them in Excel gives the dashboards' totals. Read row by row
    from the database (a generator), never all at once.
    """
    where_sql, params = where(period, location_id)
    cursor = db.execute(
        f"""
        SELECT b.id AS booking_id, b.booking_date, {WEEKDAY_SQL} AS weekday_number,
               b.start_hour, b.end_hour, b.end_hour - b.start_hour AS hours,
               l.name AS location, c.name AS court, c.sport, c.is_indoor, b.status,
               {channels.CHANNEL_SQL} AS channel,
               CASE WHEN u.role = 'customer' THEN b.user_id END AS customer_id,
               b.created_at,
               ROUND((julianday(b.booking_date || ' ' || printf('%02d:00:00', b.start_hour))
                      - julianday(b.created_at)) * 24, 1) AS booked_hours_ahead,
               b.subtotal_cents, b.multiplier, cp.code AS coupon_code, b.discount_cents,
               b.total_cents, b.cancel_source, b.cancel_reason, b.cancelled_at, b.refund_percent,
               CASE WHEN b.status = 'cancelled' THEN {REFUND_SQL} END AS refunded_cents,
               {KEPT_REVENUE} AS revenue_cents,
               b.checked_in_at IS NOT NULL AS checked_in
        {FROM_BOOKINGS}
        JOIN locations l ON l.id = c.location_id
        JOIN users u     ON u.id = b.user_id
        LEFT JOIN coupons cp ON cp.id = b.coupon_id
        {where_sql}
        ORDER BY b.booking_date, b.start_hour, b.id
        """,
        params,
    )
    for row in cursor:
        item = dict(row)
        item["weekday"] = WEEKDAY_NAMES[item.pop("weekday_number")]
        yield item


def bookings_csv(db, period, location_id=None):
    """Lines of the raw bookings CSV."""
    return csv_lines(BOOKING_COLUMNS, booking_rows(db, period, location_id))


def filename(name, period, location_name=None):
    """e.g. 'revenue_by_day_poblacion_2026-11-01_2026-11-26.csv'."""
    place = (location_name or "all").lower().replace("ñ", "n").replace(" ", "-")
    return f"{name}_{place}_{period.start.isoformat()}_{period.end.isoformat()}.csv"

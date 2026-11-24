"""
Public and customer pages: home, locations, search, booking (Day 3).
Visitors can browse everything here without an account; only booking
needs a verified login.
"""
from flask import Blueprint, render_template

from .db import get_db

bp = Blueprint("customer", __name__)


@bp.route("/")
def index():
    # One row per location with its court counts and cheapest weekday rate.
    # SUM(condition) counts the rows where the condition is true (1) in SQLite.
    locations = get_db().execute(
        """
        SELECT l.id, l.name, l.barangay, l.address,
               SUM(c.sport = 'tennis')     AS tennis_courts,
               SUM(c.sport = 'pickleball') AS pickleball_courts,
               MIN(c.weekday_rate_cents)   AS from_rate_cents
        FROM locations l
        JOIN courts c ON c.location_id = l.id AND c.is_active = 1
        WHERE l.is_active = 1
        GROUP BY l.id
        ORDER BY l.name
        """
    ).fetchall()
    return render_template("customer/index.html", locations=locations)

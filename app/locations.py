"""
Locations and their courts, as customers see them (Day 5 step 1).

Read-only: what the home page, the location page and the availability grid
show. Adding courts and changing prices is in courts.py; the statistics for
each location are in analytics/locations.py (a different job, despite the
similar name).

"What a customer can see and book" is decided here, in one place:
  * a location is shown only if it's active AND has at least one active court
  * a court is shown only if it's active (turned-off courts are hidden,
    since they can't be booked; why one is off is staff information)
booking.day_availability uses the same functions, so the location page and
the grid always list the same courts. (booking.find_free_courts filters
the same way inside its search query; a test checks they agree.)
"""


def list_locations(db):
    """
    Every location a customer can book at, by name, with its number of
    tennis and pickleball courts and its cheapest weekday hourly rate.
    """
    # SUM(condition) counts the rows where the condition is true (1) in SQLite.
    # The JOIN keeps only active courts, so a location with every court off drops out.
    return db.execute(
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


def get_location(db, location_id):
    """An active location's row, or None if it doesn't exist or is closed."""
    return db.execute(
        "SELECT * FROM locations WHERE id = ? AND is_active = 1", (location_id,)
    ).fetchone()


def bookable_courts(db, location_id):
    """A location's active courts: tennis first, then by name."""
    return db.execute(
        "SELECT * FROM courts WHERE location_id = ? AND is_active = 1 ORDER BY sport DESC, name",
        (location_id,),
    ).fetchall()


def location_details(db, location_id):
    """
    Everything the location page shows: {"location": row, "courts": [...]}.
    None if the location isn't open to customers, including when all its
    courts are off (so it matches list_locations).
    """
    location = get_location(db, location_id)
    if location is None:
        return None
    courts = bookable_courts(db, location_id)
    if not courts:
        return None
    return {"location": location, "courts": courts}

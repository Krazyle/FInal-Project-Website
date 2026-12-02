"""
Locations and their courts, as customers see them (Day 5 step 1).

Read-only: what the home page, the location page and the availability grid
show. Adding courts and changing prices is in courts.py; the statistics for
each location are in analytics/locations.py.

What customers see, decided here in one place:
  * a location is shown if it's active and has at least one court
  * every court at it is shown; a turned-off court is marked "temporarily
    closed", so customers know it exists and will be back. Why it's off
    (the reason staff typed) is not shown.
  * only courts that are ON can be booked: bookable_courts(), which the
    availability grid uses. (booking.find_free_courts filters the same way
    inside its search query; a test checks they agree.)
"""


# Responsive WebP photos in static/img/ (<slug>-sm.webp and <slug>-lg.webp).
# Each Makati location has its own photo; unknown names (e.g. test fixtures) fall back to "hero".
LOCATION_PHOTOS = {
    "Poblacion":   {"slug": "poblacion",   "alt": "Blue hard-court tennis courts at Poblacion"},
    "Salcedo":     {"slug": "salcedo",     "alt": "Outdoor blue tennis courts framed by high-rise towers near Salcedo"},
    "Legaspi":     {"slug": "legaspi",     "alt": "Illuminated outdoor pickleball courts at Legaspi"},
    "Urdaneta":    {"slug": "urdaneta",    "alt": "Tree-lined blue pickleball courts at Urdaneta"},
    "Magallanes":  {"slug": "magallanes",  "alt": "Sunlit outdoor blue tennis hard court at Magallanes"},
    "Dasmariñas":  {"slug": "dasmarinas",  "alt": "Club tennis court surrounded by trees at Dasmariñas"},
    "San Antonio": {"slug": "san-antonio", "alt": "Covered indoor pickleball court facility at San Antonio"},
    "Palanan":     {"slug": "palanan",     "alt": "Outdoor hard-court surrounded by greenery at Palanan"},
    "Guadalupe":   {"slug": "guadalupe",   "alt": "Pickleball paddle and ball on a blue-and-green hard court at Guadalupe"},
    "Bangkal":     {"slug": "bangkal",     "alt": "Overhead view of a court and net at Bangkal"},
}
DEFAULT_PHOTO = {"slug": "hero", "alt": "Illuminated outdoor tennis and pickleball courts at dusk"}


def photo_for(name):
    """Photo slug and alt text for one location name (falls back to hero)."""
    return LOCATION_PHOTOS.get(name, DEFAULT_PHOTO)


def list_locations(db):
    """
    Every location shown to customers, by name, with:
      tennis_courts, pickleball_courts  every court, including closed ones
      open_courts                       how many are on right now
      from_rate_cents                   cheapest weekday rate among the open
                                        courts (None if all are closed)
    """
    # SUM(condition) counts the rows where the condition is true (1) in SQLite.
    # MIN ignores NULLs, so the CASE leaves closed courts out of the cheapest rate.
    return db.execute(
        """
        SELECT l.id, l.name, l.barangay, l.address,
               SUM(c.sport = 'tennis')     AS tennis_courts,
               SUM(c.sport = 'pickleball') AS pickleball_courts,
               SUM(c.is_active)            AS open_courts,
               MIN(CASE WHEN c.is_active = 1 THEN c.weekday_rate_cents END) AS from_rate_cents
        FROM locations l
        JOIN courts c ON c.location_id = l.id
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


def all_courts(db, location_id):
    """Every court at a location, open or closed: tennis first, then by name."""
    return db.execute(
        "SELECT * FROM courts WHERE location_id = ? ORDER BY sport DESC, name",
        (location_id,),
    ).fetchall()


def bookable_courts(db, location_id):
    """The courts at a location that are on, so can be booked; same order."""
    return [court for court in all_courts(db, location_id) if court["is_active"]]


def location_details(db, location_id):
    """
    Everything the location page shows: {"location": row, "courts": [...]},
    each court with is_active (0 = temporarily closed). None if the location
    isn't shown to customers (so it matches list_locations).
    """
    location = get_location(db, location_id)
    if location is None:
        return None
    courts = all_courts(db, location_id)
    if not courts:
        return None
    return {"location": location, "courts": courts}


def search_start_hours(db):
    """
    The start times the search form offers: from the earliest opening hour
    to the last hour before the latest closing time, across the locations
    shown to customers. Locations that open later or close earlier simply
    have no free courts at those times.
    """
    row = db.execute(
        "SELECT MIN(open_hour), MAX(close_hour) FROM locations WHERE is_active = 1"
    ).fetchone()
    if row[0] is None:
        return []
    return list(range(row[0], row[1]))


def location_name(db, location_id):
    """Any location's name, open or not (for staff pages headed with their location)."""
    row = db.execute("SELECT name FROM locations WHERE id = ?", (location_id,)).fetchone()
    return row["name"] if row else None


def all_location_names(db):
    """Every location, open or closed, by name: the admin dashboard's location picker."""
    return db.execute("SELECT id, name FROM locations ORDER BY name").fetchall()


def active_location_names(db):
    """Open locations by name, for forms that require an active location (e.g. staff invites)."""
    return db.execute("SELECT id, name FROM locations WHERE is_active = 1 ORDER BY name").fetchall()


def location_name_map(db):
    """{location_id: name} for every location, for formatting audit history."""
    return {row["id"]: row["name"] for row in all_location_names(db)}

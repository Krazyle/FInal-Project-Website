"""
Manila-time helpers. Use these instead of datetime.now().

The hosting server's clock runs on UTC, 8 hours behind Manila, so
datetime.now() would be wrong there. now() always returns Manila time.

The datetimes returned are "naive" (no time zone attached) on purpose:
everything in the database is Manila time, so attaching a zone to each
value would add complexity without changing any result.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config

MANILA = ZoneInfo(config.TIMEZONE)
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


def now() -> datetime:
    """Current Manila time, to the second."""
    return datetime.now(MANILA).replace(tzinfo=None, microsecond=0)


def today():
    return now().date()


def format_ts(dt):
    """datetime -> 'YYYY-MM-DD HH:MM:SS' for the database (None stays None)."""
    return dt.strftime(TIMESTAMP_FORMAT) if dt else None


def parse_ts(text):
    """'YYYY-MM-DD HH:MM:SS' from the database -> datetime (None stays None)."""
    return datetime.strptime(text, TIMESTAMP_FORMAT) if text else None

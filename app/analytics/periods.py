"""
Date ranges for the dashboard filters, and the period to compare against.

Plain date maths: imports nothing from the app (the bottom layer).

Every period includes both its first and last day, and includes today.
  today   just today
  7d      the last 7 days, today included (today and the 6 days before)
  30d     the last 30 days, today included
  mtd     month to date: the 1st of this month to today
  qtd     quarter to date: 1 Jan / 1 Apr / 1 Jul / 1 Oct to today
  ytd     year to date: 1 Jan to today
  custom  any start and end the user picks

Comparison: each period is compared with the PREVIOUS PERIOD OF THE SAME
LENGTH that ends the day before it starts (as agreed in PLAN.md). For
example, MTD on 26 Nov (1–26 Nov, 26 days) is compared with 6–31 Oct.
"""
from dataclasses import dataclass
from datetime import date, timedelta

CHOICES = {
    "today": "Today",
    "7d": "Last 7 days",
    "30d": "Last 30 days",
    "mtd": "Month to date",
    "qtd": "Quarter to date",
    "ytd": "Year to date",
    "custom": "Custom range",
}
MAX_CUSTOM_DAYS = 731          # two years; longer ranges would make slow, unreadable charts


class PeriodError(ValueError):
    """A date range that can't be used. The message is for the person choosing it."""


@dataclass(frozen=True)
class Period:
    key: str
    label: str
    start: date
    end: date

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def previous(self):
        """The period of the same length that ends the day before this one starts."""
        end = self.start - timedelta(days=1)
        return Period(self.key, f"Previous {self.days} days", end - timedelta(days=self.days - 1), end)

    def dates(self):
        """Every date in the period, in order (for filling gaps in charts)."""
        return [self.start + timedelta(days=i) for i in range(self.days)]

    def sql_params(self):
        """(start, end) as ISO text, for `booking_date BETWEEN ? AND ?`."""
        return self.start.isoformat(), self.end.isoformat()

    def sql_timestamp_params(self):
        """(first second, last second), for timestamps: `created_at BETWEEN ? AND ?`."""
        return f"{self.start.isoformat()} 00:00:00", f"{self.end.isoformat()} 23:59:59"


def get_period(key, today, start=None, end=None):
    """Build the period for a filter choice. start/end are only used for 'custom'."""
    if key == "today":
        first = today
    elif key == "7d":
        first = today - timedelta(days=6)
    elif key == "30d":
        first = today - timedelta(days=29)
    elif key == "mtd":
        first = today.replace(day=1)
    elif key == "qtd":
        first = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    elif key == "ytd":
        first = date(today.year, 1, 1)
    elif key == "custom":
        if start is None or end is None:
            raise PeriodError("Choose a start and an end date.")
        if start > end:
            raise PeriodError("The start date must be on or before the end date.")
        if (end - start).days + 1 > MAX_CUSTOM_DAYS:
            raise PeriodError("Choose a range of two years or less.")
        return Period(key, f"{start:%d %b %Y} – {end:%d %b %Y}", start, end)
    else:
        raise PeriodError("Unknown date range.")
    return Period(key, CHOICES[key], first, today)

"""Formatting helpers for templates, e.g. {{ booking.total_cents | peso }}."""
from datetime import date


def peso(cents):
    """15050 -> '₱150.50', 40000 -> '₱400' (whole pesos drop the .00)."""
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    whole, centavos = divmod(abs(int(cents)), 100)
    if centavos:
        return f"{sign}₱{whole:,}.{centavos:02d}"
    return f"{sign}₱{whole:,}"


def long_date(day):
    """date(2026, 11, 28) or '2026-11-28' -> 'Saturday, November 28'."""
    if isinstance(day, str):
        day = date.fromisoformat(day)
    return f"{day:%A}, {day:%B} {day.day}"


def percent(fraction):
    """0.4213 -> '42.1%'. None (nothing to divide by) -> '–'."""
    if fraction is None:
        return "–"
    return f"{fraction * 100:.1f}%"


def signed(number):
    """A change with its sign: 3.1 -> '+3.1', -2 -> '−2.0', 0 -> '0.0'."""
    if number > 0:
        return f"+{number:.1f}"
    if number < 0:
        return f"−{abs(number):.1f}"
    return "0.0"


def init_app(app):
    app.jinja_env.filters["peso"] = peso
    app.jinja_env.filters["long_date"] = long_date
    app.jinja_env.filters["percent"] = percent
    app.jinja_env.filters["signed"] = signed

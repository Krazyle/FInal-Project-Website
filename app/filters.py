"""Formatting helpers for templates, e.g. {{ booking.total_cents | peso }}."""


def peso(cents):
    """15050 -> '₱150.50', 40000 -> '₱400' (whole pesos drop the .00)."""
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    whole, centavos = divmod(abs(int(cents)), 100)
    if centavos:
        return f"{sign}₱{whole:,}.{centavos:02d}"
    return f"{sign}₱{whole:,}"


def init_app(app):
    app.jinja_env.filters["peso"] = peso

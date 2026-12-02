"""
Day 6 step 2a: the dashboard's choices (who sees what, which dates) and its
headline figures (dashboard.py), and the page (dashboard_page.py).

"Now" is Thu 26 Nov 2026, 10:00 (conftest.py). Manager Mia (7) runs Alpha,
Max (8) runs Bravo; 1 is the admin.

The bookings used below, with "Last 7 days" = 20–26 Nov, compared with 13–19 Nov:
  this week, Alpha   A  Ana, Wed 25 Nov, 1 h, completed           ₱500
                     B  Ben, Tue 24 Nov, 2 h, completed           ₱800
                     C  Ana, Mon 23 Nov, cancelled by her, 100% refunded ₱500
  this week, Bravo   E  Ben, Wed 25 Nov, completed                ₱500
  week before, Alpha D  Ana, Wed 18 Nov, completed                ₱500

So at Alpha:
  revenue    ₱1,300 (A + B; C was all refunded) vs ₱500   -> +160.0%
  played     2 vs 1                                       -> +100.0%
  average    ₱650 vs ₱500                                 -> +30.0%
  cancelled  1 of 3 scheduled = 33.3% vs 0 of 1 = 0%      -> +33.3 points (worse)
  refunded   ₱500 vs ₱0                                   -> nothing to compare
  customers  Ana and Ben active (2 vs 1); new: Ben this week, Ana the week before (1 vs 1)
The whole business adds E: revenue ₱1,800.
"""
import csv
import io
import re
from datetime import date
from decimal import Decimal

import pytest

from app import create_app, dashboard, timeutil
from app.analytics.export import ExportError
from app.analytics.periods import PeriodError, get_period
from app.filters import percent, signed
from conftest import NOW, add_booking, user

ADMIN, ANA, BEN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 6, 7, 8
TODAY = NOW.date()
WEEK = get_period("7d", TODAY)


@pytest.fixture
def bookings(db):
    add_booking(db, ANA, 1, "2026-11-25", 8, 9, status="completed", total=50000)         # A
    add_booking(db, BEN, 2, "2026-11-24", 8, 10, status="completed", total=80000)        # B
    add_booking(db, ANA, 1, "2026-11-23", 8, 9, status="cancelled", total=50000)         # C
    add_booking(db, BEN, 4, "2026-11-25", 8, 9, status="completed", total=50000)         # E
    add_booking(db, ANA, 1, "2026-11-18", 8, 9, status="completed", total=50000)         # D


def tiles(sections):
    """{label: tile} across all sections."""
    return {t["label"]: t for s in sections for t in s["tiles"]}


# --- Who sees what ----------------------------------------------------------------------------

def test_a_manager_always_sees_their_own_location(db):
    scope = dashboard.scope(db, user(db, MGR_ALPHA), asked_location=2)       # asks for Bravo
    assert (scope["location_id"], scope["name"], scope["choices"]) == (1, "Alpha", [])


def test_the_admin_sees_everything_or_one_location(db):
    admin = user(db, ADMIN)
    everything = dashboard.scope(db, admin)
    assert (everything["location_id"], everything["name"]) == (None, "All locations")
    assert [c["name"] for c in everything["choices"]] == ["Alpha", "Bravo"]
    assert dashboard.scope(db, admin, asked_location=2)["name"] == "Bravo"
    assert dashboard.scope(db, admin, asked_location=99)["location_id"] is None     # not a location


@pytest.mark.parametrize("who", [ANA, DESK])
def test_nobody_else_sees_a_dashboard(db, who):
    with pytest.raises(PermissionError):
        dashboard.scope(db, user(db, who))


# --- Which dates -------------------------------------------------------------------------------

def test_the_dashboard_opens_on_the_last_30_days():
    period, notice = dashboard.choose_period(None, None, None, TODAY)
    assert (period.key, period.start, period.end, notice) == ("30d", date(2026, 10, 28), TODAY, None)


def test_a_custom_range():
    period, notice = dashboard.choose_period("custom", "2026-11-01", "2026-11-10", TODAY)
    assert (period.start, period.end, period.days, notice) == (date(2026, 11, 1), date(2026, 11, 10), 10, None)


@pytest.mark.parametrize("key, start, end, why", [
    ("custom", "2026-11-10", "2026-11-01", "The start date must be on or before the end date."),
    ("custom", "", "2026-11-01", "Choose a start and an end date."),
    ("custom", "nonsense", "2026-11-01", "Choose a start and an end date."),
    ("custom", "2020-01-01", "2026-11-01", "Choose a range of two years or less."),
    ("forever", None, None, "Unknown date range."),
])
def test_an_unusable_range_falls_back_to_30_days_and_says_why(key, start, end, why):
    period, notice = dashboard.choose_period(key, start, end, TODAY)
    assert period.key == "30d"
    assert notice == f"{why} Showing the last 30 days instead."


# --- The headline figures ----------------------------------------------------------------------

def test_headline_figures_for_one_location(db, bookings):
    t = tiles(dashboard.headline(db, WEEK, location_id=1))
    assert (t["Revenue"]["current"], t["Revenue"]["previous"], t["Revenue"]["change"]) == (130000, 50000, 160.0)
    assert (t["Bookings played"]["current"], t["Bookings played"]["change"]) == (2, 100.0)
    assert (t["Average booking"]["current"], t["Average booking"]["change"]) == (65000, 30.0)
    assert (t["Active customers"]["current"], t["New customers"]["current"]) == (2, 1)
    assert t["Revenue"]["change_unit"] == "%"


def test_rates_change_in_points_and_lower_losses_are_better(db, bookings):
    t = tiles(dashboard.headline(db, WEEK, location_id=1))
    cancelled = t["Cancellation rate"]
    assert (round(cancelled["current"], 4), cancelled["change"], cancelled["change_unit"]) == (0.3333, 33.3, "points")
    assert cancelled["trend"] == "bad"                       # more cancellations is worse
    assert t["Revenue"]["trend"] == "good"
    assert t["New customers"]["trend"] == "flat"              # 1 vs 1


def test_no_earlier_figure_means_no_change(db, bookings):
    refunded = tiles(dashboard.headline(db, WEEK, location_id=1))["Refunded"]
    assert (refunded["current"], refunded["previous"], refunded["change"], refunded["trend"]) == \
        (50000, 0, None, None)


def test_the_whole_business(db, bookings):
    assert tiles(dashboard.headline(db, WEEK))["Revenue"]["current"] == 180000


def test_every_tile_shows_exactly_what_the_analytics_report(db, bookings):
    """Reconciliation: the dashboard only picks figures; it never works one out itself."""
    for location_id in (None, 1):
        reported = {name: compare(db, WEEK, location_id) for name, compare in dashboard.COMPARERS.items()}
        shown = tiles(dashboard.headline(db, WEEK, location_id))
        for section, key, label, kind, better in dashboard.TILES:
            assert shown[label]["current"] == reported[section][key]["current"], label
            assert shown[label]["previous"] == reported[section][key]["previous"], label


def test_every_tile_is_in_a_known_section_with_a_known_kind():
    for section, key, label, kind, better in dashboard.TILES:
        assert section in dashboard.SECTIONS and kind in ("money", "count", "rate")
        assert better in ("up", "down")
        assert (kind == "rate") == key.endswith("_rate")     # rates are the ones compared in points


# --- Formatting filters ------------------------------------------------------------------------

def test_percent_and_signed_filters():
    assert (percent(0.4213), percent(1), percent(None)) == ("42.1%", "100.0%", "–")
    assert (signed(3.14), signed(-2), signed(0)) == ("+3.1", "−2.0", "0.0")


# --- The page ------------------------------------------------------------------------------------

@pytest.fixture
def app(db, db_path, monkeypatch):
    monkeypatch.setattr(timeutil, "now", lambda: NOW)
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    return app


def page(app, user_id, url="/dashboard/?range=7d"):
    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = user_id
    response = client.get(url)
    return response.status_code, re.sub(r"\s+", " ", response.get_data(as_text=True))


@pytest.mark.parametrize("who, status", [(MGR_ALPHA, 200), (ADMIN, 200), (DESK, 403), (ANA, 403)])
def test_who_can_open_the_dashboard(app, who, status):
    assert page(app, who)[0] == status


def test_visitors_log_in_first(app):
    assert app.test_client().get("/dashboard/").headers["Location"].startswith("/login")


def test_managers_and_the_admin_land_on_the_dashboard(app):
    from app.auth import ROLE_HOME
    assert ROLE_HOME["manager"] == ROLE_HOME["admin"] == "dashboard.home"


def test_the_manager_page(app, bookings):
    status, html = page(app, MGR_ALPHA, "/dashboard/?range=7d&location=2")      # Bravo ignored
    assert "Dashboard: Alpha" in html and 'name="location"' not in html
    assert "₱1,300" in html and "+160.0%" in html and "from ₱500" in html
    assert "+33.3 points" in html and 'class="stat-change trend-bad"' in html
    assert "No earlier figure to compare" in html                                 # refunded
    assert "Friday, November 20 to Thursday, November 26 (7 days)" in html
    assert "Friday, November 13 to Thursday, November 19" in html


def test_the_admin_page(app, bookings):
    status, html = page(app, ADMIN)
    assert "Dashboard: All locations" in html and "₱1,800" in html
    assert re.search(r'<option value="2"\s*>Bravo</option>', html)                  # the picker
    status, html = page(app, ADMIN, "/dashboard/?range=7d&location=2")
    assert "Dashboard: Bravo" in html and "₱500" in html


def test_the_default_and_a_bad_range_on_the_page(app):
    assert "Last 30 days</option>" in page(app, ADMIN, "/dashboard/")[1]
    html = page(app, ADMIN, "/dashboard/?range=custom&start=2026-11-10&end=2026-11-01")[1]
    assert "The start date must be on or before the end date. Showing the last 30 days instead." in html
    assert '<option value="30d" selected>' in html


# --- Charts (step 2b) ----------------------------------------------------------------------------
# Same bookings: at Alpha this week, Pickleball 1 earned ₱800 (B) and Tennis 1 ₱500 (A).

@pytest.mark.parametrize("asked, days, group", [
    ("month", 7, "month"),               # asked for and valid: kept
    (None, 31, "day"), (None, 32, "week"), (None, 182, "week"), (None, 183, "month"),
    ("year", 7, "day"),                  # not a grouping: the default for the length
])
def test_chart_grouping(asked, days, group):
    from datetime import timedelta
    period = get_period("custom", TODAY, TODAY - timedelta(days=days - 1), TODAY)
    assert dashboard.choose_group(asked, period) == group


@pytest.mark.parametrize("rate, step", [(None, None), (0, 0), (0.19, 0), (0.2, 1), (0.79, 3), (0.8, 4), (1.0, 4)])
def test_heatmap_shades(rate, step):
    assert dashboard._heat_step(rate) == step


def test_charts_for_one_location(db, bookings):
    data = dashboard.charts(db, WEEK, location_id=1)
    assert data["places_are"] == "courts" and data["rankings"] is None
    assert [(r["name"], r["revenue_cents"]) for r in data["by_place"]][:2] == \
        [("Pickleball 1", 80000), ("Tennis 1", 50000)]                       # biggest first
    assert data["seasons"] is None                                            # November only: dry


def test_charts_for_the_whole_business(db, bookings):
    data = dashboard.charts(db, WEEK)
    assert data["places_are"] == "locations"
    assert [(r["name"], r["revenue_cents"]) for r in data["by_place"]] == [("Alpha", 130000), ("Bravo", 50000)]
    assert [r["name"] for r in data["rankings"]] == ["Alpha", "Bravo"]


@pytest.mark.parametrize("location_id", [None, 1])
def test_the_charts_add_up_to_the_headline_revenue(db, bookings, location_id):
    """Reconciliation: over time, by court/location and by sport all sum to the Revenue tile."""
    data = dashboard.charts(db, WEEK, location_id)
    total = tiles(data["tiles"])["Revenue"]["current"]
    assert sum(r["revenue_cents"] for r in data["over_time"]) == total
    assert sum(r["revenue_cents"] for r in data["by_place"]) == total
    assert sum(s["revenue_cents"] for s in data["by_sport"]) == total


def test_sharing_the_utilization_work_changes_no_figure(db, bookings):
    assert dashboard.charts(db, WEEK, 1)["tiles"] == dashboard.headline(db, WEEK, 1)


def test_the_page_shows_the_charts_and_their_tables(app, bookings):
    status, html = page(app, MGR_ALPHA, "/dashboard/?range=7d&group=week")
    assert "Revenue by week, tennis and pickleball" in html and "Revenue by court" in html
    assert 'data-chart="over-time"' in html and html.count("Show as a table") == 4
    assert "Locations compared" not in html                       # the admin's comparison
    assert "cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js" in html
    assert "Locations compared" in page(app, ADMIN)[1]


# --- Long ranges and CSV downloads (step 3) -----------------------------------------------------
# Same bookings: Alpha has A (₱500), B (₱800), C (cancelled, ₱500 refunded) -> ₱1,300 revenue;
# Bravo has E (₱500); whole business -> ₱1,800 revenue.

def read_csv_bytes(raw):
    assert raw.startswith(b"\xef\xbb\xbf")                        # UTF-8 BOM for Excel
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))


def download(app, user_id, url):
    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = user_id
    return client.get(url)


def test_export_choices_includes_locations_only_for_whole_business():
    all_keys = [k for k, _ in dashboard.export_choices(None)]
    one_keys = [k for k, _ in dashboard.export_choices(1)]
    assert "locations" in all_keys and "locations" not in one_keys
    assert len(all_keys) == len(one_keys) + 1


def test_manager_export_forces_own_location_and_blocks_locations(db, bookings):
    mgr = user(db, MGR_ALPHA)
    lines, fname = dashboard.export_csv(db, mgr, "bookings", WEEK, asked_location=2)
    assert fname == "bookings_alpha_2026-11-20_2026-11-26.csv"
    rows = read_csv_bytes("".join(lines).encode("utf-8"))
    col = {h: i for i, h in enumerate(rows[0])}
    assert {r[col["location"]] for r in rows[1:]} == {"Alpha"}
    assert sum(Decimal(r[col["revenue"]]) for r in rows[1:]) == Decimal("1300.00")
    with pytest.raises(PermissionError):
        dashboard.export_csv(db, mgr, "locations", WEEK)


def test_admin_export_supports_whole_business_and_one_location(db, bookings):
    admin = user(db, ADMIN)
    lines, fname = dashboard.export_csv(db, admin, "bookings", WEEK)
    assert fname == "bookings_all_2026-11-20_2026-11-26.csv"
    rows = read_csv_bytes("".join(lines).encode("utf-8"))
    col = {h: i for i, h in enumerate(rows[0])}
    assert sum(Decimal(r[col["revenue"]]) for r in rows[1:]) == Decimal("1800.00")

    loc_lines, loc_fname = dashboard.export_csv(db, admin, "locations", WEEK)
    assert loc_fname == "locations_all_2026-11-20_2026-11-26.csv"
    loc_rows = read_csv_bytes("".join(loc_lines).encode("utf-8"))
    assert [r[0] for r in loc_rows[1:]] == ["Alpha", "Bravo"]

    bravo_lines, bravo_fname = dashboard.export_csv(db, admin, "bookings", WEEK, asked_location=2)
    assert bravo_fname == "bookings_bravo_2026-11-20_2026-11-26.csv"
    bravo_rows = read_csv_bytes("".join(bravo_lines).encode("utf-8"))
    assert sum(Decimal(r[col["revenue"]]) for r in bravo_rows[1:]) == Decimal("500.00")
    with pytest.raises(ExportError):
        dashboard.export_csv(db, admin, "locations", WEEK, asked_location=2)


@pytest.mark.parametrize("who", [ANA, DESK])
def test_nobody_else_can_export_csv(db, who):
    with pytest.raises(PermissionError):
        dashboard.export_csv(db, user(db, who), "bookings", WEEK)


def test_unknown_export_raises_lookup_error(db):
    with pytest.raises(LookupError):
        dashboard.export_csv(db, user(db, ADMIN), "passwords", WEEK)


def test_parse_period_defaults_and_rejects_bad_ranges():
    assert dashboard.parse_period(None, None, None, TODAY).key == "30d"
    with pytest.raises(PeriodError):
        dashboard.parse_period("custom", "2026-11-10", "2026-11-01", TODAY)


@pytest.mark.parametrize("who, status", [(MGR_ALPHA, 200), (ADMIN, 200), (DESK, 403), (ANA, 403)])
def test_who_can_download_exports(app, who, status):
    assert download(app, who, "/dashboard/export/bookings?range=7d").status_code == status


def test_visitors_log_in_before_exporting(app):
    res = app.test_client().get("/dashboard/export/bookings?range=7d")
    assert res.status_code == 302 and res.headers["Location"].startswith("/login")


def test_manager_download_matches_dashboard_and_ignores_location_param(app, bookings):
    res = download(app, MGR_ALPHA, "/dashboard/export/bookings?range=7d&location=2")
    assert res.status_code == 200
    assert res.mimetype == "text/csv"
    assert res.headers["Content-Disposition"] == 'attachment; filename="bookings_alpha_2026-11-20_2026-11-26.csv"'
    assert res.headers["Cache-Control"] == "no-store"
    rows = read_csv_bytes(res.data)
    col = {h: i for i, h in enumerate(rows[0])}
    assert sum(Decimal(r[col["revenue"]]) for r in rows[1:]) == Decimal("1300.00")
    assert sum(Decimal(r[col["refunded"]] or "0") for r in rows[1:]) == Decimal("500.00")
    assert b"Ana" not in res.data and b"Ben" not in res.data       # customers by ID only


def test_manager_cannot_download_location_comparison(app, bookings):
    assert download(app, MGR_ALPHA, "/dashboard/export/locations?range=7d").status_code == 403


def test_admin_downloads_location_comparison_and_scoped_section(app, bookings):
    res = download(app, ADMIN, "/dashboard/export/locations?range=7d")
    assert res.status_code == 200
    assert 'filename="locations_all_2026-11-20_2026-11-26.csv"' in res.headers["Content-Disposition"]
    rows = read_csv_bytes(res.data)
    assert [(r[0], r[1]) for r in rows[1:]] == [("Alpha", "1300.00"), ("Bravo", "500.00")]

    assert download(app, ADMIN, "/dashboard/export/locations?range=7d&location=2").status_code == 400
    sec = download(app, ADMIN, "/dashboard/export/revenue_by_court?range=7d&location=2")
    assert sec.status_code == 200
    assert 'filename="revenue_by_court_bravo_2026-11-20_2026-11-26.csv"' in sec.headers["Content-Disposition"]
    sec_rows = read_csv_bytes(sec.data)
    assert sum(Decimal(r[4]) for r in sec_rows[1:]) == Decimal("500.00")


def test_export_route_rejects_unknown_section_and_bad_dates(app):
    assert download(app, ADMIN, "/dashboard/export/passwords?range=7d").status_code == 404
    bad = download(app, ADMIN, "/dashboard/export/bookings?range=custom&start=2026-11-10&end=2026-11-01")
    assert bad.status_code == 400 and bad.mimetype == "text/plain"
    assert "start date must be on or before the end date" in bad.get_data(as_text=True)


def test_export_route_custom_range(app, bookings):
    res = download(app, ADMIN, "/dashboard/export/revenue_by_day?range=custom&start=2026-11-24&end=2026-11-25")
    assert res.status_code == 200
    assert 'filename="revenue_by_day_all_2026-11-24_2026-11-25.csv"' in res.headers["Content-Disposition"]
    rows = read_csv_bytes(res.data)
    assert sum(Decimal(r[3]) for r in rows[1:]) == Decimal("1800.00")


def test_dashboard_page_renders_export_links_and_loading_popup(app, bookings):
    _, mgr_html = page(app, MGR_ALPHA, "/dashboard/?range=7d")
    assert "Download CSV (14 files)" in mgr_html
    assert "/dashboard/export/bookings?range=7d" in mgr_html
    assert "/dashboard/export/locations" not in mgr_html
    assert 'id="loading-overlay"' in mgr_html and 'data-slow-days="90"' in mgr_html
    assert "js/dashboard.js" in mgr_html

    _, admin_all = page(app, ADMIN, "/dashboard/?range=7d")
    assert "Download CSV (15 files)" in admin_all
    assert "/dashboard/export/locations?range=7d" in admin_all

    _, admin_one = page(app, ADMIN, "/dashboard/?range=custom&start=2026-11-20&end=2026-11-26&location=2")
    assert "Download CSV (14 files)" in admin_one
    assert "/dashboard/export/locations" not in admin_one
    assert "/dashboard/export/bookings?range=custom&amp;start=2026-11-20&amp;end=2026-11-26&amp;location=2" in admin_one

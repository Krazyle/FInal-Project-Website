"""
CSV export (app/analytics/export.py): formatting, Excel safety, privacy,
and that the exported numbers add up to the dashboards' numbers.
"""
import csv
import io
import types
from datetime import date
from decimal import Decimal

import pytest

from app.analytics import export, losses, revenue
from app.analytics.export import ExportError
from app.analytics.periods import get_period
from conftest import add_booking, add_coupon

MTD = get_period("mtd", date(2026, 11, 26))
ANA, BEN, CARA, WALK_IN, DESK, MGR = 2, 3, 4, 5, 6, 7


def read_csv(lines):
    """Turn the exported lines back into rows, the way Excel would read the file."""
    data = "".join(lines).encode("utf-8")
    text = data.decode("utf-8-sig")                     # utf-8-sig removes the BOM
    return list(csv.reader(io.StringIO(text)))


# --- Formatting -----------------------------------------------------------------------------

@pytest.mark.parametrize("cents, text", [(150050, "1500.50"), (5, "0.05"), (0, "0.00"),
                                         (-2050, "-20.50"), (100000000, "1000000.00"), (None, "")])
def test_money_is_pesos_from_integer_maths(cents, text):
    assert export.money(cents) == text


def test_rates_are_decimals():
    assert (export.decimal_rate(0.421337), export.decimal_rate(1), export.decimal_rate(None)) == \
        ("0.4213", "1.0000", "")


@pytest.mark.parametrize("value, safe", [
    ("=HYPERLINK(\"http://x\")", "'=HYPERLINK(\"http://x\")"),
    ("+63917", "'+63917"), ("-1+1", "'-1+1"), ("@SUM(A1)", "'@SUM(A1)"), ("\tx", "'\tx"),
    ("Heavy rain", "Heavy rain"), ("Dasmariñas", "Dasmariñas"), (None, ""),
])
def test_text_that_excel_could_run_as_a_formula_is_neutralised(value, safe):
    assert export.safe_text(value) == safe


def test_file_starts_with_a_bom_and_opens_with_n_tilde_intact():
    lines = list(export.csv_lines([("place", "p", "text"), ("amount", "a", "money")],
                                  [{"p": "Dasmariñas, Makati", "a": -2050}]))
    assert lines[0].startswith("﻿")
    assert lines[1] == '"Dasmariñas, Makati",-20.50\r\n'   # comma -> quoted; number not touched
    assert read_csv(lines) == [["place", "amount"], ["Dasmariñas, Makati", "-20.50"]]


def test_exports_are_generators_so_big_files_stream():
    assert isinstance(export.csv_lines([("a", "a", "int")], []), types.GeneratorType)


# --- Raw bookings ---------------------------------------------------------------------------

@pytest.fixture
def data(db):
    coupon = add_coupon(db, "SAVE15", "percent", 15)
    add_booking(db, ANA, 1, "2026-11-02", 18, 20, "completed", total=100000,
                created_at="2026-11-01 18:00:00")
    add_booking(db, BEN, 1, "2026-11-03", 18, 19, "no_show")
    # 33% of ₱1,402.50 is ₱462.825 -> must export as exactly 462.83
    add_booking(db, CARA, 2, "2026-11-04", 9, 12, "cancelled", total=140250, discount=24750,
                coupon_id=coupon, refund_percent=33, cancelled_by=MGR, cancel_source="business",
                cancel_reason="=HYPERLINK(\"http://evil.example\")")
    add_booking(db, WALK_IN, 2, "2026-11-05", 18, 19, "completed", total=40000, created_by=DESK)
    add_booking(db, ANA, 4, "2026-11-06", 7, 8, "completed", total=45000)          # Bravo
    add_booking(db, ANA, 1, "2026-10-20", 18, 19, "completed")                     # before the period
    return db


def test_raw_bookings_add_up_to_the_dashboards(data):
    rows = read_csv(export.bookings_csv(data, MTD))
    header, body = rows[0], rows[1:]
    col = {name: i for i, name in enumerate(header)}
    assert len(body) == 5
    total_revenue = sum(Decimal(r[col["revenue"]]) for r in body)
    total_refunded = sum(Decimal(r[col["refunded"]] or "0") for r in body)
    assert total_revenue * 100 == revenue.summary(data, MTD)["revenue_cents"]
    assert total_refunded * 100 == losses.summary(data, MTD)["refunded_cents"]
    cancelled = next(r for r in body if r[col["status"]] == "cancelled")
    assert (cancelled[col["refunded"]], cancelled[col["coupon_code"]], cancelled[col["weekday"]]) == \
        ("462.83", "SAVE15", "Wed")


def test_raw_bookings_identify_customers_by_id_only(data):
    lines = list(export.bookings_csv(data, MTD))
    text = "".join(lines)
    for private in ("Ana", "Ben", "Cara", "@t.example", "Walk-in customer"):
        assert private not in text
    rows = read_csv(lines)
    col = {name: i for i, name in enumerate(rows[0])}
    walk_in = next(r for r in rows[1:] if r[col["channel"]] == "walk_in")
    assert walk_in[col["customer_id"]] == ""          # the shared account isn't a customer


def test_raw_bookings_neutralise_formulas_typed_by_staff(data):
    rows = read_csv(export.bookings_csv(data, MTD))
    col = {name: i for i, name in enumerate(rows[0])}
    reason = next(r[col["cancel_reason"]] for r in rows[1:] if r[col["cancel_reason"]])
    assert reason.startswith("'=")


def test_raw_bookings_for_one_location(data):
    rows = read_csv(export.bookings_csv(data, MTD, location_id=2))
    col = {name: i for i, name in enumerate(rows[0])}
    assert [r[col["location"]] for r in rows[1:]] == ["Bravo"]


# --- Section tables ------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(export.SECTIONS))
def test_every_section_exports(data, name):
    rows = read_csv(export.section_csv(data, name, MTD))
    assert rows[0] == [header for header, _, _ in export.SECTIONS[name][2]]
    assert all(len(r) == len(rows[0]) for r in rows[1:])


def test_section_values_match_the_dashboard(data):
    rows = read_csv(export.section_csv(data, "revenue_by_court", MTD))
    exported = sum(Decimal(r[4]) for r in rows[1:])
    assert exported * 100 == revenue.summary(data, MTD)["revenue_cents"]


def test_location_comparison_is_whole_business_only(data):
    with pytest.raises(ExportError, match="whole business"):
        list(export.section_csv(data, "locations", MTD, location_id=1))


def test_unknown_section(data):
    with pytest.raises(ExportError):
        export.section_csv(data, "passwords", MTD)


def test_filename():
    assert export.filename("heatmap", MTD, "Dasmariñas") == "heatmap_dasmarinas_2026-11-01_2026-11-26.csv"
    assert export.filename("locations", MTD) == "locations_all_2026-11-01_2026-11-26.csv"

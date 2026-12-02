"""
Day 6 step 4a: manager pages (manager.py) — courts on/off, local events,
and finding/cancelling bookings with any refund % (plus custom refund % on
desk.cancel for managers only).

conftest.py: "now" is Thu 26 Nov 2026, 10:00.
  Admin: 1, Ana: 2, Ben: 3, Desk (Alpha): 6, Manager Mia (Alpha): 7, Manager Max (Bravo): 8.
  Alpha (location 1): Tennis 1 (court 1, active, ₱500), Pickleball 1 (court 2, active, ₱400),
                      Tennis 2 (court 3, inactive).
  Bravo (location 2): Pickleball 1 (court 4, active, ₱450).
  Existing adjustments on Mon 30 Nov: Bonifacio Day (id=1, holiday) and Alpha Promo (id=2, Alpha).
"""
import re
from datetime import date

import pytest

from app import courts, create_app, events, timeutil
from conftest import NOW, add_booking, user

ADMIN, ANA, BEN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 6, 7, 8
THU, FRI = "2026-11-26", "2026-11-27"


@pytest.fixture
def app(db, db_path, monkeypatch):
    monkeypatch.setattr(timeutil, "now", lambda: NOW)
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    return app


def client_for(app, user_id=None):
    client = app.test_client()
    if user_id:
        with client.session_transaction() as session:
            session["user_id"] = user_id
    return client


def html(response):
    return re.sub(r"\s+", " ", response.get_data(as_text=True))


def post(client, url, data, token_from="/manager/"):
    page = html(client.get(token_from))
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    return client.post(url, data={**data, "csrf_token": token})


# --- Access and navigation -------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/manager/", "/manager/events", "/manager/events/new", "/manager/bookings"])
@pytest.mark.parametrize("who, status", [(MGR_ALPHA, 200), (DESK, 403), (ANA, 403), (ADMIN, 403)])
def test_only_managers_open_manager_pages(app, path, who, status):
    assert client_for(app, who).get(path).status_code == status


def test_visitors_log_in_before_manager_pages(app):
    res = client_for(app).get("/manager/")
    assert res.status_code == 302 and res.headers["Location"].startswith("/login")


def test_managers_get_a_manage_nav_link(app):
    assert 'href="/manager/"' in html(client_for(app, MGR_ALPHA).get("/dashboard/"))
    assert 'href="/manager/"' not in html(client_for(app, DESK).get("/desk/"))


# --- Courts on/off ---------------------------------------------------------------------------

def test_courts_list_shows_only_own_location(app):
    page = html(client_for(app, MGR_ALPHA).get("/manager/"))
    assert "Courts at Alpha" in page and "Tennis 1" in page and "Pickleball 1" in page
    assert "Temporarily closed" in page                           # court 2 is inactive in conftest
    assert "/manager/courts/4/" not in page                       # Bravo's court


def test_turn_off_preview_shows_upcoming_bookings_and_total(db, app):
    b1 = add_booking(db, ANA, 1, THU, 15, 16, total=50000)        # upcoming
    b2 = add_booking(db, BEN, 1, FRI, 8, 9, total=40000)          # upcoming
    b_now = add_booking(db, ANA, 1, THU, 10, 11, total=50000)     # in progress at 10:00
    page = html(client_for(app, MGR_ALPHA).get("/manager/courts/1/off"))
    assert "2 upcoming bookings" in page and "₱900 total" in page
    assert f"#{b1}" in page and f"#{b2}" in page and f"#{b_now}" not in page


def test_turning_court_off_cancels_upcoming_and_keeps_in_progress(db, app):
    upcoming = add_booking(db, ANA, 1, THU, 15, 16, total=50000)
    in_progress = add_booking(db, BEN, 1, THU, 10, 11, total=50000)
    client = client_for(app, MGR_ALPHA)
    res = post(client, "/manager/courts/1/off", {"reason": "Resurfacing"}, token_from="/manager/courts/1/off")
    assert res.status_code == 302 and res.headers["Location"] == "/manager/"
    assert "Tennis 1 turned off. 1 upcoming booking cancelled (₱500 refunded)." in html(client.get("/manager/"))
    assert db.execute("SELECT is_active FROM courts WHERE id = 1").fetchone()[0] == 0
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (upcoming,)).fetchone()[0] == "cancelled"
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (in_progress,)).fetchone()[0] == "confirmed"
    assert courts.status_mismatches(db) == []


def test_turn_off_requires_reason(db, app):
    b = add_booking(db, ANA, 1, THU, 15, 16, total=50000)
    res = post(client_for(app, MGR_ALPHA), "/manager/courts/1/off", {"reason": "  "},
               token_from="/manager/courts/1/off")
    assert res.status_code == 422 and "Please give a reason" in html(res)
    assert db.execute("SELECT is_active FROM courts WHERE id = 1").fetchone()[0] == 1
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (b,)).fetchone()[0] == "confirmed"


def test_turn_court_back_on(db, app):
    client = client_for(app, MGR_ALPHA)
    res = post(client, "/manager/courts/3/on", {})
    assert res.status_code == 302 and "Tennis 2 is open again." in html(client.get("/manager/"))
    assert db.execute("SELECT is_active FROM courts WHERE id = 3").fetchone()[0] == 1
    assert courts.status_mismatches(db) == []


def test_cannot_manage_another_locations_court(db, app):
    client = client_for(app, MGR_ALPHA)
    assert client.get("/manager/courts/4/off").status_code == 404
    assert post(client, "/manager/courts/4/off", {"reason": "x"}).status_code == 404
    assert post(client, "/manager/courts/4/on", {}).status_code == 404
    assert db.execute("SELECT is_active FROM courts WHERE id = 4").fetchone()[0] == 1


# --- Local events ----------------------------------------------------------------------------

def test_events_list_shows_holidays_read_only_and_own_events(db, app):
    mia, max_ = user(db, MGR_ALPHA), user(db, MGR_BRAVO)
    hol = 1                                                       # Bonifacio Day in conftest
    alpha_ev = events.create(db, mia, "Alpha Cup", date(2026, 12, 1), date(2026, 12, 2), 1.5, NOW)
    events.create(db, max_, "Bravo Jam", date(2026, 12, 1), date(2026, 12, 1), 1.1, NOW)
    db.execute("""INSERT INTO pricing_adjustments
                  (name, location_id, start_date, end_date, multiplier, created_by, created_at)
                  VALUES ('Old Open', 1, '2026-11-01', '2026-11-02', 1.2, ?, '2026-10-20 09:00:00')""",
               (MGR_ALPHA,))
    db.commit()

    client = client_for(app, MGR_ALPHA)
    page = html(client.get("/manager/events"))
    assert "Bonifacio Day" in page and f"/manager/events/{hol}/edit" not in page
    assert "Alpha Cup" in page and f"/manager/events/{alpha_ev}/edit" in page
    assert "Bravo Jam" not in page and "Old Open" not in page
    assert "Old Open" in html(client.get("/manager/events?past=1"))


def test_add_local_event_and_reject_problems(db, app):
    client = client_for(app, MGR_ALPHA)
    res = post(client, "/manager/events/new",
               {"name": "Friday Mixer", "start_date": "2026-11-27", "end_date": "2026-11-28", "multiplier": "1.25"},
               token_from="/manager/events/new")
    assert res.status_code == 302 and res.headers["Location"] == "/manager/events"
    row = db.execute("SELECT * FROM pricing_adjustments WHERE name = 'Friday Mixer'").fetchone()
    assert (row["location_id"], row["multiplier"]) == (1, 1.25)

    for bad, msg in [
        ({"name": "Neg", "start_date": "2026-12-05", "end_date": "2026-12-05", "multiplier": "-1"}, "negative"),
        ({"name": "Past", "start_date": "2026-11-25", "end_date": "2026-11-25", "multiplier": "1.1"}, "in the past"),
        ({"name": "Clash", "start_date": "2026-11-28", "end_date": "2026-11-29", "multiplier": "1.1"}, "overlaps"),
        ({"name": "Bad", "start_date": "2026-12-05", "end_date": "2026-12-05", "multiplier": "abc"}, "as a number"),
    ]:
        r = post(client, "/manager/events/new", bad, token_from="/manager/events/new")
        assert r.status_code == 422 and msg in html(r).replace("&#39;", "'")


def test_edit_and_delete_upcoming_event(db, app):
    ev = events.create(db, user(db, MGR_ALPHA), "Alpha Cup", date(2026, 12, 1), date(2026, 12, 2), 1.5, NOW)
    client = client_for(app, MGR_ALPHA)
    assert 'value="Alpha Cup"' in html(client.get(f"/manager/events/{ev}/edit"))
    res = post(client, f"/manager/events/{ev}/edit",
               {"name": "Alpha Open", "start_date": "2026-12-02", "end_date": "2026-12-03", "multiplier": "0"},
               token_from=f"/manager/events/{ev}/edit")
    assert res.status_code == 302
    row = db.execute("SELECT name, multiplier FROM pricing_adjustments WHERE id = ?", (ev,)).fetchone()
    assert (row["name"], row["multiplier"]) == ("Alpha Open", 0.0)

    del_res = post(client, f"/manager/events/{ev}/delete", {}, token_from="/manager/events")
    assert del_res.status_code == 302
    assert db.execute("SELECT 1 FROM pricing_adjustments WHERE id = ?", (ev,)).fetchone() is None


def test_end_happening_event_early_and_block_editing_it(db, app):
    db.execute("""INSERT INTO pricing_adjustments
                  (name, location_id, start_date, end_date, multiplier, created_by, created_at)
                  VALUES ('Live Promo', 1, '2026-11-25', '2026-11-29', 0.8, ?, '2026-11-20 09:00:00')""",
               (MGR_ALPHA,))
    ev = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    db.commit()
    client = client_for(app, MGR_ALPHA)
    assert client.get(f"/manager/events/{ev}/edit").status_code == 302
    res = post(client, f"/manager/events/{ev}/end", {}, token_from="/manager/events")
    assert res.status_code == 302
    assert db.execute("SELECT end_date FROM pricing_adjustments WHERE id = ?", (ev,)).fetchone()[0] == THU


def test_cannot_change_holiday_or_other_locations_event(db, app):
    hol = events.create(db, user(db, ADMIN), "Holiday", date(2026, 12, 1), date(2026, 12, 1), 1.25, NOW)
    bravo = events.create(db, user(db, MGR_BRAVO), "Bravo Cup", date(2026, 12, 1), date(2026, 12, 1), 1.2, NOW)
    client = client_for(app, MGR_ALPHA)
    for target in (hol, bravo):
        assert client.get(f"/manager/events/{target}/edit").status_code == 404
        assert post(client, f"/manager/events/{target}/delete", {}).status_code == 404
        assert post(client, f"/manager/events/{target}/end", {}).status_code == 404


# --- Finding and cancelling bookings with custom refund % ------------------------------------

def test_manager_find_booking_is_scoped_to_own_location(db, app):
    b_alpha = add_booking(db, ANA, 1, FRI, 14, 15, total=50000)
    b_bravo = add_booking(db, ANA, 4, FRI, 14, 15, total=45000)
    page = html(post(client_for(app, MGR_ALPHA), "/manager/bookings", {"q": "ana"},
                     token_from="/manager/bookings"))
    assert f"#{b_alpha}" in page and f"#{b_bravo}" not in page


def test_manager_cancel_with_custom_refund_percent(db, app):
    b = add_booking(db, ANA, 1, THU, 16, 17, total=50000)          # 6 h away: rule is 50%
    client = client_for(app, MGR_ALPHA)
    form_page = html(client.get(f"/manager/bookings/{b}/cancel"))
    assert 'name="refund_percent"' in form_page
    res = post(client, f"/manager/bookings/{b}/cancel",
               {"source": "staff_for_customer", "refund_percent": "75", "reason": "Goodwill",
                "expected_staff_for_customer": "25000"},
               token_from=f"/manager/bookings/{b}/cancel")
    assert res.status_code == 302 and res.headers["Location"] == "/manager/bookings"
    assert "₱375 was added to the customer&#39;s credit." in html(client.get("/manager/bookings"))
    tx = db.execute("SELECT amount_cents, note FROM credit_transactions WHERE booking_id = ?", (b,)).fetchone()
    assert tx["amount_cents"] == 37500 and "set by the manager (rule: 50%)" in tx["note"]


def test_manager_cancel_with_zero_percent_refund(db, app):
    b = add_booking(db, ANA, 1, FRI, 14, 15, total=50000)          # rule is 100%
    client = client_for(app, MGR_ALPHA)
    res = post(client, f"/manager/bookings/{b}/cancel",
               {"source": "staff_for_customer", "refund_percent": "0", "reason": "Policy breach",
                "expected_staff_for_customer": "50000"},
               token_from=f"/manager/bookings/{b}/cancel")
    assert res.status_code == 302 and "Nothing refunded." in html(client.get("/manager/bookings"))
    assert db.execute("SELECT refund_percent FROM bookings WHERE id = ?", (b,)).fetchone()[0] == 0
    assert db.execute("SELECT 1 FROM credit_transactions WHERE booking_id = ?", (b,)).fetchone() is None


def test_manager_cancel_blank_percent_keeps_refund_guard(db, app):
    b = add_booking(db, ANA, 1, THU, 16, 17, total=50000)          # actual rule: 50% (₱250)
    res = post(client_for(app, MGR_ALPHA), f"/manager/bookings/{b}/cancel",
               {"source": "staff_for_customer", "refund_percent": "", "reason": "Asked",
                "expected_staff_for_customer": "50000"},           # stale 100%
               token_from=f"/manager/bookings/{b}/cancel")
    assert res.status_code == 422 and "The refund changed" in html(res)
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (b,)).fetchone()[0] == "confirmed"


@pytest.mark.parametrize("bad_pct", ["-5", "101", "abc", "12.5"])
def test_manager_cancel_rejects_invalid_percent(db, app, bad_pct):
    b = add_booking(db, ANA, 1, THU, 16, 17, total=50000)
    res = post(client_for(app, MGR_ALPHA), f"/manager/bookings/{b}/cancel",
               {"source": "business", "refund_percent": bad_pct, "reason": "Rain"},
               token_from=f"/manager/bookings/{b}/cancel")
    assert res.status_code == 422 and "whole percentage from 0 to 100" in html(res)
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (b,)).fetchone()[0] == "confirmed"


def test_front_desk_cannot_see_or_forge_custom_refund_percent(db, app):
    b = add_booking(db, ANA, 1, THU, 16, 17, total=50000)
    desk = client_for(app, DESK)
    assert 'name="refund_percent"' not in html(desk.get(f"/desk/bookings/{b}/cancel"))
    res = post(desk, f"/desk/bookings/{b}/cancel",
               {"source": "staff_for_customer", "refund_percent": "100", "reason": "Tried"},
               token_from=f"/desk/bookings/{b}/cancel")
    assert res.status_code == 422 and "Only managers and admins" in html(res)
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (b,)).fetchone()[0] == "confirmed"

    # Managers using /desk/ also get the custom refund % input.
    mgr = client_for(app, MGR_ALPHA)
    assert 'name="refund_percent"' in html(mgr.get(f"/desk/bookings/{b}/cancel"))


def test_manager_cannot_cancel_another_locations_booking(db, app):
    b = add_booking(db, ANA, 4, FRI, 14, 15, total=45000)          # Bravo
    client = client_for(app, MGR_ALPHA)
    assert client.get(f"/manager/bookings/{b}/cancel").status_code == 404
    assert post(client, f"/manager/bookings/{b}/cancel",
                {"source": "business", "reason": "x"}).status_code == 404

"""
Day 6 step 5: business admin pages (admin.py) — courts & prices (+ history,
on/off), holidays & local events, coupons (+ moving scope & history), give
credit, manager & front desk staff accounts, and finding/cancelling bookings
across all locations.

conftest.py: "now" is Thu 26 Nov 2026, 10:00.
  Admin: 1, Ana: 2, Ben: 3, Desk (Alpha): 6, Manager Mia (Alpha): 7, Manager Max (Bravo): 8.
  Alpha (location 1): Tennis 1 (court 1, active, ₱500/₱650), Pickleball 1 (court 2, active, ₱400/₱550),
                      Tennis 2 (court 3, inactive, ₱500/₱650).
  Bravo (location 2): Pickleball 1 (court 4, active, ₱450/₱600).
  Existing adjustments on Mon 30 Nov: Bonifacio Day (id=1, holiday) and Alpha Promo (id=2, Alpha).
"""
import re
from datetime import date

import pytest

from app import coupons, courts, create_app, credits, events, timeutil, users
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


def post(client, url, data, token_from="/admin/"):
    page = html(client.get(token_from))
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    return client.post(url, data={**data, "csrf_token": token})


# --- Access and navigation -------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "/admin/", "/admin/courts/new", "/admin/events", "/admin/events/new",
    "/admin/coupons", "/admin/coupons/new", "/admin/credits", "/admin/staff", "/admin/bookings",
])
@pytest.mark.parametrize("who, status", [(ADMIN, 200), (MGR_ALPHA, 403), (DESK, 403), (ANA, 403)])
def test_only_admin_opens_admin_pages(app, path, who, status):
    assert client_for(app, who).get(path).status_code == status


def test_visitors_log_in_before_admin_pages(app):
    res = client_for(app).get("/admin/")
    assert res.status_code == 302 and res.headers["Location"].startswith("/login")


def test_admin_gets_manage_nav_link(app):
    assert 'href="/admin/"' in html(client_for(app, ADMIN).get("/dashboard/"))
    assert 'href="/admin/"' not in html(client_for(app, MGR_ALPHA).get("/dashboard/"))


# --- Courts & prices, history, on/off --------------------------------------------------------

def test_courts_list_shows_all_locations_and_filters_by_location(app):
    client = client_for(app, ADMIN)
    all_page = html(client.get("/admin/"))
    assert "Alpha · Tennis 1" in all_page and "Bravo · Pickleball 1" in all_page
    bravo_page = html(client.get("/admin/?location=2"))
    assert "Bravo · Pickleball 1" in bravo_page and "Alpha · Tennis 1" not in bravo_page


def test_add_court_stores_exact_centavos_and_logs_history(db, app):
    client = client_for(app, ADMIN)
    res = post(client, "/admin/courts/new", {
        "location_id": "2", "name": "Tennis 1", "sport": "tennis", "is_indoor": "1",
        "weekday_rate": "525.50", "weekend_rate": "675",
    }, token_from="/admin/courts/new")
    assert res.status_code == 302 and res.headers["Location"] == "/admin/"
    row = db.execute("SELECT * FROM courts WHERE location_id = 2 AND name = 'Tennis 1'").fetchone()
    assert (row["sport"], row["is_indoor"], row["weekday_rate_cents"], row["weekend_rate_cents"]) == \
        ("tennis", 1, 52550, 67500)

    hist = html(client.get(f"/admin/courts/{row['id']}/history"))
    assert "Created" in hist and "Location: Bravo" in hist and "Setting: Indoor" in hist
    assert "Weekday rate: ₱525.50/hr" in hist and "Weekend rate: ₱675/hr" in hist


def test_add_court_rejects_bad_inputs(db, app):
    client = client_for(app, ADMIN)
    for bad, msg in [
        ({"location_id": "1", "name": "Tennis 1", "sport": "tennis", "is_indoor": "0",
          "weekday_rate": "500", "weekend_rate": "650"}, "already has a court"),
        ({"location_id": "1", "name": "Court X", "sport": "tennis", "is_indoor": "0",
          "weekday_rate": "500.125", "weekend_rate": "650"}, "two decimal"),
        ({"location_id": "1", "name": "Court X", "sport": "tennis", "is_indoor": "0",
          "weekday_rate": "0", "weekend_rate": "650"}, "positive amount"),
        ({"location_id": "99", "name": "Court X", "sport": "tennis", "is_indoor": "0",
          "weekday_rate": "500", "weekend_rate": "650"}, "location doesn't exist"),
    ]:
        r = post(client, "/admin/courts/new", bad, token_from="/admin/courts/new")
        assert r.status_code == 422 and msg in html(r).replace("&#39;", "'")


def test_edit_court_updates_name_and_rates_only_and_logs_diff(db, app):
    client = client_for(app, ADMIN)
    form_page = html(client.get("/admin/courts/1/edit"))
    assert 'value="Tennis 1"' in form_page and 'value="500"' in form_page and 'value="650"' in form_page

    unchanged = post(client, "/admin/courts/1/edit",
                     {"name": "Tennis 1", "weekday_rate": "500", "weekend_rate": "650"},
                     token_from="/admin/courts/1/edit")
    assert unchanged.status_code == 422 and "Nothing was changed." in html(unchanged)

    # Attempting to sneak fixed fields (sport, location_id, is_indoor) is ignored by the route.
    res = post(client, "/admin/courts/1/edit",
               {"name": "Centre Court", "weekday_rate": "550.50", "weekend_rate": "700",
                "sport": "pickleball", "location_id": "2", "is_indoor": "1"},
               token_from="/admin/courts/1/edit")
    assert res.status_code == 302
    row = db.execute("SELECT * FROM courts WHERE id = 1").fetchone()
    assert (row["name"], row["weekday_rate_cents"], row["weekend_rate_cents"]) == \
        ("Centre Court", 55050, 70000)
    assert (row["sport"], row["location_id"], row["is_indoor"]) == ("tennis", 1, 0)

    hist = html(client.get("/admin/courts/1/history"))
    assert "Name: Tennis 1 → Centre Court" in hist
    assert "Weekday rate: ₱500/hr → ₱550.50/hr" in hist
    assert "Weekend rate: ₱650/hr → ₱700/hr" in hist


def test_admin_can_turn_any_court_off_and_back_on(db, app):
    b = add_booking(db, ANA, 4, FRI, 14, 15, total=45000)           # Bravo court 4
    client = client_for(app, ADMIN)
    preview = html(client.get("/admin/courts/4/off"))
    assert "1 upcoming booking" in preview and "₱450 total" in preview
    res = post(client, "/admin/courts/4/off", {"reason": "Flooded"}, token_from="/admin/courts/4/off")
    assert res.status_code == 302
    assert db.execute("SELECT is_active FROM courts WHERE id = 4").fetchone()[0] == 0
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (b,)).fetchone()[0] == "cancelled"

    on_res = post(client, "/admin/courts/4/on", {})
    assert on_res.status_code == 302
    assert db.execute("SELECT is_active FROM courts WHERE id = 4").fetchone()[0] == 1
    assert courts.status_mismatches(db) == []

    hist = html(client.get("/admin/courts/4/history"))
    assert "Turned off" in hist and "Reason: Flooded" in hist and "Turned on" in hist


def test_missing_court_returns_404(app):
    client = client_for(app, ADMIN)
    assert client.get("/admin/courts/999/edit").status_code == 404
    assert client.get("/admin/courts/999/history").status_code == 404
    assert client.get("/admin/courts/999/off").status_code == 404


# --- Holidays & local events -----------------------------------------------------------------

def test_events_list_filters_holidays_and_locations_and_past(db, app):
    events.create(db, user(db, MGR_BRAVO), "Bravo Open", date(2026, 12, 2), date(2026, 12, 2), 1.3, NOW)
    db.execute("""INSERT INTO pricing_adjustments
                  (name, location_id, start_date, end_date, multiplier, created_by, created_at)
                  VALUES ('Past Holiday', NULL, '2026-11-01', '2026-11-01', 1.2, 1, '2026-10-15 09:00:00')""")
    db.commit()

    client = client_for(app, ADMIN)
    all_page = html(client.get("/admin/events"))
    assert "Bonifacio Day" in all_page and "Alpha Promo" in all_page and "Bravo Open" in all_page
    assert "Past Holiday" not in all_page
    assert "Past Holiday" in html(client.get("/admin/events?past=1"))

    hols = html(client.get("/admin/events?scope=holidays"))
    assert "Bonifacio Day" in hols and "Alpha Promo" not in hols and "Bravo Open" not in hols
    bravo = html(client.get("/admin/events?scope=2"))
    assert "Bravo Open" in bravo and "Bonifacio Day" not in bravo


def test_admin_creates_edits_and_deletes_holiday_and_local_event(db, app):
    client = client_for(app, ADMIN)
    # Create an all-locations holiday (location_id blank).
    res = post(client, "/admin/events/new", {
        "location_id": "", "name": "Christmas Day", "start_date": "2026-12-25",
        "end_date": "2026-12-25", "multiplier": "1.5",
    }, token_from="/admin/events/new")
    assert res.status_code == 302
    hol = db.execute("SELECT * FROM pricing_adjustments WHERE name = 'Christmas Day'").fetchone()
    assert (hol["location_id"], hol["multiplier"]) == (None, 1.5)

    # Create a local event for Bravo on the same day (local event may overlap a holiday).
    ev_res = post(client, "/admin/events/new", {
        "location_id": "2", "name": "Bravo Xmas Free", "start_date": "2026-12-25",
        "end_date": "2026-12-25", "multiplier": "0",
    }, token_from="/admin/events/new")
    assert ev_res.status_code == 302
    ev = db.execute("SELECT * FROM pricing_adjustments WHERE name = 'Bravo Xmas Free'").fetchone()
    assert (ev["location_id"], ev["multiplier"]) == (2, 0.0)

    # Edit and then delete the upcoming holiday.
    upd = post(client, f"/admin/events/{hol['id']}/edit", {
        "name": "Christmas Holiday", "start_date": "2026-12-25",
        "end_date": "2026-12-26", "multiplier": "1.4",
    }, token_from=f"/admin/events/{hol['id']}/edit")
    assert upd.status_code == 302
    assert db.execute("SELECT name, multiplier FROM pricing_adjustments WHERE id = ?",
                      (hol["id"],)).fetchone()[:] == ("Christmas Holiday", 1.4)

    post(client, f"/admin/events/{hol['id']}/delete", {}, token_from="/admin/events")
    assert db.execute("SELECT 1 FROM pricing_adjustments WHERE id = ?", (hol["id"],)).fetchone() is None


def test_admin_ends_in_progress_holiday_early(db, app):
    db.execute("""INSERT INTO pricing_adjustments
                  (name, location_id, start_date, end_date, multiplier, created_by, created_at)
                  VALUES ('Live Festival', NULL, '2026-11-25', '2026-11-29', 1.2, 1, '2026-11-20 09:00:00')""")
    hol_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    db.commit()
    client = client_for(app, ADMIN)
    assert client.get(f"/admin/events/{hol_id}/edit").status_code == 302
    res = post(client, f"/admin/events/{hol_id}/end", {}, token_from="/admin/events")
    assert res.status_code == 302
    assert db.execute("SELECT end_date FROM pricing_adjustments WHERE id = ?", (hol_id,)).fetchone()[0] == THU


# --- Coupons (all locations + moving scope) --------------------------------------------------

def _coupon_form(**overrides):
    base = {"location_id": "", "code": "ALL20", "description": "All promo",
            "discount_type": "percent", "discount_value": "20", "max_discount": "",
            "min_spend": "", "valid_from": "", "valid_until": "",
            "max_total_uses": "", "max_uses_per_customer": "", "eligible_customers": ""}
    return {**base, **overrides}


def test_admin_creates_moves_and_toggles_coupons_with_location_names_in_history(db, app):
    client = client_for(app, ADMIN)
    res = post(client, "/admin/coupons/new", _coupon_form(code="ALL20", location_id=""),
               token_from="/admin/coupons/new")
    assert res.status_code == 302
    cp = coupons.find(db, "ALL20")
    assert cp["location_id"] is None

    # Move business-wide coupon to Bravo and add an eligible customer.
    edit_res = post(client, f"/admin/coupons/{cp['id']}/edit",
                    _coupon_form(code="ALL20", location_id="2", eligible_customers="ben@t.example"),
                    token_from=f"/admin/coupons/{cp['id']}/edit")
    assert edit_res.status_code == 302
    assert coupons.find(db, "ALL20")["location_id"] == 2

    # Move it back to All locations.
    post(client, f"/admin/coupons/{cp['id']}/edit",
         _coupon_form(code="ALL20", location_id="", eligible_customers="ben@t.example"),
         token_from=f"/admin/coupons/{cp['id']}/edit")
    assert coupons.find(db, "ALL20")["location_id"] is None

    # Filter list and verify history uses location names, not raw IDs.
    assert "ALL20" in html(client.get("/admin/coupons?scope=business"))
    assert "ALL20" not in html(client.get("/admin/coupons?scope=1"))
    hist = html(client.get(f"/admin/coupons/{cp['id']}/history"))
    assert "Location: All locations → Bravo" in hist
    assert "Location: Bravo → All locations" in hist

    # Toggle off and back on.
    post(client, f"/admin/coupons/{cp['id']}/toggle", {"active": "0"}, token_from="/admin/coupons")
    assert db.execute("SELECT is_active FROM coupons WHERE id = ?", (cp["id"],)).fetchone()[0] == 0
    post(client, f"/admin/coupons/{cp['id']}/toggle", {"active": "1"}, token_from="/admin/coupons")
    assert db.execute("SELECT is_active FROM coupons WHERE id = ?", (cp["id"],)).fetchone()[0] == 1


# --- Give credit (whole business or one location) --------------------------------------------

def test_admin_gives_whole_business_and_location_credit(db, app):
    client = client_for(app, ADMIN)
    r1 = post(client, "/admin/credits",
              {"customer": "ana@t.example", "amount": "300.25", "location_id": "", "note": "VIP goodwill"},
              token_from="/admin/credits")
    assert r1.status_code == 302
    r2 = post(client, "/admin/credits",
              {"customer": "ben@t.example", "amount": "150", "location_id": "2", "note": "Bravo rain"},
              token_from="/admin/credits")
    assert r2.status_code == 302

    assert credits.balance(db, ANA) == 30025 and credits.balance(db, BEN) == 15000
    rows = db.execute("SELECT user_id, amount_cents, location_id, note FROM credit_transactions ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [(ANA, 30025, None, "VIP goodwill"), (BEN, 15000, 2, "Bravo rain")]

    page = html(client.get("/admin/credits"))
    assert "VIP goodwill" in page and "All locations" in page
    assert "Bravo rain" in page and "Bravo" in page


# --- Staff accounts (managers and front desk) ------------------------------------------------

def test_admin_invites_manager_and_front_desk_and_filters_staff(db, app):
    client = client_for(app, ADMIN)
    r1 = post(client, "/admin/staff", {
        "role": "manager", "location_id": "2", "full_name": "Nina Santos",
        "email": "Nina@t.example", "phone": "0917 888 1234",
    }, token_from="/admin/staff")
    assert r1.status_code == 302
    nina = users.find_user(db, "nina@t.example")
    assert (nina["role"], nina["location_id"], nina["phone"]) == ("manager", 2, "09178881234")
    code = db.execute("SELECT purpose FROM verification_requests WHERE user_id = ?", (nina["id"],)).fetchone()
    assert code["purpose"] == "password_reset"

    r2 = post(client, "/admin/staff", {
        "role": "front_desk", "location_id": "1", "full_name": "Rico Tan",
        "email": "rico@t.example", "phone": "",
    }, token_from="/admin/staff")
    assert r2.status_code == 302
    assert users.find_user(db, "rico@t.example")["role"] == "front_desk"

    # Reject attempting to create an admin account via forged role.
    bad = post(client, "/admin/staff", {
        "role": "admin", "location_id": "1", "full_name": "Fake Admin",
        "email": "fake@t.example", "phone": "",
    }, token_from="/admin/staff")
    assert bad.status_code == 422 and "kind of account" in html(bad).replace("&#39;", "'")

    bravo_page = html(client.get("/admin/staff?location=2"))
    assert "Nina Santos" in bravo_page and "Rico Tan" not in bravo_page


def test_admin_toggles_manager_and_front_desk_but_not_admin_or_customer(db, app):
    client = client_for(app, ADMIN)
    res = post(client, f"/admin/staff/{MGR_BRAVO}/toggle", {"active": "0"}, token_from="/admin/staff")
    assert res.status_code == 302
    assert db.execute("SELECT is_active FROM users WHERE id = ?", (MGR_BRAVO,)).fetchone()[0] == 0
    assert client_for(app, MGR_BRAVO).get("/manager/").status_code == 302

    post(client, f"/admin/staff/{MGR_BRAVO}/toggle", {"active": "1"}, token_from="/admin/staff")
    assert db.execute("SELECT is_active FROM users WHERE id = ?", (MGR_BRAVO,)).fetchone()[0] == 1

    # Cannot toggle admin or customer accounts.
    for target in (ADMIN, ANA):
        assert post(client, f"/admin/staff/{target}/toggle", {"active": "0"},
                    token_from="/admin/staff").status_code == 404
        assert db.execute("SELECT is_active FROM users WHERE id = ?", (target,)).fetchone()[0] == 1


# --- Finding and cancelling bookings across locations ----------------------------------------

def test_admin_finds_bookings_across_locations_and_filters_by_location(db, app):
    b_alpha = add_booking(db, ANA, 1, FRI, 14, 15, total=50000)
    b_bravo = add_booking(db, ANA, 4, FRI, 15, 16, total=45000)
    client = client_for(app, ADMIN)

    both = html(post(client, "/admin/bookings", {"q": "ana", "location_id": ""},
                     token_from="/admin/bookings"))
    assert f"#{b_alpha}" in both and f"#{b_bravo}" in both
    assert "Alpha · Tennis 1" in both and "Bravo · Pickleball 1" in both

    only_bravo = html(post(client, "/admin/bookings", {"q": "ana", "location_id": "2"},
                           token_from="/admin/bookings"))
    assert f"#{b_bravo}" in only_bravo and f"#{b_alpha}" not in only_bravo


def test_admin_cancels_any_locations_booking_with_custom_refund(db, app):
    b = add_booking(db, ANA, 4, THU, 16, 17, total=45000)          # Bravo, 6 h away (rule: 50%)
    client = client_for(app, ADMIN)
    page = html(client.get(f"/admin/bookings/{b}/cancel"))
    assert "Bravo · Pickleball 1" in page and 'name="refund_percent"' in page

    res = post(client, f"/admin/bookings/{b}/cancel", {
        "source": "staff_for_customer", "refund_percent": "80",
        "reason": "Admin goodwill", "expected_staff_for_customer": "22500",
    }, token_from=f"/admin/bookings/{b}/cancel")
    assert res.status_code == 302 and res.headers["Location"] == "/admin/bookings"
    tx = db.execute("SELECT amount_cents, note FROM credit_transactions WHERE booking_id = ?", (b,)).fetchone()
    assert tx["amount_cents"] == 36000 and "set by the admin (rule: 50%)" in tx["note"]

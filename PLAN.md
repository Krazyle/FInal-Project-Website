# Court Rentals Makati — Project Plan

A class project: a booking website for a tennis and pickleball business with 10 locations in Makati, with analytics dashboards. It shows how a full website would work. Emails, text messages and payments are simulated and recorded in the database.

**Submission:** the live website link, the prompt log, and an editor's note on your manual changes.
**Due:** about Tue 1 Dec 2026.

---

## 1. Users and what they can do

| Role | Can do |
|---|---|
| **Visitor** (not logged in) | Browse locations, courts, prices, availability; use the date and time search |
| **Customer** | Everything a visitor can do, plus: book (once verified), pay, cancel, see their bookings, credits and spending, manage saved payment methods, edit their profile |
| **Front desk** (one location) | Today's bookings list with customer name and phone; check in and undo check-in; book walk-ins and take cash; cancel any booking at their location, online or counter (reason required; refund decided by "for the customer" or "business reason") |
| **Manager** (one location) | Their location's dashboard and bookings; cancel bookings (reason required; can set any refund %); local events; location coupons; give credit to any customer; turn their own location's courts off and on; create front desk accounts |
| **Admin** (whole business) | The dashboard for all locations; locations, courts and court prices; holidays; coupons for all locations; give credit; create manager and front desk accounts |
| **Walk-in account** | One shared account that can't log in. Walk-ins without an account are booked under it. |

## 2. Business rules (all in `app/config.py`)

**Booking**
- Open 6:00–22:00, booked in 1-hour slots.
- Up to 3 hours per booking, and up to 2 upcoming bookings per customer.
- No back-to-back bookings over 3 hours on the same court.
- Booking opens 14 days ahead.
- One court per booking. Groups make a second booking.
- No editing a booking: cancel it and book again.

**Pricing**
- Each court has a weekday rate and a weekend rate.
- Holidays (all locations, admin) and local events (one location, admin or that location's manager) multiply the price. If both apply, the local event wins.
  - **Multiplier:** any number of 0 or more. 0 means free; there's no upper limit, and staff are responsible for typing it carefully. Only negative numbers are refused. *(Day 6, optional: the form previews the resulting price before saving.)*
  - **No overlaps within the same scope:** two holidays, or two events at one location. A local event may overlap a holiday.
  - **Only upcoming ones** can be edited or removed. One in progress can only be **ended early** (today becomes its last day). Past ones are locked. New ones can't start in the past.
- Only the admin changes court rates.
- **Courts (admin):**
  - **Adding:** a new court opens now; statistics count it from then.
  - **Name and prices** can change at any time; new bookings use the new prices, and existing bookings keep theirs.
  - **Sport, location and indoor/outdoor can't change:** that would rewrite its history in the statistics. Instead, add a new court and turn the old one off.
  - **Logging:** every change goes into `court_changes`.
- **No surprise charges:** checkout sends the total it showed, and if a rate, event or coupon changed in the meantime, the booking is refused with the new price to confirm. That's online and at the counter.

**Coupons**
- Percent off or peso amount off, one per booking.
- The admin makes coupons for all locations; a manager makes coupons for their own location.
- Each coupon has its own optional limits: dates, total uses, uses per customer, minimum spend, specific customers.
- A cancelled booking gives the coupon use back. *(The loophole this allows is parked for later.)*
- **Coupons can be changed at any time** (decided for flexibility in emergencies):
  - **Who:** the admin manages any coupon, and can move it between locations and business-wide. A manager manages only their own location's coupons, which stay at their location.
  - **What:** every field can be edited. Customers can be added or removed ("re-distributing" it), and it can be turned off and on (never deleted).
  - **Logging:** every change goes into `coupon_changes` with who, when, and each field's old and new value.
  - **No effect on the past:** bookings keep the discount they were made with. Lowering a limit below the uses so far just stops further uses.
  - **Codes** are 3–20 capital letters or digits, unique in any letter case.

**Customer cancellations**
- 24+ hours before the start: 100% back as credit.
- Less than 24 hours before: 50% back as credit.
- After the start: can't cancel.
- **No surprise refunds** (decided 27 Nov): the cancel page shows the refund first, and sends it along with "Yes, cancel it". If it changed in between (e.g. the 24-hour mark passed), the cancellation is refused and the new amount shown to confirm, the same as checkout's price guard.

**Staff cancellations:** front desk and managers can cancel at their own location, and the admin anywhere, always with a written reason. Staff must also choose **why** they're cancelling, and every cancellation records it (`bookings.cancel_source`) along with the % refunded (`bookings.refund_percent`):

| Who | Why | Refund | Allowed until |
|---|---|---|---|
| Customer (online) | customer | customer rule (100% if 24 h+ before, else 50%) | the start |
| Any staff | for the customer (they asked) | customer rule, the same as cancelling online | the start |
| Any staff | business reason (rain, repairs, a mistake) | 100% | the **end** (rain mid-game) |
| Manager / admin | either | the rule above, **or any 0–100% they choose** | as above |

- **Front desk** can't change the %: the reason they pick decides it.
- **When a manager or admin overrides the rule,** the credit note records it, e.g. "set by the manager (rule: 50%)".
- **Customers still see a turned-off court**, marked "Temporarily closed" (so they know it exists), but not the reason staff gave. It can't be booked. A location whose courts are all off is shown as temporarily closed.
  - *Known limitation (decided 27 Nov):* the database can't tell "off for repairs" from "retired for good" (e.g. the old court after a sport change), so a retired court would also show as temporarily closed. No court in the fake data is retired. A real fix would be a `retired` flag that hides it from customers but keeps it in the statistics.
- **Turning a court off** (managers at their own location, or the admin) cancels every booking on it that hasn't started yet, as a business cancellation with a 100% refund. Games in progress are left to finish. Court prices stay admin-only.

**Credits**
- Never expire.
- Used first when paying; the rest is paid with a saved method, or cash at the counter.
- Managers and the admin can give credit to anyone, with no maximum. Each credit records who gave it, where and why.

**Paying**
- Saved methods are added on a profile page, or during the first checkout.
- Only a display label like "GCash •••• 4821" is stored, never a card number.

**Walk-ins**
- Front desk books them for **today only**, and they pay cash at the counter.
- With an account: booked under their own account, and their credits are used first.
- Without an account, or if they'd rather not use it: booked under the walk-in account, with their name and phone saved on the booking.
- The walk-in account has no booking limits; the front desk applies them.

**Check-in**
- From 30 minutes before the start until the end of the slot.
- Can be undone until the slot ends.
- A booking with no check-in by the end of its slot is marked a no-show.

**Accounts**
- Sign up with an email or a phone number (or both), plus a password. The only password rule is that it can't be empty.
- The account is created **unverified**. An unverified customer can log in and browse, but must verify before booking.
- Verification and "forgot password" codes are not actually sent. Each request is recorded in the database, and the user types the demo code from `config.py`, which is listed in the README.
- "Forgot password" always shows the same message, so it doesn't reveal which accounts exist.
- Nobody, not even the admin, can set another user's password.
- **New staff accounts are invites.** The admin (any location) or a manager (own location, front desk only) creates the account with a random password nobody knows. The new person receives a simulated code and chooses their own password on the forgot-password page.
  - Staff need an email, which counts as verified straight away; a phone is optional.
  - Deactivating a staff account logs them out and blocks login, but keeps their history.
- **Profile changes:** name; adding, changing or removing your email or phone. A new or changed contact must be verified again, and your last contact can't be removed. Changing your password needs the current one.

**Time:** everything is in Manila time. Python always supplies the time, because the hosting server's clock runs on UTC.

## 3. Dashboards

**How revenue is counted**
- Revenue counts on the **day the court is used**.
- Completed bookings and no-shows count in full.
- For a cancelled booking, only the part the business kept counts.
- Bookings paid with credit count normally. The refund that created the credit was already taken off, so nothing is counted twice.
- The admin also sees **unspent credits**: court time the business still owes customers.

**How utilization is counted:** utilization = booked hours ÷ open hours.
- **Occupied hours:** completed, no-show and confirmed bookings. A no-show still blocked the court, and confirmed bookings show how full upcoming days are. Cancelled bookings freed the court, so they don't count.
- **Attended hours:** completed bookings only. The gap to occupied is the no-show effect.
- **Open hours:** an hour counts only if, when it started, the court already existed (`courts.created_at`) and was on (`court_status_changes`). Closures and new courts therefore don't distort the numbers, and utilization can't pass 100%.
- **Changes in a rate** are shown in percentage points, e.g. 42% → 45% is +3 points.
- **Peak hours** are fixed in `config.py`: weekdays 5–10 PM, weekends 7 AM–12 PM. They're used for the statistics only, not prices.

**Customer figures** (the shared walk-in account is always left out; walk-ins under their own account count):
- **Active:** at least one played booking (completed or no-show) in the period.
- **New:** no played booking at all before the period started, i.e. their first ever is in the period. On a manager's dashboard, "before" means at that location.
- **Returning** = active − new. **Repeat:** 2 or more played bookings in the period.
- **Spend** follows the revenue rule. Customer-account revenue + shared walk-in revenue = total revenue, and a test checks this.
- **Lead time:** online bookings only, since counter bookings are made on the spot.

**Loss figures:**
- **Cancellation rate** = cancelled ÷ bookings scheduled in the period, split by cause.
- **Late** = cancelled less than 24 h before the start, by the customer or for them. It's worked out from the times, not the refund %, because managers can override the %.
- **Refunded** matches the refund rows to the centavo.
- **No-show rate** = no-shows ÷ (completed + no-shows).

**Promotions, channels, seasons and locations:**
- **Coupon uses:** bookings that used the coupon and aren't cancelled, the same rule as coupon limits. **New customers brought in:** customers whose first-ever played booking used the coupon.
- **Credits are dated by when they were given or spent,** not a play date. **Unspent credit** (what the business owes customers in court time) is whole-business only, since a customer can spend credit at any location.
- **Channels:** online / counter (own account) / shared walk-in. They add up to total revenue.
- **Payment mix** (GCash, Maya, card, cash, credits) is money **paid**, not revenue, because refunds aren't split by method. It adds up to the bookings' totals.
- **Seasons:** rainy months are set in `config.RAINY_MONTHS` (June–October), shared with `seed.py`. They're compared indoor vs outdoor, with the rain effect in percentage points.
- **Location comparison** (admin only) is built from `common.py`. A test checks every row matches what the other topic files report for that location.
- **Long ranges (decided):** see "Speed on the free host" below.

**CSV export** (`analytics/export.py`):
- **Two kinds:** one CSV per dashboard section, plus raw bookings (one row per booking). Managers export their own location only; the location comparison is admin-only.
- **Money** in pesos with two decimals (`1500.50`), converted from centavos with integer maths. **Rates** as decimals (`0.4213`). **Dates** in ISO format.
- **Customers by ID only:** no names, emails or phone numbers. Staff names appear in the staff credits export.
- **Excel safety:** a BOM marker so "ñ" shows correctly, and text starting with `= + - @` gets a leading `'` so Excel can't run it as a formula.
- **Streamed row by row:** a year of raw bookings (86k rows, 13 MB) uses 0.3 MB of memory. Its revenue and refunded columns sum exactly to the dashboard totals.
- **Long ranges (decided):** see "Speed on the free host" below.

**Speed on the free host (decided 26 Nov):** the free plan runs one worker, which serves one request at a time.

| Whole business | 30 days | 1 year |
|---|---|---|
| Every dashboard section | 0.6 s | 4.6 s |
| Raw bookings export | 0.3 s | 3.1 s |

One location is always under 1 s.

- **Decision:** keep the year-long views and exports, since this is a low-traffic demo.
- **Day 6 must:**
  1. open dashboards on **Last 30 days** by default;
  2. show a **loading popup** for long ranges, so nobody refreshes and queues more requests. For downloads, the file is fetched with JavaScript, so the page knows when it has finished;
  3. note the limitation in the README.
- **In a real deployment:** several workers, plus cached or precomputed summaries, since the data keeps growing every year.

**Date filters:** Today, Last 7 days, Last 30 days, Month to date, Quarter to date, Year to date, and a custom range. Each figure shows the change from the previous period of the same length. Charts can be grouped by day, week or month.

**Metrics**

| Area | Metrics |
|---|---|
| Revenue | Trend over time, by court, by sport, average per booking |
| Utilization | Booked hours ÷ open hours, peak-hours heatmap |
| Customers | New vs returning, top spenders, average spend, how far ahead people book. **The walk-in account is left out.** |
| Losses | Cancellation rate, no-show rate, revenue lost to each |
| Coupons | Uses, discount given, revenue, new customers brought in |
| Credits | Given out, by staff member and location; unspent credit |
| Channels | Online vs counter, walk-in share of revenue, payment method mix |
| Seasonal | Rainy season vs dry season, outdoor vs indoor |
| Admin only | Location rankings and comparisons |

- Managers see the same dashboard, limited to their location.
- Every dashboard can export its data as CSV.

## 4. Technology and hosting

- **Stack:** Flask, SQLite, Jinja templates, plain JavaScript, Chart.js. Hand-written SQL, no React.
- **Mobile:** every page is designed for phones first. Tables turn into stacked cards, the availability grid scrolls sideways inside its own box, and charts resize with the screen.
- **Images:** free stock photos (Unsplash, Pexels) as WebP, with a smaller version for phones and a larger one for desktops.
- **Design (decided 2 Dec, Day 7):** **Modern Athletic Marketplace** — hard-court navy (`#0c1f3f`), court blue (`#1d5fd6`), crisp cool-gray page background (`#f3f6fb`), white cards, sporty tennis-ball lime accents (`#c8f031`), and geometric **Outfit** + **Plus Jakarta Sans** typography, unified across customer pages, staff pages, and dashboards. Photo hero on Home + thumbnails on all 10 location cards + banners on location pages. All tokens live in `:root` in `app/static/css/main.css` (linked with a `?v=` cache-busting query in `base.html`).
- **Hosting:** a public GitHub repo, with the live site on PythonAnywhere's free tier. The free tier lasts 1 month, which covers the project. `seed.py` runs once on the server.
- **Your manual edits:** keep them in separate Git commits, so the editor's note is easy to write.

## 5. Schedule

**Backend first.** All business logic and SQL go into "service" modules with no HTML, each covered by automated tests (pytest). Pages are then thin wrappers: they call a service and pass the result to a template. Design decisions wait until the logic is finished and tested.

Day 3 runs one step at a time. Each step is reviewed before the next one starts.

| Day | Work | Type |
|---|---|---|
| ✅ 1 | Database tables, config, pricing logic, fake data | Backend |
| ✅ 2 | Seed updated to the final schema, Manila time, Git and GitHub, shared layout, accounts (sign up, login, verification, forgot password), role checks, **live on PythonAnywhere** | Backend + basic pages |
| 3 | **Booking logic** (`app/booking.py` and related), one step at a time:<br>1. availability, price quotes, search across locations, booking rule checks<br>2. creating a booking: coupon checks, then credits, then payment, without double-booking<br>3. cancellations and refunds (customer 24-hour rule, staff 100%, cash refunds for shared walk-ins)<br>4. front desk: check-in and undo, automatic no-shows, walk-ins and cash<br>5. staff credits, turning a court off (cancels its bookings with 100% refunds) | Backend |
| 4 | **Analytics and management logic**, one step at a time:<br>1. date ranges, revenue, headline figures with period comparison<br>2. utilization and the peak-hours heatmap<br>3. customers, cancellations and no-shows<br>4. coupons, credits, channels, seasons, location comparison<br>5. CSV export<br>6. management: staff accounts, holidays and events, coupons, courts and prices, profile changes | Backend |
| ✅ 5 | **Customer pages:** location page, availability grid, search, checkout, my bookings, profile, payment methods, credits.<br>Plus three small read-only services the pages need, each written just before its page, since pages contain no SQL (CLAUDE.md rule 1): `venues.py` (locations and their courts as customers see them; moves the home page's SQL out of `customer.py`; named so it isn't confused with `analytics/locations.py`), `customer_bookings.py`, a customer's own bookings (the receipt on the confirmation page; upcoming vs past, using `booking_start`), and a customer's spending (following `common.KEPT_REVENUE`, so it agrees with the dashboards). No new tables or rules.<br>The look is a **plain base, not the final design** (that's Day 7). | Frontend (+ small reads) |
| ✅ 6 | **Staff pages:** front desk, manager, admin, and the Chart.js dashboards | Frontend |
| 7 | Pick the design, photos, phone testing, final upload, README for graders | Frontend + release |

There's no spare day left, so the due date (about Tue 1 Dec) needs confirming.

### Analytics code layout (`app/analytics/`)

The dashboard queries are split into one file per topic, inside a package:

| Layer | Files | May import |
|---|---|---|
| top | `export.py` (CSV) | any analytics file below |
| topics | `revenue`, `utilization`, `customers`, `losses`, `promotions`, `channels`, `trends`, `locations` | only `common` and `periods`; **never each other** |
| shared | `common.py`: the revenue rule (once), the location filter | only `periods` |
| base | `periods.py`: date ranges | nothing from the app |

**Rules:**
- Dependencies only point **down**. If two topic files need the same thing, it moves down into `common.py`. This makes circular imports impossible.
- Files import each other directly (`from .common import ...`), never through the package's `__init__.py`.
- Two tests enforce this automatically: one checks the import rules, and one imports every file on its own.
- Reconciliation tests check that the files agree, e.g. revenue = payments + credits used − refunds, and the sum of all locations = the business total.

Management logic goes next to what it manages: coupons → `coupons.py`, courts and prices → `courts.py`, staff accounts and profile changes → `users.py`, holidays and events → `events.py`.

## 6. Walk-in decisions (settled)

1. **Cancelling a booking under the shared walk-in account:** only staff can do it, for a booking made by mistake, with a reason. The cash is handed back at the counter and recorded in `cash_refunds`, so revenue stays correct. No credit is given.
2. **Coupons:** walk-ins under the shared walk-in account **can't** use coupons. Walk-ins booked under their own account can.

## 7. Handoff: where we are (Day 7 in progress, Wed 2 Dec)

Read this, HANDOFF.md (notes for a new tool), CLAUDE.md (how code is written) and the sections above (business decisions) before continuing. **Next: Day 7 step 4** (final README, full test suite, and PythonAnywhere release — wait for the user's go-ahead).

### State
- **Days 1–6 and Day 7 steps 1–3 are done.** **784 tests pass.** Day 7 steps 1–2 are pushed to GitHub; step 3 is committed locally.
- **The live site is behind.** On PythonAnywhere: `git pull`, then `python seed.py` (the database structure changed since Day 2), then Reload on the Web tab. The free account must be extended before about **24 Dec**.
- **Customer pages (Day 5)** are all in `customer.py`, templates in `templates/customer/`. Services: `venues.py`, `customer_bookings.py`, and the sign-up/verify/reset functions in `users.py`.
- **Front desk pages (Day 6 step 1)** are in `desk.py`, templates in `templates/desk/`. New service functions in `frontdesk.py` (`booking_for_desk`, `find_bookings`, `find_customer`, `walk_in_summary`, the shared `DESK_BOOKING_SQL`) and `cancellations.staff_options`. `booking.latest_start` and `booking.ENDS_AT_SQL` hold the "which hour can still be sold" and "when a booking ends" rules once.
- **Dashboard (Day 6 steps 2a–3)** is one page for managers and the admin: `dashboard_page.py` (blueprint, `/dashboard/` and `/dashboard/export/<name>`), the service `dashboard.py` (scope, period, `TILES`, `headline`, `charts`, `choose_group`, `export_choices`, `check_export`, `export_lines`, `export_csv`), the template `templates/dashboard/index.html`, `static/js/charts.js` (Chart.js 4.4.1 from cdnjs), and `static/js/dashboard.js` (loading popup and JS-fetched CSV downloads). Managers and the admin land on it after logging in. `/manager/` and `/admin/` are placeholders kept for steps 4–5.
- **Design is a plain base,** not final (Day 7). All colours, fonts and sizes are variables in `:root` in `static/css/main.css` (chart colours `--series-1/2` and heatmap `--heat-0..4` too). Templates have no inline styles. Shared pieces are in `templates/macros.html` (form fields, `availability_table`).

### How we work (the user's preferences)
- One small step at a time. After each: a **short** report (what was built, the choices to question, the checks run, what isn't done); commit; wait for the user's go-ahead ("Start step N").
- Flag every default choice not already decided here, and record the user's decisions in this file.
- Ask before pushing. Consult on hosting limitations with measured numbers; don't decide them.
- **Leaner checks (agreed 27 Nov, also in CLAUDE.md sections 5–6):** about 15–25 focused tests per step with hand-checkable numbers; run only the related tests while working and the full suite once before committing; 4–5 break checks aimed at permissions, money and location (the edit must apply exactly once, the file is restored and compared); browser checks by reading page text, at most one screenshot. The full click-through of every role happens in the step 6 day check. Search for functions instead of reading whole files. Suggest `/compact` every 2–3 steps.
- **Browser checks that log in or change data** run on a **copy** of the database at **127.0.0.1:5001**, never `localhost`, and log out afterwards. How: a scratch script copies `instance/courts.db` and runs `create_app()` with `app.config["DATABASE"]` pointing at the copy and `app.run(host="127.0.0.1", port=5001)`; add a temporary `copy-check` entry to `.claude/launch.json` (git-ignored) with `"url": "http://127.0.0.1:5001"`, and remove it afterwards. Test logins: the seed's `DEMO_PASSWORD` with `admin@courtrentals.example`, `manager.poblacion@courtrentals.example`, `frontdesk1.poblacion@courtrentals.example` (never repeat the password in chat). The browser caches `main.css`: re-load it with `?v=` in the console if a style change doesn't show.
- `tests/test_pages_have_no_sql.py` checks every Blueprint file automatically, so staff pages keep all SQL in services.

### Day 6 plan: staff pages and dashboards (confirmed 27 Nov)
The services all exist and are tested; Day 6 is mostly pages. Decided with the user on 27 Nov:
- Step 2 is split into **2a** (date filter and headline figures) and **2b** (the charts).
- **Managers can use the front desk page** for their own location (the services already allow it), so they don't need a second account.
- **One dashboard page** for managers and the admin; the admin can narrow it to one location. No separate admin copy, so the figures can't disagree.
- If Day 6 runs over, steps 4–5 share Day 7.

1. ✅ **Front desk** (`desk.py`, front desk and managers, own location only): today's list (`frontdesk.todays_bookings`), check in and undo (`check_in`, `undo_check_in`), walk-in booking with cash (`book_walk_in`, sending `expected_total_cents`), cancelling at their location with the reason and "for the customer / business reason" choice (`cancellations.refund_preview` and `cancel_booking`).
2. **Dashboard** (manager: own location; admin: all locations or one). ✅ 2a and 2b done 27 Nov. **2a:** date filter opening on **Last 30 days**; headline figures with the change from the previous period (`revenue`, `utilization`, `customers`, `losses` `compare` functions). **2b:** Chart.js charts (`over_time`, `utilization.heatmap`, `by_court`, `by_sport`, `channels.report`, `promotions.report`, `trends.report`); admin-only location rankings (`analytics/locations.report`). Charts use the `dataviz` skill.
3. ✅ **Long ranges and downloads** (done 2 Dec): a loading popup while a slow dashboard loads (whole-business queries or ranges over 90 days), plus streaming CSV downloads through `/dashboard/export/<name>` (`analytics/export.py`: `section_csv`, `bookings_csv`, `filename`) fetched via JS (`static/js/dashboard.js`) so the popup closes when the file is ready.
4. ✅ **Manager pages** (done 2 Dec in 4a + 4b): courts on/off at their location (`courts.turn_off_preview` shows upcoming bookings first), local events (`events.*`), location coupons (`coupons.*` with `history` and eligible customers), give credit (`credits.give_staff_credit` + recent list), front desk accounts (`users.create_staff_account`, `set_staff_active`, `list_staff`), and finding/cancelling bookings with any refund % (0–100%, shared `desk/cancel.html` + `cancellations.parse_refund_percent`).
5. ✅ **Admin pages** (done 2 Dec): all-location management at `/admin/` (`admin.py`, `templates/admin/*`) — courts & prices (`courts.add_court`, `update_court`, `history`, `describe_history`, on/off), holidays & local events (plus live multiplier price preview on both admin and manager event forms), coupons across all locations including moving scope between business-wide and one location (with location names in history), give credit (whole business or one location), manager & front desk accounts, and finding/cancelling bookings across all locations (with 0–100% custom refund).
6. ✅ **Day check** (done 2 Dec): walked through every role's journey in the browser on a copy DB at `127.0.0.1:5001` (visitor, customer, front desk, manager, admin — plus cross-role 403 checks and logout) and ran 5 cross-role break checks (`auth.roles_required`, `dashboard.scope`, `desk.walk_in` price guard, `cancellations.CAN_SET_REFUND`, `courts._set_active`). All passed with no bugs found.

Day 6 is the biggest day; if it runs over, steps 4–5 can share Day 7 with the design work.

**Step 1 notes (27 Nov):** the desk has four parts: Today (check in/undo), New walk-in (today's grid, where the hour under way can still be sold, then the form), Find a booking (by number, name, email or mobile; bookings that haven't ended), and Cancel (each staff reason with its refund). Customer details are only sent in POST forms, never in the page address. The admin doesn't use the desk pages (no location of their own); managers' "any refund %" comes in step 4.

**Step 2a notes (27 Nov):** one page at `/dashboard/` (managers and the admin land there after logging in). `dashboard.py` picks the 12 headline tiles in 4 sections and which way is better for each (lower cancellations are good); every figure comes unchanged from `analytics/` (a test checks this). A bad custom range falls back to the last 30 days with a note. Measured on the full data: 30 days 0.3 s, year to date 1.5 s for the whole business, 0.3 s for one location. `/manager/` and `/admin/` are kept for the management pages (steps 4–5).

**Step 2b notes (27 Nov):** below the tiles: revenue over time (tennis/pickleball stacked; day, week or month, chosen by length unless picked), revenue by court (or by location for the whole business), tennis vs pickleball as a small table, the admin's location comparison with ranks, a busy-hours heatmap table (one blue, 5 shades), channel and payment shares, coupons and credit, and the rainy season (only when the period has both seasons). Every chart has a "Show as a table" box. Chart.js 4.4.1 from cdnjs; series colours from the dataviz palette (validated). Utilization is worked out once for tiles and charts. Measured: whole business 30 days 0.6 s, year to date 4.0 s; one location under 1 s. Also agreed 27 Nov: leaner checks per step (CLAUDE.md sections 5–6).

**Step 3 notes (2 Dec):** collapsible "Download CSV" panel on `/dashboard/` with raw bookings plus every section in `analytics/export.py` (`locations` only for admin whole-business view). `/dashboard/export/<name>` streams via `stream_with_context` with a fresh `get_db()` inside the generator so Flask's teardown doesn't close SQLite mid-stream; invalid date ranges return 400 plain text instead of silently falling back to 30 days. `static/js/dashboard.js` shows `#loading-overlay` on slow filter/group submits (whole business or >90 days, via `submit` + a custom `auto-submit` event from `main.js`) and during JS-fetched CSV downloads, hiding it on completion or `pageshow` (bfcache). Measured through the route on full data: 30d raw bookings 0.40 s (1.37 MB), YTD raw bookings 3.18 s (13.28 MB), YTD locations 0.94 s.

**Step 4a notes (2 Dec):** added "Manage" link for managers in `base.html` and `/manager/` tabs (`Courts`, `Local events`, `Cancel a booking`). Small read/parse helpers added to services so pages keep zero SQL/rules: `courts.court_for` + `turn_off_preview`, `events.get_for`, and `cancellations.SOURCE_LABELS` + `parse_refund_percent` + `refund_summary`. Managers can set any 0–100% refund on both `/manager/bookings/<id>/cancel` and `/desk/bookings/<id>/cancel` (shared `desk/cancel.html`); leaving it blank keeps the "no surprise refunds" guard, while front desk cannot see or forge a custom %. All routes enforce manager role and own-location scope (404 on other locations or admin holidays).

**Step 4b notes (2 Dec):** completed `/manager/` with Coupons (`/manager/coupons`, create/edit/toggle/history, business-wide read-only with history, eligible customers by email/mobile), Give credit (`/manager/credits`, with recent location staff credits), and Front desk staff (`/manager/staff`, invite + deactivate/reactivate). Added exact `Decimal` peso parsing (`pricing.parse_pesos`, `format_pesos_input`) so no floats are ever used for money, plus thin service helpers (`coupons.get_for`, `resolve_customers`, `save_edits`, `describe_history`; `credits.recent_staff_credits`; `users.staff_for`). All 6 manager tabs are wired; `/admin/` remains the placeholder for step 5.

**Step 5 notes (2 Dec):** added "Manage" link for admin in `base.html` and built all 6 tabs under `/admin/` (`Courts & prices`, `Holidays & events`, `Coupons`, `Give credit`, `Staff`, `Cancel a booking`). Moved shared coupon form defaults/parsing (`coupons.form_defaults`, `coupons.parse_form`) down into `coupons.py` so `manager.py` and `admin.py` share one implementation with zero duplication; added `courts.parse_rate` + `courts.describe_history`, `venues.active_location_names` + `location_name_map`, optional admin scope filters in `events.list_for` / `coupons.list_for` / `users.list_staff`, and updated `frontdesk.DESK_BOOKING_SQL` + `find_bookings` so admin can search across all locations (or filter by one) and see the location name on search rows and `desk/cancel.html`. Added the optional live multiplier price preview (`Preview: a ₱500/hr court becomes ₱625/hr`) in `static/js/main.js` for both admin and manager event forms.

### Open items (parked, not forgotten)
- **Coupon loophole:** a late cancellation still gives the coupon use back (section 2, Coupons).
- **Retired courts** show as "temporarily closed", because the database can't tell them apart (section 2, Courts).
- **Fake data:** the no-show rate creeps up over time on the live site, because the seed is generated once.
- **Browser cache:** after an update, a browser can keep the old `main.css` even after a hard reload. Before release (Day 7), add a version to the stylesheet link so updates show at once.
- **Speed:** year-long whole-business views take about 4.6 s, and exports about 3.1 s (section 3). Accepted, with the Day 6 popup.

### Day 7
1. ✅ **Visual theme & layout** (done 2 Dec): applied the Modern Athletic Marketplace theme in `app/static/css/main.css` (navy header/footer, court-blue primary, lime CTAs/highlights, `Outfit` + `Plus Jakarta Sans`, tabular numbers), added `?v=20261202` cache-busting to `base.html`, upgraded Home hero + location card photo slots (`customer/index.html`, `customer/location.html`), and verified visually across customer, dashboard, and admin pages on `127.0.0.1:5001`.
2. ✅ **Responsive WebP photos** (done 2 Dec): downloaded 11 unique free Unsplash tennis/pickleball court photos (1 Home hero + 1 per Makati location), converted each to phone (`-sm.webp`, 640×360 / 768×432) and desktop (`-lg.webp`, 1280×720 / 1440×640) WebP files in `app/static/img/`, added `venues.LOCATION_PHOTOS` + `photo_for` with `hero` fallback, wired `srcset`/`sizes` + `loading="lazy"` on Home and Location pages, added a test verifying all WebP files exist, and verified every image loads HTTP 200 in the browser.
3. ✅ **Phone & desktop layout check** (done 2 Dec): audited all roles at phone width (`375×812`) on `127.0.0.1:5001` (Home + mobile Menu toggle, Location, Availability, Search, Checkout, My bookings, Account, Front desk, Manager, Admin, Dashboard). Caught and fixed two mobile horizontal-overflow bugs: wrapped the dashboard's `Tennis and pickleball` table in `.table-scroll` (`templates/dashboard/index.html`) and added `min-width: 0` on grid children (`.checkout > *`, `.chart-pair > *`, `.card-grid > *`), `overflow-wrap: anywhere` on `.desk-booking-main` & `.ledger li > span`, `overflow-x: auto` on `.chart-table`, and `min-height: 40px` on `.filter-tabs a` (`static/css/main.css`, bumped to `?v=20261202c`). Re-verified zero page-level horizontal overflow on every page.
4. **(Next.) Release & submission:** update `README.md` for graders (demo accounts, demo code, single-worker note, photo credits), run full test suite, push, and deploy to PythonAnywhere (`git pull`, `python seed.py`, Reload).

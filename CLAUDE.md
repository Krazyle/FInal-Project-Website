# How code is written in this project

Rules learned while building the backend (Days 3–4). They exist to prevent two kinds of problems we hit or nearly hit: **files that depend on each other in loops** (which crash the app at startup), and **the same rule written in two places** (which makes two pages quietly disagree). PLAN.md holds the business decisions; this file holds the rules for writing code.

## 1. Layers: dependencies only point down

```
pages (Flask blueprints: auth, customer, desk, manager, admin) + templates
   ↓
services: booking, cancellations, frontdesk, coupons, credits, payments,
          courts, events, users, verification, venues, customer_bookings,
          analytics/*
   ↓
shared helpers: pricing, timeutil, errors, filters, db, config
```

- **Pages are thin.** A page reads the form or address, calls service functions, and passes the results to a template. Pages contain no logic of their own: no SQL, no business rules, no money maths in pages or templates.
- **Services never import pages** (no `flask.request`, `g`, `session` in services). The caller passes in what they need, e.g. `user`, `now`.
- **No loops.** If two modules need the same thing, it moves DOWN into a shared module. It never goes sideways into each other. (Example: `errors.py` exists because `booking.py` and `coupons.py` both needed the error classes.)
- **`app/analytics/` has its own stricter layers** (see PLAN.md, "Analytics code layout"): `periods` → `common` → topic files (never import each other) → `export`. `tests/analytics/test_layers.py` enforces this. When adding an analytics file, its imports must pass that test.
- Import siblings directly (`from .common import x`), never through a package's `__init__.py`.

## 2. Every rule exists exactly once

Before writing a calculation or a check, search for an existing one and use it. If you need it in a second place, move it to a shared spot first.

| Rule | Lives in (only here) |
|---|---|
| Price, discount and refund maths, half-up rounding | `pricing.py` |
| Revenue rule (what counts as revenue) | `analytics/common.py` `KEPT_REVENUE` |
| Utilization rule, capacity (open hours), booked hours | `analytics/common.py` |
| Weekday numbering (Monday = 0) | `analytics/common.py` `WEEKDAY_SQL`; never use SQLite's `%w` directly |
| Comparing with the previous period (% vs points) | `analytics/common.py` `compare_figures` |
| Booking rules (limits, opening hours, double-booking) | `booking.check_booking_allowed` |
| Cancellation permissions and refunds | `cancellations.py` |
| Which channel a booking came from | `analytics/channels.CHANNEL_SQL` |
| Business numbers (limits, hours, peak hours, rainy months, codes) | `config.py` |
| Which locations and courts customers see, and which can be booked | `venues.py` |
| Changing whether a court is on or off | `courts._set_active` (updates `is_active` AND history together) |

When two files must show the same number, add a **reconciliation test** that checks they agree (e.g. the locations add up to the total revenue, and the export's revenue column sums to the dashboard).

## 3. Data and money

- **Money is integer centavos** everywhere in code and the database. Turn it into pesos only when showing it (the `peso` filter, `export.money`), using integer maths. Never use floats for money.
- **Time:** always pass `now` into service functions (pages use `timeutil.now()`, which gives Manila time). Never call `datetime.now()` in services.
- **Writes that must succeed or fail together** go in `db.write_transaction(db)`. To combine several operations, use the `*_within_transaction` variants (e.g. `cancellations.cancel_within_transaction`) rather than nesting transactions.
- **SQL:** values always go in as `?` parameters. Column names may be put into SQL text only from a fixed list in the code, and that's commented where it happens.
- **Bookings save their price when made.** Never recalculate a past booking from current rates, events or coupons.
- **Audit logs** (`coupon_changes`, `court_changes`, `court_status_changes`, `credit_transactions`) are append-only. Every staff change to them records who, when, and old → new.
- **New tables or columns:** update `schema.sql` (with comments), `seed.py`, `tests/conftest.py`, and the README note that the live site needs `python seed.py` after pulling.

## 4. Permissions

- Checked on the **server, in the service function**, not just by hiding buttons.
- A manager's or front desk user's location **always comes from their account**, never from the URL or a form.
- Errors for people are `RuleError` subclasses (`errors.py`), with messages written for the user. Pages catch `RuleError` and show the message.

## 5. Tests

- Every service function gets tests with **hand-checkable numbers**: the small dataset in `tests/conftest.py`, with the expected figures explained in the test file's opening comment.
- **Fewer, focused tests:** tests that pin a rule or a number; no near-duplicates (about 15–25 per step).
- After writing tests, **break the code on purpose** (4–5 breaks per step, aimed at the riskiest rules: permissions, money, location) and confirm the tests fail. The edit must report that it applied (count 1) before the tests run; restore the file and check it matches exactly.
- If a test fails, work out whether the test or the code is wrong **before** changing either, and say which.
- Check speed on the full fake data (`instance/courts.db`) for anything that reads a lot of bookings.
- **While working, run only the tests for the files touched;** run the full suite once before committing.
- **Browser checks per step:** read page text (`get_page_text`, `javascript_tool`), at most one screenshot for layout. The full click-through of each role is in the day check.
- **Browser walkthroughs that log in or change data** run on a copy of the database, served at `127.0.0.1` (not `localhost`), so the login doesn't carry over to the user's normal server. Log out afterwards.

## 6. Working with the user

- **Hosting limitations:** if something could tie up the single live worker for seconds, or hit another hosting limit, **describe it with measured numbers and let the user decide.** Don't pick a limit yourself. Ordinary bugs just get fixed.
- **Business-rule choices** not covered by PLAN.md: propose a default, explain it, and flag it in the report so the user can change it.
- **Work in small steps,** and report after each one: what was built, choices to question, checks run, what's not done. Keep reports short.
- **Save tokens** (agreed 27 Nov): search for the function needed instead of reading whole files; suggest `/compact` after every 2–3 steps.
- **Git:** only the `main` branch. Commit after each checked step; **ask before pushing.** The user's own edits are committed separately with `[manual]` in the message, so never mix their uncommitted changes into a commit.
- Record decisions in PLAN.md as they're made.

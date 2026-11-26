# Court Rentals Makati

A booking website for a tennis and pickleball business with 10 locations in Makati, with analytics dashboards for managers and admins. Class project. Payments, emails and text messages are simulated.

**Stack:** Python (Flask), SQLite, HTML/CSS/JavaScript, Chart.js

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python seed.py      # builds instance/courts.db with 12 months of fake data
python run.py       # http://127.0.0.1:5000
```

Running `seed.py` again deletes the database and rebuilds it, with dates relative to today.

## Project layout

| Path | What it is |
|---|---|
| `run.py` | Starts the development server |
| `seed.py` | Generates realistic fake data (see the docstring at the top of the file) |
| `app/__init__.py` | `create_app()`: builds the Flask app |
| `app/config.py` | Settings and **all business rules** (booking limits, refund policy) |
| `app/schema.sql` | Database tables, with comments explaining each one |
| `app/db.py` | Database connection helpers |
| `app/pricing.py` | Price, coupon and refund calculations, shared by the website and `seed.py` |
| `app/timeutil.py` | Current time in Manila time (the server's clock runs on UTC) |

## Deploying to PythonAnywhere

**First time**

1. Create a free **Beginner** account at pythonanywhere.com. Your username becomes the address, `https://USERNAME.pythonanywhere.com`.
2. Open **Consoles → Bash** and run:
   ```bash
   git clone https://github.com/Krazyle/FInal-Project-Website.git
   cd FInal-Project-Website
   python3.13 -m venv .venv          # use the newest python3.x the server offers
   source .venv/bin/activate
   pip install -r requirements.txt
   python seed.py
   ```
3. Open the **Web** tab → **Add a new web app** → **Manual configuration** (not the "Flask" option) → pick the **same Python version** as step 2.
4. On the Web tab:
   - **Virtualenv:** `/home/USERNAME/FInal-Project-Website/.venv`
   - **Static files:** URL `/static/` → directory `/home/USERNAME/FInal-Project-Website/app/static`
   - **Force HTTPS:** on
   - **WSGI configuration file:** open it, replace everything with [`deploy/pythonanywhere_wsgi.py`](deploy/pythonanywhere_wsgi.py), and fill in your username and a secret key
5. Press **Reload** and open your site.

**Every update after that:** push to GitHub, then in a PythonAnywhere Bash console:

```bash
cd ~/FInal-Project-Website && git pull
source .venv/bin/activate && pip install -r requirements.txt   # only if requirements.txt changed
python seed.py                                                 # only if the schema or seed data changed
```

Then press **Reload** on the Web tab.

**The free web app stops after 1 month** unless you click **"Run until 1 month from today"** on the Web tab. Nothing is deleted if it stops.

## Known limitation: speed on the free host

The live demo runs on PythonAnywhere's free plan, which has a single worker that serves one request at a time.

- **Year-long whole-business views are slow:** the admin dashboard takes about 4.6 s, and the raw bookings export about 3.1 s. Other visitors wait while it runs.
- **Normal views are fast:** dashboards open on the last 30 days (about 0.6 s), and one location's dashboard is always under 1 s.

A production deployment would use several workers, plus cached or precomputed daily summaries, because the booking history grows every year.

## Demo accounts

All demo accounts use the password in `DEMO_PASSWORD` at the top of `seed.py`.
Verification and password-reset codes aren't really sent. The code is always `DEMO_VERIFICATION_CODE` in `app/config.py`.

| Role | Email |
|---|---|
| Business admin | `admin@courtrentals.example` |
| Location manager | `manager.<location>@courtrentals.example` e.g. `manager.poblacion@…`, `manager.sanantonio@…` |
| Front desk | `frontdesk1.<location>@courtrentals.example` (and `frontdesk2.…`) |
| Customer | any customer email in the `users` table, e.g. run `SELECT email FROM users WHERE role='customer' LIMIT 5` |

Location slugs: poblacion, salcedo, legaspi, urdaneta, magallanes, dasmarinas, sanantonio, palanan, guadalupe, bangkal.

# Court Rentals Makati

A booking website for a tennis and pickleball business with 10 locations in Makati, with analytics dashboards for managers and admins. Class project. It runs locally, and all payments are fake.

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

## Demo accounts

All demo accounts use the password in `DEMO_PASSWORD` at the top of `seed.py`.

| Role | Email |
|---|---|
| Business admin | `admin@courtrentals.example` |
| Location manager | `manager.<location>@courtrentals.example` e.g. `manager.poblacion@…`, `manager.sanantonio@…` |
| Front desk | `frontdesk1.<location>@courtrentals.example` (and `frontdesk2.…`) |
| Customer | any customer email in the `users` table, e.g. run `SELECT email FROM users WHERE role='customer' LIMIT 5` |

Location slugs: poblacion, salcedo, legaspi, urdaneta, magallanes, dasmarinas, sanantonio, palanan, guadalupe, bangkal.

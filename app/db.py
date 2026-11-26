"""
Database connection helpers.

Inside the website, call get_db(): it opens one connection per request,
keeps it on Flask's `g` object, and closes it when the request ends.

Outside the website (seed.py), call connect() directly.
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import click
from flask import current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect(path):
    """Open a SQLite connection with the settings this project relies on."""
    # timeout: if another request is writing, wait up to 10 seconds for it
    # to finish instead of failing straight away.
    conn = sqlite3.connect(str(path), timeout=10)
    # Rows act like dicts: row["email"] instead of row[2].
    conn.row_factory = sqlite3.Row
    # SQLite ignores foreign keys unless each connection turns them on.
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    """Return this request's connection, opening it on first use."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(exception=None):
    """Close this request's connection, if one was opened."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def write_transaction(conn):
    """
    All-or-nothing block for changes that must not be interrupted:

        with write_transaction(db):
            ...check the slot is free...
            ...insert the booking, payment and credit rows...

    "BEGIN IMMEDIATE" takes SQLite's write lock at the START, before the
    checks run. A second request trying to book at the same moment waits
    here until the first one commits, then runs its checks and sees the
    slot is taken. Without it, both could check "free" before either one
    saves, and the court would be booked twice.

    If anything inside raises an error, every change is rolled back, so a
    booking is never saved without its payment, or the other way round.
    """
    if conn.in_transaction:
        # Earlier unsaved changes would be mixed into this transaction.
        raise RuntimeError("Commit or roll back before starting a write transaction.")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()


def init_db(conn):
    """Drop and recreate every table from schema.sql (deletes all data)."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))


@click.command("init-db")
def init_db_command():
    """Command line: `flask --app run init-db` creates empty tables."""
    init_db(get_db())
    click.echo("Created empty database tables.")


def init_app(app):
    """Connect these helpers to the Flask app (called from create_app)."""
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)

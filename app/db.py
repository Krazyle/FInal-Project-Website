"""
Database connection helpers.

Inside the website, call get_db(): it opens one connection per request,
keeps it on Flask's `g` object, and closes it when the request ends.

Outside the website (seed.py), call connect() directly.
"""
import sqlite3
from pathlib import Path

import click
from flask import current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect(path):
    """Open a SQLite connection with the settings this project relies on."""
    conn = sqlite3.connect(str(path))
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

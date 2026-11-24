"""
Accounts: sign up, log in/out, verification, forgot password, and the
role checks every other page uses.

How "logged in" works: after a correct password, the user's id is saved
in Flask's session (a cookie signed with SECRET_KEY, so it can't be
edited by the visitor). Before every request, load_logged_in_user()
reads that id and puts the user's row in g.user for pages and templates.

Role checks: decorate a page with @roles_required("manager") etc. The
check runs on the SERVER for every request. Hiding a menu link is not
security; this is.
"""
import functools
import re
import sqlite3

from flask import (Blueprint, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import config, timeutil, verification
from .db import get_db
from .timeutil import format_ts

bp = Blueprint("auth", __name__)

EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
PHONE_PATTERN = re.compile(r"09\d{9}")             # 11-digit PH mobile, e.g. 09171234567

# The page each role lands on after logging in.
ROLE_HOME = {
    "customer": "customer.index",
    "front_desk": "desk.home",
    "manager": "manager.home",
    "admin": "admin.home",
}
VERIFIED_COLUMN = {"email": "email_verified_at", "sms": "phone_verified_at"}


# --- Helpers ---------------------------------------------------------------

def normalize_email(text):
    text = (text or "").strip().lower()
    return text or None


def normalize_phone(text):
    """'0917 123 4567', '+63 917-123-4567' -> '09171234567'."""
    digits = re.sub(r"\D", "", text or "")
    if digits.startswith("63") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits or None


def find_user(db, identifier):
    """Find a user by email OR phone, whichever was typed."""
    identifier = (identifier or "").strip()
    if "@" in identifier:
        return db.execute("SELECT * FROM users WHERE email = ?",
                          (normalize_email(identifier),)).fetchone()
    phone = normalize_phone(identifier)
    if not phone:
        return None
    return db.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()


def is_verified(user):
    return bool(user["email_verified_at"] or user["phone_verified_at"])


def home_url(user):
    return url_for(ROLE_HOME[user["role"]])


def safe_next(target):
    """
    Only allow redirects to pages on THIS site. Otherwise a link like
    /login?next=https://evil.example would send people elsewhere after
    logging in (an "open redirect").
    """
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return None


def current_path():
    return request.full_path if request.query_string else request.path


# --- Runs before every request ------------------------------------------------

@bp.before_app_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND is_active = 1", (user_id,)
        ).fetchone()
        if g.user is None:      # account removed or turned off: log them out
            session.clear()


# --- Decorators used by every protected page ---------------------------------

def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            flash("Please log in first.", "info")
            return redirect(url_for("auth.login", next=current_path()))
        return view(**kwargs)
    return wrapped


def roles_required(*roles):
    """@roles_required("manager", "admin"): only these roles may open the page."""
    def decorator(view):
        @functools.wraps(view)
        @login_required
        def wrapped(**kwargs):
            if g.user["role"] not in roles:
                abort(403)
            return view(**kwargs)
        return wrapped
    return decorator


def verified_required(view):
    """For booking: customers must verify an email or phone first."""
    @functools.wraps(view)
    @login_required
    def wrapped(**kwargs):
        if not is_verified(g.user):
            flash("Please verify your account before booking.", "info")
            return redirect(url_for("auth.verify", next=current_path()))
        return view(**kwargs)
    return wrapped


# --- Sign up, log in, log out ------------------------------------------------

@bp.route("/signup", methods=("GET", "POST"))
def signup():
    if g.user:
        return redirect(home_url(g.user))
    errors = {}
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = normalize_email(request.form.get("email"))
        phone = normalize_phone(request.form.get("phone"))
        password = request.form.get("password", "")
        db = get_db()

        if not full_name:
            errors["full_name"] = "Please enter your name."
        if not email and not phone:
            errors["email"] = "Enter an email, a mobile number, or both."
        if email and not EMAIL_PATTERN.fullmatch(email):
            errors["email"] = "That email doesn't look right."
        elif email and db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            errors["email"] = "An account with this email already exists."
        if phone and not PHONE_PATTERN.fullmatch(phone):
            errors["phone"] = "Use an 11-digit mobile number, like 0917 123 4567."
        elif phone and db.execute("SELECT 1 FROM users WHERE phone = ?", (phone,)).fetchone():
            errors["phone"] = "An account with this number already exists."
        if len(password) < config.MIN_PASSWORD_LENGTH:
            errors["password"] = "Please enter a password."

        if not errors:
            try:
                cur = db.execute(
                    """INSERT INTO users (email, phone, password_hash, full_name, role, created_at)
                       VALUES (?, ?, ?, ?, 'customer', ?)""",
                    (email, phone, generate_password_hash(password), full_name,
                     format_ts(timeutil.now())),
                )
            except sqlite3.IntegrityError:
                # someone registered the same email/phone a moment ago
                errors["email"] = "An account with these details already exists."
            else:
                channel, destination = ("email", email) if email else ("sms", phone)
                verification.send_code(db, cur.lastrowid, channel, destination,
                                       verification.PURPOSE_FOR_CHANNEL[channel])
                db.commit()
                session.clear()             # fresh session for the new login
                session["user_id"] = cur.lastrowid
                flash(f"Account created. We sent a 6-digit code to "
                      f"{verification.mask(destination)}.", "success")
                return redirect(url_for("auth.verify", channel=channel))

    return render_template("auth/signup.html", errors=errors, form=request.form)


@bp.route("/login", methods=("GET", "POST"))
def login():
    if g.user:
        return redirect(home_url(g.user))
    error = None
    if request.method == "POST":
        user = find_user(get_db(), request.form.get("identifier"))
        password = request.form.get("password", "")
        # One message for every failure, so it doesn't reveal which accounts exist.
        if (user is None or user["password_hash"] is None or not user["is_active"]
                or not check_password_hash(user["password_hash"], password)):
            error = "Wrong email/mobile number or password."
        else:
            session.clear()                 # prevents "session fixation" attacks
            session["user_id"] = user["id"]
            return redirect(safe_next(request.args.get("next")) or home_url(user))
    return render_template("auth/login.html", error=error,
                           identifier=request.form.get("identifier", ""))


@bp.route("/logout", methods=("POST",))
def logout():
    # POST only: a plain link could be triggered by other sites or link prefetching.
    session.clear()
    flash("You're logged out.", "info")
    return redirect(url_for("customer.index"))


# --- Verification ---------------------------------------------------------------

@bp.route("/verify", methods=("GET", "POST"))
@login_required
def verify():
    user = g.user
    next_url = safe_next(request.args.get("next"))
    # Which contact to verify: as asked, else the first unverified one.
    channel = request.args.get("channel")
    if channel is None:
        channel = "email" if user["email"] and not user["email_verified_at"] else "sms"
    if channel not in VERIFIED_COLUMN:
        abort(404)
    destination = user["email"] if channel == "email" else user["phone"]
    column = VERIFIED_COLUMN[channel]
    if destination is None:
        flash("There's no such contact on your account.", "error")
        return redirect(home_url(user))
    if user[column]:
        flash("That's already verified.", "info")
        return redirect(next_url or home_url(user))

    db = get_db()
    purpose = verification.PURPOSE_FOR_CHANNEL[channel]
    error = None
    if request.method == "POST":
        if request.form.get("action") == "resend":
            verification.send_code(db, user["id"], channel, destination, purpose)
            db.commit()
            flash(f"We sent a new code to {verification.mask(destination)}.", "success")
            return redirect(url_for("auth.verify", channel=channel, next=next_url))

        result = verification.use_code(db, user["id"], purpose, request.form.get("code"))
        if result == "ok":
            # `column` comes from VERIFIED_COLUMN above, never from the visitor,
            # so putting it into the SQL text is safe.
            db.execute(f"UPDATE users SET {column} = ? WHERE id = ?",
                       (format_ts(timeutil.now()), user["id"]))
            db.commit()
            flash("Verified! You can now book courts.", "success")
            return redirect(next_url or home_url(user))
        error = ("That code is incorrect." if result == "wrong"
                 else "That code has expired. Send a new one below.")

    return render_template("auth/verify.html", channel=channel, next_url=next_url,
                           masked=verification.mask(destination), error=error)


# --- Forgot password -------------------------------------------------------------

@bp.route("/forgot-password", methods=("GET", "POST"))
def forgot_password():
    error = None
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        channel = "email" if "@" in identifier else "sms"
        destination = normalize_email(identifier) if channel == "email" else normalize_phone(identifier)
        if not destination:
            error = "Enter the email or mobile number on your account."
        else:
            db = get_db()
            user = find_user(db, identifier)
            can_reset = user is not None and user["password_hash"] is not None and user["is_active"]
            # Recorded either way; user_id stays empty for unknown accounts.
            verification.send_code(db, user["id"] if can_reset else None,
                                   channel, destination, "password_reset")
            db.commit()
            # Kept in the session, not the URL, so it doesn't end up in browser history.
            session["reset_identifier"] = identifier
            # Same message whether or not the account exists.
            flash("If an account uses that email or number, we sent it a 6-digit code.", "info")
            return redirect(url_for("auth.reset_password"))
    return render_template("auth/forgot_password.html", error=error)


@bp.route("/reset-password", methods=("GET", "POST"))
def reset_password():
    identifier = session.get("reset_identifier")
    if not identifier:
        return redirect(url_for("auth.forgot_password"))
    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) < config.MIN_PASSWORD_LENGTH:
            error = "Please enter a new password."
        elif password != request.form.get("confirm_password", ""):
            error = "The two passwords don't match."
        else:
            db = get_db()
            user = find_user(db, identifier)
            result = (verification.use_code(db, user["id"], "password_reset", request.form.get("code"))
                      if user else "wrong")
            if result == "ok":
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                           (generate_password_hash(password), user["id"]))
                db.commit()
                session.pop("reset_identifier", None)
                flash("Password changed. You can log in with it now.", "success")
                return redirect(url_for("auth.login"))
            # One message for wrong code, expired code and unknown account.
            error = "That code is incorrect or has expired."
    shown = normalize_email(identifier) if "@" in identifier else normalize_phone(identifier)
    return render_template("auth/reset_password.html", error=error,
                           masked=verification.mask(shown))

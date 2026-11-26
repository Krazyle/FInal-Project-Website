"""
Users: finding them, cleaning up what people type, staff accounts, and
profile changes.

No Flask here, so both the web pages (auth.py) and the service modules
(frontdesk.py...) can use it.

Staff accounts (Day 4 step 6a):
  * the admin creates managers and front desk staff at any location;
    a manager creates front desk staff at their own location only
  * INVITE, not a password: nobody may set another person's password
    (decided in planning), so a new staff account starts with a random
    password nobody knows, and the site "sends" the new person a code. They
    choose their own password on the forgot-password page.
  * staff need an email (their login); it counts as verified straight away,
    since the business issued it. A phone is optional.
  * deactivating a staff account logs them out and blocks login, but keeps
    everything they did (check-ins, credits given...) for the records
    and the dashboards.

Profile changes (any logged-in person, on their own account):
  * name; adding, changing or removing their email or phone (a new or
    changed contact must be verified again, and the last contact can't
    be removed); password (needs the current password)
"""
import re
import secrets

from werkzeug.security import check_password_hash, generate_password_hash

from . import config, verification
from .db import write_transaction
from .errors import AccountError
from .timeutil import format_ts

EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
PHONE_PATTERN = re.compile(r"09\d{9}")             # 11-digit PH mobile, e.g. 09171234567

STAFF_ROLES = ("manager", "front_desk")
# Which staff roles each role may create (and deactivate).
CAN_MANAGE = {"admin": ("manager", "front_desk"), "manager": ("front_desk",)}
CONTACT_COLUMNS = {"email": ("email", "email_verified_at"), "sms": ("phone", "phone_verified_at")}


# --- Finding users and cleaning input -------------------------------------------------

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


def get_user(db, user_id):
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def _check_email(db, email, exclude_user_id=None):
    if not email or not EMAIL_PATTERN.fullmatch(email):
        raise AccountError("Enter a valid email address.")
    taken = db.execute("SELECT id FROM users WHERE email = ? AND id IS NOT ?",
                       (email, exclude_user_id)).fetchone()
    if taken:
        raise AccountError("An account with this email already exists.")


def _check_phone(db, phone, exclude_user_id=None):
    if not PHONE_PATTERN.fullmatch(phone or ""):
        raise AccountError("Use an 11-digit mobile number, like 0917 123 4567.")
    taken = db.execute("SELECT id FROM users WHERE phone = ? AND id IS NOT ?",
                       (phone, exclude_user_id)).fetchone()
    if taken:
        raise AccountError("An account with this mobile number already exists.")


# --- Staff accounts --------------------------------------------------------------------

def create_staff_account(db, actor, role, full_name, email, location_id, now, phone=None):
    """
    Create a manager or front desk account and "send" its invite code.
    A manager's new staff always belong to the manager's own location.
    Returns the new user's id.
    """
    if role not in CAN_MANAGE.get(actor["role"], ()):
        raise AccountError("You can't create that kind of account.")
    if actor["role"] == "manager":
        location_id = actor["location_id"]
    full_name = (full_name or "").strip()
    if not full_name:
        raise AccountError("Enter the person's name.")
    email = normalize_email(email)
    phone = normalize_phone(phone)

    with write_transaction(db):
        _check_email(db, email)
        if phone:
            _check_phone(db, phone)
        location = db.execute("SELECT is_active FROM locations WHERE id = ?", (location_id,)).fetchone()
        if location is None or not location["is_active"]:
            raise AccountError("Choose an open location.")
        cur = db.execute(
            """INSERT INTO users (email, phone, password_hash, full_name, role, location_id,
                                  email_verified_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            # A random password nobody knows: the account can't be logged into
            # until its owner sets a password with the invite code.
            (email, phone, generate_password_hash(secrets.token_urlsafe(32)), full_name, role,
             location_id, format_ts(now), format_ts(now)),
        )
        verification.send_code(db, cur.lastrowid, "email", email, "password_reset")
    return cur.lastrowid


def _load_staff_for(db, actor, user_id):
    target = get_user(db, user_id)
    if target is None or target["role"] not in STAFF_ROLES:
        raise AccountError("That staff account wasn't found.")
    if target["role"] not in CAN_MANAGE.get(actor["role"], ()):
        raise AccountError("You can't manage that account.")
    if actor["role"] == "manager" and target["location_id"] != actor["location_id"]:
        raise AccountError("You can only manage staff at your own location.")
    return target


def set_staff_active(db, actor, user_id, active):
    """Deactivate (or reactivate) a staff account. Their history stays."""
    with write_transaction(db):
        target = _load_staff_for(db, actor, user_id)
        if bool(target["is_active"]) == bool(active):
            raise AccountError("That account is already " + ("active." if active else "deactivated."))
        db.execute("UPDATE users SET is_active = ? WHERE id = ?", (int(active), user_id))


def list_staff(db, actor):
    """The staff this actor manages: the admin sees all, a manager their front desk."""
    if actor["role"] == "admin":
        sql, params = "u.role IN ('manager', 'front_desk')", []
    elif actor["role"] == "manager":
        sql, params = "u.role = 'front_desk' AND u.location_id = ?", [actor["location_id"]]
    else:
        raise AccountError("You can't manage staff.")
    return db.execute(
        f"""SELECT u.id, u.full_name, u.email, u.phone, u.role, u.is_active, u.created_at,
                   l.name AS location_name
            FROM users u JOIN locations l ON l.id = u.location_id
            WHERE {sql}
            ORDER BY l.name, u.role DESC, u.full_name""",
        params,
    ).fetchall()


# --- Profile changes (on your own account) ---------------------------------------------

def update_name(db, user, full_name):
    full_name = (full_name or "").strip()
    if not full_name:
        raise AccountError("Enter your name.")
    with write_transaction(db):
        db.execute("UPDATE users SET full_name = ? WHERE id = ?", (full_name, user["id"]))


def change_contact(db, user, channel, value, now):
    """
    Add, change or remove (value empty) your email (channel 'email') or
    phone ('sms'). A new or changed contact is unverified until its code is
    entered, so a code is "sent" to it. The last contact can't be removed.
    Returns the masked destination the code was sent to, or None if removed.
    """
    if channel not in CONTACT_COLUMNS:
        raise AccountError("Unknown contact type.")
    column, verified_column = CONTACT_COLUMNS[channel]
    value = normalize_email(value) if channel == "email" else normalize_phone(value)

    with write_transaction(db):
        current = get_user(db, user["id"])
        other_column = "phone" if channel == "email" else "email"
        if value is None:
            if current[other_column] is None:
                raise AccountError("You can't remove your only contact. Add another one first.")
            db.execute(f"UPDATE users SET {column} = NULL, {verified_column} = NULL WHERE id = ?",
                       (user["id"],))
            return None
        if value == current[column]:
            raise AccountError("That's already on your account.")
        (_check_email if channel == "email" else _check_phone)(db, value, exclude_user_id=user["id"])
        # `column` and `verified_column` come from CONTACT_COLUMNS above, never
        # from the visitor, so putting them into the SQL text is safe.
        db.execute(f"UPDATE users SET {column} = ?, {verified_column} = NULL WHERE id = ?",
                   (value, user["id"]))
        verification.send_code(db, user["id"], channel, value, verification.PURPOSE_FOR_CHANNEL[channel])
    return verification.mask(value)


def change_password(db, user, current_password, new_password):
    """Change your own password; the current one is required."""
    current = get_user(db, user["id"])
    if not current["password_hash"] or not check_password_hash(current["password_hash"], current_password or ""):
        raise AccountError("Your current password is incorrect.")
    if len(new_password or "") < config.MIN_PASSWORD_LENGTH:
        raise AccountError("Please enter a new password.")
    with write_transaction(db):
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                   (generate_password_hash(new_password), user["id"]))

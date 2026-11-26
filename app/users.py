"""
Looking up users and cleaning up what people type.

Plain helpers with no Flask, so both the web pages (auth.py) and the
service modules (e.g. frontdesk.py) can use them.
"""
import re

EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
PHONE_PATTERN = re.compile(r"09\d{9}")             # 11-digit PH mobile, e.g. 09171234567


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

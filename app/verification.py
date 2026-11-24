"""
Simulated email and text-message codes.

Nothing is actually sent. "Sending" a code saves a row in
verification_requests, and the correct code is always
config.DEMO_VERIFICATION_CODE (listed in the README for graders).
A real system would generate a random code per request, store only its
hash, and hand it to an email/SMS provider.

These helpers don't commit; the calling route commits once all its
changes are made, so a failure halfway leaves nothing half-saved.
"""
import hmac
from datetime import timedelta

from . import config, timeutil
from .timeutil import format_ts

PURPOSE_FOR_CHANNEL = {"email": "verify_email", "sms": "verify_phone"}


def send_code(db, user_id, channel, destination, purpose):
    """Record that a code was "sent". user_id is None for unknown accounts."""
    now = timeutil.now()
    expires = now + timedelta(minutes=config.VERIFICATION_CODE_EXPIRY_MINUTES)
    db.execute(
        """INSERT INTO verification_requests
               (user_id, channel, destination, purpose, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_id, channel, destination, purpose, format_ts(now), format_ts(expires)),
    )


def use_code(db, user_id, purpose, code):
    """
    Check a typed code against the user's newest unused, unexpired request.
    Returns "ok", "wrong" or "expired". On "ok" the request is marked used,
    so the same code can't be used twice.
    """
    now = format_ts(timeutil.now())
    request_row = db.execute(
        """SELECT id FROM verification_requests
           WHERE user_id = ? AND purpose = ? AND used_at IS NULL AND expires_at > ?
           ORDER BY id DESC LIMIT 1""",
        (user_id, purpose, now),
    ).fetchone()
    if request_row is None:
        return "expired"
    if not hmac.compare_digest((code or "").strip().encode(), config.DEMO_VERIFICATION_CODE.encode()):
        return "wrong"
    db.execute("UPDATE verification_requests SET used_at = ? WHERE id = ?", (now, request_row["id"]))
    return "ok"


def mask(destination):
    """Hide most of an email/phone on screen: k***@example.com, 0917****567."""
    if not destination:
        return ""
    if "@" in destination:
        name, domain = destination.split("@", 1)
        return f"{name[:1]}***@{domain}"
    return f"{destination[:4]}****{destination[-3:]}"

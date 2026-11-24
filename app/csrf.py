"""
CSRF protection for every form.

CSRF ("cross-site request forgery"): another website could contain a
hidden form that posts to OUR site. If the visitor is logged in here,
their browser sends our login cookie along, and the form would run as
them (e.g. cancel a booking) without them knowing.

The fix: each session gets a random secret token. Every form on our
site includes it in a hidden field, and every POST without the matching
token is rejected. Another website can't read our pages, so it can't
know the token. Flask-WTF does the same thing; this is that idea in a
few lines.
"""
import hmac
import secrets

from flask import abort, request, session


def get_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_token():
    if request.method != "POST":
        return
    sent = request.form.get("csrf_token", "").encode()
    expected = session.get("csrf_token", "").encode()
    # compare_digest takes the same time whether the tokens match early or late,
    # so the comparison time can't be used to guess the token.
    if not expected or not hmac.compare_digest(sent, expected):
        abort(400, "This form expired. Go back, refresh the page and try again.")


def init_app(app):
    app.before_request(check_token)
    app.jinja_env.globals["csrf_token"] = get_token

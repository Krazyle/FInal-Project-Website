"""
The dashboard page (Day 6 step 2a), for managers and the admin.

  /dashboard/?range=30d                         the last 30 days (the default)
  /dashboard/?range=custom&start=..&end=..      any dates
  /dashboard/?location=3                        admin only: one location

A GET form, so a view can be bookmarked or shared like any page. A
manager's location always comes from their account: ?location= is ignored
for them (dashboard.scope). Pages are thin (CLAUDE.md rule 1): the choices
and figures come from dashboard.py.
"""
from flask import Blueprint, abort, g, render_template, request

from . import dashboard, timeutil
from .analytics.periods import MAX_CUSTOM_DAYS
from .auth import roles_required
from .booking import hour_label
from .db import get_db

bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")


def _whole_number(text):
    return int(text) if text and text.isdigit() else None


@bp.route("/")
@roles_required("manager", "admin")
def home():
    db, today = get_db(), timeutil.now().date()
    args = request.args
    try:
        scope = dashboard.scope(db, g.user, _whole_number(args.get("location")))
    except PermissionError:
        abort(403)
    period, notice = dashboard.choose_period(args.get("range"), args.get("start"), args.get("end"),
                                             today)
    group = dashboard.choose_group(args.get("group"), period)
    data = dashboard.charts(db, period, scope["location_id"], group)
    return render_template("dashboard/index.html", scope=scope, period=period,
                           previous=period.previous(), notice=notice, today=today,
                           ranges=dashboard.range_choices(), max_days=MAX_CUSTOM_DAYS,
                           sections=data["tiles"], data=data, hour_label=hour_label)

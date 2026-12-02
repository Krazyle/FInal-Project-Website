"""
The dashboard page (Day 6 steps 2a–3), for managers and the admin.

  /dashboard/?range=30d                         the last 30 days (the default)
  /dashboard/?range=custom&start=..&end=..      any dates
  /dashboard/?location=3                        admin only: one location
  /dashboard/export/<name>?range=30d            CSV download (section or "bookings")

A GET form, so a view can be bookmarked or shared like any page. A
manager's location always comes from their account: ?location= is ignored
for them (dashboard.scope). Pages are thin (CLAUDE.md rule 1): the choices,
figures and exports come from dashboard.py.
"""
from flask import Blueprint, Response, abort, g, render_template, request, stream_with_context

from . import dashboard, timeutil
from .analytics.export import ExportError
from .analytics.periods import MAX_CUSTOM_DAYS, PeriodError
from .auth import roles_required
from .booking import hour_label
from .db import get_db

bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")


def _whole_number(text):
    return int(text) if text and text.isdigit() else None


def _export_params(period, scope):
    params = {"range": period.key}
    if period.key == "custom":
        params["start"] = period.start.isoformat()
        params["end"] = period.end.isoformat()
    if scope["location_id"] is not None and scope["choices"]:
        params["location"] = scope["location_id"]
    return params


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
                           sections=data["tiles"], data=data, hour_label=hour_label,
                           slow_days=dashboard.SLOW_DAYS, raw_export=dashboard.RAW_EXPORT,
                           export_sections=dashboard.export_choices(scope["location_id"]),
                           export_params=_export_params(period, scope))


@bp.route("/export/<name>")
@roles_required("manager", "admin")
def export_csv(name):
    db, today = get_db(), timeutil.now().date()
    args = request.args
    try:
        period = dashboard.parse_period(args.get("range"), args.get("start"), args.get("end"),
                                        today)
        sc = dashboard.scope(db, g.user, _whole_number(args.get("location")))
        fname = dashboard.check_export(g.user, sc, name, period)
    except PermissionError:
        abort(403)
    except LookupError:
        abort(404)
    except (PeriodError, ExportError) as e:
        return Response(str(e), status=400, mimetype="text/plain; charset=utf-8")

    # Fetch a live DB connection inside the streamed context: Flask closes the
    # request's initial connection before iterating a streaming response.
    def generate():
        yield from dashboard.export_lines(get_db(), name, period, sc["location_id"])

    return Response(
        stream_with_context(generate()),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "Cache-Control": "no-store",
        },
    )

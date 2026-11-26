"""
Analytics: the numbers behind the manager and admin dashboards.

Every function here only READS the database. One file per topic:

  periods      date ranges (Today, last 7/30 days, MTD, QTD, YTD, custom)
  common       shared pieces: the revenue rule (written once), location filter
  revenue      revenue over time, by court and sport, headline figures
  (more topic files are added step by step on Day 4; see PLAN.md)

Import rules (see PLAN.md, "Analytics code layout"; enforced by
tests/analytics/test_layers.py):
  * topic files import only `common` and `periods`, never each other
  * files import each other directly (`from .common import ...`), never
    through this package
This file deliberately imports nothing, so it can never cause a circular
import. Pages use, for example:   from app.analytics import revenue

Every topic function takes `location_id`: a manager's dashboard passes
their own location (from their login, never from the URL); the admin's
passes None for the whole business. The same query serves both.
"""

"""
Builds the Flask app.

create_app() is Flask's standard "application factory" pattern: the app
is built inside a function instead of at import time, so other scripts
(like seed.py) can import from this package without starting a server.

Pages are grouped into blueprints, one per area of the site:
  auth      sign up, log in, verification, forgot password
  customer  public pages and customer pages
  desk      front desk         (/desk)
  manager   location manager   (/manager)
  admin     business admin     (/admin)
"""
from flask import Flask, render_template

from . import admin, auth, config, csrf, customer, db, desk, filters, manager


def create_app():
    app = Flask(__name__)
    app.config.from_object(config)
    config.DATABASE_PATH.parent.mkdir(exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    filters.init_app(app)

    for blueprint in (auth.bp, customer.bp, desk.bp, manager.bp, admin.bp):
        app.register_blueprint(blueprint)

    register_error_pages(app)
    return app


def register_error_pages(app):
    messages = {
        400: ("Something went wrong", "The request couldn't be handled."),
        403: ("No access", "Your account doesn't have access to this page."),
        404: ("Page not found", "We couldn't find that page."),
    }

    def handler(error):
        title, default = messages[error.code]
        # abort(400, "custom text") passes its own explanation; use it if given.
        text = error.description if error.code == 400 and error.description else default
        return render_template("error.html", title=title, message=text), error.code

    for code in messages:
        app.register_error_handler(code, handler)

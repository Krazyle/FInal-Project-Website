"""
Builds the Flask app.

create_app() is Flask's standard "application factory" pattern: the app
is built inside a function instead of at import time, so other scripts
(like seed.py) can import from this package without starting a server.
"""
from flask import Flask

from . import config, db


def create_app():
    app = Flask(__name__)
    app.config.from_object(config)
    config.DATABASE_PATH.parent.mkdir(exist_ok=True)

    db.init_app(app)

    # Temporary page so we can confirm the server runs. The customer,
    # manager, front desk and admin pages will be added as blueprints.
    @app.route("/")
    def index():
        return f"{config.BUSINESS_NAME} is running."

    return app

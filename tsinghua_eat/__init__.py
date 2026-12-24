"""清華吃 Tsing Hua Eat：Flask + htpy + HTMX。"""
import os
from pathlib import Path

from flask import Flask

from . import catalog, db, routes

ROOT = Path(__file__).resolve().parent.parent


def create_app(database=None):
    app = Flask(__name__, static_folder=str(ROOT / "static"), static_url_path="/static")
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-this-key"),
        DATABASE=str(database or os.environ.get("DATABASE", ROOT / "the.db")),
        RESTAURANTS_CSV=str(ROOT / "data" / "restaurants.csv"),
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.teardown_appcontext(db.close)
    app.register_blueprint(routes.bp)
    with app.app_context():
        db.init()
        catalog.sync_from_csv(app.config["RESTAURANTS_CSV"])
    return app

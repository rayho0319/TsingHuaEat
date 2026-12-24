"""清華吃 Tsing Hua Eat：Flask + htpy + HTMX。"""
import os
from pathlib import Path

from flask import Flask

from . import catalog, db, google, room_routes, routes  # noqa: F401  room_routes 會把房間的路由加進 routes.bp

ROOT = Path(__file__).resolve().parent.parent


def create_app(database=None, connect=None, post_form=google.post_form):
    """connect 是自訂的資料庫連線（Cloudflare D1），資料表與餐廳會在部署時匯入，不在這裡建立。"""
    app = Flask(__name__, static_folder=str(ROOT / "static"), static_url_path="/static")
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-this-key"),
        CONNECT=connect,
        POST_FORM=post_form,
        GOOGLE_CLIENT_ID=os.environ.get("GOOGLE_CLIENT_ID"),
        GOOGLE_CLIENT_SECRET=os.environ.get("GOOGLE_CLIENT_SECRET"),
        DATABASE=str(database or os.environ.get("DATABASE", ROOT / "the.db")),
        RESTAURANTS_CSV=str(ROOT / "data" / "restaurants.csv"),
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.teardown_appcontext(db.close)
    app.register_blueprint(routes.bp)
    if connect is None:
        with app.app_context():
            db.init()
            catalog.sync_from_csv(app.config["RESTAURANTS_CSV"])
    return app

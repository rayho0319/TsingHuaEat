import sys
from pathlib import Path

import fakes
import pytest

fakes.install()
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "cloudflare")]

import build_worker  # noqa: E402

from tsinghua_eat import create_app, d1, db  # noqa: E402

HTMX = {"HX-Request": "true"}
SEED = db.SCHEMA + db.INDEXES + db.BACKFILL + build_worker.seed_sql(build_worker.ROOT / "data" / "restaurants.csv")


@pytest.fixture(params=["sqlite", "d1"])
def app(request, tmp_path):
    """同一組測試分別以本機的 SQLite 與 Workers 的 D1 連線執行。"""
    if request.param == "sqlite":
        app = create_app(tmp_path / "test.db", post_form=fakes.google_token)
    else:
        database = fakes.Database(SEED)
        app = create_app(connect=lambda: d1.Connection(database), post_form=fakes.google_token)
    app.config.update(GOOGLE_CLIENT_ID=fakes.CLIENT_ID, GOOGLE_CLIENT_SECRET="secret")
    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def member(app):
    """已註冊並登入的使用者。"""
    return sign_up(app, "member")


def sign_up(app, name):
    client = app.test_client()
    assert fakes.google_login(client, account=name).headers["Location"] == "/auth/nickname"
    response = client.post("/auth/nickname", headers=HTMX, data={"username": name})
    assert response.headers["HX-Redirect"] == "/"
    return client

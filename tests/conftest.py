import hashlib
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
SEED = db.SCHEMA + build_worker.seed_sql(build_worker.ROOT / "data" / "restaurants.csv")


@pytest.fixture(params=["sqlite", "d1"])
def app(request, tmp_path):
    """同一組測試分別以本機的 SQLite 與 Workers 的 D1 連線執行。"""
    if request.param == "sqlite":
        return create_app(tmp_path / "test.db")
    database = fakes.Database(SEED)
    return create_app(connect=lambda: d1.Connection(database))


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def member(app):
    """已註冊並登入的使用者。"""
    return sign_up(app, "member")


def key(password):
    """代替瀏覽器由密碼算出的金鑰；伺服器只檢查格式。"""
    return hashlib.sha256(password.encode()).hexdigest()


def sign_up(app, name):
    client = app.test_client()
    response = client.post("/auth/register", headers=HTMX, data={"username": name, "password": key("secret123")})
    assert response.headers["HX-Refresh"] == "true"
    return client

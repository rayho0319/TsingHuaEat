import pytest

from tsinghua_eat import create_app

HTMX = {"HX-Request": "true"}


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "test.db")


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def member(app):
    """已註冊並登入的使用者。"""
    return sign_up(app, "member")


def sign_up(app, name):
    client = app.test_client()
    response = client.post("/auth/register", headers=HTMX, data={"username": name, "password": "secret123"})
    assert response.headers["HX-Refresh"] == "true"
    return client

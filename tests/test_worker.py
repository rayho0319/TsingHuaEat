"""Cloudflare Workers 入口與部署檔案。"""
import asyncio
import base64
import json
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlencode, urlsplit

import build_worker
import fakes
import pytest
import worker
from conftest import HTMX, SEED

FORM = HTMX | {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def send(monkeypatch):
    """直接呼叫 Workers 入口，並像瀏覽器一樣保留 cookie。"""
    entry = worker.Default()
    entry.env = SimpleNamespace(
        DB=fakes.Database(SEED), SECRET_KEY="test-secret",
        GOOGLE_CLIENT_ID=fakes.CLIENT_ID, GOOGLE_CLIENT_SECRET="secret",
    )
    monkeypatch.setitem(worker.app.config, "POST_FORM", fakes.google_token)
    cookies = {}

    def send(method, path, body="", headers=(), origin="https://eat.example"):
        async def read():
            return body.encode()

        headers = dict(headers)
        if cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        request = SimpleNamespace(method=method, url=origin + path, headers=headers, bytes=read)
        response = asyncio.run(entry.fetch(request))
        response.text = response.body.decode()
        for name, value in response.headers:
            if name == "Set-Cookie":
                cookies.update([value.split(";")[0].split("=", 1)])
        return response

    send.env = entry.env
    return send


def test_pages_and_encoded_query(send):
    assert "從 45 家抽一家" in send("GET", "/").text
    assert "找到 1 家" in send("GET", "/restaurants?search=%E9%BA%A5%E7%95%B6%E5%8B%9E").text
    assert send("GET", "/%E4%B8%8D%E5%AD%98%E5%9C%A8").status == 404
    assert send("HEAD", "/").body == b""


def test_login_session_is_kept_in_a_secure_cookie(send):
    location = dict(send("GET", "/auth/google").headers)["Location"]
    query = dict(parse_qsl(urlsplit(location).query))
    assert query["redirect_uri"] == "https://eat.example/auth/google/callback"
    claims = {"iss": "accounts.google.com", "aud": fakes.CLIENT_ID, "sub": "1", "nonce": query["nonce"], "exp": 9e9}
    code = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    send("GET", "/auth/google/callback?" + urlencode({"code": code, "state": query["state"]}))
    response = send("POST", "/auth/nickname", "username=member", FORM)
    cookie = dict(response.headers)["Set-Cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert ">member<" in send("GET", "/").text
    response = send("POST", "/restaurants/1/reviews", "rating=4&comment=%E5%A5%BD%E5%90%83", FORM)
    assert response.status == 200 and "好吃" in response.text


def test_requests_without_htmx_header_are_rejected(send):
    assert send("POST", "/pick").status == 400


def test_http_is_redirected_except_on_localhost(send):
    response = send("GET", "/restaurants?applied=1", origin="http://eat.example")
    assert response.status == 308
    assert dict(response.headers)["Location"] == "https://eat.example/restaurants?applied=1"
    assert send("GET", "/", origin="http://127.0.0.1:8787").status == 200


def test_missing_secret_key_is_an_error(send):
    send.env.SECRET_KEY = None
    assert send("GET", "/").status == 500


def test_seed_can_run_again_without_losing_data(send):
    send("POST", "/pick", headers=HTMX)
    database = send.env.DB
    database.connection.execute("UPDATE restaurants SET price_min = 1 WHERE id = 1")
    database.load(SEED)
    row = database.connection.execute("SELECT COUNT(*), SUM(picks), MIN(price_min) FROM restaurants").fetchone()
    assert row[0] == 45 and row[1] == 1 and row[2] > 1


def test_seed_escapes_text():
    assert build_worker.literal("Joe's; DROP") == "'Joe''s; DROP'"
    assert build_worker.literal(None) == "NULL"
    with pytest.raises(ValueError):
        build_worker.literal("a\0b")


def test_build_contains_only_what_is_needed(tmp_path):
    build_worker.build(tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {"src", "public", "d1.sql"}
    assert {p.name for p in (tmp_path / "src").iterdir()} == {"worker.py", "tsinghua_eat"}
    assert (tmp_path / "public" / "static" / "vendor" / "htmx.min.js").exists()

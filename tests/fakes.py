"""在一般 Python 中模擬 Cloudflare Workers 的執行環境，D1 以記憶體內的 SQLite 代替。"""
import base64
import json
import sqlite3
import sys
import time
from types import ModuleType
from urllib.parse import parse_qsl, urlsplit

from werkzeug.test import EnvironBuilder, run_wsgi_app

from tsinghua_eat import google


class Response:
    def __init__(self, body, status=200, headers=()):
        self.body = body.encode() if isinstance(body, str) else body
        self.status, self.headers = status, list(headers.items() if isinstance(headers, dict) else headers)


def entrypoint(app):
    """簡化版的 workers.wsgi.entrypoint。"""

    class Default:
        async def fetch(self, request):
            environ = EnvironBuilder(
                method=request.method, base_url=request.url.split("/", 3)[0] + "//" + request.url.split("/")[2],
                path="/" + request.url.split("/", 3)[3], headers=request.headers, data=await request.bytes(),
            ).get_environ()
            body, status, headers = run_wsgi_app(app, environ | {"workers.env": self.env})
            return Response(b"".join(body), int(status.split()[0]), headers)

    return Default


class Statement:
    def __init__(self, connection, sql, values=()):
        self.connection, self.sql, self.values = connection, sql, values

    def bind(self, *values):
        return Statement(self.connection, self.sql, values)

    def run(self):
        cursor = self.connection.execute(self.sql, self.values)
        rows = [dict(row) for row in cursor.fetchall()]
        self.connection.commit()
        return {"results": rows, "meta": {"changes": max(cursor.rowcount, 0), "last_row_id": cursor.lastrowid}}


class Database:
    def __init__(self, script):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.load(script)

    def load(self, script):
        self.connection.executescript(script)

    def prepare(self, sql):
        return Statement(self.connection, sql)


CLIENT_ID = "test.apps.googleusercontent.com"


def google_token(url, fields):
    """代替 Google 的換證端點；授權碼直接帶著要放進 id_token 的內容。"""
    assert url == google.TOKEN_URL and fields["client_secret"] and fields["code_verifier"]
    if fields["code"] == "expired":
        raise OSError("HTTP 400")
    return {"id_token": f"header.{fields['code']}.signature"}


def google_login(client, account="someone", page=None, state=None, **changes):
    """走完整個 Google 登入流程，回傳最後的回應。"""
    response = client.get("/auth/google", headers={"Referer": page} if page else {})
    query = dict(parse_qsl(urlsplit(response.headers["Location"]).query))
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": account}
    claims |= {"nonce": query["nonce"], "exp": time.time() + 60} | changes
    code = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return client.get("/auth/google/callback", query_string={"code": code, "state": state or query["state"]})


def module(name, **attributes):
    sys.modules[name] = ModuleType(name)
    vars(sys.modules[name]).update(attributes)


def install():
    module("pyodide")
    module("pyodide.ffi", run_sync=lambda result: result)
    module("workers.wsgi", entrypoint=entrypoint)
    module("workers", Response=Response, fetch=None, wsgi=sys.modules["workers.wsgi"])

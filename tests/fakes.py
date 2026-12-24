"""在一般 Python 中模擬 Cloudflare Workers 的執行環境，D1 以記憶體內的 SQLite 代替。"""
import sqlite3
import sys
from types import ModuleType

from werkzeug.test import EnvironBuilder, run_wsgi_app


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


def module(name, **attributes):
    sys.modules[name] = ModuleType(name)
    vars(sys.modules[name]).update(attributes)


def install():
    module("pyodide")
    module("pyodide.ffi", run_sync=lambda result: result)
    module("workers.wsgi", entrypoint=entrypoint)
    module("workers", Response=Response, wsgi=sys.modules["workers.wsgi"])

"""Cloudflare Workers 入口：交給與本機相同的 Flask 程式處理。"""
import json
from urllib.parse import urlencode, urlsplit

from flask import request as current_request
from pyodide.ffi import run_sync
from workers import Response, fetch, wsgi

from tsinghua_eat import create_app, d1


def post_form(url, fields):
    async def send():
        response = await fetch(
            url, method="POST", body=urlencode(fields),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        return json.loads(await response.text())

    return run_sync(send())


# 每個請求使用自己的資料庫連線
app = create_app(
    connect=lambda: d1.Connection(current_request.environ["workers.env"].DB),
    post_form=post_form,
)


class Default(wsgi.entrypoint(app)):
    async def fetch(self, request):
        url = urlsplit(request.url)
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1"):
            # 定位與登入都需要 HTTPS
            return Response("", status=308, headers={"Location": url._replace(scheme="https").geturl()})
        secret = getattr(self.env, "SECRET_KEY", None)
        if not secret:
            # 沒有密鑰時不使用公開的預設值，否則任何人都能偽造登入狀態
            return Response("尚未設定 SECRET_KEY", status=500)
        app.secret_key = secret
        for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
            app.config[name] = getattr(self.env, name, None)
        app.config["SESSION_COOKIE_SECURE"] = url.scheme == "https"
        return await super().fetch(request)

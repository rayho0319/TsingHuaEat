"""Cloudflare Workers 入口：交給與本機相同的 Flask 程式處理。"""
from flask import request as current_request
from workers import Response, wsgi

from tsinghua_eat import create_app, d1

# 每個請求使用自己的資料庫連線
app = create_app(connect=lambda: d1.Connection(current_request.environ["workers.env"].DB))


class Default(wsgi.entrypoint(app)):
    async def fetch(self, request):
        secret = getattr(self.env, "SECRET_KEY", None)
        if not secret:
            # 沒有密鑰時不使用公開的預設值，否則任何人都能偽造登入狀態
            return Response("尚未設定 SECRET_KEY", status=500)
        app.secret_key = secret
        app.config["SESSION_COOKIE_SECURE"] = request.url.startswith("https:")
        return await super().fetch(request)

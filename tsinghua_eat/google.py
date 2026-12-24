"""Google 登入（OpenID Connect 授權碼流程）。

只要求 openid 範圍，所以只會得到 Google 帳號的識別碼，不會取得姓名、信箱或頭像。
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

from flask import current_app

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class GoogleError(Exception):
    """無法確認使用者的 Google 帳號。"""


def is_configured():
    return bool(current_app.config["GOOGLE_CLIENT_ID"] and current_app.config["GOOGLE_CLIENT_SECRET"])


def _base64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def start(redirect_uri):
    """回傳（Google 登入網址, 需保存到登入完成的檢查值）。"""
    checks = {name: secrets.token_urlsafe(32) for name in ("state", "nonce", "verifier")}
    query = {
        "client_id": current_app.config["GOOGLE_CLIENT_ID"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid",
        "state": checks["state"],
        "nonce": checks["nonce"],
        "code_challenge": _base64(hashlib.sha256(checks["verifier"].encode()).digest()),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}", checks


def finish(code, state, checks, redirect_uri):
    """以授權碼換取並檢查身分，回傳 Google 帳號的識別碼。"""
    if not code or not checks or not hmac.compare_digest(state.encode(), checks["state"].encode()):
        raise GoogleError("state 不符")
    try:
        response = current_app.config["POST_FORM"](
            TOKEN_URL,
            {
                "code": code,
                "client_id": current_app.config["GOOGLE_CLIENT_ID"],
                "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": checks["verifier"],
            },
        )
        payload = response["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        # 這份資料由伺服器經 HTTPS 直接向 Google 取得，依 OpenID Connect 規範可不另外驗證簽章
        valid = (
            claims["iss"] in ISSUERS
            and claims["aud"] == current_app.config["GOOGLE_CLIENT_ID"]
            and claims["nonce"] == checks["nonce"]
            and claims["exp"] > time.time()
        )
        account = claims["sub"]
    except (OSError, KeyError, IndexError, TypeError, ValueError) as error:
        raise GoogleError(f"無法取得身分：{type(error).__name__}") from error
    if not valid or not account:
        raise GoogleError("身分資料不符")
    return account


def post_form(url, fields):
    """送出表單並讀取 JSON。Workers 不能使用 urllib，由 worker.py 換成自己的版本。"""
    from urllib.request import urlopen

    with urlopen(url, urlencode(fields).encode(), timeout=10) as response:
        return json.load(response)

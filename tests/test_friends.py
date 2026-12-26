"""修改暱稱與好友。"""
import re

from conftest import HTMX, sign_up
from test_app import toast

from tsinghua_eat import friends


def code(client):
    return re.search(r'data-copy="([A-Z]{3}-[A-Z]{3})"', client.get("/friends/new", headers=HTMX).text)[1]


def add(client, text):
    return client.post("/friends", headers=HTMX, data={"code": text})


def test_rename_updates_everywhere(app, member):
    sign_up(app, "taken")
    member.post("/restaurants/1/reviews", headers=HTMX, data={"rating": 4})
    rename = lambda name: member.post("/account/name", headers=HTMX, data={"username": name})  # noqa: E731
    assert "已被使用" in toast(rename("taken"))
    assert rename("一").status_code == 400
    assert rename("member").status_code == 200  # 沒有改也可以儲存
    assert rename(" 新 名字 ").headers["HX-Refresh"] == "true"
    page = member.get("/account").text
    assert "暱稱已更新" in page and ">新 名字<" in page
    assert ">新 名字<" in member.get("/restaurants/1").text


def test_friend_request_needs_acceptance(app, member):
    other = sign_up(app, "other")
    assert toast(add(member, f" {code(other).lower()} ")) == "已送出好友邀請"
    assert toast(add(member, code(other).replace("-", ""))) == "已送出好友邀請"  # 重複送出不會自己變成好友
    assert "等待對方接受" in member.get("/account").text
    page = other.get("/account").text
    assert "想加你為好友" in page and "1 個新邀請" in other.get("/").text
    assert toast(other.post("/friends/1", headers=HTMX)) == "已成為好友"
    assert "1 個新邀請" not in other.get("/").text
    for client in (member, other):
        page = client.get("/account").text
        assert "想加你為好友" not in page and "等待對方接受" not in page and "刪除好友" in page
    member.delete("/friends/2", headers=HTMX)
    assert "還沒有好友" in other.get("/account").text


def test_mutual_requests_become_friends(app, member):
    other = sign_up(app, "other")
    add(member, code(other))
    response = add(other, code(member))
    assert toast(response) == "已成為好友" and "close-modal" in response.headers["HX-Trigger"]


def test_friend_errors(client, member):
    assert add(client, "BCD-FGH").status_code == 401
    assert client.post("/friends/code", headers=HTMX).status_code == 401
    assert client.get("/friends/new", headers=HTMX).status_code == 401
    assert add(member, "AAA-AAA").status_code == 404  # 代碼不含母音，一定不存在
    for text in ("", "member1", "BCD-FG", "好友代碼六字", code(member)):
        assert add(member, text).status_code == 400
    assert member.post("/friends/99", headers=HTMX).status_code == 404


def test_account_page_hides_the_code(member):
    page = member.get("/account").text
    assert "/friends/new" in page and "friendCode" not in page and code(member) not in page


def test_friend_code_stays_until_renewed(app, member):
    other = sign_up(app, "other")
    old = code(member)
    assert code(member) == old != code(other)
    renewed = member.post("/friends/code", headers=HTMX)
    assert renewed.status_code == 200 and code(member) in renewed.text  # 彈窗直接換成新代碼
    assert code(member) != old
    assert add(other, old).status_code == 404
    assert toast(add(other, code(member))) == "已送出好友邀請"


def test_duplicate_code_is_drawn_again(app, member, monkeypatch):
    other = sign_up(app, "other")
    taken = code(other).replace("-", "")
    letters = iter(taken + "BBBCCC")
    monkeypatch.setattr(friends.secrets, "choice", lambda _: next(letters))
    member.post("/friends/code", headers=HTMX)
    assert code(member) == "BBB-CCC" and code(other).replace("-", "") == taken

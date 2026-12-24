"""修改暱稱與好友。"""
from conftest import HTMX, sign_up
from test_app import toast


def add(client, name):
    return client.post("/friends", headers=HTMX, data={"name": name})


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
    assert toast(add(member, " other ")) == "已送出好友邀請"
    assert toast(add(member, "other")) == "已送出好友邀請"  # 重複送出不會自己變成好友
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
    add(member, "other")
    assert toast(add(other, "member")) == "已成為好友"


def test_friend_errors(client, member):
    assert add(client, "member").status_code == 401
    assert add(member, "不存在").status_code == 404
    assert add(member, "member").status_code == 400
    assert member.post("/friends/99", headers=HTMX).status_code == 404

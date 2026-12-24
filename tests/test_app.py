import json

from conftest import HTMX, sign_up

from tsinghua_eat import catalog


def toast(response):
    return json.loads(response.headers["HX-Trigger"])["toast"]


def picks(app):
    with app.app_context():
        return sum(r.picks for r in catalog.all_restaurants())


def test_pages_render(client):
    for path in ("/", "/restaurants", "/groups", "/leaderboard", "/restaurants/1", "/auth/login", "/auth/register"):
        assert client.get(path).status_code == 200, path


def test_list_filters_and_paginates(client):
    assert "找到 45 家餐廳" in client.get("/restaurants").text
    assert client.get("/restaurants").text.count('class="restaurant"') == 12
    assert "找到 1 家餐廳" in client.get("/restaurants?search=麥當勞").text
    assert "沒有符合條件的餐廳" in client.get("/restaurants?search=不存在").text


def test_pick_counts_once_and_ignores_search(app, client):
    response = client.post("/pick?applied=1&search=不存在", headers=HTMX)
    assert response.status_code == 200 and "wheel" in response.text
    assert picks(app) == 1


def test_pick_without_candidates(app, client, member):
    member.post("/groups", headers=HTMX, data={"name": "空的", "kind": "include"})
    response = member.post("/pick?applied=1&group=3", headers=HTMX)
    assert response.status_code == 404 and toast(response) == "沒有符合條件的餐廳"
    assert picks(app) == 0


def test_register_and_login_errors(app, client, member):
    def post(mode, name, password):
        return client.post(f"/auth/{mode}", headers=HTMX, data={"username": name, "password": password})

    assert post("register", "ab", "secret123").status_code == 400
    assert toast(post("register", "member", "secret123")) == "帳號已被使用"
    assert post("login", "member", "wrong-password").status_code == 401
    assert post("login", "member", "secret123").headers["HX-Refresh"] == "true"
    assert "嗨，member" in client.get("/").text
    client.post("/auth/logout", headers=HTMX)
    assert "嗨，member" not in client.get("/").text


def test_members_only_actions(client):
    for path in ("/restaurants/1/reviews", "/reviews/1/like", "/groups", "/groups/1/restaurants/1"):
        assert client.post(path, headers=HTMX).status_code == 401, path


def test_requests_from_other_sites_are_rejected(app, member):
    assert member.post("/pick").status_code == 400
    assert picks(app) == 0


def test_review_is_overwritten_and_escaped(member):
    def review(rating, comment):
        return member.post("/restaurants/1/reviews", headers=HTMX, data={"rating": rating, "comment": comment})

    review(5, "第一次")
    page = review(2, "<script>alert(1)</script>").text
    assert "使用者評價 (1)" in page and "★★☆☆☆" in page and "第一次" not in page
    assert "<script>" not in page
    assert review(6, "").status_code == 400
    assert review(5, "字" * 501).status_code == 400


def test_like_toggles(app, member):
    member.post("/restaurants/1/reviews", headers=HTMX, data={"rating": 4})
    other = sign_up(app, "other")
    assert "👍 1" in other.post("/reviews/1/like", headers=HTMX).text
    assert "👍 0" in other.post("/reviews/1/like", headers=HTMX).text
    assert other.post("/reviews/99/like", headers=HTMX).status_code == 404


def test_excluded_group_hides_restaurant(member):
    member.post("/groups/2/restaurants/2", headers=HTMX)  # 群組 2 為預設的不吃清單
    assert "找到 44 家餐廳" in member.get("/restaurants").text
    assert "找到 45 家餐廳" in member.get("/restaurants?applied=1").text


def test_groups_are_private(app, member):
    other = sign_up(app, "other")
    assert other.get("/groups/1").status_code == 404
    assert other.post("/groups/1/restaurants/1", headers=HTMX).status_code == 404
    assert other.delete("/groups/1", headers=HTMX).status_code == 404
    assert "我的最愛" in member.get("/groups").text


def test_delete_group_with_items(member):
    member.post("/groups/1/restaurants/1", headers=HTMX)
    assert member.delete("/groups/1", headers=HTMX).status_code == 200
    assert "我的最愛" not in member.get("/groups").text


def test_session_of_deleted_user_is_ignored(client):
    with client.session_transaction() as session:
        session["uid"] = 999
    assert "登入" in client.get("/").text
    assert client.post("/groups", headers=HTMX, data={"name": "x"}).status_code == 401

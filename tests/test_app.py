import json
from datetime import datetime

from conftest import HTMX, key, sign_up

from tsinghua_eat import catalog, db


def toast(response):
    events = json.loads(response.headers["HX-Trigger"])
    return events.get("toast") or events["failure"]


def picks(app):
    with app.app_context():
        return sum(r.picks for r in catalog.all_restaurants())


def test_pages_render(client):
    for path in ("/", "/restaurants", "/groups", "/restaurants/1", "/auth/login", "/auth/register"):
        assert client.get(path).status_code == 200, path


def test_list_filters_and_paginates(client):
    assert "找到 45 家" in client.get("/restaurants").text
    assert client.get("/restaurants").text.count('class="restaurant"') == 12
    assert "找到 1 家" in client.get("/restaurants?search=麥當勞").text
    assert "沒有餐廳符合這些條件" in client.get("/restaurants?search=不存在").text


def test_pick_counts_once_and_ignores_search(app, client):
    response = client.post("/pick?applied=1&search=不存在", headers=HTMX)
    assert response.status_code == 200 and "wheel" in response.text
    assert picks(app) == 1


def test_pick_without_candidates(app, client, member):
    member.post("/groups", headers=HTMX, data={"name": "空的", "kind": "include"})
    response = member.post("/pick?applied=1&group=3", headers=HTMX)
    assert response.status_code == 404 and toast(response) .startswith("沒有符合條件的餐廳")
    assert picks(app) == 0


def test_register_and_login_errors(app, client, member):
    def post(mode, name, password):
        return client.post(f"/auth/{mode}", headers=HTMX, data={"username": name, "password": key(password)})

    assert post("register", "ab", "secret123").status_code == 400
    raw = {"username": "newcomer", "password": "secret123"}
    assert client.post("/auth/register", headers=HTMX, data=raw).status_code == 400  # 不接受未處理的密碼
    assert "已被使用" in toast(post("register", "member", "secret123"))
    assert post("login", "member", "wrong-password").status_code == 401
    assert post("login", "member", "secret123").headers["HX-Refresh"] == "true"
    assert ">member<" in client.get("/").text
    client.post("/auth/logout", headers=HTMX)
    assert ">member<" not in client.get("/").text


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
    assert "評價（1）" in page and "★★☆☆☆" in page and "第一次" not in page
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
    assert "找到 44 家" in member.get("/restaurants").text
    assert "找到 45 家" in member.get("/restaurants?applied=1").text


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


def test_leaderboard_lists_only_restaurants_with_activity(client):
    assert "還沒有排名" in client.get("/").text
    client.post("/pick", headers=HTMX)
    page = client.get("/").text
    assert "還沒有排名" not in page and page.count("抽中 1 次") == 1


def test_filter_count_badge(client):
    assert 'id="filterCount" class="badge" hidden' in client.get("/restaurants").text
    page = client.get("/restaurants?applied=1&budget=100&area=小吃部&area=其他").text
    assert 'id="filterCount" class="badge">4<' in page  # 預算、兩個區域、取消排除


def test_pick_button_counts_partial_matches(client):
    page = client.get("/").text
    assert "從 45 家抽一家" in page and "看這 45 家" in page
    # 沒有完全符合的店，但符合其中一項的仍可抽
    page = client.get("/?applied=1&budget=50&area=風雲樓&category=麵食").text
    assert "越容易抽中。" in page and "完全符合" not in page
    page = client.post("/pick?applied=1&budget=50&area=風雲樓&category=麵食", headers=HTMX).text
    assert "符合 2 項條件中的 1 項" in page


def test_new_conditions_appear_once_data_exists(client, app):
    assert 'name="waiting"' not in client.get("/").text
    with app.app_context(), db.get() as c:
        c.execute("UPDATE restaurants SET waiting='快', lightness='輕', type='早餐' WHERE name='麥當勞'")
    for path in ("/", "/restaurants"):
        page = client.get(path).text
        assert all(f'name="{name}"' in page for name in ("waiting", "lightness", "type"))
    page = client.get("/restaurants?applied=1&budget=300&waiting=1&type=早餐").text
    assert "找到 1 家" in page and "麥當勞" in page and "極快到快" in page


def test_open_now_applies_to_list_and_pick(client, monkeypatch):
    # 星期日清晨 5 點只有兩家 7-ELEVEN 營業
    monkeypatch.setattr("tsinghua_eat.hours.now", lambda: datetime(2026, 12, 27, 5))
    page = client.get("/restaurants?applied=1&open=1").text
    assert "找到 2 家" in page and "7-ELEVEN" in page and "麥當勞" not in page
    assert "從 2 家抽一家" in client.get("/?applied=1&open=1").text
    assert "7-ELEVEN" in client.post("/pick?applied=1&open=1", headers={"HX-Request": "true"}).text
    assert "現在沒有符合條件又在營業的餐廳" in client.get("/?applied=1&open=1&category=麵食").text
    assert "找到 45 家" in client.get("/restaurants").text


def test_position_is_optional_and_only_read_from_the_request_body(client):
    here = {"latitude": "24.7930", "longitude": "120.9931"}
    assert "直線距離約" in client.post("/pick", headers=HTMX, data=here).text
    assert "直線距離約" not in client.post("/pick", headers=HTMX).text
    assert "直線距離約" not in client.post("/pick?latitude=24.79&longitude=120.99", headers=HTMX).text
    response = client.post("/pick", headers=HTMX, data={"latitude": "x", "longitude": "999"})
    assert response.status_code == 200 and "直線距離約" not in response.text

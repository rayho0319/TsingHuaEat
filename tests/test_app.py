import json
import re
from datetime import datetime
from html import unescape
from urllib.parse import parse_qsl, urlsplit

import pytest
from conftest import HTMX, sign_up
from fakes import google_login

from tsinghua_eat import catalog, db


def toast(response):
    events = json.loads(response.headers["HX-Trigger"])
    return events.get("toast") or events["failure"]


def picks(app):
    with app.app_context():
        return sum(r.picks for r in catalog.all_restaurants())


def test_pages_render(client):
    for path in ("/", "/restaurants", "/rooms", "/account", "/restaurants/1", "/privacy", "/guide"):
        assert client.get(path).status_code == 200, path


def test_guide_is_linked_and_examples_are_inert(client):
    assert client.get("/").text.count('href="/guide"') == 2 and 'href="/guide"' in client.get("/rooms").text
    page = client.get("/guide").text
    assert page.count('<figure class="demo"') == page.count('<figure class="demo" inert aria-hidden="true"') > 8
    for target in re.findall(r'href="#(guide-\w+)"', page):
        assert f'id="{target}"' in page


def test_privacy_policy_is_linked_and_has_contact(client):
    assert 'href="/privacy"' in client.get("/").text
    assert "mailto:" in client.get("/privacy").text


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


def test_google_login_creates_account_once(app, client):
    member = sign_up(app, "小清")
    assert ">小清<" in member.get("/").text
    member.post("/auth/logout", headers=HTMX)
    assert ">小清<" not in member.get("/").text
    # 第二次登入不需要再取暱稱，並回到原本的頁面
    response = google_login(client, "小清", page="http://localhost/restaurants?applied=1")
    assert response.headers["Location"] == "/restaurants?applied=1"
    assert ">小清<" in client.get("/").text


def test_google_receives_only_what_is_needed(client):
    url = urlsplit(client.get("/auth/google").headers["Location"])
    query = dict(parse_qsl(url.query))
    assert url.netloc == "accounts.google.com" and query["scope"] == "openid"
    assert query["redirect_uri"] == "http://localhost/auth/google/callback"
    assert query["code_challenge_method"] == "S256" and "client_secret" not in query


@pytest.mark.parametrize(
    "changes",
    [{"state": "forged"}, {"state": "偽造"}, {"nonce": "x"}, {"aud": "other"}, {"iss": "https://evil.example"}, {"exp": 1}, {"sub": ""}],
)
def test_forged_google_identity_is_rejected(app, client, changes):
    sign_up(app, "member")
    assert google_login(client, **({"account": "member"} | changes)).headers["Location"] == "/"
    page = client.get("/").text
    assert "登入沒有完成" in page and ">member<" not in page


def test_google_callback_without_login(client):
    for query in ("", "?code=x&state=y", "?error=access_denied"):
        assert client.get("/auth/google/callback" + query).headers["Location"] == "/"
    client.get("/auth/google")
    with client.session_transaction() as session:
        state = session["login"]["state"]
    client.get(f"/auth/google/callback?code=expired&state={state}")
    assert "登入沒有完成" in client.get("/").text


@pytest.mark.parametrize("page", ["https://evil.example/x", "http://localhost//evil.example", "http://localhost/auth/nickname"])
def test_login_never_redirects_to_another_site(app, client, page):
    sign_up(app, "member")
    assert google_login(client, "member", page=page).headers["Location"] in ("/", "/evil.example")


def test_nickname_rules(app, client, member):
    def choose(name):
        return client.post("/auth/nickname", headers=HTMX, data={"username": name})

    assert choose("沒登入").status_code == 401
    assert client.get("/auth/nickname").headers["Location"] == "/"
    google_login(client, "another")
    assert "取個暱稱" in client.get("/auth/nickname").text
    assert "已被使用" in toast(choose("member"))
    for name in (" 一 ", "字" * 21, "看不見\u200b"):
        assert choose(name).status_code == 400
    assert choose(" 新 同學 ").headers["HX-Redirect"] == "/"
    assert ">新 同學<" in client.get("/").text


def test_login_needs_configuration(app, client):
    app.config["GOOGLE_CLIENT_SECRET"] = None
    assert client.get("/auth/google").headers["Location"] == "/"
    assert "尚未設定 Google 登入" in client.get("/").text


def test_members_only_actions(client):
    for path in ("/restaurants/1/reviews", "/reviews/1/like", "/groups", "/groups/1/restaurants/1", "/groups/1/name", "/filters", "/filters/1"):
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
    assert "找到 45 家" in member.get("/restaurants?applied=1&exclude=0").text


def test_exclude_menu_always_offers_none(client, member):
    page = client.get("/").text
    assert '<option value="" selected>無</option>' in page
    page = member.get("/").text
    assert '<option value="0">無</option><option value="2" selected>不吃清單</option>' in page
    assert '<option value="0" selected>無</option>' in member.get("/?applied=1&exclude=0").text


def test_restaurant_in_both_groups_is_never_picked(member):
    for group in (1, 2):
        member.post(f"/groups/{group}/restaurants/2", headers=HTMX)
    assert member.post("/pick?applied=1&group=1&exclude=2", headers=HTMX).status_code == 404
    assert member.post("/pick?applied=1&group=1&exclude=0", headers=HTMX).status_code == 200


def test_groups_are_private(app, member):
    other = sign_up(app, "other")
    assert other.get("/groups/1").status_code == 404
    assert other.post("/groups/1/restaurants/1", headers=HTMX).status_code == 404
    assert other.delete("/groups/1", headers=HTMX).status_code == 404
    assert "我的最愛" in member.get("/account").text


def test_delete_group_with_items(member):
    member.post("/groups/1/restaurants/1", headers=HTMX)
    assert member.delete("/groups/1", headers=HTMX).status_code == 200
    assert "我的最愛" not in member.get("/account").text


def test_session_of_deleted_user_is_ignored(client):
    with client.session_transaction() as session:
        session["uid"] = 999
    assert "登入" in client.get("/").text
    assert client.post("/groups", headers=HTMX, data={"name": "x"}).status_code == 401


def test_leaderboard_lists_only_reviewed_restaurants(client, member):
    client.post("/pick", headers=HTMX)
    assert "還沒有排名" in client.get("/").text  # 抽中次數不影響排名
    member.post("/restaurants/1/reviews", headers=HTMX, data={"rating": 5})
    page = client.get("/").text
    assert "還沒有排名" not in page and page.count("73 分，近 15 天 1 則評論") == 1


def test_filter_count_badge(client):
    assert 'id="filterCount" class="badge" hidden' in client.get("/restaurants").text
    page = client.get("/restaurants?applied=1&budget=100&area=小吃部&area=其他&exclude=0").text
    assert 'id="filterCount" class="badge">4<' in page  # 預算、兩個區域、不排除


def test_pick_button_counts_partial_matches(client):
    page = client.get("/").text
    assert "從 45 家抽一家" in page and "看這 45 家" in page
    # 沒有完全符合的店，但符合其中一項的仍可抽
    page = client.get("/?applied=1&budget=50&area=風雲樓&category=麵食").text
    assert "沒有店完全符合所有條件" in page and "只抽完全符合" not in page and "從放寬的 " in page
    page = client.post("/pick?applied=1&budget=50&area=風雲樓&category=麵食", headers=HTMX).text
    assert "符合 2 項條件中的 1 項" in page


def counts(page):
    return [int(n) for n in re.findall(r"(?:完全符合|放寬候選) <b>(\d+)</b>", page)]


def test_match_counts_are_always_shown(client):
    query = "?applied=1&budget=50&area=風雲樓&category=速食"
    for path in ("/", "/restaurants"):
        assert counts(client.get(path).text) == [45, 45]
        assert counts(client.get(path + query).text) == [0, 9]
        assert counts(client.get(path + "?applied=1&budget=300&area=水木&category=麵食").text) == [4, 21]


def test_single_preference_relaxes_to_every_available_place(app, client):
    everyone = counts(client.get("/?applied=1&budget=100").text)[1]
    for path in ("/", "/restaurants"):
        exact, relaxed = counts(client.get(path + "?applied=1&budget=100&area=水木&area=風雲樓").text)
        assert 0 < exact < relaxed == everyone
    assert "放寬候選不一定符合條件" in client.get("/?applied=1&budget=100&area=水木").text
    with app.app_context(), db.get() as c:
        c.execute("UPDATE restaurants SET lightness = '中'")
    page = client.get("/?applied=1&lightness=2").text
    assert counts(page)[0] == 0 < counts(page)[1] and "放寬候選都不符合這項條件" in page
    assert "放寬抽中，不符合你選的清淡程度" in client.post("/pick?applied=1&lightness=2", headers=HTMX).text


def test_relax_links_lead_to_matches(client):
    # 風雲樓沒有速食，提高預算也找不到，所以不提供放寬預算
    query = "?applied=1&budget=50&area=風雲樓&category=速食"
    for path in ("/", "/restaurants"):
        page = client.get(path + query).text
        links = re.findall(r'<a class="secondary" href="([^"]+)">([^<（]+)（(\d+) 家）', page)
        assert [text for _, text, _ in links] == ["放寬區域", "放寬種類"]
        for href, _, count in links:
            assert counts(client.get(unescape(href)).text)[0] == int(count)
    assert "放寬預算到 $90（1 家）" in client.get("/?applied=1&budget=50&area=小吃部&category=麵食").text


def test_rooms_link_carries_no_list_parameters(client):
    page = client.get("/restaurants?applied=1&search=麵&sort=price&budget=100").text
    assert 'href="/rooms"' in page and 'href="/rooms?' not in page
    assert 'href="/account?' in page  # 其他頁面仍保留條件


def test_paging_keeps_the_address(client):
    page = client.get("/restaurants?applied=1&search=&page=2").text
    pager = page[page.index('class="pagination"') :].split("</nav>")[0]
    assert "第 2 / 4 頁" in pager and pager.count('hx-target="#results"') == 2
    assert "href=" not in pager and "-url" not in pager
    following = unescape(re.search(r'id="nextPage"[^>]*hx-get="([^"]+)"', pager)[1])
    assert "第 3 / 4 頁" in client.get(following, headers=HTMX).text


def test_list_pick_button_says_it_relaxes(client):
    page = client.get("/restaurants?applied=1&budget=50&area=風雲樓&category=速食").text
    assert "找到 0 家" in page and "放寬條件，從 9 家抽一家" in page and "沒有店完全符合" in page
    page = client.get("/restaurants?applied=1&budget=300&area=水木&category=麵食&search=不存在").text
    assert "找到 0 家" in page and "清除搜尋文字（4 家）" in page and "搜尋文字不影響抽選" in page


def test_pick_only_exact_matches(client):
    query = "?applied=1&budget=300&area=水木&category=麵食"
    page = client.get("/" + query).text
    assert "只抽完全符合的 4 家" in page and "看這 4 家" in page
    assert "只抽完全符合" not in client.get("/").text  # 沒有設定偏好時，每家都完全符合
    for _ in range(5):
        result = client.post("/pick" + query, headers=HTMX, data={"exact": "1"}).text
        assert result.count("--angle") == 4 and "符合 2 項條件中的 2 項" in result
        again = json.loads(unescape(re.search(r'hx-vals="([^"]+)"', result)[1]))
        assert again["exact"] == "1"  # 再抽一次時維持相同範圍，並跳過剛抽到的店
        assert client.post("/pick" + query, headers=HTMX, data=again).text.count("--angle") == 3
    assert "exact" not in client.post("/pick" + query, headers=HTMX).text


def test_new_conditions_appear_once_data_exists(client, app):
    with app.app_context(), db.get() as c:
        c.execute("UPDATE restaurants SET waiting=NULL, lightness=NULL, type=NULL")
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
    # 只有一項偏好時改從其他營業中的店抽；兩項都不符合時就沒有候選
    assert counts(client.get("/?applied=1&open=1&category=麵食").text) == [0, 2]
    assert "現在沒有符合條件又在營業的餐廳" in client.get("/?applied=1&open=1&category=麵食&area=水木").text
    assert "找到 45 家" in client.get("/restaurants").text


def test_position_is_optional_and_only_read_from_the_request_body(client):
    here = {"latitude": "24.7930", "longitude": "120.9931"}
    assert "直線距離約" in client.post("/pick", headers=HTMX, data=here).text
    assert "直線距離約" not in client.post("/pick", headers=HTMX).text
    assert "直線距離約" not in client.post("/pick?latitude=24.79&longitude=120.99", headers=HTMX).text
    response = client.post("/pick", headers=HTMX, data={"latitude": "x", "longitude": "999"})
    assert response.status_code == 200 and "直線距離約" not in response.text

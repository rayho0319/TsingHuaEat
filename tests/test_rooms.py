"""一起選的房間。使用者 1 是房主，2、3 是成員；群組 1、2 屬於使用者 1，3、4 屬於 2。"""
import re
from datetime import datetime, timedelta

import pytest
from conftest import HTMX, sign_up
from fakes import google_login
from test_app import counts, picks, toast

from tsinghua_eat import catalog, db, hours, rooms, weights


@pytest.fixture
def host(app):
    return sign_up(app, "房主")


@pytest.fixture
def guest(app, host):
    return sign_up(app, "客人")


@pytest.fixture
def room(host):
    """房間的網址。"""
    return host.post("/rooms", headers=HTMX).headers["HX-Redirect"]


@pytest.fixture
def joined(room, guest):
    assert guest.post(room + "/join", headers=HTMX).headers["HX-Redirect"] == room
    return room


def choose(client, room, **conditions):
    data = {"budget": "300", "waiting": "3", "lightness": ["0", "3"], "group": "", "exclude": "0"} | conditions
    response = client.post(room + "/filters", headers=HTMX, data=data)
    assert response.status_code == 200
    return response.text


def votes(page, name):
    return [int(n) for n in re.findall(rf'id="n-{name}-\d"[^>]*>(\d+)<', page)]


def drawable(page):
    return counts(page)[1]


def version(page):
    return re.search(r'name="version" value="(\d+)"', page)[1]


def test_only_rooms_use_the_new_interface(host, joined):
    for path in ("/", "/restaurants"):
        assert 'class="votes' not in host.get(path).text
    page = host.get(joined).text
    assert "房主</span>的房間" in page and "成員（2）" in page and "openExternalBrowser=1" in page


def test_joining_needs_login_and_returns_to_the_room(app, client, room):
    page = client.get(room + "?openExternalBrowser=1").text
    assert "登入後就能加入" in page and "成員" not in page
    assert client.post(room + "/join", headers=HTMX).status_code == 401
    sign_up(app, "新人")
    response = google_login(client, "新人", page=f"http://localhost{room}?openExternalBrowser=1")
    assert response.headers["Location"].startswith(room)
    assert "加入房間" in client.get(room).text


def test_only_one_open_room_per_host(host, room):
    assert host.post("/rooms", headers=HTMX).headers["HX-Redirect"] == room
    assert "回到房間" in host.get("/rooms").text and ">創建房間<" not in host.get("/rooms").text


def test_choices_add_up(host, guest, joined):
    choose(host, joined, budget="200", waiting="2", lightness=["0", "1"], area=["水木", "小吃部"], open="1")
    page = choose(guest, joined, budget="120", waiting="0", area="水木", category="麵食")
    assert votes(page, "area") == [1, 2, 0, 0] and votes(page, "category") == [1, 0, 0, 0]
    assert votes(page, "open") == [1]
    assert "<strong>$120</strong>（客人）" in page


def test_waiting_adds_up_as_a_prefix(host, guest, joined, app):
    with app.app_context():
        with db.get() as c:
            c.execute("UPDATE restaurants SET waiting = '中', lightness = '輕'")
    choose(host, joined, waiting="2", lightness=["0", "2"])
    page = choose(guest, joined, waiting="0")
    assert votes(page, "waiting") == [2, 1, 1, 0]
    assert votes(page, "lightness") == [2, 2, 1]  # 不限的人每一格都算


def test_everyones_exclusions_apply_and_candidates_get_votes(host, guest, joined):
    host.post("/groups/2/restaurants/2", headers=HTMX)
    guest.post("/groups/4/restaurants/3", headers=HTMX)
    guest.post("/groups/3/restaurants/4", headers=HTMX)
    choose(host, joined, exclude="2")
    page = choose(guest, joined, exclude="4")
    assert drawable(page) == 43 and "共跳過 2 家" in page
    assert drawable(choose(guest, joined, exclude="4", group="3")) == 1  # 只有一家得票
    # 別人的群組不會生效
    assert drawable(choose(guest, joined, exclude="4", group="1")) == 43


def test_default_exclude_group_applies_after_joining(host, guest, room):
    guest.post("/groups/4/restaurants/3", headers=HTMX)
    guest.post(room + "/join", headers=HTMX)
    assert "共跳過 1 家" in guest.get(room).text


def test_weight_follows_votes(app):
    with app.app_context():
        shops = catalog.all_restaurants()
    people = [
        rooms.Member(1, "a", catalog.Filters(budget=300, areas=("水木",)), None, frozenset()),
        rooms.Member(2, "b", catalog.Filters(budget=300, areas=("水木",), categories=("麵食",)), None, frozenset()),
    ]
    options = rooms.candidates(shops, people)
    by_votes = dict((votes, r) for r, votes in options.drawable)
    assert options.asked == 3 and sorted(by_votes) == [1, 2, 3]
    assert by_votes[3].area_group == "水木" and by_votes[3].category == "麵食"
    # 只有一個人時，與一般抽選的比例相同
    assert weights.room_weight(2, 1) / weights.room_weight(1, 1) == weights.weight({"a": True, "b": True})
    assert weights.room_weight(4, 2) == weights.room_weight(2, 1)


def merged(page):
    return re.search(r"合併條件：([^<]*)", page)[1]


def test_exact_matches_use_the_union_of_choices(host, guest, joined):
    choose(host, joined, area="水木", category="麵食")
    page = choose(guest, joined, area="小吃部")
    assert merged(page) == "小吃部、水木｜麵食"
    # 完全符合的店，與一個人自己選了聯集時相同
    alone = host.get("/?applied=1&budget=300&area=水木&area=小吃部&category=麵食").text
    assert counts(page) == counts(alone) and 0 < counts(page)[0] < counts(page)[1]
    page = host.get(joined).text
    assert f"只抽完全符合的 {counts(page)[0]} 家" in page and "只抽完全符合" not in guest.get(joined).text


def test_single_merged_condition_relaxes_to_everything(host, guest, joined):
    choose(host, joined, area="水木")
    page = choose(guest, joined, area="小吃部")  # 兩人選同一項，合併後仍是一項
    assert 0 < counts(page)[0] < counts(page)[1] == 45 and "放寬候選不一定符合條件" in page


def test_waiting_and_lightness_ignore_members_without_limits(app, host, guest, joined):
    with app.app_context(), db.get() as c:
        c.execute("UPDATE restaurants SET waiting = '慢', lightness = '中'")
        c.execute("UPDATE restaurants SET waiting = '快', lightness = '輕' WHERE id = 1")
        c.execute("UPDATE restaurants SET waiting = '中', lightness = '重' WHERE id = 2")
    # 另一人沒有限制，不會讓這一項失去作用
    assert counts(choose(host, joined, waiting="1", lightness=["0", "1"])) == [1, 1]
    page = choose(guest, joined, waiting="2", lightness=["2", "3"])
    assert counts(page) == [2, 2] and merged(page) == "等待極快到中｜清淡程度輕或重"
    exact = counts(choose(guest, joined, waiting="2", lightness=["1", "3"]))[0]
    page = choose(host, joined, waiting="2", lightness=["0", "2"])
    assert exact == 2 and merged(page) == "等待極快到中｜清淡程度輕到重"


def test_candidate_groups_are_merged(host, guest, joined):
    host.post("/groups/1/restaurants/1", headers=HTMX)
    guest.post("/groups/3/restaurants/2", headers=HTMX)
    choose(host, joined, group="1")
    page = choose(guest, joined, group="3")
    assert counts(page) == [2, 2] and merged(page) == "候選群組共 2 家"
    # 只限制完全符合的店；其他人選的條件仍可放寬抽到
    exact, relaxed = counts(choose(guest, joined, group="3", area="水木"))
    assert exact <= 2 < relaxed


def test_draw_only_exact_matches(host, guest, joined):
    choose(host, joined, area="水木", category="麵食")
    exact = counts(choose(guest, joined))[0]
    for _ in range(3):
        page = host.post(joined + "/draw", headers=HTMX, data={"spins": "0", "exact": "1", "anyway": "1"}).text
        assert page.count("--angle") == exact and "這家符合其中 2 項" in page
        spinning = page[page.index('class="actions"'):]
        assert "再抽一次" in spinning and "exact" in spinning and "again" in spinning
    page = host.post(joined + "/draw", headers=HTMX, data={"spins": "0", "anyway": "1"}).text
    assert page.count("--angle") > exact and "exact" not in page[page.index('class="actions"'):]


def test_drawing_again_skips_the_last_winner(app, host, guest, joined):
    choose(host, joined, area="水木", category="麵食")
    exact = counts(choose(guest, joined))[0]
    host.post(joined + "/draw", headers=HTMX, data={"spins": "0", "exact": "1", "anyway": "1"})
    data = {"spins": "0", "exact": "1", "again": "1"}
    asked = host.post(joined + "/draw", headers=HTMX, data=data).text
    assert "仍要抽" in asked and "again" in asked[asked.index("confirm-draw"):]
    page = host.post(joined + "/draw", headers=HTMX, data=data | {"anyway": "1"}).text
    assert page.count("--angle") == exact - 1


def test_draw_says_it_relaxes(host, room):
    page = choose(host, room, area="風雲樓", category="速食")
    assert counts(page)[0] == 0 and "沒有店完全符合" in page
    assert f"從放寬的 {counts(page)[1]} 家抽一家" in page and "只抽完全符合" not in page
    assert host.post(room + "/draw", headers=HTMX, data={"exact": "1", "anyway": "1"}).status_code == 404


def test_apply_saved_filters_in_room(host, guest, joined):
    assert "還沒有儲存的條件" in host.get(joined + "/saved").text
    host.post("/filters", headers=HTMX, data={"name": "午餐", "budget": "100", "area": "水木", "group": "1", "exclude": "0"})
    assert "午餐" in host.get(joined + "/saved").text
    response = host.post(joined + "/saved/1", headers=HTMX)
    page = response.text
    assert toast(response) == "條件已套用" and "close-modal" in response.headers["HX-Trigger"]
    # 自己的表單會重新產生，票數也一起更新
    assert 'id="roomFilters"' in page and 'value="水木" checked' in page and 'name="budget" value="100"' in page
    assert votes(page, "area")[-4:] == [0, 1, 0, 0] and '<option value="1" selected>我的最愛' in page
    assert "$100" in guest.get(joined).text and 'value="水木" checked' not in guest.get(joined).text
    assert guest.post(joined + "/saved/1", headers=HTMX).status_code == 404  # 別人儲存的條件


def test_polling_only_answers_when_something_changed(host, guest, joined):
    current = version(host.get(joined).text)
    live = f"{joined}/live?spins=0&version="
    assert host.get(live + current).status_code == 204
    choose(guest, joined, area="水木")
    response = host.get(live + current)
    assert response.status_code == 200 and votes(response.text, "area") == [0, 1, 0, 0]
    assert 'id="roomFilters"' not in response.text  # 不覆蓋正在操作的欄位
    assert "wheel" not in response.text


def test_host_draws_and_everyone_sees_the_same_wheel(app, host, guest, joined):
    assert guest.post(joined + "/draw", headers=HTMX).status_code == 403
    mine = host.post(joined + "/draw", headers=HTMX, data={"spins": "0", "anyway": "1"}).text
    theirs = guest.get(joined + "/live?version=1&spins=0").text
    wheel = re.compile(r'<div class="wheel" style="[^"]+">.*?</div>', re.S)
    assert wheel.search(mine)[0] == wheel.search(theirs)[0]
    assert "再抽一次" in mine and "再抽一次" not in theirs
    assert picks(app) == 1
    # 已經播放過的不再播放
    assert "wheel-frame" not in guest.get(joined + "/live?version=1&spins=1").text
    assert "上次抽到" in guest.get(joined).text


def ready(client, room, on=True):
    page = client.post(room + "/ready", headers=HTMX, data={"ready": "1" if on else "", "locked": str(int(not on))}).text
    assert 'id="roomFilters"' in page  # 表單跟著鎖定或解鎖
    return page


def locked(page):
    return bool(re.search(r'<fieldset class="lock" disabled', page))


def test_ready_locks_filters_and_marks_the_member(host, guest, joined):
    choose(guest, joined, area="水木")
    assert not locked(guest.get(joined).text) and "0 人已確定" in host.get(joined).text
    assert locked(ready(guest, joined))
    page = host.get(joined).text
    assert re.findall(r'<li id="member-(\d)" class="ready"', page) == ["2"]
    assert "1 人已確定" in page and not locked(page)  # 只鎖定自己的表單
    # 其他分頁還沒鎖定時，也不能修改
    response = guest.post(joined + "/filters", headers=HTMX, data={"budget": "50"})
    assert response.status_code == 409 and "取消確定" in response.headers["HX-Trigger"].encode().decode("unicode_escape")
    guest.post("/filters", headers=HTMX, data={"name": "午餐", "budget": "100"})
    assert guest.post(joined + "/saved/1", headers=HTMX).status_code == 409
    assert votes(host.get(joined).text, "area") == [0, 1, 0, 0]
    # 同步時會讓其他分頁的表單跟上，已經一致的不重新產生
    live = f"{joined}/live?version=1&spins=0&locked="
    assert locked(guest.get(live + "0").text) and 'id="roomFilters"' not in guest.get(live + "1").text
    assert not locked(ready(guest, joined, on=False)) and "0 人已確定" in host.get(joined).text
    choose(guest, joined, area="小吃部")


def test_draw_asks_first_unless_everyone_is_ready(app, host, guest, joined):
    ready(host, joined)
    choose(guest, joined, area="水木", category="麵食")
    page = host.post(joined + "/draw", headers=HTMX, data={"spins": "0", "exact": "1"}).text
    asked = page[page.index('class="confirm-draw"'):]
    assert "還有 1 人沒確定條件" in asked and "客人" in asked and "房主" not in asked
    assert "anyway" in asked and "exact" in asked  # 仍要抽時維持相同範圍
    assert picks(app) == 0 and "wheel-frame" not in page
    ready(guest, joined)
    page = host.post(joined + "/draw", headers=HTMX, data={"spins": "0"}).text
    assert "wheel-frame" in page and "confirm-draw" not in page and picks(app) == 1
    assert "2 人已確定" in host.get(joined).text  # 抽完後維持確定


def test_old_database_gets_the_ready_column(app):
    if app.config["CONNECT"]:
        pytest.skip("D1 的欄位由 wrangler 新增")
    with app.app_context(), db.get() as c:
        c.execute("ALTER TABLE room_members DROP COLUMN ready")
        db.init()
        assert "ready" in {row["name"] for row in c.execute("PRAGMA table_info(room_members)")}


def test_draw_without_candidates(app, host, room):
    choose(host, room, group="1")
    response = host.post(room + "/draw", headers=HTMX, data={"anyway": "1"})
    assert response.status_code == 404 and "沒有符合大家條件" in toast(response)
    page = host.get(room).text
    assert "沒有店符合大家的條件" in page and counts(page) == [0, 0] and picks(app) == 0
    assert not re.search(r">0<(section|p|/section|/a)", page)  # 沒有內容時不留下多餘的 0


def test_kicked_member_cannot_come_back(host, guest, joined):
    assert guest.delete(joined + "/members/1", headers=HTMX).status_code == 403
    assert host.delete(joined + "/members/1", headers=HTMX).status_code == 400
    choose(guest, joined, budget="50")
    page = host.delete(joined + "/members/2", headers=HTMX).text
    assert "成員（1）" in page and "$300" in page  # 條件一起移除
    assert guest.get(joined + "/live?version=1").headers["HX-Redirect"] == "/rooms"
    assert "被移出房間" in guest.get("/rooms").text
    assert "無法加入" in guest.get(joined).text
    assert guest.post(joined + "/join", headers=HTMX).status_code == 403
    for path in ("/filters", "/draw", "/ready"):
        assert guest.post(joined + path, headers=HTMX).status_code == 403


def test_leaving_and_closing(host, guest, joined):
    guest.delete(joined, headers=HTMX)
    assert "成員（1）" in host.get(joined).text
    guest.post(joined + "/join", headers=HTMX)
    host.delete(joined, headers=HTMX)
    assert guest.get(joined).status_code == 404
    assert guest.get(joined + "/live?version=1").headers["HX-Redirect"] == "/rooms"


def test_link_expires(host, guest, joined, monkeypatch):
    later = datetime.now() + timedelta(days=2)
    monkeypatch.setattr(hours, "now", lambda: later)
    page = guest.get(joined)
    assert page.status_code == 404 and "找不到房間" in page.text
    assert guest.post(joined + "/filters", headers=HTMX).status_code == 404
    assert "目前沒有房間" in host.get("/rooms").text
    assert host.post("/rooms", headers=HTMX).headers["HX-Redirect"] != joined


def test_inviting_friends(host, guest, room):
    assert host.post(room + "/invites/2", headers=HTMX).status_code == 403  # 還不是好友
    host.post("/friends/2", headers=HTMX)
    guest.post("/friends/1", headers=HTMX)
    assert "客人" in host.get(room + "/friends").text
    assert host.post(room + "/invites/2", headers=HTMX).text == "已邀請"
    assert "已邀請" in host.get(room + "/friends").text
    assert "1 個新邀請" in guest.get("/").text and "收到的邀請" in guest.get("/rooms").text
    guest.post(room + "/join", headers=HTMX)
    assert "新邀請" not in guest.get("/").text and "已在房間" in host.get(room + "/friends").text
    # 房主再次邀請被移出的人，對方就能回來
    host.delete(room + "/members/2", headers=HTMX)
    host.post(room + "/invites/2", headers=HTMX)
    assert guest.post(room + "/join", headers=HTMX).status_code == 200
    guest.delete(room, headers=HTMX)
    host.post(room + "/invites/2", headers=HTMX)
    guest.delete(room + "/invites", headers=HTMX)
    assert "收到的邀請" not in guest.get("/rooms").text


def test_room_is_hidden_from_outsiders(app, host, guest, joined):
    outsider = sign_up(app, "路人")
    for path in ("/qr", "/friends"):
        assert outsider.get(joined + path).status_code == 403
        assert host.get(joined + path).status_code == 200
    assert "客人" not in outsider.get(joined).text


def test_room_size_is_limited(app, host, guest, joined, monkeypatch):
    monkeypatch.setattr(rooms, "MAX_MEMBERS", 2)
    response = sign_up(app, "第三人").post(joined + "/join", headers=HTMX)
    assert response.status_code == 400 and "已滿" in toast(response)

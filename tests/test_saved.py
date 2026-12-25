"""帳號頁與儲存的條件。會員預設有群組 1「我的最愛」（候選）與 2「不吃清單」（排除）。"""
import re
from html import unescape

import pytest
from conftest import HTMX, sign_up
from test_app import toast

CONDITIONS = {"budget": "100", "area": ["水木", "小吃部"], "category": "麵食", "open": "1", "group": "1", "exclude": "2"}


def save(client, name="下課", **changes):
    return client.post("/filters", headers=HTMX, data=CONDITIONS | {"name": name} | changes)


def descriptions(client):
    return re.findall(r"<p>(預算[^<]*)</p>", client.get("/account").text)


def apply_links(client, current="", page="http://localhost/"):
    menu = client.get("/filters" + current, headers=HTMX | {"HX-Current-URL": page}).text
    return [unescape(link) for link in re.findall(r'<a href="([^"]+)"><b>', menu)]


def test_account_page_holds_groups_and_filters(client, member):
    assert "用 Google 登入" in client.get("/account").text
    assert member.get("/groups").headers["Location"] == "/account"
    page = member.get("/account").text
    assert all(text in page for text in ("我的條件", "我的群組", "我的最愛", "還沒有儲存的條件", "登出"))


def test_buttons_ask_guests_to_log_in(client):
    for path in ("/", "/restaurants"):
        assert "套用條件" in client.get(path).text and "儲存條件" in client.get(path).text
    for path in ("/filters", "/filters/new"):
        assert "用 Google 登入" in client.get(path).text


def test_saved_conditions_can_be_applied(member):
    form = member.get("/filters/new?applied=1&budget=100&area=水木&group=1").text
    assert 'name="area" value="水木"' in form and "候選：我的最愛" in form
    assert toast(save(member)) == "條件已儲存"
    assert descriptions(member) == ["預算 $100｜營業中｜小吃部、水木｜麵食｜候選：我的最愛｜排除：不吃清單"]
    page = member.get(apply_links(member)[0]).text
    assert '<option value="1" selected>我的最愛' in page and '<option value="2" selected>不吃清單' in page
    assert 'name="budget" value="100"' in page and page.count("checked") == 4


def test_applying_keeps_page_search_and_sorting(member):
    save(member)
    link, = apply_links(member, "?applied=1&budget=300&search=牛肉&sort=price&page_size=24", "http://localhost/restaurants?x=1")
    assert link.startswith("/restaurants?") and "budget=100" in link
    assert "sort=price" in link and "page_size=24" in link and "search=" in link


def test_renamed_group_still_matches(member):
    save(member)
    assert member.post("/groups/1/name", headers=HTMX, data={"name": "常吃"}).status_code == 200
    assert "候選：常吃" in descriptions(member)[0]
    assert "group=1" in apply_links(member)[0]
    assert member.post("/groups/1/name", headers=HTMX, data={"name": " "}).status_code == 400


def test_deleting_group_reports_and_resets_filters(member):
    save(member, "一")
    save(member, "二")
    save(member, "三", group="")
    page = member.get("/account").text
    assert "有 2 組儲存條件使用這個群組，刪除後它們的候選群組會變回預設（全部餐廳）" in page
    assert "有 3 組儲存條件使用這個群組，刪除後它們的排除群組會變回預設（無）" in page
    assert toast(member.delete("/groups/1", headers=HTMX)) == "群組已刪除，2 組儲存條件的候選群組已改為預設"
    assert all("候選：全部餐廳" in text and "排除：不吃清單" in text for text in descriptions(member))
    member.post("/groups", headers=HTMX, data={"name": "新的", "kind": "exclude"})
    assert "刪除後它們的排除群組會變回預設（新的）" in member.get("/account").text
    member.delete("/groups/2", headers=HTMX)
    assert all("候選：全部餐廳" in text and "排除：新的" in text for text in descriptions(member))
    assert toast(member.delete("/groups/3", headers=HTMX)) == "群組已刪除"  # 沒有條件指定它


def test_no_exclusion_is_remembered(member):
    save(member, exclude="0")
    assert "排除：無" in descriptions(member)[0] and "exclude=0" in apply_links(member)[0]


def test_edit_and_delete_saved_filter(member):
    save(member)
    save(member, "另一組")
    form = member.get("/filters/1").text
    assert 'value="下課"' in form and "離我越近" not in form
    edited = {"name": "晚餐", "budget": "200", "group": "", "exclude": "0"}
    assert member.post("/filters/1", headers=HTMX, data=edited).status_code == 200
    assert descriptions(member)[0] == "預算 $200｜候選：全部餐廳｜排除：無"
    assert "同名" in toast(member.post("/filters/1", headers=HTMX, data=edited | {"name": "另一組"}))
    assert member.delete("/filters/1", headers=HTMX).status_code == 200
    assert len(descriptions(member)) == 1


@pytest.mark.parametrize("name", ["", "  ", "字" * 41, "下課"])
def test_filter_name_rules(member, name):
    save(member)
    assert save(member, name).status_code == 400
    assert len(descriptions(member)) == 1


def test_saved_filters_are_private(app, member):
    save(member)
    other = sign_up(app, "other")
    assert other.get("/filters/1").status_code == 404
    assert other.post("/filters/1", headers=HTMX, data={"name": "x"}).status_code == 404
    assert other.delete("/filters/1", headers=HTMX).status_code == 404
    assert other.post("/groups/1/name", headers=HTMX, data={"name": "x"}).status_code == 404
    # 不能指定別人的群組
    save(other)
    assert "候選：全部餐廳" in descriptions(other)[0] and "排除：不吃清單" in descriptions(other)[0]
    assert "我的最愛" in descriptions(member)[0]


def test_saving_can_overwrite_existing_conditions(app, member):
    assert 'name="target"' not in member.get("/filters/new").text  # 還沒有可以覆蓋的條件
    save(member)
    save(member, "晚餐")
    form = member.get("/filters/new?applied=1&budget=200").text
    assert "新增一組條件" in form and '<option value="1">覆蓋「下課」' in form
    response = member.post("/filters", headers=HTMX, data={"target": "1", "budget": "200", "area": "風雲樓", "group": "1"})
    assert toast(response) == "已覆蓋「下課」"
    first, second = descriptions(member)
    assert first.startswith("預算 $200｜風雲樓｜候選：我的最愛") and second.startswith("預算 $100")
    assert toast(save(member, "宵夜", target="")) == "條件已儲存" and len(descriptions(member)) == 3
    other = sign_up(app, "other")
    assert other.post("/filters", headers=HTMX, data={"target": "1"}).status_code == 404

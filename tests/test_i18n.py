"""中英文切換與英文版的內容。"""
import ast
import re
from datetime import datetime
from html import unescape
from pathlib import Path

import pytest
from conftest import HTMX
from test_app import toast
from test_catalog import shop

import tsinghua_eat
from tsinghua_eat import catalog, hours, i18n, views
from tsinghua_eat.translations import TEXTS

CHINESE = re.compile(r"[\u3000-\u303f\uff00-\uffef\u4e00-\u9fff]")
FOLDER = Path(tsinghua_eat.__file__).parent


@pytest.fixture
def english():
    i18n.use("en")
    yield
    i18n.use(None)


def switch(client, language="en"):
    return client.post("/language", headers=HTMX, data={"lang": language})


def chinese_in(page):
    """畫面上除了切換按鈕與中文店名以外，還沒翻譯的文字。"""
    page = re.sub(r"<style.*?</style>|<button[^>]*class=\"language\".*?</button>", "", page, flags=re.S)
    page = re.sub(r'<p class="original-name".*?</p>|value="[^"]*"', "", page)
    return [text for text in re.split(r"[<>\"]", unescape(page)) if CHINESE.search(text)]


def fields(text):
    return set(re.findall(r"\{(\w+)", text))


def test_switching_language_is_remembered(client):
    page = client.get("/").text
    assert 'lang="zh-Hant"' in page and 'data-lang="zh"' in page and ">清華吃</a>" in page
    response = switch(client)
    assert response.headers["HX-Refresh"] == "true" and "Max-Age=31536000" in response.headers["Set-Cookie"]
    page = client.get("/").text
    assert '<html lang="en">' in page and 'data-lang="en"' in page and ">T.H.E.</a>" in page
    switch(client, "zh")
    assert ">清華吃</a>" in client.get("/").text


def test_unknown_language_is_rejected(client):
    assert switch(client, "fr").status_code == 400
    client.set_cookie("lang", "fr")
    assert ">清華吃</a>" in client.get("/").text


def test_language_does_not_leak_to_other_visitors(app, client):
    switch(client)
    assert ">T.H.E.</a>" in client.get("/").text
    assert ">清華吃</a>" in app.test_client().get("/").text


@pytest.mark.parametrize("path", ["/", "/restaurants?page_size=999", "/rooms", "/account", "/privacy", "/guide"])
def test_english_pages_have_no_chinese(client, member, path):
    for visitor in (client, member):
        switch(visitor)
        assert chinese_in(visitor.get(path).text) == []


def test_english_room_and_dialogs_have_no_chinese(member):
    switch(member)
    path = member.post("/rooms", headers=HTMX).headers["HX-Redirect"]
    member.post(f"{path}/filters", headers=HTMX, data={"budget": 150, "area": "水木", "exclude": 0})
    for url in (path, f"{path}/qr", f"{path}/friends", f"{path}/saved", "/filters", "/filters/new", "/groups/new",
                "/groups/1", "/groups/1/name", "/account/name"):
        assert chinese_in(member.get(url).text) == [], url
    for url in (f"{path}/draw", "/pick?applied=1&area=水木"):
        assert chinese_in(member.post(url, headers=HTMX).text) == []


def test_messages_are_translated(client, member):
    switch(client)
    assert toast(client.post("/groups", headers=HTMX)) == "Please sign in first"
    switch(member)
    assert toast(member.post("/restaurants/1/reviews", headers=HTMX, data={"rating": 4})) == "Review saved"
    assert "Nothing has changed" in toast(member.post("/restaurants/1/reviews", headers=HTMX, data={"rating": 4}))


def test_filters_keep_the_same_values(client):
    url = "/restaurants?applied=1&budget=300&area=小吃部&category=麵食"
    before = client.get(url).text.count('class="restaurant"')
    switch(client)
    page = client.get(url).text
    assert page.count('class="restaurant"') == before > 0
    assert 'value="小吃部" checked' in page and "Food Court" in page


def test_search_finds_both_languages(client):
    for text in ("Louisa", "路易莎", "macronix"):
        assert "找到 1 家" in client.get("/restaurants", query_string={"search": text, "applied": 1, "budget": 300}).text


def test_names_chosen_by_users_are_not_translated(member):
    switch(member)
    member.post("/groups", headers=HTMX, data={"name": "速食", "kind": "include"})
    page = member.get("/account").text
    assert "<h3>速食</h3>" in page and "<h3>Favorites</h3>" in page


def test_unknown_shop_falls_back_to_chinese(english):
    assert i18n.shop_name(shop(1, name="新開的店")) == "新開的店"
    assert i18n.shop_area(shop(1, area="新大樓3樓")) == "新大樓3樓"
    assert i18n.shop_area(shop(1, area="風雲3樓")) == "Fengyun Building 3F"
    assert i18n.shop_area(shop(1, area="旺宏館一樓")) == "Macronix Building 1F"


def test_english_hours(english, monkeypatch):
    monkeypatch.setattr(hours, "now", lambda: datetime(2026, 12, 26, 9, tzinfo=hours.TAIPEI))
    r = shop(
        1, description="校內分機 123 | 7:00-9:00 | 每週日、國定假日暫停營業。寒假營業時間調整。",
        open_hours="一二三四五 7:00-9:00 11:00-13:30; 六 0:00-24:00; 停 2026-12-25 2026-12-31~2027-01-02",
    )
    assert [text for _, text in i18n.shop_info(r)] == [
        "Ext. 123",
        "Mon–Fri 7:00–9:00 & 11:00–13:30, Sat 24 hours",
        "Closed on Sun",
        "Temporarily closed: Dec 31 – Jan 2",
        "Closed on national holidays",
        "Special hours apply. Official notice (in Chinese): 每週日、國定假日暫停營業。寒假營業時間調整。",
    ]
    assert i18n.english_hours("一三四 7:00-9:00") == "7:00–9:00"
    assert i18n.hours_note(r, hours.now()) == "24 hours"
    assert i18n.hours_note(shop(1, open_hours="一 7:00-9:00"), hours.now()) == "opens Mon 7:00"


def test_plurals(english):
    assert i18n.t("找到 {n} 家", n=1) == "1 restaurant"
    assert i18n.t("找到 {n} 家", n=0) == "0 restaurants"


def test_translations_use_the_same_fields():
    for text, translated in TEXTS.items():
        for version in translated if isinstance(translated, tuple) else (translated,):
            assert fields(version) <= fields(text), text
            assert not CHINESE.search(version), text


def used_texts():
    """程式中交給 t() 的文字、給使用者看的錯誤與提示，以及會翻譯的選項。"""
    for path in FOLDER.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", "")
            values = [*node.args[:1]] if name in ("t", "UserError", "flash", "back_with") else []
            values += node.args[1:2] if name == "go" else []
            values += [k.value for k in node.keywords if name == "notify" and k.arg == "toast"]
            for value in values:
                yield from (n.value for n in ast.walk(value) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    for choices in (catalog.SORTS, catalog.PAGE_SIZES, views.members.REVIEW_SORTS, views.BROWSER_MESSAGES):
        yield from choices.values()
    for choices in (catalog.AREAS, catalog.CATEGORIES, catalog.TYPES, catalog.WAITING, catalog.LIGHTNESS):
        yield from choices
    for heading, items in views.PRIVACY:
        yield from (heading, *items)


def test_every_text_is_translated():
    assert [text for text in used_texts() if CHINESE.search(text) and text not in TEXTS] == []

import csv
import re

import pytest

from tsinghua_eat import catalog, search
from tsinghua_eat.catalog import Filters, Restaurant


def shop(name, **values):
    return Restaurant(1, name, "麵食", "小吃部", "0912-345-678 | 每週日暫停營業", 0, None, None, None, 0, **values)


@pytest.mark.parametrize("keyword, rank", [
    ("牛肉", search.NAME), ("beef", search.NAME), ("蘇牛", search.SKIPPED), ("蘇麵", search.SKIPPED),
    ("牛蘇", None), ("小吃", search.PLACE), ("麵食", search.PLACE), ("素記", search.OTHER_TONE),
    ("酥記", search.SAME_SOUND), ("酥牛", search.SOUND_SKIPPED), ("記勉", None), ("素", None),
    ("ㄋㄧㄡ", search.SAME_SOUND), ("ㄋㄧㄡˊㄖ", search.SAME_SOUND), ("ㄙㄐㄋㄖㄇ", search.SAME_SOUND),
    ("蘇ㄐㄧ", search.SAME_SOUND), ("蘇ㄋ", search.SOUND_SKIPPED), ("ㄋㄧㄡˋ", None),
    ("牛肉 小吃", search.PLACE), ("牛肉 風雲", None), ("0912", None), ("暫停", None), ("  ", search.NAME),
])
def test_ranks(keyword, rank):
    assert search.rank(shop("蘇記牛肉麵"), keyword) == rank


def test_index_keeps_every_reading():
    assert search.zhuyin("蘇記牛肉麵") == "ㄙㄨ ㄐㄧˋ ㄋㄧㄡˊ ㄖㄡˋ/ㄖㄨˋ ㄇㄧㄢˋ"
    assert search.rank(shop("利竫和食"), "利靜合食") == search.SAME_SOUND


def test_stored_index_is_used():
    # 搜尋使用資料庫裡的欄位，不重新轉換店名
    assert search.rank(shop("蘇記牛肉麵", zhuyin="ㄅㄚ ㄅㄛ"), "酥記") is None
    assert search.rank(shop("蘇記牛肉麵", zhuyin="ㄅㄚ ㄅㄛ"), "八波") == search.SAME_SOUND


def test_every_restaurant_is_indexed(app):
    with app.app_context():
        shops = catalog.all_restaurants()
    assert all(r.zhuyin == search.zhuyin(r.name) for r in shops)
    assert not [r.name for r in shops if search.CHINESE.search(r.zhuyin)]  # 缺字時執行 scripts/build_readings.py


@pytest.mark.parametrize("app", ["sqlite"], indirect=True)
def test_index_follows_new_restaurants(app, tmp_path):
    path = tmp_path / "new.csv"
    with open(path, "w", encoding="utf-8", newline="") as file:
        csv.writer(file).writerows([
            ("name", "area", "category", "price_min", "price_max", "description"), ("牛家莊", "小吃部", "麵食", "", "", ""),
        ])
    with app.app_context():
        catalog.sync_from_csv(path)
        assert next(r for r in catalog.all_restaurants() if r.name == "牛家莊").zhuyin == search.zhuyin("牛家莊")


@pytest.mark.parametrize("keyword, names", [
    ("蘇牛", ["蘇記牛肉麵"]), ("咖喱", ["好富熟成黑咖哩.台式蓋飯", "喜番咖哩"]), ("咖哩", ["好富熟成黑咖哩.台式蓋飯", "喜番咖哩"]),
    ("祥玲", ["翔羚食堂"]), ("小七", ["7-ELEVEN", "7-ELEVEN"]), ("牛肉 風雲", ["牛肉先生"]), ("停", []),
])
def test_real_restaurants(app, keyword, names):
    with app.app_context():
        found = catalog.apply_filters(catalog.all_restaurants(), Filters(budget=300, search=keyword))
    assert [r.name for r in found] == names


def test_similar_sounds_come_last_in_every_order():
    shops = [
        Restaurant(i, name, "麵食", "小吃部", "", 0, price, price, None, 0)
        for i, (name, price) in enumerate([("酥記", 10), ("老蘇記", 90), ("蘇記", 50)], 1)
    ]
    for sort, expected in (("default", [2, 3, 1]), ("price", [3, 2, 1])):
        assert [r.id for r in catalog.apply_filters(shops, Filters(search="蘇記", sort=sort))] == expected


def test_page_separates_similar_sounds(client):
    page = client.get("/restaurants?applied=1&budget=300&search=利靜").text
    assert "找到 1 家" in page and re.search(r"讀音相近的店</h2>.*利竫和食", page, re.S)
    assert "讀音相近的店" not in client.get("/restaurants?applied=1&budget=300&search=蘇牛").text

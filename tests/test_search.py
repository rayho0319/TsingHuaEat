import csv
import re

import pytest

from tsinghua_eat import catalog, rooms, search
from tsinghua_eat.catalog import Filters, Restaurant


def shop(name, id=1, **values):
    return Restaurant(id, name, "麵食", "小吃部", "0912-345-678 | 每週日暫停營業", 0, None, None, None, 0, **values)


def rank(name, keyword, **values):
    return search.find((shop(name, **values),), keyword).get(1)


@pytest.mark.parametrize("keyword, expected", [
    ("牛肉", search.NAME), ("beef", search.NAME), ("ＢＥＥＦ", search.NAME), ("牛肉！", search.NAME), ("  ", search.NAME),
    ("蘇牛", search.SKIPPED), ("蘇麵", search.SKIPPED), ("小吃", search.PLACE), ("麵食", search.PLACE),
    ("酥記", search.SAME_SOUND), ("素記", search.OTHER_TONE), ("ㄋㄧㄡ", search.SAME_SOUND),
    ("ㄋㄧㄡˊㄖ", search.SAME_SOUND), ("ㄙㄐㄋㄖㄇ", search.SAME_SOUND), ("蘇ㄐㄧ", search.SAME_SOUND),
    ("牛面", search.SOUND_SKIPPED), ("蘇ㄋ", search.SOUND_SKIPPED), ("面", search.SOUND_SKIPPED),
    ("蘇記的牛肉麵", search.TYPO), ("蘇記牛麵", search.SKIPPED), ("蘇記豬肉麵", search.TYPO), ("牛蘇記肉", None),
    ("記蘇", search.TYPO), ("素牛", search.TYPO), ("beaf", search.TYPO), ("bef", None), ("ㄋㄧㄡˋ", search.OTHER_TONE),
    ("牛肉 小吃", search.PLACE), ("牛肉 風雲", None), ("小吃部牛肉", search.PLACE), ("風雲牛肉", None),
    ("牛面小吃部", search.SOUND_SKIPPED), ("0912", None), ("暫停", None), ("好吃", None),
])
def test_ranks(keyword, expected):
    assert rank("蘇記牛肉麵", keyword) == expected


def test_similar_sounds():
    assert rank("朕豪自助餐", "鄭豪") == search.NEAR_SOUND
    assert rank("丘森茶室", "丘生") == search.NEAR_SOUND
    assert rank("丘森茶室", "ㄑㄧㄡㄕㄥ") == search.NEAR_SOUND
    assert rank("翔羚食堂", "祥林") == search.NEAR_SOUND


def test_one_mistake_in_any_direction():
    # 正確、多一字、少一字、錯一字、顛倒；兩處不同就不算
    for keyword in ("乙丙丁", "乙巴丙丁", "甲丙丁", "乙巴丁", "丙乙丁", "乙丁丙"):
        assert rank("甲乙丙丁戊", keyword) is not None, keyword
    assert rank("甲乙丙丁戊", "丁巴乙") is None
    assert search._one_typo("louisa", "luisa") and search._one_typo("coffee", "cofefe")
    assert not search._one_typo("beef", "bean") and not search._one_typo("abcd", "badc")


def test_synonyms_work_both_ways():
    assert rank("7-ELEVEN", "seven") == rank("7-ELEVEN", "７－１１") == rank("7-ELEVEN", "小七") == search.ALIAS
    assert rank("胖達咖啡", "Cafe") == rank("Touch Cafe", "咖啡") == search.ALIAS


def test_tags_rank_below_names():
    assert rank("四海遊龍", "鍋貼", tags="鍋貼、水餃") == search.TAG
    assert rank("四海遊龍", "鍋帖", tags="鍋貼、水餃") == search.TAG_SOUND
    shops = (shop("咖啡攤", 1, tags="鍋貼"), shop("鍋貼店", 2))
    assert [r.id for r in catalog.apply_filters(shops, Filters(search="鍋貼"))] == [2, 1]


def test_looser_stages_only_run_when_nothing_is_found():
    shops = (shop("蘇記牛肉麵", 1), shop("朕豪自助餐", 2), shop("鄭豪小館", 3))
    assert set(search.find(shops, "鄭豪")) == {3}
    # 找得到、只是被條件排除時，不用相近的店湊數
    assert catalog.apply_filters(shops, Filters(search="鄭豪", areas=("水木",))) == []


def test_index_keeps_every_reading():
    assert search.zhuyin("蘇記牛肉麵") == "ㄙㄨ ㄐㄧˋ ㄋㄧㄡˊ ㄖㄡˋ/ㄖㄨˋ ㄇㄧㄢˋ"
    assert search.zhuyin("7-蘇", ("記", "牛")) == "7 ㄙㄨ|ㄐㄧˋ|ㄋㄧㄡˊ"
    assert rank("利竫和食", "利靜合食") == search.SAME_SOUND


def test_stored_index_is_used():
    # 搜尋使用資料庫裡的欄位，不重新轉換店名
    assert rank("蘇記牛肉麵", "八波", zhuyin="ㄅㄚ ㄅㄛ") == search.SAME_SOUND
    assert rank("蘇記牛肉麵", "酥記", zhuyin="ㄅㄚ ㄅㄛ") is None


def test_every_restaurant_is_indexed(app):
    with app.app_context():
        shops = catalog.all_restaurants()
    assert all(r.zhuyin == search.zhuyin(r.name, r.tag_list) for r in shops)
    assert not [r.name for r in shops if search.CHINESE.search(r.zhuyin)]  # 缺字時執行 scripts/build_readings.py


@pytest.mark.parametrize("app", ["sqlite"], indirect=True)
def test_index_follows_new_restaurants(app, tmp_path):
    path = tmp_path / "new.csv"
    with open(path, "w", encoding="utf-8", newline="") as file:
        csv.writer(file).writerows([
            ("name", "area", "category", "price_min", "price_max", "description", "tags"),
            ("牛家莊", "小吃部", "麵食", "", "", "", "拉麵"),
        ])
    with app.app_context():
        catalog.sync_from_csv(path)
        added = next(r for r in catalog.all_restaurants() if r.name == "牛家莊")
    assert added.tag_list == ("拉麵",) and added.zhuyin == search.zhuyin("牛家莊", ("拉麵",))


CURRY = ["好富熟成黑咖哩.台式蓋飯", "喜番咖哩"]


@pytest.mark.parametrize("keyword, names", [
    ("蘇牛", ["蘇記牛肉麵"]), ("牛面", ["蘇記牛肉麵"]), ("咖喱", CURRY), ("咖哩", CURRY), ("鄭豪", ["朕豪自助餐"]),
    ("祥玲", ["翔羚食堂"]), ("小七", ["7-ELEVEN", "7-ELEVEN"]), ("牛肉 風雲", ["牛肉先生"]), ("牛肉生先", ["牛肉先生"]),
    ("mcdonlads", ["麥當勞"]), ("風雲咖哩", ["喜番咖哩"]), ("咖啡廳", ["胖達咖啡", "路易莎咖啡"]), ("壽司", []), ("zzz", []),
])
def test_real_restaurants(app, keyword, names):
    with app.app_context():
        found = catalog.apply_filters(catalog.all_restaurants(), Filters(budget=300, search=keyword))
    assert [r.name for r in found] == names


def test_guesses_come_last_in_every_order():
    shops = [
        Restaurant(i, name, "麵食", "小吃部", "", 0, price, price, None, 0)
        for i, (name, price) in enumerate([("酥記", 10), ("老蘇記", 90), ("蘇記", 50)], 1)
    ]
    for sort, expected in (("default", [2, 3, 1]), ("price", [3, 2, 1])):
        assert [r.id for r in catalog.apply_filters(shops, Filters(search="蘇記", sort=sort))] == expected


def test_page_separates_guesses(client):
    page = client.get("/restaurants?applied=1&budget=300&search=利靜").text
    assert "找到 1 家" in page and re.search(r"你是不是要找</h2>.*利竫和食", page, re.S)
    assert "你是不是要找" not in client.get("/restaurants?applied=1&budget=300&search=蘇牛").text


def test_rooms_last_ninety_minutes():
    assert rooms.LIFETIME.total_seconds() == 90 * 60

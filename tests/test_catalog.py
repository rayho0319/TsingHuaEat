import random
from collections import Counter
from datetime import datetime
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from werkzeug.datastructures import MultiDict

from tsinghua_eat import catalog, db, hours, members, places, views, weights, wheel
from tsinghua_eat.catalog import Filters, Restaurant, apply_filters
from tsinghua_eat.i18n import hours_note
from tsinghua_eat.members import Group


def shop(id, **changes):
    values = dict(
        name=f"店{id}", category="飯類", area="小吃部", description="", picks=0,
        price_min=80, price_max=120, avg_rating=None, review_count=0,
    )
    return Restaurant(id=id, **(values | changes))


def equal(restaurants):
    return [(r, 1) for r in restaurants]


def ids(restaurants):
    return [r.id for r in restaurants]


def test_csv_is_loaded(app):
    with app.app_context():
        shops = catalog.all_restaurants()
    assert len(shops) == 45
    assert sum(r.has_price for r in shops) == 41
    assert {c for r in shops for c in r.categories} == set(catalog.CATEGORIES) and all(r.categories for r in shops)


@pytest.mark.parametrize("app", ["sqlite"], indirect=True)  # D1 改用部署時的 SQL
def test_sync_updates_prices_but_keeps_ids_and_picks(app, tmp_path):
    path = tmp_path / "new.csv"
    path.write_text(
        "name,area,category,price_min,price_max,description\n7-ELEVEN,小吃部,速食,10,20,新描述\n", encoding="utf-8"
    )
    with app.app_context():
        before = catalog.find(1)
        wheel.record_pick(1)
        catalog.sync_from_csv(path)
        after = catalog.find(1)
        assert len(catalog.all_restaurants()) == 45
        assert catalog.find(41).price_min == 50  # 同名但不同區域的分店不受影響
    assert before.name == after.name == "7-ELEVEN"
    assert (after.price_min, after.price_max, after.picks) == (10, 20, 1)


def test_old_database_is_upgraded(tmp_path):
    import sqlite3

    from tsinghua_eat import create_app

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:
        c.execute(
            """CREATE TABLE restaurants(id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT, price INTEGER,
               area TEXT, description TEXT, demo INTEGER DEFAULT 0, picks INTEGER DEFAULT 0)"""
        )
        c.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL)")
        c.execute("INSERT INTO users VALUES(1, '舊帳號', 'hash')")
        c.execute("INSERT INTO restaurants(id, name, area, picks) VALUES(7, '麥當勞', '小吃部', 3)")
    with create_app(path).app_context():
        assert members.register("google-1", "新帳號") == 2 and members.find_google_user("google-1") == 2
        shop = catalog.find(7)
        assert (shop.price_min, shop.picks) == (50, 3)
        assert len(db.get().execute("SELECT * FROM restaurants").fetchall()) == 45


def test_budget_uses_lowest_price_and_keeps_unpriced():
    shops = [shop(1, price_min=100), shop(2, price_min=101), shop(3, price_min=None, price_max=None)]
    assert ids(apply_filters(shops, Filters(budget=100))) == [1, 3]


def test_shop_can_have_several_categories():
    shops = [shop(1, category="麵食、飯類"), shop(2, category="麵食"), shop(3, category="輕食")]
    assert ids(apply_filters(shops, Filters(categories=("飯類",)))) == [1]
    assert ids(apply_filters(shops, Filters(categories=("麵食",)))) == [1, 2]
    assert shops[0].icon == "🍜" and views.place(shops[0]) == "小吃部，麵食、飯類"


def test_drawing_again_skips_the_last_winner():
    shops = [shop(i) for i in range(1, 4)]
    for _ in range(30):
        result = wheel.spin(equal(shops), skip=2)
        assert result.winner.id != 2 and len(result.slices) == 2 and result.skipped
    assert not wheel.spin(equal(shops), skip=9).skipped
    # 只剩一家可抽
    assert wheel.spin(equal(shops[:2]), skip=2) == wheel.Spin(shops[0], [], skipped=True)
    assert wheel.spin(equal(shops[:1]), skip=1) == wheel.Spin(shops[0], [])


def test_area_and_category_are_combined_with_and():
    shops = [shop(1, category="麵食"), shop(2), shop(3, category="麵食", area="風雲2樓")]
    assert ids(apply_filters(shops, Filters(areas=("小吃部",), categories=("麵食",)))) == [1]
    assert ids(apply_filters(shops, Filters(areas=("小吃部", "風雲樓"), categories=("麵食",)))) == [1, 3]


def test_groups_include_and_exclude():
    shops = [shop(1), shop(2), shop(3)]
    groups = [Group(1, "愛", "include", frozenset({1, 2})), Group(2, "不吃", "exclude", frozenset({2}))]
    assert ids(apply_filters(shops, Filters(), groups)) == [1, 3]
    assert ids(apply_filters(shops, Filters(group=1), groups)) == [1]
    assert ids(apply_filters(shops, Filters(group=1, exclude=0), groups)) == [1, 2]


def test_only_the_chosen_exclude_group_applies():
    shops = [shop(1), shop(2), shop(3)]
    groups = [Group(1, "不吃", "exclude", frozenset({1})), Group(2, "吃膩了", "exclude", frozenset({2}))]
    assert ids(apply_filters(shops, Filters(), groups)) == [2, 3]
    assert ids(apply_filters(shops, Filters(exclude=2), groups)) == [1, 3]
    assert ids(apply_filters(shops, Filters(exclude=99), groups)) == [2, 3]  # 群組已刪除
    assert ids(apply_filters(shops, Filters(exclude=0), groups)) == [1, 2, 3]


def test_search_ignores_case_and_can_be_disabled():
    shops = [shop(1, name="Touch Cafe"), shop(2)]
    assert ids(apply_filters(shops, Filters(search="cafe"))) == [1]
    assert ids(apply_filters(shops, Filters(search="cafe"), use_search=False)) == [1, 2]


@pytest.mark.parametrize("sort, expected", [("price", [2, 1, 3]), ("rating", [3, 1, 2]), ("popular", [1, 2, 3])])
def test_sorting(sort, expected):
    shops = [
        shop(1, price_min=90, avg_rating=3, picks=9),
        shop(2, price_min=50, picks=2),
        shop(3, price_min=None, avg_rating=5, picks=1),
    ]
    assert ids(catalog.sort_restaurants(shops, sort)) == expected


def test_filters_round_trip_and_reject_bad_values():
    from urllib.parse import parse_qsl

    filters = Filters(budget=90, areas=("小吃部", "其他"), exclude=0, search="麵 &", page=2)
    assert Filters.from_args(MultiDict(parse_qsl(filters.query()[1:]))) == filters
    bad = MultiDict({"budget": "abc", "sort": "x", "page_size": "7", "page": "-3", "area": "火星"})
    assert Filters.from_args(bad) == Filters()


def test_pagination_clamps_page_number():
    page = catalog.paginate(list(range(13)), 99, 6)
    assert (page.items, page.number, page.total_pages) == ([12], 3, 3)
    assert catalog.paginate([], 1, 6).total_pages == 1


def test_wheel_shows_every_candidate_and_lands_on_winner():
    rng = random.Random(1)
    for size in (2, 3, 8, 45):
        for _ in range(200):
            spin = wheel.spin([(shop(i), rng.choice((0.4, 1, 3, 27))) for i in range(size)], rng)
            assert sorted(s.restaurant.id for s in spin.slices) == list(range(size))
            assert sum(s.angle for s in spin.slices) == pytest.approx(360)
            pointer = -spin.rotation % 360
            landed = next(s for s in spin.slices if s.start <= pointer < s.start + s.angle)
            assert landed.restaurant.id == spin.winner.id


def test_slice_size_grows_with_weight():
    assert wheel.slice_sizes([1, 1]) == [1, 1]
    assert wheel.slice_sizes([1, 4, 9]) == pytest.approx([1, 2, 3])
    sizes = wheel.slice_sizes([1, 3, 9, 27, 81])
    assert sizes == sorted(set(sizes)) and sizes[-1] / sizes[0] == pytest.approx(wheel.MAX_RATIO)


def test_wheel_is_fair_and_handles_small_lists():
    rng = random.Random(2)
    counts = Counter(wheel.spin(equal(shop(i) for i in range(4)), rng).winner.id for _ in range(4000))
    assert all(850 < n < 1150 for n in counts.values())
    assert wheel.spin([]) is None
    assert wheel.spin(equal([shop(1)])).slices == []


def test_wheel_labels_tell_branches_apart():
    shops = [shop(1, name="7-ELEVEN"), shop(2, name="7-ELEVEN", area="教學大樓"), shop(3)]
    labels = [str(label) for label in views.wheel_labels(wheel.spin(equal(shops)).slices)]
    assert all(any(f">{text}<" in label for label in labels) for text in ("7-ELEVEN 小吃部", "7-ELEVEN 教學大樓", "店3"))


def test_description_is_split_into_info():
    text = "20:00後休息 | 0911-684-701 | 11:00-20:00 | 每周日暫停營業。"
    assert shop(1, description=text).info == [("📞", "0911-684-701"), ("🕒", "11:00-20:00"), ("📅", "每周日暫停營業。")]
    assert shop(1, description="24 小時營業 | 24小時").hours == "24小時"


def test_every_restaurant_has_hours(app):
    with app.app_context():
        assert all(r.hours != "營業時間待補充" for r in catalog.all_restaurants())


def at(day, time):
    """2026-12-21 是星期一；day 為 1–7。"""
    return datetime.fromisoformat(f"2026-12-{20 + day} {time}")


def test_opening_status():
    text = "一二三四 11:00-14:00 17:00-20:00; 五 11:00-14:00; 日 0:00-24:00"
    cases = {
        (1, "10:59"): "休息中", (1, "11:00"): "營業中", (1, "14:00"): "休息中", (1, "19:59"): "營業中",
        (5, "18:00"): "休息中", (6, "12:00"): "今日公休", (7, "00:00"): "營業中", (7, "23:59"): "營業中",
    }
    for (day, time), expected in cases.items():
        assert hours.status(text, at(day, time)) == expected
    assert hours.status("", at(1, "12:00")) is None
    assert hours.now().utcoffset().total_seconds() == 8 * 3600


def test_short_hours_say_what_happens_next():
    text = "一二三四 11:00-14:00 17:00-20:00; 五 11:00-14:00; 停 2026-12-23"
    cases = {
        (1, "10:59"): "11:00 開門", (1, "11:00"): "至 14:00", (1, "14:00"): "17:00 開門", (1, "17:00"): "至 20:00",
        (1, "20:00"): "明天 11:00 開門", (2, "20:00"): "週四 11:00 開門", (3, "12:00"): "明天 11:00 開門",
        (5, "14:00"): "週一 11:00 開門", (6, "12:00"): "週一 11:00 開門",
    }
    for (day, time), expected in cases.items():
        assert hours_note(shop(1, open_hours=text), at(day, time)) == expected
    assert hours_note(shop(1, open_hours="每天 0:00-24:00"), at(1, "09:00")) == "24 小時"
    assert hours_note(shop(1, open_hours="每天 7:00-9:00; 停 2026-12-20~2027-01-03"), at(1, "08:00")) == "1/4 7:00 開門"
    assert hours_note(shop(1), at(1, "08:00")) == "營業時間待補充"


@pytest.mark.parametrize("text", ["一 11:00", "一 14:00-11:00", "八 11:00-14:00", "一 11:00-25:00", "一", "一 9-17"])
def test_invalid_opening_hours_are_rejected(text):
    with pytest.raises(ValueError):
        hours.parse(text)


def test_open_now_filter_hides_closed_and_unknown():
    shops = [shop(1, open_hours="每天 7:00-24:00"), shop(2, open_hours="一 11:00-14:00"), shop(3)]
    noon, evening = at(1, "12:00"), at(1, "18:00")
    assert ids(apply_filters(shops, Filters(), moment=evening)) == [1, 2, 3]
    assert ids(apply_filters(shops, Filters(open_now=True), moment=noon)) == [1, 2]
    assert ids(apply_filters(shops, Filters(open_now=True), moment=evening)) == [1]


def test_every_restaurant_has_opening_hours(app):
    with app.app_context():
        assert all(hours.parse(r.open_hours or "") for r in catalog.all_restaurants())


def test_weight_formula():
    def weight(*matches):
        return weights.weight(dict(enumerate(matches)))

    assert weight() == 1
    assert weight(False, False) == 0
    assert weight(True) == 3 * weight(False) > 0  # 只有一項時，不符合也能抽中
    assert [weight(*[True] * n) for n in range(1, 6)] == [1, 3, 9, 27, 81]
    assert weight(True, False, True) == weight(True, True)


def test_draw_weights_follow_matched_preferences():
    shops = [
        shop(1, category="麵食", waiting="極快", lightness="輕", type="早餐、午晚餐"),
        shop(2, category="麵食", waiting="快", lightness="重", type="午晚餐"),
        shop(3, category="飯類", waiting="慢", lightness="中", type="飲料店"),
        shop(4, category="飯類", waiting="慢", lightness="重", type="午晚餐"),
        shop(5, category="麵食"),  # 還沒有資料的欄位視為不符合
        shop(6, category="麵食", waiting="極快", lightness="輕", type="早餐", price_min=200, price_max=250),
    ]
    filters = Filters(categories=("麵食",), types=("早餐",), waiting=1, lightness=(0, 1))
    drawn = {r.id: w for r, w in catalog.draw_candidates(shops, filters)}
    assert drawn == {1: 27, 2: 3, 5: 1}  # 3、4 一項都不符合；6 超出預算
    assert ids(apply_filters(shops, filters)) == [1]
    assert {w for _, w in catalog.draw_candidates(shops, Filters())} == {1}


def test_required_conditions_never_become_weights():
    shops = [shop(1, open_hours="每天 11:00-14:00"), shop(2, open_hours="每天 11:00-20:00"), shop(3, open_hours="每天 0:00-24:00")]
    groups = [Group(1, "不吃", "exclude", frozenset({3}))]
    filters = Filters(categories=("飯類",), open_now=True)
    assert ids(r for r, _ in catalog.draw_candidates(shops, filters, groups, at(1, "18:00"))) == [2]


def test_wheel_respects_weights():
    rng = random.Random(4)
    weighted = [(shop(1), 9), (shop(2), 3), (shop(3), 1)]
    counts = Counter(wheel.spin(weighted, rng).winner.id for _ in range(13000))
    assert abs(counts[1] - 9000) < 300 and abs(counts[2] - 3000) < 300 and abs(counts[3] - 1000) < 200


def test_lightness_is_a_range():
    shops = [shop(1, lightness="輕"), shop(2, lightness="中"), shop(3, lightness="重"), shop(4)]
    assert ids(apply_filters(shops, Filters())) == [1, 2, 3, 4]
    for value, expected in {(0, 1): [1], (0, 2): [1, 2], (1, 2): [2], (1, 3): [2, 3], (2, 3): [3]}.items():
        assert ids(apply_filters(shops, Filters(lightness=value))) == expected


@pytest.mark.parametrize("query, expected", [
    ("lightness=0", (0, 1)), ("lightness=1", (0, 3)), ("lightness=2", (2, 3)),  # 舊版三選一的連結與已儲存的條件
    ("lightness=1&lightness=3", (1, 3)), ("lightness=2&lightness=2", (0, 3)), ("lightness=2&lightness=1", (0, 3)),
    ("lightness=0&lightness=9", (0, 3)), ("lightness=a&lightness=2", (0, 3)), ("lightness=0&lightness=1&lightness=2", (0, 3)),
])
def test_lightness_from_query(query, expected):
    assert Filters.from_args(MultiDict(parse_qsl(query))).lightness == expected


def test_level_filters_round_trip():
    filters = Filters(types=("早餐", "飲料店"), waiting=0, lightness=(1, 3))
    assert Filters.from_args(MultiDict(filters.pairs())) == filters
    assert filters.active_count == 4
    unlimited = Filters.from_args(MultiDict({"waiting": "99", "lightness": "x"}))
    assert not unlimited.waits_limited and not unlimited.lightness_limited


@pytest.mark.parametrize(
    "column, value", [("waiting", "很快"), ("lightness", "清淡"), ("type", "早餐、宵夜"), ("open_hours", "一 9-17")]
)
def test_csv_mistakes_name_the_restaurant_and_column(app, tmp_path, column, value):
    path = tmp_path / "restaurants.csv"
    path.write_text(f"name,area,category,price_min,price_max,description,{column}\n測試店,小吃部,飯類,,,,{value}\n", "utf-8")
    with app.app_context(), pytest.raises(ValueError, match=f"測試店.*{column}"):
        catalog.sync_from_csv(path)


FOOD_COURT = places.BUILDINGS["小吃部"].position


def test_every_restaurant_area_has_a_position(app):
    with app.app_context():
        assert [r.area for r in catalog.all_restaurants() if places.locate(r.area) is None] == []


def test_map_link_opens_the_building():
    url = places.map_url("風雲2樓")
    assert url == places.map_url("風雲4樓") != places.map_url("小吃部")
    assert parse_qs(urlsplit(url).query) == {
        "api": ["1"], "query": ["國立清華大學 風雲樓"], "query_place_id": [places.BUILDINGS["風雲"].place_id],
    }
    assert "query_place_id" not in places.map_url("新大樓")


def test_distance_and_factor():
    assert places.distance("小吃部", FOOD_COURT) == 0
    assert 2700 < places.distance("綜合教學大樓", FOOD_COURT) < 3000
    assert places.distance("不明地點", FOOD_COURT) is None and places.distance("小吃部", None) is None
    assert weights.distance_factors([0, 1000, 3000, None]) == pytest.approx([1, 1 / 2, 1 / 4, 7 / 12])
    assert weights.distance_factors([None]) == [1]
    assert [places.distance_label(m) for m in (0, 344, 2869)] == ["10 公尺", "340 公尺", "2.9 公里"]


@pytest.mark.parametrize("values", [(None, None), ("", ""), ("x", "1"), ("nan", "1"), ("91", "0"), ("0", "inf")])
def test_invalid_positions_are_ignored(values):
    assert places.parse_position(*values) is None


def test_distance_multiplies_weight_but_never_overrides_required_conditions():
    shops = [
        shop(1, area="小吃部"),
        shop(2, area="綜合教學大樓"),
        shop(3, area="小吃部", price_min=200, price_max=250),
        shop(4, area="小吃部", category="麵食"),
    ]
    filters = Filters(categories=("飯類",))
    drawn = {r.id: w for r, w in catalog.draw_candidates(shops, filters, position=FOOD_COURT)}
    assert set(drawn) == {1, 2, 4} and drawn[4] == pytest.approx(1 / 3) and drawn[1] == 1 and 0.25 < drawn[2] < 0.27
    assert {r.id: w for r, w in catalog.draw_candidates(shops, filters)} == {1: 1, 2: 1, 4: pytest.approx(1 / 3)}

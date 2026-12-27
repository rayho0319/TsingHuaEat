"""餐廳資料：從 CSV 同步、查詢、篩選、排序、分頁。"""
import csv
import re
from dataclasses import dataclass, field, fields, replace
from functools import cached_property, lru_cache
from urllib.parse import urlencode

from . import db, hours, places, search, weights
from .i18n import t

AREAS = ("小吃部", "水木", "風雲樓", "其他")
CATEGORIES = ("麵食", "飯類", "輕食", "速食")
TYPES = ("早餐", "午晚餐", "飲料店")
# 由低到高排列；等待時間的滑桿選的是上限，拉到最右邊代表不限
WAITING = ("極快", "快", "中", "慢")
LIGHTNESS = ("輕", "中", "重")
LIGHTNESS_ANY = (0, len(LIGHTNESS))  # 清淡程度的範圍以兩個端點表示，(0, 2) 代表輕到中
SORTS = {
    "default": "預設排序",
    "rating": "評分最高",
    "price": "價格最低",
    "popular": "最常抽中",
}
PAGE_SIZES = {6: "每頁 6 間", 12: "每頁 12 間", 24: "每頁 24 間", 999: "顯示全部"}
BUDGET_MIN, BUDGET_MAX, BUDGET_STEP, BUDGET_DEFAULT = 50, 300, 10, 150

# 依序比對店名，第一個符合的關鍵字決定圖示
NAME_ICONS = (
    (("麥當勞", "漢堡"), "🍔"),
    (("7-ELEVEN", "全家"), "🏪"),
    (("咖啡", "Cafe"), "☕"),
    (("茶",), "🧋"),
    (("冰", "甜品"), "🍧"),
    (("咖哩",), "🍛"),
    (("義大利麵",), "🍝"),
    (("包子", "四海遊龍", "抄手"), "🥟"),
    (("鍋",), "🍲"),
    (("捲餅", "Sandwich", "早午餐", "野餐"), "🥪"),
    (("碳烤",), "🍢"),
    (("蔬食",), "🥗"),
    (("粥",), "🥣"),
    (("牛肉", "麵", "越南", "滷味"), "🍜"),
    (("和食",), "🍱"),
)
CATEGORY_ICONS = {"麵食": "🍜", "飯類": "🍱", "輕食": "🥗", "速食": "🍔"}


def split_list(text):
    return tuple(filter(None, re.split(r"[、,，/\s]+", text or "")))


@dataclass(frozen=True, eq=False)  # 資料相同時 _restaurant 會回傳同一個物件，以物件本身比較即可，搜尋的快取也較快
class Restaurant:
    id: int
    name: str
    category: str
    area: str
    description: str
    picks: int
    price_min: int | None
    price_max: int | None
    avg_rating: float | None
    review_count: int
    open_hours: str | None = None
    waiting: str | None = None
    lightness: str | None = None
    type: str | None = None
    tags: str | None = None  # 菜色標籤，只用於搜尋
    zhuyin: str | None = None  # 見 search.py

    @cached_property
    def categories(self):
        """一家店可以有多個種類，例如「麵食、飯類」；第一個用來決定圖示。"""
        return split_list(self.category)

    @cached_property
    def types(self):
        """一家店可以有多種類型，例如「早餐、午晚餐」。"""
        return split_list(self.type)

    @cached_property
    def tag_list(self):
        return tuple(map(search.normalize, split_list(self.tags)))

    @property
    def has_price(self):
        return bool(self.price_min and self.price_max and self.price_max >= self.price_min)

    @property
    def price_label(self):
        if not self.has_price:
            return "價格未知"
        if self.price_min == self.price_max:
            return f"${self.price_min}"
        return f"${self.price_min}–{self.price_max}"

    @property
    def rating_label(self):
        return f"★ {self.avg_rating:g}" if self.avg_rating else "尚無評分"

    @cached_property
    def area_group(self):
        for keyword, group in (("小吃部", "小吃部"), ("水木", "水木"), ("風雲", "風雲樓")):
            if keyword in self.area:
                return group
        return "其他"

    @property
    def icon(self):
        for keywords, icon in NAME_ICONS:
            if any(keyword in self.name for keyword in keywords):
                return icon
        return CATEGORY_ICONS.get(next(iter(self.categories), None), "🍽️")

    @cached_property
    def info(self):
        """把描述拆成 (圖示, 文字)，並略過「20:00後休息」這類匯入當下的狀態。"""
        icons = []
        for part in filter(None, (text.strip() for text in self.description.split("|"))):
            if part.endswith(("後休息", "開始營業", "小時營業")):
                continue
            if "暫停營業" in part or "調整" in part:
                icons.append(("📅", part))
            elif re.search(r"\d:\d\d|24小時", part):
                icons.append(("🕒", part))
            else:
                icons.append(("📞", part))
        return icons

    @property
    def hours(self):
        return next((text for icon, text in self.info if icon == "🕒"), "營業時間待補充")

    def status(self, moment=None):
        return hours.status(self.open_hours, moment or hours.now())


def _to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _level(value, levels, default):
    level = _to_int(value, default)
    return level if 0 <= level < len(levels) else default


def _lightness(values):
    """兩個端點組成的範圍。只有一個值時是舊版的三選一：0 輕、1 不限、2 重。"""
    if len(values) == 1:
        return {"0": (0, 1), "2": (2, 3)}.get(values[0], LIGHTNESS_ANY)
    low, high = (_to_int(value, -1) for value in values) if len(values) == 2 else LIGHTNESS_ANY
    return (low, high) if 0 <= low < high <= len(LIGHTNESS) else LIGHTNESS_ANY


@dataclass(frozen=True)
class Filters:
    """所有篩選狀態都放在網址參數，重新整理或分享連結都會保留。"""

    budget: int = BUDGET_DEFAULT
    areas: tuple = field(default=())
    categories: tuple = field(default=())
    types: tuple = field(default=())
    waiting: int = len(WAITING) - 1  # WAITING 的索引，代表可接受的上限
    lightness: tuple = LIGHTNESS_ANY
    group: int | None = None  # 候選群組
    exclude: int | None = None  # 排除群組；0 代表「無」，None 代表尚未設定
    open_now: bool = False
    search: str = ""
    sort: str = "default"
    page_size: int = 12
    page: int = 1

    @classmethod
    def from_args(cls, args):
        budget = _to_int(args.get("budget"), BUDGET_DEFAULT)
        page_size = _to_int(args.get("page_size"), 12)
        sort = args.get("sort", "default")
        return cls(
            budget=min(max(budget, BUDGET_MIN), BUDGET_MAX),
            areas=tuple(a for a in AREAS if a in args.getlist("area")),
            categories=tuple(c for c in CATEGORIES if c in args.getlist("category")),
            types=tuple(t for t in TYPES if t in args.getlist("type")),
            waiting=_level(args.get("waiting"), WAITING, cls.waiting),
            lightness=_lightness(args.getlist("lightness")),
            group=_to_int(args.get("group")),
            exclude=_to_int(args.get("exclude")),
            open_now="open" in args,
            search=args.get("search", "").strip(),
            sort=sort if sort in SORTS else "default",
            page_size=page_size if page_size in PAGE_SIZES else 12,
            page=max(_to_int(args.get("page"), 1), 1),
        )

    def pairs(self, skip=()):
        """轉成 (名稱, 值) 清單，供網址與隱藏欄位使用。"""
        pairs = [("applied", "1"), ("budget", self.budget)]
        pairs += [("area", a) for a in self.areas]
        pairs += [("category", c) for c in self.categories]
        pairs += [("type", t) for t in self.types]
        if self.waits_limited:
            pairs.append(("waiting", self.waiting))
        if self.lightness_limited:
            pairs += [("lightness", end) for end in self.lightness]
        if self.group:
            pairs.append(("group", self.group))
        if self.exclude is not None:
            pairs.append(("exclude", self.exclude))
        if self.open_now:
            pairs.append(("open", "1"))
        if self.search:
            pairs.append(("search", self.search))
        pairs += [("sort", self.sort), ("page_size", self.page_size)]
        if self.page > 1:
            pairs.append(("page", self.page))
        return [(k, v) for k, v in pairs if k not in skip]

    @property
    def waits_limited(self):
        return self.waiting < len(WAITING) - 1

    @property
    def lightness_limited(self):
        return self.lightness != LIGHTNESS_ANY

    @property
    def single_preference(self):
        """只設定一項偏好；這時放寬候選不要求符合。"""
        limits = (self.areas, self.categories, self.types, self.waits_limited, self.lightness_limited)
        return sum(map(bool, limits)) == 1

    @property
    def active_count(self):
        """已調整的篩選條件數量，不含搜尋與排序。"""
        return sum(
            (
                self.budget != BUDGET_DEFAULT,
                len(self.areas),
                len(self.categories),
                len(self.types),
                self.waits_limited,
                self.lightness_limited,
                self.group is not None,
                self.exclude == 0,
                self.open_now,
            )
        )

    def query(self, **changes):
        current = replace(self, **changes)
        return "" if current == Filters() else "?" + urlencode(current.pairs())


@dataclass(frozen=True)
class Page:
    items: list
    number: int
    total_pages: int
    total: int


def paginate(items, number, size):
    total_pages = max(1, -(-len(items) // size))
    number = min(max(number, 1), total_pages)
    start = (number - 1) * size
    return Page(items[start : start + size], number, total_pages, len(items))


def _check(values):
    """啟動時檢查 CSV 內容，讓填錯的欄位容易找到。"""
    where = f"restaurants.csv「{values['name']}（{values['area']}）」"
    try:
        hours.parse(values["open_hours"])
        hours.closures(values["open_hours"])
    except ValueError as error:
        raise ValueError(f"{where}的 open_hours 有誤：{error}") from error
    types = Restaurant(0, "", "", "", "", 0, None, None, None, 0, type=values["type"]).types
    for column, filled, allowed in (
        ("waiting", [values["waiting"]], WAITING),
        ("lightness", [values["lightness"]], LIGHTNESS),
        ("type", types, TYPES),
    ):
        for value in filled:
            if value and value not in allowed:
                raise ValueError(f"{where}的 {column} 有誤：{value}（可填：{'、'.join(allowed)}）")


UPDATE = """
UPDATE restaurants SET category=:category, description=:description,
       price_min=:price_min, price_max=:price_max, open_hours=:open_hours,
       waiting=:waiting, lightness=:lightness, type=:type, tags=:tags, zhuyin=:zhuyin
WHERE name=:name AND area=:area
"""
INSERT = """
INSERT INTO restaurants(name, area, category, description, price_min, price_max,
                        open_hours, waiting, lightness, type, tags, zhuyin)
SELECT :name, :area, :category, :description, :price_min, :price_max,
       :open_hours, :waiting, :lightness, :type, :tags, :zhuyin
WHERE NOT EXISTS (SELECT 1 FROM restaurants WHERE name=:name AND area=:area)
"""


def read_csv(path):
    """讀取並檢查 CSV，逐列產生寫入資料庫的數值。"""
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        values = {
            "name": row["name"].strip(),
            "area": row["area"].strip(),
            "category": row["category"].strip(),
            "description": row["description"].strip(),
            "price_min": _to_int(row["price_min"]),
            "price_max": _to_int(row["price_max"]),
        }
        for column in ("open_hours", "waiting", "lightness", "type", "tags"):
            values[column] = (row.get(column) or "").strip()
        _check(values)
        values["zhuyin"] = search.zhuyin(values["name"], split_list(values["tags"]))  # 預先算好，搜尋時不必再轉換
        yield values


def sync_from_csv(path):
    """以「店名＋區域」比對，新增或更新餐廳，保留 ID、評價與抽選次數。"""
    with db.get() as c:
        for values in read_csv(path):
            c.execute(UPDATE, values)
            c.execute(INSERT, values)


SELECT = """
SELECT r.id, r.name, r.category, r.area, r.description, r.picks, r.price_min, r.price_max, r.open_hours,
       r.waiting, r.lightness, r.type, r.tags, r.zhuyin,
       ROUND(AVG(v.rating), 1) AS avg_rating, COUNT(v.id) AS review_count
FROM restaurants r LEFT JOIN reviews v ON v.restaurant_id = r.id
"""
COLUMNS = tuple(column.name for column in fields(Restaurant))


@lru_cache(maxsize=512)
def _restaurant(*values):
    """資料沒變時沿用同一個物件，不必重新解析描述與類型。"""
    return Restaurant(**dict(zip(COLUMNS, values)))


def _load(rows):
    return [_restaurant(*(row[column] for column in COLUMNS)) for row in rows]


def all_restaurants():
    return _load(db.get().execute(SELECT + "GROUP BY r.id ORDER BY r.id"))


def find(restaurant_id):
    return next(iter(_load(db.get().execute(SELECT + "WHERE r.id = ? GROUP BY r.id", (restaurant_id,)))), None)


def known_fields(restaurants):
    """哪些選填欄位已經有資料；還沒有資料的條件不會顯示在畫面上。"""
    return {name for name in ("waiting", "lightness", "type") if any(getattr(r, name) for r in restaurants)}


def preferences(r, filters):
    """使用者設定的每項偏好是否符合。沒有資料的餐廳視為不符合。"""
    result = {}
    if filters.areas:
        result["區域"] = r.area_group in filters.areas
    if filters.categories:
        result["種類"] = any(c in filters.categories for c in r.categories)
    if filters.types:
        result["餐廳類型"] = any(t in filters.types for t in r.types)
    if filters.waits_limited:
        result["等待時間"] = r.waiting in WAITING[: filters.waiting + 1]
    if filters.lightness_limited:
        result["清淡程度"] = r.lightness in LIGHTNESS[slice(*filters.lightness)]
    return result


def excluded_group(filters, groups):
    """使用中的排除群組。尚未設定，或所選群組已不存在時，使用第一個排除群組。"""
    choices = [g for g in groups if g.is_exclude]
    if filters.exclude == 0 or not choices:
        return None
    return next((g for g in choices if g.id == filters.exclude), choices[0])


def available(restaurants, filters, groups=(), moment=None):
    """必要條件：預算、營業中、候選群組、排除群組。不符合的餐廳一律排除。

    同時在候選與排除群組中的餐廳，以排除為準。
    """
    moment = moment or hours.now()
    chosen = next((g for g in groups if g.id == filters.group and not g.is_exclude), None)
    excluded = excluded_group(filters, groups)

    def keep(r):
        return (
            (not r.has_price or r.price_min <= filters.budget)
            and (chosen is None or r.id in chosen.items)
            and (excluded is None or r.id not in excluded.items)
            and (not filters.open_now or r.status(moment) == "營業中")
        )

    return [r for r in restaurants if keep(r)]


def apply_filters(restaurants, filters, groups=(), use_search=True, moment=None):
    """餐廳列表：必要條件與偏好都要全部符合。

    有搜尋文字時，文字不符合、只是相近的店一律排在後面；預設排序再依符合程度排列。
    """
    matched = [r for r in available(restaurants, filters, groups, moment) if all(preferences(r, filters).values())]
    if not use_search or not filters.search:
        return sort_restaurants(matched, filters.sort)
    ranks = search.find(tuple(restaurants), filters.search)
    found = sort_restaurants([r for r in matched if r.id in ranks], filters.sort)
    if filters.sort == "default":
        return sorted(found, key=lambda r: ranks[r.id])
    return sorted(found, key=lambda r: ranks[r.id] >= search.SAME_SOUND)


def similar(restaurants, filters):
    """搜尋結果中，文字並不符合、只是讀音相近或差一個字的餐廳 ID。"""
    if not filters.search:
        return set()
    ranks = search.find(tuple(restaurants), filters.search)
    return {id for id, rank in ranks.items() if rank >= search.SAME_SOUND}


@dataclass(frozen=True)
class Matches:
    """目前條件下的家數，以及沒有店完全符合時的放寬建議。"""

    exact: int  # 符合全部條件
    drawable: int  # 抽選的放寬候選，見 draw_candidates
    relaxations: list  # [(說明, Filters, 放寬後的家數), ...]


def count_matches(restaurants, filters, groups=(), moment=None):
    """計算抽選的家數，不受列表頁的搜尋文字影響。"""
    moment = moment or hours.now()
    exact = len(apply_filters(restaurants, filters, groups, use_search=False, moment=moment))
    return Matches(
        exact,
        len(draw_candidates(restaurants, filters, groups, moment)),
        [] if exact else relaxations(restaurants, filters, groups, use_search=False, moment=moment),
    )


def relaxations(restaurants, filters, groups=(), use_search=True, moment=None):
    """只放寬一項條件就找得到店的做法；放寬後仍是 0 家的不列出。"""
    moment = moment or hours.now()
    default = Filters()

    def matched(changed):
        return apply_filters(restaurants, changed, groups, use_search, moment)

    options = []
    affordable = matched(replace(filters, budget=BUDGET_MAX))
    if affordable and filters.budget < BUDGET_MAX:
        # 只提高到剛好有店符合的金額；價格未知的店不受預算限制，不會讓這裡變成空的
        lowest = min(r.price_min for r in affordable if r.has_price)
        budget = -(-lowest // BUDGET_STEP) * BUDGET_STEP
        options.append((t("放寬預算到 ${budget}", budget=budget), {"budget": budget}))
    for text, name in (
        ("放寬區域", "areas"), ("放寬種類", "categories"), ("放寬餐廳類型", "types"),
        ("放寬等待時間", "waiting"), ("放寬清淡程度", "lightness"),
        ("包含休息中的店", "open_now"), ("放寬候選群組", "group"), ("清除搜尋文字", "search"),
    ):
        if getattr(filters, name) != getattr(default, name) and (use_search or name != "search"):
            options.append((text, {name: getattr(default, name)}))
    changed = [(text, replace(filters, page=1, **change)) for text, change in options]
    return [(text, f, count) for text, f in changed if (count := len(matched(f)))]


def draw_candidates(restaurants, filters, groups=(), moment=None, position=None, exact=False):
    """抽選：符合必要條件，且至少符合一項偏好；只有一項偏好時不要求符合。回傳 [(餐廳, 權重), ...]。

    exact 為真時，只留下符合全部偏好的餐廳。
    position 是使用者同意提供的（緯度, 經度），有提供時離得越近權重越高。
    """
    checked = [(r, preferences(r, filters)) for r in available(restaurants, filters, groups, moment)]
    weighted = [(r, weights.weight(p)) for r, p in checked if not exact or all(p.values())]
    candidates = [(r, w) for r, w in weighted if w]
    if position is None:
        return candidates
    factors = weights.distance_factors([places.distance(r.area, position) for r, _ in candidates])
    return [(r, w * factor) for (r, w), factor in zip(candidates, factors)]


def sort_restaurants(restaurants, sort):
    keys = {
        "price": lambda r: (not r.has_price, r.price_min or 0),
        "rating": lambda r: -(r.avg_rating or 0),
        "popular": lambda r: -r.picks,
    }
    return sorted(restaurants, key=keys[sort]) if sort in keys else restaurants

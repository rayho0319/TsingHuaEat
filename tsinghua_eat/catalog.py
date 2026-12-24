"""餐廳資料：從 CSV 同步、查詢、篩選、排序、分頁、排行榜。"""
import csv
import re
from dataclasses import dataclass, field, replace
from urllib.parse import urlencode

from . import db, hours

AREAS = ("小吃部", "水木餐廳", "風雲樓", "其他")
CATEGORIES = ("麵食", "飯類", "輕食", "速食")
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


@dataclass(frozen=True)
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

    @property
    def area_group(self):
        for keyword, group in (("小吃部", "小吃部"), ("水木", "水木餐廳"), ("風雲", "風雲樓")):
            if keyword in self.area:
                return group
        return "其他"

    @property
    def icon(self):
        for keywords, icon in NAME_ICONS:
            if any(keyword in self.name for keyword in keywords):
                return icon
        return CATEGORY_ICONS.get(self.category, "🍽️")

    @property
    def info(self):
        """把描述拆成 (圖示, 文字)，並略過「20:00後休息」這類匯入當下的狀態。"""
        icons = []
        for part in filter(None, (text.strip() for text in self.description.split("|"))):
            if part.endswith(("後休息", "開始營業", "小時營業")):
                continue
            if "暫停營業" in part:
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

    def matches(self, keyword):
        text = " ".join((self.name, self.area_group, self.area, self.description))
        return keyword.lower() in text.lower()


def _to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Filters:
    """所有篩選狀態都放在網址參數，重新整理或分享連結都會保留。"""

    budget: int = BUDGET_DEFAULT
    areas: tuple = field(default=())
    categories: tuple = field(default=())
    group: int | None = None
    exclude: bool = True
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
            group=_to_int(args.get("group")),
            # 未勾選的 checkbox 不會送出，靠 applied 區分「取消勾選」與「尚未設定」
            exclude="exclude" in args if "applied" in args else True,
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
        if self.group:
            pairs.append(("group", self.group))
        if self.exclude:
            pairs.append(("exclude", "1"))
        if self.open_now:
            pairs.append(("open", "1"))
        if self.search:
            pairs.append(("search", self.search))
        pairs += [("sort", self.sort), ("page_size", self.page_size)]
        if self.page > 1:
            pairs.append(("page", self.page))
        return [(k, v) for k, v in pairs if k not in skip]

    @property
    def active_count(self):
        """已調整的篩選條件數量，不含搜尋與排序。"""
        return sum(
            (
                self.budget != BUDGET_DEFAULT,
                len(self.areas),
                len(self.categories),
                self.group is not None,
                not self.exclude,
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


def sync_from_csv(path):
    """以「店名＋區域」比對，新增或更新餐廳，保留 ID、評價與抽選次數。"""
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    with db.get() as c:
        for row in rows:
            values = {
                "name": row["name"].strip(),
                "area": row["area"].strip(),
                "category": row["category"].strip(),
                "description": row["description"].strip(),
                "price_min": _to_int(row["price_min"]),
                "price_max": _to_int(row["price_max"]),
                "open_hours": (row.get("open_hours") or "").strip(),
            }
            hours.parse(values["open_hours"])  # 格式錯誤時，啟動就會指出問題
            updated = c.execute(
                """UPDATE restaurants SET category=:category, description=:description,
                   price_min=:price_min, price_max=:price_max, open_hours=:open_hours
                   WHERE name=:name AND area=:area""",
                values,
            ).rowcount
            if not updated:
                c.execute(
                    """INSERT INTO restaurants(name, area, category, description, price_min, price_max, open_hours)
                       VALUES(:name, :area, :category, :description, :price_min, :price_max, :open_hours)""",
                    values,
                )


SELECT = """
SELECT r.id, r.name, r.category, r.area, r.description, r.picks, r.price_min, r.price_max, r.open_hours,
       ROUND(AVG(v.rating), 1) AS avg_rating, COUNT(v.id) AS review_count
FROM restaurants r LEFT JOIN reviews v ON v.restaurant_id = r.id
"""


def all_restaurants():
    rows = db.get().execute(SELECT + "GROUP BY r.id ORDER BY r.id")
    return [Restaurant(**dict(row)) for row in rows]


def find(restaurant_id):
    row = db.get().execute(SELECT + "WHERE r.id = ? GROUP BY r.id", (restaurant_id,)).fetchone()
    return Restaurant(**dict(row)) if row else None


def apply_filters(restaurants, filters, groups=(), use_search=True, moment=None):
    moment = moment or hours.now()
    chosen = next((g for g in groups if g.id == filters.group and not g.is_exclude), None)
    excluded = set()
    if filters.exclude:
        excluded = {rid for g in groups if g.is_exclude for rid in g.items}

    def keep(r):
        return (
            (not r.has_price or r.price_min <= filters.budget)
            and (not filters.areas or r.area_group in filters.areas)
            and (not filters.categories or r.category in filters.categories)
            and (chosen is None or r.id in chosen.items)
            and r.id not in excluded
            and (not filters.open_now or r.status(moment) == "營業中")
            and (not use_search or r.matches(filters.search))
        )

    return sort_restaurants([r for r in restaurants if keep(r)], filters.sort)


def sort_restaurants(restaurants, sort):
    keys = {
        "price": lambda r: (not r.has_price, r.price_min or 0),
        "rating": lambda r: -(r.avg_rating or 0),
        "popular": lambda r: -r.picks,
    }
    return sorted(restaurants, key=keys[sort]) if sort in keys else restaurants


def leaderboard(restaurants, size=5):
    """平均評分 × 10 + 抽選次數；還沒有評分也沒被抽過的餐廳不列入。"""
    ranked = [r for r in restaurants if r.avg_rating or r.picks]
    return sorted(ranked, key=lambda r: -((r.avg_rating or 0) * 10 + r.picks))[:size]

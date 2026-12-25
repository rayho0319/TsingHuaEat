"""介面語言。程式裡一律寫中文，由 t() 換成目前語言；沒有翻譯時顯示中文。

英文文字放在 translations.py。使用者的選擇存在 cookie，每次請求開始時由 routes.py 設定。
"""
import re
from contextvars import ContextVar
from functools import lru_cache

from . import hours
from .translations import AREAS, SHOPS, TEXTS

LANGUAGES = ("zh", "en")
COOKIE = "lang"
DEFAULT_GROUPS = ("我的最愛", "不吃清單")  # 註冊時自動建立的群組，使用者沒有改名時才翻譯
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

_language = ContextVar("language", default="zh")
current = _language.get


def use(language):
    _language.set(language if language in LANGUAGES else "zh")


def t(text, /, **values):
    """翻譯文字並填入數值。英文有單複數兩種寫法時，依 n 選擇。"""
    if current() == "en":
        text = TEXTS.get(text, text)
        if isinstance(text, tuple):
            text = text[values["n"] != 1]
    return text.format(**values) if values else text


# ---- 資料庫裡的內容 ----


def group_name(group):
    return t(group.name) if group.name in DEFAULT_GROUPS else group.name


def shop_name(r):
    return SHOPS.get(r.name, r.name) if current() == "en" else r.name


def shop_area(r):
    return english_area(r.area) if current() == "en" else r.area


@lru_cache(maxsize=None)
def english_area(area):
    """「風雲2樓」→「Fengyun Building 2F」"""
    building, floor = re.fullmatch(r"(.*?)(?:([\d一二三四])樓)?", area).groups()
    if building not in AREAS:
        return area
    return AREAS[building] + (f" {'一二三四'.find(floor) + 1 or floor}F" if floor else "")


def english_names(r):
    return SHOPS.get(r.name, ""), english_area(r.area)


def hours_note(r, moment):
    """列表用的簡短時間：營業中顯示到幾點，其他顯示下次開門的時間。"""
    change = r.open_hours and hours.next_change(r.open_hours, moment)
    if not change:
        return t(r.hours)
    kind, day, minute = change
    if kind == "至":
        if (0, 24 * 60) in hours.parse(r.open_hours)[day.weekday()]:
            return t("24 小時")
        return t("至 {time}", time=_clock(minute))
    ahead = (day - moment.date()).days
    if ahead == 0:
        return t("{time} 開門", time=_clock(minute))
    if ahead == 1:
        when = t("明天")
    elif current() == "en":
        when = DAYS[day.weekday()] if ahead < 7 else _date(day)
    else:
        when = f"週{hours.WEEKDAYS[day.weekday()]}" if ahead < 7 else f"{day.month}/{day.day}"
    return t("{day} {time} 開門", day=when, time=_clock(minute))


def shop_info(r):
    """詳情頁的 (圖示, 文字)。英文版的時間與公休由 open_hours 產生，不翻譯公告原文。"""
    if current() != "en" or not r.open_hours:
        return r.info
    phones = [
        (icon, text.replace("校內分機", "Ext.").replace("(可外送)", " (delivery available)"))
        for icon, text in r.info if icon == "📞"
    ]
    notice = "".join(text for icon, text in r.info if icon == "📅")
    notes = [*english_closures(r.open_hours), "國定假日" in notice and "Closed on national holidays"]
    if re.search("[寒暑]|調整|午餐|晚餐", notice):
        notes.append(f"Special hours apply. Official notice (in Chinese): {notice}")
    return [*phones, ("🕒", english_hours(r.open_hours)), *(("📅", note) for note in notes if note)]


def english_hours(open_hours):
    """「一二三四五 7:30-19:30; 六 8:30-14:30」→「Mon–Fri 7:30–19:30, Sat 8:30–14:30」"""
    groups = {}
    for day, spans in sorted(hours.parse(open_hours).items()):
        groups.setdefault(spans, []).append(day)
    texts = {spans: " & ".join(map(_span, spans)) for spans in groups}
    if len(groups) == 1:
        return next(iter(texts.values()))
    return ", ".join(f"{_days(days)} {texts[spans]}" for spans, days in groups.items())


def english_closures(open_hours):
    closed = [day for day in range(7) if day not in hours.parse(open_hours)]
    if closed:
        yield f"Closed on {_days(closed)}"
    upcoming = [span for span in hours.closures(open_hours) if span[1] >= hours.now().date()]
    if upcoming:
        yield "Temporarily closed: " + ", ".join(
            _date(first) if first == last else f"{_date(first)} – {_date(last)}" for first, last in upcoming
        )


def _span(span):
    if span == (0, 24 * 60):
        return "24 hours"
    return "–".join(map(_clock, span))


def _clock(minute):
    return f"{minute // 60}:{minute % 60:02}"


def _date(day):
    return f"{day:%b} {day.day}"


def _days(days):
    """[0, 1, 2, 5] →「Mon–Wed, Sat」"""
    runs = []
    for day in days:
        if runs and day == runs[-1][-1] + 1:
            runs[-1].append(day)
        else:
            runs.append([day])
    return ", ".join(DAYS[run[0]] + (f"–{DAYS[run[-1]]}" if len(run) > 1 else "") for run in runs)

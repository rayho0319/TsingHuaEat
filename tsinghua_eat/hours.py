"""營業時間：解析 CSV 的 open_hours 欄位，判斷現在是否營業。

格式：「星期 時段 時段; 星期 時段」，沒列出的星期代表公休。例如
    一二三四五 11:00-14:00 17:00-20:00; 日 12:00-18:00
    每天 0:00-24:00
臨時停業以「停」開頭，列出日期或以 ~ 連接的起訖日。例如
    每天 7:00-14:00; 停 2026-12-26 2027-01-01~2027-01-03
"""
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

WEEKDAYS = "一二三四五六日"
CLOSED = "停"
TAIPEI = timezone(timedelta(hours=8))  # 不論伺服器在哪個時區，都以台灣時間判斷


def now():
    return datetime.now(TAIPEI)


def _minutes(text):
    hour, minute = map(int, text.split(":"))
    if not (0 <= minute < 60 and 0 <= hour * 60 + minute <= 24 * 60):
        raise ValueError(f"時間不正確：{text}")
    return hour * 60 + minute


@lru_cache(maxsize=None)
def parse(text):
    """回傳 {星期索引: ((開始, 結束), ...)}，時間以當天第幾分鐘表示。"""
    week = {}
    for rule in filter(None, (part.strip() for part in text.split(";"))):
        days, *periods = rule.split()
        if days == CLOSED:
            continue
        spans = tuple(tuple(map(_minutes, period.split("-"))) for period in periods)
        if not spans or any(len(span) != 2 or span[0] >= span[1] for span in spans):
            raise ValueError(f"時段不正確：{rule}")
        for day in WEEKDAYS if days == "每天" else days:
            if day not in WEEKDAYS:
                raise ValueError(f"星期不正確：{rule}")
            week[WEEKDAYS.index(day)] = spans
    return week


@lru_cache(maxsize=None)
def closures(text):
    """回傳臨時停業的 ((第一天, 最後一天), ...)。"""
    result = []
    for rule in filter(None, (part.strip() for part in text.split(";"))):
        word, *periods = rule.split()
        if word != CLOSED:
            continue
        for period in periods:
            first, _, last = period.partition("~")
            span = date.fromisoformat(first), date.fromisoformat(last or first)
            if span[0] > span[1]:
                raise ValueError(f"停業日期不正確：{period}")
            result.append(span)
        if not periods:
            raise ValueError(f"停業日期不正確：{rule}")
    return tuple(result)


def _suspended(text, day):
    return any(first <= day <= last for first, last in closures(text))


def next_change(text, moment):
    """營業中回傳 ("至", 今天, 結束時間)，否則回傳 ("開門", 日期, 開始時間)。

    時間以當天第幾分鐘表示。一年內都沒有營業時回傳 None。
    """
    week = parse(text)
    today, minute = moment.date(), moment.hour * 60 + moment.minute
    for ahead in range(366):
        day = today + timedelta(ahead)
        if _suspended(text, day):
            continue
        for start, end in sorted(week.get(day.weekday(), ())):
            if ahead or minute < start:
                return "開門", day, start
            if minute < end:
                return "至", day, end
    return None


def status(text, moment):
    """回傳「營業中」「休息中」「今日公休」「暫停營業」；沒有資料時回傳 None。"""
    if not text:
        return None
    if _suspended(text, moment.date()):
        return "暫停營業"
    spans = parse(text).get(moment.weekday())
    if not spans:
        return "今日公休"
    minute = moment.hour * 60 + moment.minute
    return "營業中" if any(start <= minute < end for start, end in spans) else "休息中"

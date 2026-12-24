"""從清大總務處經營管理組的公告更新 data/restaurants.csv 的營業時間。

    python scripts/update_hours.py             抓取網頁並更新 CSV
    python scripts/update_hours.py --sql 檔案   另外由 CSV 產生只更新營業時間的 SQL

只更新 open_hours 與 description，不會動價格、種類等其他欄位，也不會新增或刪除餐廳。
看不懂的內容保留原本的資料，並列在最後的報告中，由人工處理。
"""
import argparse
import ast
import csv
import io
import re
import ssl
import sys
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tsinghua_eat import hours  # noqa: E402

URL = "https://ddfm.site.nthu.edu.tw/p/404-1494-256455.php?Lang=zh-tw"
CSV = ROOT / "data" / "restaurants.csv"
# 公告中有、但不收錄的店：前五家不是餐廳，Straight A 決定不加入
IGNORED = {"眼鏡部", "洗衣部", "理髮部", "利捷打字行", "水木書苑", "Straight A"}
DAYS = hours.WEEKDAYS
WORKDAYS, SATURDAY, SUNDAY = DAYS[:5], DAYS[5], DAYS[6]
AFTERNOON = 15 * 60  # 只停午餐或晚餐時，以下午 3 點區分

DAY_LIST = r"[一二三四五六日](?:晚餐|午餐)?(?:(?:至|、|及|,)[週周]?[一二三四五六日](?:晚餐|午餐)?)*"
WEEKLY = re.compile(rf"[週周]({DAY_LIST})")
# 公告偶爾把連字號打成冒號，例如 7:00:21:00
PERIOD = re.compile(r"(\d{1,2})[:：](\d{1,2})\s*[-–~～:：]\s*(\d{1,2})[:：](\d{1,2})")
DATES = re.compile(r"(\d{1,2})/(\d{1,2})(晚餐|午餐)?(?:\s*[-–~～]\s*(\d{1,2})/(\d{1,2})(晚餐|午餐)?)?")


class Unreadable(ValueError):
    """公告內容不是預期的格式。"""


# ---- 讀取網頁 ----


def download(url=URL):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (restaurant hours updater)"})
    # 學校的憑證缺少 Subject Key Identifier，過不了 Python 3.13 起預設的嚴格格式檢查；
    # 只關閉這一項，憑證鏈與網域名稱仍會驗證。
    context = ssl.create_default_context()
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    with urllib.request.urlopen(request, timeout=30, context=context) as response:
        return response.read().decode("utf-8")


def extract(page):
    """取出網頁程式碼中的 restaurantsData，回傳所有店家。只當成資料解析，不會執行。"""
    start = page.find("restaurantsData = [")
    if start < 0:
        raise Unreadable("網頁中找不到 restaurantsData，格式可能改了")
    text = page[page.index("[", start) :]
    try:
        buildings = ast.literal_eval(text[: _closing(text)])
        shops = [shop for building in buildings for shop in building["restaurants"]]
        for shop in shops:
            shop["name"], shop["area"] = shop["name"].strip(), shop["area"].strip()
            shop["schedule"]["weekday"], shop["schedule"]["saturday"], shop["schedule"]["sunday"]
    except (ValueError, SyntaxError, TypeError, KeyError, AttributeError) as error:
        raise Unreadable(f"restaurantsData 的格式改了：{error!r}") from error
    return shops


def _closing(text):
    """找出與第一個括號成對的結尾，忽略字串裡的括號。"""
    depth = 0
    for match in re.finditer(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[\[\]{}]""", text, re.S):
        depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(match[0], 0)
        if depth == 0:
            return match.end()
    raise Unreadable("restaurantsData 沒有結尾")


# ---- 解析營業時間 ----


def expand(text):
    """「一至五、日晚餐」→ [(星期, 只限的餐別), ...]"""
    result = []
    for part in re.split(r"、|及|,", text):
        first, _, last = part.replace("週", "").replace("周", "").partition("至")
        meal = part[-2:] if part.endswith("餐") else None
        end = DAYS.index(last[0]) if last else DAYS.index(first[0])
        result += [(day, meal) for day in DAYS[DAYS.index(first[0]) : end + 1]]
    return result


def periods(text):
    """「11:00-14:00, 17:00-20:00」→ ("11:00-14:00", "17:00-20:00")"""
    if re.fullmatch(r"\s*24\s*小時\s*", text):
        return ("0:00-24:00",)
    found = tuple(f"{int(a)}:{int(b):02}-{int(c)}:{int(d):02}" for a, b, c, d in PERIOD.findall(text))
    if not found or re.search(r"[^\s,，、。]", PERIOD.sub("", text)):
        raise Unreadable(f"看不懂的時段：{text}")
    return found


def day_hours(text):
    """依星期分段的寫法，例如「週一至週五7:30-19:30,假日8:30-14:30」。沒有分段時回傳 None。"""
    text = re.sub(r"假日|週六至週日及國定假日", "週六至週日", text)
    marks = list(WEEKLY.finditer(text))
    if not marks:
        return None
    if text[: marks[0].start()].strip():
        raise Unreadable(f"看不懂的時段：{text}")
    ends = [mark.start() for mark in marks[1:]] + [len(text)]
    return {
        day: periods(text[mark.end() : end]) for mark, end in zip(marks, ends) for day, _ in expand(mark[1])
    }


def weekly_hours(schedule):
    week = {}
    for days, key in ((WORKDAYS, "weekday"), (SATURDAY, "saturday"), (SUNDAY, "sunday")):
        split = day_hours(schedule[key])
        for day in days:
            week[day] = periods(schedule[key]) if split is None else split.get(day, ())
    return week


def nearest(month, day, today):
    """公告只寫月日，取離今天最近的年份。"""
    years = (today.year - 1, today.year, today.year + 1)
    return min((date(year, month, day) for year in years), key=lambda d: abs(d - today))


def apply_note(week, note, today):
    """把公休說明套用到每週時間。回傳 (停業期間, 需要人工判斷的句子)。"""
    closed, unclear = [], []
    for sentence in filter(None, (part.strip() for part in re.split(r"[。\n]", note))):
        if "暫停營業" not in sentence:
            unclear.append(sentence)  # 寒暑假等特殊時段
            continue
        rest = sentence.replace("暫停營業", "")
        for match in WEEKLY.finditer(rest):
            for day, meal in expand(match[1]):
                week[day] = tuple(p for p in week[day] if meal and _is_dinner(p) != (meal == "晚餐"))
        rest = WEEKLY.sub("", rest)
        for a, b, first_meal, c, d, last_meal in DATES.findall(rest):
            first = nearest(int(a), int(b), today)
            last = nearest(int(c), int(d), today) if c else first
            # 只停一餐的那天仍有營業，不列為停業
            first += timedelta(days=first_meal == "晚餐" or bool(first_meal and not c))
            last -= timedelta(days=last_meal == "午餐")
            if first <= last:
                closed.append((first, last))
            if first_meal or last_meal:
                unclear.append(sentence)
        rest = DATES.sub("", rest)
        if re.sub(r"\d+月|每|[\s、,，及＆&]", "", rest):
            unclear.append(sentence)
    return closed, list(dict.fromkeys(unclear))


def _is_dinner(period):
    return hours._minutes(period.split("-")[0]) >= AFTERNOON


def format_hours(week, closed):
    """轉成 open_hours 的格式，時段相同的星期合併。"""
    groups = {}
    for day in DAYS:
        if week[day]:
            groups.setdefault(week[day], []).append(day)
    rules = [
        f"{'每天' if len(days) == 7 else ''.join(days)} {' '.join(spans)}" for spans, days in groups.items()
    ]
    if closed:
        rules.append(" ".join([hours.CLOSED, *(f"{a}" if a == b else f"{a}~{b}" for a, b in closed)]))
    text = "; ".join(rules)
    if not hours.parse(text):
        raise Unreadable("沒有任何營業日")
    hours.closures(text)
    return text


def display_hours(week):
    """給人看的營業時間；每天時段都相同時不列出星期。"""
    groups = {}
    for day in DAYS:
        if week[day]:
            groups.setdefault(week[day], []).append(day)
    names = {spans: "24小時" if spans == ("0:00-24:00",) else ", ".join(spans) for spans in groups}
    if len(groups) == 1:
        return next(iter(names.values()))
    return "、".join(f"{day_names(days)}{names[spans]}" for spans, days in groups.items())


def day_names(days):
    runs = []
    for day in days:
        if runs and DAYS.index(day) == DAYS.index(runs[-1][-1]) + 1:
            runs[-1] += day
        else:
            runs.append(day)
    return "、".join(f"週{run}" if len(run) == 1 else f"週{run[0]}至週{run[-1]}" for run in runs)


def convert(shop, today):
    """回傳 (要更新的欄位, 需要人工判斷的句子)。"""
    week = weekly_hours(shop["schedule"])
    note = " ".join(shop.get("note", "").split())
    closed, unclear = apply_note(week, note, today)
    phones = [part.strip() for part in re.split(r"[｜|]", shop.get("phone", "")) if part.strip()]
    description = " | ".join(filter(None, [*phones, display_hours(week), note]))
    return {"open_hours": format_hours(week, closed), "description": description}, unclear


# ---- 更新 CSV ----


def update(rows, shops, today):
    """直接修改 rows，回傳報告的文字行。"""
    by_key = {(shop["name"], shop["area"]): shop for shop in shops}
    changed, unclear, failed = [], [], []
    missing = [row for row in rows if (row["name"], row["area"]) not in by_key]
    if len(missing) > len(rows) / 2:
        raise Unreadable("公告中找不到大部分的餐廳，格式可能改了")
    for row in rows:
        shop = by_key.pop((row["name"], row["area"]), None)
        if shop is None:
            continue
        title = f"{row['name']}（{row['area']}）"
        try:
            values, notes = convert(shop, today)
        except ValueError as error:
            failed.append(f"{title}：{error}")
            continue
        unclear += [f"{title}：{note}" for note in notes]
        if values["open_hours"] != row["open_hours"]:
            changed.append(f"{title}：`{row['open_hours']}` → `{values['open_hours']}`")
        elif values["description"] != row["description"]:
            changed.append(f"{title}：只有說明文字改變")
        row.update(values)
    sections = (
        ("已更新", changed),
        ("無法解析，保留原本的資料", failed),
        ("需要人工確認（說明會顯示在網站上，但不影響營業中的判斷）", unclear),
        ("公告中找不到，可能已停業或改名", [f"{row['name']}（{row['area']}）" for row in missing]),
        ("公告中有、但網站還沒有的店", [f"{n}（{a}）" for n, a in by_key if n not in IGNORED]),
    )
    lines = [f"資料來源：{URL}"]
    for heading, items in sections:
        if items:
            lines += ["", f"## {heading}（{len(items)}）", "", *(f"- {item}" for item in items)]
    return lines


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        return reader.fieldnames, list(reader)


def write(path, fields, rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(output.getvalue(), encoding="utf-8-sig", newline="\n")


def hours_sql(rows):
    """只更新營業時間，不影響線上的其他欄位。"""
    from build_worker import literal

    return "".join(
        f"UPDATE restaurants SET open_hours = {literal(r['open_hours'])}, description = {literal(r['description'])}\n"
        f"WHERE name = {literal(r['name'])} AND area = {literal(r['area'])};\n"
        for r in rows
    )


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="從總務處公告更新營業時間")
    parser.add_argument("--csv", type=Path, default=CSV)
    parser.add_argument("--page", type=Path, help="使用已下載的網頁，不連線")
    parser.add_argument("--sql", type=Path, help="不抓取網頁，只由 CSV 產生更新營業時間的 SQL")
    options = parser.parse_args()
    fields, rows = read(options.csv)
    if options.sql:
        options.sql.write_text(hours_sql(rows), encoding="utf-8", newline="\n")
        return
    try:
        page = options.page.read_text(encoding="utf-8") if options.page else download()
        report = update(rows, extract(page), hours.now().date())
    except (Unreadable, OSError) as error:
        sys.exit(f"更新失敗，資料沒有變動：{error}")
    write(options.csv, fields, rows)
    print("\n".join(report))


if __name__ == "__main__":
    main()

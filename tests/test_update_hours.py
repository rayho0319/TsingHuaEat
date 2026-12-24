"""從總務處公告更新營業時間。"""
import sqlite3
from datetime import date, datetime

import pytest
import update_hours
from update_hours import Unreadable, convert, extract, periods

from tsinghua_eat import db, hours

TODAY = date(2026, 12, 25)  # 星期五


def notice(weekday, saturday=None, sunday=None, note="", phone="", name="店", area="小吃部"):
    schedule = {"weekday": weekday, "saturday": saturday or weekday, "sunday": sunday or weekday}
    return {"name": name, "area": area, "note": note, "phone": phone, "schedule": schedule}


def open_hours(*args, **kwargs):
    return convert(notice(*args, **kwargs), TODAY)[0]["open_hours"]


def row(name="店", area="小吃部", **changes):
    return dict(name=name, area=area, price_min="50", open_hours="每天 1:00-2:00", description="舊", **changes)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("24小時", ("0:00-24:00",)),
        ("11:00-14:00,17:00-20:00", ("11:00-14:00", "17:00-20:00")),
        ("07:00:21:00", ("7:00-21:00",)),
        ("11:0-13:00", ("11:00-13:00",)),
    ],
)
def test_periods(text, expected):
    assert periods(text) == expected


@pytest.mark.parametrize("text", ["", "依公告", "11:00-14:00 視情況"])
def test_unreadable_periods_are_rejected(text):
    with pytest.raises(Unreadable):
        periods(text)


@pytest.mark.parametrize(
    "arguments, expected",
    [
        (dict(weekday="7:00-24:00"), "每天 7:00-24:00"),
        (dict(weekday="7:00-14:00", note="12月每周六、日暫停營業。"), "一二三四五 7:00-14:00"),
        (dict(weekday="7:00-14:00", note="週六至週日、國定假日暫停營業。"), "一二三四五 7:00-14:00"),
        (dict(weekday="週一至週五7:30-19:30,假日8:30-14:30", note="12月每周日暫停營業。"),
         "一二三四五 7:30-19:30; 六 8:30-14:30"),
        (dict(weekday="週一至週五11:00-20:00、週日12:00-18:00"), "一二三四五 11:00-20:00; 日 12:00-18:00"),
        (dict(weekday="11:00-14:00, 17:00-20:00", note="11月每周五晚餐、六、日暫停營業。"),
         "一二三四 11:00-14:00 17:00-20:00; 五 11:00-14:00"),
    ],
)
def test_weekly_hours(arguments, expected):
    assert open_hours(**arguments) == expected


@pytest.mark.parametrize(
    "note, expected",
    [
        ("12/26暫停營業。", "2026-12-26"),
        ("12/25、1/1-1/2、1/18-2/17暫停營業。", "2026-12-25 2027-01-01~2027-01-02 2027-01-18~2027-02-17"),
        ("12/24晚餐~12/27暫停營業。", "2026-12-25~2026-12-27"),
        ("12/24~12/27午餐暫停營業。", "2026-12-24~2026-12-26"),
    ],
)
def test_closed_dates(note, expected):
    assert open_hours("7:00-14:00", note=note) == f"每天 7:00-14:00; 停 {expected}"


def test_unclear_notes_are_reported():
    shop = notice("7:00-14:00", note="寒假營業時間調整為8:00-12:00。每週日暫停營業。11/17午餐暫停營業。")
    values, unclear = convert(shop, TODAY)
    assert values["open_hours"] == "一二三四五六 7:00-14:00"
    assert unclear == ["寒假營業時間調整為8:00-12:00", "11/17午餐暫停營業"]


def test_description_lists_phones_hours_and_note():
    shop = notice("11:00-20:00", "11:00-13:00", phone=" 0911｜0922", note="每週日暫停營業。")
    assert convert(shop, TODAY)[0]["description"] == (
        "0911 | 0922 | 週一至週五11:00-20:00、週六11:00-13:00 | 每週日暫停營業。"
    )


def test_extract_reads_data_without_running_it():
    page = """<script>const restaurantsData = [{'building': 'A', 'restaurants': [
        {'name': ' 店[1] ', 'area': 'B', 'schedule': {'weekday': '', 'saturday': '', 'sunday': ''}},
    ]}]
    render([1])</script>"""
    assert [shop["name"] for shop in extract(page)] == ["店[1]"]
    for broken in ("<html>", "restaurantsData = [", "restaurantsData = [open('x')]", "restaurantsData = [{'a': 1}]"):
        with pytest.raises(Unreadable):
            extract(broken)


def test_update_only_changes_hours_and_reports_the_rest():
    rows = [row(), row("壞"), row("不見")]
    shops = [notice("7:00-14:00"), notice("看公告", name="壞"), notice("7:00-14:00", name="新"),
             notice("7:00-14:00", name="洗衣部")]
    report = "\n".join(update_hours.update(rows, shops, TODAY))
    assert rows[0] == row() | {"open_hours": "每天 7:00-14:00", "description": "7:00-14:00"}
    assert rows[1:] == [row("壞"), row("不見")]
    assert all(text in report for text in ("壞（小吃部）：看不懂", "- 不見（小吃部）", "- 新（小吃部）"))
    assert "洗衣部" not in report


def test_update_stops_when_most_restaurants_are_missing():
    rows = [row("甲"), row("乙")]
    with pytest.raises(Unreadable):
        update_hours.update(rows, [notice("7:00-14:00")], TODAY)
    assert rows == [row("甲"), row("乙")]


def test_writing_keeps_the_file_unchanged(tmp_path):
    copy = tmp_path / "copy.csv"
    update_hours.write(copy, *update_hours.read(update_hours.CSV))
    assert copy.read_bytes() == update_hours.CSV.read_bytes().replace(b"\r\n", b"\n")


def test_sql_only_updates_hours():
    connection = sqlite3.connect(":memory:")
    connection.executescript(db.SCHEMA)
    connection.execute("INSERT INTO restaurants (name, area, category, price_min) VALUES ('Joe''s', '小吃部', '飯類', 80)")
    connection.executescript(update_hours.hours_sql([row("Joe's"), row("別家")]))
    found = connection.execute("SELECT price_min, open_hours, description FROM restaurants").fetchall()
    assert found == [(80, "每天 1:00-2:00", "舊")]


def test_temporary_closure_status():
    text = "每天 7:00-14:00; 停 2026-12-26 2027-01-01~2027-01-03"
    status = {day: hours.status(text, datetime.fromisoformat(f"{day} 08:00")) for day in (
        "2026-12-25", "2026-12-26", "2026-12-27", "2027-01-01", "2027-01-03", "2027-01-04")}
    assert list(status.values()) == ["營業中", "暫停營業", "營業中", "暫停營業", "暫停營業", "營業中"]


@pytest.mark.parametrize("text", ["每天 7:00-9:00; 停", "停 12/26", "停 2027-01-03~2027-01-01"])
def test_invalid_closures_are_rejected(text):
    with pytest.raises(ValueError):
        hours.closures(text)

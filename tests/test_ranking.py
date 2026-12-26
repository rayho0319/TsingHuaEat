"""人氣餐廳的計分，以及防止洗評論的規則。"""
import re
from datetime import datetime

import pytest
from conftest import HTMX, sign_up
from test_app import toast
from test_catalog import shop

from tsinghua_eat import db, hours, ranking
from tsinghua_eat.ranking import Activity


@pytest.fixture
def clock(monkeypatch):
    """設定現在時間；2026-12-21 是星期一。"""

    def set_time(text):
        monkeypatch.setattr(hours, "now", lambda: datetime.fromisoformat(text).replace(tzinfo=hours.TAIPEI))

    set_time("2026-12-21 08:00")
    return set_time


def review(client, rating, comment="", restaurant=1):
    return client.post(
        f"/restaurants/{restaurant}/reviews", headers=HTMX, data={"rating": rating, "comment": comment}
    )


def recent(app, restaurant=1):
    with app.app_context():
        return ranking.activity()[restaurant].recent


def test_score():
    assert ranking.score(Activity(total=50, count=10, recent=10), 5) == pytest.approx(100)
    assert ranking.score(Activity(total=5, count=1, recent=0), 3) == pytest.approx((3 * 3 + 5) / 4 / 5 * 70)
    assert ranking.score(Activity(50, 10, 25), 5) == ranking.score(Activity(50, 10, 10), 5)


def test_leaderboard_order():
    shops = [shop(i) for i in range(1, 8)]
    activity = {
        1: Activity(5, 1, 1),  # 只有一則 5 星
        2: Activity(84, 20, 12),  # 熱門
        3: Activity(184, 40, 2),  # 老店
        4: Activity(29, 6, 6),  # 新店
    }
    ranked = ranking.leaderboard(shops, activity)
    assert [x.restaurant.id for x in ranked] == [2, 4, 3, 1]
    assert [x.recent for x in ranked] == [12, 6, 2, 1]
    assert ranking.leaderboard(shops, {}) == []
    assert len(ranking.leaderboard(shops, {i: Activity(4, 1, 1) for i in range(1, 8)})) == 5


def test_review_must_change(app, member, clock):
    assert review(member, 4, "好吃\r\n不貴").status_code == 200
    for same in ("好吃\r\n不貴", "  好吃\n不貴 "):
        response = review(member, 4, same)
        assert response.status_code == 400 and "都沒有改變" in toast(response)
    assert recent(app) == 1
    assert review(member, 5, "好吃\n不貴").status_code == 200
    assert review(member, 5, "").status_code == 200
    assert recent(app) == 3


def test_reviews_saved_by_older_versions_are_compared(app, member):
    with app.app_context(), db.get() as c:
        c.execute("INSERT INTO reviews(user_id, restaurant_id, rating, comment) VALUES(1, 1, 4, ?)", ("甲\r\n乙",))
        c.execute("INSERT INTO reviews(user_id, restaurant_id, rating, comment) VALUES(1, 2, 4, NULL)")
    assert review(member, 4, "甲\r\n乙").status_code == 400
    assert review(member, 4, "", restaurant=2).status_code == 400
    assert review(member, 4, "丙", restaurant=2).status_code == 200


def test_only_three_reviews_count_in_fifteen_days(app, member, clock):
    for day, rating in ((21, 1), (22, 2), (28, 3)):
        clock(f"2026-12-{day} 08:00")
        assert toast(review(member, rating)) == "評價已儲存"
    clock("2027-01-05 08:00")  # 距離第一次剛好 15 天
    response = review(member, 4)
    assert response.status_code == 200 and "不計入近期評論數" in toast(response)
    with app.app_context():
        assert ranking.activity()[1] == Activity(total=4, count=1, recent=3)  # 評分仍會更新

    assert toast(review(member, 4, restaurant=2)) == "評價已儲存"  # 其他店不受影響
    assert toast(review(sign_up(app, "other"), 4)) == "評價已儲存"  # 其他人也不受影響
    assert (recent(app), recent(app, 2)) == (4, 1)

    clock("2027-01-05 08:01")  # 第一次超過 15 天，空出一次
    assert toast(review(member, 5)) == "評價已儲存"
    assert "不計入近期評論數" in toast(review(member, 4))
    assert recent(app) == 4  # 自己 3 次，另一人 1 次


def test_old_reviews_are_not_recent(app, member, clock):
    review(member, 5)
    clock("2027-01-05 08:00")  # 剛好 15 天
    assert recent(app) == 1
    clock("2027-01-05 08:01")
    assert recent(app) == 0


def test_existing_reviews_are_backfilled_once(app, member):
    with app.app_context(), db.get() as c:
        c.execute(
            "INSERT INTO reviews(user_id, restaurant_id, rating, created_at) VALUES(1, 1, 4, ?)",
            (hours.now().strftime(ranking.TIME),),
        )
        for _ in range(2):
            c.execute(db.BACKFILL)
    assert recent(app) == 1


def test_update_button_waits_for_a_change(member):
    assert "data-needs-change" not in member.get("/restaurants/1").text
    page = review(member, 5).text
    assert "data-needs-change" in page and 'class="primary full" disabled' in page


def test_star_picker_starts_empty_and_shows_the_saved_rating(member):
    def picked(page):
        return re.findall(r'name="rating" value="(\d)" checked', page)

    page = member.get("/restaurants/1").text
    assert page.count('name="rating"') == 5 and picked(page) == []
    assert picked(review(member, 4).text) == ["4"]
    # 沒有選星等就送出時，伺服器也會擋下
    assert member.post("/restaurants/2/reviews", headers=HTMX, data={"comment": "好吃"}).status_code == 400

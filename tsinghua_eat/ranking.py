"""人氣餐廳：依修正後的評分與近期評論數計算分數。

    分數 = 修正評分 ÷ 5 × 70 ＋ min(近期評論數, 10) ÷ 10 × 30
    修正評分 = (3 × 全站平均 ＋ 該店評分總和) ÷ (3 ＋ 該店評價數)

修正評分讓評價很少的店接近全站平均，不會因為一則 5 星就名列前茅。
"""
from collections import namedtuple
from datetime import timedelta

from . import db, hours

RATING_POINTS, RECENT_POINTS = 70, 30
PRIOR = 3  # 每家店都當作多了幾則全站平均分的評價
RECENT_DAYS = 15
RECENT_FULL = 10  # 近期評論達到這個數量就拿滿分
WEEKLY_LIMIT = 3  # 同一人對同一家店，每週（週一起算）最多計入幾次
TIME = "%Y-%m-%d %H:%M"

Activity = namedtuple("Activity", "total count recent")  # 評分總和、評價數、近期評論數
Ranked = namedtuple("Ranked", "restaurant score recent")


def record(connection, user_id, restaurant_id, moment):
    """記錄一次評論，回傳是否計入；本週已達上限時不計入。"""
    monday = (moment - timedelta(days=moment.weekday())).strftime("%Y-%m-%d")
    return bool(
        connection.execute(
            f"""INSERT INTO review_events(user_id, restaurant_id, created_at)
                SELECT ?, ?, ? WHERE (
                    SELECT COUNT(*) FROM review_events
                    WHERE user_id = ? AND restaurant_id = ? AND created_at >= ?
                ) < {WEEKLY_LIMIT}""",
            (user_id, restaurant_id, moment.strftime(TIME), user_id, restaurant_id, monday),
        ).rowcount
    )


def activity(moment=None):
    """回傳 {餐廳 ID: Activity}，只包含有評價的餐廳。"""
    since = ((moment or hours.now()) - timedelta(days=RECENT_DAYS)).strftime(TIME)
    rows = db.get().execute(
        """SELECT v.restaurant_id, SUM(v.rating) AS total, COUNT(*) AS count,
                  (SELECT COUNT(*) FROM review_events e
                   WHERE e.restaurant_id = v.restaurant_id AND e.created_at >= ?) AS recent
           FROM reviews v GROUP BY v.restaurant_id""",
        (since,),
    )
    return {row["restaurant_id"]: Activity(row["total"], row["count"], row["recent"]) for row in rows}


def score(shop, average):
    rating = (PRIOR * average + shop.total) / (PRIOR + shop.count)
    return rating / 5 * RATING_POINTS + min(shop.recent, RECENT_FULL) / RECENT_FULL * RECENT_POINTS


def leaderboard(restaurants, activity, size=5):
    """分數最高的餐廳；還沒有評價的不列入，同分時評價多的在前。"""
    if not activity:
        return []
    average = sum(a.total for a in activity.values()) / sum(a.count for a in activity.values())
    ranked = [
        Ranked(r, score(activity[r.id], average), activity[r.id].recent) for r in restaurants if r.id in activity
    ]
    return sorted(ranked, key=lambda x: (-x.score, -activity[x.restaurant.id].count))[:size]

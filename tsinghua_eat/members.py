"""會員功能：帳號、評價、按讚、自訂群組。"""
from dataclasses import dataclass

from . import db, hours, ranking

REVIEWS_PER_PAGE = 10
REVIEW_SORTS = {"newest": "最新評價", "likes": "最多讚"}
KINDS = ("include", "exclude")


class UserError(Exception):
    """可直接顯示給使用者的錯誤。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---- 帳號 ----


def find_user(user_id):
    """使用者與待回覆的邀請數，邀請數會顯示在主選單上。"""
    return db.get().execute(
        """SELECT id, username,
                  (SELECT COUNT(*) FROM room_invites i JOIN rooms r ON r.id = i.room_id
                   WHERE i.user_id = users.id AND r.expires_at > ?) AS room_invites,
                  (SELECT COUNT(*) FROM friendships
                   WHERE users.id IN (low_id, high_id) AND requested_by != users.id AND NOT accepted) AS friend_requests
           FROM users WHERE id = ?""",
        (hours.now().strftime("%Y-%m-%d %H:%M"), user_id),
    ).fetchone()


def find_google_user(google_id):
    """回傳使用者 ID；第一次登入、還沒有帳號時回傳 None。"""
    row = db.get().execute("SELECT id FROM users WHERE google_id = ?", (google_id,)).fetchone()
    return row["id"] if row else None


def _nickname(username):
    username = " ".join(username.split())
    if not 2 <= len(username) <= 20 or not username.isprintable():
        raise UserError("暱稱要 2–20 字，請修改後再試")
    return username


def rename_user(user_id, username):
    username = _nickname(username)
    with db.get() as c:
        if not c.execute("UPDATE OR IGNORE users SET username = ? WHERE id = ?", (username, user_id)).rowcount:
            raise UserError("這個暱稱已被使用，請換一個")


def register(google_id, username):
    username = _nickname(username)
    with db.get() as c:
        # password 是舊版欄位；舊資料庫規定不可空白，所以填入空字串
        added = c.execute(
            "INSERT INTO users(google_id, username, password) VALUES(?, ?, '') ON CONFLICT DO NOTHING",
            (google_id, username),
        )
        if not added.rowcount:
            # 同一個 Google 帳號重複送出時，直接使用已建立的帳號
            existing = find_google_user(google_id)
            if existing:
                return existing
            raise UserError("這個暱稱已被使用，請換一個")
        c.executemany(
            "INSERT INTO groups(user_id, name, kind) VALUES(?, ?, ?)",
            [(added.lastrowid, "我的最愛", "include"), (added.lastrowid, "不吃清單", "exclude")],
        )
    return added.lastrowid


# ---- 評價 ----


def reviews(restaurant_id, user_id=None, sort="newest"):
    order = "likes DESC, v.id DESC" if sort == "likes" else "v.id DESC"
    return db.get().execute(
        f"""SELECT v.id, u.username, v.rating, v.comment, v.created_at,
                   COUNT(l.user_id) AS likes,
                   COALESCE(MAX(l.user_id = ?), 0) AS liked
            FROM reviews v
            JOIN users u ON u.id = v.user_id
            LEFT JOIN review_likes l ON l.review_id = v.id
            WHERE v.restaurant_id = ?
            GROUP BY v.id ORDER BY {order}""",
        (user_id or -1, restaurant_id),
    ).fetchall()


def own_review(restaurant_id, user_id):
    return db.get().execute(
        "SELECT rating, comment FROM reviews WHERE restaurant_id = ? AND user_id = ?",
        (restaurant_id, user_id),
    ).fetchone()


def save_review(user_id, restaurant_id, rating, comment):
    """新增或更新評價，回傳是否計入近期評論數。內容沒有改變時不能送出。"""
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        rating = 0
    comment = "\n".join(comment.strip().splitlines())  # 統一換行，才能比較是否改變
    if not 1 <= rating <= 5 or len(comment) > 500:
        raise UserError("評分須為 1–5，評論不得超過 500 字")
    moment = hours.now()
    with db.get() as c:
        saved = c.execute(
            """INSERT INTO reviews(user_id, restaurant_id, rating, comment, created_at)
               VALUES(?, ?, ?, ?, ?)
               ON CONFLICT(user_id, restaurant_id) DO UPDATE SET
               rating = excluded.rating, comment = excluded.comment, created_at = excluded.created_at
               WHERE reviews.rating <> excluded.rating
                  OR REPLACE(COALESCE(reviews.comment, ''), char(13), '') <> excluded.comment""",
            (user_id, restaurant_id, rating, comment, moment.strftime(ranking.TIME)),
        ).rowcount
        if not saved:
            raise UserError("評分和評論都沒有改變，修改後才能更新")
        return ranking.record(c, user_id, restaurant_id, moment)


def toggle_like(user_id, review_id):
    """切換按讚，回傳該評價所屬的餐廳 ID。"""
    with db.get() as c:
        review = c.execute("SELECT restaurant_id FROM reviews WHERE id = ?", (review_id,)).fetchone()
        if not review:
            raise UserError("找不到該則評價", 404)
        key = (review_id, user_id)
        if not c.execute("DELETE FROM review_likes WHERE review_id = ? AND user_id = ?", key).rowcount:
            c.execute("INSERT INTO review_likes(review_id, user_id) VALUES(?, ?)", key)
    return review["restaurant_id"]


# ---- 自訂群組 ----


@dataclass(frozen=True)
class Group:
    id: int
    name: str
    kind: str
    items: frozenset

    @property
    def is_exclude(self):
        return self.kind == "exclude"


def groups(user_id):
    if not user_id:
        return []
    c = db.get()
    items = {}
    for row in c.execute(
        """SELECT i.group_id, i.restaurant_id FROM group_items i
           JOIN groups g ON g.id = i.group_id WHERE g.user_id = ?""",
        (user_id,),
    ):
        items.setdefault(row["group_id"], set()).add(row["restaurant_id"])
    rows = c.execute("SELECT id, name, kind FROM groups WHERE user_id = ? ORDER BY id", (user_id,))
    return [Group(r["id"], r["name"], r["kind"], frozenset(items.get(r["id"], ()))) for r in rows]


def find_group(user_id, group_id):
    group = next((g for g in groups(user_id) if g.id == group_id), None)
    if group is None:
        raise UserError("群組不存在", 404)
    return group


def _group_name(name):
    name = name.strip()
    if not 1 <= len(name) <= 40:
        raise UserError("群組名稱要 1–40 字")
    return name


def create_group(user_id, name, kind):
    name = _group_name(name)
    if kind not in KINDS:
        raise UserError("群組類型不正確")
    with db.get() as c:
        c.execute("INSERT INTO groups(user_id, name, kind) VALUES(?, ?, ?)", (user_id, name, kind))


def rename_group(user_id, group_id, name):
    find_group(user_id, group_id)
    with db.get() as c:
        c.execute("UPDATE groups SET name = ? WHERE id = ?", (_group_name(name), group_id))


def delete_group(user_id, group_id):
    """刪除群組，並把用到它的儲存條件改回預設。回傳 (群組, 受影響的儲存條件數)。"""
    group = find_group(user_id, group_id)
    column = "exclude_id" if group.is_exclude else "group_id"
    with db.get() as c:
        reset = c.execute(f"UPDATE saved_filters SET {column} = NULL WHERE {column} = ?", (group_id,)).rowcount
        c.execute("DELETE FROM groups WHERE id = ?", (group_id,))
    return group, reset


def toggle_group_item(user_id, group_id, restaurant_id):
    find_group(user_id, group_id)
    key = (group_id, restaurant_id)
    with db.get() as c:
        if not c.execute("DELETE FROM group_items WHERE group_id = ? AND restaurant_id = ?", key).rowcount:
            c.execute("INSERT INTO group_items(group_id, restaurant_id) VALUES(?, ?)", key)

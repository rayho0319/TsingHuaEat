"""會員功能：帳號、評價、按讚、自訂群組。"""
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

from . import db, hours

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
    return db.get().execute("SELECT id, username FROM users WHERE id = ?", (user_id,)).fetchone()


def _credentials(username, key):
    username = username.strip()
    if not 3 <= len(username) <= 32:
        raise UserError("帳號要 3–32 字，請修改後再試")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise UserError("無法處理密碼，請重新整理頁面後再試")
    return username, key


def _hash(key, salt):
    """key 是瀏覽器用 PBKDF2 由密碼算出的 256 位元金鑰（見 app.js 的 deriveKey）。

    耗時的運算已在瀏覽器完成，伺服器只需加鹽雜湊，避免資料庫外洩時金鑰可直接用來登入。
    """
    return f"{salt}${hashlib.sha256((salt + key).encode()).hexdigest()}"


def register(username, key):
    username, key = _credentials(username, key)
    with db.get() as c:
        added = c.execute(
            "INSERT INTO users(username, password) VALUES(?, ?) ON CONFLICT(username) DO NOTHING",
            (username, _hash(key, secrets.token_hex(16))),
        )
        if not added.rowcount:
            raise UserError("這個帳號已被使用，請換一個")
        c.executemany(
            "INSERT INTO groups(user_id, name, kind) VALUES(?, ?, ?)",
            [(added.lastrowid, "我的最愛", "include"), (added.lastrowid, "不吃清單", "exclude")],
        )
    return added.lastrowid


def login(username, key):
    username, key = _credentials(username, key)
    row = db.get().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not row or not hmac.compare_digest(row["password"], _hash(key, row["password"].partition("$")[0])):
        raise UserError("帳號或密碼不正確，請再確認一次", 401)
    return row["id"]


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
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        rating = 0
    comment = comment.strip()
    if not 1 <= rating <= 5 or len(comment) > 500:
        raise UserError("評分須為 1–5，評論不得超過 500 字")
    with db.get() as c:
        c.execute(
            """INSERT INTO reviews(user_id, restaurant_id, rating, comment, created_at)
               VALUES(?, ?, ?, ?, ?)
               ON CONFLICT(user_id, restaurant_id) DO UPDATE SET
               rating = excluded.rating, comment = excluded.comment, created_at = excluded.created_at""",
            (user_id, restaurant_id, rating, comment, hours.now().strftime("%Y-%m-%d %H:%M")),
        )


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


def create_group(user_id, name, kind):
    name = name.strip()
    if not 1 <= len(name) <= 40 or kind not in KINDS:
        raise UserError("群組名稱或類型不正確")
    with db.get() as c:
        c.execute("INSERT INTO groups(user_id, name, kind) VALUES(?, ?, ?)", (user_id, name, kind))


def delete_group(user_id, group_id):
    find_group(user_id, group_id)
    with db.get() as c:
        c.execute("DELETE FROM groups WHERE id = ?", (group_id,))


def toggle_group_item(user_id, group_id, restaurant_id):
    find_group(user_id, group_id)
    key = (group_id, restaurant_id)
    with db.get() as c:
        if not c.execute("DELETE FROM group_items WHERE group_id = ? AND restaurant_id = ?", key).rowcount:
            c.execute("INSERT INTO group_items(group_id, restaurant_id) VALUES(?, ?)", key)

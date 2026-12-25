"""好友：以好友代碼送出邀請，對方接受後成為好友。每一對使用者只有一筆紀錄。"""
import re
import secrets
from dataclasses import dataclass

from . import db
from .members import UserError

CODE_LETTERS = "BCDFGHJKLMNPQRSTVWXYZ"  # 不用母音，避免湊出不雅的單字
CODE_LENGTH = 6


@dataclass(frozen=True)
class Friend:
    id: int
    username: str
    accepted: bool
    incoming: bool  # 對方送來、等你回覆的邀請


def all_for(user_id):
    rows = db.get().execute(
        """SELECT u.id, u.username, f.accepted, f.requested_by
           FROM friendships f JOIN users u ON u.id = CASE f.low_id WHEN ? THEN f.high_id ELSE f.low_id END
           WHERE f.low_id = ? OR f.high_id = ? ORDER BY u.username""",
        (user_id, user_id, user_id),
    )
    return [
        Friend(r["id"], r["username"], bool(r["accepted"]), not r["accepted"] and r["requested_by"] != user_id)
        for r in rows
    ]


def accepted(user_id):
    return [f for f in all_for(user_id) if f.accepted]


def add(user_id, other_id):
    """送出邀請；對方已經邀請過你時，直接成為好友。回傳是否已是好友。"""
    if other_id == user_id:
        raise UserError("不能加自己為好友")
    pair = min(user_id, other_id), max(user_id, other_id)
    with db.get() as c:
        if not c.execute("SELECT id FROM users WHERE id = ?", (other_id,)).fetchone():
            raise UserError("找不到這位使用者", 404)
        c.execute(
            """INSERT INTO friendships(low_id, high_id, requested_by) VALUES(?, ?, ?)
               ON CONFLICT(low_id, high_id) DO UPDATE SET accepted = 1
               WHERE requested_by != excluded.requested_by""",
            (*pair, user_id),
        )
        row = c.execute("SELECT accepted FROM friendships WHERE low_id = ? AND high_id = ?", pair).fetchone()
    return bool(row["accepted"])


def my_code(user_id):
    """使用者的好友代碼；還沒有時產生一組。"""
    row = db.get().execute("SELECT friend_code FROM users WHERE id = ?", (user_id,)).fetchone()
    return row["friend_code"] or renew_code(user_id)


def renew_code(user_id):
    """換一組新的代碼，舊的立即失效。"""
    while True:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        with db.get() as c:
            # 與別人的代碼重複時不會更新，再抽一組
            if c.execute("UPDATE OR IGNORE users SET friend_code = ? WHERE id = ?", (code, user_id)).rowcount:
                return code


def add_by_code(user_id, text):
    """不分大小寫，也不管有沒有輸入中間的「-」。"""
    code = re.sub(r"[\s-]", "", text).upper()
    if not re.fullmatch(rf"[A-Z]{{{CODE_LENGTH}}}", code):
        raise UserError("好友代碼是 6 個英文字母")
    row = db.get().execute("SELECT id FROM users WHERE friend_code = ?", (code,)).fetchone()
    if row is None:
        raise UserError("找不到這個好友代碼，請確認有沒有打錯", 404)
    return add(user_id, row["id"])


def remove(user_id, other_id):
    """刪除好友、拒絕邀請或取消送出的邀請。"""
    with db.get() as c:
        c.execute(
            "DELETE FROM friendships WHERE low_id = ? AND high_id = ?",
            (min(user_id, other_id), max(user_id, other_id)),
        )

"""一起選的房間：每位成員各自選條件，疊加後由房主抽選。

任何人的必要條件都會生效：預算取最低、有人勾選營業中就只抽營業中、所有人的排除群組都跳過。
其他條件算票數，餐廳每符合一位成員的一項條件就得一票。
"""
import json
import secrets
from dataclasses import dataclass, replace
from datetime import timedelta

from . import catalog, db, hours, saved, weights, wheel
from .members import UserError

LIFETIME = timedelta(hours=3)
MAX_MEMBERS = 20
TIME_FORMAT = "%Y-%m-%d %H:%M"


@dataclass(frozen=True)
class Room:
    id: int
    token: str
    host_id: int
    host_name: str
    expires_at: str
    version: int  # 內容每次變動加 1，瀏覽器用來判斷要不要更新畫面
    spins: int  # 抽過幾次
    result: str | None
    kicked: int | None  # 目前使用者的狀態：None 不是成員、0 成員、1 已被移出

    @property
    def joined(self):
        return self.kicked == 0


@dataclass(frozen=True)
class Member:
    id: int
    username: str
    filters: catalog.Filters
    candidates: frozenset | None  # 候選群組的餐廳；沒有選群組時為 None
    excluded: frozenset

    def votes(self, r):
        """(得到的票數, 這位成員提出的條件數)"""
        checks = list(catalog.preferences(r, self.filters).values())
        if self.candidates is not None:
            checks.append(r.id in self.candidates)
        return sum(checks), len(checks)


def now():
    return hours.now().strftime(TIME_FORMAT)


# ---- 房間與成員 ----

SELECT = """
SELECT r.id, r.token, r.host_id, h.username AS host_name, r.expires_at, r.version, r.spins, r.result, m.kicked
FROM rooms r JOIN users h ON h.id = r.host_id
LEFT JOIN room_members m ON m.room_id = r.id AND m.user_id = ?
"""


def _room(row):
    return Room(**{name: row[name] for name in Room.__dataclass_fields__})


def find(token, user_id):
    row = db.get().execute(SELECT + "WHERE r.token = ? AND r.expires_at > ?", (user_id or 0, token, now())).fetchone()
    if row is None:
        raise UserError("房間已經結束，或連結已過期", 404)
    return _room(row)


def find_joined(token, user_id, host=False):
    room = find(token, user_id)
    if not room.joined:
        raise UserError("你不在這個房間裡", 403)
    if host and room.host_id != user_id:
        raise UserError("只有房主可以這麼做", 403)
    return room


def joined_by(user_id):
    rows = db.get().execute(SELECT + "WHERE m.kicked = 0 AND r.expires_at > ? ORDER BY r.id DESC", (user_id, now()))
    return [_room(row) for row in rows]


def invited_to(user_id):
    rows = db.get().execute(
        SELECT + "JOIN room_invites i ON i.room_id = r.id AND i.user_id = ? WHERE r.expires_at > ? ORDER BY r.id DESC",
        (user_id, user_id, now()),
    )
    return [_room(row) for row in rows]


def _changed(c, room_id):
    c.execute("UPDATE rooms SET version = version + 1 WHERE id = ?", (room_id,))


def open_room(user_id, groups):
    """開房間並回傳代碼；已經有進行中的房間時沿用。順便清除過期的房間。"""
    with db.get() as c:
        c.execute("DELETE FROM rooms WHERE expires_at <= ?", (now(),))
        row = c.execute("SELECT token FROM rooms WHERE host_id = ?", (user_id,)).fetchone()
        if row:
            return row["token"]
        token = secrets.token_urlsafe(9)
        room_id = c.execute(
            "INSERT INTO rooms(token, host_id, expires_at) VALUES(?, ?, ?)",
            (token, user_id, (hours.now() + LIFETIME).strftime(TIME_FORMAT)),
        ).lastrowid
        _add_member(c, room_id, user_id, groups)
    return token


def _add_member(c, room_id, user_id, groups):
    # 預算從最高開始，剛加入的人才不會拉低大家的上限
    start = saved.encode(catalog.Filters(budget=catalog.BUDGET_MAX), groups)
    c.execute(
        """INSERT INTO room_members(room_id, user_id, query, group_id, exclude_id) VALUES(?, ?, ?, ?, ?)
           ON CONFLICT DO NOTHING""",
        (room_id, user_id, *start),
    )


def join(room, user_id, groups):
    if room.kicked:
        raise UserError("你已被房主移出這個房間", 403)
    if room.joined:
        return
    with db.get() as c:
        count = c.execute(
            "SELECT COUNT(*) AS n FROM room_members WHERE room_id = ? AND kicked = 0", (room.id,)
        ).fetchone()["n"]
        if count >= MAX_MEMBERS:
            raise UserError(f"房間已滿（最多 {MAX_MEMBERS} 人）")
        _add_member(c, room.id, user_id, groups)
        c.execute("DELETE FROM room_invites WHERE room_id = ? AND user_id = ?", (room.id, user_id))
        _changed(c, room.id)


def leave(room, user_id):
    """離開房間；房主離開時房間結束。"""
    with db.get() as c:
        if room.host_id == user_id:
            c.execute("DELETE FROM rooms WHERE id = ?", (room.id,))
        else:
            c.execute("DELETE FROM room_members WHERE room_id = ? AND user_id = ?", (room.id, user_id))
            _changed(c, room.id)


def kick(room, member_id):
    if member_id == room.host_id:
        raise UserError("不能移出自己，請改用關閉房間")
    with db.get() as c:
        # 保留紀錄，才能擋住同一個人再用連結加入
        c.execute("UPDATE room_members SET kicked = 1 WHERE room_id = ? AND user_id = ?", (room.id, member_id))
        _changed(c, room.id)


def invite(room, user_id, friend_id):
    """邀請好友。房主邀請被移出的人，代表允許對方回來。"""
    with db.get() as c:
        row = c.execute(
            "SELECT kicked FROM room_members WHERE room_id = ? AND user_id = ?", (room.id, friend_id)
        ).fetchone()
        if row and not row["kicked"]:
            raise UserError("對方已經在房間裡了")
        if row and user_id != room.host_id:
            raise UserError("對方已被房主移出，只有房主可以再邀請")
        if row:
            c.execute("DELETE FROM room_members WHERE room_id = ? AND user_id = ?", (room.id, friend_id))
        c.execute(
            "INSERT INTO room_invites(room_id, user_id) VALUES(?, ?) ON CONFLICT DO NOTHING", (room.id, friend_id)
        )


def invited_ids(room):
    rows = db.get().execute("SELECT user_id FROM room_invites WHERE room_id = ?", (room.id,))
    return {row["user_id"] for row in rows}


def decline(room, user_id):
    with db.get() as c:
        c.execute("DELETE FROM room_invites WHERE room_id = ? AND user_id = ?", (room.id, user_id))


def set_filters(room, user_id, filters, groups):
    with db.get() as c:
        c.execute(
            "UPDATE room_members SET query = ?, group_id = ?, exclude_id = ? WHERE room_id = ? AND user_id = ?",
            (*saved.encode(filters, groups), room.id, user_id),
        )
        _changed(c, room.id)


def members(room):
    c = db.get()
    items = {}
    for row in c.execute(
        """SELECT i.group_id, i.restaurant_id FROM room_members m
           JOIN group_items i ON i.group_id IN (m.group_id, m.exclude_id)
           WHERE m.room_id = ? AND m.kicked = 0""",
        (room.id,),
    ):
        items.setdefault(row["group_id"], set()).add(row["restaurant_id"])

    def member(row):
        filters = saved.decode(row)
        return Member(
            row["user_id"],
            row["username"],
            # 沒有排除群組時明確記為「無」，畫面才不會自動選到其他排除群組
            replace(filters, exclude=row["exclude_id"] or 0),
            frozenset(items.get(row["group_id"], ())) if row["group_id"] else None,
            frozenset(items.get(row["exclude_id"], ())),
        )

    rows = c.execute(
        """SELECT m.user_id, u.username, m.query, m.group_id, m.exclude_id
           FROM room_members m JOIN users u ON u.id = m.user_id
           WHERE m.room_id = ? AND m.kicked = 0 ORDER BY m.user_id != ?, m.rowid""",
        (room.id, room.host_id),
    )
    return [member(row) for row in rows]


# ---- 疊加條件 ----


@dataclass(frozen=True)
class Tally:
    """每個選項有幾個人選。"""

    budget: int
    budget_by: str  # 出價最低的人
    open_now: int
    areas: tuple
    categories: tuple
    types: tuple
    waiting: tuple  # 前綴加值：願意等到「中」的人，也接受「極快」與「快」
    lightness: tuple
    excluded: int  # 所有人排除的餐廳數


def tally(people):
    def count(choices, name):
        return tuple(sum(choice in getattr(m.filters, name) for m in people) for choice in choices)

    lowest = min(people, key=lambda m: m.filters.budget)
    return Tally(
        budget=lowest.filters.budget,
        budget_by=lowest.username,
        open_now=sum(m.filters.open_now for m in people),
        areas=count(catalog.AREAS, "areas"),
        categories=count(catalog.CATEGORIES, "categories"),
        types=count(catalog.TYPES, "types"),
        waiting=tuple(sum(m.filters.waiting >= i for m in people) for i in range(len(catalog.WAITING))),
        lightness=tuple(sum(m.filters.lightness == i for m in people) for i in range(len(catalog.LIGHTNESS_CHOICES))),
        excluded=len(_excluded(people)),
    )


def _excluded(people):
    return frozenset().union(*(m.excluded for m in people))


def candidates(restaurants, people, moment=None):
    """回傳 [(餐廳, 票數), ...] 與總條件數。有人提出條件時，沒有得票的餐廳不列入。"""
    shared = catalog.Filters(
        budget=min(m.filters.budget for m in people), open_now=any(m.filters.open_now for m in people)
    )
    excluded = _excluded(people)
    result, asked = [], sum(m.votes(restaurants[0])[1] for m in people) if restaurants else 0
    for r in catalog.available(restaurants, shared, moment=moment):
        votes = sum(m.votes(r)[0] for m in people)
        if r.id not in excluded and (votes or not asked):
            result.append((r, votes))
    return result, asked


# ---- 抽選 ----


def draw(room, restaurants, people):
    """抽一家並存下轉盤，讓所有成員看到同樣的結果。"""
    options, asked = candidates(restaurants, people)
    spin = wheel.spin([(r, weights.room_weight(votes, len(people))) for r, votes in options])
    if spin is None:
        raise UserError("沒有符合大家條件的餐廳，請放寬預算或排除群組", 404)
    result = {
        "winner": spin.winner.id,
        "slices": [(s.restaurant.id, round(s.start, 3), round(s.angle, 3)) for s in spin.slices],
        "rotation": spin.rotation,
        "votes": next(votes for r, votes in options if r is spin.winner),
        "asked": asked,
    }
    wheel.record_pick(spin.winner.id)
    with db.get() as c:
        c.execute(
            "UPDATE rooms SET result = ?, spins = spins + 1, version = version + 1 WHERE id = ?",
            (json.dumps(result), room.id),
        )


def last_spin(room, restaurants):
    """還原最近一次抽選，回傳 (Spin, 票數, 總條件數)；還沒抽過時回傳 None。"""
    if not room.result:
        return None
    result, by_id = json.loads(room.result), {r.id: r for r in restaurants}
    slices = [wheel.Slice(by_id[i], start, angle) for i, start, angle in result["slices"]]
    return wheel.Spin(by_id[result["winner"]], slices, result["rotation"]), result["votes"], result["asked"]

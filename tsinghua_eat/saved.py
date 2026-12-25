"""儲存的篩選條件。群組以 ID 對應，改名不影響；群組被刪除時，該欄位回到預設。"""
from dataclasses import dataclass, replace
from urllib.parse import parse_qsl, urlencode

from werkzeug.datastructures import MultiDict

from . import catalog, db
from .members import UserError

# 不屬於條件的檢視狀態，以及另存在專用欄位的群組
NOT_STORED = ("applied", "search", "sort", "page_size", "page", "group", "exclude")


@dataclass(frozen=True)
class SavedFilter:
    id: int
    name: str
    filters: catalog.Filters

    def uses(self, group):
        return group.id == (self.filters.exclude if group.is_exclude else self.filters.group)


def decode(row):
    filters = catalog.Filters.from_args(MultiDict(parse_qsl(row["query"])))
    exclude = filters.exclude if row["exclude_id"] is None else row["exclude_id"]
    return replace(filters, group=row["group_id"], exclude=exclude)


def encode(filters, groups):
    """轉成 (query, group_id, exclude_id)。只接受使用者自己的群組。"""
    pairs = filters.pairs(skip=NOT_STORED)
    group = next((g.id for g in groups if g.id == filters.group and not g.is_exclude), None)
    excluded = catalog.excluded_group(filters, groups)
    if filters.exclude == 0:
        pairs.append(("exclude", 0))  # 使用者選了「無」，與沒有設定不同
    return urlencode(pairs), group, excluded.id if excluded else None


def _load(row):
    return SavedFilter(row["id"], row["name"], decode(row))


def _columns(name, filters, groups):
    name = name.strip()
    if not 1 <= len(name) <= 40:
        raise UserError("條件名稱要 1–40 字")
    return name, *encode(filters, groups)


def all_for(user_id):
    rows = db.get().execute(
        "SELECT id, name, query, group_id, exclude_id FROM saved_filters WHERE user_id = ? ORDER BY id",
        (user_id,),
    )
    return [_load(row) for row in rows]


def find(user_id, saved_id):
    row = db.get().execute(
        "SELECT id, name, query, group_id, exclude_id FROM saved_filters WHERE id = ? AND user_id = ?",
        (saved_id, user_id),
    ).fetchone()
    if row is None:
        raise UserError("儲存的條件不存在", 404)
    return _load(row)


def create(user_id, name, filters, groups):
    values = _columns(name, filters, groups)
    with db.get() as c:
        added = c.execute(
            """INSERT INTO saved_filters(user_id, name, query, group_id, exclude_id)
               VALUES(?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (user_id, *values),
        )
    if not added.rowcount:
        raise UserError("已經有同名的條件，請換一個名稱")


def update(user_id, saved_id, name, filters, groups):
    find(user_id, saved_id)
    values = _columns(name, filters, groups)
    with db.get() as c:
        changed = c.execute(
            """UPDATE OR IGNORE saved_filters SET name = ?, query = ?, group_id = ?, exclude_id = ?
               WHERE id = ? AND user_id = ?""",
            (*values, saved_id, user_id),
        )
    if not changed.rowcount:
        raise UserError("已經有同名的條件，請換一個名稱")


def overwrite(user_id, saved_id, filters, groups):
    """以新的條件取代，名稱不變。回傳名稱。"""
    name = find(user_id, saved_id).name
    update(user_id, saved_id, name, filters, groups)
    return name


def delete(user_id, saved_id):
    find(user_id, saved_id)
    with db.get() as c:
        c.execute("DELETE FROM saved_filters WHERE id = ? AND user_id = ?", (saved_id, user_id))

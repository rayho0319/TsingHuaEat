"""資料庫連線與資料表：本機使用 SQLite，Cloudflare Workers 使用 D1。"""
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY,
    google_id TEXT,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL DEFAULT '',  -- 舊版的密碼登入，已不使用
    friend_code TEXT  -- 加好友用的代碼，第一次按「加好友」時產生
);
CREATE TABLE IF NOT EXISTS restaurants(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT,
    area TEXT,
    description TEXT,
    picks INTEGER DEFAULT 0,
    price_min INTEGER,
    price_max INTEGER,
    open_hours TEXT,
    waiting TEXT,
    lightness TEXT,
    type TEXT,
    tags TEXT,  -- 菜色標籤，搜尋用
    zhuyin TEXT  -- 店名與標籤的注音，搜尋用；匯入餐廳時由 search.zhuyin 產生
);
CREATE TABLE IF NOT EXISTS reviews(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    comment TEXT,
    created_at TEXT,
    UNIQUE(user_id, restaurant_id)
);
CREATE TABLE IF NOT EXISTS review_events(  -- 計入近期評論數的評論，規則見 ranking.py
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_likes(
    review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY(review_id, user_id)
);
CREATE TABLE IF NOT EXISTS groups(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'include'
);
CREATE TABLE IF NOT EXISTS group_items(
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
    PRIMARY KEY(group_id, restaurant_id)
);
CREATE TABLE IF NOT EXISTS saved_filters(
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    query TEXT NOT NULL,  -- 群組以外的條件，格式與網址參數相同
    group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    exclude_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    UNIQUE(user_id, name)
);
CREATE TABLE IF NOT EXISTS friendships(
    low_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,  -- 兩人中較小的 ID
    high_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    requested_by INTEGER NOT NULL,
    accepted INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(low_id, high_id)
);
CREATE TABLE IF NOT EXISTS rooms(
    id INTEGER PRIMARY KEY,
    token TEXT UNIQUE NOT NULL,
    host_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    spins INTEGER NOT NULL DEFAULT 0,
    result TEXT  -- 最近一次抽選的轉盤（JSON）
);
CREATE TABLE IF NOT EXISTS room_members(
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    query TEXT NOT NULL,  -- 條件，格式與 saved_filters 相同
    group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    exclude_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    kicked INTEGER NOT NULL DEFAULT 0,
    ready INTEGER NOT NULL DEFAULT 0,  -- 1 代表已確定條件，取消前不能修改
    PRIMARY KEY(room_id, user_id)
);
CREATE TABLE IF NOT EXISTS room_invites(
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY(room_id, user_id)
);
"""
INDEXES = """
CREATE UNIQUE INDEX IF NOT EXISTS users_google_id ON users(google_id);
CREATE UNIQUE INDEX IF NOT EXISTS users_friend_code ON users(friend_code);
CREATE INDEX IF NOT EXISTS review_events_shop ON review_events(restaurant_id, created_at);
"""
# 新增 review_events 之前就有的評價，各補一次紀錄；可以重複執行
BACKFILL = """
INSERT INTO review_events(user_id, restaurant_id, created_at)
SELECT user_id, restaurant_id, created_at FROM reviews v
WHERE created_at IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM review_events e WHERE e.user_id = v.user_id AND e.restaurant_id = v.restaurant_id
);
"""


def get():
    """取得這次請求共用的連線。寫入時請用 `with get() as c:` 以自動提交。"""
    if "db" not in g:
        g.db = (current_app.config["CONNECT"] or _connect_sqlite)()
    return g.db


def _connect_sqlite():
    import sqlite3  # Workers 沒有這個模組，用到時才載入

    connection = sqlite3.connect(current_app.config["DATABASE"])
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def close(_error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init():
    with get() as c:
        c.executescript(SCHEMA)
        # 舊版資料庫可能沒有這些欄位
        columns = {row["name"] for row in c.execute("PRAGMA table_info(restaurants)")}
        added = {"price_min": "INTEGER", "price_max": "INTEGER"}
        added |= dict.fromkeys(("open_hours", "waiting", "lightness", "type", "tags", "zhuyin"), "TEXT")
        for column, kind in added.items():
            if column not in columns:
                c.execute(f"ALTER TABLE restaurants ADD COLUMN {column} {kind}")
        columns = {row["name"] for row in c.execute("PRAGMA table_info(users)")}
        for column in ("google_id", "friend_code"):
            if column not in columns:
                c.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT")
        if "ready" not in {row["name"] for row in c.execute("PRAGMA table_info(room_members)")}:
            c.execute("ALTER TABLE room_members ADD COLUMN ready INTEGER NOT NULL DEFAULT 0")
        c.executescript(INDEXES + BACKFILL)

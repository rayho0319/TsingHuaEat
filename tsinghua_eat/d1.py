"""Cloudflare D1 連線：提供與 sqlite3 相同的用法，其他程式不必區分資料庫。

D1 只有非同步介面，這裡用 run_sync 等待結果，讓 Flask 可以維持同步寫法。
每個指令各自提交，沒有跨指令的交易。
"""
from pyodide.ffi import run_sync


class Result:
    def __init__(self, data):
        self.rows = data["results"]
        self.rowcount = data["meta"]["changes"]
        self.lastrowid = data["meta"]["last_row_id"]

    def __iter__(self):
        return iter(self.rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Connection:
    def __init__(self, database):
        self.database = database

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        return False

    def close(self):
        pass

    def execute(self, sql, values=()):
        statement = self.database.prepare(sql)
        if values:
            statement = statement.bind(*values)
        return Result(run_sync(statement.run()))

    def executemany(self, sql, rows):
        for values in rows:
            self.execute(sql, values)

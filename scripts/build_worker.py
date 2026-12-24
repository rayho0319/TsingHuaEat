"""整理 Cloudflare Workers 要上傳的檔案，並由 CSV 產生 D1 的 SQL。

輸出到 cloudflare/build/（不納入版本控制）：
    src/      Python 程式
    public/   靜態檔案，由 Cloudflare 直接提供
    d1.sql    資料表與餐廳資料，可重複執行
"""
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKER = ROOT / "cloudflare"
sys.path.insert(0, str(ROOT))

from tsinghua_eat import catalog, db  # noqa: E402


def literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    if "\0" in value:
        raise ValueError("文字不可包含空字元")
    return "'" + value.replace("'", "''") + "'"


def seed_sql(path):
    """把同步餐廳的語法填入數值；D1 的匯入檔不能使用參數。"""
    return "".join(
        re.sub(r":(\w+)", lambda match: literal(values[match[1]]), sql).strip() + ";\n"
        for values in catalog.read_csv(path)
        for sql in (catalog.UPDATE, catalog.INSERT)
    )


def build(target=WORKER / "build"):
    for folder in ("src", "public"):
        shutil.rmtree(target / folder, ignore_errors=True)
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(ROOT / "tsinghua_eat", target / "src" / "tsinghua_eat", ignore=ignore)
    shutil.copy2(WORKER / "worker.py", target / "src" / "worker.py")
    shutil.copytree(ROOT / "static", target / "public" / "static")
    sql = db.SCHEMA + db.INDEXES + db.BACKFILL + seed_sql(ROOT / "data" / "restaurants.csv")
    (target / "d1.sql").write_text(sql, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    build()

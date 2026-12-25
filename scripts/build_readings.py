"""產生 tsinghua_eat/readings.py：常用字的注音對照表。

只有要增加字的時候才需要執行，網站本身不需要 pypinyin：
    pip install pypinyin
    python scripts/build_readings.py
收錄 Big5 的所有字，以及餐廳店名用到的字；多音字保留每個讀音。
"""
import csv
import re
from pathlib import Path

from pypinyin import Style, pinyin

ROOT = Path(__file__).resolve().parent.parent
HEADER = '''"""常用字的注音對照表，由 scripts/build_readings.py 產生，請勿手動修改。

資料來源：pypinyin（MIT License）。每行是一個讀音，後面接著讀這個音的字。
"""

TABLE = """
'''


def characters():
    for high in range(0xA4, 0xFA):
        for low in (*range(0x40, 0x7F), *range(0xA1, 0xFF)):
            yield bytes((high, low)).decode("big5", "ignore")
    with open(ROOT / "data" / "restaurants.csv", encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            yield from row["name"]


def table():
    sounds = {}
    for character in sorted(set(filter(re.compile(r"[\u4e00-\u9fff]").fullmatch, characters()))):
        for reading in pinyin(character, style=Style.BOPOMOFO, heteronym=True, errors="ignore")[0]:
            sounds.setdefault(reading, []).append(character)
    return "".join(f"{reading} {''.join(found)}\n" for reading, found in sorted(sounds.items()))


if __name__ == "__main__":
    text = HEADER + table() + '"""\n'
    (ROOT / "tsinghua_eat" / "readings.py").write_text(text, encoding="utf-8", newline="\n")

"""檢查 Python 在專案程式碼中的占比（依位元組數）。

採較嚴格的算法：不計入測試、資料檔、產生的對照表與第三方程式，避免灌高數字。
用法：python scripts/python_share.py [--min 50]
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANGUAGES = {".py": "Python", ".js": "JavaScript", ".html": "HTML", ".css": "CSS"}
SKIPPED = {"tests", "data", "vendor", "scripts", "venv", "node_modules", "build", "python_modules"}
GENERATED = {"readings.py"}


def measure(root=ROOT):
    sizes = Counter()
    for path in root.rglob("*"):
        folders = path.relative_to(root).parts[:-1]
        if any(f in SKIPPED or f.startswith(".") for f in folders) or path.suffix not in LANGUAGES or path.name in GENERATED:
            continue
        sizes[LANGUAGES[path.suffix]] += len(path.read_bytes().replace(b"\r\n", b"\n"))
    return sizes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--min", type=float, default=50, help="最低百分比")
    minimum = parser.parse_args().min
    sizes = measure()
    total = sum(sizes.values())
    for language, size in sizes.most_common():
        print(f"{language:<11}{size:>7} bytes {size / total:>7.1%}")
    share = sizes["Python"] / total * 100
    if share < minimum:
        sys.exit(f"Python share {share:.1f}% is below {minimum:g}%")


if __name__ == "__main__":
    main()

"""轉盤抽選：由伺服器決定結果，瀏覽器只播放 CSS 動畫。"""
import random
from dataclasses import dataclass

from . import db

MAX_SLICES = 8
FULL_TURNS = 5


@dataclass(frozen=True)
class Spin:
    winner: object
    items: list  # 每格一家，不重複；只有一家可顯示時為空，不顯示轉盤
    rotation: float = 0

    @property
    def slice_angle(self):
        return 360 / len(self.items)


# 使用系統亂數：Workers 會保存啟動時的狀態，一般亂數可能每次都從同一個起點開始
RANDOM = random.SystemRandom()


def spin(weighted, rng=RANDOM):
    """從 [(餐廳, 權重), ...] 依權重選出一家；沒有候選餐廳時回傳 None。"""
    if not weighted:
        return None
    winner = rng.choices([r for r, _ in weighted], [w for _, w in weighted])[0]

    # 格數等於家數；同名分店只放一格，中選的優先
    # 其餘格子也依權重挑選，越符合條件的店越常出現在轉盤上
    shuffled = sorted(weighted, key=lambda pair: rng.random() ** (1 / pair[1]))
    others = {r.name: r for r, _ in reversed(shuffled) if r.name != winner.name}
    if not others:
        return Spin(winner, [])
    items = [winner, *others.values()][:MAX_SLICES]
    rng.shuffle(items)

    index = items.index(winner)
    slice_angle = 360 / len(items)
    # 指針停在該格內的隨機位置，略為避開邊線
    offset = (rng.random() - 0.5) * (slice_angle - 1)
    rotation = 360 * FULL_TURNS - (index + 0.5) * slice_angle + offset
    return Spin(winner, items, round(rotation, 2))


def record_pick(restaurant_id):
    with db.get() as c:
        c.execute("UPDATE restaurants SET picks = picks + 1 WHERE id = ?", (restaurant_id,))

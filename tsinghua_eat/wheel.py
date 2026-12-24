"""轉盤抽選：由伺服器決定結果，瀏覽器只播放 CSS 動畫。"""
import random
from dataclasses import dataclass

from . import db

SLICES = 8
SLICE_ANGLE = 360 / SLICES
FULL_TURNS = 5


@dataclass(frozen=True)
class Spin:
    winner: object
    items: list  # 只有一家符合時為空，不顯示轉盤
    rotation: float = 0


def spin(candidates, rng=random):
    """以相同機率選出一家；沒有候選餐廳時回傳 None。"""
    if not candidates:
        return None
    winner = rng.choice(candidates)
    if len(candidates) == 1:
        return Spin(winner, [])

    others = [r for r in candidates if r.id != winner.id]
    items = [winner] + rng.sample(others, min(len(others), SLICES - 1))
    while len(items) < SLICES:  # 不足 8 家時重複填入
        items.append(rng.choice(candidates))
    rng.shuffle(items)

    index = next(i for i, r in enumerate(items) if r.id == winner.id)
    # 指針停在該格內的隨機位置，略為避開邊線
    offset = (rng.random() - 0.5) * (SLICE_ANGLE - 1)
    rotation = 360 * FULL_TURNS - (index + 0.5) * SLICE_ANGLE + offset
    return Spin(winner, items, round(rotation, 2))


def record_pick(restaurant_id):
    with db.get() as c:
        c.execute("UPDATE restaurants SET picks = picks + 1 WHERE id = ?", (restaurant_id,))

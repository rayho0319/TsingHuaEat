"""轉盤抽選：由伺服器決定結果，瀏覽器只播放 CSS 動畫。"""
import math
import random
from dataclasses import dataclass

from . import db

FULL_TURNS = 5
MAX_RATIO = 4  # 最大格最多是最小格的幾倍，避免機率低的店窄到看不見


@dataclass(frozen=True)
class Slice:
    restaurant: object
    start: float  # 從正上方順時針算起的角度
    angle: float

    @property
    def middle(self):
        return self.start + self.angle / 2


@dataclass(frozen=True)
class Spin:
    winner: object
    slices: list  # 每家候選餐廳一格；只有一家時為空，不顯示轉盤
    rotation: float = 0
    skipped: bool = False  # 是否跳過了上次抽到的店


# 使用系統亂數：Workers 會保存啟動時的狀態，一般亂數可能每次都從同一個起點開始
RANDOM = random.SystemRandom()


def slice_sizes(weights):
    """把權重轉成格子的相對大小：權重越高格子越大，但差距比實際機率小。

    大小 = 權重 ** 次方。次方是 1/2；差距會超過 MAX_RATIO 時再調低，順序與漸進關係不變。
    """
    spread = math.log(max(weights) / min(weights))
    power = min(1 / 2, math.log(MAX_RATIO) / spread) if spread else 1
    return [weight**power for weight in weights]


def spin(weighted, rng=RANDOM, skip=None):
    """從 [(餐廳, 權重), ...] 依權重選出一家；沒有候選餐廳時回傳 None。

    skip 是上次抽到的餐廳 ID，再抽一次時跳過；只剩那一家時仍會抽到它。
    """
    if not weighted:
        return None
    others = [(r, w) for r, w in weighted if r.id != skip]
    skipped = 0 < len(others) < len(weighted)
    if skipped:
        weighted = others
    winner = rng.choices([r for r, _ in weighted], [w for _, w in weighted])[0]
    if len(weighted) == 1:
        return Spin(winner, [], skipped=skipped)

    shuffled = rng.sample(weighted, len(weighted))
    sizes = slice_sizes([w for _, w in shuffled])
    total = sum(sizes)
    slices, start = [], 0
    for (restaurant, _), size in zip(shuffled, sizes):
        slices.append(Slice(restaurant, start, 360 * size / total))
        start += slices[-1].angle

    target = next(s for s in slices if s.restaurant is winner)
    # 指針停在該格內的隨機位置，避開兩側邊線
    stop = target.start + target.angle * rng.uniform(0.15, 0.85)
    return Spin(winner, slices, round(360 * FULL_TURNS - stop, 2), skipped)


def record_pick(restaurant_id):
    with db.get() as c:
        c.execute("UPDATE restaurants SET picks = picks + 1 WHERE id = ?", (restaurant_id,))

"""抽選權重：符合的偏好條件越多，被抽中的機會越高。

    權重 = BASE ** (符合項數 - 1)

以 BASE = 3 為例，符合 1、2、3、4、5 項的權重是 1、3、9、27、81。
一項都不符合時權重為 0，不會被抽中；沒有設定任何偏好時，每家機會相同。
只設定一項偏好時，不符合的餐廳也能抽中，權重是 1/3，否則放寬候選會和完全符合一樣。

使用者同意提供位置時，再乘上距離係數，離得越近機會越高：

    距離係數 = 1 / (1 + 距離 / HALF_DISTANCE)

以 HALF_DISTANCE = 1000 公尺為例，0、1000、3000 公尺的係數是 1、1/2、1/4。
"""

BASE = 3
HALF_DISTANCE = 1000


def weight(preferences):
    """preferences 是 {條件名稱: 是否符合}，只包含使用者有設定的條件。"""
    if not preferences:
        return 1
    matched = sum(preferences.values())
    return BASE ** (matched - 1) if matched or len(preferences) == 1 else 0


def distance_factors(distances):
    """依序回傳每家的距離係數；位置不明（None）的餐廳使用其他餐廳的平均值。"""
    known = [1 / (1 + d / HALF_DISTANCE) for d in distances if d is not None]
    average = sum(known) / len(known) if known else 1
    return [average if d is None else 1 / (1 + d / HALF_DISTANCE) for d in distances]


def room_weight(votes, people):
    """房間抽選：以平均每人符合的條件數計算，只有一個人時與 weight 的比例相同。"""
    return BASE ** (votes / people)

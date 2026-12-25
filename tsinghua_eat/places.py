"""餐廳所在建築的位置與距離計算。

座標取自 OpenStreetMap（© OpenStreetMap 貢獻者，ODbL 授權），是建築中心點，
所以同一棟的餐廳距離相同。距離是直線距離，不是步行路線。
"""
import math
from functools import lru_cache

from .i18n import t

# 餐廳的 area 包含關鍵字，就使用該座標（緯度、經度）
BUILDINGS = {
    "小吃部": (24.79303, 120.99306),
    "水木": (24.79233, 120.99413),
    "風雲": (24.79217, 120.99488),
    "旺宏": (24.79557, 120.99461),
    "綜四": (24.79539, 120.99683),
    "第二招待所": (24.79700, 120.99123),
    "人社院": (24.78983, 120.98926),
    "綜合教學大樓": (24.79412, 120.96461),  # 南大校區
}
EARTH_RADIUS = 6_371_000


@lru_cache(maxsize=None)
def locate(area):
    return next((position for keyword, position in BUILDINGS.items() if keyword in area), None)


def parse_position(latitude, longitude):
    """讀取瀏覽器傳來的座標；沒有提供或數值不合理時回傳 None。"""
    try:
        position = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return None
    return position if abs(position[0]) <= 90 and abs(position[1]) <= 180 else None


def distance(area, position):
    """使用者到餐廳的直線距離（公尺）；任一方位置不明時回傳 None。"""
    building = locate(area)
    if building is None or position is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*position, *building))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS * math.asin(math.sqrt(h))


def distance_label(meters):
    if meters >= 1000:
        return t("{n:.1f} 公里", n=meters / 1000)
    return t("{n:.0f} 公尺", n=max(round(meters, -1), 10))

"""餐廳所在建築的 Google 地圖地點與距離計算。

同一棟的餐廳使用同一個地點，所以地圖連結與距離都相同。距離是直線距離，不是步行路線。
"""
import math
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import urlencode

from .i18n import t


class Building(NamedTuple):
    name: str  # Google 地圖上的名稱；地點代號失效時，Google 會改用名稱搜尋
    place_id: str
    position: tuple[float, float]  # 該地點的緯度、經度


# 餐廳的 area 包含關鍵字，就使用該地點
BUILDINGS = {
    "小吃部": Building("國立清華大學 小吃部", "ChIJ5zwU9As2aDQR-mrTEokhMa4", (24.79314, 120.99310)),
    "水木": Building("水木生活中心", "ChIJKQfpBAw2aDQRH2IV5nUqsaA", (24.79237, 120.99398)),
    "風雲": Building("國立清華大學 風雲樓", "ChIJ37UXmYk3aDQRoMmwvsNhKjY", (24.79223, 120.99490)),
    "旺宏": Building("路易莎咖啡 清大圖書館門市", "ChIJKQfdNh83aDQRBNDIZPjzpLo", (24.79562, 120.99498)),  # 旺宏館沒有自己的地點
    "綜四": Building("國立清華大學 第四綜合大樓", "ChIJ7zaZjfs3aDQRdLi8FgRCkek", (24.79575, 120.99673)),
    "第二招待所": Building("清華大學 第二招待所", "ChIJ2bPUJAs2aDQRMyEuc3UiISM", (24.79703, 120.99120)),
    "人社院": Building("國立清華大學人文社會學院", "ChIJK_FoVQg2aDQRaLvWBEu5B2M", (24.78997, 120.98906)),
    "綜合教學大樓": Building("7-ELEVEN 耀明門市", "ChIJ4xceNu01aDQRuenNoUvWCVg", (24.79443, 120.96508)),  # 南大校區
}
EARTH_RADIUS = 6_371_000


@lru_cache(maxsize=None)
def locate(area):
    return next((building for keyword, building in BUILDINGS.items() if keyword in area), None)


def map_url(area):
    """直接開啟該建築在 Google 地圖上的地點；沒有登錄的建築才用名稱搜尋。"""
    building = locate(area)
    query = {"query": building.name, "query_place_id": building.place_id} if building else {"query": f"國立清華大學 {area}"}
    return "https://www.google.com/maps/search/?" + urlencode({"api": 1, **query})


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
    lat1, lon1, lat2, lon2 = map(math.radians, (*position, *building.position))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS * math.asin(math.sqrt(h))


def distance_label(meters):
    if meters >= 1000:
        return t("{n:.1f} 公里", n=meters / 1000)
    return t("{n:.0f} 公尺", n=max(round(meters, -1), 10))

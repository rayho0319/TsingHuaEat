"""搜尋餐廳：先比對文字與注音，都找不到時才逐步放寬。

店名與菜色標籤的注音在匯入餐廳資料時就算好，存在 restaurants.zhuyin；搜尋時只需要轉換使用者輸入的文字。
"""
import re
from functools import lru_cache

from .i18n import english_names
from .readings import TABLE

# 符合的等級，數字越小排越前面；SAME_SOUND 以後列在「你是不是要找」
NAME, SKIPPED, PLACE, ALIAS, TAG = range(5)
SAME_SOUND, OTHER_TONE, TAG_SOUND, SOUND_SKIPPED, NEAR_SOUND, TYPO = range(5, 11)
# 放寬的順序：前一階段一家都找不到，才進到下一階段
STAGES = (TAG_SOUND, NEAR_SOUND, TYPO)

# 同一組的說法互通，以小寫填寫；店家自己的菜色請填在 restaurants.csv 的 tags
SYNONYMS = (
    ("7-eleven", "小七", "seven", "711"),
    ("全家", "familymart"),
    ("麥當勞", "麥當當", "麥麥", "mcdonalds"),
    ("便利商店", "超商"),
    ("咖啡", "cafe", "coffee"),
    ("素食", "蔬食"),
    ("抄手", "餛飩"),
    ("韓式", "韓國"),
    ("日式", "和食", "日本料理"),
    ("甜品", "甜點"),
)
# 沒有空格時，用來切開詞彙的地點、種類與類型；同義詞與菜色標籤也會加入
TERMS = (
    "小吃部", "水木", "風雲樓", "風雲", "旺宏館", "旺宏", "人社院", "綜四館", "南大",
    "麵食", "飯類", "輕食", "速食", "早餐", "午晚餐", "飲料店", "飲料",
)
MAX_LENGTH = 40
TONES = "ˊˇˋ˙"
CHINESE = re.compile(r"[\u4e00-\u9fff]")
# 把輸入拆成一個個音節或字；注音可以還沒打完，例如「ㄋㄧ」，或只打聲母的「ㄙㄐ」
TOKEN = re.compile(rf"(?=[ㄅ-ㄩ])[ㄅ-ㄙ]?[ㄧ-ㄩ]?[ㄚ-ㄦ]?[{TONES}]?|\S")

FULL_WIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)} | {0x3000: " ", ord("臺"): "台"}
JOINERS = re.compile(r"[-'’‘._·・&]")  # 直接去掉，讓 7-11 與 711、McDonald's 與 McDonalds 相同
PUNCTUATION = re.compile(rf"[^\w\s{TONES}]|_")
# 容易混淆的音視為相同：ㄓㄔㄕ 與 ㄗㄘㄙ、ㄣ 與 ㄥ、ㄢ 與 ㄤ
NEAR = str.maketrans("ㄓㄔㄕㄥㄤ", "ㄗㄘㄙㄣㄢ")


def normalize(text):
    """全形轉半形、轉小寫、去標點。"""
    text = JOINERS.sub("", text.translate(FULL_WIDTH).lower())
    return " ".join(PUNCTUATION.sub(" ", text).split())


def _load():
    result = {}
    for line in TABLE.strip().split("\n"):
        sound, characters = line.split(" ")
        for character in characters:
            result[character] = (*result.get(character, ()), sound)
    return result


READINGS = _load()


def zhuyin(name, tags=()):
    """「蘇記牛肉麵」→「ㄙㄨ ㄐㄧˋ ㄋㄧㄡˊ ㄖㄡˋ/ㄖㄨˋ ㄇㄧㄢˋ」。

    一個字一段，多音字以 / 分隔，其他字元照原樣。菜色標籤接在後面，以 | 分隔。
    """
    return "|".join(
        " ".join("/".join(READINGS.get(c, (c,))) for c in normalize(text).replace(" ", "")) for text in (name, *tags)
    )


# ---- 讀音比對：以位元表示輸入的每個字，一次比完整個店名 ----


def _without_tone(sound):
    return sound.rstrip(TONES) or sound


def _near(sound):
    return _without_tone(sound).translate(NEAR)


LEVELS = (str, _without_tone, _near)  # 聲調相同、不分聲調、相近的音
TONED, TONELESS, SIMILAR = range(3)


@lru_cache(maxsize=512)
def _sounds(index):
    """店名與每個標籤：[(每個字在三種標準下的讀音), ...]。"""
    return tuple(
        tuple(tuple({level(s) for s in part.split("/")} for part in segment.split(" ")) for level in LEVELS)
        for segment in index.split("|")
    )


class Word:
    """使用者輸入的一個詞。"""

    def __init__(self, text):
        self.text = text
        self.tokens = TOKEN.findall(text)
        self.size = len(self.tokens)
        self.chinese = bool(CHINESE.search(text))
        self.typed = {i: token for i, token in enumerate(self.tokens) if "ㄅ" <= token[0] <= "ㄩ"}
        self.has_sound = self.chinese or bool(self.typed)
        self.synonyms = [
            normalize(other) for group in SYNONYMS for other in group
            if any(_means(text, normalize(member)) for member in group) and normalize(other) != text
        ]
        self.positions = []
        for level in LEVELS:
            found = {}
            for i, token in enumerate(self.tokens):
                for sound in () if i in self.typed else {level(s) for s in READINGS.get(token, (token,))}:
                    found[sound] = found.get(sound, 0) | 1 << i
            self.positions.append(found)

    def masks(self, segment, level):
        """店名的每個字，與輸入的哪幾個字同音。"""
        positions, result = self.positions[level], []
        for sounds in segment[level]:
            mask = 0
            for sound in sounds:
                mask |= positions.get(sound, 0)
            for i, typed in self.typed.items():  # 直接輸入的注音只要開頭相同
                if any(sound.startswith(LEVELS[level](typed)) for sound in sounds):
                    mask |= 1 << i
            result.append(mask)
        return result


def _means(text, member):
    """輸入是否就是這個說法；英文可以還沒打完。"""
    return text == member or len(text) > 2 and text.isascii() and member.startswith(text)


def _together(masks, size):
    """輸入的字連續出現。"""
    matched = 0
    for mask in masks:
        matched = (matched << 1 | 1) & mask
        if matched >> size - 1:
            return True
    return False


def _in_order(masks, size):
    """輸入的字依序出現，中間可以跳過其他字，例如「蘇牛」與「蘇記牛肉麵」。"""
    matched = 0
    for mask in masks:
        if mask >> matched & 1:
            matched += 1
            if matched == size:
                return True
    return False


def _one_mistake(masks, size):
    """連續出現，但容許多一個字、少一個字、錯一個字或前後顛倒。"""
    last, before = 0, 0  # 上一個字與再上一個字為止，沒有錯誤時符合到哪裡
    previous, mistaken = 0, 1
    for mask in masks:
        current = (last << 1 | 1) & mask
        swapped = ((before << 1 | 1) & mask) << 1 & previous
        mistaken = (mistaken << 1 | 1) & mask | last | (last << 1 | 1) | current << 1 | 1 | swapped
        if mistaken >> size - 1 & 1:
            return True
        last, before, previous = current, last, mask
    return False


def _one_typo(a, b):
    """兩個英文單字是否只差一個字母，或相鄰兩個字母顛倒。"""
    if abs(len(a) - len(b)) > 1:
        return False
    while a and b and a[0] == b[0]:
        a, b = a[1:], b[1:]
    while a and b and a[-1] == b[-1]:
        a, b = a[:-1], b[:-1]
    return max(len(a), len(b)) <= 1 or len(a) == len(b) == 2 and a == b[::-1]


# ---- 每家店的等級 ----


@lru_cache(maxsize=512)
def _texts(name, english, *places):
    names = (normalize(name).replace(" ", ""), normalize(english).replace(" ", ""))
    letters = set(re.findall(r"[a-z]{3,}", f"{normalize(name)} {normalize(english)}"))
    return names, letters, "|".join(map(normalize, places))


def _rank_word(r, word, loose):
    english, english_area = english_names(r)
    names, letters, places = _texts(r.name, english, r.area_group, r.area, r.category, r.type or "", english_area)
    text = word.text
    if text in names[0] or text in names[1]:
        return NAME
    if word.chinese:
        rest = iter(names[0])
        if all(c in rest for c in text):
            return SKIPPED
    if text in places:
        return PLACE
    if any(other in name for other in word.synonyms for name in names):
        return ALIAS
    if any(text in tag or tag in word.synonyms for tag in r.tag_list):
        return TAG
    if word.has_sound:
        return _rank_sound(word, _sounds(r.zhuyin or zhuyin(r.name, r.tag_list)), loose)
    if loose and len(text) > 3 and any(_one_typo(text, other) for other in letters):
        return TYPO
    return None


def _rank_sound(word, segments, loose):
    size, name = word.size, segments[0]
    single = size == 1 and not word.typed  # 只有一個字時很容易同音，放寬後才比對
    toned, toneless = word.masks(name, TONED), word.masks(name, TONELESS)
    if not single:
        if _together(toned, size):
            return SAME_SOUND
        if _together(toneless, size):
            return OTHER_TONE
        if any(_together(word.masks(tag, TONELESS), size) for tag in segments[1:]):
            return TAG_SOUND
    if not loose:
        return None
    if _in_order(toned, size):
        return SOUND_SKIPPED
    similar = word.masks(name, SIMILAR)
    if not single and _together(similar, size):
        return NEAR_SOUND
    if size > 2:
        mistaken = _in_order(similar, size) or _one_mistake(toneless, size)
    else:  # 兩個字只容許顛倒，或從店名第一個字開始跳字，否則幾乎什麼都符合
        mistaken = toneless[0] & 1 and _in_order(toneless, size) or _together([(mask & 1) << 1 | mask >> 1 for mask in toneless], size)
    return TYPO if mistaken else None


def _rank(r, words, loose):
    """每個詞都要符合，以最不準確的那個詞為準。"""
    worst = NAME
    for word in words:
        found = _rank_word(r, word, loose)
        if found is None:
            return None
        worst = max(worst, found)
    return worst


def _split(text, terms):
    """「風雲牛肉麵」→ 風雲、牛肉麵：從左到右找最長的詞彙，剩下的字各自成詞。"""
    pieces, rest, i = [], "", 0
    while i < len(text):
        size = next((n for n in range(min(8, len(text) - i), 1, -1) if text[i : i + n] in terms), 0)
        if size:
            pieces += [rest, text[i : i + size]]
            rest = ""
        else:
            rest += text[i]
        i += size or 1
    return [piece for piece in (*pieces, rest) if piece]


@lru_cache(maxsize=32)
def find(restaurants, keyword):
    """回傳 {餐廳 ID: 等級}。比對全部的餐廳，讓放寬的程度不受篩選條件影響。"""
    texts = normalize(keyword[:MAX_LENGTH]).split()
    ways = [[Word(text) for text in texts]]
    result = _find(restaurants, ways, loose=False)
    if result or not texts:
        return result
    terms = {*TERMS, *(normalize(s) for group in SYNONYMS for s in group), *(t for r in restaurants for t in r.tag_list)}
    pieces = [piece for text in texts for piece in _split(text, terms)]
    if pieces != texts:
        ways.append([Word(text) for text in pieces])
    result = _find(restaurants, ways, loose=True)
    best = next((stage for stage in STAGES if any(rank <= stage for rank in result.values())), TYPO)
    return {id: rank for id, rank in result.items() if rank <= best}


def _find(restaurants, ways, loose):
    result = {}
    for r in restaurants:
        ranks = [rank for words in ways if (rank := _rank(r, words, loose)) is not None]
        if ranks:
            result[r.id] = min(ranks)
    return result

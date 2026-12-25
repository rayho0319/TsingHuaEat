"""搜尋餐廳：先比對文字，再比對注音，越準確的排越前面。

店名的注音在匯入餐廳資料時就算好，存在 restaurants.zhuyin；搜尋時只需要轉換使用者輸入的文字。
"""
import re
from functools import lru_cache

from .i18n import english_names
from .readings import TABLE

# 符合的等級，數字越小排越前面；SAME_SOUND 以後是讀音相近
NAME, SKIPPED, PLACE, ALIAS, SAME_SOUND, OTHER_TONE, SOUND_SKIPPED = range(7)

# 店名以外的常見叫法，以小寫填寫
ALIASES = {
    "7-ELEVEN": ("小七", "7-11", "711", "便利商店", "超商"),
    "全家便利商店": ("超商",),
    "麥當勞": ("麥當當", "麥麥"),
}
MAX_LENGTH = 40
TONES = "ˊˇˋ˙"
CHINESE = re.compile(r"[\u4e00-\u9fff]")
# 把輸入拆成一個個音節或字；注音可以還沒打完，例如「ㄋㄧ」，或只打聲母的「ㄙㄐ」
TOKEN = re.compile(rf"(?=[ㄅ-ㄩ])[ㄅ-ㄙ]?[ㄧ-ㄩ]?[ㄚ-ㄦ]?[{TONES}]?|\S")


def _load():
    result = {}
    for line in TABLE.strip().split("\n"):
        sound, characters = line.split(" ")
        for character in characters:
            result[character] = (*result.get(character, ()), sound)
    return result


READINGS = _load()


def zhuyin(name):
    """「蘇記牛肉麵」→「ㄙㄨ ㄐㄧˋ ㄋㄧㄡˊ ㄖㄡˋ/ㄖㄨˋ ㄇㄧㄢˋ」：一個字一段，多音字以 / 分隔，其他字元照原樣。"""
    return " ".join("/".join(READINGS.get(c, (c,))) for c in name.lower() if not c.isspace())


def _without_tones(sounds):
    return tuple(sound.rstrip(TONES) for sound in sounds)


@lru_cache(maxsize=512)
def _name_sounds(index):
    """店名每個字的 (讀音, 不含聲調的讀音)。"""
    readings = [part.split("/") for part in index.split(" ")]
    return tuple((sounds, _without_tones(sounds)) for sounds in readings)


@lru_cache(maxsize=64)
def _words(keyword):
    """空格分開的每個詞與它每個字的讀音。"""
    return tuple((word, _matchers(word)) for word in keyword[:MAX_LENGTH].lower().split())


def _matchers(word):
    """每個字的 (直接輸入的注音, 讀音, 不含聲調的讀音)。只有一個字時太容易同音，不比對讀音；直接輸入注音則不限。"""
    tokens = TOKEN.findall(word)
    typed = [token if "ㄅ" <= token[0] <= "ㄩ" else None for token in tokens]
    if not any(typed) and (len(tokens) < 2 or not CHINESE.search(word)):
        return ()
    sounds = [READINGS.get(token, (token,)) for token in tokens]
    return tuple(zip(typed, sounds, map(_without_tones, sounds)))


def _same_sound(asked, item):
    typed, sounds, _ = asked
    if typed:
        return any(sound.startswith(typed) for sound in item[0])
    return any(sound in item[0] for sound in sounds)


def _similar_sound(asked, item):
    return _same_sound(asked, item) if asked[0] else any(sound in item[1] for sound in asked[2])


def _together(asked, items, same):
    """asked 是否連續出現在 items 中。"""
    return any(all(map(same, asked, items[i:])) for i in range(len(items) - len(asked) + 1))


def _in_order(asked, items, same):
    """asked 是否依序出現在 items 中，中間可以跳過其他字，例如「蘇牛」與「蘇記牛肉麵」。"""
    rest = iter(items)
    return all(any(same(a, item) for item in rest) for a in asked)


def _rank_word(r, word, asked):
    name, (english, english_area) = r.name.lower(), english_names(r)
    if word in name or word in english.lower():
        return NAME
    if CHINESE.search(word) and _in_order(word, name, str.__eq__):
        return SKIPPED
    if any(word in text.lower() for text in (r.area_group, r.area, r.category, r.type or "", english_area)):
        return PLACE
    if any(word in alias for alias in ALIASES.get(r.name, ())):
        return ALIAS
    if not asked:
        return None
    sounds = _name_sounds(r.zhuyin or zhuyin(r.name))
    if _together(asked, sounds, _same_sound):
        return SAME_SOUND
    if _together(asked, sounds, _similar_sound):
        return OTHER_TONE
    # 同音又跳字很容易誤中，所以要從店名的第一個字開始
    if _same_sound(asked[0], sounds[0]) and _in_order(asked, sounds, _same_sound):
        return SOUND_SKIPPED
    return None


def rank(r, keyword):
    """餐廳符合搜尋文字的等級；每個詞都要符合，以最不準確的那個詞為準。不符合時回傳 None。"""
    ranks = [_rank_word(r, word, asked) for word, asked in _words(keyword)]
    return None if None in ranks else max(ranks, default=NAME)


def sounds_alike(r, keyword):
    """只有讀音相近，文字並不符合。"""
    return rank(r, keyword) >= SAME_SOUND

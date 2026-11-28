"""文字を比べる前にそろえる処理と、誤りの数え方。"""

from __future__ import annotations

import re
import unicodedata

import numpy as np

_PUNCT = re.compile(r"[\s　、。，．・「」『』（）()\[\]【】〈〉《》<>!！?？:：;；,.…‥\-—―~〜\"'’‘“”/／\\|*＊#＃&＆%％]+")


def is_japanese_char(ch: str) -> bool:
    code = ord(ch)
    return 0x3040 <= code <= 0x30FF or 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or 0xFF66 <= code <= 0xFF9F


_DIGIT = {"〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_SMALL = {"十": 10, "百": 100, "千": 1000}
_BIG = {"万": 10**4, "億": 10**8, "兆": 10**12}
_NUMBER = re.compile("[" + "".join(_DIGIT) + "".join(_SMALL) + "".join(_BIG) + "0-9]+")


def _to_digits(match: re.Match) -> str:
    s = match.group()
    if s.isdigit() and s.isascii():
        return s
    if all(c in _DIGIT or c.isdigit() for c in s):
        # 二〇二六 のように、位の字が無いものは、そのまま並べる。
        return "".join(str(_DIGIT.get(c, c)) for c in s)
    total = section = 0
    number = None
    for c in s:
        if c in _DIGIT or c.isdigit():
            number = (number or 0) * 10 + (_DIGIT[c] if c in _DIGIT else int(c))
        elif c in _SMALL:
            section += (1 if number is None else number) * _SMALL[c]
            number = None
        else:
            section += number or 0
            total += (section or 1) * _BIG[c]
            section, number = 0, None
    return str(total + section + (number or 0))


def kanji_numbers_to_digits(text: str) -> str:
    """漢数字を算用数字にする(三百 → 300、一億二千万 → 120000000)。

    正解の文とモデルの文の両方に同じ処理をかけるので、数でない「一」や「千」が変わっても、比べる結果は変わらない。
    """
    return _NUMBER.sub(_to_digits, text)


def normalize(text: str) -> str:
    """全角と半角、大文字と小文字、漢数字と算用数字をそろえ、句読点と空白を 1 つの空白にする。

    英語の数の書き方(twenty と 20)はそろえない。その分は誤りに数えられる。
    """
    text = unicodedata.normalize("NFKC", text).lower()
    text = kanji_numbers_to_digits(text)
    return _PUNCT.sub(" ", text).strip()


def tokens(text: str, unit: str) -> list[str]:
    """比べる単位に分ける。unit は char(文字)か word(単語)。"""
    text = normalize(text)
    if unit == "word":
        return text.split()
    return [ch for ch in text if ch != " "]


def unit_for(lang: str) -> str:
    """日本語は文字、英語は単語で比べる。混ざる音は文字で比べる。"""
    return "word" if lang == "en" else "char"


def edit_distance(a: list[str], b: list[str]) -> int:
    """a を b にするのに要る、入れ替え・足す・消すの最小の回数。"""
    if not a:
        return len(b)
    if not b:
        return len(a)
    ids: dict[str, int] = {}
    x = np.array([ids.setdefault(t, len(ids)) for t in a], dtype=np.int64)
    y = np.array([ids.setdefault(t, len(ids)) for t in b], dtype=np.int64)
    index = np.arange(len(y) + 1, dtype=np.int64)
    prev = index.copy()
    for i in range(len(x)):
        cur = np.empty_like(prev)
        cur[0] = i + 1
        # 上から(消す)と、斜めから(入れ替えか一致)の小さいほう。
        cur[1:] = np.minimum(prev[1:] + 1, prev[:-1] + (y != x[i]))
        # 左から(足す)は、左へたどった最小に、離れた分を足したもの。
        cur = np.minimum.accumulate(cur - index) + index
        prev = cur
    return int(prev[-1])


def error_rate(reference: str, hypothesis: str, unit: str) -> float | None:
    """誤りの割合(誤りの数 / 正解の長さ)。正解が空なら None。"""
    ref = tokens(reference, unit)
    if not ref:
        return None
    return edit_distance(ref, tokens(hypothesis, unit)) / len(ref)


def similarity(a: str, b: str, unit: str) -> float:
    """2 つの文がどのくらい同じか(0〜1)。"""
    ta, tb = tokens(a, unit), tokens(b, unit)
    longest = max(len(ta), len(tb))
    return 1.0 if longest == 0 else 1.0 - edit_distance(ta, tb) / longest


def repetition(text: str, unit: str, n: int = 4) -> float:
    """同じ言い回しの繰り返しの度合い(0〜1)。n 個ならびのうち、2 回目以降のものの割合。"""
    t = tokens(text, unit)
    if len(t) < n * 4:
        return 0.0
    grams = [tuple(t[i : i + n]) for i in range(len(t) - n + 1)]
    return 1.0 - len(set(grams)) / len(grams)


def japanese_ratio(text: str) -> float | None:
    """文字のうち、日本語の文字(かな、漢字)の割合。文字が無ければ None。"""
    letters = [ch for ch in normalize(text) if ch.isalpha()]
    if not letters:
        return None
    return sum(is_japanese_char(ch) for ch in letters) / len(letters)


def char_count(text: str) -> int:
    return len(tokens(text, "char"))

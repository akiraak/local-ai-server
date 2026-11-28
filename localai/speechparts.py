"""読み上げる文字を、文の切れ目(長い文は読点)で分ける。標準のライブラリだけで動く。

2026-11-25 に、2 つ目の使い手(読み上げの worker の「分けて、できた順に返す」頼み方)が出たので、
`spark-ai-lab/apps/pm-voice/server/server.py` の `speech_parts` と同じ決まりを、ここに置いた。
2026-11-26 に、pm-voice のサーバも、自分の写しをやめてここを呼ぶようになった(spark-ai-lab/docs/plans/archive/tts-parts.md の Step 3。
Markdown の飾りを取る処理と、見積もりの数字は、サーバの側にある)。

決まり:

- 区切りは、できた順に 1 つずつ鳴らされる。作るほうが速ければ、待つのは最初の区切りの前だけ。
  i 番目の前の待ち = i 番目を作る秒 − 前の区切りを鳴らす秒。
- 次の区切りを作る秒の見積もりが「前の区切りを鳴らし終えるまでの残り + 待ちの目安(`gap`)」を超えないところまで、
  文(長い文は読点まで)をつなぐ。1 つ目は短くなり、だんだん長くなる。
- 文の途中で終わるより、文の終わりで終わるほうを選ぶ。言語が変わるところでも分ける。
- 読点で切るとき、`min_clause` 秒より短い音になる切れ端は作らない(細かく切ると、途切れる頻度が多すぎる。
  2026-11-25、利用者が iPhone で聞いて決めた)。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_CJK = "぀-ヿ㐀-䶿一-鿿"
_SENTENCE = re.compile(r"(?<=[。！？!?])\s*|(?<=\.)\s+")
_EN_CLAUSE = re.compile(r"(?<=[,;:])\s+|\s+(?=(?:and|but|or|so|because|although|while|when|which|if)\s)")


@dataclass
class Timing:
    """見積もりの数字(titan、RTX 3090 Ti、faster-qwen3-tts で測った値。2026-11-25、spark-ai-lab/docs/plans/tts-speedup-results.md)。"""

    #: 区切りの前の待ちの目安(秒)。
    gap: float = 1.5
    #: 2 つ目からの区切りの前の待ちの目安(秒)。None なら `gap` と同じ。`gap` は 1 つ目の長さ(最初の音までの秒)も決めるので、
    #: 最初の音は早いまま、あいだの待ちだけを減らしたいときに、こちらを小さくする(2 つ目からの区切りが短くなる)。
    later_gap: float | None = None
    #: 作る秒 = synth_ratio × 音の秒 + overhead。
    synth_ratio: float = 0.33
    overhead: float = 0.3
    #: 音の秒 = seconds_per_char × 字 + audio_base。
    seconds_per_char: dict = field(default_factory=lambda: {"ja": 0.156, "en": 0.063})
    audio_base: dict = field(default_factory=lambda: {"ja": 0.37, "en": 0.57})
    #: 読点で切るとき、これより短い音(秒)になる切れ端は作らない。
    min_clause: float = 3.0
    #: 1 つ目の区切りの、頭の無音を切るときに減る音の秒(切らないなら 0)。
    head_trim: float = 0.45
    #: 1 つの区切りの文字の上限。
    max_chars: int = 300

    def audio_seconds(self, text: str, lang: str) -> float:
        lang = lang if lang in self.seconds_per_char else "ja"
        return len(text) * self.seconds_per_char[lang] + self.audio_base[lang]

    def synth_seconds(self, text: str, lang: str) -> float:
        return self.synth_ratio * self.audio_seconds(text, lang) + self.overhead


#: 頼みから変えてよい数字(`timing_from`)。辞書の数字(`seconds_per_char`、`audio_base`)は変えさせない。
_TIMING_NUMBERS = ("gap", "later_gap", "synth_ratio", "overhead", "min_clause", "head_trim", "max_chars")


def timing_from(given) -> Timing | None:
    """頼みの `timing`(`{"gap": 1.5, ...}`)から `Timing` を作る。省かれていれば None(使う側の既定)。

    知らない名前、数でない値は ValueError。`max_chars` は 1〜300。
    """
    if given is None:
        return None
    if not isinstance(given, dict):
        raise ValueError("timing は {名前: 数} の形で渡す")
    values = {}
    for name, value in given.items():
        if name not in _TIMING_NUMBERS:
            raise ValueError(f"timing に知らない名前がある: {name}")
        if value is None and name == "later_gap":
            values[name] = None
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"timing の {name} が数でない")
        values[name] = value
    if "max_chars" in values:
        values["max_chars"] = int(values["max_chars"])
        if not 1 <= values["max_chars"] <= 300:
            raise ValueError("timing の max_chars は 1〜300")
    return Timing(**values)


def guess_lang(text: str) -> str:
    """かなか漢字があれば日本語、無ければ英語。"""
    return "ja" if re.search(f"[{_CJK}]", text) else "en"


def readable_lines(text: str) -> list[str]:
    """Markdown の飾りを取り、読まないもの(コード、表、URL)を除く。"""
    out: list[str] = []
    in_code = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            if not in_code:
                out.append("(コードは画面で)")
            in_code = not in_code
            continue
        if in_code:
            continue
        if s.startswith("|"):
            if not out or out[-1] != "(表は画面で)":
                out.append("(表は画面で)")
            continue
        if re.fullmatch(r"[-*_=]{3,}", s):
            continue
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^(>\s?)+", "", s)
        s = re.sub(r"^([-*+]|\d+[.)])\s+(\[[ xX~-]\]\s+)?", "", s)
        s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"<?https?://\S+>?", "", s)
        s = re.sub(r"`([^`]*)`", r"\1", s)
        s = re.sub(r"\*\*|__|~~|\*", "", s)
        s = re.sub(r"\s+", " ", s).strip()
        s = re.sub(f"(?<=[{_CJK}、。])\\s+(?=[{_CJK}、。])", "", s)  # 日本語の文字のあいだの空白(URL を除いたあとなど)
        # 数字と日本語の文字のあいだの空白(「30 回」)。空白があると、そこで文が切れたように読むことがある。
        s = re.sub(f"(?<=[0-9])\\s+(?=[{_CJK}])|(?<=[{_CJK}])\\s+(?=[0-9])", "", s)
        if s:
            out.append(s)
    return out


def _join(a: str, b: str, lang: str) -> str:
    return a + ("" if lang == "ja" else " ") + b


def _close(sentence: str, lang: str) -> str:
    """終わりの記号が無い文(見出し、箇条書き)に付ける。続けて読んだときに、間が空くように。"""
    if re.search(r"[。！？!?.:：…)）」』]$", sentence):
        return sentence
    return sentence + ("。" if lang == "ja" else ".")


def _cut(sentence: str, max_chars: int) -> list[str]:
    """長すぎる文を、読点か空白で max_chars 字までに切る。"""
    out = []
    while len(sentence) > max_chars:
        head = sentence[:max_chars]
        at = max(head.rfind("、"), head.rfind(", "), head.rfind(" "))
        at = at + 1 if at > max_chars // 2 else max_chars
        out.append(sentence[:at].strip())
        sentence = sentence[at:].strip()
    return out + ([sentence] if sentence else [])


def _clauses(sentence: str, lang: str, timing: Timing) -> list[str]:
    """1 文を、読点(英語はコンマなどと、and や but などの前)で切る。短すぎる切れ端は、隣とつなぐ。"""
    pieces = [p for p in re.split(r"(?<=、)" if lang == "ja" else _EN_CLAUSE, sentence) if p.strip()]
    out: list[str] = []
    for piece in pieces:
        if out and timing.audio_seconds(out[-1], lang) < timing.min_clause:
            out[-1] = _join(out[-1], piece, lang)
        else:
            out.append(piece)
    if len(out) > 1 and timing.audio_seconds(out[-1], lang) < timing.min_clause:
        out[-2:] = [_join(out[-2], out[-1], lang)]
    return out


def split(lines: list[str], lang: str | None = None, timing: Timing | None = None, close: bool = True) -> list[dict]:
    """行の並びを、読み上げの区切りに分ける。`[{"text", "lang"}, ...]`。

    - `lang`: 決まっていれば、全部の区切りをその言語にする。None なら、文ごとに文字から決める(言語が変わるところで分ける)。
    - `close`: 終わりの記号が無い行に、句点(英語はピリオド)を付けるか。
    """
    timing = timing or Timing()
    units: list[tuple[str, str, bool]] = []  # 文字、言語、文の終わりか
    for line in lines:
        for s in _SENTENCE.split(line):
            s = s.strip()
            if not s:
                continue
            its = lang or guess_lang(s)
            for piece in _cut(_close(s, its) if close else s, timing.max_chars):
                clauses = _clauses(piece, its, timing)
                units.extend((clause, its, n == len(clauses) - 1) for n, clause in enumerate(clauses))
    parts: list[dict] = []
    ready = end = 0.0  # 見積もりの時刻(秒): 前の区切りが届く、前の区切りを鳴らし終える
    i = 0
    while i < len(units):
        part, its, whole = units[i]
        i += 1
        budget = (timing.gap if not parts or timing.later_gap is None else timing.later_gap) + (end - ready)
        at_sentence = (part, i) if whole else None  # 文の終わりで終わる、いちばん長い形
        while i < len(units) and units[i][1] == its:
            longer = _join(part, units[i][0], its)
            if len(longer) > timing.max_chars or timing.synth_seconds(longer, its) > budget:
                break
            part = longer
            i += 1
            if units[i - 1][2]:
                at_sentence = (part, i)
        if at_sentence:
            part, i = at_sentence
        first = not parts
        parts.append({"text": part, "lang": its})
        ready += timing.synth_seconds(part, its)
        end = max(ready, end) + timing.audio_seconds(part, its) - (timing.head_trim if first else 0.0)
    return parts

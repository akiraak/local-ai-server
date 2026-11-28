"""Whisper 系(faster-whisper)の呼び方。

実験(`spark-ai-lab/experiments/pc-audio-transcription/eval/`)の採点と、アプリ(`spark-ai-lab/apps/pc-audio-log/worker/`)が、
同じ呼び方、同じ設定で使う。
"""

from __future__ import annotations

import inspect
import os
import sys
from dataclasses import dataclass

import numpy as np

from . import RATE


@dataclass
class Spec:
    name: str
    kind: str  # segment: 声の区切りごとに渡す / stream: 続けて流し込む
    env: str  # 動かす Python の環境(fw: faster-whisper / hf: transformers)
    langs: tuple[str, ...]  # 扱える言語
    needs_lang: bool = False  # 言語を指定しないと動かない
    note: str = ""
    repo: str = ""  # 重みを取ってくる場所


#: faster-whisper で動かすモデル。
SPECS = {
    s.name: s
    for s in [
        Spec("whisper-large-v3-turbo", "segment", "fw", ("ja", "en"), repo="mobiuslabsgmbh/faster-whisper-large-v3-turbo"),
        Spec("whisper-large-v3", "segment", "fw", ("ja", "en"), repo="Systran/faster-whisper-large-v3"),
        Spec("kotoba-whisper-v2.0", "segment", "fw", ("ja",), needs_lang=True, repo="kotoba-tech/kotoba-whisper-v2.0-faster", note="日本語用"),
    ]
}


class Adapter:
    """モデルの呼び方をそろえる。"""

    spec: Spec

    def load(self) -> None:
        raise NotImplementedError

    def transcribe(self, audio: np.ndarray, lang: str | None) -> dict:
        """声のひと区切り(float32、16 kHz)を文字にする。

        返すのは {"text": ..., "lang": 見分けた言語(分かれば)}。
        lang が None なら、モデルに言語を見分けさせる。
        """
        raise NotImplementedError

    def describe(self) -> dict:
        """記録に残す、動かし方の細かいところ。"""
        return {}

    def wake(self) -> None:
        """GPU を省電力の状態に落とさないための計算を 1 回する。何も返さない。"""


#: 句読点を付けさせるための手がかり(Whisper の initial_prompt)。この言語と見分けたときだけ渡す。
#: 日本語は、何も渡さないと「。」がほとんど付かない(2026-11-22 の運用で、258 個のうち 43 個)。
#: 英語は、何も渡さなくても句点が付くので、渡さない。
#:
#: 手がかりは、文の途中で終わる形にする。Whisper は手がかりを「直前に書いた文字」として読むので、言い切りで
#: 終わる手がかりを渡すと、文の途中から始まる音で、音をまるごと飛ばして「以上です。」などと書くことがある
#: (2026-11-26、titan で。前の手がかり `OLD_PUNCTUATION_PROMPTS` は、796 個のうち 30 個で文字が抜けた。
#: いまの手がかりは 1 個。`spark-ai-lab/docs/plans/punctuation-collapse-results.md`)。文を変えるときは、
#: `spark-ai-lab/experiments/punctuation-collapse/` で確かめ直す(同じ「文の途中で終わる形」でも、19 個抜ける文があった)。
PUNCTUATION_PROMPTS = {
    "ja": "はい。そうですね、それで、",
}

#: 2026-11-22 から 2026-11-26 まで渡していた手がかり。環境変数 `LOCAL_AI_ASR_PUNCTUATION=old` で、これに戻す。
OLD_PUNCTUATION_PROMPTS = {
    "ja": "こんにちは。今日は、いい天気ですね。それでは、始めましょう。",
}

#: この秒数より長い音で、1 秒あたりの文字がこれより少ないときは、手がかりなしでも作って、長さを比べる。
#: 日本語の話し言葉は、1 秒に 5〜8 文字くらい。まるごと飛ばしたときは、0.3 文字くらいになる。
SHORT_SECONDS = 3.0
SHORT_RATE = 1.5


def _bare(text: str) -> str:
    """句読点と空白を除いた文字。"""
    return "".join(ch for ch in text if ch.isalnum())


def _letters(text: str) -> int:
    return len(_bare(text))


def _prompt_words(prompt: str) -> list[str]:
    return [w for w in prompt.replace("、", "。").split("。") if w]


def _echoes_prompt(text: str, prompt: str) -> bool:
    """手がかりの文が、そのまま文字に出ている(前の手がかりのときの見分け方。`LOCAL_AI_ASR_PUNCTUATION=old` で使う)。"""
    return any(w in text for w in _prompt_words(prompt) if len(w) >= 4)


def _only_prompt(text: str, prompt: str) -> bool:
    """文字が、手がかりの言葉だけでできている(声が無い音などで、手がかりをそのまま書くことがある)。"""
    rest = text
    for word in sorted(_prompt_words(prompt), key=len, reverse=True):
        rest = rest.replace(word, "")
    return _letters(text) > 0 and _letters(rest) == 0


def _too_short(text: str, seconds: float) -> bool:
    """音の長さにくらべて、文字が少なすぎる。何も書かなかったとき(声が無いとみなした)は、当たらない。"""
    return seconds >= SHORT_SECONDS and 0 < _letters(text) < SHORT_RATE * seconds


def _much_shorter(text: str, other: str) -> bool:
    """text が、other の 6 割に届かず、6 文字以上短い。"""
    a, b = _letters(text), _letters(other)
    return a < 0.6 * b and b - a >= 6


def settle(text: str, prompt: str, seconds: float, plain, old: bool = False) -> str:
    """手がかりありで作った文字を、そのまま取るか、手がかりなしの文字に替えるかを決める。

    `plain()` は、手がかりなしで作り直して、その文字を返す(呼んだときだけ、デコーダをもう 1 回通す)。
    - 手がかりの言葉だけでできているとき: 手がかりなしでも作り、言葉が違えば、そちらを取る
      (本当に「はい」と言ったときは、言葉が同じなので、「。」の付いたほうを残す)。
    - 音の長さにくらべて短すぎるとき: 手がかりなしでも作り、そちらがはっきり長ければ、そちらを取る。
    """
    if old:
        return plain() if _echoes_prompt(text, prompt) else text
    if _only_prompt(text, prompt):
        other = plain()
        return text if _bare(other) == _bare(text) else other
    if _too_short(text, seconds):
        other = plain()
        if _much_shorter(text, other):
            return other
    return text


#: faster-whisper の中の作りが変わって、エンコーダを 1 回で済ませる呼び方ができないときに出る種類の誤り。
_SHAPE_ERRORS = (AttributeError, ImportError, KeyError, TypeError)


class FasterWhisperAdapter(Adapter):
    """faster-whisper の Whisper。区切り 1 つにつき、エンコーダ(いちばん重い部分)を 1 回だけ通す。

    faster-whisper 1.2.1 の `transcribe()` は、言語を見分けるときと、文字にするときで、エンコーダを
    2 回通す(見分けたときの出力を捨てる)。ここでは、中の関数を順に呼んで、出力を使い回す
    (titan で、区切り 1 つ 264 → 180 ミリ秒。文字は同じ。2026-11-25、`spark-ai-lab/docs/plans/stt-speedup-results.md`)。

    - 公開の口でない関数(`encode`、`generate_segments`、`TranscriptionOptions`)を呼ぶ。faster-whisper の版を
      上げたら、`spark-ai-lab/experiments/stt-speedup/` で確かめ直す。呼べなければ、知らせを 1 行書いて、いままでの呼び方に戻る。
    - 環境変数 `LOCAL_AI_ASR_ENCODE=twice` で、はじめから、いままでの呼び方(`transcribe()` を呼ぶ)にする。
    - 環境変数 `LOCAL_AI_ASR_PUNCTUATION=old` で、句読点の手がかりを前のものに戻す。`off` で、渡さない。
    """

    def __init__(
        self,
        spec: Spec,
        compute_type: str = "int8_float16",
        beam_size: int = 5,
        device: str = "cuda",
        punctuation_prompt: bool = True,
        one_encode: bool | None = None,
    ):
        self.spec = spec
        self.compute_type = compute_type
        self.beam_size = beam_size
        self.device = device
        mode = os.environ.get("LOCAL_AI_ASR_PUNCTUATION", "")
        self.punctuation_prompt = punctuation_prompt and mode != "off"
        self.old_prompt = mode == "old"
        self.prompts = OLD_PUNCTUATION_PROMPTS if self.old_prompt else PUNCTUATION_PROMPTS
        if one_encode is None:
            one_encode = os.environ.get("LOCAL_AI_ASR_ENCODE", "once") != "twice"
        self.one_encode = one_encode
        self.model = None
        self._settings: dict | None = None
        self._silence = None

    def load(self) -> None:
        from faster_whisper import WhisperModel

        self.model = WhisperModel(self.spec.repo, device=self.device, compute_type=self.compute_type)

    # --- エンコーダを 1 回だけ通す呼び方 ---

    def _options(self, tokenizer, prompt: str | None):
        """デコーダの設定。`transcribe()` の引数の既定値に、`_run()` と同じ指定を重ねたもの。"""
        from faster_whisper.transcribe import TranscriptionOptions, get_suppressed_tokens

        if self._settings is None:
            params = inspect.signature(type(self.model).transcribe).parameters
            settings = {name: p.default for name, p in params.items() if p.default is not inspect.Parameter.empty}
            settings.update(beam_size=self.beam_size, condition_on_previous_text=False)
            self._settings = settings
        s = dict(self._settings, initial_prompt=prompt)
        temperature = s["temperature"]
        s["temperatures"] = list(temperature) if isinstance(temperature, (list, tuple)) else [temperature]
        if s["suppress_tokens"]:
            s["suppress_tokens"] = get_suppressed_tokens(tokenizer, s["suppress_tokens"])
        return TranscriptionOptions(**{name: s[name] for name in TranscriptionOptions.__dataclass_fields__})

    def _decode(self, features, encoded, lang: str, prompt: str | None) -> str:
        from faster_whisper.tokenizer import Tokenizer

        m = self.model
        tokenizer = Tokenizer(m.hf_tokenizer, m.model.is_multilingual, task="transcribe", language=lang)
        segments = m.generate_segments(features, tokenizer, self._options(tokenizer, prompt), False, encoded)
        return "".join(s.text for s in segments).strip()

    def _transcribe_once(self, audio: np.ndarray, lang: str | None) -> dict:
        from faster_whisper.audio import pad_or_trim

        m = self.model
        features = m.feature_extractor(audio)
        # generate_segments が最初の窓(30 秒)として切り出すのと同じもの(最後の 1 コマは使わない)。
        # 30 秒より長い音の 2 つ目からの窓は、generate_segments が自分でエンコーダを通す。
        frames = max(0, min(m.feature_extractor.nb_max_frames, features.shape[-1] - 1))
        encoded = m.encode(pad_or_trim(features[:, :frames]))
        lang_prob = 1.0
        if not m.model.is_multilingual:
            lang = "en"
        elif lang is None:
            # 結果は [[("<|ja|>", 確率), ...]]。確率の高い順。
            token, lang_prob = m.model.detect_language(encoded)[0][0]
            lang = token[2:-2]
        prompt = self.prompts.get(lang) if self.punctuation_prompt else None
        text = self._decode(features, encoded, lang, prompt)
        if prompt:
            text = settle(text, prompt, len(audio) / RATE, lambda: self._decode(features, encoded, lang, None), self.old_prompt)
        return {"text": text, "lang": lang, "lang_prob": round(float(lang_prob), 3)}

    # --- いままでの呼び方(エンコーダを 2 回通す) ---

    def _run(self, audio: np.ndarray, lang: str | None, prompt: str | None):
        segments, info = self.model.transcribe(
            audio,
            language=lang,
            beam_size=self.beam_size,
            # 前の区切りの文字を手がかりにしない。繰り返しに陥りにくくするため。
            condition_on_previous_text=False,
            # 区切りは外で済ませてあるので、中の区切りは使わない。
            vad_filter=False,
            initial_prompt=prompt,
        )
        return "".join(s.text for s in segments).strip(), info

    def _transcribe_twice(self, audio: np.ndarray, lang: str | None) -> dict:
        lang_prob = None
        if lang is None and self.punctuation_prompt:
            # 手がかりは言語ごとなので、先に言語を見分ける(モデルの中で見分けるのと同じやり方)。
            lang, lang_prob, _ = self.model.detect_language(audio)
        prompt = self.prompts.get(lang) if self.punctuation_prompt else None
        text, info = self._run(audio, lang, prompt)
        if prompt:
            text = settle(text, prompt, len(audio) / RATE, lambda: self._run(audio, lang, None)[0], self.old_prompt)
        if lang_prob is None:
            lang_prob = info.language_probability
        return {"text": text, "lang": info.language, "lang_prob": round(float(lang_prob), 3)}

    def transcribe(self, audio: np.ndarray, lang: str | None) -> dict:
        if self.one_encode:
            try:
                return self._transcribe_once(audio, lang)
            except _SHAPE_ERRORS as e:
                self.one_encode = False
                print(
                    f"localai.asr: エンコーダを 1 回で済ませる呼び方ができない({type(e).__name__}: {e})。いままでの呼び方に戻る",
                    file=sys.stderr,
                    flush=True,
                )
        return self._transcribe_twice(audio, lang)

    def wake(self) -> None:
        """無音を 1 回エンコーダに通す(titan で 80 ミリ秒ほど)。

        titan の GPU は、2 秒ほど使われないと省電力の状態に落ち、次の最初の計算が 0.2〜0.4 秒よけいにかかる。
        これを 1 秒ごとに呼んでいれば、落ちない(約 100 W)。これより小さい計算(言語を見分ける 1 歩など)では
        落ちる(2026-11-26、titan で。`spark-ai-lab/docs/plans/voice-wake-results.md`)。
        """
        import ctranslate2

        if self._silence is None:
            self._silence = ctranslate2.StorageView.from_array(np.zeros((1, self.model.model.n_mels, self.model.feature_extractor.nb_max_frames), dtype=np.float32))
        self.model.model.encode(self._silence, to_cpu=True)  # CPU に写すところまで待つ(GPU の計算が済んだことになる)

    def describe(self) -> dict:
        import ctranslate2
        import faster_whisper

        return {
            "runtime": f"faster-whisper {faster_whisper.__version__} / ctranslate2 {ctranslate2.__version__}",
            "compute_type": self.compute_type,
            "beam_size": self.beam_size,
            "punctuation_prompt": sorted(self.prompts) if self.punctuation_prompt else [],
            "punctuation": "off" if not self.punctuation_prompt else "old" if self.old_prompt else "open",
            "encode": "once" if self.one_encode else "twice",
        }


def make(name: str, **options) -> Adapter:
    return FasterWhisperAdapter(SPECS[name], **options)

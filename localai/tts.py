"""読み上げ(Qwen3-TTS の Base 版で、手本の声をまねる)の呼び方と、worker のやり取り。

2026-11-23 に、2 つ目の使い手(`spark-ai-lab/apps/pm-voice/server/`)が出たので、`spark-ai-lab/apps/pc-audio-log/worker/tts.py` から移した。
使う側は、声の一覧(`voices.json` の中身)と、手本の音のフォルダを渡して `serve()` を呼ぶ。

やり取り(標準入力から 1 行ずつ JSON で頼みを受け、標準出力に 1 行ずつ JSON で返す)。

受ける行: `{"id": 番号, "text": 文字, "lang": "ja" | "en" | ほか | null, "voice": 声の名前(省くと既定), "trim_head": 真偽(省くと偽), "parts": 真偽(省くと偽)}`

- `parts` が真なら、文字を文の切れ目で分け(`speechparts.py`)、区切りごとに `audio` の行を、できた順に返す(2026-11-25)。
  行に `part`(1 から)、`parts`(全部の数)、`last`(最後の区切りか)が付く。使う側は、届いた順に鳴らせばよい。
  1 つ目は短く、次からは前を鳴らすあいだに作れる長さになるので、長い文でも最初の音が早い。
  `trim_head` は、1 つ目の区切りだけに効く(2 つ目からの頭の無音は、文と文のあいだの間になる)。
  途中で作れなかったら、`error` の行を返して、その頼みは終わり。

- `trim_head` が真なら、音の頭の無音(声が始まる前の 0.5 秒ほど)を切って返す。返す行に、切った秒 `trimmed_seconds` が付く。
  続けて鳴らす区切りの 1 つ目(頭の無音が、ただの待ちになるところ)に使う。2 つ目からは、この無音が文と文のあいだの間になるので、切らない。

- `stream` が真なら、音を、作りながら細かく分けて返す(2026-11-27。通訳の読み上げの、最初の音を早くするため。
  spark-ai-lab/docs/plans/translate-speedup.md)。`audio` の行が、0.6 秒ほどの音ごとに、できた順に返る(`chunk` は 1 からの通し番号。
  `last` はいつも偽)。使う側は、届いた音を、前の音の終わりにぴったり続けて鳴らす(つなぎ目は、そのままつながる)。
  全部返したら、`{"type": "end", "id": 番号, "chunks": 数, "audio_seconds": ..., "synth_seconds": ..., "first_seconds": ...}` を返す。
  `parts` と合わせると、区切りごとに順に作る(行に `part`、`parts` が付く)。`trim_head` は、1 つ目の区切りの頭の無音を、
  声の始まりが届くまで待ってから切る。速い輪で作れないとき(公式の輪、長い文)は、その区切りをまるごと 1 つの音で返す。
  作りながら返す形では、上限まで作り続けても、作り直さない(もう返してしまっているので)。

受ける行(もう 1 つ): `{"type": "wake", "id": 番号}`。GPU を省電力の状態に落とさないための計算を 1 回して、
`{"type": "awake", "id": 番号}` を返す(2026-11-26)。音は作らない。使う側が、使いそうなあいだ、1 秒ごとに頼む。
titan の GPU は、2 秒ほど使われないと省電力の状態に落ち、次の最初の計算が 0.2〜0.4 秒よけいにかかる(spark-ai-lab/docs/plans/voice-wake-results.md)。

出す行(どれも 1 行の JSON)。

- `{"type": "ready", "model": ..., "voices": [...], "machine": ..., "load_seconds": ...}`: モデルを読み終えた。
- `{"type": "audio", "id": 番号, "voice": 声, "rate": 24000, "audio_seconds": ..., "synth_seconds": ..., "wav": WAV を base64}`
- `{"type": "error", "id": 番号, "message": ...}`: その頼みは読めなかった(worker は続ける)。

- モデルは Qwen3-TTS の Base 版(`Qwen/Qwen3-TTS-12Hz-1.7B-Base`、Apache-2.0)。声は、手本の音をまねる。
- 作る輪は、`faster-qwen3-tts`(MIT。同じ重みのまま、作る輪を CUDA Graphs で書き直したもの)を使う。2026-11-25、titan で
  作る秒 ÷ 音の秒が 1.4 → 0.35。くじ引きの確からしさは公式の輪と同じ(spark-ai-lab/docs/plans/tts-speedup-results.md)。
  - 環境変数 `LOCAL_AI_TTS_ENGINE=official` で、公式の輪(qwen-tts の `generate_voice_clone`)に戻せる。
    `faster-qwen3-tts` が入っていない環境でも、公式の輪で動く。
  - 手本の終わりに無音を足す既定(`append_silence`)は切る(足すと、声が手本から離れた)。
  - 長い文(コマの上限が `FAST_MAX_FRAMES` を超えるもの)は、公式の輪で作る(速い輪は、キャッシュの大きさを超えると途中で止まる)。
- 同じ文字と声なら同じ音になるように、頼みごとに乱数の種を決める。
- 終わりの合図を出さずに作り続けることがあるので、文字の長さから音の長さの上限を決める(`max_seconds`)。
- 文字も音も、このマシンには残さない。ポートも開けない。標準入力が閉じたら終わる。

要るもの: numpy、torch、qwen-tts、faster-qwen3-tts(無ければ公式の輪)、GPU。
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import socket
import sys
import time
import wave
from pathlib import Path

import numpy as np

from . import speechparts

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
LANG = {"ja": "Japanese", "en": "English", "zh": "Chinese", "ko": "Korean", "de": "German", "fr": "French", "ru": "Russian", "pt": "Portuguese", "es": "Spanish", "it": "Italian"}
MAX_CHARS = 2000
#: 音のコマの数(1 秒あたり)。Qwen3-TTS の 12Hz の版は 1 秒 12.5 コマ。
FRAMES_PER_SEC = 12.5
#: 速い輪(faster-qwen3-tts)で作るコマの上限。速い輪のキャッシュは 2048 コマぶん(手本と文字の分を含む)で、
#: 超えると何も言わずに途中で止まる。これより長くなりうる文(日本語で 390 字くらいから)は、公式の輪で作る。
FAST_MAX_FRAMES = 1500


def max_seconds(text: str, lang: str | None) -> float:
    """作ってよい音の長さの上限(秒)。終わりの合図を出さずに作り続けることがあるので、文字の長さから決める。

    2026-11-23、titan で、11 文字の日本語のセリフを種 3 で読ませたら、10 分以上止まらなかった(上限の 8192 コマまで作り続けた)。
    日本語は 3.3 字/秒、英語は 8.3 字/秒より遅いものまで許す(titan で測った Qwen3-TTS は、日本語 4.8 字/秒、英語 2.6 語/秒 ≒ 14 字/秒)。
    """
    per_char = 0.3 if lang in (None, "ja", "zh", "ko") else 0.12
    return 4.0 + per_char * len(text)


_CJK = "　-ヿ㐀-䶿一-鿿＀-￯"
_GAP = re.compile(f"(?<=[{_CJK}])\\s+(?=[{_CJK}])")


def normalize_text(text: str, lang: str | None) -> str:
    """読ませる前に、文字を整える。

    日本語(と中国語、韓国語)の文で、半角の「?」「!」を全角にし、日本語の文字のあいだの空白を取る。
    2026-11-23、titan で「…んですか? 昨日は…」を読ませると、「? 」のあとで英語に切り替わったように「昨日」を
    「ウェブ」と読んだ(手本をまねる Base 版で、どの回も)。空白を取るか全角にすると、正しく読んだ。
    """
    text = text.strip()
    if lang in (None, "ja", "zh", "ko"):
        text = text.replace("?", "？").replace("!", "！")
        text = _GAP.sub("", text)
    return text


#: 頭の無音を切るときの決まり。声の始まり = 20 ミリ秒の窓の大きさ(RMS)が TRIM_LEVEL を超える最初のところ。
#: そこから TRIM_BACK 秒さかのぼって切り、はじめの TRIM_FADE 秒をなめらかに立ち上げる。TRIM_MAX 秒より長くは切らない
#: (声の始まりがそれより遅い音は、何かおかしいので、そのまま返す)。
TRIM_LEVEL = 0.005
TRIM_BACK = 0.03
TRIM_FADE = 0.015
TRIM_MAX = 1.5


def voice_start(audio: np.ndarray, rate: int) -> int | None:
    """声の始まりの少し前(切ってよい長さ。サンプルの数)。声がまだ無ければ None。"""
    window = int(0.02 * rate)
    if len(audio) <= window:
        return None
    rms = np.sqrt(np.convolve(audio.astype(np.float64) ** 2, np.ones(window) / window, "valid"))
    over = np.nonzero(rms > TRIM_LEVEL)[0]
    if not len(over):
        return None
    # over[0] は、窓の右の端が声に届いたところ。声の始まりは、その窓の終わりのあたり。
    return max(0, int(over[0]) + window - int(TRIM_BACK * rate))


def cut_head(audio: np.ndarray, start: int, rate: int) -> np.ndarray:
    """頭の `start` サンプルを切り、はじめをなめらかに立ち上げる。"""
    out = audio[start:].copy()
    n = min(int(TRIM_FADE * rate), len(out))
    out[:n] *= (0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, n))).astype(out.dtype)
    return out


def trim_head(audio: np.ndarray, rate: int) -> tuple[np.ndarray, float]:
    """音の頭の無音を切る。返すのは、音と、切った秒。

    Qwen3-TTS の Base 版(手本をまねる)は、どの音も頭に 0.5 秒ほどの、ほぼ完全な無音を付ける(titan で測った、2026-11-25。
    短い文は 0.2 秒)。
    """
    start = voice_start(audio, rate)
    if not start or start / rate > TRIM_MAX:
        return audio, 0.0
    return cut_head(audio, start, rate), start / rate


#: 作りながら返すときの、1 度に返すコマの数(8 コマ = 音 0.64 秒)。頼みの `stream_frames` で変えられる。
#: 2026-11-27 に titan で 4 と 8 を比べると、最初の音までの秒は変わらず(中央 0.45 と 0.50 秒)、8 のほうが、作る秒 ÷ 音の秒が小さい
#: (0.47 と 0.52。spark-ai-lab/docs/plans/translate-speedup-results.md)。
STREAM_FRAMES = 8
#: 作りながら返すとき、頭の無音を切ったあとの 1 つ目の音は、この秒より長くなるまで待ってから返す
#: (声の始まりが、細かい音の終わりぎわに来ると、1 つ目がとても短くなり、次が届く前に鳴り終わって、途切れるので)。
STREAM_FIRST_MIN = 0.25


class HeadTrimmer:
    """作りながら返す音の、頭の無音を切る。細かい音を順に `feed` に渡すと、返してよい音(無ければ None)が返る。

    声の始まりが届くまで、ためる。届いたら、その前を切って、`STREAM_FIRST_MIN` 秒たまったところで返す。
    `TRIM_MAX` 秒たまっても声が無ければ、切らずに、そのまま返す。そのあとは、素通し。
    """

    def __init__(self, rate: int, on: bool = True):
        self.rate = rate
        self.held: list[np.ndarray] | None = [] if on else None
        self.trimmed_seconds = 0.0

    def feed(self, audio: np.ndarray) -> np.ndarray | None:
        if self.held is None:
            return audio
        self.held.append(audio)
        joined = np.concatenate(self.held)
        start = voice_start(joined, self.rate)
        if start is None:
            if len(joined) / self.rate <= TRIM_MAX:
                return None
            self.held = None  # 声が見つからない。何かおかしいので、そのまま返す。
            return joined
        if (len(joined) - start) / self.rate < STREAM_FIRST_MIN:
            return None
        self.held = None
        if start == 0 or start / self.rate > TRIM_MAX:
            return joined
        self.trimmed_seconds = start / self.rate
        return cut_head(joined, start, self.rate)

    def flush(self) -> np.ndarray | None:
        """作り終わった。ためたままの音があれば、返す(声の始まりより前は、切る)。"""
        if not self.held:
            self.held = None
            return None
        joined = np.concatenate(self.held)
        self.held = None
        start = voice_start(joined, self.rate)
        if not start or start / self.rate > TRIM_MAX:
            return joined
        self.trimmed_seconds = start / self.rate
        return cut_head(joined, start, self.rate)


def to_wav(audio: np.ndarray, rate: int) -> bytes:
    pcm = (np.clip(np.asarray(audio, dtype=np.float32).reshape(-1), -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm.tobytes())
    return buf.getvalue()


def log(text: str) -> None:
    sys.stderr.write(f"tts: {text}\n")
    sys.stderr.flush()


class Speaker:
    def __init__(self, voices: dict, voice_dir: Path, default_voice: str):
        import torch
        from qwen_tts import Qwen3TTSModel

        self.torch = torch
        self.voices = voices
        self.voice_dir = Path(voice_dir)
        self.default_voice = default_voice
        self.fast = None
        want = os.environ.get("LOCAL_AI_TTS_ENGINE", "faster").strip().lower()
        if want not in ("faster", "official"):
            raise ValueError(f"LOCAL_AI_TTS_ENGINE は faster か official: {want}")
        if want == "faster":
            try:
                from faster_qwen3_tts import FasterQwen3TTS
            except ImportError:
                log("faster-qwen3-tts が入っていないので、公式の輪で作る(遅い)")
            else:
                self.fast = FasterQwen3TTS.from_pretrained(MODEL, device="cuda", dtype=torch.bfloat16)
        #: 公式の部品。速い輪のときも、同じ重みを指す(長い文と、手本の読み込みに使う)。
        self.model = self.fast.model if self.fast is not None else Qwen3TTSModel.from_pretrained(MODEL, device_map="cuda:0", dtype=torch.bfloat16)
        self.engine = "faster" if self.fast is not None else "official"
        self.prompts: dict[tuple[str, str], object] = {}
        self._wake = None

    def prompt(self, voice: str, ref: str):
        key = (voice, ref)
        if key not in self.prompts:
            r = self.voices[voice]["refs"][ref]
            path = self.voice_dir / r["audio"]
            if not path.exists():
                raise FileNotFoundError(f"手本の音が無い: {path}(setup の手順で置く)")
            self.prompts[key] = self.model.create_voice_clone_prompt(ref_audio=str(path), ref_text=r["text"])
        return self.prompts[key]

    def _generate(self, text: str, language: str, voice: str, ref: str, frames: int) -> tuple[np.ndarray, int, str]:
        """1 回作る。返すのは、音、標本化の周波数、使った輪。"""
        if self.fast is not None and frames <= FAST_MAX_FRAMES:
            # 手本は、速い輪が中で覚える(同じ音と文字なら読み直さない)。無音は足さない。
            r = self.voices[voice]["refs"][ref]
            path = self.voice_dir / r["audio"]
            if not path.exists():
                raise FileNotFoundError(f"手本の音が無い: {path}(setup の手順で置く)")
            wavs, rate = self.fast.generate_voice_clone(
                text=text, language=language, ref_audio=str(path), ref_text=r["text"], max_new_tokens=frames, append_silence=False,
            )
            return np.asarray(wavs[0], dtype=np.float32).reshape(-1), int(rate), "faster"
        wavs, rate = self.model.generate_voice_clone(text=text, language=language, voice_clone_prompt=self.prompt(voice, ref), max_new_tokens=frames)
        return np.asarray(wavs[0], dtype=np.float32).reshape(-1), int(rate), "official"

    def speak(self, text: str, lang: str | None, voice: str) -> tuple[np.ndarray, int, dict]:
        """読む。上限の長さまで作り続けたら(終わらなかった)、種を変えて 1 回だけ作り直す。"""
        v = self.voices[voice]
        ref = lang if lang in v["refs"] else v["fallback_ref"]
        limit = max_seconds(text, lang)
        seed = int(v.get("seed", 1))
        for attempt in range(2):
            self.torch.manual_seed(seed + attempt * 100)
            audio, rate, engine = self._generate(text, LANG.get(lang or "", "Auto"), voice, ref, int(limit * FRAMES_PER_SEC))
            capped = len(audio) / rate >= limit - 0.5
            if not capped:
                break
            log(f"上限の {limit:.0f} 秒まで作り続けた(種 {seed + attempt * 100})。" + ("種を変えて作り直す" if attempt == 0 else "そのまま返す"))
        return audio, int(rate), {"capped": capped, "attempts": attempt + 1, "limit_seconds": round(limit, 1), "engine": engine}

    def can_stream(self, text: str, lang: str | None) -> bool:
        """作りながら返せるか(速い輪があり、速い輪で作れる長さ)。"""
        return self.fast is not None and int(max_seconds(text, lang) * FRAMES_PER_SEC) <= FAST_MAX_FRAMES

    def stream(self, text: str, lang: str | None, voice: str, frames_per_chunk: int = STREAM_FRAMES):
        """作りながら、細かい音を順に返す(音、標本化の周波数)。`can_stream` が真のときだけ呼ぶ。"""
        v = self.voices[voice]
        ref = lang if lang in v["refs"] else v["fallback_ref"]
        r = v["refs"][ref]
        path = self.voice_dir / r["audio"]
        if not path.exists():
            raise FileNotFoundError(f"手本の音が無い: {path}(setup の手順で置く)")
        limit = max_seconds(text, lang)
        self.torch.manual_seed(int(v.get("seed", 1)))
        total = 0
        rate = 24000
        for piece, rate, _timing in self.fast.generate_voice_clone_streaming(
            text=text, language=LANG.get(lang or "", "Auto"), ref_audio=str(path), ref_text=r["text"],
            max_new_tokens=int(limit * FRAMES_PER_SEC), chunk_size=frames_per_chunk, append_silence=False,
        ):
            piece = np.asarray(piece, dtype=np.float32).reshape(-1)
            total += len(piece)
            if len(piece):
                yield piece, int(rate)
        if total / rate >= limit - 0.5:
            log(f"上限の {limit:.0f} 秒まで作り続けた(作りながら返す形なので、作り直さない)")

    def wake(self) -> None:
        """GPU を省電力の状態に落とさないための計算を 1 回する(行列の掛け算。音は作らない)。"""
        t = self.torch
        if self._wake is None:
            self._wake = t.ones(WAKE_SIZE, WAKE_SIZE, device="cuda", dtype=t.float16)  # 乱数は使わない(音の種に触らないため)
        x = self._wake
        for _ in range(WAKE_TIMES):
            x = (x @ self._wake).clamp(-1, 1)
        x.sum().item()  # 結果を取り出すところまで待つ(GPU の計算が済んだことになる)


#: 「起こしておく」計算の大きさ。4096 x 4096 の掛け算を 80 回(titan で 155 ミリ秒ほど)。1 秒ごとに頼む前提。
#: 2026-11-26 に titan で、1 秒ごとに 10 秒続けたあとの読み上げ(続けて頼むと 0.52 秒、あいだが空くと 0.71 秒の文)で決めた:
#: 20 回では 0.71 秒(効かない)、40 回では 0.54〜0.62 秒、80 回で 0.52〜0.54 秒。起こしているあいだ、GPU は約 125 W。
#: 環境変数 `LOCAL_AI_TTS_WAKE_TIMES` で変えられる(spark-ai-lab/docs/plans/voice-wake-results.md)。
WAKE_SIZE = 4096
WAKE_TIMES = int(os.environ.get("LOCAL_AI_TTS_WAKE_TIMES", "80"))


def serve(voices: dict, voice_dir: Path, default_voice: str) -> None:
    """worker として動く。標準入力の頼みを読み、標準出力に返す。標準入力が閉じたら戻る。"""
    if default_voice not in voices:
        sys.exit(f"声が無い: {default_voice}")
    # やり取りの行を書く先。qwen_tts などが標準出力に知らせを書くので、標準出力はここだけで使い、
    # ほかの書き込み(print など)は標準エラーへ回す。
    protocol = sys.stdout
    sys.stdout = sys.stderr

    def emit(**fields) -> None:
        protocol.write(json.dumps(fields, ensure_ascii=False) + "\n")
        protocol.flush()

    start = time.perf_counter()
    speaker = Speaker(voices, voice_dir, default_voice)
    if speaker.fast is None:
        for lang in voices[default_voice]["refs"]:
            speaker.prompt(default_voice, lang)  # 手本を先に読んでおく(最初の頼みを待たせないため)
    speaker.speak("準備。", "ja", default_voice)  # 最初の 1 回は遅いので、先に済ませる(速い輪は、ここで手本を読み、作る手順を録る)
    emit(type="ready", model=MODEL, engine=speaker.engine, voices=sorted(voices), voice=default_voice, machine=socket.gethostname(), load_seconds=round(time.perf_counter() - start, 2))
    log(f"用意ができた({time.perf_counter() - start:.1f} 秒、作る輪は {speaker.engine})")

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        rid = None
        try:
            req = json.loads(line)
            rid = req.get("id")
            if req.get("type") == "wake":
                speaker.wake()
                emit(type="awake", id=rid)
                continue
            text = normalize_text(str(req.get("text") or ""), req.get("lang"))
            voice = req.get("voice") or default_voice
            if not text:
                raise ValueError("文字が空")
            if len(text) > MAX_CHARS:
                raise ValueError(f"文字が長すぎる({len(text)} 文字。{MAX_CHARS} 文字まで)")
            if voice not in voices:
                raise ValueError(f"声が無い: {voice}")
            lang = req.get("lang")
            # 分けて順に返す頼みなら、区切りの並び。そうでなければ、まるごと 1 つ。
            pieces = [(p["text"], lang or p["lang"]) for p in speechparts.split(text.splitlines(), lang=lang, close=False)] if req.get("parts") else [(text, lang)]
            if not pieces:
                raise ValueError("文字が空")
            if req.get("stream"):
                serve_stream(speaker, emit, req, rid, voice, pieces)
                continue
            for n, (piece, piece_lang) in enumerate(pieces, 1):
                t0 = time.perf_counter()
                audio, rate, info = speaker.speak(piece, piece_lang, voice)
                if req.get("trim_head") and n == 1:
                    audio, cut = trim_head(audio, rate)
                    info["trimmed_seconds"] = round(cut, 3)
                elapsed = time.perf_counter() - t0
                if req.get("parts"):
                    info.update(part=n, parts=len(pieces), last=n == len(pieces), chars=len(piece))
                emit(type="audio", id=rid, voice=voice, rate=rate, audio_seconds=round(len(audio) / rate, 3), synth_seconds=round(elapsed, 3), **info,
                     wav=base64.b64encode(to_wav(audio, rate)).decode("ascii"))
        except Exception as e:  # noqa: BLE001  1 つの頼みが失敗しても、続ける
            log(f"読めなかった: {type(e).__name__}: {e}")
            emit(type="error", id=rid, message=f"{type(e).__name__}: {e}")


def serve_stream(speaker: Speaker, emit, req: dict, rid, voice: str, pieces: list) -> None:
    """`stream` の頼み。区切りごとに、作りながら、細かい音を `audio` の行で返す。終わりに `end` の行を返す。"""
    began = time.perf_counter()
    frames = max(2, min(24, int(req.get("stream_frames") or STREAM_FRAMES)))
    chunks, seconds, first, trimmed = 0, 0.0, None, 0.0

    def send(audio: np.ndarray, rate: int, part: int) -> None:
        nonlocal chunks, seconds, first
        chunks += 1
        seconds += len(audio) / rate
        since = time.perf_counter() - began
        if first is None:
            first = since
        emit(type="audio", id=rid, voice=voice, rate=rate, part=part, parts=len(pieces), chunk=chunks, last=False,
             audio_seconds=round(len(audio) / rate, 3), since_seconds=round(since, 3), wav=base64.b64encode(to_wav(audio, rate)).decode("ascii"))

    for n, (piece, piece_lang) in enumerate(pieces, 1):
        trim = bool(req.get("trim_head")) and n == 1
        if not speaker.can_stream(piece, piece_lang):
            audio, rate, _info = speaker.speak(piece, piece_lang, voice)
            if trim:
                audio, trimmed = trim_head(audio, rate)
            send(audio, rate, n)
            continue
        trimmer = None
        for audio, rate in speaker.stream(piece, piece_lang, voice, frames):
            if trimmer is None:
                trimmer = HeadTrimmer(rate, on=trim)
            out = trimmer.feed(audio)
            if out is not None and len(out):
                send(out, rate, n)
        if trimmer is not None:
            out = trimmer.flush()
            if out is not None and len(out):
                send(out, trimmer.rate, n)
            trimmed = trimmed or trimmer.trimmed_seconds
    if not chunks:
        raise ValueError("音が 1 つもできなかった")
    emit(type="end", id=rid, chunks=chunks, parts=len(pieces), audio_seconds=round(seconds, 3), synth_seconds=round(time.perf_counter() - began, 3),
         first_seconds=round(first or 0.0, 3), trimmed_seconds=round(trimmed, 3), stream_frames=frames)

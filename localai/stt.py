"""録った声を文字にする worker の中身。GPU のあるマシン(titan)で動かす。

2026-11-27 に、2 つ目の使い手(`spark-ai-lab/apps/voice-chat/server/`)が出たので、`spark-ai-lab/apps/pm-voice/server/stt.py` から移した。
使う側は、Python の環境を整える入口(`stt-run.sh`)と、`serve()` を呼ぶだけの `stt.py` を持つ。サーバの側の相手は `worker.py`。

標準入力から 1 行ずつ JSON で頼みを受け、文字を、標準出力に 1 行ずつ JSON で返す。

受ける行: `{"id": 番号, "audio": 音のファイルの中身を base64, "lang": "auto" | "ja" | "en" | ...}`
  音の形は、PyAV(faster-whisper に入っている)で開けるもの(WAV、m4a など)。
受ける行(もう 1 つ): `{"type": "wake", "id": 番号}`。GPU を省電力の状態に落とさないための計算を 1 回して、
  `{"type": "awake", "id": 番号}` を返す。音も文字も作らない。サーバが、使いそうなあいだ、1 秒ごとに頼む。

出す行(どれも 1 行の JSON)。

- `{"type": "ready", "model": ..., "machine": ..., "load_seconds": ...}`: モデルを読み終えた。
- `{"type": "text", "id": 番号, "text": 文字, "lang": 見分けた言語, "audio_seconds": ..., "model_seconds": ..., "segments": 区切りの数}`
- `{"type": "error", "id": 番号, "message": ...}`: その頼みは文字にできなかった(worker は続ける)。

- 声の区切り(Silero VAD v6)で声のあるところを取り出し、つないで(28 秒まで)、Whisper large-v3-turbo に 1 回で渡す。
  間のある声は 2〜3 個の区切りに分かれる。区切りごとに渡すと、その数だけ時間がかかる(titan で 420〜760 ミリ秒。
  つなぐと 160〜260 ミリ秒。2026-11-25、`spark-ai-lab/docs/plans/stt-speedup-results.md`)。28 秒を超える分は、次のまとまりにして渡す。
  Whisper の呼び方は pc-audio-log の worker と同じ(`asr.py`)。
- 音も文字も、このマシンには残さない。ポートも開けない。標準入力が閉じたら終わる。
"""

from __future__ import annotations

import base64
import io
import json
import socket
import sys
import time
from collections import Counter

import numpy as np

from . import RATE
from . import asr as models
from .vad import segment_audio

#: 1 回に受ける音の長さの上限(秒)。押して話す形なので、長くても数分のはず。
MAX_SECONDS = 600

#: 声の区切りをつないで、1 回で Whisper に渡す長さの上限(秒)。Whisper の窓は 30 秒。
PACK_SECONDS = 28.0

#: やり取りの行を書く先。`serve` が、標準出力をここに取っておき、標準出力は標準エラーに付け替える(ライブラリの知らせと分けるため)。
PROTOCOL = sys.stdout


def emit(**fields) -> None:
    PROTOCOL.write(json.dumps(fields, ensure_ascii=False) + "\n")
    PROTOCOL.flush()


def log(text: str) -> None:
    sys.stderr.write(f"stt: {text}\n")
    sys.stderr.flush()


def decode(data: bytes) -> np.ndarray:
    """音のファイルの中身を、16 kHz・モノラルの float32 にする。

    PyAV を直接使う。faster-whisper 1.2.1 の `decode_audio` は、入れた PyAV 19 では動かない
    (`av.open` に、もう無い引数 `metadata_errors` を渡す。2026-11-23、titan で)。
    """
    import av

    chunks = []
    with av.open(io.BytesIO(data), mode="r") as container:
        if not container.streams.audio:
            raise ValueError("音の流れが無い")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        for frame in container.decode(container.streams.audio[0]):
            chunks.extend(f.to_ndarray() for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray() for f in resampler.resample(None))
    if not chunks:
        raise ValueError("音が空")
    return np.concatenate(chunks, axis=1).reshape(-1).astype(np.float32) / 32768.0


def pack(pieces: list[np.ndarray], limit: int) -> list[np.ndarray]:
    """続いている区切りの音を、合わせて limit サンプルまでつなぐ。順番は変えない。

    1 つで limit を超える区切りは、そのまま 1 つのまとまりにする。
    """
    groups: list[list[np.ndarray]] = []
    size = 0
    for piece in pieces:
        if groups and size + len(piece) <= limit:
            groups[-1].append(piece)
            size += len(piece)
        else:
            groups.append([piece])
            size = len(piece)
    return [g[0] if len(g) == 1 else np.concatenate(g) for g in groups]


def join(texts: list[str], lang: str | None) -> str:
    """区切りごとの文字をつなぐ。日本語はそのまま、ほかは空白でつなぐ。"""
    texts = [t.strip() for t in texts if t.strip()]
    return ("" if lang in ("ja", "zh") else " ").join(texts)


def serve(model: str = "whisper-large-v3-turbo") -> None:
    """モデルを読み、標準入力が閉じるまで、頼みを受ける。"""
    global PROTOCOL
    if sys.stdout is not sys.stderr:
        PROTOCOL = sys.stdout
        sys.stdout = sys.stderr

    started = time.perf_counter()
    adapter = models.make(model)
    adapter.load()
    # 最初の 1 回は遅いので、先に済ませる(1 秒の無音)。
    adapter.transcribe(np.zeros(RATE, dtype=np.float32), "ja")
    emit(type="ready", model=model, machine=socket.gethostname(), load_seconds=round(time.perf_counter() - started, 2), **adapter.describe())
    log(f"{model} を読んだ({time.perf_counter() - started:.1f} 秒)")

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        rid = None
        try:
            req = json.loads(line)
            rid = req.get("id")
            if req.get("type") == "wake":
                adapter.wake()
                emit(type="awake", id=rid)
                continue
            lang = req.get("lang") or "auto"
            lang = None if lang == "auto" else lang
            audio = decode(base64.b64decode(req.get("audio") or ""))
            seconds = len(audio) / RATE
            if seconds > MAX_SECONDS:
                raise ValueError(f"音が長すぎる({seconds:.0f} 秒。{MAX_SECONDS} 秒まで)")
            t0 = time.perf_counter()
            segments = segment_audio(audio)
            results = [adapter.transcribe(a, lang) for a in pack([s.audio for s in segments], int(PACK_SECONDS * RATE))]
            langs = Counter(r.get("lang") for r in results if r.get("text", "").strip())
            found = lang or (langs.most_common(1)[0][0] if langs else None)
            emit(type="text", id=rid, text=join([r.get("text", "") for r in results], found), lang=found,
                 audio_seconds=round(seconds, 3), model_seconds=round(time.perf_counter() - t0, 3), segments=len(segments))
        except Exception as e:  # noqa: BLE001  1 つの頼みが失敗しても、続ける
            log(f"文字にできなかった: {type(e).__name__}: {e}")
            emit(type="error", id=rid, message=f"{type(e).__name__}: {e}")


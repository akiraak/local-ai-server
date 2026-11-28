"""読み上げの部品のうち、モデルを使わないところ(頭の無音を切る)の試し。

    python3 -m pytest tests/test_tts.py     # numpy だけで動く
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from localai import tts  # noqa: E402

RATE = 24000


def tone(seconds: float) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return (0.2 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(RATE * seconds), dtype=np.float32)


def test_whole_trim_is_unchanged():
    audio = np.concatenate([silence(0.5), tone(1.0)])
    out, cut = tts.trim_head(audio, RATE)
    assert 0.44 < cut < 0.5 and len(out) == len(audio) - int(cut * RATE)
    assert tts.trim_head(tone(1.0), RATE)[1] == 0.0
    assert tts.trim_head(silence(1.0), RATE)[1] == 0.0


def test_stream_trim_waits_for_the_voice_and_gives_the_same_audio():
    audio = np.concatenate([silence(0.5), tone(1.5)])
    whole, cut = tts.trim_head(audio, RATE)
    trimmer = tts.HeadTrimmer(RATE)
    step = int(0.32 * RATE)
    out = [trimmer.feed(audio[at:at + step]) for at in range(0, len(audio), step)]
    assert out[0] is None, "無音だけの 1 つ目は、返さない"
    first = next(piece for piece in out if piece is not None)
    assert len(first) / RATE >= tts.STREAM_FIRST_MIN
    tail = trimmer.flush()
    joined = np.concatenate([piece for piece in out if piece is not None] + ([tail] if tail is not None else []))
    assert abs(trimmer.trimmed_seconds - cut) < 1e-6
    assert np.array_equal(joined, whole)


def test_stream_trim_gives_up_and_flushes():
    # 声が無いまま長く続いたら、切らずに返す。
    trimmer = tts.HeadTrimmer(RATE)
    got = [trimmer.feed(silence(0.4)) for _ in range(5)]
    assert got[:3] == [None, None, None] and len(got[3]) == int(0.4 * RATE) * 4 and len(got[4]) == int(0.4 * RATE)
    # 短い音は、作り終わったときに、まとめて返す。
    trimmer = tts.HeadTrimmer(RATE)
    assert trimmer.feed(np.concatenate([silence(0.3), tone(0.1)])) is None
    assert len(trimmer.flush()) > 0
    # 切らない頼みは、素通し。
    assert tts.HeadTrimmer(RATE, on=False).feed(silence(0.1)) is not None

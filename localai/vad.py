"""声のあるところを、流し込みながら切り出す。

声の有無の判定は Silero VAD v6(faster-whisper に同梱の ONNX)。CPU の 1 スレッドで動かす。
512 サンプル(32 ms)ずつ、状態を持ち越して渡す。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import RATE

FRAME = 512  # Silero VAD が 16 kHz で受け取る長さ
CONTEXT = 64  # 直前のフレームの終わりを、頭に付けて渡す


def bundled_model_path() -> Path:
    import faster_whisper

    return Path(faster_whisper.__file__).parent / "assets" / "silero_vad_v6.onnx"


class StreamingVad:
    """1 フレームずつ渡して、声の確率を返す。"""

    def __init__(self, model_path: Path | None = None):
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = 1
        options.log_severity_level = 4
        self.session = onnxruntime.InferenceSession(
            str(model_path or bundled_model_path()), providers=["CPUExecutionProvider"], sess_options=options
        )
        self.reset()

    def reset(self) -> None:
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.context = np.zeros(CONTEXT, dtype=np.float32)

    def process(self, frame: np.ndarray) -> float:
        """float32 の 512 サンプルを渡す。"""
        x = np.concatenate([self.context, frame])[None, :]
        out, self.h, self.c = self.session.run(None, {"input": x, "h": self.h, "c": self.c})
        self.context = frame[-CONTEXT:]
        return float(out.reshape(-1)[0])


@dataclass
class Segment:
    """声のひと区切り。start と end はサンプルの位置(流し始めからの通し)。"""

    start: int
    end: int
    audio: np.ndarray  # float32
    forced: bool = False  # 長すぎたので、話の途中で切った

    @property
    def start_s(self) -> float:
        return self.start / RATE

    @property
    def end_s(self) -> float:
        return self.end / RATE


@dataclass
class SegmenterOptions:
    threshold: float = 0.5  # これ以上で声の始まり
    neg_threshold: float = 0.35  # これ未満が続いたら声の終わり
    min_silence_ms: int = 600  # 声の終わりとみなす、声の無い長さ
    min_speech_ms: int = 250  # これより短い区切りは捨てる
    pad_ms: int = 200  # 区切りの前後に付ける長さ
    max_segment_s: float = 15.0  # これを超えたら、途中で切る
    soft_cut_ms: int = 150  # 途中で切るとき、これだけ声が途切れた場所を探す


class Segmenter:
    """音を好きな長さで流し込むと、声の区切りを返す。

    その場で文字にするときも、録った音をまとめて区切るときも、同じものを使う。
    """

    def __init__(self, options: SegmenterOptions | None = None, vad: StreamingVad | None = None):
        self.o = options or SegmenterOptions()
        self.vad = vad or StreamingVad()
        self.pending = np.zeros(0, dtype=np.float32)  # 512 に満たない端数
        self.position = 0  # 次に判定するフレームの頭の位置
        pad_frames = max(1, round(self.o.pad_ms * RATE / 1000 / FRAME))
        self.pre_roll: deque[np.ndarray] = deque(maxlen=pad_frames)
        self.pad_frames = pad_frames
        self.frames: list[np.ndarray] = []  # いまの区切りのフレーム
        self.seg_start = 0
        self.in_speech = False
        self.silence_frames = 0
        self.speech_frames = 0
        self.last_soft_cut = -1  # いまの区切りの中で、声が少し途切れた最後の場所(フレームの番号)
        self.quiet_run = 0
        self.probs: list[float] = []  # 判定したフレームごとの確率(調べるため)
        self.keep_probs = False

    def feed(self, samples: np.ndarray) -> list[Segment]:
        """float32(-1〜1)を渡す。できあがった区切りを返す。"""
        out: list[Segment] = []
        data = np.concatenate([self.pending, samples.astype(np.float32, copy=False)])
        count = len(data) // FRAME
        for i in range(count):
            segment = self._frame(data[i * FRAME : (i + 1) * FRAME])
            if segment is not None:
                out.append(segment)
        self.pending = data[count * FRAME :]
        return out

    def flush(self) -> list[Segment]:
        """流し終わり。話している途中なら、そこまでを区切りにして返す。"""
        out = []
        if self.in_speech:
            segment = self._close(len(self.frames), forced=False)
            if segment is not None:
                out.append(segment)
        self.vad.reset()
        self.pre_roll.clear()
        self.pending = np.zeros(0, dtype=np.float32)
        return out

    def _frame(self, frame: np.ndarray) -> Segment | None:
        o = self.o
        prob = self.vad.process(frame)
        if self.keep_probs:
            self.probs.append(prob)
        start_of_frame = self.position
        self.position += FRAME
        frame_ms = FRAME * 1000 / RATE

        if not self.in_speech:
            if prob >= o.threshold:
                self.in_speech = True
                self.frames = list(self.pre_roll) + [frame]
                self.seg_start = start_of_frame - len(self.pre_roll) * FRAME
                self.speech_frames = 1
                self.silence_frames = 0
                self.quiet_run = 0
                self.last_soft_cut = -1
            self.pre_roll.append(frame)
            return None

        self.frames.append(frame)
        self.pre_roll.append(frame)
        if prob < o.neg_threshold:
            self.silence_frames += 1
            self.quiet_run += 1
            if self.quiet_run * frame_ms >= o.soft_cut_ms:
                self.last_soft_cut = len(self.frames)
        else:
            if prob >= o.threshold:
                self.speech_frames += 1
            self.silence_frames = 0
            self.quiet_run = 0

        if self.silence_frames * frame_ms >= o.min_silence_ms:
            # 声が終わった。終わりの無音は、付け足す分だけ残す。
            keep = len(self.frames) - self.silence_frames + self.pad_frames
            return self._close(min(keep, len(self.frames)), forced=False)

        if len(self.frames) * FRAME >= o.max_segment_s * RATE:
            # 長すぎる。少し途切れた場所があればそこで、無ければここで切る。
            half = len(self.frames) // 2
            cut = self.last_soft_cut if self.last_soft_cut > half else len(self.frames)
            return self._close(cut, forced=True)
        return None

    def _close(self, keep: int, forced: bool) -> Segment | None:
        frames, rest = self.frames[:keep], self.frames[keep:]
        speech_ms = self.speech_frames * FRAME * 1000 / RATE
        segment = None
        if frames and speech_ms >= self.o.min_speech_ms:
            audio = np.concatenate(frames)
            segment = Segment(self.seg_start, self.seg_start + len(audio), audio, forced)
        if forced and rest:
            # 切った残りは、次の区切りの頭になる。
            self.seg_start = self.seg_start + keep * FRAME
            self.frames = rest
            self.speech_frames = max(1, len(rest) - self.silence_frames)
            self.last_soft_cut = -1
        elif forced:
            self.seg_start = self.seg_start + keep * FRAME
            self.frames = []
            self.speech_frames = 0
            self.last_soft_cut = -1
        else:
            self.in_speech = False
            self.frames = []
            self.speech_frames = 0
            self.silence_frames = 0
        self.quiet_run = 0 if not forced else self.quiet_run
        return segment


def segment_audio(audio: np.ndarray, options: SegmenterOptions | None = None) -> list[Segment]:
    """録ってある音を、まとめて区切る。実際に流し込むときと同じ動きにするため、100 ms ずつ渡す。"""
    segmenter = Segmenter(options)
    out: list[Segment] = []
    step = RATE // 10
    for i in range(0, len(audio), step):
        out.extend(segmenter.feed(audio[i : i + step]))
    out.extend(segmenter.flush())
    return out

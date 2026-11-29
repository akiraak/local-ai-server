#!/usr/bin/env python3
"""流れてくる音を、その場で文字にする worker。窓口(`server.py`)が、`/api/listen` のつなぎ 1 つにつき 1 つ、`run.sh` から起こす。GPU を使う。

spark-ai-lab(作り手の別のリポジトリ)の pc-audio-log の `worker/live.py` を、2026-11-29 に写した(中身は同じ。部品の読み方だけ変えた)。
docs/plans/archive/live-transcribe.md。

標準入力から音(16 kHz・モノラル・s16le)を受け、声の区切り(Silero VAD v6)ごとに Whisper large-v3-turbo で文字にして、
標準出力に 1 行ずつ JSON で書く。

出す行(どれも 1 行の JSON)。

- `{"type": "ready", ...}`: モデルを読み終えた。ここから音を文字にする。
- `{"type": "segment", "start": 始まり, "end": 終わり, "lang": 言語, "text": 文字, ...}`: 声のひと区切り。
  始まりと終わりは、流し始めからのサンプルの数(16000 で割ると秒)。鳴っていないあいだは音が来ないので、
  時計の時刻とは合わない。時刻は、音を送る側が付ける。
- `{"type": "partial", "start": 始まり, "end": ここまで, "lang": 言語, "lang_prob": 確かさ, "text": 文字, ...}`: いま続いている声の、
  ここまでの文字(通訳の遅れを減らすため)。区切りが終わる前に、`--partial-every` 秒ごとに出す。終わりのほうの文字は、
  次の行で変わることがある。同じ区切りは、`start` が同じ。区切りが終わると `segment` の行が出る。出すのは、`--partial-langs` の
  言語(既定は英語)と見分けたときだけ。声が `--partial-pause` 秒(既定 0.3)途切れたときは、間隔を待たずに、すぐ出す
  (その行には `"pause": true` が付く)。
- `{"type": "end", "samples": 受け取ったサンプルの数}`: 音が終わった。

- 音も文字も、このマシンには残さない。ポートも開けない。
- 音が途切れたら(送る側は、鳴っていないあいだは何も送らない)、話の途中でも、そこまでを区切りにして文字にする。
- 音が終わったら(標準入力が閉じたら)、残りを文字にして終わる。
"""

from __future__ import annotations

import argparse
import json
import os
import select
import socket
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from localai import RATE  # noqa: E402
from localai import asr as models  # noqa: E402
from localai.vad import FRAME, Segmenter, SegmenterOptions  # noqa: E402


def emit(**fields) -> None:
    sys.stdout.write(json.dumps(fields, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="whisper-large-v3-turbo", choices=sorted(models.SPECS))
    parser.add_argument("--lang", default="auto", help="auto: モデルに見分けさせる(既定)。ja、en など: 教える")
    parser.add_argument("--idle-flush", type=float, default=1.5, help="話の途中で音がこの秒数だけ来なかったら、そこまでを区切りにする")
    parser.add_argument("--partial-every", type=float, default=1.0, help="声が続いているあいだ、この秒数ごとに、ここまでの文字を出す。0 で出さない")
    parser.add_argument("--partial-pause", type=float, default=0.3, help="声がこの秒数だけ途切れたら、間隔を待たずに、ここまでの文字を出す。0 でしない")
    parser.add_argument("--partial-langs", default="en", help="ここまでの文字を出す言語(コンマで区切る)。ほかの言語と見分けた区切りでは、出さない")
    parser.add_argument("--partial-min-prob", type=float, default=0.8, help="言語の見分けの確かさが、これより低いときは、ここまでの文字を出さない")
    args = parser.parse_args()
    partial_langs = {name for name in args.partial_langs.split(",") if name}
    if sys.stdin.isatty():
        sys.exit("標準入力に音をつないで使う(端末がつながっている)")

    spec = models.SPECS[args.model]
    lang = None if args.lang == "auto" else args.lang
    if lang is None and spec.needs_lang:
        sys.exit(f"{args.model} は、言語を教えないと動かない(--lang ja など)")

    started = time.perf_counter()
    adapter = models.make(args.model)
    adapter.load()
    segmenter = Segmenter(SegmenterOptions())
    emit(
        type="ready",
        model=args.model,
        lang=args.lang,
        machine=socket.gethostname(),
        load_seconds=round(time.perf_counter() - started, 2),
        rate=RATE,
        **adapter.describe(),
    )
    log(f"{args.model} を読んだ({time.perf_counter() - started:.1f} 秒)。音を待っている")

    def transcribe(segments) -> None:
        for segment in segments:
            began = time.perf_counter()
            result = adapter.transcribe(segment.audio, lang)
            emit(
                type="segment",
                start=segment.start,
                end=segment.end,
                forced=segment.forced,
                lang=result.get("lang"),
                lang_prob=result.get("lang_prob"),
                text=result.get("text", ""),
                model_seconds=round(time.perf_counter() - began, 3),
            )

    # いま続いている声の、ここまでの文字を出す(区切りが終わる前に)。
    # `key` は区切りの頭の位置、`done` は前に文字にしたときの長さ(サンプル)、`every` は次までの間隔(サンプル)。
    # `paused` は、いまの途切れで、もう出したか(声が戻ったら、偽に戻す)。
    partial = {"key": None, "done": 0, "every": 0, "paused": False}

    def maybe_partial() -> None:
        if args.partial_every <= 0 or not segmenter.in_speech:
            return
        if partial["key"] != segmenter.seg_start:
            partial.update(key=segmenter.seg_start, done=0, every=int(args.partial_every * RATE))
        length = len(segmenter.frames) * FRAME
        quiet = segmenter.silence_frames * FRAME / RATE
        if quiet == 0:
            partial["paused"] = False
        # 声が少し途切れた。間隔を待たずに、1 回だけ出す(前に文字にしてから、0.3 秒ぶんも増えていなければ、出さない)。
        pause = args.partial_pause > 0 and quiet >= args.partial_pause and not partial["paused"] and length - partial["done"] >= int(0.3 * RATE)
        if pause:
            partial["paused"] = True
        elif length - partial["done"] < partial["every"]:
            return
        partial["done"] = length
        audio = np.concatenate(segmenter.frames)
        began = time.perf_counter()
        result = adapter.transcribe(audio, lang)
        seconds = time.perf_counter() - began
        # 文字にするのが間隔の半分より長くかかったら、次までの間隔を、かかった秒の 1.5 倍にする(音を読むのが遅れないように)。
        # 速く戻ったら、間隔も元に戻す(2026-11-27。前は、この区切りが終わるまで、倍にしたままだった。読み上げが同じ GPU で
        # 作られているあいだに遅くなると、そのあとも、途中の文字が 2〜4 秒おきにしか出なかった)。
        # 倍率は 1.5(2026-11-27。2 だと、読み上げと重なって 1.4 秒かかったときに、次まで 4 秒あまりあいた)。
        partial["every"] = max(int(args.partial_every * RATE), int(1.5 * seconds * RATE))
        if result.get("lang") not in partial_langs or (result.get("lang_prob") or 0) < args.partial_min_prob:
            return
        emit(
            type="partial",
            start=segmenter.seg_start,
            end=segmenter.seg_start + len(audio),
            lang=result.get("lang"),
            lang_prob=result.get("lang_prob"),
            text=result.get("text", ""),
            model_seconds=round(seconds, 3),
            **({"pause": True} if pause else {}),
        )

    tail = b""
    try:
        while True:
            if not select.select([0], [], [], args.idle_flush)[0]:
                # 音が来ない。話の途中なら、そこまでを文字にする(続きを待たない)。
                if segmenter.in_speech:
                    transcribe(segmenter.flush())
                continue
            data = os.read(0, 65536)
            if not data:
                break
            data = tail + data
            usable = len(data) - len(data) % 2
            tail = data[usable:]
            pcm = np.frombuffer(data[:usable], dtype=np.int16).astype(np.float32) / 32768.0
            transcribe(segmenter.feed(pcm))
            maybe_partial()
    except KeyboardInterrupt:
        log("止めた")
    total = segmenter.position + len(segmenter.pending)  # flush は端数を捨てるので、先に数える
    transcribe(segmenter.flush())
    emit(type="end", samples=total)
    # 読んでいる相手(ssh)が先にいなくなっていても、静かに終わる。
    try:
        sys.stdout.flush()
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        os._exit(0)

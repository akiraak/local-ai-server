#!/usr/bin/env python3
"""文字起こしのつなぎ(`/api/listen`)を、同時に何本もつなぎ、どれも切られずに `segment` が返るかを確かめる。titan で動かす。
標準のライブラリだけで動く。

    python3 tools/live_multi_check.py ja-ref-01 en-news-01            # 2 本を同時に(音 1 つにつき 1 本)
    python3 tools/live_multi_check.py ja-ref-01 en-news-01 > work/live-multi/check.json

- つなぐのは、spark-ai-lab の pc-audio-log の中継(`~/spark-ai-lab/apps/pc-audio-log/worker/run.sh`)。アプリ(sx360)と同じ道を通る。
  向け先は `LOCAL_AI_URL`(既定 `http://127.0.0.1:3041`)、鍵は `LOCAL_AI_TOKEN`(無ければ `<DATA_DIR>/token`)。
- 音は、spark-ai-lab の採点用の音(`CLIPS`、既定 `~/.local/share/spark-ai-lab/pc-audio/eval/main/clips/<名前>.wav`。16 kHz・モノラル・s16le)。
  実際の速さ(0.1 秒ずつ)で流し、流し終えたら標準入力を閉じる(中継が `end` を送る)。
- 流しているあいだ、0.5 秒ごとに `/api/status` の `live.count` と、`nvidia-smi` の GPU のメモリを見る。
- 結果(本ごとの `segment` の数、`error`、終わりの番号、最初と最後の文字、本数と GPU のメモリの最大)を、JSON で標準出力に。
- 使った結果: docs/plans/archive/live-multi-results.md(2026-12-01)。
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from pathlib import Path

HOME = Path.home()
CLIPS = Path(os.environ.get("CLIPS") or HOME / ".local/share/spark-ai-lab/pc-audio/eval/main/clips")
RELAY = HOME / "spark-ai-lab/apps/pc-audio-log/worker/run.sh"
URL = os.environ.get("LOCAL_AI_URL") or "http://127.0.0.1:3041"
DATA_DIR = Path(os.environ.get("LOCAL_AI_DATA_DIR") or HOME / ".local/share/local-ai-server")
TOKEN = os.environ.get("LOCAL_AI_TOKEN") or (DATA_DIR / "token").read_text().strip()
CHUNK = 1600  # 0.1 秒


def gpu_used() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
        return int(out.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def live_count() -> int | None:
    req = urllib.request.Request(URL + "/api/status", headers={"Authorization": f"Bearer {TOKEN}"})
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return json.load(r)["live"]["count"]
    except (OSError, ValueError, KeyError):
        return None


def stream(name: str, result: dict) -> None:
    env = dict(os.environ, LOCAL_AI_URL=URL, LOCAL_AI_TOKEN=TOKEN)
    proc = subprocess.Popen([str(RELAY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    rows: list[dict] = []

    def read() -> None:
        for line in proc.stdout:
            try:
                rows.append(dict(json.loads(line), t=round(time.monotonic() - start, 2)))
            except ValueError:
                pass

    start = time.monotonic()
    reader = threading.Thread(target=read)
    reader.start()
    with wave.open(str(CLIPS / f"{name}.wav")) as w:
        sent = 0
        while data := w.readframes(CHUNK):
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except BrokenPipeError:
                break
            sent += len(data) // 2
            delay = start + sent / 16000 - time.monotonic()
            if delay > 0:
                time.sleep(delay)
    try:
        proc.stdin.close()
    except BrokenPipeError:
        pass
    code = proc.wait()
    reader.join()
    segments = [r for r in rows if r.get("type") == "segment"]
    result.update(clip=name, exitCode=code, seconds=round(time.monotonic() - start, 1),
                  types={t: sum(1 for r in rows if r.get("type") == t) for t in sorted({r.get("type") for r in rows})},
                  firstSegmentAt=segments[0]["t"] if segments else None,
                  errors=[r.get("message") for r in rows if r.get("type") == "error"],
                  stderrTail=proc.stderr.read().decode("utf-8", "replace").strip().splitlines()[-3:],
                  firstText=segments[0].get("text") if segments else None, lastText=segments[-1].get("text") if segments else None)


def main() -> None:
    names = sys.argv[1:] or ["ja-ref-01", "en-news-01"]
    before = {"gpuMiB": gpu_used(), "liveCount": live_count()}
    results = [{} for _ in names]
    threads = [threading.Thread(target=stream, args=(n, r)) for n, r in zip(names, results)]
    for t in threads:
        t.start()
    peak = {"gpuMiB": 0, "liveCount": 0}
    while any(t.is_alive() for t in threads):
        g, c = gpu_used(), live_count()
        peak["gpuMiB"] = max(peak["gpuMiB"], g or 0)
        peak["liveCount"] = max(peak["liveCount"], c or 0)
        time.sleep(0.5)
    for t in threads:
        t.join()
    time.sleep(3)
    after = {"gpuMiB": gpu_used(), "liveCount": live_count()}
    print(json.dumps({"before": before, "peak": peak, "after": after, "streams": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

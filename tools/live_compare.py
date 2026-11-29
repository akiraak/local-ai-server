#!/usr/bin/env python3
"""同じ音を、前の形(spark-ai-lab の pc-audio-log の `live.py`)と、新しい形(spark-ai-lab の中継 `live_relay.py` → `/api/listen`)に流し、
`segment` の行を比べる。titan で動かす。標準のライブラリだけで動く。

    LOCAL_AI_PORT=3044 LOCAL_AI_HOSTS=127.0.0.1 LOCAL_AI_MODE=idle LOCAL_AI_GAME_WATCH=0 python3 server.py &   # 試しの窓口
    python3 tools/live_compare.py fast ja-ref-01 en-news-01 ...   # 速く流す(区切りと文字が同じか)
    python3 tools/live_compare.py real ja-ref-01 en-news-01 ...   # 実際の速さで流す(segment が返るまでの遅れ)

- 前の形は、`LIVE_OLD`(既定 `~/.local/share/spark-ai-lab/pc-audio-log/venv/bin/python` で
  `~/spark-ai-lab/apps/pc-audio-log/worker/live.py` を起こす)。faster-whisper が要る cuBLAS の場所は、`models/live/run.sh` と同じように足す。
  前の形を片づけたあとは動かない。
- 新しい形は、`~/spark-ai-lab/apps/pc-audio-log/worker/live_relay.py` を、`LOCAL_AI_URL`(既定 `http://127.0.0.1:3044`)に向けて起こす。
- 音は、spark-ai-lab の採点用の音(`CLIPS`、既定 `~/.local/share/spark-ai-lab/pc-audio/eval/main/clips/<名前>.wav`。16 kHz・モノラル・s16le)。
- 遅れ(`real`)は、「`segment` の行を受け取った時刻 − その区切りの終わりの音を送った時刻」。音は 0.1 秒ずつ送る。
- 結果は 1 つの音につき 1 行の JSON で標準出力に。
- 使った結果: docs/plans/archive/live-transcribe-results.md(2026-11-29)。
"""

import json
import os
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

HOME = Path.home()
CLIPS = Path(os.environ.get("CLIPS") or HOME / ".local/share/spark-ai-lab/pc-audio/eval/main/clips")
WORKER = HOME / "spark-ai-lab/apps/pc-audio-log/worker"
OLD_PYTHON = Path(os.environ.get("LIVE_OLD") or HOME / ".local/share/spark-ai-lab/pc-audio-log/venv/bin/python")
URL = os.environ.get("LOCAL_AI_URL") or "http://127.0.0.1:3044"
RATE = 16000
CHUNK = 1600  # 0.1 秒


def old_env() -> dict:
    env = os.environ.copy()
    cublas = subprocess.run([str(OLD_PYTHON), "-c", "import nvidia.cublas, os; print(os.path.join(list(nvidia.cublas.__path__)[0], 'lib'))"],
                            capture_output=True, text=True, check=True).stdout.strip()
    env["LD_LIBRARY_PATH"] = cublas + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    env.setdefault("HF_HOME", str(HOME / ".local/share/spark-ai-lab/hf"))
    return env


def paths() -> dict:
    return {
        "old": ([str(OLD_PYTHON), str(WORKER / "live.py")], old_env()),
        "new": (["python3", str(WORKER / "live_relay.py")], dict(os.environ, LOCAL_AI_URL=URL)),
    }


def run(argv: list, env: dict, pcm: bytes, realtime: bool) -> dict:
    t0 = time.time()
    p = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    lines, err, ready = [], [], threading.Event()

    def read_out():
        for raw in p.stdout:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            msg["_t"] = time.time()
            lines.append(msg)
            if msg.get("type") == "ready":
                ready.set()
        ready.set()

    reader = threading.Thread(target=read_out, daemon=True)
    reader.start()
    threading.Thread(target=lambda: err.extend(p.stderr), daemon=True).start()
    ready.wait(120)
    t_ready = t_audio0 = time.time()
    step = CHUNK * 2
    for i in range(0, len(pcm), step):
        if realtime:
            wait = t_audio0 + (i // 2) / RATE - time.time()
            if wait > 0:
                time.sleep(wait)
        p.stdin.write(pcm[i:i + step])
        p.stdin.flush()
    t_sent = time.time()
    p.stdin.close()
    p.wait(180)
    reader.join(5)
    t_done = time.time()
    segs = [m for m in lines if m.get("type") == "segment"]
    ends = [{k: v for k, v in m.items() if k != "_t"} for m in lines if m.get("type") == "end"]
    return {
        "ready_s": round(t_ready - t0, 2), "total_s": round(t_done - t0, 2), "sent_to_end_s": round(t_done - t_sent, 2),
        "segments": [(s["start"], s["end"], s.get("lang"), s.get("text")) for s in segs],
        "partials": sum(1 for m in lines if m.get("type") == "partial"),
        "end": ends[-1] if ends else None,
        "latency": [round(s["_t"] - (t_audio0 + s["end"] / RATE), 3) for s in segs] if realtime else [],
        "rc": p.returncode,
        "stderr_tail": [e.decode(errors="replace").rstrip() for e in err[-3:]],
    }


def main() -> None:
    if len(sys.argv) < 3 or sys.argv[1] not in ("fast", "real"):
        sys.exit(__doc__)
    mode, clips = sys.argv[1], sys.argv[2:]
    for clip in clips:
        with wave.open(str(CLIPS / f"{clip}.wav")) as w:
            pcm = w.readframes(w.getnframes())
        out = {"clip": clip, "mode": mode}
        for name, (argv, env) in paths().items():
            out[name] = run(argv, env, pcm, mode == "real")
        out["same"] = out["old"]["segments"] == out["new"]["segments"]
        print(json.dumps(out, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

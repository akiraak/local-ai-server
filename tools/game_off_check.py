#!/usr/bin/env python3
"""ゲームの見張りで、載せ方が off になり、戻るまでを測る(docs/plans/archive/game-auto-off.md の Step 2)。WSL の中で、窓口と同じマシンで動かす。

窓口を、見張りを入れて起こしておく(試しのポートで。ゲームの代わりのプログラムの名前を `LOCAL_AI_GAME_PROCESSES` に挙げる):

    LOCAL_AI_PORT=3044 LOCAL_AI_HOSTS=127.0.0.1 LOCAL_AI_GAME_WATCH=1 LOCAL_AI_GAME_PROCESSES=PING.EXE \\
      LOCAL_AI_GAME_POLL=2 LOCAL_AI_GAME_GRACE=6 python3 server.py

そのうえで、ゲームの代わりに、窓の出ない Windows のプログラム(既定は `PING.EXE` を 25 秒)を起こして、終わるのを待つ:

    python3 tools/game_off_check.py --url http://127.0.0.1:3044

1 行の JSON に、off になるまでの秒、そのあいだの 503 の文、戻って使えるようになるまでの秒、GPU のメモリ(nvidia-smi)を書く。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path


def gpu() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:3044")
    parser.add_argument("--token-file", default="~/.local/share/local-ai-server/token")
    parser.add_argument("--command", default="/mnt/c/Windows/System32/PING.EXE -n 25 127.0.0.1", help="ゲームの代わりに起こすもの")
    args = parser.parse_args()
    token = Path(args.token_file).expanduser().read_text().strip()

    def call(method: str, path: str, body: bytes | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(args.url + path, data=body, method=method, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def status() -> dict:
        return call("GET", "/api/status")[1]

    def ready(st: dict) -> bool:
        return all(st["workers"][k]["state"] == "ready" for k in ("stt", "tts"))

    def wait(check, limit: float = 120) -> float:
        began = time.monotonic()
        while not check(status()):
            if time.monotonic() - began > limit:
                raise SystemExit("待ちきれなかった")
            time.sleep(0.2)
        return round(time.monotonic() - began, 2)

    out = {"loaded_wait": wait(lambda st: st["mode"] == "keep" and ready(st)), "gpu_loaded": gpu()}
    game = subprocess.Popen(args.command.split(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    began = time.monotonic()
    out["off_after"] = wait(lambda st: st["mode"] == "off")
    out["stopped_after"] = round(out["off_after"] + wait(lambda st: all(st["workers"][k]["state"] == "stopped" for k in ("stt", "tts"))), 2)
    st = status()
    out["off_reason"] = st["offReason"]
    out["game"] = st["game"]
    # worker の様子は、プロセスが終わりきる前に stopped になる。GPU のメモリが落ち着くまで待つ(1 秒ごとに見て、2 回続けて同じか、20 秒まで)
    last, settled = gpu(), time.monotonic()
    for _ in range(20):
        time.sleep(1)
        now = gpu()
        if now == last:
            break
        last, settled = now, time.monotonic()
    out["gpu_off"] = last
    out["gpu_settled_after"] = round(settled - began, 2)
    code, body = call("POST", "/api/transcribe", b"x")
    out["transcribe_while_off"] = {"status": code, "error": body.get("error")}
    game.wait()
    out["game_seconds"] = round(time.monotonic() - began, 2)
    ended = time.monotonic()
    out["restored_after_end"] = wait(lambda st: st["mode"] == "keep")
    out["ready_after_end"] = round(time.monotonic() - ended + wait(lambda st: ready(st)), 2)
    out["gpu_restored"] = gpu()
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()

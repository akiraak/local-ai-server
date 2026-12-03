#!/usr/bin/env python3
"""速さを測るあいだ、動いている窓口にほかの頼みを断らせる。窓口を `off` にしてからコマンドを流し、終わったら元の載せ方に戻す。標準のライブラリだけで動く。

    TOKEN=<鍵> python3 tools/quiet_run.py [--state <書く先.json>] -- <コマンド> [引数 ...]

- 速さを測るときは、ほかの頼みを断って測る(2026-12-02、利用者)。窓口を通さずに worker の中身を直に呼ぶ測りに使う
  (動いている窓口の口ごしの測りには使えない。`off` のあいだは、その頼みも断られる。口ごしに測るときは、`off` のあいだに、
  別のポートに試しの窓口を起こして測る。例: `tools/ocr_speedup_verify.sh`)。
- `off` にすると、窓口は worker を全部終わらせ(GPU のメモリが空く)、頼みを 503 で断り、文字起こしのつなぎ(`/api/listen`)も全部閉じる。
  つないでいたアプリは、戻したあとに自分でつなぎ直す。
- 元が `off` のとき(手で降ろしてある、ゲーム中)は、何も変えずにコマンドを流す。
- コマンドが失敗しても、止められても(Ctrl+C、SIGTERM)、元の載せ方に戻す。戻したあと、worker が `ready` になるまで待つ(`keep` のとき。`WAIT` 秒まで)。
- `--state` に、前、`off` のあいだ、後の様子(`mode`、worker、つなぎの本数、`nvidia-smi` の GPU のメモリ、時刻)と、コマンドの終わりの番号を書く。
- 窓口の場所は `HOST`(既定 127.0.0.1)と `PORT`(既定 3041)。終わりの番号は、コマンドのもの。
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HOST, PORT, TOKEN = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "3041")), os.environ["TOKEN"]
#: worker が終わる、起きるのを待つ長さ(秒)。
WAIT = 180.0


def call(method: str, path: str, body: dict | None = None) -> dict:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=30)
    try:
        conn.request(method, path, json.dumps(body) if body is not None else None, {"Authorization": f"Bearer {TOKEN}"})
        res = conn.getresponse()
        data = json.loads(res.read() or b"{}")
        if res.status != 200:
            raise RuntimeError(f"{method} {path}: {res.status} {data}")
        return data
    finally:
        conn.close()


def gpu() -> dict | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        used, util = (int(x) for x in out.stdout.splitlines()[0].split(","))
        return {"memoryUsedMiB": used, "utilizationPercent": util}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def snapshot() -> dict:
    status = call("GET", "/api/status")
    workers = {name: w["state"] for name, w in status["workers"].items() if isinstance(w, dict)}
    return {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "mode": status["mode"], "offReason": status["offReason"], "workers": workers, "live": status["live"]["count"], "gpu": gpu()}


def wait_for(done, what: str) -> dict:
    deadline = time.monotonic() + WAIT
    while True:
        snap = snapshot()
        if done(snap):
            return snap
        if time.monotonic() > deadline:
            print(f"quiet_run: {what} のを {WAIT:.0f} 秒待ったが、まだ: {snap}", file=sys.stderr)
            return snap
        time.sleep(1.0)


def say(text: str, snap: dict) -> None:
    print(f"quiet_run: {text}: mode={snap['mode']} workers={snap['workers']} live={snap['live']} gpu={snap['gpu']}", file=sys.stderr, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("コマンドが無い")

    def stop(signum, frame):  # SIGTERM でも、下の finally を通す
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    state: dict = {"command": command, "before": snapshot()}
    say("前", state["before"])
    mode = state["before"]["mode"]
    code = 1
    try:
        if mode != "off":
            call("POST", "/api/mode", {"mode": "off"})
            state["quiet"] = wait_for(lambda s: s["live"] == 0 and all(v == "stopped" for v in s["workers"].values()), "worker が終わる")
            say("頼みを断っている", state["quiet"])
        code = subprocess.run(command).returncode
    except KeyboardInterrupt:
        code = 130
    finally:
        try:
            state["quietEnd"] = snapshot()
        except Exception as e:  # noqa: BLE001  様子が取れなくても、下で戻す
            state["quietEnd"] = {"error": f"{type(e).__name__}: {e}"}
        if mode != "off":
            call("POST", "/api/mode", {"mode": mode})
            ready = (lambda s: all(v == "ready" for n, v in s["workers"].items() if state["before"]["workers"].get(n) == "ready")) if mode == "keep" else (lambda s: True)
            state["after"] = wait_for(ready, "worker が起きる")
            say("戻した", state["after"])
        state["exit"] = code
        if args.state:
            args.state.parent.mkdir(parents=True, exist_ok=True)
            args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())

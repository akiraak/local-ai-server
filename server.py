#!/usr/bin/env python3
"""local-ai-server の窓口。ローカルの AI モデル(いまは STT と TTS)を、HTTP の API で出す。

窓口は標準のライブラリだけで動く。GPU を使うのは、子のプロセスの worker(文字にする `models/stt/`、読み上げる `models/tts/`)。
worker とは 1 行ずつの JSON でやり取りする(`localai/worker.py`)。設定は環境変数(`localai/config.py` の表)。

    python3 server.py                     # .env と環境変数のとおりに待ち受ける(既定 127.0.0.1:3041)
    LOCAL_AI_PORT=3044 python3 server.py  # 試すとき

API(`/health` のほかは `Authorization: Bearer <鍵>` が要る):

- `GET  /health`: 動いているか。`{"ok": true}`。鍵は要らない(中身は返さない)。
- `GET  /api/status`: モデルの載せ方(`mode`)、待ち受けているアドレス、worker の様子。
- `POST /api/mode` `{"mode": "keep" | "idle" | "off"}`: モデルの載せ方を変える(起こし直すと `LOCAL_AI_MODE` に戻る)。
  `off` は、worker を終わらせて GPU のメモリを空け、頼みを断る(503)。ほかで GPU を使うとき(ゲームなど)に。
  `keep` は、worker を起こして、ずっと載せておく。`idle` は、頼まれたときに起こし、`LOCAL_AI_IDLE_SECONDS` 秒使われなければ降ろす。
- `GET  /api/voices`: 読み上げの声の一覧と、既定の声。
- `GET  /api/voice`: worker の様子(`/api/status` の `workers` と同じ)。
- `POST /api/warmup` `{"seconds"?}`: worker を先に起こし、`seconds` 秒(省くと 15、120 まで)GPU を省電力に落とさないでおく(待たずに返る)。
- `POST /api/transcribe?lang=auto|ja|en`: 本文が録った音(WAV、m4a など)。文字を返す。
- `POST /api/speak` `{"text", "lang"?, "voice"?, "trim_head"?}`: 読み上げた音(`audio/wav`)。
- `POST /api/speak-stream` `{"text", "lang"?, "voice"?, "timing"?, "chunks"?}`: 文字をまるごと受け取り、文で分けて、できた順に
  1 行ずつの JSON(`application/x-ndjson`)で流す。`chunks` が真なら、区切りの音を、作りながら細かく(0.6 秒ほどずつ)流す。

中身は `localai/voicehttp.py` と `localai/voice.py` の説明。
"""

from __future__ import annotations

import json
import math
import os
import sys
import threading
import time
import socketserver
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from localai import config as configmod  # noqa: E402
from localai import voice, voicehttp, worker  # noqa: E402

#: worker の用意を待つ長さ(秒)。読み上げは 10〜16 秒(初めてのときは重みを読むのでもっと)。
READY_TIMEOUT = 300
#: `keep` のとき、止まっている worker を起こし直すかを見る間隔(秒)。起こせなかったら、間隔を倍にしていく(上限 `RETRY_MAX`)。
MAINTAIN_INTERVAL = 15.0
RETRY_MAX = 600.0
#: 待ち受けられなかったアドレスを、もう一度試す間隔(秒)。起きた直後は、Wi-Fi のアドレスがまだ無いことがある。
BIND_RETRY = 30.0


class HTTPServer(ThreadingHTTPServer):
    """名前を引かない HTTP のサーバ。

    標準の `HTTPServer.server_bind` は、待ち受けるアドレスの名前を DNS に問い合わせる(`socket.getfqdn`)。
    LAN のアドレスでは、答えが来ずに 10 秒待たされた(2026-11-28、titan で)。使わない名前なので、引かない。
    """

    daemon_threads = True

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), port


def log(text: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), text, flush=True)


class ModelWorker(worker.Worker):
    """`off` のときは起こさない worker。"""

    disabled = False

    def _ensure(self) -> None:
        if self.disabled and (self.proc is None or self.proc.poll() is not None):
            raise RuntimeError("モデルを降ろしてある(mode が off)。POST /api/mode で keep か idle にする")
        super()._ensure()

    def stop(self) -> None:
        """いまの頼みが済むのを待って、終わらせる。"""
        with self.lock:
            if self.proc is not None:
                self.log(f"{self.name} の worker を終わらせる")
            self._stop()


class App(voice.Voice):
    log = staticmethod(log)

    def __init__(self, config: configmod.Config, stt_argv: list[str] | None = None, tts_argv: list[str] | None = None):
        self.config = config
        self.hosts: dict[str, str] = {h: "waiting" for h in config.hosts}  # アドレス → listening / waiting(まだ待ち受けられない)
        self.mode_lock = threading.Lock()
        self.retry: dict[str, tuple[float, int]] = {}  # worker の名前 → (次に起こしてよい時刻, 続けて起こせなかった数)
        stt = ModelWorker("stt", stt_argv or [str(HERE / "models" / "stt" / "run.sh"), "--model", config.stt_model], config.idle_seconds, log=log, ready_timeout=READY_TIMEOUT)
        tts = ModelWorker("tts", tts_argv or [str(HERE / "models" / "tts" / "run.sh"), "--voice", config.voice], config.idle_seconds, log=log, ready_timeout=READY_TIMEOUT)
        self.init_voice(stt, tts)
        self.mode = ""
        self.set_mode(config.mode, start=False)
        threading.Thread(target=self._maintain, daemon=True).start()

    # ---- モデルの載せ方 ----

    def set_mode(self, mode: str, start: bool = True) -> None:
        if mode not in configmod.MODES:
            raise ValueError(f"mode は {' / '.join(configmod.MODES)} のどれか: {mode}")
        with self.mode_lock:
            old, self.mode = self.mode, mode
            for w in (self.stt, self.tts):
                w.disabled = mode == "off"
                w.idle_seconds = math.inf if mode == "keep" else self.config.idle_seconds
            self.retry.clear()
            if old != mode:
                log(f"モデルの載せ方: {old or '(はじめ)'} → {mode}")
            if mode == "off":
                for w in (self.stt, self.tts):
                    w.stop()
        if mode == "keep" and start:
            for w in (self.stt, self.tts):
                threading.Thread(target=w.warmup, daemon=True).start()

    def _maintain(self) -> None:
        """`keep` のとき、止まっている worker(はじめ、落ちたあと)を起こす。起こせなければ、間を空けて試し直す。"""
        while True:
            if self.mode == "keep":
                for w in (self.stt, self.tts):
                    self._keep_up(w)
            time.sleep(MAINTAIN_INTERVAL)

    def _keep_up(self, w: ModelWorker) -> None:
        if w.status()["state"] != "stopped" or w.busy():
            self.retry.pop(w.name, None)
            return
        due, failures = self.retry.get(w.name, (0.0, 0))
        if time.monotonic() < due:
            return
        w.warmup()
        if self.mode != "keep":
            return
        if w.status()["state"] == "stopped":
            failures += 1
            wait = min(RETRY_MAX, MAINTAIN_INTERVAL * 2 ** failures)
            log(f"{w.name} の worker を起こせなかった({failures} 回続けて)。{wait:.0f} 秒あとに試し直す")
            self.retry[w.name] = (time.monotonic() + wait, failures)
        else:
            self.retry.pop(w.name, None)

    # ---- 様子 ----

    def status(self) -> dict:
        return {
            "mode": self.mode,
            "idleSeconds": self.config.idle_seconds,
            "hosts": dict(self.hosts),
            "port": self.config.port,
            "workers": self.voice_status(),
        }

    def voices(self) -> dict:
        data = json.loads(self.config.voices.read_text(encoding="utf-8"))
        return {
            "default": self.config.voice,
            "voices": [{"id": k, "name": v.get("name", k), "langs": sorted(v.get("refs", {}))} for k, v in data.items()],
        }


def make_handler(app: App, token: str):
    class Handler(voicehttp.VoiceHandler):
        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/health":
                self.reply(200, {"ok": True})
                return
            if not self.authorized():
                return
            if path == "/api/status":
                self.reply(200, app.status())
                return
            if path == "/api/voices":
                try:
                    self.reply(200, app.voices())
                except (OSError, ValueError) as e:
                    self.reply(500, {"error": f"声の一覧を読めない: {e}"})
                return
            if self.voice_get(path):
                return
            self.reply(404, {"error": "無い"})

        def do_POST(self) -> None:
            if not self.authorized():
                return
            path, _, query = self.path.partition("?")
            if path == "/api/mode":
                try:
                    body = json.loads(self.body(10_000) or b"{}")
                    app.set_mode(str(body.get("mode") or ""))
                except ValueError as e:
                    self.reply(400, {"error": str(e)})
                    return
                self.reply(200, app.status())
                return
            if self.voice_post(path, query):
                return
            self.reply(404, {"error": "無い"})

    Handler.app, Handler.token = app, token
    return Handler


class Listener:
    """並べたアドレスのそれぞれで待ち受ける。待ち受けられなかったアドレスは、間を空けて試し直す。"""

    def __init__(self, app: App, handler, retry: float = BIND_RETRY):
        self.app = app
        self.handler = handler
        self.retry = retry
        self.servers: dict[str, HTTPServer] = {}
        self.reported: set[str] = set()  # 待ち受けられないと、もう書いたアドレス(繰り返し書かない)

    def try_bind(self) -> None:
        for host in self.app.config.hosts:
            if host in self.servers:
                continue
            try:
                server = HTTPServer((host, self.app.config.port), self.handler)
            except OSError as e:
                if host not in self.reported:
                    log(f"待ち受けられない: {host}:{self.app.config.port}({e})。{self.retry:.0f} 秒ごとに試し直す")
                    self.reported.add(host)
                self.app.hosts[host] = "waiting"
                continue
            self.servers[host] = server
            self.app.hosts[host] = "listening"
            threading.Thread(target=server.serve_forever, daemon=True).start()
            log(f"待ち受け: http://{host}:{self.app.config.port}")

    def run(self) -> None:
        while True:
            self.try_bind()
            time.sleep(self.retry)

    def shutdown(self) -> None:
        for server in self.servers.values():
            server.shutdown()
            server.server_close()


def prepare_env(config: configmod.Config) -> None:
    """worker(子のプロセス)が受け継ぐ環境変数を整える(`~` を広げ、省かれたものに既定を入れる)。"""
    os.environ["LOCAL_AI_DATA_DIR"] = str(config.data_dir)
    os.environ["HF_HOME"] = str(Path(os.environ.get("HF_HOME") or config.data_dir / "hf").expanduser())
    os.environ["LOCAL_AI_VOICE_DIR"] = str(Path(os.environ.get("LOCAL_AI_VOICE_DIR") or config.data_dir / "voice").expanduser())
    os.environ["LOCAL_AI_VOICES"] = str(config.voices)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def main() -> None:
    env_file = configmod.load_env_file()
    config = configmod.Config.from_env()
    prepare_env(config)
    token = config.token or voicehttp.load_token(config.data_dir, log)
    log(f"設定: {env_file or '.env 無し(環境変数だけ)'}、モデルの載せ方 {config.mode}、データ {config.data_dir}")
    app = App(config)
    listener = Listener(app, make_handler(app, token))
    listener.try_bind()
    if not listener.servers:
        sys.exit(f"どのアドレスでも待ち受けられない: {', '.join(config.hosts)}:{config.port}")
    # keep のときは、App の見回り(_maintain)が、すぐに worker を起こし始める
    try:
        listener.run()
    except KeyboardInterrupt:
        listener.shutdown()


if __name__ == "__main__":
    main()

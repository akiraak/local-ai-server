#!/usr/bin/env python3
"""local-ai-server の窓口。ローカルの AI モデル(いまは STT、TTS、画像から文字を起こす OCR)を、HTTP の API で出す。

窓口は標準のライブラリだけで動く。GPU を使うのは、子のプロセスの worker(文字にする `models/stt/`、読み上げる `models/tts/`、
流れてくる音を文字にする `models/live/`、画像から文字を起こす `models/ocr/`(YomiToku)と `models/ocr-glm/`(GLM-OCR))。
worker とは 1 行ずつの JSON でやり取りする(`localai/worker.py`)。設定は環境変数(`localai/config.py` の表)。

    python3 server.py                     # .env と環境変数のとおりに待ち受ける(既定 127.0.0.1:3041)
    LOCAL_AI_PORT=3044 python3 server.py  # 試すとき

API(`/health` のほかは `Authorization: Bearer <鍵>` が要る):

- `GET  /health`: 動いているか。`{"ok": true}`。鍵は要らない(中身は返さない)。
- `GET  /api/status`: モデルの載せ方(`mode`)、OCR のモデル(`ocrModels`。名前 → `{"worker", "installed", "onDemand", "default"}`。worker の様子は `workers` の同じ名前)、`off` のわけ(`offReason`。手で降ろしたときは null)、待ち受けているアドレス、
  worker の様子、流れてくる音の文字起こし(`live`。`{"connected": 1 本でもつながっているか, "count": 本数, "max": 上限, "sessions": [つなぎ 1 本ずつの、`localai/listen.py` の `LiveSession.status`(古い順)]}`)、ゲームの見張り(`game`。`{"watch": false}` か、`localai/games.py` の `GameWatcher.status`)。
- `POST /api/mode` `{"mode": "keep" | "idle" | "off"}`: モデルの載せ方を変える(起こし直すと `LOCAL_AI_MODE` に戻る)。
  `off` は、worker を終わらせて GPU のメモリを空け、頼みを断る(503)。ほかで GPU を使うとき(ゲームなど)に。
  `keep` は、worker を起こして、ずっと載せておく。`idle` は、頼まれたときに起こし、`LOCAL_AI_IDLE_SECONDS` 秒使われなければ降ろす。
  ゲームの見張り(`LOCAL_AI_GAME_WATCH`)が入っていると、ゲームが始まったら自動で `off` にし、終わったら戻す(`localai/games.py`)。
  `off` のあいだに断るときの 503 の文には、わけ(「ゲーム中: 名前」など)が入る。
- `GET  /api/voices`: 読み上げの声の一覧と、既定の声。
- `POST /api/ocr[?model=<名前>]`: 本文が画像のファイルの中身(PNG、JPEG など。`OCR_MAX_BYTES` まで。HEIC は受けない)。画像から文字を起こす。
  `model` で読むモデルを選ぶ(`OCR_MODELS` の名前。`yomitoku`、`glm-ocr`)。付けなければ `yomitoku`。
  `{"text", "markdown", "width", "height", "modelSeconds", "model", "truncated"}`。`text` は飾りの無い文字(段落は空の行で区切り、表の欄はタブ)、
  `markdown` は見出しと表のある Markdown。`model` は読んだモデルの名前。`truncated` は、出す長さの上限か、同じ行の繰り返しで、
  途中で打ち切ったか(GLM-OCR だけ。YomiToku はいつも false)。中身の決まりは、YomiToku が `localai/ocr.py`、GLM-OCR が `localai/ocr_glm.py` の頭。
  知らない名前、知らないクエリ、画像が開けない、大きすぎる、空は 400。`off` のあいだ、入れていないモデル(環境が無い)、worker を起こせないときは 503。
  モデルごとに 1 度に 1 枚ずつ読む(ほかの頼みは待つ)。
  載せ方: `yomitoku` は `mode` に従う。`glm-ocr` はたまにしか使わないので、`keep` のときも、頼まれたときに起こし、
  `LOCAL_AI_IDLE_SECONDS` 秒使われなければ降ろす(`on_demand`)。`off` では、どれも降ろして断る。
- 声の口(`/api/voice`、`/api/warmup`、`/api/transcribe`、`/api/speak`、`/api/speak-stream`): `localai/voicehttp.py` の頭。
- `GET  /api/listen`(WebSocket): 流れてくる音を、その場で文字にする。送るもの、返るものは `localai/listen.py` の頭。
  クエリで worker の数字を変えられる(`LIVE_OPTIONS` の名前。例: `?lang=ja&partial-langs=en,ja`)。
  つなぎ 1 つにつき worker を 1 つ起こす(GPU のメモリ約 1.3 GB をつなぎのあいだだけ)。同時に `LOCAL_AI_LIVE_MAX` 本(既定 4)まで
  つなげる(いくつもの PC から。2026-12-01)。上限を超えたつなぎは断る(503)。`off` のあいだは断る(503)。ただし、ゲームの見張りが `off` にしたときは、
  続ける(`LOCAL_AI_GAME_KEEP_LIVE=0` で止める)。つないでいる最中に止めるときは、わけを `error` の行で送って閉じる。

頼み方と返りの形は、ここと `localai/voicehttp.py` の頭にだけ書く(`README.md` には写さない)。
"""

from __future__ import annotations

import base64
import json
import math
import os
import sys
import threading
import time
import re
import socketserver
import urllib.parse
from http.server import ThreadingHTTPServer
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from localai import config as configmod  # noqa: E402
from localai import games, listen, voice, voicehttp, websocket, worker  # noqa: E402

#: worker の用意を待つ長さ(秒)。読み上げは 10〜16 秒(初めてのときは重みを読むのでもっと)。
READY_TIMEOUT = 300
#: `keep` のとき、止まっている worker を起こし直すかを見る間隔(秒)。起こせなかったら、間隔を倍にしていく(上限 `RETRY_MAX`)。
MAINTAIN_INTERVAL = 15.0
RETRY_MAX = 600.0
#: 待ち受けられなかったアドレスを、もう一度試す間隔(秒)。起きた直後は、Wi-Fi のアドレスがまだ無いことがある。
BIND_RETRY = 30.0
#: `/api/ocr` で受ける画像の大きさの上限(バイト)。iPhone の写真は数 MB。
OCR_MAX_BYTES = 20_000_000


@dataclass(frozen=True)
class OcrModel:
    """`/api/ocr` で選べるモデル。worker は `models/<worker>/run.sh`、Python の環境は `<DATA_DIR>/venv-<worker>`。"""

    name: str
    worker: str
    #: 返事を待つ長さ(秒)。
    timeout: float
    #: `keep` のときも、頼まれたときに起こし、使われなければ降ろすか。
    on_demand: bool = False


#: `/api/ocr` で選べるモデル。始めのものが既定。
#: YomiToku は titan で 1 枚 0.2〜1.6 秒。GLM-OCR は 1 枚 2〜33 秒(字が多いほど長い。出す長さの上限まで出しても収まる長さにする)。
OCR_MODELS = (
    OcrModel("yomitoku", "ocr", 120),
    OcrModel("glm-ocr", "ocr-glm", 600, on_demand=True),
)
#: `/api/listen` のクエリで変えられる、live の worker の数字(名前は `models/live/worker.py` の引数と同じ。中身はそちらの説明)。
LIVE_OPTIONS = ("lang", "idle-flush", "partial-every", "partial-pause", "partial-langs", "partial-min-prob")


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
    worker.print_log(text)  # 行が混ざらないように、worker の部品と同じ書き方(lock)を使う


class ModelWorker(worker.Worker):
    """`off` のときは起こさない worker。"""

    disabled = False
    #: 降ろしてあるわけ(ゲームの見張りが降ろしたときなど)。断る文に入れる。
    off_reason: str | None = None
    #: `keep` のときも、頼まれたときに起こし、使われなければ降ろすか(`OcrModel.on_demand`)。
    on_demand = False

    def _ensure(self) -> None:
        if self.disabled and (self.proc is None or self.proc.poll() is not None):
            why = f"。{self.off_reason}" if self.off_reason else ""
            raise RuntimeError(f"モデルを降ろしてある(mode が off{why})。POST /api/mode で keep か idle にする")
        super()._ensure()

    def warmup(self) -> None:
        """`off` のあいだは、先に起こす頼み(`/api/warmup`)が来ても、起こしに行かない。

        行くと、起こせなかったログが頼みのたびに出る(アプリは使いそうなあいだ 1 秒ごとに頼む。2026-11-29、ゲーム中に 1 秒に 2 行出ていた)。
        """
        if self.disabled:
            return
        super().warmup()

    def stop(self) -> None:
        """いまの頼みが済むのを待って、終わらせる。"""
        with self.lock:
            if self.proc is not None:
                self.log(f"{self.name} の worker を終わらせる")
            self._stop()


class App(voice.Voice):
    log = staticmethod(log)

    def __init__(self, config: configmod.Config, stt_argv: list[str] | None = None, tts_argv: list[str] | None = None,
                 live_argv: list[str] | None = None, ocr_argvs: dict[str, list[str]] | None = None):
        self.config = config
        self.live_argv = live_argv or [str(HERE / "models" / "live" / "run.sh"), "--model", config.stt_model]
        self.live: set[listen.LiveSession] = set()  # いまの、流れてくる音の文字起こしのつなぎ
        self.live_claims = 0  # 上限の内と確かめて、握手をしているところのつなぎの数(`claim_live`)
        self.live_lock = threading.Lock()
        self.hosts: dict[str, str] = {h: "waiting" for h in config.hosts}  # アドレス → listening / waiting(まだ待ち受けられない)
        self.mode_lock = threading.Lock()
        self.retry: dict[str, tuple[float, int]] = {}  # worker の名前 → (次に起こしてよい時刻, 続けて起こせなかった数)
        stt = ModelWorker("stt", stt_argv or [str(HERE / "models" / "stt" / "run.sh"), "--model", config.stt_model], config.idle_seconds, log=log, ready_timeout=READY_TIMEOUT)
        tts = ModelWorker("tts", tts_argv or [str(HERE / "models" / "tts" / "run.sh"), "--voice", config.voice], config.idle_seconds, log=log, ready_timeout=READY_TIMEOUT)
        self.init_voice(stt, tts)
        self.ocr_models = {m.name: m for m in OCR_MODELS}
        self.ocrs: dict[str, ModelWorker] = {}  # モデルの名前 → worker
        for m in OCR_MODELS:
            argv = (ocr_argvs or {}).get(m.name) or [str(HERE / "models" / m.worker / "run.sh")]
            w = ModelWorker(m.worker, argv, config.idle_seconds, log=log, ready_timeout=READY_TIMEOUT)
            w.on_demand = m.on_demand
            self.ocrs[m.name] = w
        self.ocr = self.ocrs[OCR_MODELS[0].name]  # 既定のモデルの worker
        self.game: games.GameWatcher | None = None  # ゲームの見張り(入れていなければ None。main が入れる)
        self.off_reason: str | None = None
        self.mode = ""
        self.set_mode(config.mode, start=False)
        threading.Thread(target=self._maintain, daemon=True).start()

    # ---- モデルの載せ方 ----

    def set_mode(self, mode: str, start: bool = True, reason: str | None = None) -> None:
        """載せ方を変える。`reason` は `off` にするわけ(ゲームの見張りが渡す。手で変えたときは None)。"""
        if mode not in configmod.MODES:
            raise ValueError(f"mode は {' / '.join(configmod.MODES)} のどれか: {mode}")
        with self.mode_lock:
            old, self.mode = self.mode, mode
            self.off_reason = reason if mode == "off" else None
            for w in self.model_workers():
                w.disabled = mode == "off"
                w.off_reason = self.off_reason
                w.idle_seconds = math.inf if mode == "keep" and not w.on_demand else self.config.idle_seconds
            self.retry.clear()
            if old != mode:
                log(f"モデルの載せ方: {old or '(はじめ)'} → {mode}" + (f"({reason})" if reason else ""))
            if mode == "off":
                for w in self.model_workers():
                    w.stop()
            refused = self.live_refused()
        if refused:
            self.stop_live(refused)
        if mode == "keep" and start:
            for w in self.kept_workers():
                threading.Thread(target=w.warmup, daemon=True).start()

    def model_workers(self) -> tuple[ModelWorker, ...]:
        """載せ方(mode)に従う worker。live の worker は、つなぎごとに起こすので入らない。"""
        return (self.stt, self.tts, *self.ocrs.values())

    def kept_workers(self) -> tuple[ModelWorker, ...]:
        """`keep` のときに、起こして載せておく worker(`on_demand` でないもの)。"""
        return tuple(w for w in self.model_workers() if not w.on_demand)

    # ---- 画像から文字を起こす ----

    def ocr_installed(self, model: OcrModel) -> bool:
        """そのモデルの Python の環境があるか(`setup.sh` で作ったか)。"""
        return (self.config.data_dir / f"venv-{model.worker}" / "bin" / "python").exists()

    def ocr_model(self, query: str) -> OcrModel:
        """`/api/ocr` のクエリから、読むモデルを選ぶ。知らない名前は `ValueError`。"""
        name = OCR_MODELS[0].name
        for key, values in urllib.parse.parse_qs(query, keep_blank_values=True).items():
            if key != "model":
                raise ValueError(f"知らない名前: {key}(model だけ)")
            name = values[-1]
        if name not in self.ocr_models:
            raise ValueError(f"知らないモデル: {name!r}({', '.join(self.ocr_models)} のどれか)")
        return self.ocr_models[name]

    def read_image(self, image: bytes, model: OcrModel | None = None) -> dict:
        """画像を読む。worker が読めなかったら `ValueError`、入れていない、起こせない、降ろしてあるは `RuntimeError`。"""
        model = model or OCR_MODELS[0]
        if not self.ocr_installed(model):
            raise RuntimeError(f"{model.name} は入っていない(環境が無い: venv-{model.worker})。setup.sh で入れる")
        row = self.ocrs[model.name].request({"image": base64.b64encode(image).decode("ascii")}, timeout=model.timeout)
        cut = "、打ち切った" if row.get("truncated") else ""
        log(f"画像を読んだ({model.name}): {row.get('width')}×{row.get('height')} を {row.get('model_seconds')} 秒、{len(row.get('text') or '')} 文字{cut}")
        return {"text": row.get("text", ""), "markdown": row.get("markdown", ""), "width": row.get("width"), "height": row.get("height"),
                "modelSeconds": row.get("model_seconds"), "model": model.name, "truncated": bool(row.get("truncated"))}

    # ---- 流れてくる音の文字起こし ----

    def live_refused(self) -> str | None:
        """いま文字起こしのつなぎを断るなら、そのわけ。受けるなら None。"""
        if self.mode != "off":
            return None
        if self.off_reason and self.config.game_keep_live:  # ゲームの見張りが降ろした(わけがあるのは、そのときだけ)
            return None
        why = f"。{self.off_reason}" if self.off_reason else ""
        return f"モデルを降ろしてある(mode が off{why})。POST /api/mode で keep か idle にする"

    def claim_live(self) -> str | None:
        """新しいつなぎの席を取る。上限(`live_max`)を超えるなら、断るわけ。取ったら、`start_live` か `release_live` を必ず呼ぶ。"""
        with self.live_lock:
            if len(self.live) + self.live_claims >= self.config.live_max:
                return f"文字起こしのつなぎが上限({self.config.live_max} 本)。ほかのつなぎが終わってからつなぐ(上限は LOCAL_AI_LIVE_MAX)"
            self.live_claims += 1
        return None

    def release_live(self) -> None:
        """取った席を返す(握手を済ませられなかったとき)。"""
        with self.live_lock:
            self.live_claims -= 1

    def start_live(self, session: listen.LiveSession) -> int:
        """取った席で、つなぎを始める。いまの本数を返す。"""
        with self.live_lock:
            self.live_claims -= 1
            self.live.add(session)
            return len(self.live)

    def end_live(self, session: listen.LiveSession) -> int:
        """つなぎを抜く。残りの本数を返す。"""
        with self.live_lock:
            self.live.discard(session)
            return len(self.live)

    def stop_live(self, why: str) -> None:
        """つなぎを全部止める。"""
        with self.live_lock:
            sessions = list(self.live)
        for session in sessions:
            session.stop(why)

    def live_status(self) -> dict:
        with self.live_lock:
            sessions = sorted(self.live, key=lambda s: s.started)
        return {"connected": bool(sessions), "count": len(sessions), "max": self.config.live_max,
                "sessions": [s.status() for s in sessions]}

    def live_argv_for(self, query: str) -> list[str]:
        """クエリ(`LIVE_OPTIONS` の名前)を、worker の引数にする。知らない名前、おかしな値は `ValueError`。"""
        argv = list(self.live_argv)
        for name, values in urllib.parse.parse_qs(query, keep_blank_values=True).items():
            if name not in LIVE_OPTIONS:
                raise ValueError(f"知らない名前: {name}({', '.join(LIVE_OPTIONS)} のどれか)")
            value = values[-1]
            if not re.fullmatch(r"[A-Za-z0-9.,]{1,40}", value):
                raise ValueError(f"{name} の値の書き方が違う: {value!r}")
            argv += [f"--{name}", value]
        return argv

    def _maintain(self) -> None:
        """`keep` のとき、止まっている worker(はじめ、落ちたあと)を起こす。起こせなければ、間を空けて試し直す。"""
        while True:
            if self.mode == "keep":
                for w in self.kept_workers():
                    self._keep_up(w)
            for w in self.ocrs.values():  # 声の worker は voice.Voice._reap が降ろす
                w.stop_if_idle()
            time.sleep(MAINTAIN_INTERVAL)

    def _keep_up(self, w: ModelWorker) -> None:
        if w.status()["state"] != "stopped" or w.busy():
            self.retry.pop(w.name, None)
            return
        due, failures = self.retry.get(w.name, (0.0, 0))
        if time.monotonic() < due or self.mode != "keep":  # 見回りのあいだに off にされていたら起こさない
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
            "offReason": self.off_reason,
            "game": self.game.status() if self.game else {"watch": False},
            "idleSeconds": self.config.idle_seconds,
            "hosts": dict(self.hosts),
            "port": self.config.port,
            "workers": dict(self.voice_status(), **{self.ocrs[m.name].name: self.ocrs[m.name].status() for m in OCR_MODELS}),
            "ocrModels": {m.name: {"worker": m.worker, "installed": self.ocr_installed(m), "onDemand": m.on_demand, "default": m is OCR_MODELS[0]}
                          for m in OCR_MODELS},
            "live": self.live_status(),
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
            if path == "/api/listen":
                self.listen(self.path.partition("?")[2])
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
            if path == "/api/ocr":
                self.ocr(query)
                return
            if self.voice_post(path, query):
                return
            self.reply(404, {"error": "無い"})

        def ocr(self, query: str) -> None:
            try:
                image = self.body(OCR_MAX_BYTES)
                model = app.ocr_model(query)
                if not image:
                    raise ValueError("画像が空")
                self.reply(200, app.read_image(image, model))
            except ValueError as e:
                self.reply(400, {"error": str(e)})
            except (RuntimeError, OSError) as e:
                self.reply(503, {"error": str(e)})

        def listen(self, query: str) -> None:
            """`/api/listen`: WebSocket の握手をして、つなぎが終わるまで、文字起こしを受け持つ。"""
            key = self.headers.get("Sec-WebSocket-Key", "")
            if "websocket" not in self.headers.get("Upgrade", "").lower() or not key:
                self.reply(426, {"error": "WebSocket でつなぐ(Upgrade: websocket)"})
                return
            try:
                argv = app.live_argv_for(query)
            except ValueError as e:
                self.reply(400, {"error": str(e)})
                return
            refused = app.live_refused() or app.claim_live()
            if refused:
                self.reply(503, {"error": refused})
                return
            peer = self.client_address[0]
            try:
                self.close_connection = True
                self.protocol_version = "HTTP/1.1"  # WebSocket の握手は HTTP/1.1 で答える(標準の既定は 1.0)
                self.send_response(101)
                self.send_header("Upgrade", "websocket")
                self.send_header("Connection", "Upgrade")
                self.send_header("Sec-WebSocket-Accept", websocket.accept_key(key))
                self.end_headers()
                self.wfile.flush()
            except BaseException:
                app.release_live()
                raise
            conn = websocket.Connection(self.rfile, self.wfile)
            session = listen.LiveSession(conn, argv, log=app.log, sock=self.connection, peer=peer)
            count = app.start_live(session)
            app.log(f"文字起こしのつなぎ: 始まり({peer}、{count} 本目)")
            refused = app.live_refused()  # 確かめてから受けるまでのあいだに off にされていたら
            if refused:
                session.stop(refused)
            try:
                session.run()
            finally:
                left = app.end_live(session)
                app.log(f"文字起こしのつなぎ: 終わり({peer}、音 {session.bytes_in / 32000:.0f} 秒、残り {left} 本)")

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
    if config.game_watch:
        probe = games.WindowsProbe(config.game_processes, steam=config.game_steam, ignore_steam_apps=config.game_ignore_steam_apps)
        app.game = games.GameWatcher(app, probe, poll=config.game_poll, grace=config.game_grace, log=log)
        log(f"ゲームを見張る(Steam {'見る' if config.game_steam else '見ない'}、名前を挙げたもの {', '.join(config.game_processes) or '無し'}、"
            f"{config.game_poll:.0f} 秒ごと、終わってから {config.game_grace:.0f} 秒で戻す)")
        threading.Thread(target=app.game.run, daemon=True).start()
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

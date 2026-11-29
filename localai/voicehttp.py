"""声の口(文字にする、読み上げる)を持つ HTTP のサーバの、共通の部分。標準のライブラリだけで動く。

2026-11-27 に、2 つ目の使い手(`spark-ai-lab/apps/voice-chat/server/`)が出たので、`spark-ai-lab/apps/pm-voice/server/server.py` の `Handler` から移した。

使い方: サーバが `VoiceHandler` を継いだクラスを作り、`app`(`voice.Voice` を継いだもの)と `token`(サーバの鍵)を入れる。
`do_GET` と `do_POST` は継いだ側が書き、はじめに `authorized()` を確かめ、声の口は `voice_get(path)`、`voice_post(path, query)` に渡す
(扱ったら真を返す)。

声の口(どれも `Authorization: Bearer <鍵>` が要る):

- `GET  /api/voice`: 声の worker の様子。
- `POST /api/warmup` `{"seconds"?}`: 声の worker を先に起こし、`seconds` 秒(省くと 15)GPU を起こしておく(待たずに返る)。
- `POST /api/transcribe?lang=auto|<言語の 2 文字>`(`ja`、`en` など。省くと `auto`): 本文が録った音(WAV、m4a など)。`{"text", "lang", "audioSeconds", "modelSeconds", "segments"}`。
- `POST /api/speak` `{"text", "lang"?, "voice"?, "trim_head"?}`: 読み上げた音(`audio/wav`)。
- `POST /api/speak-stream` `{"text", "lang"?, "voice"?, "timing"?, "chunks"?}`: 文字をまるごと受け取り、読み上げた音を、できた順に 1 行ずつの JSON
  (`application/x-ndjson`)で流す。行の形は `voice.Voice.speak_stream`。長さは先に言わない。`last` が真の行、`end` の行、`error` の行の
  どれかのあと、サーバがつなぎを閉じる。アプリがつなぎを切れば、サーバは次の区切りを作らない。
  `chunks` が真なら、区切りの音を、作りながら 0.6 秒ほどの音ごとに返す(`last` はいつも偽で、終わりに `end`)。最初の音が早い。
  `timing` は分け方の数字(`speechparts.Timing` の名前と値。省いた名前は既定)。呼ぶアプリが、自分の分け方を使うときに渡す。
"""

from __future__ import annotations

import base64
import json
import re
import secrets
import select
import socket
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from . import speechparts


def load_token(data_dir: Path, log=None) -> str:
    """サーバの鍵(`<data_dir>/token`)。無ければ作る。"""
    path = data_dir / "token"
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(32) + "\n")
        path.chmod(0o600)
        if log:
            log(f"鍵を作った: {path}")
    return path.read_text().strip()


class VoiceHandler(BaseHTTPRequestHandler):
    #: `voice.Voice` を継いだもの。継いだクラスに入れる。
    app = None
    #: サーバの鍵。継いだクラスに入れる。
    token = ""

    def log_message(self, *args) -> None:
        pass

    def reply_bytes(self, code: int, data: bytes, content_type: str, headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(data)

    def body(self, limit: int) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > limit:
            raise ValueError(f"大きすぎる({length} バイト。{limit} バイトまで)")
        return self.rfile.read(length)

    def reply(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self) -> bool:
        given = self.headers.get("Authorization", "")
        if secrets.compare_digest(given, f"Bearer {self.token}"):
            return True
        self.reply(401, {"error": "鍵が違う"})
        return False

    def voice_get(self, path: str) -> bool:
        if path == "/api/voice":
            self.reply(200, self.app.voice_status())
            return True
        return False

    def voice_post(self, path: str, query: str) -> bool:
        if path == "/api/warmup":
            try:
                body = json.loads(self.body(10_000) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("本文は JSON のオブジェクト")
                self.app.warmup(body.get("seconds"))
            except ValueError as e:  # 壊れた JSON(JSONDecodeError)も
                self.reply(400, {"error": str(e)})
                return True
            self.reply(200, self.app.voice_status())
            return True
        if path in ("/api/transcribe", "/api/speak"):
            self.voice(path, query)
            return True
        if path == "/api/speak-stream":
            self.speak_stream()
            return True
        return False

    def voice(self, path: str, query: str) -> None:
        app = self.app
        try:
            if path == "/api/transcribe":
                lang = (urllib.parse.parse_qs(query).get("lang") or ["auto"])[0]
                if not re.fullmatch(r"auto|[a-z]{2}", lang):
                    raise ValueError(f"言語の書き方が違う: {lang}")
                # 頼みの頭が届いたときに GPU を起こし始めても、間に合わない: Cloudflare Tunnel を通ると、本文(録った音)は
                # 頭と同時に届く(受け取るのに 0.00〜0.01 秒)。先に起こす計算のぶん、かえって 0.1 秒ほど遅くなった
                # (2026-11-26、titan で)。話す前に起こすのは、アプリの側の `warmup` でする。
                audio = self.body(app.settings.audio_max_bytes)
                if not audio:
                    raise ValueError("音が空")
                self.reply(200, app.transcribe(audio, lang))
                return
            body = json.loads(self.body(100_000) or b"{}")
            row = app.speak(str(body.get("text") or ""), body.get("lang"), body.get("voice"), trim_head=body.get("trim_head") is True)
            self.reply_bytes(200, base64.b64decode(row["wav"]), "audio/wav", {
                "X-Audio-Seconds": row.get("audio_seconds"), "X-Synth-Seconds": row.get("synth_seconds"),
                "X-Voice": row.get("voice"), "X-Capped": int(bool(row.get("capped"))), "X-Trimmed-Seconds": row.get("trimmed_seconds") or 0,
                "X-Prepared": int(bool(row.get("prepared"))),
            })
        except ValueError as e:
            self.reply(400, {"error": str(e)})
        except (RuntimeError, OSError) as e:
            self.reply(503, {"error": str(e)})

    def client_gone(self) -> bool:
        """相手がつなぎを閉じたか(頼みを送り終えたあとは、相手からは何も来ないはず。読めるのに空なら、閉じている)。"""
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True

    def speak_stream(self) -> None:
        """読み上げた音を、区切りごとに 1 行ずつ(JSON)流す。長さを先に言わず、流し終えたらつなぎを閉じる。"""
        app = self.app
        try:
            body = json.loads(self.body(100_000) or b"{}")
            lang, voice = body.get("lang"), body.get("voice")
            timing = speechparts.timing_from(body.get("timing"))
            chunks = body.get("chunks", False)
            if not isinstance(chunks, bool):
                raise ValueError(f"chunks は true か false: {chunks!r}")
            rows = app.speak_stream(str(body.get("text") or ""), lang if isinstance(lang, str) else None, voice if isinstance(voice, str) else None, timing, chunks=chunks)
            first = next(rows)  # 分けるところまで。文字が空なら、ここで ValueError
        except ValueError as e:
            self.reply(400, {"error": str(e)})
            return
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            row = first
            while row is not None:
                self.wfile.write(json.dumps(row, ensure_ascii=False).encode() + b"\n")
                self.wfile.flush()
                more = row["type"] == "start" or (row["type"] == "audio" and not row["last"])  # chunks のときは end まで
                if more and self.client_gone():
                    app.log(f"順に読み上げる: 相手がつなぎを切った({row.get('part', 0)}/{row['parts']} つ目のあと)。残りは作らない")
                    break
                row = next(rows, None)
        except OSError as e:
            app.log(f"順に読み上げる: 送れなかった(相手がつなぎを切った): {e}")
        finally:
            rows.close()

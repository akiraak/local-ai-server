#!/usr/bin/env python3
"""voice.py、voicehttp.py、worker.py の試し。どのマシンでも動く(標準のライブラリだけ。worker は偽物)。

    python3 test_voice.py

細かい試し(作った音を取っておく、GPU を起こしておく、など)は、使う側の `apps/pm-voice/server/test_server.py` にある
(pm-voice のサーバの `App` が `Voice` を継ぐ)。ここは、使う側を通さない呼び方(既定の分け方、HTTP の口)を試す。
"""

from __future__ import annotations

import base64
import http.client
import json
import sys
import tempfile
import textwrap
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from localai import voice, voicehttp  # noqa: E402
from localai.worker import Worker  # noqa: E402

FAKE_WORKER = textwrap.dedent('''
    import base64, json, sys
    print(json.dumps({"type": "ready", "model": "fake"}), flush=True)
    for line in sys.stdin:
        req = json.loads(line)
        if req.get("type") == "wake":
            print(json.dumps({"type": "awake", "id": req["id"]}), flush=True)
        elif "audio" in req:
            n = len(base64.b64decode(req["audio"]))
            print(json.dumps({"type": "text", "id": req["id"], "text": f"{n} バイト", "lang": "ja", "audio_seconds": 1.0, "model_seconds": 0.1, "segments": 1}), flush=True)
        else:
            wav = base64.b64encode(("音:" + req["text"]).encode()).decode()
            print(json.dumps({"type": "audio", "id": req["id"], "wav": wav, "audio_seconds": 1.0, "synth_seconds": 0.1, "voice": "fake",
                              "trimmed_seconds": 0.4 if req.get("trim_head") else 0}), flush=True)
''')


class App(voice.Voice):
    log = staticmethod(lambda text: None)


class Handler(voicehttp.VoiceHandler):
    def do_GET(self) -> None:
        if self.authorized() and not self.voice_get(self.path):
            self.reply(404, {"error": "無い"})

    def do_POST(self) -> None:
        if not self.authorized():
            return
        path, _, query = self.path.partition("?")
        if not self.voice_post(path, query):
            self.reply(404, {"error": "無い"})


class VoiceOverHttp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        script = Path(self.tmp.name) / "fake.py"
        script.write_text(FAKE_WORKER)
        quiet = {"log": lambda text: None}
        self.app = App()
        self.app.init_voice(Worker("stt", [sys.executable, str(script)], 600, **quiet), Worker("tts", [sys.executable, str(script)], 600, **quiet))

        class H(Handler):
            app, token = self.app, "kagi"

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        for w in (self.app.stt, self.app.tts):
            w._stop()
        self.tmp.cleanup()

    def call(self, method: str, path: str, body: bytes | None = None, token: str = "kagi") -> tuple[int, dict, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
        conn.request(method, path, body=body, headers={"Authorization": f"Bearer {token}"})
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, dict(r.getheaders()), data

    def test_wrong_token(self):
        status, _, data = self.call("GET", "/api/voice", token="chigau")
        self.assertEqual(status, 401)

    def test_voice_status_and_unknown_path(self):
        status, _, data = self.call("GET", "/api/voice")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["stt"]["state"], "stopped")
        self.assertEqual(self.call("GET", "/api/none")[0], 404)
        self.assertEqual(self.call("POST", "/api/none", b"{}")[0], 404)

    def test_transcribe(self):
        status, _, data = self.call("POST", "/api/transcribe?lang=ja", b"12345")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["text"], "5 バイト")
        self.assertEqual(self.call("POST", "/api/transcribe?lang=japanese", b"1")[0], 400)
        self.assertEqual(self.call("POST", "/api/transcribe", b"")[0], 400)

    def test_speak_returns_wav_and_keeps_it(self):
        body = json.dumps({"text": "こんにちは。"}).encode()
        status, headers, data = self.call("POST", "/api/speak", body)
        self.assertEqual((status, data.decode()), (200, "音:こんにちは。"))
        self.assertEqual((headers["X-Prepared"], headers["X-Trimmed-Seconds"]), ("0", "0"))
        self.assertEqual(self.call("POST", "/api/speak", body)[1]["X-Prepared"], "1")
        self.assertEqual(self.call("POST", "/api/speak", json.dumps({"text": ""}).encode())[0], 400)
        self.assertEqual(self.call("POST", "/api/speak", json.dumps({"text": "あ" * 301}).encode())[0], 400)

    def test_speak_stream_splits_with_the_default_rule(self):
        text = "## 見出し\n\nこんにちは。今日はいい天気ですね。\n\n| 表 | は |\n\nHello there."
        status, headers, data = self.call("POST", "/api/speak-stream", json.dumps({"text": text}).encode())
        self.assertEqual(status, 200)
        rows = [json.loads(line) for line in data.decode().splitlines()]
        self.assertEqual(rows[0]["type"], "start")
        self.assertEqual(rows[0]["speech"], self.app.speech_parts(text))
        audio = rows[1:]
        self.assertEqual([r["type"] for r in audio], ["audio"] * rows[0]["parts"])
        self.assertTrue(audio[-1]["last"])
        self.assertEqual([r["trimmed_seconds"] for r in audio], [0.4] + [0] * (len(audio) - 1))  # 頭の無音を切るのは 1 つ目だけ
        spoken = "".join(base64.b64decode(r["wav"]).decode() for r in audio)
        self.assertIn("見出し", spoken)
        self.assertIn("(表は画面で)", spoken)
        self.assertNotIn("|", spoken)
        self.assertEqual({r["lang"] for r in audio}, {"ja", "en"})

    def test_warmup_starts_both_workers(self):
        status, _, data = self.call("POST", "/api/warmup", b"{}")
        self.assertEqual(status, 200)
        self.assertGreater(json.loads(data)["awakeSeconds"], 0)
        for w in (self.app.stt, self.app.tts):
            w.warmup()  # 起こしている最中なら、済むまで待つ
            self.assertEqual(w.status()["state"], "ready")


class Token(unittest.TestCase):
    def test_token_is_made_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = voicehttp.load_token(Path(tmp) / "data")
            self.assertGreater(len(first), 20)
            self.assertEqual(voicehttp.load_token(Path(tmp) / "data"), first)
            self.assertEqual((Path(tmp) / "data" / "token").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()

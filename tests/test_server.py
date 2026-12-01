#!/usr/bin/env python3
"""窓口(`server.py`)と設定(`localai/config.py`)の試し。どのマシンでも動く(標準のライブラリだけ。worker は偽物)。

    python3 tests/test_server.py
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import socket
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from localai import config as configmod  # noqa: E402
from localai import speechparts  # noqa: E402

FAKE_WORKER = textwrap.dedent('''
    import base64, json, sys, time
    print(json.dumps({"type": "ready", "model": "fake"}), flush=True)
    for line in sys.stdin:
        req = json.loads(line)
        if req.get("type") == "wake":
            print(json.dumps({"type": "awake", "id": req["id"]}), flush=True)
        elif req.get("stream"):
            # 細かく返す頼み: 音を 3 つ(「遅」があれば 0.3 秒ずつかけて)、終わりに end。「壊」があれば、1 つ返して error
            for k in range(1, 4):
                time.sleep(0.3 if "遅" in req["text"] else 0.01)
                wav = base64.b64encode(f"音:{req['text']}:{k}{':trim' if req.get('trim_head') else ''}".encode()).decode()
                print(json.dumps({"type": "audio", "id": req["id"], "chunk": k, "last": False, "wav": wav, "audio_seconds": 0.64, "voice": "fake"}), flush=True)
                if "壊" in req["text"]:
                    print(json.dumps({"type": "error", "id": req["id"], "message": "壊れた"}), flush=True)
                    break
            else:
                print(json.dumps({"type": "end", "id": req["id"], "chunks": 3}), flush=True)
        elif "image" in req:
            data = base64.b64decode(req["image"])
            if data == b"broken":
                print(json.dumps({"type": "error", "id": req["id"], "message": "画像として開けない"}), flush=True)
            else:
                # 「long」は、打ち切った(GLM-OCR の worker の truncated)
                print(json.dumps({"type": "text", "id": req["id"], "text": f"{len(data)} バイトの画像", "markdown": "\\# 見出し",
                                  "width": 4, "height": 3, "model_seconds": 0.2, "truncated": data == b"long"}), flush=True)
        elif "audio" in req:
            n = len(base64.b64decode(req["audio"]))
            print(json.dumps({"type": "text", "id": req["id"], "text": f"{n} バイト", "lang": "ja", "audio_seconds": 1.0, "model_seconds": 0.1, "segments": 1}), flush=True)
        else:
            wav = base64.b64encode(("音:" + req["text"]).encode()).decode()
            print(json.dumps({"type": "audio", "id": req["id"], "wav": wav, "audio_seconds": 1.0, "synth_seconds": 0.1, "voice": "fake"}), flush=True)
''')


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(check, seconds: float = 10) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


class Settings(unittest.TestCase):
    def test_defaults(self):
        c = configmod.Config.from_env({})
        self.assertEqual((c.hosts, c.port, c.mode, c.token), (["127.0.0.1"], 3041, "keep", None))

    def test_values_from_env(self):
        c = configmod.Config.from_env({
            "LOCAL_AI_HOSTS": "127.0.0.1, 192.168.1.10,", "LOCAL_AI_PORT": "3044", "LOCAL_AI_MODE": "IDLE",
            "LOCAL_AI_IDLE_SECONDS": "30", "LOCAL_AI_TOKEN": " abc ", "LOCAL_AI_DATA_DIR": "~/x",
        })
        self.assertEqual((c.hosts, c.port, c.mode, c.idle_seconds, c.token), (["127.0.0.1", "192.168.1.10"], 3044, "idle", 30.0, "abc"))
        self.assertEqual(c.data_dir, Path("~/x").expanduser())

    def test_wrong_mode(self):
        with self.assertRaises(ValueError):
            configmod.Config.from_env({"LOCAL_AI_MODE": "always"})

    def test_env_file_does_not_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text('# メモ\nLOCAL_AI_TEST_A="from file"\nexport LOCAL_AI_TEST_B=2\nLOCAL_AI_TEST_C=3\n\nnot a line\n')
            with mock.patch.dict(os.environ, {"LOCAL_AI_TEST_C": "env"}):
                self.assertEqual(configmod.load_env_file(path), path)
                self.assertEqual((os.environ["LOCAL_AI_TEST_A"], os.environ["LOCAL_AI_TEST_B"], os.environ["LOCAL_AI_TEST_C"]), ("from file", "2", "env"))
            self.assertIsNone(configmod.load_env_file(Path(tmp) / "none"))
            for k in ("LOCAL_AI_TEST_A", "LOCAL_AI_TEST_B"):
                os.environ.pop(k, None)


class TimingFrom(unittest.TestCase):
    def test_none_and_values(self):
        self.assertIsNone(speechparts.timing_from(None))
        t = speechparts.timing_from({"gap": 1.0, "later_gap": None, "max_chars": 120.0})
        self.assertEqual((t.gap, t.later_gap, t.max_chars, t.min_clause), (1.0, None, 120, 3.0))

    def test_rejects(self):
        for bad in ([], {"seconds_per_char": {}}, {"gap": "1"}, {"gap": True}, {"max_chars": 0}, {"max_chars": 301}):
            with self.assertRaises(ValueError, msg=bad):
                speechparts.timing_from(bad)


class ServerTest(unittest.TestCase):
    mode = "idle"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        script = Path(self.tmp.name) / "fake.py"
        script.write_text(FAKE_WORKER)
        voices = Path(self.tmp.name) / "voices.json"
        voices.write_text(json.dumps({"a": {"name": "声 A", "refs": {"ja": {}, "en": {}}}, "b": {"refs": {"ja": {}}}}))
        self.config = configmod.Config(hosts=["127.0.0.1"], port=free_port(), data_dir=Path(self.tmp.name), mode=self.mode, idle_seconds=600, voices=voices, voice="a")
        argv = [sys.executable, str(script)]
        for m in server.OCR_MODELS:  # OCR のモデルは、環境があれば入っているとみなす
            python = Path(self.tmp.name) / f"venv-{m.worker}" / "bin" / "python"
            python.parent.mkdir(parents=True)
            python.touch()
        server.log = lambda text: None
        server.App.log = staticmethod(lambda text: None)
        self.app = server.App(self.config, stt_argv=argv, tts_argv=argv, ocr_argvs={m.name: argv for m in server.OCR_MODELS})
        for w in self.app.model_workers():
            w.log = lambda text: None
        self.listener = server.Listener(self.app, server.make_handler(self.app, "kagi"))
        self.listener.try_bind()

    def tearDown(self):
        self.listener.shutdown()
        for w in self.app.model_workers():
            w._stop()
        self.tmp.cleanup()

    def call(self, method: str, path: str, body: bytes | None = None, token: str | None = "kagi") -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.config.port, timeout=10)
        conn.request(method, path, body=body, headers={"Authorization": f"Bearer {token}"} if token else {})
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    def post_json(self, path: str, body: dict) -> tuple[int, dict]:
        status, data = self.call("POST", path, json.dumps(body).encode())
        return status, json.loads(data)


class Api(ServerTest):
    def test_health_needs_no_token_and_others_do(self):
        self.assertEqual(self.call("GET", "/health", token=None), (200, b'{"ok": true}'))
        self.assertEqual(self.call("GET", "/api/status", token=None)[0], 401)
        self.assertEqual(self.call("GET", "/api/status", token="chigau")[0], 401)
        self.assertEqual(self.call("POST", "/api/mode", b'{"mode": "off"}', token=None)[0], 401)

    def test_status(self):
        status, data = self.call("GET", "/api/status")
        body = json.loads(data)
        self.assertEqual(status, 200)
        self.assertEqual((body["mode"], body["hosts"], body["port"]), ("idle", {"127.0.0.1": "listening"}, self.config.port))
        self.assertEqual(body["workers"]["stt"]["state"], "stopped")

    def test_voices(self):
        status, data = self.call("GET", "/api/voices")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data), {"default": "a", "voices": [{"id": "a", "name": "声 A", "langs": ["en", "ja"]}, {"id": "b", "name": "b", "langs": ["ja"]}]})

    def test_transcribe_and_speak(self):
        status, data = self.call("POST", "/api/transcribe?lang=ja", b"12345")
        self.assertEqual((status, json.loads(data)["text"]), (200, "5 バイト"))
        status, data = self.call("POST", "/api/speak", json.dumps({"text": "こんにちは。"}).encode())
        self.assertEqual((status, data.decode()), (200, "音:こんにちは。"))
        self.assertEqual(self.call("GET", "/api/none")[0], 404)

    def test_speak_stream_with_timing(self):
        text = "一つ目の文です。二つ目の文です。三つ目の文です。"
        status, data = self.call("POST", "/api/speak-stream", json.dumps({"text": text, "timing": {"max_chars": 9}}).encode())
        rows = [json.loads(line) for line in data.decode().splitlines()]
        self.assertEqual(status, 200)
        self.assertEqual(rows[0]["speech"], self.app.speech_parts(text, None, speechparts.Timing(max_chars=9)))
        self.assertEqual(rows[0]["parts"], len(rows) - 1)
        self.assertEqual(self.call("POST", "/api/speak-stream", json.dumps({"text": text, "timing": {"nope": 1}}).encode())[0], 400)



class SpeakChunks(ServerTest):
    TEXT = "一つ目の文です。二つ目の文です。三つ目の文です。"

    def stream(self, body: dict) -> tuple[int, list[dict]]:
        status, data = self.call("POST", "/api/speak-stream", json.dumps(body).encode())
        return status, [json.loads(line) for line in data.decode().splitlines()]

    def test_chunks_rows(self):
        status, rows = self.stream({"text": self.TEXT, "timing": {"max_chars": 9}, "chunks": True})
        parts = self.app.speech_parts(self.TEXT, None, speechparts.Timing(max_chars=9))
        self.assertEqual(status, 200)
        self.assertGreater(len(parts), 1)
        self.assertEqual((rows[0]["type"], rows[0]["speech"]), ("start", parts))
        audio = rows[1:-1]
        self.assertEqual([(r["type"], r["part"], r["chunk"], r["last"]) for r in audio],
                         [("audio", n, (n - 1) * 3 + k, False) for n in range(1, len(parts) + 1) for k in range(1, 4)])
        self.assertEqual(base64.b64decode(audio[0]["wav"]).decode(), f"音:{parts[0]['text']}:1:trim")  # 頭の無音を切るのは 1 つ目の区切りだけ
        self.assertEqual(base64.b64decode(audio[3]["wav"]).decode(), f"音:{parts[1]['text']}:1")
        self.assertEqual((rows[-1]["type"], rows[-1]["chunks"], rows[-1]["audio_seconds"]), ("end", len(audio), round(0.64 * len(audio), 3)))

    def test_without_chunks_is_unchanged(self):
        status, rows = self.stream({"text": self.TEXT, "timing": {"max_chars": 9}})
        self.assertEqual(status, 200)
        self.assertTrue(rows[-1]["last"])
        self.assertNotIn("chunk", rows[1])

    def test_error_ends_stream_and_worker_goes_on(self):
        status, rows = self.stream({"text": "壊れる文です。", "chunks": True})
        self.assertEqual([r["type"] for r in rows], ["start", "audio", "error"])
        self.assertEqual(rows[-1]["message"], "壊れた")
        self.assertEqual(self.stream({"text": "次の文です。", "chunks": True})[1][-1]["type"], "end")

    def test_disconnect_drains_and_keeps_worker(self):
        self.assertEqual(self.stream({"text": "先の文です。", "chunks": True})[1][-1]["type"], "end")
        pid, seq = self.app.tts.status()["pid"], self.app.tts.seq
        body = json.dumps({"text": "遅い文です。遅い文です。", "timing": {"max_chars": 7}, "chunks": True}).encode()
        sock = socket.create_connection(("127.0.0.1", self.config.port), timeout=10)
        sock.sendall(b"POST /api/speak-stream HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer kagi\r\n"
                     + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        f = sock.makefile("rb")
        while f.readline() not in (b"\r\n", b""):  # 頭を読み飛ばす
            pass
        self.assertEqual(json.loads(f.readline())["type"], "start")
        self.assertEqual(json.loads(f.readline())["chunk"], 1)
        logs: list[str] = []
        self.app.log = logs.append
        f.close()
        sock.shutdown(socket.SHUT_RDWR)
        sock.close()
        self.assertTrue(wait_for(lambda: any("相手がつなぎを切った" in t for t in logs)))
        self.assertTrue(self.app.tts.busy())  # 残りの行を読み捨てているあいだは、lock を持つ(wake を頼ませない)
        self.assertEqual(self.app.poke(), "busy")
        self.assertTrue(wait_for(lambda: not self.app.tts.busy()))
        self.assertEqual(self.app.tts.seq, seq + 1)  # 頼んだのは 1 つ目の区切りだけ(次の区切りは作らない)
        # 切ったあとの頼みは、worker が残りを返し終えるのを待って、動く(worker は落とさない。次の区切りは作らない)
        status, rows = self.stream({"text": "次の文です。", "chunks": True})
        self.assertEqual((status, rows[-1]["type"]), (200, "end"))
        self.assertEqual(base64.b64decode(rows[1]["wav"]).decode(), "音:次の文です。:1:trim")
        self.assertEqual(self.app.tts.status()["pid"], pid)
        self.assertEqual(self.app.poke(), "poked")

    def test_bad_chunks(self):
        self.assertEqual(self.stream({"text": self.TEXT, "chunks": "yes"})[0], 400)


class Ocr(ServerTest):
    def test_reads_image(self):
        status, data = self.call("POST", "/api/ocr", b"\x89PNG1234")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data), {"text": "8 バイトの画像", "markdown": "\\# 見出し", "width": 4, "height": 3, "modelSeconds": 0.2,
                                            "model": "yomitoku", "truncated": False})
        self.assertEqual(json.loads(self.call("GET", "/api/status")[1])["workers"]["ocr"]["state"], "ready")
        self.assertEqual(self.app.stt.status()["state"], "stopped")  # 声の worker は起こさない

    def test_rejects(self):
        self.assertEqual(self.call("POST", "/api/ocr", token=None)[0], 401)
        self.assertEqual(self.call("POST", "/api/ocr")[0], 400)  # 空
        status, data = self.call("POST", "/api/ocr", b"broken")  # worker が読めなかった
        self.assertEqual((status, json.loads(data)["error"]), (400, "画像として開けない"))
        self.assertEqual(self.call("POST", "/api/ocr", b"ok")[0], 200)  # worker は続ける
        with mock.patch.object(server, "OCR_MAX_BYTES", 3):
            self.assertEqual(self.call("POST", "/api/ocr", b"1234")[0], 400)

    def test_follows_mode(self):
        self.assertEqual(self.call("POST", "/api/ocr", b"1")[0], 200)
        body = self.post_json("/api/mode", {"mode": "off"})[1]
        self.assertEqual(body["workers"]["ocr"]["state"], "stopped")
        status, data = self.call("POST", "/api/ocr", b"1")
        self.assertEqual(status, 503)
        self.assertIn("off", json.loads(data)["error"])
        self.call("POST", "/api/warmup", b"{}")  # 声の warmup は OCR を起こさない
        self.post_json("/api/mode", {"mode": "idle"})
        self.call("POST", "/api/warmup", b"{}")
        time.sleep(0.3)
        self.assertEqual(self.app.ocr.status()["state"], "stopped")
        self.post_json("/api/mode", {"mode": "keep"})
        self.assertTrue(wait_for(lambda: self.app.ocr.status()["state"] == "ready"))



class OcrModels(ServerTest):
    """`/api/ocr?model=` で、OCR の worker を選ぶ。"""

    def status(self) -> dict:
        return json.loads(self.call("GET", "/api/status")[1])

    def test_default_and_second_model(self):
        self.assertEqual(json.loads(self.call("POST", "/api/ocr", b"12")[1])["model"], "yomitoku")
        self.assertEqual(json.loads(self.call("POST", "/api/ocr?model=yomitoku", b"12")[1])["model"], "yomitoku")
        self.assertEqual(self.status()["workers"]["ocr-glm"]["state"], "stopped")  # 既定では 2 つ目を起こさない
        status, data = self.call("POST", "/api/ocr?model=glm-ocr", b"long")
        self.assertEqual(status, 200)
        body = json.loads(data)
        self.assertEqual((body["model"], body["truncated"], body["text"]), ("glm-ocr", True, "4 バイトの画像"))
        workers = self.status()["workers"]
        self.assertEqual((workers["ocr"]["state"], workers["ocr-glm"]["state"]), ("ready", "ready"))

    def test_rejects_unknown_and_missing(self):
        status, data = self.call("POST", "/api/ocr?model=tesseract", b"1")
        self.assertEqual(status, 400)
        self.assertIn("yomitoku, glm-ocr", json.loads(data)["error"])
        self.assertEqual(self.call("POST", "/api/ocr?lang=ja", b"1")[0], 400)
        (Path(self.tmp.name) / "venv-ocr-glm" / "bin" / "python").unlink()
        status, data = self.call("POST", "/api/ocr?model=glm-ocr", b"1")
        self.assertEqual(status, 503)
        self.assertIn("入っていない", json.loads(data)["error"])
        self.assertEqual(self.app.ocrs["glm-ocr"].status()["state"], "stopped")  # 起こしに行かない
        models = self.status()["ocrModels"]
        self.assertEqual(models["glm-ocr"], {"worker": "ocr-glm", "installed": False, "onDemand": True, "default": False})
        self.assertEqual(models["yomitoku"], {"worker": "ocr", "installed": True, "onDemand": False, "default": True})

    def test_keep_does_not_hold_second_model(self):
        self.post_json("/api/mode", {"mode": "keep"})
        self.assertTrue(wait_for(lambda: self.app.ocr.status()["state"] == "ready"))
        glm = self.app.ocrs["glm-ocr"]
        self.assertEqual(glm.status()["state"], "stopped")  # keep でも起こさない
        self.assertEqual((self.app.ocr.idle_seconds, glm.idle_seconds), (float("inf"), self.config.idle_seconds))
        self.assertEqual(self.call("POST", "/api/ocr?model=glm-ocr", b"1")[0], 200)
        glm.idle_seconds = self.app.ocr.idle_seconds = 0  # 使われなくなった
        time.sleep(0.05)
        glm.stop_if_idle()
        self.assertNotIn(glm, self.app.kept_workers())
        self.assertEqual(glm.status()["state"], "stopped")

    def test_off_stops_and_refuses_second_model(self):
        self.assertEqual(self.call("POST", "/api/ocr?model=glm-ocr", b"1")[0], 200)
        body = self.post_json("/api/mode", {"mode": "off"})[1]
        self.assertEqual(body["workers"]["ocr-glm"]["state"], "stopped")
        status, data = self.call("POST", "/api/ocr?model=glm-ocr", b"1")
        self.assertEqual(status, 503)
        self.assertIn("off", json.loads(data)["error"])


class Warmup(ServerTest):
    def test_default_and_seconds(self):
        status, body = self.post_json("/api/warmup", {})
        self.assertEqual(status, 200)
        self.assertTrue(10 < body["awakeSeconds"] <= 15)
        status, body = self.post_json("/api/warmup", {"seconds": 40})
        self.assertTrue(35 < body["awakeSeconds"] <= 40)
        status, body = self.post_json("/api/warmup", {"seconds": 5})  # 長く起こしてあれば縮めない
        self.assertTrue(35 < body["awakeSeconds"] <= 40)
        self.assertEqual(self.call("POST", "/api/warmup")[0], 200)  # 本文なしも、いままでどおり

    def test_rejects(self):
        for bad in (0, -1, 121, "30", True, None):
            body = json.dumps({"seconds": bad}).encode() if bad is not None else b"[30]"
            self.assertEqual(self.call("POST", "/api/warmup", body)[0], 400, bad)
        self.assertEqual(self.call("POST", "/api/warmup", b"{nope")[0], 400)
        self.assertEqual(self.app.voice_status()["awakeSeconds"], 0)


class Modes(ServerTest):
    def test_off_stops_and_refuses_then_idle_allows(self):
        self.assertEqual(self.call("POST", "/api/transcribe", b"1")[0], 200)
        self.assertEqual(self.app.stt.status()["state"], "ready")
        status, body = self.post_json("/api/mode", {"mode": "off"})
        self.assertEqual((status, body["mode"], body["workers"]["stt"]["state"]), (200, "off", "stopped"))
        status, data = self.call("POST", "/api/transcribe", b"1")
        self.assertEqual(status, 503)
        self.assertIn("off", json.loads(data)["error"])
        self.assertEqual(self.call("POST", "/api/speak", json.dumps({"text": "あ。"}).encode())[0], 503)
        self.call("POST", "/api/warmup", b"{}")  # off のときは起こさない
        time.sleep(0.3)
        self.assertEqual(self.app.stt.status()["state"], "stopped")
        self.assertEqual(self.post_json("/api/mode", {"mode": "idle"})[0], 200)
        self.assertEqual(self.call("POST", "/api/transcribe", b"1")[0], 200)

    def test_wrong_mode(self):
        status, body = self.post_json("/api/mode", {"mode": "always"})
        self.assertEqual(status, 400)
        self.assertEqual(self.app.mode, "idle")

    def test_keep_starts_workers_and_never_idles_out(self):
        status, body = self.post_json("/api/mode", {"mode": "keep"})
        self.assertEqual(status, 200)
        self.assertTrue(wait_for(lambda: all(w.status()["state"] == "ready" for w in (self.app.stt, self.app.tts))))
        self.app.stt.last_used -= 10 ** 6
        self.app.stt.stop_if_idle()
        self.assertEqual(self.app.stt.status()["state"], "ready")
        # idle に戻すと、使われていない worker は降ろされる
        self.post_json("/api/mode", {"mode": "idle"})
        self.app.stt.last_used -= 10 ** 6
        self.app.stt.stop_if_idle()
        self.assertEqual(self.app.stt.status()["state"], "stopped")

    def test_keep_restarts_a_stopped_worker_and_backs_off_on_failure(self):
        self.app.set_mode("keep", start=False)
        self.app._keep_up(self.app.stt)
        self.assertEqual(self.app.stt.status()["state"], "ready")
        self.app.stt.stop()
        self.app.stt.argv = [sys.executable, "-c", "import sys; sys.exit(3)"]
        self.app._keep_up(self.app.stt)
        due, failures = self.app.retry["stt"]
        self.assertEqual(failures, 1)
        self.assertGreater(due, time.monotonic() + server.MAINTAIN_INTERVAL)
        self.app._keep_up(self.app.stt)  # まだ時刻が来ていないので、試さない
        self.assertEqual(self.app.retry["stt"][1], 1)


class GameOff(ServerTest):
    def test_watcher_turns_off_with_a_reason_and_restores(self):
        from localai import games
        playing = {"game": None}
        clock = [0.0]
        self.app.game = games.GameWatcher(self.app, lambda: playing["game"], grace=30, clock=lambda: clock[0], log=lambda text: None)
        self.assertEqual(self.call("POST", "/api/transcribe", b"1")[0], 200)
        self.assertEqual(json.loads(self.call("GET", "/api/status")[1])["game"]["playing"], None)
        playing["game"] = "Some Game(Steam 42)"
        self.app.game.check()
        body = json.loads(self.call("GET", "/api/status")[1])
        self.assertEqual((body["mode"], body["offReason"], body["game"]["playing"], body["game"]["autoOff"]), ("off", "ゲーム中: Some Game(Steam 42)", "Some Game(Steam 42)", True))
        self.assertEqual(body["workers"]["stt"]["state"], "stopped")
        status, data = self.call("POST", "/api/transcribe", b"1")
        self.assertEqual(status, 503)
        self.assertIn("ゲーム中: Some Game(Steam 42)", json.loads(data)["error"])
        playing["game"] = None
        clock[0] += 31
        self.app.game.check()
        body = json.loads(self.call("GET", "/api/status")[1])
        self.assertEqual((body["mode"], body["offReason"]), ("idle", None))
        self.assertEqual(self.call("POST", "/api/transcribe", b"1")[0], 200)

    def test_warmup_while_off_does_not_try_to_start_workers(self):
        logs: list[str] = []
        for w in (self.app.stt, self.app.tts):
            w.log = logs.append
        self.post_json("/api/mode", {"mode": "off"})
        for _ in range(3):
            self.assertEqual(self.call("POST", "/api/warmup", json.dumps({"seconds": 5}).encode())[0], 200)
        time.sleep(0.3)
        self.assertEqual([m for m in logs if "起こせなかった" in m], [])
        self.assertEqual(self.app.stt.status()["state"], "stopped")

    def test_manual_off_has_no_reason_and_no_watcher_by_default(self):
        body = self.post_json("/api/mode", {"mode": "off"})[1]
        self.assertEqual((body["offReason"], body["game"]), (None, {"watch": False}))
        status, data = self.call("POST", "/api/transcribe", b"1")
        self.assertEqual(status, 503)
        self.assertIn("mode が off)", json.loads(data)["error"])


class Listening(unittest.TestCase):
    def test_unbindable_host_is_retried_and_others_still_listen(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = configmod.Config(hosts=["127.0.0.1", "192.0.2.123"], port=free_port(), data_dir=Path(tmp), mode="idle", voices=Path(tmp) / "v.json")
            server.log = lambda text: None
            app = server.App(config, stt_argv=["true"], tts_argv=["true"], ocr_argvs={"yomitoku": ["true"]})
            listener = server.Listener(app, server.make_handler(app, "kagi"))
            try:
                listener.try_bind()
                self.assertEqual(app.hosts, {"127.0.0.1": "listening", "192.0.2.123": "waiting"})
                listener.try_bind()  # 試し直しても、待ち受けているほうは、そのまま
                self.assertEqual(list(listener.servers), ["127.0.0.1"])
            finally:
                listener.shutdown()


class PrepareEnv(unittest.TestCase):
    def test_expands_and_defaults(self):
        with mock.patch.dict(os.environ, {"HF_HOME": "~/hf-x"}, clear=False):
            os.environ.pop("LOCAL_AI_VOICE_DIR", None)
            c = configmod.Config(data_dir=Path("/data/x"))
            server.prepare_env(c)
            self.assertEqual(os.environ["HF_HOME"], str(Path("~/hf-x").expanduser()))
            self.assertEqual(os.environ["LOCAL_AI_VOICE_DIR"], "/data/x/voice")
            self.assertEqual(os.environ["LOCAL_AI_DATA_DIR"], "/data/x")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""流れてくる音を文字にする口(`/api/listen`、`localai/listen.py`)と、WebSocket の部品(`localai/websocket.py`)の試し。
どのマシンでも動く(標準のライブラリだけ。live の worker は偽物)。

    python3 tests/test_listen.py
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from localai import config as configmod  # noqa: E402
from localai import websocket  # noqa: E402

# 偽の live の worker: ready(引数を入れる)、音 3200 バイト(0.1 秒)ごとに segment、標準入力が閉じたら end。
# 引数に --lang fail があれば、用意できずに終わる。
FAKE_LIVE = textwrap.dedent('''
    import json, os, sys, time
    args = sys.argv[1:]
    if "fail" in args:
        print("重みを読めない", file=sys.stderr, flush=True)
        sys.exit(3)
    print(json.dumps({"type": "ready", "args": args}), flush=True)
    total, pending = 0, 0
    while True:
        data = os.read(0, 65536)
        if not data:
            break
        total += len(data)
        pending += len(data)
        while pending >= 3200:
            pending -= 3200
            print(json.dumps({"type": "segment", "text": f"{total // 2} まで"}), flush=True)
    time.sleep(0.2)  # 残りを文字にする時間
    print(json.dumps({"type": "end", "samples": total // 2}), flush=True)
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


class Frames(unittest.TestCase):
    """WebSocket のフレームの読み書き(つないだ 2 つのソケットで)。"""

    def setUp(self):
        a, b = socket.socketpair()
        self.socks = (a, b)
        self.server = websocket.Connection(a.makefile("rb"), a.makefile("wb"))
        self.client = websocket.Connection(b.makefile("rb"), b.makefile("wb"), client=True)

    def tearDown(self):
        for s in self.socks:
            s.close()

    def test_accept_key_matches_rfc_example(self):
        self.assertEqual(websocket.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_masked_messages_of_each_length(self):
        for n in (0, 5, 125, 126, 65535, 65536, 200_000):
            data = os.urandom(n)
            self.client.send(websocket.BINARY, data)
            self.assertEqual(self.server.receive(), (websocket.BINARY, data), n)
        self.server.send_text("こんにちは")
        self.assertEqual(self.client.receive(), (websocket.TEXT, "こんにちは".encode()))

    def test_fragments_and_ping(self):
        raw = self.socks[1]
        mask = b"\x01\x02\x03\x04"

        def frame(fin: bool, opcode: int, data: bytes) -> bytes:
            return bytes([(0x80 if fin else 0) | opcode, 0x80 | len(data)]) + mask + websocket._unmask(data, mask)

        raw.sendall(frame(False, websocket.TEXT, b"ab") + frame(True, websocket.PING, b"p") + frame(True, websocket.CONTINUATION, b"cd"))
        self.assertEqual(self.server.receive(), (websocket.TEXT, b"abcd"))
        self.assertEqual(self.client._frame(), (True, websocket.PONG, b"p"))

    def test_close_is_answered_and_raises(self):
        self.client.close(1000, "bye")
        with self.assertRaises(websocket.Closed):
            self.server.receive()
        fin, opcode, data = self.client._frame()
        self.assertEqual((opcode, struct.unpack(">H", data[:2])[0]), (websocket.CLOSE, 1000))

    def test_too_big_frame_is_refused(self):
        self.socks[1].sendall(bytes([0x82, 0x80 | 127]) + struct.pack(">Q", websocket.MAX_MESSAGE + 1))
        with self.assertRaises(websocket.Closed):
            self.server.receive()


class ListenTest(unittest.TestCase):
    game_keep_live = True
    live_max = 2

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        script = Path(self.tmp.name) / "fake_live.py"
        script.write_text(FAKE_LIVE)
        self.config = configmod.Config(hosts=["127.0.0.1"], port=free_port(), data_dir=Path(self.tmp.name), mode="idle",
                                       game_keep_live=self.game_keep_live, live_max=self.live_max)
        self.logs: list[str] = []
        server.log = lambda text: None
        server.App.log = staticmethod(self.logs.append)
        self.app = server.App(self.config, stt_argv=["false"], tts_argv=["false"], live_argv=[sys.executable, str(script)])
        self.listener = server.Listener(self.app, server.make_handler(self.app, "kagi"))
        self.listener.try_bind()
        self.socks: list[socket.socket] = []

    def tearDown(self):
        for s in self.socks:
            s.close()
        self.app.stop_live("試しの終わり")
        self.listener.shutdown()
        self.tmp.cleanup()

    def connect(self, query: str = "", token: str = "kagi") -> websocket.Connection:
        sock, conn = websocket.client_handshake("127.0.0.1", self.config.port, "/api/listen" + query, {"Authorization": f"Bearer {token}"})
        sock.settimeout(10)
        self.socks.append(sock)
        return conn

    def rows_until_closed(self, conn: websocket.Connection) -> list[dict]:
        rows = []
        try:
            while True:
                kind, data = conn.receive()
                rows.append(json.loads(data))
        except websocket.Closed:
            return rows

    def next_row(self, conn: websocket.Connection) -> dict:
        kind, data = conn.receive()
        self.assertEqual(kind, websocket.TEXT)
        return json.loads(data)


class Listen(ListenTest):
    def test_audio_goes_to_worker_and_end_drains(self):
        conn = self.connect()
        self.assertEqual(self.next_row(conn), {"type": "ready", "args": []})
        conn.send(websocket.BINARY, b"\x00" * 6400)
        self.assertEqual(self.next_row(conn)["type"], "segment")
        self.assertEqual(self.next_row(conn)["type"], "segment")
        self.assertTrue(self.app.status()["live"]["connected"])
        conn.send(websocket.BINARY, b"\x00" * 100)
        conn.send_text('{"type": "end"}')
        conn.send(websocket.BINARY, b"\x00" * 6400)  # end のあとの音は捨てる
        rows = self.rows_until_closed(conn)
        self.assertEqual(rows, [{"type": "end", "samples": 3250}])  # 残りを文字にしてから閉じる
        self.assertTrue(wait_for(lambda: not self.app.status()["live"]["connected"]))

    def test_query_becomes_worker_arguments(self):
        conn = self.connect("?lang=ja&partial-langs=en,ja")
        self.assertEqual(self.next_row(conn)["args"], ["--lang", "ja", "--partial-langs", "en,ja"])

    def test_bad_requests(self):
        for query, code in (("?model=x", "400"), ("?lang=ja%20en", "400")):
            with self.assertRaises(ConnectionError) as e:
                self.connect(query)
            self.assertIn(code, str(e.exception), query)
        with self.assertRaises(ConnectionError) as e:
            self.connect(token="chigau")
        self.assertIn("401", str(e.exception))
        sock = socket.create_connection(("127.0.0.1", self.config.port), timeout=10)
        self.socks.append(sock)
        sock.sendall(b"GET /api/listen HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer kagi\r\n\r\n")
        self.assertIn(b" 426 ", sock.recv(1000))

    def test_worker_that_cannot_start_sends_error(self):
        conn = self.connect("?lang=fail")
        rows = self.rows_until_closed(conn)
        self.assertEqual(rows[-1]["type"], "error")
        self.assertIn("重みを読めない", rows[-1]["message"])

    def test_client_close_without_end_stops_worker(self):
        conn = self.connect()
        self.next_row(conn)
        pid = self.app.status()["live"]["sessions"][0]["pid"]
        conn.close()
        self.assertTrue(wait_for(lambda: not self.app.status()["live"]["connected"]))
        self.assertTrue(wait_for(lambda: not _alive(pid)))

    def test_two_connections_run_together(self):
        first = self.connect()
        self.next_row(first)
        second = self.connect()
        self.assertEqual(self.next_row(second)["type"], "ready")
        for conn in (first, second, first):  # どちらも閉じられず、それぞれの音が、それぞれに返る
            conn.send(websocket.BINARY, b"\x00" * 3200)
            self.assertEqual(self.next_row(conn)["type"], "segment")
        live = self.app.status()["live"]
        self.assertEqual((live["connected"], live["count"], live["max"]), (True, 2, 2))
        self.assertEqual([s["peer"] for s in live["sessions"]], ["127.0.0.1", "127.0.0.1"])
        self.assertNotEqual(live["sessions"][0]["pid"], live["sessions"][1]["pid"])
        first.send_text('{"type": "end"}')
        self.assertEqual(self.rows_until_closed(first)[-1]["type"], "end")
        self.assertTrue(wait_for(lambda: self.app.status()["live"]["count"] == 1))
        second.send(websocket.BINARY, b"\x00" * 3200)
        self.assertEqual(self.next_row(second)["type"], "segment")

    def test_over_limit_is_refused(self):
        first, second = self.connect(), self.connect()
        self.next_row(first)
        self.next_row(second)
        with self.assertRaises(ConnectionError) as e:
            self.connect()
        self.assertIn("503", str(e.exception))
        self.assertIn("上限", str(e.exception))
        first.close()
        self.assertTrue(wait_for(lambda: self.app.status()["live"]["count"] == 1))
        self.assertEqual(self.next_row(self.connect())["type"], "ready")  # 1 本が終われば、また受ける
        self.assertEqual(self.app.live_claims, 0)

    def test_status_when_nobody_is_connected(self):
        self.assertEqual(self.app.status()["live"], {"connected": False, "count": 0, "max": 2, "sessions": []})


class ListenModes(ListenTest):
    def test_manual_off_closes_all_and_refuses(self):
        conns = [self.connect(), self.connect()]
        for conn in conns:
            self.next_row(conn)
        self.app.set_mode("off")
        for conn in conns:
            rows = self.rows_until_closed(conn)
            self.assertEqual(rows[-1]["type"], "error")
            self.assertIn("off", rows[-1]["message"])
        self.assertTrue(wait_for(lambda: self.app.status()["live"]["count"] == 0))
        with self.assertRaises(ConnectionError) as e:
            self.connect()
        self.assertIn("503", str(e.exception))
        self.app.set_mode("idle")
        self.assertEqual(self.next_row(self.connect())["type"], "ready")

    def test_game_off_keeps_listening(self):
        conn = self.connect()
        self.next_row(conn)
        self.app.set_mode("off", reason="ゲーム中: 試し")
        conn.send(websocket.BINARY, b"\x00" * 3200)
        self.assertEqual(self.next_row(conn)["type"], "segment")
        other = self.connect()
        self.assertEqual(self.next_row(other)["type"], "ready")  # 新しいつなぎも受ける
        for c in (conn, other):  # 2 本とも続く
            c.send(websocket.BINARY, b"\x00" * 3200)
            self.assertEqual(self.next_row(c)["type"], "segment")


class ListenGameStops(ListenTest):
    game_keep_live = False

    def test_game_off_stops_when_not_kept(self):
        conns = [self.connect(), self.connect()]
        for conn in conns:
            self.next_row(conn)
        self.app.set_mode("off", reason="ゲーム中: 試し")
        for conn in conns:
            rows = self.rows_until_closed(conn)
            self.assertIn("ゲーム中: 試し", rows[-1]["message"])
        with self.assertRaises(ConnectionError):
            self.connect()


class Settings(unittest.TestCase):
    def test_keep_live_flag(self):
        self.assertTrue(configmod.Config.from_env({}).game_keep_live)
        self.assertFalse(configmod.Config.from_env({"LOCAL_AI_GAME_KEEP_LIVE": "0"}).game_keep_live)

    def test_live_max(self):
        self.assertEqual(configmod.Config.from_env({}).live_max, 4)
        self.assertEqual(configmod.Config.from_env({"LOCAL_AI_LIVE_MAX": "2"}).live_max, 2)
        self.assertEqual(configmod.Config.from_env({"LOCAL_AI_LIVE_MAX": "0"}).live_max, 1)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # 終わったが、まだ待たれていない(ゾンビ)ものは、終わったとみなす
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()

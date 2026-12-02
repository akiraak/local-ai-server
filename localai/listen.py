"""流れてくる音を、その場で文字にする口(`GET /api/listen`)の、つなぎ 1 つ分。窓口の側。標準のライブラリだけで動く。

2026-11-29 に、spark-ai-lab の pc-audio-log の文字起こしを移すために作った(docs/plans/archive/live-transcribe.md)。

つなぎ(WebSocket)1 つにつき、live の worker(`models/live/`)を子のプロセスで 1 つ起こす。

- アプリ → サーバ: バイナリのメッセージ = 音(16 kHz・モノラル・s16le)。そのまま worker の標準入力に流す。
  テキストのメッセージ `{"type": "end"}` = 音はここまで。worker の標準入力を閉じる。worker は残りを文字にして `end` を出して
  終わる。それを送ってから、サーバが閉じる。ほかのテキストのメッセージは読み捨てる。
- サーバ → アプリ: テキストのメッセージ = worker の標準出力の 1 行(JSON。`ready`、`segment`、`partial`、`end`。形は
  `models/live/worker.py` の頭)。worker が用意できずに終わったときは、`{"type": "error", "message": ...}` を送る。
- アプリが `end` を送らずにつなぎを閉じたら(WebSocket の決まりで、閉じたあとは送れないので)、worker をすぐ終わらせる。
- サーバから止める(`stop`。手で `off` にした、など)ときは、`{"type": "error", "message": わけ}` を送り、worker を終わらせて閉じる。
"""

from __future__ import annotations

import collections
import json
import socket
import subprocess
import threading
import time

from . import websocket

#: worker の標準入力を閉じてから、残りを文字にして終わるのを待つ長さ(秒)。
DRAIN_TIMEOUT = 60.0
#: こちらから閉じるフレームを送ってから、相手の答えを待つ長さ(秒)。過ぎたら、つなぎを切る。
CLOSE_WAIT = 5.0


class LiveSession:
    def __init__(self, conn: websocket.Connection, argv: list[str], log=print, sock: socket.socket | None = None, peer: str | None = None):
        self.conn = conn
        self.peer = peer  # 相手のアドレス(様子とログで、どこのつなぎか分かるように)
        self.sock = sock
        self.argv = argv
        self.log = log
        self.proc: subprocess.Popen | None = None
        self.started = time.time()
        self.ready = False
        self.stopped: str | None = None  # サーバから止めたわけ
        self.stderr_tail: collections.deque = collections.deque(maxlen=10)
        self.bytes_in = 0

    def status(self) -> dict:
        return {"since": self.started, "ready": self.ready, "pid": self.proc.pid if self.proc else None,
                "audioSeconds": round(self.bytes_in / 32000, 1), "peer": self.peer}

    def _forward(self) -> None:
        """worker の標準出力の行を、テキストのメッセージで送る。worker が終わったら、閉じる。"""
        assert self.proc is not None
        for line in _lines(self.proc.stdout):
            line = line.strip()
            if not line:
                continue
            if not self.ready:
                try:
                    self.ready = json.loads(line).get("type") == "ready"
                except ValueError:
                    pass
            try:
                self.conn.send_text(line)
            except websocket.Closed:
                break
        self.proc.stdout.close()
        code = self.proc.wait()
        if not self.ready and self.stopped is None:
            tail = " / ".join(list(self.stderr_tail)[-3:])
            self._send_error(f"文字にする worker が用意できずに終わった(終わりの番号 {code}): {tail}")
        self.conn.close()
        self._cut_later()

    def _cut_later(self) -> None:
        """閉じるフレームへの答えが来なくても、`CLOSE_WAIT` 秒でつなぎを切る(`run` の読みを終わらせるため)。"""
        if self.sock is None:
            return

        def cut() -> None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = threading.Timer(CLOSE_WAIT, cut)
        timer.daemon = True
        timer.start()

    def _drain_stderr(self) -> None:
        assert self.proc is not None
        for line in _lines(self.proc.stderr):
            line = line.rstrip()
            if line:
                self.stderr_tail.append(line)
                self.log(f"[live] {line}")
        self.proc.stderr.close()

    def _send_error(self, message: str) -> None:
        try:
            self.conn.send_text(json.dumps({"type": "error", "message": message}, ensure_ascii=False))
        except websocket.Closed:
            pass

    def run(self) -> None:
        """つなぎが終わるまで動く(呼んだスレッドで)。"""
        if self.stopped is not None:  # 起こす前に止められた(受けた直後に off にされた、など)
            self.conn.close(1001, "stopped")
            return
        self.proc = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=False, bufsize=0, start_new_session=True)
        forward = threading.Thread(target=self._forward, daemon=True)
        forward.start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        ending = False  # アプリが `end` を送った(音はここまで)
        try:
            while True:
                kind, data = self.conn.receive()
                if kind == websocket.TEXT:
                    if not ending and _is_end(data):
                        ending = True
                        self._close_stdin()
                    continue
                if ending or not data:
                    continue
                self.bytes_in += len(data)
                try:
                    self.proc.stdin.write(data)
                except (BrokenPipeError, OSError, ValueError):
                    break  # worker が終わっている(用意できなかった、止められた)
        except websocket.Closed:
            # 閉じられた(アプリが閉じた、こちらから閉じて答えが来た、切れた)。もう送れないので、残りは文字にしない
            if self.proc.poll() is None:
                self.proc.terminate()
        finally:
            self._close_stdin()
            forward.join(timeout=DRAIN_TIMEOUT)
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self.conn.close()

    def _close_stdin(self) -> None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass

    def stop(self, why: str) -> None:
        """サーバから止める。わけを送り、worker を終わらせる(`_forward` が閉じる)。"""
        self.stopped = why
        self.log(f"文字起こしのつなぎを止める: {why}")
        self._send_error(why)
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
        self.conn.close(1001, "stopped")
        self._cut_later()


def _is_end(data: bytes) -> bool:
    try:
        message = json.loads(data)
    except ValueError:
        return False
    return isinstance(message, dict) and message.get("type") == "end"


def _lines(stream):
    """バイトの流れを、行ごとの文字にする(壊れた文字は置き換える)。"""
    for raw in stream:
        yield raw.decode("utf-8", errors="replace")

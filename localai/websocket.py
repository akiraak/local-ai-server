"""WebSocket(RFC 6455)の、要るところだけ。標準のライブラリだけで動く(窓口の側)。

流れてくる音を文字にする口(`/api/listen`)のために書いた(2026-11-29。docs/plans/archive/live-transcribe.md)。

- サーバの側: `accept_key`(握手の答え)、`Connection`(フレームの読み書き)。
- 使う側(試しと道具): `client_handshake`、`Connection(..., client=True)`(送るフレームにマスクを付ける)。

扱うもの: テキスト、バイナリ、続き(分かれたメッセージ)、閉じる、ping、pong。拡張(圧縮など)は使わない。
"""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import struct
import threading

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG, CONTINUATION = 0x1, 0x2, 0x8, 0x9, 0xA, 0x0
#: 1 つのメッセージの上限(バイト)。音は細かく分けて送られるので、これで足りる。
MAX_MESSAGE = 4 * 1024 * 1024


class Closed(Exception):
    """相手がつなぎを閉じた(閉じるフレームが来た、またはつなぎが切れた)。"""


def accept_key(key: str) -> str:
    """握手の `Sec-WebSocket-Key` への答え(`Sec-WebSocket-Accept`)。"""
    return base64.b64encode(hashlib.sha1((key.strip() + GUID).encode()).digest()).decode()


class Connection:
    """握手を済ませたつなぎの上で、フレームを読み書きする。書くのは、どのスレッドからでもよい(lock)。

    `rfile` と `wfile` は、ファイルのように読み書きできるもの(`BaseHTTPRequestHandler` の `rfile`、`wfile` など)。
    """

    def __init__(self, rfile, wfile, client: bool = False):
        self.rfile, self.wfile, self.client = rfile, wfile, client
        self.lock = threading.Lock()
        self.closed = False

    def _read(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            try:
                chunk = self.rfile.read(n - len(data))
            except OSError as e:
                raise Closed(str(e)) from e
            if not chunk:
                raise Closed("つなぎが切れた")
            data += chunk
        return data

    def _frame(self) -> tuple[bool, int, bytes]:
        b1, b2 = self._read(2)
        fin, opcode, masked, length = bool(b1 & 0x80), b1 & 0x0F, bool(b2 & 0x80), b2 & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._read(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._read(8))[0]
        if length > MAX_MESSAGE:
            raise Closed(f"大きすぎるフレーム({length} バイト)")
        mask = self._read(4) if masked else b""
        data = self._read(length)
        if masked:
            data = bytes(c ^ mask[i % 4] for i, c in enumerate(data)) if length < 64 else _unmask(data, mask)
        return fin, opcode, data

    def receive(self) -> tuple[int, bytes]:
        """次のメッセージ(`TEXT` か `BINARY` と、中身)。ping には自分で pong を返す。閉じられたら `Closed`。"""
        message, kind = b"", None
        while True:
            fin, opcode, data = self._frame()
            if opcode == CLOSE:
                if not self.closed:
                    self.send(CLOSE, data[:2])
                    self.closed = True
                raise Closed("閉じるフレームが来た")
            if opcode == PING:
                self.send(PONG, data)
                continue
            if opcode == PONG:
                continue
            if opcode in (TEXT, BINARY):
                kind, message = opcode, data
            elif opcode == CONTINUATION and kind is not None:
                message += data
            else:
                raise Closed(f"知らないフレーム(opcode {opcode})")
            if len(message) > MAX_MESSAGE:
                raise Closed("大きすぎるメッセージ")
            if fin:
                return kind, message

    def send(self, opcode: int, data: bytes = b"") -> None:
        header = bytearray([0x80 | opcode])
        mask_bit = 0x80 if self.client else 0
        n = len(data)
        if n < 126:
            header.append(mask_bit | n)
        elif n < 65536:
            header.append(mask_bit | 126)
            header += struct.pack(">H", n)
        else:
            header.append(mask_bit | 127)
            header += struct.pack(">Q", n)
        if self.client:
            mask = os.urandom(4)
            header += mask
            data = _unmask(data, mask)
        with self.lock:
            try:
                self.wfile.write(bytes(header) + data)
                self.wfile.flush()
            except OSError as e:
                raise Closed(str(e)) from e

    def send_text(self, text: str) -> None:
        self.send(TEXT, text.encode("utf-8"))

    def close(self, code: int = 1000, reason: str = "") -> None:
        """閉じるフレームを送る(まだ送っていなければ)。つなぎそのものは、使う側が閉じる。"""
        if self.closed:
            return
        self.closed = True
        try:
            self.send(CLOSE, struct.pack(">H", code) + reason.encode("utf-8")[:120])
        except Closed:
            pass


def _unmask(data: bytes, mask: bytes) -> bytes:
    """マスクをかける(外すのも同じ)。大きいものは、整数にまとめて速くする。"""
    n = len(data)
    if not n:
        return b""
    repeated = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(repeated, "big")).to_bytes(n, "big")


def client_handshake(host: str, port: int, path: str, headers: dict | None = None, timeout: float = 10.0) -> tuple[socket.socket, Connection]:
    """WebSocket でつなぐ(試しと道具のため)。断られたら `ConnectionError`(わけに、返りの頭の行と本文の一部)。"""
    sock = socket.create_connection((host, port), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    lines = [f"GET {path} HTTP/1.1", f"Host: {host}:{port}", "Upgrade: websocket", "Connection: Upgrade",
             f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
    lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
    sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    rfile = sock.makefile("rb")
    status = rfile.readline().decode("latin-1").strip()
    head = {}
    while True:
        line = rfile.readline().decode("latin-1")
        if line in ("\r\n", "\n", ""):
            break
        name, _, value = line.partition(":")
        head[name.strip().lower()] = value.strip()
    if not status.startswith("HTTP/1.1 101"):
        body = rfile.read(int(head.get("content-length") or 0)) if head.get("content-length") else b""
        sock.close()
        raise ConnectionError(f"{status} {body[:300].decode('utf-8', 'replace')}".strip())
    if head.get("sec-websocket-accept") != accept_key(key):
        sock.close()
        raise ConnectionError("握手の答えが違う")
    sock.settimeout(None)
    return sock, Connection(rfile, sock.makefile("wb"), client=True)

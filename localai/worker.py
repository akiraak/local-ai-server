"""声の worker(子のプロセス)を起こして、頼む部品。標準のライブラリだけで動く。

2026-11-27 に、2 つ目の使い手(`spark-ai-lab/apps/voice-chat/server/`)が出たので、`spark-ai-lab/apps/pm-voice/server/server.py` から移した。
worker の側のやり取り(1 行ずつの JSON)は、文字にするほうが `stt.py`、読み上げるほうが `tts.py`。
"""

from __future__ import annotations

import collections
import json
import queue
import subprocess
import sys
import threading
import time


#: ログの 1 行を書き終えるまで、ほかのスレッドに書かせない。
LOG_LOCK = threading.Lock()


def print_log(text: str) -> None:
    """時刻を付けて、ログを 1 行書く。窓口のどのスレッドから呼んでもよい。

    行をまるごと作ってから、lock を持って 1 度で書く。`print(時刻, 文字)` は、時刻、空白、文字、改行を別々に書くので、
    ほかのスレッド(worker の出力を読むスレッドなど)の行が間に入り、2 つの行が 1 行にくっついた(2026-11-29、titan の常駐の窓口)。
    """
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n"
    with LOG_LOCK:
        sys.stdout.write(line)
        sys.stdout.flush()


class Worker:
    """声の worker。1 行ずつの JSON でやり取りする。最初に頼まれたときに起こし、しばらく頼まれなければ終わらせる。

    1 度に 1 つずつ頼む(lock)。返事が来ない、worker が落ちた、のときは終わらせ、次の頼みで起こし直す。
    """

    def __init__(self, name: str, argv: list[str], idle_seconds: float, *, log=print_log, ready_timeout: float = 300, wake_timeout: float = 10):
        self.name = name
        self.argv = argv
        self.idle_seconds = idle_seconds
        self.log = log
        #: 用意を待つ長さ(秒)。読み上げは、titan で 10〜14 秒(初めてのときは重みを読むのでもっと)。
        self.ready_timeout = ready_timeout
        #: `wake` の返事を待つ長さ(秒)。
        self.wake_timeout = wake_timeout
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.lines: queue.Queue | None = None
        self.stderr_tail: collections.deque = collections.deque(maxlen=20)
        self.state = "stopped"
        self.ready: dict = {}
        self.ready_seconds: float | None = None
        self.last_used = time.monotonic()
        self.seq = 0

    def status(self) -> dict:
        alive = self.proc is not None and self.proc.poll() is None
        return {
            "state": self.state if alive or self.state == "starting" else "stopped",
            "pid": self.proc.pid if alive else None,
            "readySeconds": self.ready_seconds,
            "idleSeconds": round(time.monotonic() - self.last_used, 1) if alive else None,
            "model": self.ready.get("model"),
        }

    def _pump(self, stream, q: queue.Queue) -> None:
        for line in stream:
            q.put(line)
        stream.close()
        q.put(None)

    def _drain_stderr(self, stream) -> None:
        for line in stream:
            line = line.rstrip()
            if line:
                self.stderr_tail.append(line)
                self.log(f"[{self.name}] {line}")
        stream.close()

    def _next(self, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"{self.name} の worker から {timeout:.0f} 秒返事が無い")
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                continue
            if line is None:
                tail = " / ".join(list(self.stderr_tail)[-3:])
                raise RuntimeError(f"{self.name} の worker が終わった({tail})")
            try:
                return json.loads(line)
            except ValueError:
                self.log(f"[{self.name}] JSON でない行: {line[:200]!r}")

    def _start(self) -> None:
        self.state = "starting"
        self.ready, self.ready_seconds = {}, None
        self.stderr_tail.clear()
        began = time.monotonic()
        self.log(f"{self.name} の worker を起こす: {' '.join(self.argv)}")
        try:
            proc = subprocess.Popen(
                self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", bufsize=1, start_new_session=True,
            )
        except OSError:
            self.state = "stopped"
            raise
        self.proc, self.lines = proc, queue.Queue()
        threading.Thread(target=self._pump, args=(proc.stdout, self.lines), daemon=True).start()
        threading.Thread(target=self._drain_stderr, args=(proc.stderr,), daemon=True).start()
        try:
            while True:
                row = self._next(self.ready_timeout)
                if row.get("type") == "ready":
                    break
        except RuntimeError:
            self._stop()
            raise
        self.ready = row
        self.ready_seconds = round(time.monotonic() - began, 2)
        self.state = "ready"
        self.last_used = time.monotonic()
        self.log(f"{self.name} の worker の用意ができた({self.ready_seconds} 秒、pid {proc.pid})")

    def _stop(self) -> None:
        proc, self.proc = self.proc, None
        self.state = "stopped"
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def _ensure(self) -> None:
        if self.proc is None or self.proc.poll() is not None:
            self._start()

    def warmup(self) -> None:
        with self.lock:
            try:
                self._ensure()
            except (RuntimeError, OSError) as e:
                self.log(f"{self.name} の worker を起こせなかった: {e}")

    def request(self, payload: dict, timeout: float) -> dict:
        with self.lock:
            self._ensure()
            self.seq += 1
            rid = f"{self.name}-{self.seq}"
            try:
                self.proc.stdin.write(json.dumps(dict(payload, id=rid), ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
                while True:
                    row = self._next(timeout)
                    if row.get("id") == rid:
                        break
            except (RuntimeError, OSError) as e:
                self._stop()
                raise RuntimeError(str(e)) from e
            finally:
                self.last_used = time.monotonic()
        if row.get("type") == "error":
            raise ValueError(row.get("message") or "worker がエラーを返した")
        return row

    def request_stream(self, payload: dict, timeout: float):
        """複数の行が返る頼み(読み上げの `stream`)。同じ番号の行を、`end` か `error` が来るまで 1 行ずつ渡す(`end` は渡さない)。

        `timeout` は、行と行のあいだを待つ長さ(秒)。渡し終えるまで `lock` を持つ。途中でやめられたら(`close`)、残りの行を
        `end` まで読み捨ててから放す。worker には止める頼みが無く、残りを作り続けるので、放すと、`wake` の返事が来ずに、
        worker を落としてしまう。`error` の行が来たら ValueError(それまでの行は、もう渡してある)。
        """
        with self.lock:
            self._ensure()
            self.seq += 1
            rid = f"{self.name}-{self.seq}"
            done = False
            try:
                self.proc.stdin.write(json.dumps(dict(payload, id=rid), ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
                while True:
                    row = self._next(timeout)
                    if row.get("id") != rid:
                        continue
                    if row.get("type") in ("end", "error"):
                        done = True
                        break
                    self.last_used = time.monotonic()
                    yield row
            except (RuntimeError, OSError) as e:
                done = True
                self._stop()
                raise RuntimeError(str(e)) from e
            finally:
                if not done:  # 途中でやめられた
                    self._drain(rid, timeout)
                self.last_used = time.monotonic()
        if row.get("type") == "error":
            raise ValueError(row.get("message") or "worker がエラーを返した")

    def _drain(self, rid: str, timeout: float) -> None:
        """途中でやめた頼み(`request_stream`)の残りの行を、`end` か `error` まで読み捨てる。読めなければ worker を終わらせる。"""
        try:
            while True:
                row = self._next(timeout)
                if row.get("id") == rid and row.get("type") in ("end", "error"):
                    return
        except RuntimeError as e:
            self.log(f"{self.name} の worker の、やめた頼みの残りを読めなかった: {e}")
            self._stop()

    def poke(self) -> str:
        """GPU を省電力の状態に落とさないための計算(`wake`)を、worker に頼む。

        返すのは、"poked"(頼んで、済んだ)、"busy"(いま別の頼みを処理している、または起こしている最中。GPU は使われている)、
        "down"(動いていない、または `wake` を知らない)。worker を起こしはしない。
        終わらせるまでの秒(`last_used`)は延ばさない(起こしておくだけで、worker が居残らないように)。
        """
        if not self.lock.acquire(blocking=False):
            return "busy"
        try:
            if self.proc is None or self.proc.poll() is not None or self.state != "ready":
                return "down"
            self.seq += 1
            rid = f"{self.name}-wake-{self.seq}"
            try:
                self.proc.stdin.write(json.dumps({"type": "wake", "id": rid}) + "\n")
                self.proc.stdin.flush()
                while True:
                    row = self._next(self.wake_timeout)
                    if row.get("id") == rid:
                        break
            except (RuntimeError, OSError) as e:
                self.log(f"{self.name} の worker に wake を頼めなかった: {e}")
                self._stop()
                return "down"
            return "poked" if row.get("type") == "awake" else "down"
        finally:
            self.lock.release()

    def busy(self) -> bool:
        """いま頼みを処理している(または起こしている)最中か。"""
        return self.lock.locked()

    def stop_if_idle(self) -> None:
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.proc is not None and self.proc.poll() is None and time.monotonic() - self.last_used > self.idle_seconds:
                self.log(f"{self.name} の worker を終わらせる({self.idle_seconds:.0f} 秒頼まれなかった)")
                self._stop()
        finally:
            self.lock.release()

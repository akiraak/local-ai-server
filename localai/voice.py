"""サーバの中で、声の worker を使う部分(文字にする、読み上げる、GPU を起こしておく、作った音を取っておく)。

2026-11-27 に、2 つ目の使い手(`spark-ai-lab/apps/voice-chat/server/`)が出たので、`spark-ai-lab/apps/pm-voice/server/server.py` の `App` から移した。
標準のライブラリだけで動く(GPU を使うのは、子のプロセスの worker)。HTTP の口は `voicehttp.py`。

使い方: サーバの `App` が `Voice` を継ぎ、`init_voice(文字にする worker, 読み上げの worker)` を呼ぶ。

- `settings`: 秒や上限の数字(`VoiceSettings`)。クラスの属性でも、インスタンスの属性でもよい。
- `log`: ログを 1 行書く関数。
- `speech_parts(text, lang)`: 読み上げる文字の分け方。変えたいときは、継いだ側で書き直す。
- `is_first_part(text)`: この文字が、返事の 1 つ目の区切りか(音の頭の無音を切るか)。覚えている返事と見比べるなら、継いだ側で書き直す。
"""

from __future__ import annotations

import base64
import threading
import time
from dataclasses import dataclass

from . import speechparts
from .worker import Worker, print_log


@dataclass
class VoiceSettings:
    #: GPU を起こしておく(2026-11-26)。titan の GPU は、2 秒ほど使われないと省電力の状態(P8、210 MHz)に落ち、次の最初の
    #: 計算が 0.2〜0.4 秒よけいにかかる。使いそうなあいだ、この間隔(秒)で、動いている worker に小さい計算(`wake`)を頼む。
    #: 起こしているあいだ、GPU は約 100 W 使う(落ちていれば 12 W)。spark-ai-lab/docs/plans/voice-wake-results.md
    wake_interval: float = 1.0
    #: 先に起こす頼み(`warmup`)のあと、起こしておく秒。アプリは、録っているあいだ、これより短い間隔で頼み直す。
    wake_after_warmup: float = 15.0
    #: `warmup` で頼める、起こしておく秒の上限。起こしているあいだ GPU は約 100 W 使うので、長すぎる頼みは断る。
    wake_max: float = 120.0
    #: GPU を使ってからこの秒数のあいだは、まだ起きているとみなして、すぐには `wake` を頼まない。
    wake_fresh: float = 1.0
    #: 作った区切りの音を、取っておく秒。
    ready_audio_keep: float = 300.0
    #: 1 回に読み上げる文字(区切り 1 つ)の上限。
    speak_max: int = 300
    #: 受ける音の大きさの上限(バイト)。
    audio_max_bytes: int = 25_000_000


class Voice:
    settings = VoiceSettings()
    log = staticmethod(print_log)

    stt: Worker
    tts: Worker

    def init_voice(self, stt: Worker, tts: Worker) -> None:
        self.stt = stt
        self.tts = tts
        self.awake_until = 0.0  # この時刻(time.monotonic)まで、GPU を起こしておく
        self.last_poke = 0.0  # 最後に wake が済んだ時刻
        self.wake_event = threading.Event()  # すぐ wake を頼ませる合図
        self.ready_audio: dict[tuple, dict] = {}  # 作った区切りの音(作っている最中のものも)。`make_audio`
        self.ready_lock = threading.Lock()
        threading.Thread(target=self._reap, daemon=True).start()
        threading.Thread(target=self._keep_awake, daemon=True).start()

    # ---- 継いだ側で書き直せるもの ----

    def speech_parts(self, text: str, lang: str | None = None, timing: speechparts.Timing | None = None) -> list[dict]:
        """読み上げる文字を、文の切れ目で分ける。`[{"text", "lang"}, ...]`。Markdown の飾りは取る。

        `timing` は分け方の数字。省くと既定の数字(区切りの上限は `speak_max`)。
        """
        return speechparts.split(speechparts.readable_lines(text), lang=lang, timing=timing or speechparts.Timing(max_chars=self.settings.speak_max))

    def is_first_part(self, text: str) -> bool:
        return False

    # ---- worker ----

    def _reap(self) -> None:
        while True:
            time.sleep(15)
            for w in (self.stt, self.tts):
                w.stop_if_idle()

    def voice_status(self) -> dict:
        return {"stt": self.stt.status(), "tts": self.tts.status(), "awakeSeconds": round(max(0.0, self.awake_until - time.monotonic()), 1)}

    def warmup(self, seconds: float | None = None) -> None:
        """声の worker を先に起こし、しばらく GPU を起こしておく。アプリが、使いそうなときに頼む。

        `seconds` は起こしておく秒(0 より大きく `wake_max` まで)。省くと `wake_after_warmup`。外れたら ValueError。
        """
        if seconds is None:
            seconds = self.settings.wake_after_warmup
        elif isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= self.settings.wake_max:
            raise ValueError(f"seconds は 0 より大きく {self.settings.wake_max:g} までの数: {seconds!r}")
        for w in (self.stt, self.tts):
            threading.Thread(target=w.warmup, daemon=True).start()
        self.wake(float(seconds), "先に起こす頼み")

    def start_tts(self) -> None:
        """読み上げの worker が止まっていれば、起こし始める(待たない)。起こすのに 15 秒ほどかかるので、要ると分かったら早く。"""
        if self.tts.status()["state"] == "stopped":
            threading.Thread(target=self.tts.warmup, daemon=True).start()

    # ---- GPU を起こしておく ----

    def wake(self, seconds: float, why: str) -> None:
        """いまから seconds 秒のあいだ、GPU を起こしておく。もう起こしてあれば、長いほうに延ばす。"""
        now = time.monotonic()
        if now >= self.awake_until:
            self.log(f"GPU を起こしておく({seconds:.0f} 秒、{why})")
        self.awake_until = max(self.awake_until, now + seconds)
        if now - self.gpu_used_at() > self.settings.wake_fresh:
            self.wake_event.set()  # 落ちているかもしれないので、次の間隔を待たずに頼む

    def gpu_used_at(self) -> float:
        """最後に GPU を使った時刻(頼みが済んだ時刻か、wake が済んだ時刻)。"""
        return max(self.last_poke, self.stt.last_used, self.tts.last_used)

    def poke(self) -> str:
        """動いている worker のどれか 1 つに、wake を頼む。どれかが頼みを処理している最中なら、頼まない(GPU は使われている)。"""
        if self.stt.busy() or self.tts.busy():
            # 片方が読み上げを作っている最中に、もう片方に wake を頼むと、GPU を取り合って、作るのが遅くなる。
            return "busy"
        for w in (self.stt, self.tts):
            result = w.poke()
            if result == "poked":
                self.last_poke = time.monotonic()
            if result != "down":
                return result
        return "down"

    def _keep_awake(self) -> None:
        while True:
            self.wake_event.wait(self.settings.wake_interval)
            self.wake_event.clear()
            try:
                if time.monotonic() < self.awake_until and time.monotonic() - self.gpu_used_at() > self.settings.wake_fresh * 0.5:
                    self.poke()
            except Exception as e:  # noqa: BLE001  起こしておくのに失敗しても、サーバは続ける
                self.log(f"GPU を起こしておけなかった: {type(e).__name__}: {e}")

    # ---- 文字にする、読み上げる ----

    def transcribe(self, audio: bytes, lang: str) -> dict:
        self.start_tts()  # 返事のあとで読み上げるはずなので、いまのうちに起こし始める
        row = self.stt.request({"audio": base64.b64encode(audio).decode("ascii"), "lang": lang}, timeout=300)
        self.log(f"文字にした: 音 {row.get('audio_seconds')} 秒を {row.get('model_seconds')} 秒、{len(row.get('text') or '')} 文字({row.get('lang')})")
        return {"text": row.get("text", ""), "lang": row.get("lang"), "audioSeconds": row.get("audio_seconds"),
                "modelSeconds": row.get("model_seconds"), "segments": row.get("segments")}

    def speak(self, text: str, lang: str | None, voice: str | None, trim_head: bool = False) -> dict:
        text = text.strip()
        if not text:
            raise ValueError("文字が空")
        limit = self.settings.speak_max
        if len(text) > limit:
            raise ValueError(f"文字が長すぎる({len(text)} 字。{limit} 字まで。speech のように分けて頼む)")
        payload = {"text": text, "lang": lang or speechparts.guess_lang(text)}
        if voice:
            payload["voice"] = voice
        if trim_head or self.is_first_part(text):
            payload["trim_head"] = True
        return self.make_audio(payload)

    def make_audio(self, payload: dict) -> dict:
        """区切り 1 つの音を作る。同じ頼み(文字、言語、声、頭の無音の切り方)の音が取ってあれば、それを返す(`prepared` が真)。

        作った音は、`ready_audio_keep` 秒のあいだ取っておく(2026-11-26。読み上げを止めて鳴らし直すときに、作り直さない)。
        同じ頼みを、ほかの誰か(返事が終わったときの先回り、止められた読み上げ)が作っている最中なら、できあがるのを待って、
        同じ音を使う(2 回作らない)。取っておく量は、そのあいだに worker が作れる音まで(titan で、多くて 60 MB ほど)。
        """
        text = payload["text"]
        key = self.audio_key(payload)
        now = time.monotonic()
        with self.ready_lock:
            for old in [k for k, e in self.ready_audio.items() if e["done"].is_set() and now - e["at"] > self.settings.ready_audio_keep]:
                del self.ready_audio[old]
            entry = self.ready_audio.get(key)
            mine = entry is None
            if mine:
                entry = {"done": threading.Event(), "row": None, "at": now}
                self.ready_audio[key] = entry
        if not mine:
            began = time.monotonic()
            entry["done"].wait(timeout=400)
            if entry["row"] is not None:
                self.log(f"読み上げた(取ってあった。待ち {time.monotonic() - began:.2f} 秒): {len(text)} 字、音 {entry['row'].get('audio_seconds')} 秒")
                return dict(entry["row"], prepared=True)
            # 作っていたほうが失敗した(場所は、もう空けてある)。自分で作る。
            return self.make_audio(payload)
        try:
            row = self.tts.request(payload, timeout=400)
        except BaseException:
            with self.ready_lock:
                if self.ready_audio.get(key) is entry:
                    del self.ready_audio[key]
            entry["done"].set()  # 待っている頼みは、自分で作り直す
            raise
        entry["row"], entry["at"] = row, time.monotonic()
        entry["done"].set()
        self.log(f"読み上げた: {len(text)} 字を {row.get('synth_seconds')} 秒で、音 {row.get('audio_seconds')} 秒"
                 + (f"(頭の無音を {row.get('trimmed_seconds')} 秒切った)" if row.get("trimmed_seconds") else ""))
        return row

    def speak_stream(self, text: str, lang: str | None, voice: str | None, timing: speechparts.Timing | None = None, chunks: bool = False):
        """文字をまるごと受け取り、分けて、できた順に返す(`POST /api/speak-stream` の中身。1 つずつ取り出す)。

        はじめに `start`(区切りの並び)、続けて区切りごとに `audio`、作れなかったら `error` を出して終わる。
        次の区切りは、取り出されるときに作り始める。使う側が途中で取り出すのをやめれば(アプリがつなぎを切った)、そこから先は作らない。
        分かれ方は `speech_parts` と同じ(同じ文字なら、返事が終わったときに先に作っておいた 1 つ目が使われる)。
        頭の無音を切るのは、1 つ目の区切りだけ。`timing` は分け方の数字(省くと既定。`speech_parts`)。
        `chunks` が真なら、区切りの音を、作りながら細かく返す(`_speak_chunks`)。
        """
        parts = self.speech_parts(text, lang if lang else None, timing)
        if not parts:
            raise ValueError("読み上げる文字が無い")
        began = time.monotonic()
        yield {"type": "start", "parts": len(parts), "speech": parts}
        if chunks:
            yield from self._speak_chunks(parts, voice, began)
            return
        for n, part in enumerate(parts, 1):
            payload = {"text": part["text"], "lang": part["lang"]}
            if voice:
                payload["voice"] = voice
            if n == 1:
                payload["trim_head"] = True
            try:
                row = self.make_audio(payload)
            except (ValueError, RuntimeError, OSError) as e:
                self.log(f"順に読み上げる: {n}/{len(parts)} つ目を作れなかった: {e}")
                yield {"type": "error", "part": n, "parts": len(parts), "message": str(e)}
                return
            if n == 1:
                self.log(f"順に読み上げる: {len(parts)} つに分けた。1 つ目まで {time.monotonic() - began:.2f} 秒")
            yield {
                "type": "audio", "part": n, "parts": len(parts), "last": n == len(parts), "text": part["text"], "lang": part["lang"],
                "audio_seconds": row.get("audio_seconds"), "synth_seconds": row.get("synth_seconds"), "trimmed_seconds": row.get("trimmed_seconds") or 0,
                "voice": row.get("voice"), "capped": bool(row.get("capped")), "prepared": bool(row.get("prepared")), "wav": row["wav"],
            }
        self.log(f"順に読み上げる: {len(parts)} つを {time.monotonic() - began:.2f} 秒で返した")

    def _speak_chunks(self, parts: list[dict], voice: str | None, began: float):
        """区切りごとに、worker に作りながら返す頼み(`stream`)をして、細かい音(0.6 秒ほど)を、できた順に `audio` で返す。

        `audio` の行の `last` はいつも偽で、全部返したら `end`(worker の `stream` と同じ形)。作れなかったら `error` で終わる。
        取っておいた音(`make_audio`)は使わない(細かい音で返すので)。
        """
        chunk, seconds, first = 0, 0.0, None
        for n, part in enumerate(parts, 1):
            payload = {"text": part["text"], "lang": part["lang"], "stream": True}
            if voice:
                payload["voice"] = voice
            if n == 1:
                payload["trim_head"] = True
            rows = self.tts.request_stream(payload, timeout=400)
            try:
                for row in rows:
                    if row.get("type") != "audio":
                        continue
                    chunk += 1
                    seconds += row.get("audio_seconds") or 0.0
                    if first is None:
                        first = time.monotonic() - began
                        self.log(f"細かく読み上げる: {len(parts)} つに分けた。最初の音まで {first:.2f} 秒")
                    yield {
                        "type": "audio", "part": n, "parts": len(parts), "chunk": chunk, "last": False, "text": part["text"], "lang": part["lang"],
                        "audio_seconds": row.get("audio_seconds"), "voice": row.get("voice"), "wav": row["wav"],
                    }
            except (ValueError, RuntimeError, OSError) as e:
                self.log(f"細かく読み上げる: {n}/{len(parts)} つ目を作れなかった: {e}")
                yield {"type": "error", "part": n, "parts": len(parts), "message": str(e)}
                return
            finally:
                rows.close()  # 途中でやめられたら、worker の残りの行を読み捨てる
        total = time.monotonic() - began
        self.log(f"細かく読み上げる: {len(parts)} つ、音 {seconds:.1f} 秒を、{chunk} 個に分けて {total:.2f} 秒で返した")
        yield {"type": "end", "parts": len(parts), "chunks": chunk, "audio_seconds": round(seconds, 3),
               "synth_seconds": round(total, 3), "first_seconds": round(first or 0.0, 3)}

    @staticmethod
    def audio_key(payload: dict) -> tuple:
        return (payload["text"], payload["lang"], payload.get("voice"), bool(payload.get("trim_head")))

    def prepare(self, parts: list[dict], label: str) -> None:
        """読み上げの区切り(頭から順に並んだもの)を、先に作っておく。返事が終わったときに、使う側が呼ぶ。

        アプリは、返事が終わったのを見てから読み上げを頼む。そのあいだに作り始めておけば、頼まれたときには、できているか、
        作っている途中になる(作る秒と、GPU の起き直しの分が、待ちから消える)。
        アプリが読み上げを切っていても作る(サーバは知らない)。無駄になるのは、先に作った区切りのぶん。
        作った音は `make_audio` が取っておき、同じ頼みが来たら返す(作っている最中なら、頼みのほうが待つ)。
        """
        for n, part in enumerate(parts, 1):
            payload = {"text": part["text"], "lang": part["lang"]}
            if n == 1:
                payload["trim_head"] = True
            try:
                row = self.make_audio(payload)
            except (ValueError, RuntimeError, OSError) as e:
                self.log(f"先に作れなかった: {label} の {n} つ目: {e}")
                return
            if not row.get("prepared"):
                self.log(f"先に作った: {label} の {n} つ目({len(payload['text'])} 字を {row.get('synth_seconds')} 秒で、音 {row.get('audio_seconds')} 秒)")

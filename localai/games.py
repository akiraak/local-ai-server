"""ゲームを見張り、ゲーム中はモデルを降ろす(2026-11-29。docs/plans/archive/game-auto-off.md)。窓口の側。標準のライブラリだけで動く。

WSL の中から、Windows のコマンド(`tasklist.exe`、`reg.exe`)を数秒ごとに呼んで、ゲームが動いているかを見る。

ゲーム中とみなすのは、次のどちらか:

1. Steam のゲーム: レジストリ `HKCU\\Software\\Valve\\Steam` の `RunningAppID` が 0 でなく、`steam.exe` が動いている
   (Steam が落ちて番号が残ったままのときに、ずっと降ろしたままにならないように)。除く番号(ゲームでない Steam のアプリ)を並べられる。
2. 名前を挙げたプロセス(Steam の外のゲーム)のどれかが動いている。

切り替え(`GameWatcher.check`):

- ゲームが見えたとき: いまの載せ方を覚えて `off` にする(わけは「ゲーム中: 名前」)。もう `off` なら、何もしない(終わっても戻さない)。
- 見えなくなって `grace` 秒たったとき: 自分が降ろしたままなら、覚えておいた載せ方に戻す。そのあいだに手で載せ方を変えていたら、戻さない。
- ゲーム中に手で `keep` などにしたら、そのゲームが終わるまで、もう降ろさない(見えはじめたときだけ降ろすので)。
- Windows のコマンドが失敗したときは、何も変えない(ログに 1 度だけ書く)。

設定は `config.py` の表(`LOCAL_AI_GAME_*`)。
"""

from __future__ import annotations

import csv
import io
import os
import re
import subprocess
import threading
import time
from pathlib import Path

#: Windows のコマンドを待つ長さ(秒)。titan で `tasklist.exe` は 0.17 秒。
COMMAND_TIMEOUT = 10.0
STEAM_KEY = r"HKCU\Software\Valve\Steam"


def parse_tasklist(text: str) -> set[str]:
    """`tasklist.exe /FO CSV /NH` の出力から、動いているプログラムの名前(小文字)を集める。"""
    names = set()
    for row in csv.reader(io.StringIO(text)):
        if row and row[0].strip():
            names.add(row[0].strip().lower())
    return names


def parse_reg_value(text: str, name: str) -> str | None:
    """`reg.exe query <鍵> /v <名前>` の出力から、値(文字のまま)を取る。無ければ None。"""
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0] == name and parts[1].startswith("REG_"):
            return parts[2].strip()
    return None


def parse_dword(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value, 16) if value.lower().startswith("0x") else int(value)
    except ValueError:
        return None


def windows_to_wsl(path: str) -> Path | None:
    """`c:/program files (x86)/steam` や `D:\\SteamLibrary` を、WSL の道(`/mnt/c/...`)にする。"""
    m = re.match(r"^([A-Za-z]):[\\/]*(.*)$", path.strip())
    if not m:
        return None
    rest = m.group(2).replace("\\\\", "/").replace("\\", "/")
    return Path(f"/mnt/{m.group(1).lower()}") / rest


def steam_libraries(steam_dir: Path) -> list[Path]:
    """Steam のライブラリの場所(本体の場所と、`libraryfolders.vdf` に書いてある場所)。"""
    found = [steam_dir]
    try:
        text = (steam_dir / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return found
    for raw in re.findall(r'"path"\s+"([^"]+)"', text):
        p = windows_to_wsl(raw)
        if p is not None and p not in found:
            found.append(p)
    return found


def steam_app_name(steam_dir: Path | None, appid: int) -> str | None:
    """Steam のアプリの名前(`appmanifest_<番号>.acf` の `name`)。読めなければ None。"""
    if steam_dir is None:
        return None
    for lib in steam_libraries(steam_dir):
        try:
            text = (lib / "steamapps" / f"appmanifest_{appid}.acf").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r'"name"\s+"([^"]+)"', text)
        if m:
            return m.group(1)
    return None


class ProbeError(Exception):
    """Windows のコマンドが動かなかった。"""


class WindowsProbe:
    """いま動いているゲームの名前を返す(無ければ None)。WSL の中から Windows のコマンドを呼ぶ。"""

    def __init__(self, processes: list[str], steam: bool = True, ignore_steam_apps: set[int] | None = None,
                 system32: Path | None = None, run=subprocess.run):
        self.processes = [p.strip() for p in processes if p.strip()]
        self.steam = steam
        self.ignore = set(ignore_steam_apps or ())
        self.system32 = system32 or Path(os.environ.get("LOCAL_AI_WINDOWS_SYSTEM32") or "/mnt/c/Windows/System32")
        self.run = run
        self.names: dict[int, str] = {}  # Steam の番号 → 名前(読んだもの)

    def command(self, *args: str) -> str:
        exe = self.system32 / args[0]
        try:
            r = self.run([str(exe), *args[1:]], capture_output=True, timeout=COMMAND_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ProbeError(f"{args[0]} が動かない: {e}") from e
        return r.stdout.decode("utf-8", errors="replace") if isinstance(r.stdout, bytes) else (r.stdout or "")

    def __call__(self) -> str | None:
        running = parse_tasklist(self.command("tasklist.exe", "/FO", "CSV", "/NH"))
        if not running:
            raise ProbeError("tasklist.exe の出力が空")
        for name in self.processes:
            if name.lower() in running:
                return name
        if self.steam and "steam.exe" in running:
            appid = parse_dword(parse_reg_value(self.command("reg.exe", "query", STEAM_KEY, "/v", "RunningAppID"), "RunningAppID"))
            if appid and appid not in self.ignore:
                return f"{self.steam_name(appid)}(Steam {appid})"
        return None

    def steam_name(self, appid: int) -> str:
        if appid not in self.names:
            path = parse_reg_value(self.command("reg.exe", "query", STEAM_KEY, "/v", "SteamPath"), "SteamPath")
            self.names[appid] = steam_app_name(windows_to_wsl(path) if path else None, appid) or "Steam のアプリ"
        return self.names[appid]


class GameWatcher:
    """`probe()` を `poll` 秒ごとに呼び、ゲームが始まったら `app` の載せ方を `off` にし、終わったら戻す(頭の説明)。

    `app` は `mode`、`off_reason`、`set_mode(mode, reason=...)` を持つもの(`server.App`)。
    """

    def __init__(self, app, probe, poll: float = 5.0, grace: float = 30.0, *, clock=time.monotonic, log=print):
        self.app = app
        self.probe = probe
        self.poll = poll
        self.grace = grace
        self.clock = clock
        self.log = log
        self.playing: str | None = None  # いま見えている(か、見えなくなって grace 秒たっていない)ゲーム
        self.since: float | None = None  # 見えはじめた時刻(time.time)
        self.last_seen = 0.0
        self.reason: str | None = None  # 自分が降ろしたときのわけ(降ろしていなければ None)
        self.restore: str | None = None  # 戻す載せ方
        self.error: str | None = None  # 最後に見られなかったわけ
        self.lock = threading.Lock()

    def check(self) -> None:
        try:
            game = self.probe()
        except Exception as e:  # noqa: BLE001  見られなくても、窓口は続ける
            message = f"{type(e).__name__}: {e}"
            if message != self.error:
                self.log(f"ゲームを見られなかった(載せ方は変えない): {message}")
            self.error = message
            return
        if self.error:
            self.log("ゲームを、また見られるようになった")
            self.error = None
        with self.lock:
            now = self.clock()
            if game:
                self.last_seen = now
                if self.playing is None:
                    self._started(game)
                elif game != self.playing:
                    self.log(f"ゲームが変わった: {self.playing} → {game}")
                    self.playing = game
                return
            if self.playing is not None and now - self.last_seen >= self.grace:
                self._ended()

    def _started(self, game: str) -> None:
        self.playing, self.since = game, time.time()
        if self.app.mode == "off":
            self.log(f"ゲームが始まった: {game}(もう off なので、何もしない)")
            self.reason = self.restore = None
            return
        self.restore = self.app.mode
        self.reason = f"ゲーム中: {game}"
        self.log(f"ゲームが始まった: {game}。モデルを降ろす({self.restore} → off)")
        self.app.set_mode("off", reason=self.reason)

    def _ended(self) -> None:
        game, self.playing, self.since = self.playing, None, None
        reason, restore, self.reason, self.restore = self.reason, self.restore, None, None
        if reason is None:
            self.log(f"ゲームが終わった: {game}")
            return
        if self.app.mode != "off" or self.app.off_reason != reason:
            self.log(f"ゲームが終わった: {game}(載せ方が手で変わっていたので、戻さない)")
            return
        self.log(f"ゲームが終わった: {game}。載せ方を戻す(off → {restore})")
        self.app.set_mode(restore)

    def run(self) -> None:
        while True:
            self.check()
            time.sleep(self.poll)

    def status(self) -> dict:
        return {"watch": True, "playing": self.playing, "since": self.since, "autoOff": self.reason is not None,
                "restoreMode": self.restore, "error": self.error}

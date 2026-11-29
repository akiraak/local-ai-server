#!/usr/bin/env python3
"""ゲームの見張り(`localai/games.py`)の試し。どのマシンでも動く(標準のライブラリだけ。Windows のコマンドと見分け方は偽物)。

    python3 tests/test_games.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from localai import config as configmod  # noqa: E402
from localai import games  # noqa: E402

TASKLIST = '''"System Idle Process","0","Services","0","8 K"
"steam.exe","1234","Console","1","120,000 K"
"Minecraft.Windows.exe","2222","Console","1","900,000 K"
'''
REG_APP = '''
HKEY_CURRENT_USER\\Software\\Valve\\Steam
    RunningAppID    REG_DWORD    0x1a2b4
'''
REG_PATH = '''
HKEY_CURRENT_USER\\Software\\Valve\\Steam
    SteamPath    REG_SZ    c:/program files (x86)/steam
'''


class FakeApp:
    """`server.App` の、見張りが使うところだけ。"""

    def __init__(self, mode: str = "keep"):
        self.mode, self.off_reason, self.calls = mode, None, []

    def set_mode(self, mode: str, start: bool = True, reason: str | None = None) -> None:
        self.mode, self.off_reason = mode, reason if mode == "off" else None
        self.calls.append((mode, reason))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Parsing(unittest.TestCase):
    def test_tasklist(self):
        self.assertEqual(games.parse_tasklist(TASKLIST), {"system idle process", "steam.exe", "minecraft.windows.exe"})

    def test_reg(self):
        self.assertEqual(games.parse_dword(games.parse_reg_value(REG_APP, "RunningAppID")), 0x1A2B4)
        self.assertEqual(games.parse_reg_value(REG_PATH, "SteamPath"), "c:/program files (x86)/steam")
        self.assertIsNone(games.parse_reg_value("ERROR: 見つからない", "RunningAppID"))
        self.assertEqual(games.parse_dword("0x0"), 0)
        self.assertIsNone(games.parse_dword("zz"))

    def test_windows_to_wsl(self):
        self.assertEqual(games.windows_to_wsl("c:/program files (x86)/steam"), Path("/mnt/c/program files (x86)/steam"))
        self.assertEqual(games.windows_to_wsl("D:\\\\SteamLibrary"), Path("/mnt/d/SteamLibrary"))
        self.assertIsNone(games.windows_to_wsl("relative"))

    def test_steam_app_name_from_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            main, other = Path(tmp) / "steam", Path(tmp) / "lib2"
            (main / "steamapps").mkdir(parents=True)
            (other / "steamapps").mkdir(parents=True)
            (other / "steamapps" / "appmanifest_42.acf").write_text('"AppState"\n{\n\t"appid"\t\t"42"\n\t"name"\t\t"Some Game"\n}\n')
            # libraryfolders.vdf の path は Windows の道。試しでは windows_to_wsl を通らない道を足せないので、直接並べる
            libs = games.steam_libraries(main)
            self.assertEqual(libs, [main])
            self.assertIsNone(games.steam_app_name(main, 42))
            orig = games.steam_libraries
            games.steam_libraries = lambda d: [main, other]
            try:
                self.assertEqual(games.steam_app_name(main, 42), "Some Game")
            finally:
                games.steam_libraries = orig


class Probe(unittest.TestCase):
    def fake_run(self, tasklist: str, running_app: str = REG_APP):
        calls = []

        def run(argv, capture_output, timeout):
            calls.append(argv)
            name = Path(argv[0]).name
            if name == "tasklist.exe":
                out = tasklist
            elif "RunningAppID" in argv:
                out = running_app
            else:
                out = REG_PATH
            return SimpleNamespace(stdout=out.encode(), returncode=0)

        return run, calls

    def test_listed_process_wins(self):
        run, _ = self.fake_run(TASKLIST)
        probe = games.WindowsProbe(["minecraft.windows.exe"], run=run)
        self.assertEqual(probe(), "minecraft.windows.exe")

    def test_steam_game(self):
        run, calls = self.fake_run(TASKLIST)
        probe = games.WindowsProbe([], run=run)
        self.assertEqual(probe(), f"Steam のアプリ(Steam {0x1A2B4})")
        probe()
        self.assertEqual(sum(1 for c in calls if "SteamPath" in c), 1)  # 名前は 1 度だけ引く

    def test_steam_ignored_or_not_running(self):
        run, _ = self.fake_run(TASKLIST)
        self.assertIsNone(games.WindowsProbe([], ignore_steam_apps={0x1A2B4}, run=run)())
        self.assertIsNone(games.WindowsProbe([], steam=False, run=run)())
        run, _ = self.fake_run(TASKLIST.replace("steam.exe", "notsteam.exe"))
        self.assertIsNone(games.WindowsProbe([], run=run)())  # Steam が動いていなければ、番号が残っていても見ない
        run, _ = self.fake_run(TASKLIST, REG_APP.replace("0x1a2b4", "0x0"))
        self.assertIsNone(games.WindowsProbe([], run=run)())

    def test_command_failures(self):
        def boom(argv, capture_output, timeout):
            raise subprocess.TimeoutExpired(argv, timeout)

        with self.assertRaises(games.ProbeError):
            games.WindowsProbe([], run=boom)()
        run, _ = self.fake_run("")
        with self.assertRaises(games.ProbeError):
            games.WindowsProbe([], run=run)()


class Watcher(unittest.TestCase):
    def setUp(self):
        self.app = FakeApp("keep")
        self.clock = Clock()
        self.game: str | None = None
        self.logs: list[str] = []
        self.w = games.GameWatcher(self.app, lambda: self.game, poll=5, grace=30, clock=self.clock, log=self.logs.append)

    def tick(self, seconds: float = 5) -> None:
        self.clock.now += seconds
        self.w.check()

    def test_start_turns_off_and_end_restores_after_grace(self):
        self.tick()
        self.assertEqual(self.app.calls, [])
        self.game = "theHunter(Steam 518790)"
        self.tick()
        self.assertEqual(self.app.calls, [("off", "ゲーム中: theHunter(Steam 518790)")])
        self.assertEqual(self.w.status()["autoOff"], True)
        self.tick()
        self.game = None
        self.tick(5)
        self.tick(20)
        self.assertEqual(self.app.mode, "off")  # まだ 25 秒
        self.game = "theHunter(Steam 518790)"  # 読み込みで入れ替わっただけ
        self.tick(5)
        self.game = None
        self.tick(29)
        self.assertEqual(self.app.mode, "off")
        self.tick(1)
        self.assertEqual(self.app.calls[-1], ("keep", None))
        self.assertEqual(self.w.status()["playing"], None)

    def test_restores_idle_too(self):
        self.app.mode = "idle"
        self.game = "g"
        self.tick()
        self.game = None
        self.tick(30)
        self.assertEqual(self.app.calls, [("off", "ゲーム中: g"), ("idle", None)])

    def test_manual_keep_during_game_is_respected(self):
        self.game = "g"
        self.tick()
        self.app.set_mode("keep")  # 手で
        self.tick()
        self.tick()
        self.assertEqual(self.app.mode, "keep")  # ゲームが続いていても、もう降ろさない
        self.game = None
        self.tick(30)
        self.assertEqual(self.app.calls, [("off", "ゲーム中: g"), ("keep", None)])  # 戻す頼みも出さない

    def test_manual_off_during_game_is_not_restored(self):
        self.game = "g"
        self.tick()
        self.app.set_mode("off")  # 手で降ろし直した(わけは無し)
        self.game = None
        self.tick(30)
        self.assertEqual(self.app.mode, "off")

    def test_already_off_is_left_alone(self):
        self.app.mode = "off"
        self.game = "g"
        self.tick()
        self.game = None
        self.tick(30)
        self.assertEqual(self.app.calls, [])

    def test_probe_errors_change_nothing_and_log_once(self):
        def broken():
            raise games.ProbeError("tasklist.exe が動かない")

        self.game = "g"
        self.tick()
        self.w.probe = broken
        for _ in range(3):
            self.tick(30)
        self.assertEqual(self.app.mode, "off")  # 見られないあいだは、戻しもしない
        self.assertEqual(sum("見られなかった" in m for m in self.logs), 1)
        self.w.probe = lambda: None
        self.tick(30)
        self.assertEqual(self.app.mode, "keep")


class Settings(unittest.TestCase):
    def test_defaults_and_values(self):
        c = configmod.Config.from_env({})
        self.assertEqual((c.game_watch, c.game_steam, c.game_processes, c.game_ignore_steam_apps, c.game_poll, c.game_grace), (False, True, [], set(), 5.0, 30.0))
        c = configmod.Config.from_env({"LOCAL_AI_GAME_WATCH": "1", "LOCAL_AI_GAME_STEAM": "0", "LOCAL_AI_GAME_PROCESSES": "a.exe, b.exe",
                                       "LOCAL_AI_GAME_IGNORE_STEAM_APPS": "250820,1", "LOCAL_AI_GAME_POLL": "0.1", "LOCAL_AI_GAME_GRACE": "10"})
        self.assertEqual((c.game_watch, c.game_steam, c.game_processes, c.game_ignore_steam_apps, c.game_poll, c.game_grace),
                         (True, False, ["a.exe", "b.exe"], {250820, 1}, 1.0, 10.0))
        with self.assertRaises(ValueError):
            configmod.Config.from_env({"LOCAL_AI_GAME_WATCH": "maybe"})


if __name__ == "__main__":
    unittest.main()

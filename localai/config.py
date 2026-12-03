"""設定。どれも環境変数で決める(リポジトリには、マシンごとの値を書かない)。

窓口(`server.py`)は、起きるときに、リポジトリの直下の `.env`(あれば。`LOCAL_AI_ENV_FILE` で場所を変えられる)を読んで、
まだ決まっていない環境変数に入れる。worker(子のプロセス)は、窓口の環境変数をそのまま受け継ぐ。

| 環境変数 | 既定 | 中身 |
|---|---|---|
| `LOCAL_AI_HOSTS` | `127.0.0.1` | 待ち受けるアドレス。`,` で区切って並べられる(例: `127.0.0.1,192.168.1.10`)。名前も書ける(待ち受けるときに 1 度だけ引く) |
| `LOCAL_AI_PORT` | `3041` | 待ち受けるポート |
| `LOCAL_AI_DATA_DIR` | `~/.local/share/local-ai-server` | 鍵、Python の環境、手本の声を置く場所(リポジトリの外) |
| `LOCAL_AI_TOKEN` | (無し) | API の鍵。無ければ `<DATA_DIR>/token` を使う(無ければ作る) |
| `HF_HOME` | `<DATA_DIR>/hf` | モデルの重みの置き場所 |
| `LOCAL_AI_MODE` | `keep` | モデルの載せ方。`keep`(ずっと載せる)/ `idle`(使われないと降ろす)/ `off`(降ろして、頼みを断る) |
| `LOCAL_AI_IDLE_SECONDS` | `600` | `idle` のとき、この秒数使われなければ降ろす |
| `LOCAL_AI_STT_MODEL` | `whisper-large-v3-turbo` | 文字にするモデル(`localai/asr.py` の `SPECS` の名前) |
| `LOCAL_AI_VOICES` | `models/tts/voices.json` | 声の一覧 |
| `LOCAL_AI_VOICE` | `girl-ja-s2` | 既定の声(声の一覧の名前) |
| `LOCAL_AI_VOICE_DIR` | `<DATA_DIR>/voice` | 手本の声の音の置き場所 |
| `LOCAL_AI_LIVE_MAX` | `4` | 流れてくる音の文字起こし(`/api/listen`)の、同時のつなぎの上限。つなぎ 1 本につき worker を 1 つ起こし、GPU のメモリを約 1.3 GB 使う |
| `LOCAL_AI_OCR_OMP_THREADS` | `4` | OCR(YomiToku)の worker で、PyTorch が CPU の計算に使うスレッドの数(`models/ocr/run.sh` が `OMP_NUM_THREADS` に入れる)。マシンを替えたら選び直す |
| `LOCAL_AI_OCR_CV_THREADS` | `8` | OCR(YomiToku)の worker で、OpenCV が使うスレッドの数(`localai/ocr.py`)。マシンを替えたら選び直す |
| `LOCAL_AI_GAME_WATCH` | `0` | `1` で、ゲームを見張り、ゲーム中はモデルを降ろす(`localai/games.py`。WSL の中から Windows のコマンドを呼ぶ) |
| `LOCAL_AI_GAME_KEEP_LIVE` | `1` | ゲーム中も、流れてくる音の文字起こし(`/api/listen`)を続けるか。`0` で、ゲーム中は止めて断る(手で `off` にしたときは、いつも止める) |
| `LOCAL_AI_GAME_STEAM` | `1` | 見張るとき、Steam のゲーム(`RunningAppID`)を見るか |
| `LOCAL_AI_GAME_PROCESSES` | (無し) | ゲームとみなすプログラムの名前。`,` で区切る(例: `Minecraft.Windows.exe`)。Steam の外のゲームのため |
| `LOCAL_AI_GAME_IGNORE_STEAM_APPS` | (無し) | ゲームとみなさない Steam の番号。`,` で区切る(ゲームでない Steam のアプリ) |
| `LOCAL_AI_GAME_POLL` | `5` | 見張る間隔(秒) |
| `LOCAL_AI_GAME_GRACE` | `30` | ゲームが見えなくなってから、載せ方を戻すまでの秒 |
| `LOCAL_AI_WINDOWS_SYSTEM32` | `/mnt/c/Windows/System32` | Windows のコマンド(`tasklist.exe`、`reg.exe`)の場所 |
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

MODES = ("keep", "idle", "off")


def load_env_file(path: Path | None = None) -> Path | None:
    """`.env` を読み、まだ決まっていない環境変数に入れる。読んだファイルを返す(無ければ None)。

    書き方は `名前=値` を 1 行に 1 つ。`#` で始まる行と空の行は飛ばす。値の前後の `"` と `'` は取る。
    """
    path = path or Path(os.environ.get("LOCAL_AI_ENV_FILE") or REPO / ".env").expanduser()
    if not path.is_file():
        return None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(name, value)
    return path


@dataclass
class Config:
    hosts: list[str] = field(default_factory=lambda: ["127.0.0.1"])
    port: int = 3041
    data_dir: Path = Path("~/.local/share/local-ai-server").expanduser()
    token: str | None = None
    mode: str = "keep"
    idle_seconds: float = 600.0
    stt_model: str = "whisper-large-v3-turbo"
    voices: Path = REPO / "models" / "tts" / "voices.json"
    voice: str = "girl-ja-s2"
    live_max: int = 4
    game_watch: bool = False
    game_keep_live: bool = True
    game_steam: bool = True
    game_processes: list[str] = field(default_factory=list)
    game_ignore_steam_apps: set[int] = field(default_factory=set)
    game_poll: float = 5.0
    game_grace: float = 30.0

    @classmethod
    def from_env(cls, env=None) -> "Config":
        env = os.environ if env is None else env
        hosts = [h.strip() for h in (env.get("LOCAL_AI_HOSTS") or "127.0.0.1").split(",") if h.strip()]
        mode = (env.get("LOCAL_AI_MODE") or "keep").strip().lower()
        if mode not in MODES:
            raise ValueError(f"LOCAL_AI_MODE は {' / '.join(MODES)} のどれか: {mode}")
        return cls(
            hosts=hosts or ["127.0.0.1"],
            port=int(env.get("LOCAL_AI_PORT") or 3041),
            data_dir=Path(env.get("LOCAL_AI_DATA_DIR") or "~/.local/share/local-ai-server").expanduser(),
            token=(env.get("LOCAL_AI_TOKEN") or "").strip() or None,
            mode=mode,
            idle_seconds=float(env.get("LOCAL_AI_IDLE_SECONDS") or 600),
            stt_model=env.get("LOCAL_AI_STT_MODEL") or "whisper-large-v3-turbo",
            voices=Path(env.get("LOCAL_AI_VOICES") or REPO / "models" / "tts" / "voices.json").expanduser(),
            voice=env.get("LOCAL_AI_VOICE") or "girl-ja-s2",
            live_max=max(1, int(env.get("LOCAL_AI_LIVE_MAX") or 4)),
            game_watch=flag(env.get("LOCAL_AI_GAME_WATCH"), False),
            game_keep_live=flag(env.get("LOCAL_AI_GAME_KEEP_LIVE"), True),
            game_steam=flag(env.get("LOCAL_AI_GAME_STEAM"), True),
            game_processes=split(env.get("LOCAL_AI_GAME_PROCESSES")),
            game_ignore_steam_apps={int(x) for x in split(env.get("LOCAL_AI_GAME_IGNORE_STEAM_APPS"))},
            game_poll=max(1.0, float(env.get("LOCAL_AI_GAME_POLL") or 5)),
            game_grace=max(0.0, float(env.get("LOCAL_AI_GAME_GRACE") or 30)),
        )


def split(value: str | None) -> list[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def flag(value: str | None, default: bool) -> bool:
    if value is None or not value.strip():
        return default
    v = value.strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"真か偽で書く(1 / 0): {value}")

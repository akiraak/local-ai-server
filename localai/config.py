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
        )

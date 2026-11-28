#!/usr/bin/env python3
"""文字を読み上げる worker。窓口(`server.py`)が、子のプロセスとして `run.sh` から起こす。GPU を使う。

やり取り(1 行ずつの JSON)と中身は `localai/tts.py`。ここは、声の一覧と、手本の音の置き場所を渡すだけ。

    ./setup.sh                                                              # 初回だけ。環境を作り、手本の声を置く
    echo '{"id": "1", "text": "こんにちは。", "lang": "ja"}' | models/tts/run.sh
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from localai import tts  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--voice", default=os.environ.get("LOCAL_AI_VOICE", "girl-ja-s2"), help="既定の声(声の一覧の名前)")
    args = parser.parse_args()
    voices_file = Path(os.environ.get("LOCAL_AI_VOICES") or HERE / "voices.json").expanduser()
    data_dir = Path(os.environ.get("LOCAL_AI_DATA_DIR") or "~/.local/share/local-ai-server").expanduser()
    voice_dir = Path(os.environ.get("LOCAL_AI_VOICE_DIR") or data_dir / "voice").expanduser()
    voices = json.loads(voices_file.read_text(encoding="utf-8"))
    tts.serve(voices, voice_dir, args.voice)


if __name__ == "__main__":
    main()

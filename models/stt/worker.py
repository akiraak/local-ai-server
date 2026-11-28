#!/usr/bin/env python3
"""録った声を文字にする worker。窓口(`server.py`)が、子のプロセスとして `run.sh` から起こす。GPU を使う。

やり取り(1 行ずつの JSON)と中身は `localai/stt.py`。ここは、モデルの名前を渡すだけ。

    ./setup.sh                                          # 初回だけ。Python の環境を作る
    models/stt/run.sh --model whisper-large-v3-turbo    # ふつうは server.py が起こす
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from localai import asr as models  # noqa: E402
from localai import stt  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default=os.environ.get("LOCAL_AI_STT_MODEL", "whisper-large-v3-turbo"), choices=sorted(models.SPECS))
    args = parser.parse_args()
    stt.serve(args.model)


if __name__ == "__main__":
    main()

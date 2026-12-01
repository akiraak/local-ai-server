#!/usr/bin/env python3
"""画像から文字を起こす worker(GLM-OCR)。窓口(`server.py`)が、`/api/ocr?model=glm-ocr` を頼まれたときに、子のプロセスとして `run.sh` から起こす。GPU を使う。

やり取り(1 行ずつの JSON)と中身は `localai/ocr_glm.py`。

    ./setup.sh --with-glm-ocr   # 初回だけ。Python の環境を作り、重みを取ってくる
    models/ocr-glm/run.sh       # ふつうは server.py が起こす
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from localai import ocr_glm  # noqa: E402

if __name__ == "__main__":
    ocr_glm.serve()

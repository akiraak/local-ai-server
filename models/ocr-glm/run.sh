#!/usr/bin/env bash
# 画像から文字を起こす worker(GLM-OCR)の入口。Python の環境を整えて worker.py を起こす。窓口(server.py)が起こす。
#   models/ocr-glm/run.sh
# 標準入力に頼み(1 行ずつの JSON)、標準出力に 1 行ずつの JSON。中身は localai/ocr_glm.py の頭。
# 環境が無ければ、先に ./setup.sh --with-glm-ocr で作る。
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
data="${LOCAL_AI_DATA_DIR:-$HOME/.local/share/local-ai-server}"
python="$data/venv-ocr-glm/bin/python"
if [ ! -x "$python" ]; then
  echo "環境が無い: $python。$(dirname "$(dirname "$here")")/setup.sh --with-glm-ocr で作る" >&2
  exit 1
fi
export HF_HOME="${HF_HOME:-$data/hf}"
export HF_HUB_DISABLE_TELEMETRY=1
exec "$python" "$here/worker.py" "$@"

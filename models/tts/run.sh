#!/usr/bin/env bash
# 読み上げの worker の入口。Python の環境を整えて worker.py を起こす。窓口(server.py)が起こす。
#   models/tts/run.sh [worker.py の引数]
# 標準入力に頼み(1 行ずつの JSON)、標準出力に 1 行ずつの JSON。中身は localai/tts.py の頭。
# 環境が無ければ、先に ./setup.sh で作る。
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
data="${LOCAL_AI_DATA_DIR:-$HOME/.local/share/local-ai-server}"
python="$data/venv-tts/bin/python"
if [ ! -x "$python" ]; then
  echo "環境が無い: $python。$(dirname "$(dirname "$here")")/setup.sh で作る" >&2
  exit 1
fi
export HF_HOME="${HF_HOME:-$data/hf}"
export HF_HUB_DISABLE_TELEMETRY=1
# HF_HUB_OFFLINE は付けない(qwen_tts が、読み込むときにモデルの情報を問い合わせるので、付けると動かない)。
exec "$python" "$here/worker.py" "$@"

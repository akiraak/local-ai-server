#!/usr/bin/env bash
# worker の Python の環境を、リポジトリの外に作り、モデルを取ってきて、手本の声を置く。GPU のあるマシンで動かす。
#   ./setup.sh [手本の音のあるフォルダ]
# 入れる版は models/stt/lock.txt と models/tts/lock.txt のとおり(RTX 3090 Ti、WSL2、CUDA 13 のドライバで動いた組み合わせ)。
# 環境は <LOCAL_AI_DATA_DIR>/venv-stt と venv-tts、重みは HF_HOME、手本の音は <LOCAL_AI_VOICE_DIR>(既定 <LOCAL_AI_DATA_DIR>/voice)。
# 設定はリポジトリの直下の .env(あれば)と環境変数から読む。
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$here/.env" ]; then set -a; . "$here/.env"; set +a; fi
data="${LOCAL_AI_DATA_DIR:-$HOME/.local/share/local-ai-server}"
data="${data/#\~/$HOME}"
export HF_HOME="${HF_HOME:-$data/hf}" HF_HUB_DISABLE_TELEMETRY=1
HF_HOME="${HF_HOME/#\~/$HOME}"
voice="${LOCAL_AI_VOICE_DIR:-$data/voice}"
voice="${voice/#\~/$HOME}"
voices="${LOCAL_AI_VOICES:-$here/models/tts/voices.json}"
src="${1:-${LOCAL_AI_VOICE_SRC:-}}"
mkdir -p "$data" "$voice"
for kind in stt tts; do
  venv="$data/venv-$kind"
  [ -x "$venv/bin/python" ] || python3 -m venv "$venv"
  "$venv/bin/pip" install --quiet --upgrade pip
  "$venv/bin/pip" install --quiet -r "$here/models/$kind/lock.txt"
  echo "できた: $venv"
done
"$data/venv-stt/bin/python" -c 'from huggingface_hub import snapshot_download; print(snapshot_download("mobiuslabsgmbh/faster-whisper-large-v3-turbo"))'
"$data/venv-tts/bin/python" -c 'from huggingface_hub import snapshot_download; print(snapshot_download("Qwen/Qwen3-TTS-12Hz-1.7B-Base"))'
# 手本の声(声の一覧の refs)。無いものを、引数のフォルダから同じ名前で写す。
missing=0
for name in $(python3 -c 'import json,sys; [print(r["audio"]) for v in json.load(open(sys.argv[1])).values() for r in v["refs"].values()]' "$voices"); do
  [ -f "$voice/$name" ] && continue
  if [ -n "$src" ] && [ -f "$src/$name" ]; then
    cp "$src/$name" "$voice/$name"
  else
    echo "手本の音が無い: $voice/$name(./setup.sh <手本の音のあるフォルダ> で写す)" >&2
    missing=1
  fi
done
ls -la "$voice"
exit "$missing"

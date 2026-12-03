#!/usr/bin/env bash
# OCR を速くする工夫を入れたあとの確かめ(docs/plans/archive/ocr-speedup.md の Step 4)。入れる前と後を、同じ測り方で測る。
#
#   TOKEN=<鍵> python3 tools/quiet_run.py --state work/ocr-speedup/<名前>.state.json -- tools/ocr_speedup_verify.sh <名前> <前のコードのフォルダ>
#
# - <前のコードのフォルダ> は、工夫を入れる前のこのリポジトリ(例: `git worktree add --detach <フォルダ> <入れる前のコミット>`)。
# - 1 つ目: `Reader` を直に呼ぶ(`tools/ocr_speedup_runs.sh`)。工夫を入れない `Reader` と、入っている工夫ごとの `Reader`(`OMP_NUM_THREADS` は
#   `models/ocr/run.sh` と同じ値)。書く先は `work/ocr-speedup/<名前>.*`。
# - 2 つ目: 窓口の `/api/ocr` ごし(`tools/ocr_compare.py`)。前のコードと、いまのコードで、試しの窓口を別のポート(`VERIFY_PORT`。既定 3044、
#   127.0.0.1 だけ)に 1 つずつ起こし、試しの画像を `VERIFY_REPEAT` 回(既定 4)通す。返った Markdown が、調査のときの文字と同じかも見る。
#   書く先は `work/ocr-speedup/<名前>-api-before/` と `<名前>-api-after/`(`compare.json`、`out/`、`server.log`)。
# - 試しの窓口は、`.env` を読まず(`LOCAL_AI_ENV_FILE=/dev/null`)、`idle`(頼まれたモデルだけ起こす)、ゲームの見張り無しで起こす。鍵は、いつもの窓口と同じ。
# - 動いている窓口にほかの頼みを断らせてから流す(`tools/quiet_run.py` で包む。試しの窓口は 127.0.0.1 だけなので、ほかのマシンからは届かない)。
# - 場所は環境変数で変えられる: `OCR_SET`(試しの画像の `set1/`)、`OCR_EXPECTED`(調査のときの文字。既定は `set1/` の隣の `out/yomitoku-dewarp`)、
#   `LOCAL_AI_DATA_DIR`。`tools/ocr_speedup_runs.sh` のものも。
set -euo pipefail

NAME=${1:?名前(書く先のファイルの名前)が要る}
BEFORE=${2:?前のコードのフォルダが要る}
REPO=$(cd "$(dirname "$0")/.." && pwd)
SET=${OCR_SET:-$HOME/.local/share/spark-ai-lab/image-ocr/set1}
EXPECTED=${OCR_EXPECTED:-$(dirname "$SET")/out/yomitoku-dewarp}
PORT=${VERIFY_PORT:-3044}
REPEAT=${VERIFY_REPEAT:-4}
WORK=$REPO/work/ocr-speedup
: "${TOKEN:?TOKEN(窓口の鍵)が要る}"

"$REPO/tools/ocr_speedup_runs.sh" "$NAME" '' 'omp4 --shipped'

api() {  # api <前か後か> <コードのフォルダ>
  local out=$WORK/$NAME-api-$1 pid
  mkdir -p "$out"
  (cd "$2" && exec env -u LOCAL_AI_TOKEN LOCAL_AI_ENV_FILE=/dev/null LOCAL_AI_HOSTS=127.0.0.1 LOCAL_AI_PORT="$PORT" LOCAL_AI_MODE=idle LOCAL_AI_GAME_WATCH=0 \
    setsid python3 -u server.py) > "$out/server.log" 2>&1 &
  pid=$!
  # shellcheck disable=SC2064  # いまの pid で止める
  trap "kill -TERM -- -$pid 2>/dev/null || kill -TERM $pid 2>/dev/null || true" EXIT
  for _ in $(seq 60); do
    python3 -c "import urllib.request, sys; urllib.request.urlopen('http://127.0.0.1:$PORT/health', timeout=2)" 2>/dev/null && break
    sleep 0.5
  done
  HOST=127.0.0.1 PORT=$PORT python3 "$REPO/tools/ocr_compare.py" "$SET" "$EXPECTED" --repeat "$REPEAT" --work "$out" > "$out/compare.log" 2>&1 || echo "ocr_compare が失敗した($1)" >&2
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  trap - EXIT
  sleep 3  # worker が終わって、GPU のメモリが空くのを待つ
}

api before "$BEFORE"
api after "$REPO"

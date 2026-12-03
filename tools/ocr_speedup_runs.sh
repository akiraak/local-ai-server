#!/usr/bin/env bash
# OCR を速くする手法を、続けて測る(docs/plans/archive/ocr-speedup.md の Step 2)。`tools/ocr_speedup_bench.py` を、渡した数だけ流す。
#
#   TOKEN=<鍵> python3 tools/quiet_run.py --state work/ocr-speedup/<名前>.state.json -- \
#     tools/ocr_speedup_runs.sh <名前> '' '--tune serial' 'omp1 --tune rep-fast' '--parts --sync --tune serial'
#
# - 2 つ目からの引数が、1 本ずつ。中身は `ocr_speedup_bench.py` に足す引数(空なら、何もしない 1 本)。頭に `omp1`(`omp2`、`omp4` …)を
#   付けると、その 1 本を `OMP_NUM_THREADS=1`(2、4 …)で流す。頭に `名前=値` を並べると、その環境変数を付けて流す(例: `OMP_WAIT_POLICY=passive`)。
# - 書く先(リポジトリに入れない): `work/ocr-speedup/<名前>.jsonl`、`<名前>.log`、`<名前>.summary.md`(spark-ai-lab の `ocr_tune_summary.py` の表)、
#   `<名前>.env.txt`(版と `nvidia-smi`)。
# - 場所は環境変数で変えられる: `BENCH_DIR`(spark-ai-lab の道具)、`OCR_SET`(試しの画像の `set1/`)、`LOCAL_AI_DATA_DIR`、`OCR_PY`(Python。既定は `venv-ocr`)。
set -euo pipefail

NAME=${1:?名前(書く先のファイルの名前)が要る}
shift
REPO=$(cd "$(dirname "$0")/.." && pwd)
DATA=${LOCAL_AI_DATA_DIR:-$HOME/.local/share/local-ai-server}
BENCH_DIR=${BENCH_DIR:-$HOME/spark-ai-lab/experiments/spark-local-ai-bench}
SET=${OCR_SET:-$HOME/.local/share/spark-ai-lab/image-ocr/set1}
PY=${OCR_PY:-$DATA/venv-ocr/bin/python}
WORK=$REPO/work/ocr-speedup
OUT=$WORK/$NAME.jsonl
export HF_HOME=${HF_HOME:-$DATA/hf} HF_HUB_DISABLE_TELEMETRY=1

mkdir -p "$WORK"
rm -f "$OUT"
{
  date -Is
  "$PY" -c 'import sys, torch; from importlib.metadata import version; print("python", sys.version.split()[0], "torch", torch.__version__, "yomitoku", version("yomitoku"), "torch のスレッド", torch.get_num_threads())'
  nvidia-smi --query-gpu=name,driver_version,memory.used,memory.total,utilization.gpu,temperature.gpu --format=csv
  free -h
} > "$WORK/$NAME.env.txt" 2>&1

for spec in "$@"; do
  vars=()
  while :; do
    read -r first rest <<< "$spec" || true
    if [[ $first =~ ^omp([0-9]+)$ ]]; then vars+=("OMP_NUM_THREADS=${BASH_REMATCH[1]}"); spec=$rest
    elif [[ $first =~ ^[A-Z_][A-Z0-9_]*= ]]; then vars+=("$first"); spec=$rest
    else break; fi
  done
  # shellcheck disable=SC2086  # 引数を空白で分ける
  env "${vars[@]}" "$PY" "$REPO/tools/ocr_speedup_bench.py" "$SET" --out "$OUT" --label "$NAME" --bench-dir "$BENCH_DIR" $spec
done > "$WORK/$NAME.log" 2>&1
python3 "$BENCH_DIR/ocr_tune_summary.py" "$OUT" --truth "$SET/truth" > "$WORK/$NAME.summary.md"

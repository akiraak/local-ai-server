#!/usr/bin/env bash
# OCR(YomiToku)を速くする工夫を、工夫ごとに測る(docs/plans/archive/ocr-speedup.md の Step 1)。GPU のあるマシン(titan)で動かす。
#
#   TOKEN=<鍵> python3 tools/quiet_run.py --state work/ocr-speedup/<名前>.state.json -- tools/ocr_tune_bench.sh <名前>
#
# - 測る道具は、spark-ai-lab の `experiments/spark-local-ai-bench/`(`bench_local.py ocr`、`ocr_tune.py`、`ocr_tune_summary.py`)。
#   `localai/ocr.py` の `Reader` を、窓口を通さずに直に呼ぶ。工夫は、動かしているあいだだけ入れる。
# - 流すのは 6 本: 何もしない、`rep-fast`、`tf32`、`tf32,rep-fast`、`tf32,rep-fast` を `OMP_NUM_THREADS=1` で、
#   `rep-fast` を `OMP_NUM_THREADS=1` で(6 本目は、2 回目の測りから足した。文字が変わらない組み合わせを見るため)。
#   どれも、試しの 17 枚を、数えない 1 回のあと 5 回ずつ。
# - 書く先(リポジトリに入れない): `work/ocr-speedup/<名前>.jsonl`(1 回ごとの秒と文字)、`<名前>.log`、`<名前>.summary.md`(表)、
#   `<名前>.env.txt`(版と `nvidia-smi`)。
# - 場所は環境変数で変えられる: `BENCH_DIR`(道具)、`OCR_SET`(試しの画像の `set1/`)、`LOCAL_AI_DATA_DIR`。
set -euo pipefail

NAME=${1:?名前(書く先のファイルの名前)が要る}
REPO=$(cd "$(dirname "$0")/.." && pwd)
DATA=${LOCAL_AI_DATA_DIR:-$HOME/.local/share/local-ai-server}
BENCH_DIR=${BENCH_DIR:-$HOME/spark-ai-lab/experiments/spark-local-ai-bench}
SET=${OCR_SET:-$HOME/.local/share/spark-ai-lab/image-ocr/set1}
PY=$DATA/venv-ocr/bin/python
WORK=$REPO/work/ocr-speedup
OUT=$WORK/$NAME.jsonl
export HF_HOME=${HF_HOME:-$DATA/hf} HF_HUB_DISABLE_TELEMETRY=1

mkdir -p "$WORK"
rm -f "$OUT"
{
  date -Is
  "$PY" -c 'import sys, torch; from importlib.metadata import version; print("python", sys.version.split()[0], "torch", torch.__version__, "yomitoku", version("yomitoku"), "cudnn", torch.backends.cudnn.version(), "matmul の TF32", torch.backends.cuda.matmul.allow_tf32, "cudnn の TF32", torch.backends.cudnn.allow_tf32, "torch のスレッド", torch.get_num_threads())'
  echo "CPU の数 $(nproc)"
  nvidia-smi --query-gpu=name,driver_version,memory.used,memory.total,utilization.gpu,temperature.gpu --format=csv
  free -h
} > "$WORK/$NAME.env.txt" 2>&1

cd "$BENCH_DIR"
run() { "$PY" bench_local.py ocr --label "$NAME" --repo "$REPO" --images "$SET" --out "$OUT" --repeats 5 --tune "$1"; }
{
  run ""
  run rep-fast
  run tf32
  run tf32,rep-fast
  OMP_NUM_THREADS=1 run tf32,rep-fast
  OMP_NUM_THREADS=1 run rep-fast
} > "$WORK/$NAME.log" 2>&1
python3 ocr_tune_summary.py "$OUT" --truth "$SET/truth" > "$WORK/$NAME.summary.md"

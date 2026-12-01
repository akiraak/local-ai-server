#!/usr/bin/env python3
"""動いている窓口の `POST /api/ocr?model=<名前>` に、作った試しの画像を全部通し、正解と比べる(CER)。標準のライブラリだけで動く。

    TOKEN=<鍵> PORT=3044 python3 tools/ocr_models_check.py <試しの画像のフォルダ> --model glm-ocr [--model yomitoku] [--repeat 2]

- 試しの画像のフォルダは、spark-ai-lab の画像の調査の `set1/`(`manifest.json`、`images/`、`truth/<名前>.txt`)。
- 比べる前に、Markdown の飾りを除き、`localai/textnorm.py` の `normalize` でそろえ、空白を除いて 1 文字ずつ比べる
  (spark-ai-lab の調査の `score.py` と同じ考え。CER は読む順も込み)。比べるのは返りの `text`。
- 秒は、頼んでから返りが届くまでと、返りの `modelSeconds`。`--repeat` で全部を何回か通す(はじめの回は、worker を起こす秒を含む)。
- GPU のメモリは、`nvidia-smi` があれば、始める前と、モデルごとに通し終えたあとの全体の値(MiB)。
- 返った文字と数字は `work/ocr-models/`(リポジトリに入れない)に書く: `out/<モデル>/<名前>.md`、`.txt`、`check.json`。
- 使った結果: docs/plans/archive/ocr-models-results.md。
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from localai import textnorm  # noqa: E402

HOST, PORT, TOKEN = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "3041")), os.environ["TOKEN"]
WORK = ROOT / "work" / "ocr-models"


def gpu_used_mib() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(out.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def ocr(data: bytes, model: str) -> tuple[int, dict, float]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=900)
    t0 = time.monotonic()
    conn.request("POST", f"/api/ocr?model={model}", data, {"Authorization": f"Bearer {TOKEN}"})
    r = conn.getresponse()
    body = json.loads(r.read())
    seconds = time.monotonic() - t0
    conn.close()
    return r.status, body, seconds


def chars(text: str) -> list[str]:
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-|: ]{3,}\s*$", "", text, flags=re.M)
    text = text.replace("|", " ").replace("**", "").replace("```", "").replace("\\", "")
    return textnorm.tokens(text, "char")


def cer(ref: str, hyp: str) -> float:
    r, h = chars(ref), chars(hyp)
    return textnorm.edit_distance(r, h) / len(r) if r else 0.0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set", type=Path)
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    manifest = json.loads((a.set / "manifest.json").read_text(encoding="utf-8"))
    names = [n for n in manifest if not a.only or n in a.only]
    result = {"host": HOST, "port": PORT, "gpu_before": gpu_used_mib(), "models": {}}
    for model in a.model:
        out = WORK / "out" / model
        out.mkdir(parents=True, exist_ok=True)
        rows: dict[str, dict] = {}
        for rnd in range(a.repeat):
            for name in names:
                data = (a.set / manifest[name]["image"]).read_bytes()
                status, body, seconds = ocr(data, model)
                if status != 200:
                    print(f"{model} {name}: {status} {body}")
                    rows[name] = {"status": status, "error": body.get("error")}
                    continue
                truth = (a.set / "truth" / f"{name}.txt").read_text(encoding="utf-8")
                row = rows.setdefault(name, {"seconds": [], "model_seconds": []})
                row["seconds"].append(round(seconds, 2))
                row["model_seconds"].append(body.get("modelSeconds"))
                row.update(cer=round(cer(truth, body["text"]), 4), truncated=body.get("truncated"), chars=len(body["text"]))
                (out / f"{name}.md").write_text(body["markdown"] + "\n", encoding="utf-8")
                (out / f"{name}.txt").write_text(body["text"] + "\n", encoding="utf-8")
                print(f"{model} {rnd + 1} {name}: {seconds:.2f} 秒(モデル {body.get('modelSeconds')})CER {row['cer']:.4f}"
                      f"{' 打ち切り' if body.get('truncated') else ''}", flush=True)
        ok = [r for r in rows.values() if "cer" in r]
        last = [r["model_seconds"][-1] for r in ok]
        result["models"][model] = {
            "gpu_after": gpu_used_mib(),
            "cer_mean": round(statistics.mean(r["cer"] for r in ok), 4) if ok else None,
            "model_seconds_median": statistics.median(last) if last else None,
            "truncated": sorted(n for n, r in rows.items() if r.get("truncated")),
            "images": rows,
        }
        print(f"{model}: CER の平均 {result['models'][model]['cer_mean']}、モデルの秒の中央値 {result['models'][model]['model_seconds_median']}、"
              f"GPU 全体 {result['models'][model]['gpu_after']} MiB")
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "check.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

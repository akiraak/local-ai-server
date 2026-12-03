#!/usr/bin/env python3
"""動いている窓口の `POST /api/ocr` に、試しの画像を全部通し、spark-ai-lab の調査のときに出た文字と同じかを比べる。標準のライブラリだけで動く。

    TOKEN=<鍵> PORT=3044 python3 tools/ocr_compare.py <試しの画像のフォルダ> <調査のときの文字のフォルダ> [--repeat 3] [--work <書く先>]

- 試しの画像のフォルダは、spark-ai-lab の調査の `set1/`(`manifest.json` と `images/`)。
- 調査のときの文字のフォルダは、調査の `out/yomitoku-dewarp/`(`<名前>.txt` に Markdown)。
- 返った `markdown` が、調査のときの文字と(前後の空白を除いて)同じかを見る。違えば、違う最初の場所を出す。
- 秒は、頼んでから返りが届くまで(呼ぶマシンで測る)と、返りの `modelSeconds`。`--repeat` で、全部を何回か通す(2 回目からの秒を見る)。
- GPU のメモリは、`nvidia-smi` があれば、始める前と終えたあとの全体の値(MiB)。
- 返った文字と数字は `work/image-ocr/`(リポジトリに入れない。`--work` で変えられる)に書く: `out/<名前>.md`、`out/<名前>.txt`(`text`)、`compare.json`。
- 使った結果: docs/plans/archive/image-ocr-results.md。
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import statistics
import subprocess
import time
from pathlib import Path

HOST, PORT, TOKEN = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "3041")), os.environ["TOKEN"]
WORK = Path(__file__).resolve().parents[1] / "work" / "image-ocr"


def gpu_used_mib() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(out.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def ocr(data: bytes) -> tuple[int, dict, float]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=300)
    t0 = time.monotonic()
    conn.request("POST", "/api/ocr", data, {"Authorization": f"Bearer {TOKEN}"})
    r = conn.getresponse()
    body = json.loads(r.read())
    seconds = time.monotonic() - t0
    conn.close()
    return r.status, body, seconds


def first_diff(a: str, b: str) -> str:
    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return f"{n} 字目: 返り {a[max(0, n - 20):n + 20]!r} / 調査 {b[max(0, n - 20):n + 20]!r}"


def main() -> None:
    global WORK
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set", type=Path)
    ap.add_argument("expected", type=Path)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--work", type=Path, default=WORK)
    a = ap.parse_args()
    WORK = a.work
    manifest = json.loads((a.set / "manifest.json").read_text(encoding="utf-8"))
    (WORK / "out").mkdir(parents=True, exist_ok=True)
    gpu_before = gpu_used_mib()
    rows: dict[str, dict] = {}
    for rnd in range(1, a.repeat + 1):
        for name, info in manifest.items():
            status, body, seconds = ocr((a.set / info["image"]).read_bytes())
            row = rows.setdefault(name, {"seconds": [], "modelSeconds": []})
            if status != 200:
                row["error"] = f"{status}: {body.get('error')}"
                print(f"{rnd} 回目 {name}: {row['error']}", flush=True)
                continue
            row["seconds"].append(round(seconds, 3))
            row["modelSeconds"].append(body["modelSeconds"])
            if rnd == 1:
                expected = (a.expected / f"{name}.txt").read_text(encoding="utf-8").strip()
                got = body["markdown"].strip()
                row.update(same=got == expected, chars=len(got), textChars=len(body["text"]), size=[body["width"], body["height"]])
                if not row["same"]:
                    row["diff"] = first_diff(got, expected)
                (WORK / "out" / f"{name}.md").write_text(body["markdown"] + "\n", encoding="utf-8")
                (WORK / "out" / f"{name}.txt").write_text(body["text"] + "\n", encoding="utf-8")
            print(f"{rnd} 回目 {name}: {seconds:.2f} 秒(モデル {body['modelSeconds']} 秒)" + ("" if row.get("same", True) else f"、違う: {row['diff']}"), flush=True)
    later = [s for r in rows.values() for s in r["seconds"][1:]] or [s for r in rows.values() for s in r["seconds"]]
    summary = {
        "images": len(rows), "same": sum(1 for r in rows.values() if r.get("same")), "errors": sum(1 for r in rows.values() if "error" in r),
        "secondsMedian": round(statistics.median(later), 3), "secondsMax": max(later),
        "gpuUsedMiB": {"before": gpu_before, "after": gpu_used_mib()},
    }
    (WORK / "compare.json").write_text(json.dumps({"summary": summary, "images": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()

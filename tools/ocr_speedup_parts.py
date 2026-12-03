#!/usr/bin/env python3
"""`tools/ocr_speedup_bench.py --parts` の結果(jsonl)から、部品ごとの秒の表を作る。標準のライブラリだけで動く。

    python3 tools/ocr_speedup_parts.py work/ocr-speedup/<名前>.jsonl [--variant <variant>] [--per-image]

- 秒は、画像ごとに、測った回の中央値を取って、全部の画像ぶんを足したもの。割合は、合計の秒(`model_seconds` を同じように足したもの)から。
- `--variant` を付けなければ、`parts` のある `variant` を全部出す。
- `--per-image` で、画像ごとの、いちばん上の部品の秒も出す。
- 部品の名前の意味は、`tools/ocr_speedup_bench.py` の `PARTS`。
"""

from __future__ import annotations

import argparse
import collections
import json
import statistics
from pathlib import Path

TOP = ("open", "dewarp", "det", "rec", "layout", "aggregate", "markdown", "plain")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    parser.add_argument("--variant")
    parser.add_argument("--per-image", action="store_true")
    args = parser.parse_args()
    runs: dict = collections.defaultdict(lambda: collections.defaultdict(list))
    for line in args.file.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("kind") == "ocr" and "parts" in row and args.variant in (None, row["variant"]):
            runs[row["variant"]][row["name"]].append(row)
    for variant, by_name in runs.items():

        def total(key) -> float:
            return sum(statistics.median(key(r) for r in rows) for rows in by_name.values())

        whole = total(lambda r: r["model_seconds"])
        names = sorted({k for rows in by_name.values() for r in rows for k in r["parts"]})
        print(f"\n## {variant}(合計 {whole:.2f} 秒、{len(by_name)} 枚)\n")
        print("| 部品 | 秒 | 割合 |\n|---|---|---|")
        for name in names:
            seconds = total(lambda r: r["parts"].get(name, 0.0))
            if name.endswith(".calls"):
                print(f"| {name} | {seconds:.0f} 回 | |")
            else:
                print(f"| {name} | {seconds:.3f} | {100 * seconds / whole:.1f}% |")
        rest = whole - total(lambda r: sum(r["parts"].get(k, 0.0) for k in TOP))
        print(f"| (いちばん上の部品に入らない残り) | {rest:.3f} | {100 * rest / whole:.1f}% |")
        if args.per_image:
            print("\n| 画像 | 秒 | " + " | ".join(TOP[:5]) + " |\n|---|---|" + "---|" * 5)
            for image, rows in sorted(by_name.items()):
                cells = " | ".join(f"{statistics.median(r['parts'].get(k, 0.0) for r in rows):.3f}" for k in TOP[:5])
                print(f"| {image} | {statistics.median(r['model_seconds'] for r in rows):.3f} | {cells} |")


if __name__ == "__main__":
    main()

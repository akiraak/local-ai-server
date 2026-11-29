#!/usr/bin/env python3
"""`POST /api/speak-stream` の `chunks` あり・なしを、最初の音までの秒、全部の秒、途切れないかで比べる。標準のライブラリだけで動く。

    HOST=<窓口の名前> TOKEN=<鍵> python3 tools/speak_chunks_bench.py

- 日本語の 2 文の文 6 つを、なし・ありで交互に頼む。どの頼みの前にも `warmup`(30 秒)を頼み、1.5 秒待つ。
- 秒は、頼んでから行が届くまで(呼ぶマシンで測る)。
- 余裕: 最初の音が届いたら鳴らし始め、届いた音を順につなげて鳴らすとして、「前の音を鳴らし終える時刻 − 次の音が届いた時刻」の一番小さい値。負なら途切れる。
- 使った結果: docs/plans/archive/speak-chunks-results.md の「Sx360 から LAN を通して測った」(2026-11-29)。
"""

import http.client
import json
import os
import statistics
import time

HOST, PORT, TOKEN = os.environ["HOST"], int(os.environ.get("PORT", "3041")), os.environ["TOKEN"]
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
TEXTS = [
    "朝の電車はいつもより空いていました。窓の外には、薄い雲が流れていました。",
    "新しい本を三冊買いました。週末にゆっくり読むつもりです。",
    "駅前のパン屋が、来月で閉まるそうです。小さいころから通っていた店でした。",
    "今日の会議は、予定より早く終わりました。残りの時間で、資料を見直します。",
    "庭のトマトが赤くなってきました。明日の朝に、いくつか取ろうと思います。",
    "雨が降りそうなので、傘を持って出かけます。帰りは少し遅くなるかもしれません。",
]


def post(path: str, body: dict):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=60)
    conn.request("POST", path, json.dumps(body), HEADERS)
    return conn, conn.getresponse()


def one(text: str, chunks: bool) -> dict:
    conn, _ = post("/api/warmup", {"seconds": 30})
    conn.close()
    time.sleep(1.5)
    t0 = time.monotonic()
    conn, r = post("/api/speak-stream", {"text": text, "chunks": True} if chunks else {"text": text})
    assert r.status == 200, r.status
    first, audio, kinds, arrivals = None, 0.0, [], []
    for line in r:
        row = json.loads(line)
        kinds.append(row["type"])
        if row["type"] == "audio":
            now = time.monotonic() - t0
            first = now if first is None else first
            arrivals.append((now, row["audio_seconds"]))
            audio += row["audio_seconds"]
    total = time.monotonic() - t0
    conn.close()
    play, margins = arrivals[0][0], []
    for (t, sec), (t_next, _) in zip(arrivals, arrivals[1:]):
        play = max(play, t) + sec
        margins.append(play - t_next)
    return {"first": first, "total": total, "audio": audio, "rows": len(arrivals), "last": kinds[-1], "margin": min(margins) if margins else None}


def main() -> None:
    results = {False: [], True: []}
    for i, text in enumerate(TEXTS):
        for chunks in ((False, True) if i % 2 == 0 else (True, False)):
            r = one(text, chunks)
            results[chunks].append(r)
            print("あり" if chunks else "なし", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}, flush=True)
    for chunks, rs in results.items():
        firsts = [r["first"] for r in rs]
        margins = [r["margin"] for r in rs if r["margin"] is not None]
        print("chunks あり" if chunks else "chunks なし",
              f"最初の音 中央 {statistics.median(firsts):.2f}(幅 {min(firsts):.2f}〜{max(firsts):.2f})",
              f"全部 中央 {statistics.median(r['total'] for r in rs):.2f}",
              f"音 中央 {statistics.median(r['audio'] for r in rs):.2f}",
              f"一番少ない余裕 {min(margins):.2f}" if margins else "")


if __name__ == "__main__":
    main()

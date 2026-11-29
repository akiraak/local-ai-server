#!/usr/bin/env python3
"""`POST /api/speak-stream` の `chunks` あり(細かい音をつないだもの)となしの WAV を作り、つなぎ目の飛びを数字で見る。標準のライブラリだけで動く。

    HOST=<窓口の名前> TOKEN=<鍵> python3 tools/speak_chunks_listen.py [出す先のフォルダ]

- 出す先の既定は `work/speak-chunks/`(`.gitignore` で外してある)。`<名前>-chunks.wav` と `<名前>-whole.wav` を並べて作る。聞き比べる用。
- つなぎ目: 細かい音の境目で、隣の標本との差が、音全体の隣の標本との差の 99% の値を超えていないかを数える。超えたら、ぷつっと鳴るおそれ。
- 使った結果: docs/plans/archive/speak-chunks-results.md の「つなぎ目」(2026-11-29)。
"""

import array
import base64
import http.client
import io
import json
import os
import sys
import wave
from pathlib import Path

HOST, PORT, TOKEN = os.environ["HOST"], int(os.environ.get("PORT", "3041")), os.environ["TOKEN"]
TEXTS = {
    "ja": "朝の電車はいつもより空いていました。窓の外には、薄い雲が流れていました。",
    "en": "The meeting ended earlier than planned. I will use the extra time to review the notes.",
    "ja-long": "駅前のパン屋が、来月で閉まるそうです。小さいころから通っていた店でした。最後の日には、いつものクロワッサンを買いに行こうと思います。",
}


def audio_rows(body: dict) -> tuple[list[dict], str]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=120)
    conn.request("POST", "/api/speak-stream", json.dumps(body), {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    r = conn.getresponse()
    assert r.status == 200, r.status
    rows = [json.loads(line) for line in r]
    conn.close()
    return [row for row in rows if row["type"] == "audio"], rows[-1]["type"]


def join(rows: list[dict], path: Path) -> tuple[array.array, list[int], float]:
    """音をつないで WAV に書く。返すのは、標本(16 ビット、1 チャンネルの前提)、つなぎ目の位置、秒。"""
    params, samples, bounds = None, array.array("h"), []
    for row in rows:
        with wave.open(io.BytesIO(base64.b64decode(row["wav"]))) as w:
            params = params or w.getparams()
            assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (params.framerate, 1, 2)
            if samples:
                bounds.append(len(samples))
            samples.extend(array.array("h", w.readframes(w.getnframes())))
    with wave.open(str(path), "wb") as w:
        w.setparams(params)
        w.writeframes(samples.tobytes())
    return samples, bounds, len(samples) / params.framerate


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "work" / "speak-chunks"
    out.mkdir(parents=True, exist_ok=True)
    for name, text in TEXTS.items():
        rows, end = audio_rows({"text": text, "chunks": True})
        samples, bounds, seconds = join(rows, out / f"{name}-chunks.wav")
        jumps = sorted(abs(samples[i] - samples[i - 1]) for i in range(1, len(samples)))
        p99 = jumps[int(len(jumps) * 0.99)]
        at = [abs(samples[b] - samples[b - 1]) for b in bounds]
        print(f"{name} chunks: 音 {len(rows)} 個、{seconds:.2f} 秒、終わりの行 {end}。つなぎ目 {len(at)} 個の差 {at}、"
              f"ふだんの差 中央 {jumps[len(jumps) // 2]}・99% {p99}、99% を超えたつなぎ目 {sum(d > p99 for d in at)}")
        rows, end = audio_rows({"text": text})
        _, _, seconds = join(rows, out / f"{name}-whole.wav")
        print(f"{name} whole: 音 {len(rows)} 個、{seconds:.2f} 秒、終わりの行 {end}")
    print(f"出した先: {out}")


if __name__ == "__main__":
    main()

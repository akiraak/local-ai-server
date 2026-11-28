#!/usr/bin/env python3
"""`localai/speechparts.py` の試し。標準のライブラリだけで動く。

pm-voice のサーバは、この部品を呼んで分ける(2026-11-26 から)。サーバの数字での分かれ方は、`apps/pm-voice/server/test_server.py` で試す。

    python3 tests/test_speechparts.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from localai import speechparts  # noqa: E402

TEXTS = [
    "はい。直しました。テストは20個とも通り、titanのサーバも起こし直してあります。iPhoneからはまだ試していないので、次に使うときに、返事が空にならないかを見てください。コミットとプッシュは、まだしていません。",
    "秋の夜には、落ち葉の道を歩く夢を見ます。風が吹くと、金色の葉がゆっくり舞い上がります。遠くで、誰かが笛を吹いています。月の光が、水たまりに映って揺れています。目が覚めると、少しだけ寂しい気持ちになります。",
    "Done. I fixed the watcher so that it waits for the final line of the reply, and all twenty tests pass. The server on titan has been restarted, but I have not tried it from the phone yet.",
    "足しました。" * 12,
    "はい。iPhoneからはまだ試していないので、次に使うときに、返事が空にならないかを見てください。",
    "見出しだけの行\n次の行も、終わりの記号が無い",
    "はい。OK, done. 次へ進みます。",
]


class Split(unittest.TestCase):
    def test_keeps_all_text_in_order(self):
        for text in TEXTS:
            parts = speechparts.split(text.splitlines(), close=False)
            joined = "".join(p["text"] for p in parts).replace(" ", "")
            self.assertEqual(joined, "".join(text.split()), text)
            self.assertTrue(all(p["text"] and len(p["text"]) <= 300 for p in parts))

    def test_first_part_is_short(self):
        parts = speechparts.split([TEXTS[0]])
        self.assertEqual(parts[0], {"text": "はい。直しました。", "lang": "ja"})
        self.assertGreater(len(parts), 1)

    def test_short_text_is_one_part(self):
        self.assertEqual(speechparts.split(["はい、直しました。"]), [{"text": "はい、直しました。", "lang": "ja"}])
        self.assertEqual(speechparts.split([""]), [])
        self.assertEqual(speechparts.split([]), [])

    def test_fixed_lang_is_used_for_every_part(self):
        parts = speechparts.split([TEXTS[6]], lang="ja")
        self.assertTrue(all(p["lang"] == "ja" for p in parts))
        mixed = speechparts.split([TEXTS[6]])
        self.assertEqual([p["lang"] for p in mixed], ["ja", "en", "ja"])

    def test_close_adds_final_mark_only_when_asked(self):
        closed = speechparts.split(TEXTS[5].splitlines())
        self.assertTrue(all(p["text"].endswith("。") for p in closed))
        raw = speechparts.split(TEXTS[5].splitlines(), close=False)
        self.assertFalse(raw[-1]["text"].endswith("。"))

    def test_estimated_waits_stay_within_gap(self):
        timing = speechparts.Timing()
        for text in TEXTS[:2] + TEXTS[3:4]:
            parts = speechparts.split([text], timing=timing)
            ready = end = 0.0
            for n, p in enumerate(parts):
                ready += timing.synth_seconds(p["text"], p["lang"])
                if n:
                    self.assertLessEqual(ready - end, timing.gap + 1e-6, (text, p))
                end = max(ready, end) + timing.audio_seconds(p["text"], p["lang"]) - (timing.head_trim if n == 0 else 0.0)

    def test_later_gap_shortens_only_the_later_parts(self):
        text = TEXTS[1]  # 短い文が 5 つ
        same = speechparts.split([text], timing=speechparts.Timing(overhead=0.6))
        self.assertEqual(speechparts.split([text], timing=speechparts.Timing(overhead=0.6, later_gap=1.5)), same)  # 既定は gap と同じ
        timing = speechparts.Timing(overhead=0.6, later_gap=0.3)
        tight = speechparts.split([text], timing=timing)
        self.assertEqual(tight[0], same[0])  # 1 つ目(最初の音までの秒)は変わらない
        self.assertLess(len(tight[1]["text"]), len(same[1]["text"]))
        self.assertEqual("".join(p["text"] for p in tight), "".join(p["text"] for p in same))
        ready = end = 0.0
        for n, p in enumerate(tight):
            ready += timing.synth_seconds(p["text"], p["lang"])
            if n:
                self.assertLessEqual(ready - end, timing.later_gap + 1e-6, p)
            end = max(ready, end) + timing.audio_seconds(p["text"], p["lang"]) - (timing.head_trim if n == 0 else 0.0)


if __name__ == "__main__":
    unittest.main()

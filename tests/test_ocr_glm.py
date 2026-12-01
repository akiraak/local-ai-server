#!/usr/bin/env python3
"""画像から文字を起こす worker(GLM-OCR、`localai/ocr_glm.py`)のうち、モデルを使わないところの試し。GPU も transformers も要らない。

    python3 tests/test_ocr_glm.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from localai import ocr_glm  # noqa: E402


class Repetition(unittest.TestCase):
    def test_normal_text_is_kept(self):
        self.assertIsNone(ocr_glm.repetition(""))
        self.assertIsNone(ocr_glm.repetition("見出し\n\n本文の一行目\n本文の二行目\n"))
        self.assertIsNone(ocr_glm.repetition("同じ\n" * (ocr_glm.REPEAT_LINES - 1)))  # 少しなら繰り返してもよい
        self.assertIsNone(ocr_glm.repetition("".join(f"{i} 番目の文。" for i in range(100))))  # 改行の無い長い段落
        self.assertIsNone(ocr_glm.repetition("-" * 100 + "\n本文"))  # 区切りの線

    def test_repeated_lines(self):
        text = "前の行\n" + "0 0 0\n\n" * 10 + "0 0"
        cut = ocr_glm.repetition(text)
        self.assertEqual(text[:cut], "前の行\n0 0 0\n")

    def test_repeated_chars(self):
        text = "合計 ¥1,200\n" + "■" * 600
        self.assertEqual(text[:ocr_glm.repetition(text)], "合計 ¥1,200\n■")
        text = "見出し\n" + "ab" * 300
        self.assertEqual(text[:ocr_glm.repetition(text)], "見出し\nab")

    def test_blank_tail_is_not_repetition(self):
        self.assertIsNone(ocr_glm.repetition("本文" + " " * 600))


class PlainText(unittest.TestCase):
    def test_strips_markdown(self):
        md = "# 見出し\n\n**太字**の文\n\n```bash\n$ ls -l\n```\n\n| 名前 | 値 |\n| --- | :---: |\n| a | 1 |\n\n\n\n終わり"
        self.assertEqual(ocr_glm.plain_text(md), "見出し\n\n太字の文\n\n$ ls -l\n\n名前\t値\na\t1\n\n終わり")

    def test_plain_lines_stay(self):
        self.assertEqual(ocr_glm.plain_text("品名 数量 単価\n椅子 4 9,800\n"), "品名 数量 単価\n椅子 4 9,800")


if __name__ == "__main__":
    unittest.main()

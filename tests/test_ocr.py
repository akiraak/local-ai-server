#!/usr/bin/env python3
"""画像から文字を起こす worker の中身(`localai/ocr.py`)の、GPU も yomitoku も要らない試し。

    python3 tests/test_ocr.py
"""

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from localai import ocr  # noqa: E402

try:
    from PIL import Image
except ImportError:  # Pillow の無い環境では、画像を開く試しを飛ばす
    Image = None


def cell(row, col, contents):
    return NS(row=row, col=col, row_span=1, col_span=1, contents=contents)


class PlainText(unittest.TestCase):
    def test_order_paragraphs_and_tables(self):
        results = NS(
            paragraphs=[NS(order=2, contents="後の段落\n二行目", role=None), NS(order=0, contents="見出し", role="section_headings"),
                        NS(order=3, contents="  ", role=None)],
            tables=[NS(order=1, n_row=2, n_col=3, cells=[cell(1, 1, "名前"), cell(1, 2, "値"), cell(2, 1, "a"), cell(2, 2, "1\n2"), cell(2, 3, "[x]")])],
        )
        self.assertEqual(ocr.plain_text(results), "見出し\n\n名前\t値\na\t1 2\t[x]\n\n後の段落\n二行目")

    def test_empty(self):
        self.assertEqual(ocr.plain_text(NS(paragraphs=[], tables=[])), "")


@unittest.skipIf(Image is None, "Pillow が無い")
class OpenImage(unittest.TestCase):
    def encode(self, image, fmt, **kw) -> bytes:
        buf = io.BytesIO()
        image.save(buf, fmt, **kw)
        return buf.getvalue()

    def test_exif_orientation_is_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # 右に 90 度回して見る
        data = self.encode(Image.new("RGB", (40, 20), "white"), "JPEG", exif=exif)
        image = ocr.open_image(data)
        self.assertEqual((image.size, image.mode), ((20, 40), "RGB"))

    def test_rejects(self):
        for bad in (b"", b"not an image"):
            with self.assertRaises(ValueError):
                ocr.open_image(bad)
        data = self.encode(Image.new("L", (10, 10)), "PNG")
        old, ocr.MAX_PIXELS = ocr.MAX_PIXELS, 99
        try:
            with self.assertRaisesRegex(ValueError, "大きすぎる"):
                ocr.open_image(data)
        finally:
            ocr.MAX_PIXELS = old


class SpeedUp(unittest.TestCase):
    """速くする工夫の、入れ方(GPU も yomitoku も要らないところ)。"""

    def fake_source(self) -> str:
        return "def forward(self):\n" + ocr.FORWARD_EDITS[0][0] + "        if (True\n            " + ocr.FORWARD_EDITS[1][0] + "\n        ):\n            pass\n"

    def test_forward_source_is_rewritten(self):
        src = ocr.fast_forward_source(self.fake_source())
        for old, new in ocr.FORWARD_EDITS:
            self.assertNotIn(old, src)
            self.assertIn(new, src)

    def test_forward_source_with_another_shape(self):
        src = self.fake_source()
        self.assertIsNone(ocr.fast_forward_source("def forward(self):\n    pass\n"))
        self.assertIsNone(ocr.fast_forward_source(src + ocr.FORWARD_EDITS[0][0]))  # 元が 2 か所
        self.assertIsNone(ocr.fast_forward_source(src.replace(ocr.FORWARD_EDITS[1][0], "")))  # 2 つ目の元が無い

    def test_steps_that_fail_are_skipped(self):
        seen = []

        def bad(analyzer):
            raise RuntimeError("形が違う")

        steps = (("a", seen.append), ("b", bad), ("c", seen.append))
        self.assertEqual(ocr.speed_up("analyzer", ocr.TUNED_YOMITOKU, steps), ["a", "c"])
        self.assertEqual(seen, ["analyzer", "analyzer"])

    def test_another_version_is_left_alone(self):
        seen = []
        self.assertEqual(ocr.speed_up("analyzer", "9.9.9", (("a", seen.append),)), [])
        self.assertEqual(seen, [])

    def test_cv_threads(self):
        self.assertEqual(ocr.cv_threads({}), 8)
        self.assertEqual(ocr.cv_threads({"LOCAL_AI_OCR_CV_THREADS": ""}), 8)
        self.assertEqual(ocr.cv_threads({"LOCAL_AI_OCR_CV_THREADS": "2"}), 2)
        self.assertEqual(ocr.cv_threads({"LOCAL_AI_OCR_CV_THREADS": "0"}), 1)

    def test_installed_yomitoku_has_the_lines(self):
        """入っている YomiToku の `forward` に、置き換えの元が 1 か所ずつあり、書き換えたものが Python として読める。"""
        try:
            import yomitoku
            from yomitoku.models.parseq import PARSeq
        except ImportError:
            self.skipTest("yomitoku が無い(`venv-ocr` の Python で動かすと見る)")
        if yomitoku.__version__ != ocr.TUNED_YOMITOKU:
            self.skipTest(f"yomitoku {yomitoku.__version__}(確かめた版は {ocr.TUNED_YOMITOKU})")
        import inspect
        import textwrap

        src = ocr.fast_forward_source(textwrap.dedent(inspect.getsource(PARSeq.forward)))
        self.assertIsNotNone(src)
        compile(src, "forward", "exec")


if __name__ == "__main__":
    unittest.main()

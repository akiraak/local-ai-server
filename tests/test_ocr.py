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


if __name__ == "__main__":
    unittest.main()

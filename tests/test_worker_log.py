#!/usr/bin/env python3
"""窓口のログ(`localai/worker.py` の `print_log`)の試し。どのマシンでも動く(標準のライブラリだけ)。

    python3 tests/test_worker_log.py
"""

from __future__ import annotations

import contextlib
import io
import re
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from localai import worker  # noqa: E402


class SlowStream(io.StringIO):
    """書くたびに、ほかのスレッドに順番を譲る(混ざりやすくする)。"""

    def write(self, s: str) -> int:
        n = super().write(s)
        threading.Event().wait(0.0001)
        return n


class PrintLog(unittest.TestCase):
    def test_lines_from_threads_do_not_mix(self):
        # 2026-11-29、常駐の窓口のログで、worker の行と窓口の行が 1 行にくっついた
        out = SlowStream()
        texts = [f"スレッド {t} の {i} 行目" for t in range(8) for i in range(30)]

        def run(t: int) -> None:
            for i in range(30):
                worker.print_log(f"スレッド {t} の {i} 行目")

        with contextlib.redirect_stdout(out):
            threads = [threading.Thread(target=run, args=(t,)) for t in range(8)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), len(texts))
        for line in lines:
            self.assertRegex(line, r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d スレッド \d の \d+ 行目$")
        self.assertEqual(sorted(re.sub(r"^\S+ \S+ ", "", x) for x in lines), sorted(texts))


if __name__ == "__main__":
    unittest.main()

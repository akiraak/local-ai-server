#!/usr/bin/env python3
"""`localai/asr.py` の、句読点の手がかりありの文字を取るかどうかの決め方の試し。モデルは使わない(numpy は要る)。

    ~/.local/share/local-ai-server/venv-stt/bin/python tests/test_asr.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from localai import asr  # noqa: E402

PROMPT = asr.PUNCTUATION_PROMPTS["ja"]
LONG = "都におきましては、まず燃えない、家具を固定する、倒れない、食料や生活必需品を備える、困らない、この3つを柱にしまして"


class Settle(unittest.TestCase):
    def settle(self, text: str, seconds: float, plain: str, old: bool = False):
        """(取った文字, 手がかりなしでも作ったか)。"""
        calls = []

        def again() -> str:
            calls.append(1)
            return plain

        prompt = asr.OLD_PUNCTUATION_PROMPTS["ja"] if old else PROMPT
        return asr.settle(text, prompt, seconds, again, old), bool(calls)

    def test_keeps_a_normal_sentence_without_a_second_pass(self):
        self.assertEqual(self.settle("今日は、テストを直します。", 3.0, "x"), ("今日は、テストを直します。", False))

    def test_takes_the_plain_text_when_the_audio_was_skipped(self):
        # 15 秒の音が「以上です。」だけになる崩れ方。
        self.assertEqual(self.settle("以上です。", 15.0, LONG), (LONG, True))

    def test_keeps_a_short_text_when_the_plain_text_is_not_clearly_longer(self):
        # 間の多い音。手がかりなしでも同じくらいの長さなら、「。」のあるほうを残す。
        self.assertEqual(self.settle("えー、次。", 15.0, "次"), ("えー、次。", True))
        self.assertEqual(self.settle("よしよしよし。", 5.0, "んエッシャーシャー"), ("よしよしよし。", True))

    def test_does_not_check_length_for_short_audio(self):
        self.assertEqual(self.settle("うん。", 2.9, LONG), ("うん。", False))

    def test_keeps_an_empty_text(self):
        # 何も書かなかった(声が無いとみなした)ときは、手がかりなしの文字(よく出る作り話)に替えない。
        self.assertEqual(self.settle("", 5.0, "ご視聴ありがとうございました"), ("", False))

    def test_takes_the_plain_text_when_only_prompt_words_came_out(self):
        self.assertEqual(self.settle("はい。そうですね、それで、", 1.0, "ん"), ("ん", True))
        self.assertEqual(self.settle("そうですね、", 11.0, LONG), (LONG, True))

    def test_keeps_the_punctuated_text_when_the_words_are_the_same(self):
        # 本当に「はい」と言ったとき。
        self.assertEqual(self.settle("はい。", 0.7, "はい"), ("はい。", True))
        self.assertEqual(self.settle("はい、そうですね。", 2.0, "はい そうですね"), ("はい、そうですね。", True))

    def test_prompt_words_inside_a_sentence_do_not_count(self):
        self.assertEqual(self.settle("そうですね、それで進めましょう。", 2.5, "x"), ("そうですね、それで進めましょう。", False))

    def test_old_rule(self):
        # PCAUDIO_ASR_PUNCTUATION=old: 手がかりの言葉が入っていれば、手がかりなしを取る。長さは見ない。
        self.assertEqual(self.settle("こんにちは。", 1.0, "ん", old=True), ("ん", True))
        self.assertEqual(self.settle("以上です。", 15.0, LONG, old=True), ("以上です。", False))


class Helpers(unittest.TestCase):
    def test_letters_ignore_punctuation_and_spaces(self):
        self.assertEqual(asr._letters("はい、 そうですね。OK!"), 9)

    def test_much_shorter_needs_both_ratio_and_count(self):
        self.assertTrue(asr._much_shorter("あ" * 5, "あ" * 11))
        self.assertFalse(asr._much_shorter("あ" * 5, "あ" * 10))  # 5 文字しか違わない
        self.assertFalse(asr._much_shorter("あ" * 30, "あ" * 40))  # 6 割を超えている

    def test_too_short(self):
        self.assertTrue(asr._too_short("以上です。", 15.0))
        self.assertFalse(asr._too_short("あ" * 23, 15.0))
        self.assertFalse(asr._too_short("以上です。", 2.0))


if __name__ == "__main__":
    unittest.main()

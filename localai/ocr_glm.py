"""画像から文字を起こす worker の中身(GLM-OCR)。GPU のあるマシン(titan)で動かす。サーバの側の相手は `worker.py`。

やり取りの行は YomiToku の worker(`localai/ocr.py` の頭)と同じ。違うところだけ書く。

- `ready` の `model` は `MODEL`。
- `text` の行に `truncated`(真偽)が付く。出す長さの上限(`MAX_NEW_TOKENS`)に届いたか、同じ行や同じ字の並びの繰り返しが
  止まらなくなって打ち切ったとき真。繰り返しで打ち切ったときは、繰り返しを 1 つだけ残して後ろを捨てる。
- `markdown` は、モデルが書き出したそのまま(前後の空白だけ取る)。GLM-OCR は、見出し、箇条書き、コードの囲み、表を、
  Markdown ふうに書くことがある。YomiToku と違い、Markdown の記号を逃がしていない。
- `text` は、`markdown` から飾り(見出しの `#`、太字の `**`、コードの囲みの行、表の区切りの行)を取り、表の行は欄をタブで区切ったもの
  (`plain_text`)。段落の区切りは、モデルが書いたとおり(空の行が 3 つ以上続けば 1 つにする)。

- モデルは [`zai-org/GLM-OCR`](https://huggingface.co/zai-org/GLM-OCR)(0.9B、MIT)。transformers で bf16 のまま動かす。
  頼み方は、作った側の決まった言葉(`PROMPT`)。作った側がすすめる配置を見分ける部品(PP-DocLayout-V3)は使わず、ページを丸ごと 1 枚で読む。
  呼び方は、spark-ai-lab の画像の調査(`experiments/image-ocr/run_model.py` の `GLMOCR`)と同じ(貪欲に出す)。
- 画像を開く決まり(形、向き、画素の上限)は YomiToku の worker と同じ(`localai.ocr.open_image`)。
- 画像も文字も、このマシンには残さない。ポートも開けない。標準入力が閉じたら終わる。
"""

from __future__ import annotations

import base64
import json
import re
import select
import socket
import sys
import time

from localai import ocr

REPO = "zai-org/GLM-OCR"
MODEL = "glm-ocr-bf16"
PROMPT = "Text Recognition:"

#: 出す長さの上限(トークン)。spark-ai-lab の調査では、2 段組みの英語のページ(2,861 字)が一番長く、上限まで出たものは無かった。
MAX_NEW_TOKENS = 4096
#: 繰り返しを見る間隔(出したトークンの数)。
CHECK_EVERY = 32
#: 同じ行(空の行を除く)が、続けてこの数だけ出たら、止まらなくなったとみなす。
REPEAT_LINES = 8
#: 終わりのこの字数が、`REPEAT_UNIT` 字までの並びの繰り返しだけでできていたら、止まらなくなったとみなす(改行の無い繰り返し。「■■■…」など)。
REPEAT_CHARS = 512
REPEAT_UNIT = 32

#: 頼みが来なくなってから、PyTorch が取っておいた GPU のメモリを返すまでの秒(`localai/ocr.py` と同じわけ)。
RELEASE_AFTER = 5.0

TABLE_RULE = re.compile(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?")


def repetition(text: str) -> int | None:
    """止まらない繰り返しで終わっていたら、繰り返しを 1 つだけ残して切る位置。繰り返しでなければ None。"""
    # 同じ行が続く。書き終えた行(終わりの改行の前まで)だけを見る
    runs: list[tuple[int, str]] = []  # (行の終わりの位置, 中身)。空の行は除く
    pos = 0
    for line in text.split("\n")[:-1]:
        pos += len(line) + 1
        if line.strip():
            runs.append((pos, line.strip()))
    if len(runs) >= REPEAT_LINES and len({s for _, s in runs[-REPEAT_LINES:]}) == 1:
        k = len(runs) - REPEAT_LINES
        while k > 0 and runs[k - 1][1] == runs[-1][1]:
            k -= 1
        return runs[k][0]
    # 改行の無い、短い並びの繰り返し
    if len(text) >= REPEAT_CHARS:
        start = len(text) - REPEAT_CHARS
        tail = text[start:]
        if tail.strip():
            for p in range(1, REPEAT_UNIT + 1):
                if tail[p:] == tail[:-p]:
                    while start > 0 and text[start - 1] == text[start - 1 + p]:
                        start -= 1
                    return start + p
    return None


def plain_text(markdown: str) -> str:
    """GLM-OCR の書き出しから、飾りの無い文字を作る。"""
    out = []
    for line in markdown.split("\n"):
        s = line.strip()
        if s.startswith("```") or (s and TABLE_RULE.fullmatch(s)):
            continue
        if len(s) > 1 and s.startswith("|") and s.endswith("|"):
            out.append("\t".join(c.strip() for c in s[1:-1].split("|")).rstrip("\t"))
            continue
        out.append(re.sub(r"^\s*#{1,6}\s+", "", line).replace("**", "").rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


class Reader:
    def __init__(self):
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor
        from transformers.utils import logging as hf_logging

        hf_logging.disable_progress_bar()  # 重みを読む進み具合の行(1 回で十数行)で、窓口のログが埋まらないように
        self.torch = torch
        self.processor = AutoProcessor.from_pretrained(REPO)
        self.model = AutoModelForImageTextToText.from_pretrained(REPO, dtype=torch.bfloat16, device_map="cuda").eval()

    def read(self, image) -> dict:
        from transformers import StoppingCriteria, StoppingCriteriaList

        torch, tokenizer = self.torch, self.processor.tokenizer
        messages = [{"role": "user", "content": [{"type": "image", "image": image}, {"type": "text", "text": PROMPT}]}]
        inputs = self.processor.apply_chat_template(messages, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt")
        inputs = inputs.to(self.model.device)
        start = inputs["input_ids"].shape[1]

        class Repeats(StoppingCriteria):
            hit = False

            def __call__(self, input_ids, scores, **kwargs):
                n = input_ids.shape[1] - start
                if n > 0 and n % CHECK_EVERY == 0 and repetition(tokenizer.decode(input_ids[0, start:], skip_special_tokens=True)) is not None:
                    self.hit = True
                return torch.full((input_ids.shape[0],), self.hit, dtype=torch.bool, device=input_ids.device)

        repeats = Repeats()
        with torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False, stopping_criteria=StoppingCriteriaList([repeats]))
        new = out[0, start:]
        text = self.processor.decode(new, skip_special_tokens=True)
        truncated = repeats.hit or int(new.shape[0]) >= MAX_NEW_TOKENS
        cut = repetition(text)
        if cut is not None:
            text, truncated = text[:cut], True
        markdown = text.strip()
        return {"text": plain_text(markdown), "markdown": markdown, "truncated": truncated, "tokens": int(new.shape[0])}


def serve() -> None:
    """モデルを読み、標準入力が閉じるまで、頼みを受ける。"""
    if sys.stdout is not sys.stderr:
        ocr.PROTOCOL = sys.stdout
        sys.stdout = sys.stderr

    started = time.perf_counter()
    reader = Reader()
    try:
        reader.read(ocr.warm_image())  # 最初の 1 回は遅いので、先に済ませる
    except Exception as e:  # noqa: BLE001  慣らしが失敗しても、頼みは受ける
        log(f"慣らしに失敗した: {type(e).__name__}: {e}")
    ocr.release_gpu_memory()
    load_seconds = round(time.perf_counter() - started, 2)
    ocr.emit(type="ready", model=MODEL, machine=socket.gethostname(), load_seconds=load_seconds)
    log(f"{MODEL} を読んだ({load_seconds} 秒)")

    held = False  # GPU のメモリを取っておいたままか
    while True:
        if held and not select.select([sys.stdin], [], [], RELEASE_AFTER)[0]:
            ocr.release_gpu_memory()
            held = False
            continue
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        held = True
        rid = None
        try:
            req = json.loads(line)
            rid = req.get("id")
            t0 = time.perf_counter()
            image = ocr.open_image(base64.b64decode(req.get("image") or ""))
            row = reader.read(image)
            seconds = round(time.perf_counter() - t0, 3)
            if row["truncated"]:
                log(f"打ち切った({row['tokens']} トークン)")
            ocr.emit(type="text", id=rid, text=row["text"], markdown=row["markdown"], truncated=row["truncated"],
                     width=image.width, height=image.height, model_seconds=seconds)
        except Exception as e:  # noqa: BLE001  1 つの頼みが失敗しても、続ける
            log(f"文字にできなかった: {type(e).__name__}: {e}")
            ocr.emit(type="error", id=rid, message=str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}")


def log(text: str) -> None:
    sys.stderr.write(f"ocr-glm: {text}\n")
    sys.stderr.flush()

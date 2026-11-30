"""画像から文字を起こす worker の中身(YomiToku)。GPU のあるマシン(titan)で動かす。サーバの側の相手は `worker.py`。

標準入力から 1 行ずつ JSON で頼みを受け、文字を、標準出力に 1 行ずつ JSON で返す。

受ける行: `{"id": 番号, "image": 画像のファイルの中身を base64}`
  画像の形は、Pillow で開けるもの(PNG、JPEG など。HEIC は開けない)。写真の向き(EXIF の Orientation)は、読む前に直す。

出す行(どれも 1 行の JSON)。

- `{"type": "ready", "model": ..., "machine": ..., "load_seconds": ...}`: モデルを読み終えた(小さい画像で 1 度読んだあと)。
- `{"type": "text", "id": 番号, "text": 文字, "markdown": Markdown, "width": ..., "height": ..., "model_seconds": ...}`
  `width` と `height` は、向きを直したあとの画像の大きさ。
  `model_seconds` は、画像を開いてから文字にし終えるまで。
- `{"type": "error", "id": 番号, "message": ...}`: その頼みは文字にできなかった(worker は続ける)。

- YomiToku の呼び方は、spark-ai-lab の調査(`experiments/image-ocr/run_model.py` の `YomiToku`、ゆがみ直しあり、ルビは無視)と同じ。
  Markdown も同じ作り方(図は書き出さない)なので、調査のときに出た文字と同じものが返る。
- `text` は、Markdown と同じ読む順で、段落(中の改行は残す)と表(行ごと、欄はタブで区切る)を、空の行で区切って並べたもの(`plain_text`)。
- 画像も文字も、このマシンには残さない。ポートも開けない。標準入力が閉じたら終わる。
"""

from __future__ import annotations

import base64
import io
import json
import logging
import select
import socket
import sys
import time

MODEL = "yomitoku-0.16.3-dewarp"

#: 受ける画像の画素の上限。大きすぎる画像で、メモリを使い切らないように(iPhone の写真は 1,200 万ほど)。
MAX_PIXELS = 40_000_000

#: 頼みが来なくなってから、PyTorch が取っておいた GPU のメモリを返すまでの秒。1 枚ごとに返すと、次の 1 枚が 0.1 秒ほど遅くなる
#: (titan で、中央値 0.41 → 0.53 秒)。返さないと、worker の GPU のメモリが約 1.0 GB から約 3.5 GB に増えたままになる。
RELEASE_AFTER = 5.0

#: やり取りの行を書く先。`serve` が、標準出力をここに取っておき、標準出力は標準エラーに付け替える(ライブラリの知らせと分けるため)。
PROTOCOL = sys.stdout


def emit(**fields) -> None:
    PROTOCOL.write(json.dumps(fields, ensure_ascii=False) + "\n")
    PROTOCOL.flush()


def log(text: str) -> None:
    sys.stderr.write(f"ocr: {text}\n")
    sys.stderr.flush()


def plain_text(results) -> str:
    """YomiToku の結果から、飾りの無い文字を作る。読む順(`order`)は Markdown と同じ。"""
    elements = []
    for table in results.tables:
        grid = [["" for _ in range(table.n_col)] for _ in range(table.n_row)]
        for cell in table.cells:
            grid[cell.row - 1][cell.col - 1] = cell.contents.replace("\n", " ")
        elements.append((table.order, "\n".join("\t".join(row).rstrip("\t") for row in grid)))
    for paragraph in results.paragraphs:
        elements.append((paragraph.order, paragraph.contents))
    elements.sort(key=lambda e: e[0])  # 同じ order は、並べた順(表が先)。Markdown と同じ
    return "\n\n".join(text.strip() for _, text in elements if text.strip())


def open_image(data: bytes):
    """画像のファイルの中身を、向きを直した RGB の Pillow の画像にする。"""
    from PIL import Image, ImageOps

    if not data:
        raise ValueError("画像が空")
    try:
        image = Image.open(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001  Pillow は、開けない形でいろいろな例外を出す
        raise ValueError(f"画像として開けない(PNG か JPEG で送る。HEIC は受けない): {type(e).__name__}") from e
    if image.width * image.height > MAX_PIXELS:
        raise ValueError(f"画像が大きすぎる({image.width}×{image.height}。{MAX_PIXELS:,} 画素まで)")
    return ImageOps.exif_transpose(image).convert("RGB")


class Reader:
    def __init__(self):
        from yomitoku import DocumentAnalyzer

        # YomiToku は、部品を呼ぶたびに INFO の行を出す(1 枚で 6 行ほど)。窓口のログが埋まるので、警告から上だけにする。
        for name in list(logging.Logger.manager.loggerDict):
            if name.startswith("yomitoku"):
                logging.getLogger(name).setLevel(logging.WARNING)
        self.analyzer = DocumentAnalyzer(configs={}, device="cuda", visualize=False, ignore_ruby=True, enable_dewarp=True)

    def read(self, image) -> dict:
        import numpy as np
        from yomitoku.export.export_markdown import convert_markdown

        bgr = np.array(image)[:, :, ::-1].copy()
        results, _, _ = self.analyzer(bgr)
        markdown, _ = convert_markdown(results, "/dev/null", False, None, False, False, 200, "figures")
        return {"text": plain_text(results), "markdown": markdown.strip()}


def release_gpu_memory() -> None:
    """PyTorch が取っておいた GPU のメモリを返す(GPU を、ほかのもの(ゲーム、ほかのアプリ)と分け合うので)。"""
    import torch

    torch.cuda.empty_cache()


def warm_image():
    """読み込みのあとに 1 度読む、小さい画像(白地に英数字の行を並べたもの。文字を見つける部品と読む部品の両方が動くように)。"""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (800, 480), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=36)
    for n, y in enumerate(range(40, 440, 70)):
        draw.text((40, y), f"Line {n + 1}: local ai server 0123456789", fill="black", font=font)
    return image


def serve() -> None:
    """モデルを読み、標準入力が閉じるまで、頼みを受ける。"""
    global PROTOCOL
    if sys.stdout is not sys.stderr:
        PROTOCOL = sys.stdout
        sys.stdout = sys.stderr

    started = time.perf_counter()
    reader = Reader()
    try:
        reader.read(warm_image())  # 最初の 1 回は遅いので、先に済ませる
    except Exception as e:  # noqa: BLE001  慣らしが失敗しても、頼みは受ける
        log(f"慣らしに失敗した: {type(e).__name__}: {e}")
    release_gpu_memory()
    load_seconds = round(time.perf_counter() - started, 2)
    emit(type="ready", model=MODEL, machine=socket.gethostname(), load_seconds=load_seconds)
    log(f"{MODEL} を読んだ({load_seconds} 秒)")

    held = False  # GPU のメモリを取っておいたままか
    while True:
        # 窓口は、返りを受けてから次の頼みを書くので、読み残しの行は無い(select で待ってよい)
        if held and not select.select([sys.stdin], [], [], RELEASE_AFTER)[0]:
            release_gpu_memory()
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
            image = open_image(base64.b64decode(req.get("image") or ""))
            row = reader.read(image)
            emit(type="text", id=rid, **row, width=image.width, height=image.height, model_seconds=round(time.perf_counter() - t0, 3))
        except Exception as e:  # noqa: BLE001  1 つの頼みが失敗しても、続ける
            log(f"文字にできなかった: {type(e).__name__}: {e}")
            emit(type="error", id=rid, message=str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}")

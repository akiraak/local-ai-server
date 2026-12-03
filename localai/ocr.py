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

速くする工夫(`speed_up`。返る文字は変えない。選んだ経緯と titan の数字は docs/plans/archive/ocr-speedup-results.md):

- `forward`: 文字を読むモデル(PARSeq)の、1 文字ずつ出す繰り返しの中で、GPU から値を取る回数を減らす(`FORWARD_EDITS`)。
  YomiToku のファイルは変えず、`forward` のソースの決まった数行を置き換えたものを、動いているモデルにだけ差す。
- `batch`: 文字を読むモデルに 1 度に渡す行を増やす(`REC_WIDTH_BUDGET`、`REC_MAX_BATCH`)。
- `det-pre`: 文字を見つけるモデルに渡す画像の計算(255 で割る、平均を引く、ばらつきで割る)を、GPU の上でする。
- `cv`: OpenCV が使うスレッドの数を決める(`LOCAL_AI_OCR_CV_THREADS`。既定 8。OpenCV の既定は CPU の数で、多すぎると遅い)。
- もう 1 つ、PyTorch の CPU のスレッドの数(`OMP_NUM_THREADS`)は、`models/ocr/run.sh` が決める(`LOCAL_AI_OCR_OMP_THREADS`。既定 4)。
- どれも、確かめた版(`TUNED_YOMITOKU`)の YomiToku にだけ入れる。版が違う、形が合わないときは、ログに 1 行出して、元のまま動かす(止めない)。
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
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

#: 速くする工夫を確かめた YomiToku の版。違う版には入れない(中の形が変わっているかもしれないので)。
TUNED_YOMITOKU = "0.16.3"

#: 文字を読むモデルに 1 度に渡す行の上限(行の数 × いちばん広い幅、行の数)。YomiToku の既定は 8000 と 64。
REC_WIDTH_BUDGET = 16000
REC_MAX_BATCH = 128

#: PARSeq の `forward` のソース(字下げを取ったもの)の、置き換えの元と先。元は、どれも 1 か所ずつあるはず。
#: 元の行は YomiToku 0.16.3 の `yomitoku/models/parseq.py` のもの(https://github.com/kotaro-kinoshita/yomitoku 、CC BY-NC-SA 4.0)。
#: 1 つ目: 繰り返しの見張りが、行ごとに GPU から値を 1 つずつ取っていたのを、1 文字ごとに 1 回、まとめて取る。
#: 2 つ目: 「どの行も終わりの印を出したか」を、GPU の上で比べる代わりに、もう取ってある値で見る(見張りが切ってあるときは、元のまま)。
FORWARD_EDITS = (
    (
        """                    for b in range(bs):
                        if (
                            rep_done[b]
                            or int(tgt_in[b, j]) == self.tokenizer.eos_id
                        ):
                            continue
                        seq = tgt_in[b, 1 : j + 1].tolist()
""",
        """                    rows_cpu = tgt_in[:, 1 : j + 1].tolist()
                    for b in range(bs):
                        if (
                            rep_done[b]
                            or rows_cpu[b][-1] == self.tokenizer.eos_id
                        ):
                            continue
                        seq = rows_cpu[b]
""",
    ),
    (
        "and (tgt_in == self.tokenizer.eos_id).any(dim=-1).all()",
        "and (all(rep_done[b] or self.tokenizer.eos_id in rows_cpu[b] for b in range(bs)) if rep_on"
        " else bool((tgt_in == self.tokenizer.eos_id).any(dim=-1).all()))",
    ),
)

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


def fast_forward_source(src: str) -> str | None:
    """PARSeq の `forward` のソースを、速い形に書き換える。置き換えの元が 1 か所ずつ無ければ None(形が違う)。"""
    if any(src.count(old) != 1 for old, _ in FORWARD_EDITS):
        return None
    for old, new in FORWARD_EDITS:
        src = src.replace(old, new)
    return src


def cv_threads(env=None) -> int:
    """OpenCV が使うスレッドの数(`LOCAL_AI_OCR_CV_THREADS`。既定 8、1 から)。"""
    env = os.environ if env is None else env
    return max(1, int(env.get("LOCAL_AI_OCR_CV_THREADS") or 8))


def _fast_forward(analyzer) -> None:
    import inspect
    import textwrap
    import types

    from yomitoku.models import parseq

    model = analyzer.text_recognizer.model
    src = fast_forward_source(textwrap.dedent(inspect.getsource(type(model).forward)))
    if src is None:
        raise RuntimeError("PARSeq の forward の形が違う")
    scope: dict = {}
    exec(compile(src, parseq.__file__ + "(local-ai-server)", "exec"), vars(parseq), scope)
    model.forward = types.MethodType(scope["forward"], model)


def _bigger_batch(analyzer) -> None:
    data = analyzer.text_recognizer._cfg.data
    if not hasattr(data, "width_budget") or not hasattr(data, "max_batch_size"):
        raise RuntimeError("文字を読むモデルの設定に width_budget が無い")
    data.width_budget, data.max_batch_size = REC_WIDTH_BUDGET, REC_MAX_BATCH


def _det_preprocess_on_gpu(analyzer) -> None:
    import numpy as np
    import torch
    from yomitoku.data.functions import resize_shortest_edge

    det = analyzer.text_detector
    shortest, limit = det._cfg.data.shortest_size, det._cfg.data.limit_size
    mean = torch.tensor((0.485, 0.456, 0.406), dtype=torch.float64, device=det.device)
    std = torch.tensor((0.229, 0.224, 0.225), dtype=torch.float64, device=det.device)

    def preprocess(img):
        # 元(`TextDetector.preprocess`)と同じ順、同じ型でする: 縮める(CPU、float32)→ 255 で割る(float32)→ 平均とばらつき(float64)→ float32
        resized = resize_shortest_edge(img[:, :, ::-1].astype(np.float32), shortest, limit)
        x = torch.from_numpy(np.ascontiguousarray(resized)).to(det.device)
        x = x.flip(-1) / 255.0
        x = (x.double() - mean) / std
        return x.permute(2, 0, 1)[None].float()

    det.preprocess = preprocess


def _cv_threads(analyzer) -> None:
    import cv2

    cv2.setNumThreads(cv_threads())


#: 名前 → 入れるもの。並べた順に入れる。
SPEED_UPS = (("forward", _fast_forward), ("batch", _bigger_batch), ("det-pre", _det_preprocess_on_gpu), ("cv", _cv_threads))


def speed_up(analyzer, version: str, steps=SPEED_UPS) -> list[str]:
    """速くする工夫を、`DocumentAnalyzer` に入れる。入れたものの名前を返す。入れられないものは、ログに 1 行出して飛ばす。"""
    if version != TUNED_YOMITOKU:
        log(f"速くする工夫は入れない(yomitoku {version}。確かめた版は {TUNED_YOMITOKU})")
        return []
    done = []
    for name, apply in steps:
        try:
            apply(analyzer)
            done.append(name)
        except Exception as e:  # noqa: BLE001  工夫が入らなくても、読めるほうがよい
            log(f"速くする工夫 {name} は入れない: {type(e).__name__}: {e}")
    return done


class Reader:
    def __init__(self, fast: bool = True):
        """`fast` が偽なら、速くする工夫を入れない(測り比べるため。`tools/ocr_speedup_bench.py --plain`)。"""
        import yomitoku
        from yomitoku import DocumentAnalyzer

        # YomiToku は、部品を呼ぶたびに INFO の行を出す(1 枚で 6 行ほど)。窓口のログが埋まるので、警告から上だけにする。
        for name in list(logging.Logger.manager.loggerDict):
            if name.startswith("yomitoku"):
                logging.getLogger(name).setLevel(logging.WARNING)
        self.analyzer = DocumentAnalyzer(configs={}, device="cuda", visualize=False, ignore_ruby=True, enable_dewarp=True)
        self.speed_ups = speed_up(self.analyzer, yomitoku.__version__) if fast else []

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
    log(f"{MODEL} を読んだ({load_seconds} 秒。速くする工夫: {'、'.join(reader.speed_ups) or '無し'})")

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

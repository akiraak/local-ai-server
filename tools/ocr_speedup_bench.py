#!/usr/bin/env python3
"""OCR(YomiToku)を速くする手法を、同じ測り方で測る(docs/plans/archive/ocr-speedup.md の Step 2)。GPU のあるマシン(titan)で、`venv-ocr` の Python で動かす。

    <venv-ocr の python> tools/ocr_speedup_bench.py <set1> --out work/ocr-speedup/<名前>.jsonl --label <名前> [--tune 手法,手法] [--parts] [--sync]

- `localai/ocr.py` の `Reader` を、窓口を通さずに直に呼ぶ。試しの画像(spark-ai-lab の調査の `set1/`。`manifest.json` と `images/`)を、
  1 枚ごとに、数えない 1 回のあと `--repeats` 回(既定 5)読む。秒は、画像を開いてから文字にし終えるまで(worker の `model_seconds` と同じ範囲)。
- 手法は、動かしているあいだだけ入れる(YomiToku のファイルも、このリポジトリのコードも変えない)。名前と中身は、下の `TUNES`。
- `Reader` は、速くする工夫を入れない形(`Reader(fast=False)`)で作る(Step 4 で `Reader` に入れた工夫と、ここの手法が重ならないように)。
  `--shipped` を付けると、入っている工夫ごとの `Reader` を測る(`variant` に `shipped` が付く。`OMP_NUM_THREADS` は `models/ocr/run.sh` と同じ値を自分で付ける)。
- 書く行(jsonl に足していく)は、spark-ai-lab の `bench_local.py ocr` と同じ形なので、表は spark-ai-lab の `ocr_tune_summary.py` で作れる。
  手法を入れない 1 本(`variant` が `ocr`)を、同じ `--label` で先に流しておくと、文字が同じ枚数を比べられる。
- `--parts`: 部品ごとの秒を測って、行の `parts` に入れる(名前は `PARTS`)。文字を見つける→読む、の流れと、配置は、YomiToku が 2 本のスレッドで
  同時に動かすので、部品の秒を足すと、全体の秒より大きくなる。`--tune serial` と合わせると、1 つずつ動かしたときの秒になる。
- `--sync`: 部品の終わりごとに `torch.cuda.synchronize()` を呼ぶ(GPU の仕事が終わるのを待ってから、時計を止める)。呼ばないと、GPU の秒は、
  結果を取り出す次の部品の秒に入る。呼ぶと全体が少し遅くなるので、合計の秒を比べるときは付けない。
- 速さを測るときは、ほかの頼みを断って測る(`tools/quiet_run.py` で包む)。
- 使った結果: docs/plans/archive/ocr-speedup-results.md。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

#: 部品の名前(`--parts`)。字下げは、中に入る部品。
PARTS = {
    "open": "画像を開く(`ocr.open_image`)",
    "dewarp": "ゆがみ直し(`Preprocessor`)",
    "dewarp.detect": "  ページを見つける(`PageDewarper.detect`。縮める、モデル)",
    "dewarp.refine": "  見つけたページを整える(`refine`)",
    "dewarp.flatten": "  平らな画像を作る(`unwarp`、`rotate_crop`。CPU)",
    "dewarp.fill": "  紙の外を塗る(`fill_background`。CPU)",
    "dewarp.check": "  できを確かめる(`reject_checks`。CPU)",
    "det": "文字を見つける(`TextDetector`)",
    "det.pre": "  画像を整える(`preprocess`。CPU)",
    "det.model": "  モデル(DBNet)",
    "det.post": "  行の四角にする(`postprocess`)",
    "rec": "文字を読む(`TextRecognizer`)",
    "rec.crop": "  行を切り出す(`preprocess`。CPU)",
    "rec.infer": "  モデル(PARSeq。`_run_inference`)",
    "rec.infer.encode": "    画像を数字にする(`encode`)",
    "rec.infer.project": "    画像の数字を、文字を出す所の形にする(`project_memory`)",
    "rec.infer.decode": "    1 文字ずつ出す、仕上げる(`decode`。呼ぶ回数は `rec.infer.decode.calls`)",
    "rec.infer.head": "    文字の候補の点数にする(`head`)",
    "rec.infer.repeat": "    繰り返しの見張り(`_detect_repeat_onset`。CPU)",
    "rec.post": "  数字を文字にする(`postprocess`。CPU)",
    "layout": "配置(`LayoutAnalyzer`)",
    "layout.parser": "  配置(`LayoutParser`)",
    "layout.parser.pre": "    画像を整える(`preprocess`。CPU)",
    "layout.parser.model": "    モデル(RT-DETRv2)",
    "layout.parser.post": "    四角にする(`postprocess`)",
    "layout.table": "  表の作り(`TableStructureRecognizer`)",
    "aggregate": "文字を段落と表にまとめ、読む順を決める(`aggregate`。CPU)",
    "markdown": "Markdown を作る(`convert_markdown`)",
    "plain": "飾りの無い文字を作る(`ocr.plain_text`)",
}


class Clock:
    """部品ごとの秒を足していく(スレッドをまたいで)。"""

    def __init__(self, sync: bool):
        self.sync = sync
        self.lock = threading.Lock()
        self.seconds: dict[str, float] = {}

    def reset(self) -> dict[str, float]:
        with self.lock:
            seconds, self.seconds = self.seconds, {}
        return {k: round(v, 4) for k, v in seconds.items()}

    def add(self, name: str, value: float) -> None:
        with self.lock:
            self.seconds[name] = self.seconds.get(name, 0.0) + value

    def wrap(self, name: str, fn, gpu: bool = False, count: bool = False):
        def timed(*args, **kwargs):
            t0 = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                if gpu and self.sync:
                    import torch

                    torch.cuda.synchronize()
                self.add(name, time.perf_counter() - t0)
                if count:
                    self.add(name + ".calls", 1)

        return timed


class Proxy:
    """呼ぶところだけ差し替え、ほかは元の部品に渡す(YomiToku の部品は `__call__` で動くので、属性ごと差し替える)。"""

    def __init__(self, target, call):
        self.__dict__["_target"], self.__dict__["_call"] = target, call

    def __call__(self, *args, **kwargs):
        return self._call(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._target, name)

    def __setattr__(self, name, value):
        setattr(self._target, name, value)


def measure_parts(reader, clock: Clock) -> None:
    """`Reader` の中の部品に、時計を付ける。手法を入れたあとに呼ぶ(手法が差し替えたものを、外から包む)。"""
    import importlib

    from localai import ocr

    export_markdown = importlib.import_module("yomitoku.export.export_markdown")  # `yomitoku.export` の同じ名前は、関数
    a = reader.analyzer
    ocr.open_image = clock.wrap("open", ocr.open_image)
    ocr.plain_text = clock.wrap("plain", ocr.plain_text)
    export_markdown.convert_markdown = clock.wrap("markdown", export_markdown.convert_markdown)
    a.aggregate = clock.wrap("aggregate", a.aggregate)
    if a.preprocessor is not None:
        dewarper = a.preprocessor.dewarper
        if hasattr(dewarper, "detect"):  # 何ページもあるかを見る型(`PageDewarper`)
            page_dewarper = importlib.import_module("yomitoku.page_dewarper")
            dewarper.detect = clock.wrap("dewarp.detect", dewarper.detect, gpu=True)
            dewarper.refine = clock.wrap("dewarp.refine", dewarper.refine, gpu=True)
            for name, part in (("unwarp", "flatten"), ("rotate_crop", "flatten"), ("fill_background", "fill"), ("reject_checks", "check")):
                setattr(page_dewarper, name, clock.wrap(f"dewarp.{part}", getattr(page_dewarper, name)))
        a.preprocessor = Proxy(a.preprocessor, clock.wrap("dewarp", a.preprocessor.__call__, gpu=True))
    det = a.text_detector
    det.preprocess = clock.wrap("det.pre", det.preprocess)
    det.postprocess = clock.wrap("det.post", det.postprocess, gpu=True)
    if getattr(det, "model", None) is not None:
        det.model.forward = clock.wrap("det.model", det.model.forward, gpu=True)
    a.text_detector = Proxy(det, clock.wrap("det", det.__call__, gpu=True))
    rec = a.text_recognizer
    rec.preprocess = clock.wrap("rec.crop", rec.preprocess)
    rec._run_inference = clock.wrap("rec.infer", rec._run_inference, gpu=True)
    rec.postprocess = clock.wrap("rec.post", rec.postprocess)
    if getattr(rec, "model", None) is not None:
        rec.model.encode = clock.wrap("rec.infer.encode", rec.model.encode, gpu=True)
        rec.model.decode = clock.wrap("rec.infer.decode", rec.model.decode, gpu=True, count=True)
        rec.model._detect_repeat_onset = clock.wrap("rec.infer.repeat", rec.model._detect_repeat_onset)
        rec.model.head.forward = clock.wrap("rec.infer.head", rec.model.head.forward, gpu=True)
        rec.model.decoder.project_memory = clock.wrap("rec.infer.project", rec.model.decoder.project_memory, gpu=True)
    a.text_recognizer = Proxy(rec, clock.wrap("rec", rec.__call__, gpu=True))
    layout = a.layout
    parser = layout.layout_parser
    parser.preprocess = clock.wrap("layout.parser.pre", parser.preprocess)
    parser.postprocess = clock.wrap("layout.parser.post", parser.postprocess, gpu=True)
    if getattr(parser, "model", None) is not None:
        parser.model.forward = clock.wrap("layout.parser.model", parser.model.forward, gpu=True)
    layout.layout_parser = Proxy(layout.layout_parser, clock.wrap("layout.parser", layout.layout_parser.__call__, gpu=True))
    layout.table_structure_recognizer = Proxy(layout.table_structure_recognizer, clock.wrap("layout.table", layout.table_structure_recognizer.__call__, gpu=True))
    a.layout = Proxy(layout, clock.wrap("layout", layout.__call__, gpu=True))


# --- 手法 ---


def tune_spark(name: str):
    """spark-ai-lab の `ocr_tune.py` の工夫(`rep-fast`、`tf32`)。道具の場所は `--bench-dir`。"""

    def apply(reader, args) -> None:
        sys.path.insert(0, str(args.bench_dir))
        import ocr_tune

        ocr_tune.apply(reader, [name])

    return apply


def tune_serial(reader, args) -> None:
    """文字を見つける→読む、の流れと、配置を、同時にではなく、1 つずつ動かす(YomiToku は 2 本のスレッドで同時に動かす)。"""
    from concurrent.futures import ThreadPoolExecutor

    from yomitoku import document_analyzer

    class OneWorker(ThreadPoolExecutor):
        def __init__(self, max_workers=None, **kwargs):
            super().__init__(max_workers=1, **kwargs)

    document_analyzer.ThreadPoolExecutor = OneWorker


def tune_eos_cpu(reader, args) -> None:
    """`rep-fast` に足して、「どの行も終わりの印を出したか」を、GPU の上で比べる代わりに、もう CPU に取ってある値で見る(1 文字ごとの GPU の待ちを 1 回減らす)。"""
    import inspect
    import textwrap
    import types

    from yomitoku.models import parseq

    sys.path.insert(0, str(args.bench_dir))
    import ocr_tune  # `rep-fast` の置き換えの元と先は、spark-ai-lab の道具のものを使う

    model = reader.analyzer.text_recognizer.model
    src = textwrap.dedent(inspect.getsource(type(model).forward))
    old = "and (tgt_in == self.tokenizer.eos_id).any(dim=-1).all()"
    new = "and (all(rep_done[b] or self.tokenizer.eos_id in rows_cpu[b] for b in range(bs)) if rep_on else bool((tgt_in == self.tokenizer.eos_id).any(dim=-1).all()))"
    if src.count(ocr_tune._OLD) != 1 or src.count(old) != 1:
        raise RuntimeError("yomitoku の版が違う(PARSeq の forward の形が変わった)")
    scope: dict = {}
    exec(compile(src.replace(ocr_tune._OLD, ocr_tune._NEW).replace(old, new), parseq.__file__ + "(eos-cpu)", "exec"), vars(parseq), scope)
    model.forward = types.MethodType(scope["forward"], model)


def tune_enc(dtype_name: str):
    """文字を読むモデルの、画像を数字にする所(`encode`)だけ、半精度で動かす(出たものは float32 に戻して、1 文字ずつ出す所に渡す)。"""

    def apply(reader, args) -> None:
        import torch

        model = reader.analyzer.text_recognizer.model
        encode, dtype = model.encode, getattr(torch, dtype_name)

        def encode_half(img):
            with torch.autocast("cuda", dtype=dtype):
                out = encode(img)
            return out.float()

        model.encode = encode_half

    return apply


def tune_cudnn_bench(reader, args) -> None:
    """`torch.backends.cudnn.benchmark = True`(畳み込みのやり方を、入力の形ごとに試して選ぶ。初めての形では、そのぶん遅い)。"""
    import torch

    torch.backends.cudnn.benchmark = True


def tune_channels_last(reader, args) -> None:
    """畳み込みのモデル(文字を見つける、配置、表)を、`channels_last` の並びにする。"""
    import torch

    a = reader.analyzer
    for module in (a.text_detector, a.layout.layout_parser, a.layout.table_structure_recognizer):
        if getattr(module, "model", None) is not None:
            module.model.to(memory_format=torch.channels_last)


def tune_budget(width_budget: int, max_batch_size: int):
    """文字を読むモデルに 1 度に渡す行を増やす(`width_budget`: 行の数 × いちばん広い幅の上限。既定 8000。`max_batch_size`: 行の数の上限。既定 64)。"""

    def apply(reader, args) -> None:
        data = reader.analyzer.text_recognizer._cfg.data
        data.width_budget, data.max_batch_size = width_budget, max_batch_size

    return apply


def tune_refine0(reader, args) -> None:
    """文字を読むモデルの仕上げ(`refine_iters`。既定 1)をやめる。"""
    reader.analyzer.text_recognizer.model.refine_iters = 0


def tune_nar(reader, args) -> None:
    """文字を 1 つずつ出すのをやめて、全部を 1 度に出す(`decode_ar = 0`)。仕上げ(`refine_iters` 1)は残す。"""
    reader.analyzer.text_recognizer.model.decode_ar = 0


def tune_src_downscale(reader, args) -> None:
    """行を切り出すとき、大きい字は、縮めた画像から切り出す(`TextRecognizer` の `source_downscale`)。"""
    reader.analyzer.text_recognizer.source_downscale = True


def tune_recognizer(model_name: str):
    """文字を読むモデルを、別のもの(軽いもの)に替える。"""

    def apply(reader, args) -> None:
        from yomitoku.text_recognizer import TextRecognizer

        reader.analyzer.text_recognizer = TextRecognizer(model_name=model_name, device="cuda", visualize=False)

    return apply


def tune_cv_threads(n: int):
    """OpenCV が使うスレッドの数を決める(`cv2.setNumThreads`。既定は CPU の数)。"""

    def apply(reader, args) -> None:
        import cv2

        cv2.setNumThreads(n)

    return apply


def tune_det_pre_gpu(reader, args) -> None:
    """文字を見つける所の前処理のうち、縮めたあとの計算(255 で割る、平均を引く、ばらつきで割る)を、GPU の上で、同じ型(float32 → float64 → float32)でする。"""
    import numpy as np
    import torch
    from yomitoku.data.functions import resize_shortest_edge

    det = reader.analyzer.text_detector
    data = det._cfg.data
    mean = torch.tensor((0.485, 0.456, 0.406), dtype=torch.float64, device=det.device)
    std = torch.tensor((0.229, 0.224, 0.225), dtype=torch.float64, device=det.device)

    def preprocess(img):
        img = img[:, :, ::-1].astype(np.float32)
        resized = resize_shortest_edge(img, data.shortest_size, data.limit_size)
        x = torch.from_numpy(np.ascontiguousarray(resized)).to(det.device)
        x = x.flip(-1) / 255.0
        x = (x.double() - mean) / std
        return x.permute(2, 0, 1)[None].float()

    det.preprocess = preprocess


def _to_float(x):
    import torch

    if isinstance(x, torch.Tensor):
        return x.float() if x.is_floating_point() else x
    if isinstance(x, dict):
        return {k: _to_float(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return type(x)(_to_float(v) for v in x)
    return x


def tune_fp16(which: str):
    """畳み込みのモデルを、半精度(float16 の autocast)で動かす(出たものは float32 に戻す)。"""

    def apply(reader, args) -> None:
        import torch

        a = reader.analyzer
        model = {"det": a.text_detector, "layout": a.layout.layout_parser}[which].model
        forward = model.forward

        def forward_half(*fargs, **kwargs):
            with torch.autocast("cuda", dtype=torch.float16):
                return _to_float(forward(*fargs, **kwargs))

        model.forward = forward_half

    return apply


def tune_no_dewarp(reader, args) -> None:
    """ゆがみ直しを切る。"""
    reader.analyzer.preprocessor = None


def tune_shrink(scale: float):
    """画像を縮めてから読む。"""

    def apply(reader, args) -> None:
        read = reader.read

        def read_small(image):
            from PIL import Image

            return read(image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS))

        reader.read = read_small

    return apply


#: 名前 → (説明, `Reader` を作ったあとに呼ぶもの)。`--tune` に , で区切って並べる。入れる順は、並べた順。
TUNES = {
    "rep-fast": ("PARSeq の繰り返しの見張りで、GPU から値を取るのを 1 文字ごとに 1 回にする(Step 1 の (1))", tune_spark("rep-fast")),
    "tf32": ("float32 の行列の積で TF32 を使う(Step 1 の (2))", tune_spark("tf32")),
    "serial": (tune_serial.__doc__, tune_serial),
    "eos-cpu": (tune_eos_cpu.__doc__, tune_eos_cpu),
    "enc-fp16": (tune_enc.__doc__ + "float16", tune_enc("float16")),
    "enc-bf16": (tune_enc.__doc__ + "bfloat16", tune_enc("bfloat16")),
    "cudnn-bench": (tune_cudnn_bench.__doc__, tune_cudnn_bench),
    "channels-last": (tune_channels_last.__doc__, tune_channels_last),
    "budget-16000": (tune_budget.__doc__ + "16000、128", tune_budget(16000, 128)),
    "budget-32000": (tune_budget.__doc__ + "32000、256", tune_budget(32000, 256)),
    "refine0": (tune_refine0.__doc__, tune_refine0),
    "nar": (tune_nar.__doc__, tune_nar),
    "src-downscale": (tune_src_downscale.__doc__, tune_src_downscale),
    "tiny": (tune_recognizer.__doc__ + "parseq-tiny-dynw-v5", tune_recognizer("parseq-tiny-dynw-v5")),
    "no-dewarp": (tune_no_dewarp.__doc__, tune_no_dewarp),
    "cv1": (tune_cv_threads.__doc__ + "1", tune_cv_threads(1)),
    "cv2": (tune_cv_threads.__doc__ + "2", tune_cv_threads(2)),
    "cv4": (tune_cv_threads.__doc__ + "4", tune_cv_threads(4)),
    "cv8": (tune_cv_threads.__doc__ + "8", tune_cv_threads(8)),
    "cv16": (tune_cv_threads.__doc__ + "16", tune_cv_threads(16)),
    "det-pre-gpu": (tune_det_pre_gpu.__doc__, tune_det_pre_gpu),
    "det-fp16": (tune_fp16.__doc__ + "文字を見つけるモデル", tune_fp16("det")),
    "layout-fp16": (tune_fp16.__doc__ + "配置のモデル", tune_fp16("layout")),
    "shrink75": (tune_shrink.__doc__ + "0.75 倍", tune_shrink(0.75)),
}


# --- 測る ---


def gpu_used_mib() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        return int(out.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("images", type=Path, help="試しの画像の set1/")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--tune", default="", help="手法を , で区切って: " + "、".join(TUNES))
    parser.add_argument("--shipped", action="store_true", help="`Reader` に入っている速くする工夫ごと測る(--tune とは合わせない)")
    parser.add_argument("--parts", action="store_true", help="部品ごとの秒を測る")
    parser.add_argument("--sync", action="store_true", help="部品の終わりごとに GPU を待つ(--parts と)")
    parser.add_argument("--only", default="", help="この名前の画像だけ(, で区切って)")
    parser.add_argument("--bench-dir", type=Path, default=Path.home() / "spark-ai-lab" / "experiments" / "spark-local-ai-bench")
    args = parser.parse_args()
    tunes = [x for x in args.tune.split(",") if x]
    unknown = [x for x in tunes if x not in TUNES]
    if unknown:
        parser.error(f"知らない手法: {unknown}")
    if args.shipped and tunes:
        parser.error("--shipped と --tune は合わせない")
    omp, wait = os.environ.get("OMP_NUM_THREADS"), os.environ.get("OMP_WAIT_POLICY")
    variant = "-".join(["ocr"] + (["shipped"] if args.shipped else []) + ([",".join(tunes)] if tunes else []) + ([f"omp{omp}"] if omp else []) + ([f"wait{wait.lower()}"] if wait else []) + (["parts"] if args.parts else []) + (["sync"] if args.sync else []))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    out = args.out.open("a", encoding="utf-8")

    def write(**row) -> None:
        out.write(json.dumps({"label": args.label, "via": "local", "variant": variant, **row}, ensure_ascii=False) + "\n")
        out.flush()

    import torch
    import yomitoku

    from localai import ocr

    before = gpu_used_mib()
    t0 = time.perf_counter()
    reader = ocr.Reader(fast=args.shipped)
    for name in tunes:
        TUNES[name][1](reader, args)
    clock = Clock(args.sync)
    if args.parts:
        measure_parts(reader, clock)
    reader.read(ocr.warm_image())
    ocr.release_gpu_memory()
    write(kind="env", at=time.strftime("%Y-%m-%d %H:%M:%S"), host=socket.gethostname(), platform=platform.platform(), python=platform.python_version(),
          torch=torch.__version__, gpu=torch.cuda.get_device_name(0), yomitoku=yomitoku.__version__, tunes=tunes, speed_ups=reader.speed_ups, omp=omp, omp_wait=wait, torch_threads=torch.get_num_threads())
    write(kind="load", load_seconds=round(time.perf_counter() - t0, 2), gpu_before_mib=before, gpu_after_load_mib=gpu_used_mib(), model=ocr.MODEL)
    print(f"{variant}: 読み込み {time.perf_counter() - t0:.1f} 秒", file=sys.stderr, flush=True)

    manifest = json.loads((args.images / "manifest.json").read_text(encoding="utf-8"))
    only = {x for x in args.only.split(",") if x}
    torch.cuda.reset_peak_memory_stats()
    for name, meta in sorted(manifest.items()):
        if only and name not in only:
            continue
        data = (args.images / meta["image"]).read_bytes()
        for n in range(args.repeats + 1):
            clock.reset()
            t0, c0 = time.perf_counter(), time.process_time()
            image = ocr.open_image(data)
            row = reader.read(image)
            seconds = time.perf_counter() - t0
            if n:
                parts = {"parts": clock.reset()} if args.parts else {}
                write(kind="ocr", name=name, run=n, model_seconds=round(seconds, 3), cpu_seconds=round(time.process_time() - c0, 3), width=image.width, height=image.height, text=row["text"], **parts)
        print(f"{variant} {name}: {seconds:.3f} 秒、{len(row['text'])} 文字", file=sys.stderr, flush=True)
    write(kind="end", at=time.strftime("%Y-%m-%d %H:%M:%S"), gpu_after_runs_mib=gpu_used_mib(), peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
          torch_peak_allocated_mib=torch.cuda.max_memory_allocated() // 2**20, torch_peak_reserved_mib=torch.cuda.max_memory_reserved() // 2**20)


if __name__ == "__main__":
    main()

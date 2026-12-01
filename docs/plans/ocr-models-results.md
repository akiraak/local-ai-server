# OCR でモデルを選べるようにする: 結果

プランは [ocr-models.md](ocr-models.md)。

## Step 1: GLM-OCR で縦書きを読めるか(2026-11-30)

- spark-ai-lab の画像の調査(titan、2026-11-29)で、GLM-OCR はもう、作った画像 17 枚(縦書きの本のページ 3 枚を含む)を読んでいた。
  縦書きの 3 枚の CER は 0.010〜0.013(横書きと同じくらい)。下の Step 3 で、この窓口の worker を通しても同じだった。
- **作った縦書きのページは読める。** 決めること 2(縦書きを読めなければ Qwen3-VL にする)は、作った画像では起きなかった。
- 本物の本のページ(利用者の持っている本の画像)では、まだ試していない(TBD。画像が要る)。

## Step 3: 試しの窓口で測った(titan、2026-11-30)

### やり方

- 試しの窓口を `LOCAL_AI_PORT=3044 LOCAL_AI_MODE=idle` で起こし(常駐の窓口 3041 は、そのまま動かした)、
  [`tools/ocr_models_check.py`](../../tools/ocr_models_check.py) で、作った画像 17 枚を `?model=glm-ocr` と `?model=yomitoku` に 2 回ずつ通した。
- 画像と正解は、spark-ai-lab の画像の調査の `set1/`(titan の `~/.local/share/spark-ai-lab/image-ocr/set1/`。リポジトリの外)。
- 環境: `venv-ocr-glm`(torch 2.11.0+cu128、transformers 5.24.1。全部の版は [`models/ocr-glm/lock.txt`](../../models/ocr-glm/lock.txt))。
- CER は、返りの `text` から飾りを除き、`localai/textnorm.py` でそろえて、1 文字ずつ比べた(読む順も込み)。
- GPU のメモリは、`nvidia-smi` の GPU 全体の値を 0.5 秒ごとに取ったもの([`work/ocr-models/gpu-samples.txt`](../../work/ocr-models/gpu-samples.txt))。始める前は 13,308 MiB(常駐の窓口の STT、TTS、OCR の worker と、Windows の側)。
- 返った文字と数字: [`work/ocr-models/check.json`](../../work/ocr-models/check.json)、[`work/ocr-models/out/`](../../work/ocr-models/out/)。窓口のログ: [`work/ocr-models/server-3044.log`](../../work/ocr-models/server-3044.log)。

### 正しさと速さ

| モデル | CER の平均(17 枚) | 縦書き 3 枚の CER | 1 枚のモデルの秒(2 回目の中央値) | 一番長い 1 枚 | 打ち切り |
|---|---:|---:|---:|---:|---:|
| GLM-OCR(`glm-ocr`) | 0.009 | 0.009、0.016、0.011 | 4.17 | 11.8 秒(2 段組みの英語、3,596 字) | 0 枚 |
| YomiToku(`yomitoku`) | 0.061 | 0.002、0.060、0.007 | 0.44 | 1.5 秒(同じページ) | — |

- GLM-OCR の数字は、spark-ai-lab の調査(CER 0.011、1 枚 4.9 秒)とほぼ同じ。窓口を通しても変わらない。
- YomiToku の CER が高いのは、画面の写しの読む順(欄ごとに読む)で、文字そのものの違いではない(調査と同じ)。ふりがなのある縦書き(0.060)は、
  ふりがなを無視した分の並びの違い。
- 打ち切り(同じ行の繰り返し、出す長さの上限)は、17 枚 × 2 回で 1 度も起きなかった。打ち切る仕組みは、偽の文字の試し(`tests/test_ocr_glm.py`)だけで確かめた。
- 大きい写真: 縦書きの写真を 3024×4032(1,200 万画素)に広げた画像は、8.7〜10.4 秒、文字は元の大きさと同じ 610 字。
  GLM-OCR の部品が、読む前に小さくするので、GPU のメモリは増えなかった(下)。

### 起こす秒と GPU のメモリ

| 項目 | GLM-OCR |
|---|---|
| worker を起こす秒(重みがディスクにあるとき) | 6.4〜6.8 秒(慣らしの 1 枚を含む) |
| GPU 全体の増え(載せて、読み終えて 5 秒たったあと) | +2,462 MiB(13,308 → 15,770) |
| GPU 全体の増え(読んでいるあいだの最大) | +4,216 MiB(→ 17,520〜17,524。1 枚目の 2 段組みのページも、1,200 万画素の写真も同じ) |
| YomiToku と両方を載せて読んだあとの最大 | 19,301 MiB(24,564 MiB に収まる) |
| `off` にしたあと | 13,308 MiB(始める前と同じに戻った) |

## Step 4: 常駐の窓口

TBD(常駐の窓口を起こし直して、新しいコードにするのは、利用者に聞いてから)。

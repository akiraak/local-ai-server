# OCR(YomiToku)を速くする: 結果

プラン: [ocr-speedup.md](ocr-speedup.md)

## Step 1: spark で見つけた 3 つの工夫を、titan で測る(2026-12-02)

### まとめ

- 3 つとも、titan でも効いた。全部を入れると、17 枚の合計が 8.45 → 6.86 秒(−19%)。spark(22.31 → 12.09 秒、−46%)ほどは縮まない。
- 文字が変わらない組み合わせ(`rep-fast` と `OMP_NUM_THREADS=1`)では、8.45 → 7.12 秒(−16%)。
- `tf32` は、効きが小さく(−4%)、17 枚のうち 1 枚で 1 文字変わった。
- 2 回測って、合計の秒の違いは、どの工夫でも 0.07 秒より小さい(1% より小さい)。工夫ごとの差は、ぶれの幅より大きい。

### 測った所と、測り方

- マシン: titan(WSL2、RTX 3090 Ti 24 GB、ドライバ 610.88、CPU は 32 個に見える、メモリ 47 GiB)。
- 版: Python 3.12.3、torch 2.11.0+cu128、cuDNN 9.19、yomitoku 0.16.3(`venv-ocr`)。
- 画像: spark-ai-lab の調査の `set1/` の 17 枚。1 枚ごとに、数えない 1 回のあと 5 回測り、中央値を取って、17 枚ぶんを足した。
- 窓口は通さず、`localai/ocr.py` の `Reader` を直に呼んだ(spark-ai-lab の `experiments/spark-local-ai-bench/` の `bench_local.py ocr`)。秒は、画像を開いてから文字にし終えるまで(worker の `model_seconds` と同じ範囲)。
- 工夫は、動かしているあいだだけ入れた(spark-ai-lab の `ocr_tune.py`)。YomiToku のファイルも、このリポジトリのコードも変えていない。
- 測るあいだ、常駐の窓口を `off` にして、ほかの頼みを断らせた([tools/quiet_run.py](../../tools/quiet_run.py))。worker は全部止まり、文字起こしのつなぎは 0 本、GPU のメモリは全体で 295 MiB(測りを始める前の値)。測り終えたあと `keep` に戻し、worker が 3 つとも `ready` になり、文字起こしのつなぎ 2 本が自分でつなぎ直したのを見た。
- 流し方: `TOKEN=<鍵> python3 tools/quiet_run.py --state work/ocr-speedup/<名前>.state.json -- tools/ocr_tune_bench.sh <名前>`([tools/ocr_tune_bench.sh](../../tools/ocr_tune_bench.sh))。
- 2 回流した: 1 回目 21:48〜21:53(5 本)、2 回目 21:54〜21:59(6 本。`rep-fast` と `OMP_NUM_THREADS=1` の組み合わせを足した)。窓口が `off` だったのは、合わせて 10 分ほど。

### 工夫ごとの秒

17 枚の合計の秒(titan)。「差」は、何もしないときの 2 回の平均(8.45 秒)から。

| 工夫 | 1 回目 | 2 回目 | 平均 | 差 | CPU の秒(2 回目) | 文字が、何もしないときと同じ枚数 |
|---|---|---|---|---|---|---|
| 何もしない | 8.41 | 8.48 | 8.45 | — | 29.39 | 17 / 17 |
| (1) `rep-fast` | 7.87 | 7.82 | 7.85 | −7% | 28.70 | 17 / 17 |
| (2) `tf32` | 8.08 | 8.12 | 8.10 | −4% | 28.92 | 16 / 17 |
| (1) と (2) | 7.46 | 7.51 | 7.49 | −11% | 28.14 | 16 / 17 |
| (1) と (2) と (3) `OMP_NUM_THREADS=1` | 6.86 | 6.85 | 6.86 | −19% | 24.43 | 16 / 17 |
| (1) と (3) | (測っていない) | 7.12 | 7.12 | −16% | 24.84 | 17 / 17 |

- ぶれ: 同じ工夫の 1 回目と 2 回目の違いは、0.01〜0.07 秒。1 回の中の 5 回(17 枚を 1 回ずつ足したもの)の幅は、どの工夫でも 0.21 秒まで(例: 何もしない、2 回目は 8.40〜8.51 秒。いちばん広いのは `rep-fast` の 2 回目で 7.77〜7.98 秒)。
- (3) だけの効きは、(1) と重ねたときが 7.82 → 7.12 秒(−0.70 秒)、(1) と (2) に重ねたときが 7.51 → 6.85 秒(−0.66 秒)。titan でも速くなった(遅くはならなかった)。CPU の秒は 4 秒ほど減った。
  - 何もしないものに (3) だけを足した値は、測っていない(spark-ai-lab の道具は、工夫の名前が無いと、結果の行を「何もしない」と分けて書かないため。道具は変えていない)。要るなら、Step 2 で測る。
- spark との比べ(spark の値は、TODO に写してあった spark-ai-lab の結果): spark は 22.31 →(1)20.21、(2)15.66、(1)(2)(3) 12.09 秒。titan では、(2) の効きが spark(−30%)よりずっと小さい(−4%)。(1) は同じくらい(spark −9%、titan −7%)。
- 読み込みの秒(モデルを読んで、慣らしの 1 枚まで)は、どの工夫でも 4.7〜5.0 秒で、違いは見えない。
- GPU のメモリ(`nvidia-smi` の全体の値。ほかに何も載っていないとき): 読んだあと 1,330〜1,520 MiB、17 枚を読み終えたあと 3,912〜4,056 MiB。PyTorch が取った最大は 3,278〜3,422 MiB。工夫による違いは見えない(ぶれの中)。

### 1 枚ごとの秒(2 回目、5 回の中央値)

| 画像 | 何もしない | (1) | (2) | (1)(2) | (1)(2)(3) | (1)(3) |
|---|---|---|---|---|---|---|
| book-en-1 | 0.713 | 0.636 | 0.674 | 0.619 | 0.541 | 0.554 |
| book-en-1-photo | 0.641 | 0.574 | 0.605 | 0.563 | 0.479 | 0.518 |
| book-en-2col | 1.477 | 1.294 | 1.386 | 1.208 | 1.025 | 1.051 |
| book-ja-horiz | 0.576 | 0.517 | 0.552 | 0.505 | 0.432 | 0.466 |
| book-ja-vert-1 | 0.421 | 0.400 | 0.427 | 0.378 | 0.345 | 0.357 |
| book-ja-vert-1-photo | 0.413 | 0.380 | 0.393 | 0.364 | 0.339 | 0.352 |
| book-ja-vert-ruby | 0.525 | 0.488 | 0.502 | 0.462 | 0.413 | 0.437 |
| doc-ja-form | 0.404 | 0.371 | 0.375 | 0.365 | 0.351 | 0.370 |
| doc-ja-form-photo | 0.360 | 0.340 | 0.343 | 0.337 | 0.334 | 0.349 |
| scr-en-dialog | 0.390 | 0.354 | 0.368 | 0.352 | 0.313 | 0.340 |
| scr-en-docs | 0.468 | 0.435 | 0.455 | 0.440 | 0.406 | 0.424 |
| scr-en-small | 0.492 | 0.460 | 0.474 | 0.416 | 0.405 | 0.417 |
| scr-ja-article | 0.397 | 0.388 | 0.385 | 0.375 | 0.344 | 0.344 |
| scr-ja-chat | 0.341 | 0.340 | 0.333 | 0.319 | 0.312 | 0.320 |
| scr-ja-settings | 0.304 | 0.303 | 0.295 | 0.284 | 0.273 | 0.286 |
| scr-ja-subtitle | 0.221 | 0.215 | 0.216 | 0.217 | 0.220 | 0.211 |
| scr-mix-table | 0.336 | 0.329 | 0.339 | 0.306 | 0.323 | 0.326 |

- 効くのは、文字の多い画像(本のページ)。いちばん長い `book-en-2col`(3,598 文字)は 1.48 → 1.03 秒(−31%)。文字の少ない画面(`scr-ja-subtitle`、68 文字)は、変わらない。

### 文字の違い

- 同じ工夫なら、5 回とも、2 回の測りとも、返る文字は同じだった(どの工夫でも 17 / 17)。
- (1) `rep-fast` と (3) `OMP_NUM_THREADS=1` は、文字を変えない(17 枚とも、何もしないときと同じ)。
- (2) `tf32` を入れると、`book-en-1-photo` の 1 文字が変わる: 「However **litle** known」→「However **little** known」。正解は「little」なので、この 1 枚では、読み違いが直る向きだった。ただし、答えの数字が少し動いた結果で、ほかの画像で逆に崩れることもありうる(spark では、別の 1 枚 `book-ja-vert-ruby` で 2 文字ぶんが消えた。titan では、その画像は変わらなかった)。
- 正解と似ている度合い(17 枚の平均、空白と改行を除く)は、どの工夫でも 0.9577。

### 気づいたこと

- torch の既定で、cuDNN の TF32(畳み込み)は、はじめから入っている(`torch.backends.cudnn.allow_tf32` が True)。`tf32` で足されるのは、行列の積(`torch.backends.cuda.matmul.allow_tf32`)のぶんだけ。
- ほかの頼みを断らせる前に、文字起こしのつなぎが 2 本つながったまま(1 本は音が流れていた)流した「何もしない」の 1 本は、17 枚の合計が 9.16 秒だった(断らせたときは 8.41、8.48 秒)。ほかの頼みがあると、8% ほど遅く出る。このぶんは、途中で止めたので、上の表には使っていない。
- 2026-12-02 に窓口の `/api/ocr` ごしに測った 9.82 秒(TODO に書いてあった値)とは、測り方が違う(窓口ごし、ほかの worker が載ったまま、ほかの頼みを断っていない)。ここの 8.45 秒と、そのまま比べない。

### ファイル(`work/ocr-speedup/`。リポジトリには入れない)

| ファイル | 中身 |
|---|---|
| [titan-quiet-1.summary.md](../../work/ocr-speedup/titan-quiet-1.summary.md)、[titan-quiet-2.summary.md](../../work/ocr-speedup/titan-quiet-2.summary.md) | 道具(`ocr_tune_summary.py`)が出した表と、文字が違う所 |
| [titan-quiet-1.jsonl](../../work/ocr-speedup/titan-quiet-1.jsonl)、[titan-quiet-2.jsonl](../../work/ocr-speedup/titan-quiet-2.jsonl) | 1 回ごとの秒と、返った文字 |
| [titan-quiet-1.state.json](../../work/ocr-speedup/titan-quiet-1.state.json)、[titan-quiet-2.state.json](../../work/ocr-speedup/titan-quiet-2.state.json) | 窓口の様子(前、`off` のあいだ、戻したあと) |
| [titan-quiet-1.env.txt](../../work/ocr-speedup/titan-quiet-1.env.txt)、[titan-quiet-2.env.txt](../../work/ocr-speedup/titan-quiet-2.env.txt) | 版、`nvidia-smi`、`free -h`(`off` にしたあと、測る前) |
| [titan-quiet-1.log](../../work/ocr-speedup/titan-quiet-1.log)、[titan-quiet-2.log](../../work/ocr-speedup/titan-quiet-2.log) | 道具の出したログ |
| [titan-shared-partial.jsonl](../../work/ocr-speedup/titan-shared-partial.jsonl)、[titan-shared-partial.state.txt](../../work/ocr-speedup/titan-shared-partial.state.txt) | ほかの頼みを断らせずに流して、途中で止めたぶん(数字には使わない) |

## Step 2: ほかの手法

TBD(まだ始めていない)。

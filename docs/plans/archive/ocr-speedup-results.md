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
- 測るあいだ、常駐の窓口を `off` にして、ほかの頼みを断らせた([tools/quiet_run.py](../../../tools/quiet_run.py))。worker は全部止まり、文字起こしのつなぎは 0 本、GPU のメモリは全体で 295 MiB(測りを始める前の値)。測り終えたあと `keep` に戻し、worker が 3 つとも `ready` になり、文字起こしのつなぎ 2 本が自分でつなぎ直したのを見た。
- 流し方: `TOKEN=<鍵> python3 tools/quiet_run.py --state work/ocr-speedup/<名前>.state.json -- tools/ocr_tune_bench.sh <名前>`([tools/ocr_tune_bench.sh](../../../tools/ocr_tune_bench.sh))。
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
  - 何もしないものに (3) だけを足した値は、測っていない(spark-ai-lab の道具は、工夫の名前が無いと、結果の行を「何もしない」と分けて書かないため。道具は変えていない)。Step 2 で測った: 8.41 → 7.76 秒(下の「Step 2-1」)。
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
| [titan-quiet-1.summary.md](../../../work/ocr-speedup/titan-quiet-1.summary.md)、[titan-quiet-2.summary.md](../../../work/ocr-speedup/titan-quiet-2.summary.md) | 道具(`ocr_tune_summary.py`)が出した表と、文字が違う所 |
| [titan-quiet-1.jsonl](../../../work/ocr-speedup/titan-quiet-1.jsonl)、[titan-quiet-2.jsonl](../../../work/ocr-speedup/titan-quiet-2.jsonl) | 1 回ごとの秒と、返った文字 |
| [titan-quiet-1.state.json](../../../work/ocr-speedup/titan-quiet-1.state.json)、[titan-quiet-2.state.json](../../../work/ocr-speedup/titan-quiet-2.state.json) | 窓口の様子(前、`off` のあいだ、戻したあと) |
| [titan-quiet-1.env.txt](../../../work/ocr-speedup/titan-quiet-1.env.txt)、[titan-quiet-2.env.txt](../../../work/ocr-speedup/titan-quiet-2.env.txt) | 版、`nvidia-smi`、`free -h`(`off` にしたあと、測る前) |
| [titan-quiet-1.log](../../../work/ocr-speedup/titan-quiet-1.log)、[titan-quiet-2.log](../../../work/ocr-speedup/titan-quiet-2.log) | 道具の出したログ |
| [titan-shared-partial.jsonl](../../../work/ocr-speedup/titan-shared-partial.jsonl)、[titan-shared-partial.state.txt](../../../work/ocr-speedup/titan-shared-partial.state.txt) | ほかの頼みを断らせずに流して、途中で止めたぶん(数字には使わない) |

## Step 2: ほかの手法を調べて、測る(2026-12-02)

### まとめ

- 文字を変えない手法を重ねると、17 枚の合計が 8.40 → 6.23 秒(−26%)になった。Step 1 の文字を変えない組み合わせ(7.15〜7.20 秒)から、さらに 1 秒近く縮む。CPU の秒も 29 → 12 秒に減る。
  - 重ねたもの: `rep-fast`(Step 1)、終わりの印の確かめを CPU でする(`eos-cpu`)、1 度に読む行を増やす(`budget-16000`)、文字を見つける所の前処理を GPU でする(`det-pre-gpu`)、OpenCV のスレッドを 8 本にする(`cv8`)、`OMP_NUM_THREADS=4`。
- そこに、文字を読むモデルの前半だけを半精度にする(`enc-fp16`)を足すと、5.13 秒(−39%)。17 枚のうち 1 枚で 1 文字変わる(Step 1 の `tf32` と同じ所の「litle」→「little」。正解は「little」)。`enc-fp16` を入れるなら、`tf32` は要らない(足しても縮まない)。
- 試して外す向きのもの: 文字を 1 度に全部出す、ゆがみ直しを切る、画像を縮める(速いが、正解と似ている度合いが 0.958 から 0.89〜0.94 に落ちる)、軽いモデル(0.6 秒しか縮まず、12 枚で文字が変わる)、`cudnn.benchmark`(1 枚 17 秒かかる)、`channels_last`、畳み込みのモデルの半精度、仕上げをやめる、縮めた画像から行を切り出す(どれも縮まない)。
- 試さなかったもの: ONNX Runtime と TensorRT、`torch.compile`、ゆがみ直しの傾きの探しを GPU でする(わけは下の表)。YomiToku の新しい版は無い(0.16.3 が、2026-12-02 の PyPI でいちばん新しい)。

### 測り方

- Step 1 と同じ(titan、同じ 17 枚、数えない 1 回のあと 5 回、`Reader` を直に呼ぶ、合計の秒は 1 枚ごとの中央値を足したもの)。測るあいだは、窓口を `off` にした([tools/quiet_run.py](../../../tools/quiet_run.py))。
- 道具: [tools/ocr_speedup_bench.py](../../../tools/ocr_speedup_bench.py)(手法の名前と中身は、頭の `TUNES`。部品の名前は `PARTS`)、[tools/ocr_speedup_runs.sh](../../../tools/ocr_speedup_runs.sh)(何本も続けて流す)、[tools/ocr_speedup_parts.py](../../../tools/ocr_speedup_parts.py)(部品ごとの表)。`rep-fast` と `tf32` の中身は、spark-ai-lab の `ocr_tune.py` のものを呼ぶ。
- 4 回に分けて流した。どの回も、はじめに「何もしない」を 1 本流して、文字を比べる元にした。「何もしない」の合計は、4 回とも 8.39〜8.42 秒(Step 1 は 8.41、8.48 秒)。

| 回 | 時刻 | 本数 | 中身 |
|---|---|---|---|
| `parts-1` | 22:07〜22:14 | 7 | 部品ごとの秒、同時に動かすか 1 つずつか、`OMP_NUM_THREADS=1` だけ |
| `tunes-1` | 22:21〜22:32 | 14 | 部品ごとの細かい秒、手法を 1 つずつ |
| `tunes-2` | 22:35〜22:49 | 17 | スレッドの数、前処理を GPU で、軽いモデル、組み合わせ |
| `tunes-3` | 22:50〜22:59 | 12 | 組み合わせ |

- 窓口が `off` だったのは、合わせて 40 分ほど。どの回のあとも `keep` に戻り、worker が 3 つとも `ready` になった。文字起こしのつなぎは、戻して 10〜60 秒ほどで、アプリの側からつなぎ直してきた(回のあいだが 30 秒しか空かなかった `tunes-2` と `tunes-3` のあいだは、つなぎ直す前に、次の回が始まった)。
- GPU のメモリ(PyTorch が取った最大)は、どの手法でも 3.0〜3.6 GB で、手法による違いは見えない。読み込みの秒も 3.0〜3.7 秒で、手法による違いは見えない(軽いモデルも 3.4 秒)。

### Step 2-1: 部品ごとの秒

何もしないときに、1 つずつ動かし(`serial`)、部品の終わりごとに GPU を待って(`--sync`)測ったもの(`tunes-1`。合計 8.45 秒)。

| 部品 | 秒 | 割合 | 中身 |
|---|---|---|---|
| 文字を読む(PARSeq) | 4.60 | 54% | |
| 　画像を数字にする(`encode`) | 1.60 | 19% | GPU。行の画像を、12 段の Transformer に通す |
| 　1 文字ずつ出す、仕上げる(`decode`) | 1.52 | 18% | GPU。2,034 回呼ぶ(1 回 0.75 ミリ秒) |
| 　その残り(GPU から値を取る、点数にする、など) | 1.13 | 13% | `rep-fast` と `eos-cpu` が縮める所 |
| 　行を切り出す | 0.30 | 4% | CPU(OpenCV) |
| ゆがみ直し | 1.42 | 17% | |
| 　見つけたページを整える(`refine`) | 0.76 | 9% | CPU。平らなページの傾きを、61 通りに回して探す(OpenCV) |
| 　ページを見つける(モデル) | 0.32 | 4% | GPU(もう半精度で動いている) |
| 　平らな画像を作る、紙の外を塗る | 0.32 | 4% | CPU(OpenCV) |
| 文字を見つける(DBNet) | 1.33 | 16% | |
| 　モデル | 0.63 | 7% | GPU |
| 　画像を整える(前処理) | 0.58 | 7% | CPU(NumPy)。`det-pre-gpu` が縮める所 |
| 　行の四角にする | 0.09 | 1% | |
| 配置と表(RT-DETRv2) | 0.92 | 11% | モデルが 0.70 秒 |
| 画像を開く | 0.08 | 1% | |
| まとめる、読む順、Markdown、飾りの無い文字 | 0.02 | 0.3% | |

- 文字の多い画像ほど、文字を読む所の割合が大きい(`book-en-2col` は 1.32 秒のうち 1.04 秒)。文字の少ない画面(`scr-ja-subtitle`、0.26 秒)は、ゆがみ直し、文字を見つける、配置が、ほぼ同じ大きさで並ぶ。
- GPU を使わない所(CPU)が、合わせて 2.2 秒ほどある(ゆがみ直しの 1.1 秒、文字を見つける所の前処理、行の切り出し、配置の前処理)。
- 同時に動かすか、1 つずつか: YomiToku は、「文字を見つける→読む」の流れと、配置を、2 本のスレッドで同時に動かす。何もしないときは、1 つずつ動かしても変わらない(8.41 → 8.25 秒)。同時に動かす得が出ていない。`OMP_NUM_THREADS=1` にすると、同時のほうが速くなる(同時 7.76 秒、1 つずつ 8.35 秒)。Step 1 の (3) が効くのは、スレッドの取り合いが減って、同時に動かす得が出るため、と見られる。
  - Step 1 で測っていなかった「何もしないものに (3) だけ」は、8.41 → 7.76 秒(−8%、文字は 17 枚とも同じ)。
- OpenCV は、既定で CPU の数(32 本)のスレッドを使う。CPU の秒(29 秒)の半分より多くが、これで使われている(`cv8` で 25 → 12 秒)。
- 手法を重ねたあと(文字を変えない組み合わせ。`tunes-3`、1 つずつ動かして 6.58 秒)に残るのは、文字を読む 3.46 秒(`encode` 1.68、`decode` 1.11。1,349 回)、ゆがみ直し 1.25 秒(`refine` 0.61)、配置 0.89 秒、文字を見つける 0.81 秒(前処理は 0.58 → 0.11 秒)。

### Step 2-2: 調べたこと

- YomiToku の版: PyPI のいちばん新しい版は 0.16.3(2026-12-02。入っているものと同じ)。上げる先が無い。
- [リリースの記録](https://github.com/kotaro-kinoshita/yomitoku/releases)で、速さに関わるもの: 0.16.1 の「PARSeq のデコードで、エンコーダ出力の K/V 射影をバッチごとに 1 回だけ計算する」(もう入っている)、0.13.1 の繰り返しで止める仕組みと軽いモデル。TensorRT、半精度、`torch.compile` は、出てこない。
- [設定の説明](https://kotaro-kinoshita.github.io/yomitoku/configuration/)にある、速さに関わる設定: `data.width_budget` と `data.batch_size`(1 度に読む行)、`decode_ar`(0 で、1 度に全部出す。「認識結果が変わり精度が下がる場合があります」)、`refine_iters`(0 で軽い)、`infer_onnx`、軽いモデル。`TextRecognizer` の引数 `source_downscale` と `num_parallel_batches`(CPU のときだけ)は、説明が無い(コードで見た)。
- issue: 速さの話は [#276](https://github.com/kotaro-kinoshita/yomitoku/issues/276) の 1 つ(Mac の GPU で、エンコーダだけを半精度にする案。CUDA では「未計測」)。ここの `enc-fp16` と同じ考え。
- 入っているコード(0.16.3)を読んで分かったこと: 文字を読むモデルは、行を幅で並べて、幅の予算(行の数 × いちばん広い幅 ≦ 8000)でバッチに切る。1 文字ずつ出す繰り返しは、バッチの中のいちばん長い行の文字の数だけ回る。ゆがみ直しは、もう半精度(bfloat16)で動いている。

候補ごとに、試したか:

| 候補 | 試したか | 結果、または試さなかったわけ |
|---|---|---|
| YomiToku の新しい版 | 試せない | 0.16.3 がいちばん新しい |
| `infer_onnx`(ONNX Runtime)、TensorRT | 試さなかった | 文字を読むモデル(秒の 54%)は、ONNX にすると、幅が 800 に固定になり(幅に合わせたバッチが使えない)、途中で止まらずに 101 文字ぶん回り、繰り返しで止める仕組みも外れる(YomiToku のコード)。仕事が増えて、文字も変わる。畳み込みのモデル(文字を見つける、配置)は、半精度にしても縮まなかった(下)ので、GPU の計算の速さが効く所ではない。`venv-ocr` に入っているのは GPU の版ではない `onnxruntime` で、試すには別の venv が要る |
| `torch.compile` | 試さなかった | 文字を読むモデルは、バッチごとに幅と行の数が変わり、1 文字ずつ出す所は 1 回ごとに長さが変わるので、作り直しが続く。起こす秒も延びる。効くかは TBD |
| `torch.backends.cudnn.benchmark` | 3 枚で試して外した | 1 枚 16〜18 秒かかり(2 回目も)、文字も変わった。入力の形が毎回違うため |
| `channels_last` | 測った | 縮まない |
| バッチの切り方 | 測った | 効いた(`budget-16000`) |
| `forward` の中のやり直しの計算 | 測った | 効いた(`eos-cpu`) |
| GPU を使わない所 | 測った | 効いた(`cv8`、`det-pre-gpu`、`OMP_NUM_THREADS`) |
| 半精度を、部品ごとに | 測った | 文字を読むモデルの前半は、効いた(`enc-fp16`)。畳み込みのモデルは、縮まない |
| 軽いモデル | 測った | 外す向き |
| ゆがみ直しを切る、画像を縮める | 測った | 外す向き |
| (足した)同時に動かすのをやめる | 測った | 縮まない |
| (足した)文字を 1 度に全部出す、仕上げをやめる | 測った | 外す向き |
| (足した)ゆがみ直しの傾きの探し(0.6〜0.8 秒)を GPU でする | 試さなかった | 61 通りから 1 つ選ぶ計算で、数字が少し違うと、選ぶ傾きが変わりうる(文字が変わりうる)。手間も大きい。やるなら、別のタスク |
| (足した)1 文字ずつ出す所の、1 回あたりの重さ(0.8 ミリ秒 × 1,349 回)を減らす | 試さなかった | YomiToku のモデルの中を書き直すことになる。やるなら、別のタスク |

### Step 2-3: 手法ごとの秒

17 枚の合計の秒(titan)。「もと」は、その手法を足す前の組み合わせを、同じ回に測った値。

文字が変わらなかったもの(17 枚とも、何もしないときと同じ):

| 手法(道具での名前) | 中身 | もと | 足したあと | 差 | 回 |
|---|---|---|---|---|---|
| `OMP_NUM_THREADS=1` だけ | Step 1 の (3) | 8.41(何もしない) | 7.76 | −0.65 | `parts-1` |
| `OMP_NUM_THREADS` を 2、4 | | 7.15(`rep-fast` と 1) | 7.02、7.02 | −0.13 | `tunes-2` |
| `OMP_WAIT_POLICY=passive` | スレッドの数は既定のまま、待ち方だけ変える | 7.85(`rep-fast`。Step 1) | 7.75 | −0.10 | `tunes-2` |
| `serial` | 同時に動かすのをやめる | 8.41(何もしない) | 8.25 | −0.16 | `parts-1` |
| `serial` | 同じ | 7.76(`OMP_NUM_THREADS=1`) | 8.35 | +0.59 | `parts-1` |
| `eos-cpu` | 「どの行も終わりの印を出したか」を、GPU の上で比べる代わりに、`rep-fast` が CPU に取った値で見る | 7.17(`rep-fast` と `OMP_NUM_THREADS=1`) | 7.00 | −0.17 | `tunes-1` |
| `budget-16000` | 1 度に読む行を増やす(`width_budget` 8000 → 16000、`max_batch_size` 64 → 128) | 7.17(同じ) | 6.76 | −0.41 | `tunes-1` |
| `cv8` | OpenCV のスレッドを 8 本にする(`cv2.setNumThreads`) | 7.15(同じ) | 6.93 | −0.22 | `tunes-2` |
| `cv4`、`cv1` | 同じく 4 本、1 本 | 7.15(同じ) | 7.06、7.93 | −0.09、+0.78 | `tunes-2` |
| `cv16` | 同じく 16 本 | 6.22(下の組み合わせ。`cv8`) | 6.37 | +0.15 | `tunes-3` |
| `det-pre-gpu` | 文字を見つける所の前処理のうち、縮めたあとの計算を、GPU の上で、同じ型でする | 7.15(同じ) | 7.10 | −0.05 | `tunes-2` |
| `det-pre-gpu` | 同じ | 6.34(下の組み合わせから、これを抜いたもの) | 6.22、6.24 | −0.11 | `tunes-3` |
| `src-downscale` | 大きい字は、縮めた画像から行を切り出す | 7.17(同じ) | 7.14 | −0.03 | `tunes-1` |
| `layout-fp16` | 配置のモデルを半精度 | 7.15(同じ) | 7.48 | +0.33 | `tunes-2` |

文字が変わったもの(もとは、どれも `rep-fast` と `OMP_NUM_THREADS=1`。7.15〜7.17 秒):

| 手法 | 中身 | 足したあと | 差 | 文字が同じ枚数 | 正解と似ている度合い | 文字の違い |
|---|---|---|---|---|---|---|
| `enc-fp16` | 文字を読むモデルの `encode` だけ float16 | 6.16 | −1.01 | 16 / 17 | 0.9577 | `book-en-1-photo`: 「litle」→「little」(正解は「little」) |
| `enc-bf16` | 同じく bfloat16 | 6.23 | −0.94 | 15 / 17 | 0.9577 | `book-ja-vert-ruby`: 「豚」→「啄」(正解は「啄」)。`scr-en-docs`: 「use virtual」→「use a virtual」、「environment」→「environme」 |
| `budget-32000` | 幅の予算 32000、行の数 256 まで | 6.72 | −0.45 | 16 / 17 | 0.9577 | `book-ja-vert-ruby`: 「...」→「26」 |
| `refine0` | 仕上げ(`refine_iters`)をやめる | 7.11 | −0.06 | 16 / 17 | 0.9578 | `book-en-1-photo`: 「"」→「“」 |
| `channels-last` | 畳み込みのモデルを `channels_last` に | 7.21 | +0.04 | 16 / 17 | 0.9577 | `book-en-1-photo`: 「litle」→「little」 |
| `det-fp16` | 文字を見つけるモデルを半精度 | 7.18 | +0.03 | 16 / 17 | 0.9577 | 同じ |
| `tiny` | 文字を読むモデルを `parseq-tiny-dynw-v5` に | 6.52 | −0.63 | 5 / 17 | 0.9570 | 12 枚 |
| `nar` | 文字を 1 度に全部出す(`decode_ar = 0`) | 5.41 | −1.76 | 4 / 17 | 0.9361 | 13 枚 |
| `no-dewarp` | ゆがみ直しを切る | 5.53 | −1.64 | 2 / 17 | 0.8880 | 15 枚 |
| `shrink75` | 画像を 0.75 倍に縮めてから読む | 6.88 | −0.29 | 3 / 17 | 0.9332 | 14 枚 |

- 幅の予算は、16000 までは文字が変わらず、32000 では 1 枚変わって、秒はほとんど同じ(6.76 と 6.72)。16000 で足りる。
- 軽いモデル(`tiny`)の重みは、測るために Hugging Face から取ってきた([`KotaroKinoshita/yomitoku-text-recognizer-parseq-tiny-dynw-v5`](https://huggingface.co/KotaroKinoshita/yomitoku-text-recognizer-parseq-tiny-dynw-v5)。`HF_HOME` の中に残っている)。モデルの札に、ライセンスの記載は無い(TBD)。外す向きなので、確かめていない。

重ねたもの:

| 組み合わせ | 合計の秒 | 何もしない(8.40)との差 | CPU の秒 | 文字が同じ枚数 | 回 |
|---|---|---|---|---|---|
| 何もしない | 8.40 | — | 29.2 | 17 / 17 | `tunes-3` |
| Step 1 の (1)(3): `rep-fast`、`OMP_NUM_THREADS=1` | 7.20 | −14% | 24.8 | 17 / 17 | `tunes-3` |
| `rep-fast`、`cv8`、`OMP_NUM_THREADS=4` | 6.79 | −19% | 12.4 | 17 / 17 | `tunes-3` |
| **A**: `eos-cpu`(`rep-fast` を含む)、`budget-16000`、`det-pre-gpu`、`cv8`、`OMP_NUM_THREADS=4` | 6.22、6.24(2 本) | −26% | 12.1 | 17 / 17 | `tunes-3` |
| A の `OMP_NUM_THREADS` を 2、1 に | 6.29、6.41 | −25%、−24% | 11.5、11.3 | 17 / 17 | `tunes-3` |
| **B**: A に `enc-fp16` を足す | 5.13 | −39% | 11.0 | 16 / 17 | `tunes-3` |
| (`cv8` 無し、`OMP_NUM_THREADS=1`)`eos-cpu`、`budget-16000`、`det-pre-gpu`、`enc-fp16` | 5.48 | −35% | 23.4 | 16 / 17 | `tunes-2` |
| 上に `tf32` を足す | 5.48 | −35% | 23.4 | 16 / 17 | `tunes-2` |

- ぶれ: 1 本の中の 5 回(17 枚を 1 回ずつ足したもの)の幅は、A が 6.19〜6.24 秒、B が 5.12〜5.19 秒。A を同じ回に 2 本流して、6.22 と 6.24 秒。
- B で変わる文字は、`book-en-1-photo` の 1 文字だけ(「litle」→「little」)。この 1 文字は、`tf32`、`channels-last`、`det-fp16` でも同じように変わる(数字が少し動くと、変わる所)。

1 枚ごとの秒(`tunes-3`、5 回の中央値):

| 画像 | 何もしない | Step 1 の (1)(3) | A | B | A の差 | B の差 |
|---|---|---|---|---|---|---|
| book-en-1 | 0.707 | 0.561 | 0.473 | 0.393 | −33% | −44% |
| book-en-1-photo | 0.626 | 0.509 | 0.421 | 0.341 | −33% | −46% |
| book-en-2col | 1.454 | 1.092 | 0.869 | 0.619 | −40% | −57% |
| book-ja-horiz | 0.562 | 0.476 | 0.408 | 0.330 | −27% | −41% |
| book-ja-vert-1 | 0.427 | 0.357 | 0.293 | 0.241 | −31% | −44% |
| book-ja-vert-1-photo | 0.421 | 0.347 | 0.280 | 0.235 | −33% | −44% |
| book-ja-vert-ruby | 0.526 | 0.444 | 0.377 | 0.295 | −28% | −44% |
| doc-ja-form | 0.393 | 0.371 | 0.362 | 0.314 | −8% | −20% |
| doc-ja-form-photo | 0.347 | 0.351 | 0.328 | 0.310 | −5% | −11% |
| scr-en-dialog | 0.391 | 0.342 | 0.364 | 0.279 | −7% | −29% |
| scr-en-docs | 0.467 | 0.417 | 0.379 | 0.325 | −19% | −30% |
| scr-en-small | 0.482 | 0.428 | 0.300 | 0.259 | −38% | −46% |
| scr-ja-article | 0.392 | 0.349 | 0.316 | 0.269 | −19% | −31% |
| scr-ja-chat | 0.340 | 0.325 | 0.273 | 0.231 | −20% | −32% |
| scr-ja-settings | 0.307 | 0.285 | 0.255 | 0.211 | −17% | −31% |
| scr-ja-subtitle | 0.219 | 0.216 | 0.188 | 0.196 | −14% | −11% |
| scr-mix-table | 0.335 | 0.331 | 0.333 | 0.286 | −1% | −15% |

- `scr-en-dialog` は、A のほうが Step 1 の (1)(3) より少し遅い(0.342 → 0.364 秒)。どの手法のせいかは、分けて見ていない。

### 気づいたこと(Step 3 で決めるときに)

- 測ったのは、試しの 17 枚だけ。「文字が変わらない」は、この 17 枚で変わらなかった、ということ。`budget-16000` は、バッチの中の行の組み合わせが変わる(行の右の詰め物の幅が変わる)ので、ほかの画像で文字が変わることは、ありうる。`eos-cpu`、`cv8`、`OMP_NUM_THREADS`、`det-pre-gpu` は、計算の中身を変えていない(`det-pre-gpu` は、同じ式を、同じ型で、GPU の上で計算する)。
- `rep-fast` と `eos-cpu` は、YomiToku の `forward` のソースの数行を、動かすときに置き換える。入れるなら、置き換えの元の数行(YomiToku のコード。CC BY-NC-SA 4.0)を、このリポジトリのコードに書くことになる。
- `cv8` と `OMP_NUM_THREADS=4` の数は、titan(CPU が 32 個に見える)で選んだもの。spark に移すときは、選び直す。
- 窓口ごしの秒(`modelSeconds`)は、まだ測っていない(Step 4 で、入れたあとに `tools/ocr_compare.py` で比べる)。

### ファイル(`work/ocr-speedup/`。リポジトリには入れない)

回ごとに、同じ名前で 5 つ: `.summary.md`(表と、文字が違う所)、`.jsonl`(1 回ごとの秒、文字、部品ごとの秒)、`.state.json`(窓口の様子)、`.env.txt`(版、`nvidia-smi`)、`.log`。

| 回 | ファイル |
|---|---|
| `parts-1` | [summary](../../../work/ocr-speedup/parts-1.summary.md)、[jsonl](../../../work/ocr-speedup/parts-1.jsonl)、[state](../../../work/ocr-speedup/parts-1.state.json)、[env](../../../work/ocr-speedup/parts-1.env.txt)、[log](../../../work/ocr-speedup/parts-1.log) |
| `tunes-1` | [summary](../../../work/ocr-speedup/tunes-1.summary.md)、[jsonl](../../../work/ocr-speedup/tunes-1.jsonl)、[state](../../../work/ocr-speedup/tunes-1.state.json)、[env](../../../work/ocr-speedup/tunes-1.env.txt)、[log](../../../work/ocr-speedup/tunes-1.log) |
| `tunes-2` | [summary](../../../work/ocr-speedup/tunes-2.summary.md)、[jsonl](../../../work/ocr-speedup/tunes-2.jsonl)、[state](../../../work/ocr-speedup/tunes-2.state.json)、[env](../../../work/ocr-speedup/tunes-2.env.txt)、[log](../../../work/ocr-speedup/tunes-2.log) |
| `tunes-3` | [summary](../../../work/ocr-speedup/tunes-3.summary.md)、[jsonl](../../../work/ocr-speedup/tunes-3.jsonl)、[state](../../../work/ocr-speedup/tunes-3.state.json)、[env](../../../work/ocr-speedup/tunes-3.env.txt)、[log](../../../work/ocr-speedup/tunes-3.log) |

- 部品ごとの表は、`python3 tools/ocr_speedup_parts.py work/ocr-speedup/tunes-1.jsonl` で出る(`tunes-2`、`tunes-3` には、組み合わせを入れたあとの表がある)。
- `tunes-3` の「`enc-fp16` と `tiny`」の 1 本(5.99 秒)は、使わない(手法を入れる順のせいで、軽いモデルに替えたときに、ほかの手法が外れた)。

## Step 4: 組み合わせ A を入れて、確かめる(2026-12-03)

### まとめ

- 組み合わせ A(Step 2-3)を、`localai/ocr.py` の `speed_up` と `models/ocr/run.sh` に入れた。中身と名前は `localai/ocr.py` の頭。
- titan で、入れる前と後を、同じ時に測った。17 枚の合計(1 枚ごとの中央値を足したもの):

| 測り方 | 前 | 後 | 差 | 文字 |
|---|---|---|---|---|
| `Reader` を直に呼ぶ(数えない 1 回のあと 5 回) | 8.38 秒 | 6.19 秒 | −26% | 17 枚とも、前と同じ |
| 窓口の `/api/ocr` ごしの `modelSeconds`(4 回通して、2 回目からの 3 回) | 8.34 秒 | 6.23 秒 | −25% | 17 枚とも、Markdown が調査のとき(spark-ai-lab の `out/yomitoku-dewarp/`)と同じ |

- Step 2-3 で測った A(6.22〜6.24 秒)と同じ速さになった。
- CPU の秒(`Reader` を直に。17 枚の合計): 29.2 → 12.0 秒。
- 読み込みの秒、GPU のメモリは、変わらない: 試しの窓口の worker の読み込み(慣らしの 1 枚まで)が 4.86 → 4.73 秒。PyTorch が取った GPU のメモリの山(`Reader` を直に)が 3,422 → 3,158 MiB。
- 常駐の窓口の OCR の worker は、測りのあと(07:20)に起き直して、工夫が入った形で動いている(ログに「速くする工夫: forward、batch、det-pre、cv」。`OMP_NUM_THREADS=4`)。

### 測り方

- マシン: titan(RTX 3090 Ti 24GB、WSL2)。torch 2.11.0+cu128、yomitoku 0.16.3(Step 1、Step 2 と同じ)。
- 流し方: `TOKEN=<鍵> python3 tools/quiet_run.py --state work/ocr-speedup/verify-1.state.json -- tools/ocr_speedup_verify.sh verify-1 <前のコードのフォルダ>`。前のコードは、入れる前のコミット(`4f1ffd9`)を `git worktree` で出したもの。
- `Reader` を直に呼ぶ測り: Step 2 と同じ道具(`tools/ocr_speedup_bench.py`)。前は工夫を入れない `Reader`(`Reader(fast=False)`、`OMP_NUM_THREADS` 無し)、後は入っている工夫ごとの `Reader`(`--shipped`、`OMP_NUM_THREADS=4`)。
- 窓口ごしの測り: 常駐の窓口を `off` にしているあいだに、試しの窓口を別のポート(127.0.0.1 だけ、`idle`)に、前のコードと後のコードで 1 つずつ起こし、`tools/ocr_compare.py --repeat 4` で 17 枚を 4 回通した。秒は、返りの `modelSeconds`。
- ほかの頼みは断って測った。常駐の窓口は、07:17:05 から 07:20:03 まで `off`(約 3 分)。前は `keep`、文字起こしのつなぎが 1 本。戻したあと、`keep`、STT、TTS、OCR が `ready`、つなぎは 07:20:28 に 1 本つなぎ直した。

### 1 枚ごとの秒(titan)

| 画像 | 直に: 前 | 直に: 後 | 窓口ごし: 前 | 窓口ごし: 後 |
|---|---|---|---|---|
| `book-en-1` | 0.696 | 0.460 | 0.683 | 0.467 |
| `book-en-1-photo` | 0.636 | 0.415 | 0.613 | 0.420 |
| `book-en-2col` | 1.483 | 0.853 | 1.429 | 0.870 |
| `book-ja-horiz` | 0.567 | 0.403 | 0.561 | 0.398 |
| `book-ja-vert-1` | 0.430 | 0.288 | 0.424 | 0.292 |
| `book-ja-vert-1-photo` | 0.409 | 0.284 | 0.418 | 0.280 |
| `book-ja-vert-ruby` | 0.519 | 0.371 | 0.514 | 0.373 |
| `doc-ja-form` | 0.385 | 0.365 | 0.388 | 0.366 |
| `doc-ja-form-photo` | 0.343 | 0.345 | 0.349 | 0.339 |
| `scr-en-dialog` | 0.377 | 0.364 | 0.378 | 0.355 |
| `scr-en-docs` | 0.450 | 0.388 | 0.464 | 0.384 |
| `scr-en-small` | 0.482 | 0.293 | 0.495 | 0.297 |
| `scr-ja-article` | 0.391 | 0.326 | 0.406 | 0.324 |
| `scr-ja-chat` | 0.340 | 0.268 | 0.346 | 0.275 |
| `scr-ja-settings` | 0.309 | 0.247 | 0.305 | 0.259 |
| `scr-ja-subtitle` | 0.228 | 0.190 | 0.225 | 0.194 |
| `scr-mix-table` | 0.339 | 0.326 | 0.346 | 0.332 |

- 文字の多いページ(本)ほど縮む(`book-en-2col` は 1.48 → 0.85 秒)。文字の少ない帳票(`doc-ja-form`、`scr-mix-table`)は、ほとんど変わらない。

### 残っていること

- 「文字が変わらない」は、試しの 17 枚で変わらなかった、ということ(Step 2 の「気づいたこと」)。ほかの画像では、1 度に読む行を増やす工夫(`batch`)で変わることが、ありうる。
- スレッドの数(`LOCAL_AI_OCR_OMP_THREADS` 4、`LOCAL_AI_OCR_CV_THREADS` 8)は、titan で選んだもの。spark に移すときは、選び直す。
- YomiToku の版を上げると、工夫は入らなくなる(ログに 1 行出て、元の速さで動く)。上げたら、`localai/ocr.py` の `TUNED_YOMITOKU` と `FORWARD_EDITS` を見直して、測り直す。

### ファイル(`work/ocr-speedup/`。リポジトリには入れない)

| 中身 | ファイル |
|---|---|
| `Reader` を直に呼ぶ測り | [summary](../../../work/ocr-speedup/verify-1.summary.md)、[jsonl](../../../work/ocr-speedup/verify-1.jsonl)、[env](../../../work/ocr-speedup/verify-1.env.txt)、[log](../../../work/ocr-speedup/verify-1.log) |
| 窓口ごしの測り(前) | [compare.json](../../../work/ocr-speedup/verify-1-api-before/compare.json)、[compare.log](../../../work/ocr-speedup/verify-1-api-before/compare.log)、[server.log](../../../work/ocr-speedup/verify-1-api-before/server.log) |
| 窓口ごしの測り(後) | [compare.json](../../../work/ocr-speedup/verify-1-api-after/compare.json)、[compare.log](../../../work/ocr-speedup/verify-1-api-after/compare.log)、[server.log](../../../work/ocr-speedup/verify-1-api-after/server.log) |
| 常駐の窓口の様子(前、`off` のあいだ、後) | [state](../../../work/ocr-speedup/verify-1.state.json) |

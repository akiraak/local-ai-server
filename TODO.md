# TODO

- [~] OCR(YomiToku)を速くする工夫を、titan で確かめて、効けば入れる(利用者、2026-12-02)
  - プラン: [docs/plans/ocr-speedup.md](docs/plans/ocr-speedup.md)、結果: [docs/plans/ocr-speedup-results.md](docs/plans/ocr-speedup-results.md)
  - 利用者(2026-12-02): 「確かめる。local-ai-server の TODO に指示を書いて」
  - 利用者(2026-12-02): 「書かれている高速化以外の手法も調査や検証をします」→ 下の 3 つのほかの手法も、調べて titan で測る(Step 2)
  - 作業するマシン: titan(サーバが常駐している所。試しの画像と OCR の環境がある)
  - 派生元: spark-ai-lab の「spark(RTX Spark N1X)で AI を速く動かす方法を見つける」(2026-12-02 に止めた)。見つけた経緯と spark の数字は、spark-ai-lab の `docs/plans/spark-speedup-results.md` の「Phase 4(前半)」
  - 作業中のファイルは `work/ocr-speedup/`
  - いまの様子: spark で見つけた工夫は 3 つ。どれも spark で見つけたもので、titan の値は Step 1 の行と結果の文書。spark(arm64、WSL2)では、試しの 17 枚(spark-ai-lab の調査の `set1/`)の合計が 22.31 → 12.09 秒になった(工夫ごとの値は下。5 回の中央値を足したもの)。titan の値は、窓口の `/api/ocr` ごしが 9.82 秒(2026-12-02、`modelSeconds` の合計)、窓口を `off` にして `Reader` を直に呼ぶと 8.45 秒(Step 1。測り方が違うので、そのまま比べない)
    - (1) `rep-fast`: 文字を読むモデル(PARSeq。`yomitoku/models/parseq.py` の `forward`)は、文字を 1 つ出すたびに、同じ文字の繰り返しに入っていないかを行ごとに見ていて、そのたびに GPU から値を 1 つずつ取る(`int(tgt_in[b, j])` と `tgt_in[b, 1 : j + 1].tolist()`。行の数は最大 128)。これを、1 文字ごとに 1 回だけ `tgt_in[:, 1 : j + 1].tolist()` で取る形にする。計算の中身は同じ。spark では 22.31 → 20.21 秒、文字は 17 枚とも同じ
    - (2) `tf32`: `torch.backends.cuda.matmul.allow_tf32 = True`(float32 の行列の積で TF32 を使う。YomiToku のモデルは、どれも float32 で動いている)。spark では 22.31 → 15.66 秒。答えの数字が少し変わる: 17 枚のうち 1 枚(`book-ja-vert-ruby`)で、2 文字ぶん(読み違いの「y」と改行)が消えた。spark は float32 の行列の積が特に遅い機械。titan では 8.45 → 8.10 秒(−4%)と、効きが小さかった
    - (3) worker を `OMP_NUM_THREADS=1` で起こす: CPU のスレッドが、待つあいだ回り続けるのを止める。spark では、(1)(2) と合わせて 13.25 → 12.09 秒、CPU の秒が 32.8 → 22.7 秒。titan でも速くなった((1) に重ねて 7.82 → 7.12 秒)
    - 半精度の自動の切り替え(autocast)は、spark では TF32 ほど縮まず、文字が 17 枚のうち 14 枚で変わったので、候補から外した
    - この 3 つのほかの手法は、Step 2 で調べて測った(結果の文書の「Step 2」)
  - 道具は、spark-ai-lab の `experiments/spark-local-ai-bench/` にある(titan にもクローンがある。はじめに `git pull`)。`bench_local.py ocr` は、このリポジトリの `localai/ocr.py` の `Reader` を、窓口を通さずに直に呼んで測る。`--tune` を付けると、`ocr_tune.py` が、動かしているあいだだけ工夫を入れる(YomiToku のファイルも、このリポジトリのファイルも変えない)。`ocr_tune_summary.py` が、結果を表にする
  - [x] Step 1(titan): 測る(コードは変えない。GPU を数分使う)
    - 2026-12-02: 済んだ。窓口を `off` にして 2 回測った(結果の文書の「Step 1」)。17 枚の合計(titan、2 回の平均): 何もしない 8.45 秒 → (1) 7.85、(2) 8.10、(1)(2) 7.49、(1)(2)(3) 6.86、(1)(3) 7.12 秒(2 回目だけ)。2 回の違いは 0.07 秒より小さい
    - 文字: (1) と (3) は 17 枚とも同じ。(2) は 1 枚(`book-en-1-photo`)で 1 文字変わった(「litle」→「little」。正解は「little」)
    - 何もしないものに (3) だけを足した値は、Step 2 で測った(8.41 → 7.76 秒)
    - する前に: `nvidia-smi` と `free -h`。GPU のメモリは、測りの分として 3.5 GB ほど空いていること
    - 決定(2026-12-02、利用者): 「速度を図るときは他のリクエストは遮断しておこなって」→ 測るあいだは、窓口を `off` にして頼みを断らせ、終わったら戻す(`tools/quiet_run.py` で包む。文字起こしのつなぎも、そのあいだ切れる)。Step 2 の測りも同じ
    - 2026-12-02 21:45: はじめ、断らせずに流し始めた(文字起こしのつなぎが 2 本つながっていた)。利用者に言われて途中で止めた。そのぶんは `work/ocr-speedup/titan-shared-partial.jsonl`(数字には使わない)
    - 流し方(下の 5 本を、`tools/ocr_tune_bench.sh` にまとめた): `TOKEN=$(cat ~/.local/share/local-ai-server/token) python3 tools/quiet_run.py --state work/ocr-speedup/<名前>.state.json -- tools/ocr_tune_bench.sh <名前>`
    - 流すもの(titan の WSL で。5 本で、合わせて 10 分ほどの見込み):
      ```bash
      cd ~/spark-ai-lab && git pull && cd experiments/spark-local-ai-bench
      export HF_HOME=~/.local/share/local-ai-server/hf HF_HUB_DISABLE_TELEMETRY=1
      PY=~/.local/share/local-ai-server/venv-ocr/bin/python
      SET=~/.local/share/spark-ai-lab/image-ocr/set1
      OUT=~/local-ai-server/work/ocr-speedup/titan.jsonl; mkdir -p "$(dirname "$OUT")"; rm -f "$OUT"
      run() { "$PY" bench_local.py ocr --label titan --repo ~/local-ai-server --images "$SET" --out "$OUT" --repeats 5 --tune "$1"; }
      run ""; run rep-fast; run tf32; run tf32,rep-fast
      OMP_NUM_THREADS=1 run tf32,rep-fast
      python3 ocr_tune_summary.py "$OUT" --truth "$SET/truth"
      ```
    - 見るもの: 表の「合計の秒」(何もしない行が、今の titan の値。窓口ごしの 9.82 秒と近いはず)、「文字が、何もしないときと同じ枚数」、下に出る「文字が違う所」。数字がぶれるようなら、もう 1 度流して、ぶれの幅も書く
    - 済んだと言えるのは: 表と、文字が違う所を、`docs/plans/ocr-speedup-results.md` に書いた(titan で測った値と書く。torch と yomitoku の版、`nvidia-smi` の様子も)
    - うまくいかないとき: `RuntimeError: yomitoku の版が違う` → PARSeq の `forward` の形が、spark で見た 0.16.3 と違う(`ocr_tune.py` の `_OLD` と見比べる)。GPU のメモリが足りない → サーバの OCR の worker が載ったままなら、`/api/status` で様子を見て、利用者に聞く(止めて測るかは、利用者が決める)
  - [x] Step 2(titan): 上の 3 つのほかの手法を調べて、測る(コードは変えない。試しは、動かしているあいだだけ入れる形で)
    - 2026-12-02: 済んだ。窓口を `off` にして 4 回測った(合わせて 40 分ほど)。17 枚の合計(titan): 何もしない 8.40 秒 → 文字を変えない組み合わせ A で 6.23 秒(−26%)、A に `enc-fp16` を足した B で 5.13 秒(−39%。1 枚で 1 文字変わる)
      - A: `rep-fast`、`eos-cpu`(終わりの印の確かめを CPU で)、`budget-16000`(1 度に読む行を増やす)、`det-pre-gpu`(文字を見つける所の前処理を GPU で)、`cv8`(OpenCV のスレッドを 8 本に)、`OMP_NUM_THREADS=4`
      - B で変わる文字: `book-en-1-photo` の「litle」→「little」(正解は「little」。`tf32` と同じ所)。`enc-fp16` を入れるなら、`tf32` は要らない(足しても縮まない)
      - 外す向き: 文字を 1 度に全部出す、ゆがみ直しを切る、画像を縮める、軽いモデル(文字が大きく変わる)、`cudnn.benchmark`(1 枚 17 秒)、`channels_last`、畳み込みのモデルの半精度、仕上げをやめる、縮めた画像から切り出す(縮まない)
      - 試さなかった(わけは結果の文書): ONNX Runtime と TensorRT、`torch.compile`、ゆがみ直しの傾きの探しを GPU でする、1 文字ずつ出す所の書き直し。YomiToku の新しい版は無い(0.16.3 がいちばん新しい)
    - 道具: `tools/ocr_speedup_bench.py`(手法は頭の `TUNES`)、`tools/ocr_speedup_runs.sh`、`tools/ocr_speedup_parts.py`
    - 依存: Step 1(何もしないときの秒と、3 つの工夫の秒が、比べる元になる)
    - [x] Step 2-1: 1 枚の秒が、どの部品にどれだけかかっているかを測る(ここで、どこを縮めるかを決める)
      - 分ける所: 画像を開く(`localai/ocr.py` の `open_image`)、ゆがみ直し、文字を見つける(DBNet)と配置(RT-DETRv2)(YomiToku の `DocumentAnalyzer.run` が、2 本のスレッドで同時に動かす)、表、文字を読む(PARSeq)、読む順、Markdown を作る
      - GPU の秒は、`torch.cuda.synchronize()` を挟まないと、次の部品の秒に入る。挟むと全体が少し遅くなるので、合計の秒は、挟まないで測ったものと別に書く
    - [x] Step 2-2: 手法を調べる(YomiToku の [GitHub](https://github.com/kotaro-kinoshita/yomitoku) の説明、リリース、issue。PyTorch と ONNX Runtime の説明)。候補ごとに、試すか、試さないか(わけ)を、結果の文書に書く
      - 候補(調べる前に挙げたもの。効くかは、どれも TBD。Step 2-1 で秒の小さかった部品のものは、試さない)
        - 文字が変わらないはずのもの
          - YomiToku の新しい版(入っているのは 0.16.3。速さに関わる変更が入っていないか)。版を上げると、モデルも変わって文字が変わるかもしれないので、変わるなら下の「文字が変わるもの」の扱い
          - YomiToku の `infer_onnx`(部品ごとにある。ONNX Runtime の `CUDAExecutionProvider`)。`venv-ocr` に入っているのは `onnxruntime`(GPU の版ではない)なので、試すには別の venv に `onnxruntime-gpu` を入れる(`venv-ocr` は変えない)。文字を読む部品は、`infer_onnx` のとき `dynamic_width` が切れる(`yomitoku/text_recognizer.py`)。TensorRT も、この線で調べる
          - `torch.compile`、`channels_last`、`torch.backends.cudnn.benchmark`。画像ごとに入力の大きさが変わるので、作り直しが起きて遅くなるかもしれない。起こす秒(`load_seconds`)が延びるなら、それも書く
          - 文字を読む部品のバッチの切り方(今は `parseq-middle-dynw-v5` の既定: `batch_size` 10、`max_batch_size` 64、幅の予算で切る)。行の長さで並べてから切る形も
          - 文字を読むモデルの `forward`(1 文字ずつ出す繰り返し)の中で、繰り返しのたびにやり直している計算が無いか((1) の続き)
          - GPU を使わない所(前処理、後処理、読む順、Markdown)。Step 2-1 で大きければ
        - 文字が変わるもの(速さと正しさの引き換え。測って、利用者に聞く)
          - 半精度を、部品ごとに掛ける(全部に掛けたものは、外した。ゆがみ直しは、YomiToku がもう `torch.autocast` を使っている)。spark で部品ごとに試したかは、spark-ai-lab の結果の文書で確かめる
          - 文字を読むモデルを軽いものにする(YomiToku に `parseq-tiny-dynw-v5`、`parseq-small` などの設定がある)。入れるなら、ライセンスを確かめて `README.md` の「モデル」の表に書く
          - ゆがみ直しを切る、画像を縮めてから読む
      - ここに無い手法を見つけたら、足す
    - [x] Step 2-3: 試すと決めた手法を、titan で測る
      - 測り方は Step 1 と同じ(同じ 17 枚、5 回、`Reader` を直に呼ぶ。合計の秒、文字が何もしないときと同じ枚数、文字が違う所)。Step 1 で効いた工夫と重ねたときの秒も測る
      - 文字が変わる手法は、正解(`set1/truth`)との違いも出す(`ocr_tune_summary.py --truth`)
      - GPU のメモリ(増えるか)と、起こす秒も書く(GPU は、ほかのものと分け合うので)
      - 道具: spark-ai-lab の `ocr_tune.py` に無い工夫は、このリポジトリの `tools/` に道具を作って測る(spark-ai-lab のファイルは変えない)。出た結果は `work/ocr-speedup/` に置き、プランからリンクを張る
    - 済んだと言えるのは: `docs/plans/ocr-speedup-results.md` に、部品ごとの秒、候補ごとの「試した(秒、文字の違い、GPU のメモリ)/ 試さなかった(わけ)」を書いた
  - [x] Step 3: 結果を利用者に見せて、入れるものを決めてもらう
    - 決まったこと(利用者、2026-12-03):「Aでいきます」。入れるのは、文字を変えない組み合わせ A(`rep-fast`、`eos-cpu`、`budget-16000`、`det-pre-gpu`、`cv8`、`OMP_NUM_THREADS=4`)
    - `enc-fp16`(B)と `tf32` は入れない(A に入っていない)。文字は変わらないので、`MODEL` の名前はそのまま
    - YomiToku の `forward` のソースの数行を置き換えの元として書くことは、はっきりとは聞けていない(A に `rep-fast` と `eos-cpu` が入っているので、よいものとして進める、というのは私の解釈。Step 4 を始めるときに確かめる)
    - (1) は、文字が全部同じで、速くなっていれば、入れる向き。(2) は、文字が変わる画像があれば、変わり方を見せて聞く。(3) は、速くなっていれば入れる向き(遅くなっていれば入れない)
    - Step 2 の手法は、文字が同じで速くなっていれば、入れる向き。文字が変わるもの、venv やモデルを足すもの、起こす秒や GPU のメモリが増えるものは、数字を見せて聞く
    - 聞くこと(Step 2 の結果から)
      - 文字を変えない組み合わせ A(6.23 秒)を入れるか。`budget-16000` は、17 枚では文字が変わらなかったが、バッチの中の行の組み合わせが変わるので、ほかの画像で変わることはありうる
      - `enc-fp16`(B、5.13 秒)を入れるか。17 枚のうち 1 枚で 1 文字変わる。入れるなら、`MODEL` の名前を変えるか
      - `tf32`(Step 1 の (2))は、`enc-fp16` を入れないときだけ意味がある(−4%、1 枚で同じ 1 文字が変わる)
      - `rep-fast` と `eos-cpu` は、YomiToku の `forward` のソースの数行(CC BY-NC-SA 4.0)を、置き換えの元として、このリポジトリのコードに書くことになる。それでよいか
    - どれも効きが小さい(ぶれの幅に入る)なら、入れずに閉じる
  - [ ] Step 4(titan): 入れる(決まったもの: 組み合わせ A)
    - Step 2 の手法を入れる所の見込み(始めるときにプランに書く): `eos-cpu`、`budget-16000`、`det-pre-gpu`、`cv8` は `localai/ocr.py` の `Reader`(道具の `TUNES` と同じやり方)。`OMP_NUM_THREADS` は `models/ocr/run.sh`。スレッドの数は、マシンで変えられる形にする(spark に移すときに選び直すので)
    - 入れる所の見込み: (1) と (2) は `localai/ocr.py` の `Reader`(モデルを作ったあと)。(1) の差し替えは、spark-ai-lab の `ocr_tune.py` の `parseq_rep_fast` と同じやり方(`forward` のソースの、決まった数行を置き換える)。YomiToku の版が変わって形が合わないときは、差し替えずに、ログに 1 行出して、元のまま動かす(止めない)。(3) は `models/ocr/run.sh`
    - テスト: 置き換えの元の数行が、入っている YomiToku の `forward` に 1 か所だけあること(GPU は要らない。YomiToku が入っていない環境では飛ばす)
    - 確かめ: 入れて起こし直したあと、`tools/ocr_compare.py` で、返る文字が前と同じか((2) を入れたなら、Step 1 で見た違いだけか)と、`modelSeconds` を見る。結果の文書に、前と後の秒を書く
    - 文字が変わる工夫を入れるなら、`MODEL` の名前(`/api/status` と返りに出る)を変えるかを、利用者に聞く
  - 済んだら: 親タスクを `DONE.md` に移し、プランを `docs/plans/archive/` に移す

- [~] 文字起こしのつなぎ(`/api/listen`)を、同時に複数持てるようにする(利用者、2026-12-01)
  - プラン: [docs/plans/live-multi.md](docs/plans/live-multi.md)
  - 決定(2026-12-01、利用者): 上限は `LOCAL_AI_LIVE_MAX`(既定 4)。`/api/status` の `live` は `connected`、`count`、`max`、`sessions`
  - [x] Step 1: 窓口でつなぎを集まりで持つ。上限、`/api/status`、テスト、文書
  - [~] Step 2: titan で入れて起こし直し、2 本を同時につないで確かめる。結果: [docs/plans/live-multi-results.md](docs/plans/live-multi-results.md)
    - 2026-12-01 17:21: 起こし直して、2 本(+ sx360 の 1 本)を同時につなぎ、どれも切られずに `segment` が返った
    - [ ] sx360 の pc-audio-log の文字起こしが続いているかを、sx360 の `app.log` で確かめる(17:23 の時点では、sx360 で音が鳴っておらず、`audioSeconds` が 0)
  - 決定(2026-12-01、利用者): 「local-ai-server は API サーバなので、複数の PC から使えないとおかしい」
  - 派生元: spark-ai-lab の「pc-audio-log を spark に入れる」(sx360 と spark の両方で pc-audio-log を動かす。spark-ai-lab の `docs/plans/pc-audio-log-spark.md`)
  - 作業するマシン: titan(サーバが常駐している所)
  - いまの様子: `server.py` の `App.start_live` は、新しいつなぎが来ると前のつなぎを閉じる(`self.live` が 1 つだけ)。sx360 と spark の pc-audio-log が同時につなぐと、互いに切り合う。worker(`models/live/`)は、つなぎごとに子のプロセスで起きる(`localai/listen.py`)ので、変えるのは窓口の側の見込み
  - すること: `self.live` を、つなぎの集まりにする。手で `off` にしたとき(`stop_live`)と、ゲームの見張りのとき(`game_keep_live`)は、全部のつなぎに今までと同じ扱いをする。`/api/status` の `live` の形が変わるなら、読んでいる所(画面など)も合わせる。数に上限を付けるかを決める(GPU のメモリは、つなぎ 1 本で +1,330 MiB 前後。titan で測った値)
  - 済んだと言えるのは: テスト(`tests/test_listen.py` など)が通る。titan で 2 本を同時につなぎ(例: spark-ai-lab の `apps/pc-audio-log/worker/run.sh` を 2 つ起こして、それぞれに音を流す)、両方に `segment` が返り、どちらも切られない。入れて起こし直したあと、sx360 の pc-audio-log の文字起こしが続いている(sx360 の `%LOCALAPPDATA%\spark-ai-lab\pc-audio-log\app.log`)
  - うまくいかないとき: サーバのログの「文字起こしのつなぎ: 始まり / 終わり」の行
  - 済んだら: spark-ai-lab の `TODO.md` の「Step 3(titan)」を `[x]` にして、結果を 1 行書き、push する

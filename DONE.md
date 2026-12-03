# DONE

- [x] 2026-12-03 文字起こしのつなぎ(`/api/listen`)を、同時に複数持てるようにする(利用者、2026-12-01) [plan](docs/plans/archive/live-multi.md) [結果](docs/plans/archive/live-multi-results.md)
  - 結果: 窓口がつなぎを集まりで持つ形にした。上限は `LOCAL_AI_LIVE_MAX`(既定 4)で、超えたつなぎは 503。`/api/status` の `live` は `connected`、`count`、`max`、`sessions`(2026-12-01、利用者の決定)
  - 決定(2026-12-01、利用者): 「local-ai-server は API サーバなので、複数の PC から使えないとおかしい」
  - 派生元: spark-ai-lab の「pc-audio-log を spark に入れる」(sx360 と spark の両方で pc-audio-log を動かす。spark-ai-lab の `docs/plans/pc-audio-log-spark.md`)
  - [x] Step 1: 窓口でつなぎを集まりで持つ。上限、`/api/status`、テスト、文書
  - [x] Step 2: titan で入れて起こし直し、2 本を同時につないで確かめる
    - 2026-12-01 17:21: 起こし直して、2 本(+ sx360 の 1 本)を同時につなぎ、どれも切られずに `segment` が返った。GPU のメモリは 2 本で +2,926 MiB(titan。1 本あたり約 1,460 MiB)
    - sx360 の pc-audio-log の文字起こしは、続いていた(2026-12-01 20:03〜20:06。sx360 と spark を同時に動かし、titan の `live` が `count: 2`、sx360 のつなぎの `audioSeconds` が 0.0 → 46.0)。sx360 の `app.log` は見ていない。これで済んだとして閉じた(2026-12-03、利用者)
  - 残したこと: `sessions` の `peer` は、中継が titan の中からつなぐので、どれも `127.0.0.1`。どの PC のつなぎかを分けたくなったら、中継から名前を渡す形を考える(TBD)

- [x] 2026-12-03 OCR(YomiToku)を速くする工夫を、titan で確かめて、効けば入れる(利用者、2026-12-02) [plan](docs/plans/archive/ocr-speedup.md) [結果](docs/plans/archive/ocr-speedup-results.md)
  - 結果: 文字を変えない組み合わせ A を入れた。titan で、試しの 17 枚の合計が 8.38 → 6.19 秒(−26%。窓口の `/api/ocr` ごしの `modelSeconds` は 8.34 → 6.23 秒)。返る文字は 17 枚とも同じ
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
    - 済んだと言えるのは: 表と、文字が違う所を、`docs/plans/archive/ocr-speedup-results.md` に書いた(titan で測った値と書く。torch と yomitoku の版、`nvidia-smi` の様子も)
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
    - 済んだと言えるのは: `docs/plans/archive/ocr-speedup-results.md` に、部品ごとの秒、候補ごとの「試した(秒、文字の違い、GPU のメモリ)/ 試さなかった(わけ)」を書いた
  - [x] Step 3: 結果を利用者に見せて、入れるものを決めてもらう
    - 決まったこと(利用者、2026-12-03):「Aでいきます」。入れるのは、文字を変えない組み合わせ A(`rep-fast`、`eos-cpu`、`budget-16000`、`det-pre-gpu`、`cv8`、`OMP_NUM_THREADS=4`)
    - `enc-fp16`(B)と `tf32` は入れない(A に入っていない)。文字は変わらないので、`MODEL` の名前はそのまま
    - YomiToku の `forward` のソースの数行(CC BY-NC-SA 4.0)を、置き換えの元としてコードに書くこと: 聞いて、利用者(2026-12-03)「進める」
    - (1) は、文字が全部同じで、速くなっていれば、入れる向き。(2) は、文字が変わる画像があれば、変わり方を見せて聞く。(3) は、速くなっていれば入れる向き(遅くなっていれば入れない)
    - Step 2 の手法は、文字が同じで速くなっていれば、入れる向き。文字が変わるもの、venv やモデルを足すもの、起こす秒や GPU のメモリが増えるものは、数字を見せて聞く
    - 聞くこと(Step 2 の結果から)
      - 文字を変えない組み合わせ A(6.23 秒)を入れるか。`budget-16000` は、17 枚では文字が変わらなかったが、バッチの中の行の組み合わせが変わるので、ほかの画像で変わることはありうる
      - `enc-fp16`(B、5.13 秒)を入れるか。17 枚のうち 1 枚で 1 文字変わる。入れるなら、`MODEL` の名前を変えるか
      - `tf32`(Step 1 の (2))は、`enc-fp16` を入れないときだけ意味がある(−4%、1 枚で同じ 1 文字が変わる)
      - `rep-fast` と `eos-cpu` は、YomiToku の `forward` のソースの数行(CC BY-NC-SA 4.0)を、置き換えの元として、このリポジトリのコードに書くことになる。それでよいか
    - どれも効きが小さい(ぶれの幅に入る)なら、入れずに閉じる
  - [x] Step 4(titan): 入れる(決まったもの: 組み合わせ A)
    - 入れた所: `localai/ocr.py` の `speed_up`(`Reader` が、モデルを作ったあとに呼ぶ。`forward`、`batch`、`det-pre`、`cv` の 4 つ)と、`models/ocr/run.sh`(`OMP_NUM_THREADS`)。スレッドの数は環境変数で変えられる(`LOCAL_AI_OCR_OMP_THREADS` 既定 4、`LOCAL_AI_OCR_CV_THREADS` 既定 8)
    - 確かめた版の YomiToku(0.16.3)にだけ入れる。版が違う、形が合わないときは、ログに 1 行出して、元のまま動かす
    - 確かめ(titan、ほかの頼みを断って): 入れる前と後を `tools/ocr_speedup_verify.sh` で測った。`Reader` を直に呼んで 8.38 → 6.19 秒、試しの窓口の `/api/ocr` ごしの `modelSeconds` で 8.34 → 6.23 秒。返った Markdown は、17 枚とも調査のときと同じ。読み込みの秒と GPU のメモリは変わらない
    - 常駐の窓口は、測りのあいだ約 3 分 `off`。戻したあと、OCR の worker は工夫の入った形で動いている
    - 試し: `tests/test_ocr.py` に 6 つ足した(`venv-ocr` の Python で動かすと、入っている YomiToku に置き換えの元が 1 か所ずつあることも見る)
    - 残っていること: 「文字が変わらない」は 17 枚で見ただけ。スレッドの数は titan で選んだもの(spark に移すときに選び直す)。YomiToku の版を上げたら、`TUNED_YOMITOKU` と `FORWARD_EDITS` を見直して測り直す

- [x] 2026-11-30 OCR でモデルを選べるようにする(2 つ目のモデルに GLM-OCR)(利用者、2026-11-30) [plan](docs/plans/archive/ocr-models.md) [結果](docs/plans/archive/ocr-models-results.md)
  - 利用者の案: 「local-ai-server での文字起こし時に AI モデルを指定できるようにして、今後のチェックにも使えるようにしておく」
  - 使い道: 呼ぶアプリの側で、YomiToku の読み違いを、作りの違うモデルで読み比べて確かめる
  - 決定(2026-11-30、利用者): 形はプランのとおり(`POST /api/ocr?model=<名前>`、既定は YomiToku のまま、2 つ目は GLM-OCR([`zai-org/GLM-OCR`](https://huggingface.co/zai-org/GLM-OCR))を別の worker で)
  - [x] Step 1(titan): GLM-OCR を縦書きのページと作った画像で試す
    - 作った縦書きのページは読めた(CER 0.009〜0.016)。本物の本のページは試さずに閉じる(2026-11-30、利用者)
  - [x] Step 2: 窓口で、`model` のクエリで OCR の worker を選べるようにする(2 つ目の載せ方、`/api/status`)。偽の worker の試し
    - 2 つ目は `keep` でも頼まれたときだけ起こし、使われなければ降ろす(プランの案のまま。利用側から試して問題なし)
  - [x] Step 3(titan): GLM-OCR の worker(`models/ocr-glm/`)、`setup.sh --with-glm-ocr`、`lock.txt`。`README.md` のモデルの表
    - 試しの窓口(3044)で測った: 1 枚 4.2 秒(中央値)、起こす 6〜7 秒、GPU 全体 +2.5 GB(読んでいるあいだ +4.2 GB)
  - [x] Step 4(titan): 常駐の窓口を新しくし、結果の文書と仕様書を書く
    - 利用者がアプリの側から試し、問題が無いことを確かめた(2026-11-30、利用者)

- [-] 2026-11-29 OpenAI と同じ形の口を足すか決める(`/v1/audio/transcriptions`、`/v1/audio/speech`)
  - 派生元: local-ai-server を作る の「あとで」
  - 着手するときに決める(TBD): 要るか
  - 決定(2026-11-29、利用者): 閉じる(作らない)

- [x] 2026-11-29 画像を読むモデルを足す(利用者、2026-11-28) [plan](docs/plans/archive/image-ocr.md)
  - 関連: spark-ai-lab の「画像から文字を起こすモデルを調査する」(プランは spark-ai-lab の `docs/plans/image-ocr.md`、結果は `docs/plans/image-ocr-results.md`)
  - 決定(2026-11-29、利用者): 入れるのは、画像から文字にするところだけ。精度が高く、速く、無料のもの。まとめや訳すはアプリの側なので入れない
  - 決定(2026-11-29、spark-ai-lab の調査の Step 4): モデルは [YomiToku](https://github.com/kotaro-kinoshita/yomitoku) 0.16.3(PyPI [`yomitoku`](https://pypi.org/project/yomitoku/)、重みは Hugging Face の [`KotaroKinoshita/yomitoku-*`](https://huggingface.co/KotaroKinoshita))。ゆがみ直しあり、ルビは無視。titan で 1 枚 0.5 秒、PyTorch の最大 1,750 MiB。ライセンスは CC BY-NC-SA 4.0(非商用。自分で使う分には無料)
    - 決定(2026-11-29、利用者): 非商用のライセンスで困らない(「商用にしないので大丈夫」)。入れるときに、`README.md` の「モデル」の表に、ライセンス(CC BY-NC-SA 4.0、非商用)と取ってくる場所を書く
    - 看板などの写真の中の文字は、作った側が対象外としている。入れたあと、spark-ai-lab の調査の Step 5 で、本物の写真を送って確かめる。読めなければ GLM-OCR([`zai-org/GLM-OCR`](https://huggingface.co/zai-org/GLM-OCR)、MIT、4.9 秒、2,440 MiB)に替えるか足す
  - 案(入れる形。着手するときにプランで決める):
    - 口: `POST /api/ocr`。本文に画像(PNG、JPEG)。返りは JSON(書き出した文字、Markdown、かかった秒)。ほかの口と同じ鍵。LAN の中から呼べる
    - worker: `models/ocr/`。STT や TTS と同じく子のプロセスで、1 行ずつの JSON でやり取りする。環境は別の `venv-ocr`(yomitoku は torch と onnxruntime と opencv を入れる。spark-ai-lab の試しでは、torch 2.11.0+cu128 と同じ環境で動いた)
    - 載せ方: `keep`、`idle`、`off` に従う。ゲームの見張りの `off` で降ろす。GPU のメモリは約 1.7 GB 増える
    - 試し: GPU の要らない偽の worker。titan では、spark-ai-lab の `experiments/image-ocr/` の 17 枚で、同じ文字が返ることを確かめる
  - 引き継ぎ(2026-11-29、spark-ai-lab の調査から。titan で確かめたこと):
    - YomiToku の呼び方(spark-ai-lab の `experiments/image-ocr/run_model.py` の `YomiToku`): `from yomitoku import DocumentAnalyzer`、`DocumentAnalyzer(configs={}, device="cuda", visualize=False, ignore_ruby=True, enable_dewarp=True)`。画像は BGR の numpy の配列で渡す(`analyzer(bgr)` が `(results, ocr, layout)` を返す)。Markdown は `yomitoku.export.export_markdown.convert_markdown(results, out_path, False, None, False, False, 200, "figures")`(図を書き出さない引数)で作れる。Markdown の中の記号は `\` で逃がしてある(`\[`、`\-`)
    - 部品の重み(5 つ。`KotaroKinoshita/yomitoku-text-detector-dbnet-v2_1`、`-text-recognizer-parseq-middle-dynw-v5`、`-layout-parser-rtdtrv2-v2`、`-table-structure-recognizer-rtdtrv2-open-beta`、`-dewarper-pagenet-v2`)は、初めて使うときに Hugging Face から `HF_HOME` に取ってくる。titan の local-ai-server の `HF_HOME` には、調査のときに取ったものがもうある
    - 読み込みは、重みがあるとき約 40 秒(ゆがみ直しの部品を含む)。初回は重みを取る分で数分
    - 入れた版(titan で動いた組み合わせ): yomitoku 0.16.3、torch 2.11.0+cu128。yomitoku は onnxruntime、opencv-python、timm なども入れる。torch と transformers は入れ替えなかった
    - 試しの画像と正解: titan の `~/.local/share/spark-ai-lab/image-ocr/set1/`(`images/`、`truth/`、`manifest.json`)。調査のときに出た文字: `~/.local/share/spark-ai-lab/image-ocr/out/yomitoku-dewarp/<名前>.txt`(口を通して同じ文字が返るかの比べ先)。採点は spark-ai-lab の `experiments/image-ocr/score.py`(textnorm で、CER と、読む順を気にしない F1)。調査のときの数字: 17 枚で CER 0.027、F1 0.995、1 枚 0.2〜1.6 秒、PyTorch の最大 1,750 MiB
    - 気を付けること: 傾いた縦書きの写真は、ゆがみ直しが無いと読めない(CER 0.961)。ゆがみ直しありだと、まっすぐなルビのページで少し悪くなる(CER 0.017 → 0.060)。画面の写しは、欄を読む順が見た目と違うことがある(端末のログを列ごとに読むなど)
    - 呼ぶ側の、写真を送って確かめる作業は、spark-ai-lab の「画像から文字を起こすモデルを調査する」の Step 5(この口ができてから、iPhone や sx360 から送る)
  - [x] Step 1: プランを作る(`docs/plans/image-ocr.md`。口の形、返す形、worker、環境、載せ方、試し)
  - [x] Step 2: `models/ocr/`(`run.sh`、`worker.py`、`lock.txt`)、`setup.sh` に `venv-ocr`、`POST /api/ocr`、偽の worker の試し(`tests/`)
  - [x] Step 3: titan で、試しのポートで、17 枚を口に通し、調査のときと同じ文字が返ることと、秒、GPU のメモリを確かめる [結果](docs/plans/archive/image-ocr-results.md)
    - 17 枚とも Markdown が調査のときと同じ。中央値 0.41 秒、最大 1.49 秒。GPU のメモリは、読んでいるあいだ +3.5 GB、5 秒来なければ返して +1.1 GB
  - [x] Step 4: 常駐に入れる。`README.md` の「モデル」の表(YomiToku、CC BY-NC-SA 4.0、取ってくる場所)と口の一覧、`docs/specs/local-ai-server.md` の運用を直す
    - 常駐の窓口を起こし直した(2026-11-29 17:35)。OCR も載り、GPU のメモリは +1.05 GB。LAN の名前で呼んで文字が返った
    - 残り: 写真(看板など)を送って確かめるのは、spark-ai-lab の調査の Step 5。HEIC と見開きを受けるかは、そこで決める(TBD)

- [x] 2026-11-29 流れてくる音を、その場で文字にする口を足す(利用者、2026-11-29) [plan](docs/plans/archive/live-transcribe.md)
  - 決定(2026-11-29、利用者): pc-audio-log の文字起こしを移すので、作る
  - 関連: spark-ai-lab の「pc-audio-log の文字起こしを、local-ai-server に移す」
  - 案: `GET /api/listen` を WebSocket に。つなぎ 1 つにつき live の worker(pc-audio-log の `live.py` の写し)を 1 つ起こす
  - [x] Step 0: ゲーム中に、流し続ける文字起こしも止めるか決める
    - 決定(2026-11-29、利用者): 続ける。STT と TTS は降ろす。手で `off` にしたときは止める
  - [x] Step 1: WebSocket の部品、`/api/listen`、`models/live/`、試し
  - [x] Step 2: titan で、今の `live.py` と同じ文字が返ることと、遅れを確かめる [結果](docs/plans/archive/live-transcribe-results.md)
    - 23 本で `segment` が全部同じ(205 個)。遅れの中央値 0.54 → 0.51 秒(増えていない)
  - [x] Step 3: 常駐に入れ、運用を書く
    - 常駐の窓口を起こし直した(2026-11-29 14:04)。titan で中継(spark-ai-lab の `run.sh`)から常駐の窓口に音を流し、`segment` と `end` が返った。運用は `docs/specs/local-ai-server.md` の「流れてくる音の文字起こし」
    - sx360 のアプリが新しい道でつながり、記録に文字が入ることを確かめた(2026-11-29 14:20。spark-ai-lab の Step 3-2、sx360 の Claude)

- [x] 2026-11-29 ゲームを起こしたら、自動で `off` にする(利用者、2026-11-29) [plan](docs/plans/archive/game-auto-off.md)
  - 派生元: local-ai-server を作る の「あとで」。いまは `POST /api/mode` で手で切り替える
  - 決定(2026-11-29、利用者): 作る
  - 見分け方: Steam の `RunningAppID`(と `steam.exe` が動いていること)と、名前を挙げたプロセス。終わってから 30 秒で戻す。手で変えたら手を優先する
  - [x] Step 1: 見張るもの(`localai/games.py`)と切り替えを書き、GPU の要らない試しを通す
    - `LOCAL_AI_GAME_*` で設定(既定は見張らない)。断る 503 の文と `/api/status` の `offReason`、`game` に、わけが出る
  - [x] Step 2: titan で確かめる [結果](docs/plans/archive/game-auto-off-results.md)
    - [x] ゲームの代わりのプログラム(`PING.EXE`)で試した(2026-11-29)。1.0 秒で `off`、GPU 6,489 MiB 空いた。終わってから戻り、18.7 秒で使えるようになった
    - [x] ゲームでない Steam のアプリを除くか決める: titan の Steam に入っているのは、ゲーム 4 本と共有の部品だけ。除く番号は要らない
    - [x] 本物の Steam のゲームで確かめた(2026-11-29、theHunter)。始まって `off`、閉じて 31 秒で `keep`、51 秒で使える。ゲーム中に `/api/warmup` のたびに出ていた「起こせなかった」のログを止めた
  - [x] Step 3: titan の `.env` に入れ、`docs/specs/local-ai-server.md` に運用を書く
    - [x] 運用を書いた(2026-11-29)。titan の `.env` に `LOCAL_AI_GAME_WATCH=1` を入れて、起こし直した
    - [x] Steam の外のゲームを足す: Minecraft 統合版(`Minecraft.Windows.exe`。製品版と Preview の両方がこの名前)を titan の `.env` に足した(2026-11-29、利用者)

- [x] 2026-11-28 `/api/warmup` に、起こしておく秒を渡せるようにする(2026-11-28) [plan](docs/plans/archive/warmup-seconds.md)
  - いまは 15 秒に決まっている。spark-ai-lab の pm-voice と voice-chat は、返事を待つあいだ 30 秒起こしておくので、移すときに要る
  - 関連: spark-ai-lab の「声のアプリの STT と TTS を、local-ai-server に移す」の Step 1、2
  - 本文に `{"seconds"}`(0 より大きく 120 まで。省くと 15)。titan で確かめた [結果](docs/plans/archive/warmup-seconds-results.md)

- [x] 2026-11-28 LAN から届くようにする: titan の Hyper-V のファイアウォール(WSL の分)に、3041 を LAN の中からだけ許すルールを足す
  - 派生元: local-ai-server を作る の Phase 2
  - `local-ai-server-3041-lan`(TCP 3041、RemoteAddresses は LAN の範囲だけ)。利用者に頼まれて、titan の管理者の PowerShell から Claude が足した。届くかは「Sx360 から LAN を通して呼んで確かめる」で見る

- [x] 2026-11-28 Sx360 から LAN を通して呼んで確かめる
  - 派生元: local-ai-server を作る の Phase 2
  - 鍵なしの `/health` は届き、鍵なし・まちがった鍵の `/api/status` は 401。`/api/speak`、`/api/speak-stream`、`/api/transcribe` も LAN を通して動いた [結果](docs/plans/archive/local-ai-server-results.md)

- [x] 2026-11-28 local-ai-server を作る(利用者、2026-11-28) [plan](docs/plans/archive/local-ai-server.md)
  - 決定(2026-11-28、利用者): 窓口は 1 つ、中で STT と TTS を別のプロセスで動かす。Wi-Fi(LAN)の中から呼ぶ。モデルはずっと載せる(ゲームにも GPU を使うので、あとで変えられるように)。公開のリポジトリで、設定は環境変数で決める
  - [x] Phase 1: 窓口を作り、titan で動かして測る [結果](docs/plans/archive/local-ai-server-results.md)
    - pm-voice の worker と、読み上げの音も文字も同じ。`keep` で GPU +6,424 MiB、`off` で全部空く(titan で測った値)
  - [x] Phase 2: titan で常駐させ、LAN から呼べるようにする
    - systemd で常駐。待ち受けは `127.0.0.1` とルータの DNS の名前。Hyper-V のファイアウォール(WSL の分)に LAN の範囲だけ許すルール。Sx360 から呼んで確かめた。運用は `docs/specs/local-ai-server.md`
    - アドレスはこのまま(2026-11-28、利用者。ルータで固定してある認識で、名前でも引ける)
  - Phase 3(spark-ai-lab のアプリを、ここを呼ぶ形に移す)は、spark-ai-lab の TODO で進める

- [x] 2026-11-29 読み上げを、作りながら細かく返す口を足す(2026-11-28) [plan](docs/plans/archive/speak-chunks.md)
  - TTS の worker にはもうある(`stream`。0.6 秒ほどの音ごとに返す)。窓口の `Worker` は 1 つの頼みに 1 つの返りしか扱えないので、複数の行を返す頼みを扱えるようにする
  - spark-ai-lab の pc-audio-log の通訳の読み上げが使う。無くても、最初の音が遅くなるだけで動く
  - 関連: spark-ai-lab の「声のアプリの STT と TTS を、local-ai-server に移す」の Step 3
  - `POST /api/speak-stream` の `"chunks": true`。titan で最初の音までが中央 1.46 → 0.44 秒(Sx360 から LAN を通して 1.45 → 0.64 秒)、途切れない。つなぎ目は聞いて問題なし(利用者) [結果](docs/plans/archive/speak-chunks-results.md)

- [x] 2026-11-29 文書を、実装とずれにくい形に見直す(利用者、2026-11-29) [plan](docs/plans/archive/docs-trim.md)
  - 頼み方・返りの形・設定の一覧は、コードの説明(`server.py`、`localai/voicehttp.py`、`localai/voice.py`、`localai/config.py` の頭)の 1 か所だけにした。`README.md` は口の一覧と道案内。決まりを `CLAUDE.md` に書いた
  - 見つかったずれ: `README.md` の設定の表が `config.py` の表の一部だけだった。`/api/transcribe` の `lang` は `auto|ja|en` と書いてあったが、2 文字の言語ならどれでも受ける

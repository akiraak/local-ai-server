# OCR(YomiToku)を速くする

結果: [ocr-speedup-results.md](ocr-speedup-results.md)

## 目的・背景

- 画像の文字起こし(`/api/ocr`、YomiToku)を、返る文字を変えずに(変わるなら、利用者が決めて)速くする。
- titan の今の値: 試しの 17 枚(spark-ai-lab の調査の `set1/`)の合計が 9.82 秒(2026-12-02、窓口の `/api/ocr` ごしの `modelSeconds` の合計)。
- 派生元: spark-ai-lab の「spark(RTX Spark N1X)で AI を速く動かす方法を見つける」(2026-12-02 に止めた)。そこで工夫が 3 つ見つかったが、spark で測っただけで、titan では測っていない。見つけた経緯と spark の数字は、spark-ai-lab の `docs/plans/spark-speedup-results.md` の「Phase 4(前半)」。
- 利用者(2026-12-02):「確かめる。local-ai-server の TODO に指示を書いて」「書かれている高速化以外の手法も調査や検証をします」。

## 対応方針

細かい手順は `TODO.md` のタスクに書いてある(写さない)。ここには、形と決まりだけを書く。

- Step 1(titan): spark で見つけた 3 つの工夫(`rep-fast`、`tf32`、`OMP_NUM_THREADS=1`)を、titan で測る。コードは変えない。
- Step 2(titan): 3 つのほかの手法を調べて、測る。
  - はじめに、1 枚の秒がどの部品にかかっているかを測り、縮める所を決める。
  - 候補ごとに、試すか、試さないか(わけ)を、結果の文書に書く。
- Step 3: 結果を利用者に見せて、入れるものを決めてもらう。
  - 決まったこと(利用者、2026-12-03):「Aでいきます」。入れるのは、文字を変えない組み合わせ A(中身は[結果の文書](ocr-speedup-results.md)の Step 2-3)。半精度(`enc-fp16`)と `tf32` は入れない。
- Step 4(titan): 決まったもの(組み合わせ A)を入れる。入れる所の細かい形は、始めるときに、ここに書く(TBD)。

測り方の決まり:

- 画像は、いつも同じ 17 枚(`set1/`)。1 枚ごとに、数えない 1 回のあと 5 回測り、中央値を取って、17 枚ぶんを足す。
- 窓口は通さず、`localai/ocr.py` の `Reader` を直に呼ぶ(常駐のサーバとは別に、YomiToku をもう 1 つ読む)。
- 工夫は、動かしているあいだだけ入れる(YomiToku のファイルも、このリポジトリのファイルも変えない)。
- どの工夫も、秒といっしょに、返る文字が「何もしないとき」と同じかを見る。違えば、違う所を書く。
- 測るあいだは、常駐の窓口にほかの頼みを断らせる(2026-12-02、利用者:「速度を図るときは他のリクエストは遮断しておこなって」)。[tools/quiet_run.py](../../tools/quiet_run.py) で包んで流す: 窓口を `off` にし(worker を全部降ろし、頼みを 503 で断り、文字起こしのつなぎも閉じる)、測り終えたら元の載せ方に戻す。つないでいたアプリ(pc-audio-log)は、そのあいだ文字起こしが止まり、戻したあとに自分でつなぎ直す。
- 前、`off` のあいだ、後の様子(載せ方、worker、つなぎの本数、GPU のメモリ)を、結果といっしょに残す。数字がぶれるなら、もう 1 度流して、ぶれの幅を書く。

道具と、作業中のファイル:

- 測る道具: spark-ai-lab の `experiments/spark-local-ai-bench/` の `bench_local.py`、`ocr_tune.py`、`ocr_tune_summary.py`(spark-ai-lab のファイルは変えない)。そこに無い工夫を測る道具は、このリポジトリの `tools/` に作る。
- Step 1 の工夫を続けて流す道具: [tools/ocr_tune_bench.sh](../../tools/ocr_tune_bench.sh)。
- Step 2 の道具: [tools/ocr_speedup_bench.py](../../tools/ocr_speedup_bench.py)(手法を入れて測る。部品ごとの秒も。手法の名前と中身は、頭の `TUNES`)、[tools/ocr_speedup_runs.sh](../../tools/ocr_speedup_runs.sh)(何本も続けて流す)、[tools/ocr_speedup_parts.py](../../tools/ocr_speedup_parts.py)(部品ごとの表)。
- 出た結果(リポジトリに入れない): `work/ocr-speedup/`。ファイルの一覧は、[結果の文書](ocr-speedup-results.md)に書く。

## 影響範囲

- Step 1 と Step 2: コードは変えない。足すのは、`tools/` の測る道具と、`docs/plans/` の文書。
- Step 4(入れるとき)の見込み: `localai/ocr.py` の `Reader`、`models/ocr/run.sh`、`tests/`。venv やモデルを足す手法を入れるなら、`setup.sh`、`models/ocr/lock.txt`、`README.md` の「モデル」の表。決まってから書き直す(TBD)。
- API の形は変えない。返る文字が変わる工夫を入れるなら、`MODEL` の名前を変えるかを利用者に聞く。
- 呼んでいるアプリ(spark-ai-lab の側): 口の頼み方と返りの形は変わらない。

## テスト方針

- Step 1 と Step 2: titan で測った数字を、[結果の文書](ocr-speedup-results.md)に残す(マシンの名前、torch と yomitoku の版、`nvidia-smi` の様子も)。
- Step 4: 入れるものが決まってから書く(TBD)。`rep-fast` を入れるなら、置き換えの元の数行が、入っている YomiToku の `forward` に 1 か所だけあることを、GPU の要らない試しで見る(YomiToku が入っていない環境では飛ばす)。入れたあと、`tools/ocr_compare.py` で、返る文字と `modelSeconds` を、前と比べる。

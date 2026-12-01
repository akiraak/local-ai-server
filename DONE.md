# DONE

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

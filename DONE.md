# DONE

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

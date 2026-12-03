# TODO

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

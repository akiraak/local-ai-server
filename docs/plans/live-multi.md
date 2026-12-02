# 文字起こしのつなぎ(`/api/listen`)を、同時に複数持てるようにする

## 目的・背景

- いまの窓口は、文字起こしのつなぎを 1 つしか持たない。新しいつなぎが来ると、前のつなぎを閉じる(`server.py` の `App.start_live`)。
- spark-ai-lab で、pc-audio-log を sx360 と spark の両方で動かすことにした(spark-ai-lab の「pc-audio-log を spark に入れる」)。いまのままでは、2 台が互いに切り合う。
- 決定(2026-12-01、利用者):「local-ai-server は API サーバなので、複数の PC から使えないとおかしい」。

## 対応方針

- worker(`models/live/`)は、つなぎごとに子のプロセスで起きる(`localai/listen.py` の `LiveSession`)ので、そのまま。変えるのは窓口の側(`server.py`)。
- `App.live` を、つなぎの集まりにする。
  - 新しいつなぎは、前のつなぎを閉じずに足す。終わったつなぎだけを抜く。
  - 手で `off` にしたとき(`stop_live`)は、全部を閉じる。ゲームの見張りが `off` にしたとき(`LOCAL_AI_GAME_KEEP_LIVE`)は、今までと同じく全部を続ける(`0` なら全部を閉じる)。
- 本数の上限: `LOCAL_AI_LIVE_MAX`(既定 4。2026-12-01、利用者)。超えたつなぎは、握手の前に 503 で断る。
  - わけ: GPU は 1 枚を、ほかのもの(ゲームなど)と分け合う。つなぎ 1 本で GPU のメモリ +1,330 MiB 前後(titan で測った値。[live-transcribe の結果](archive/live-transcribe-results.md))。4 本で 5.3 GB ほど。
  - 数えるのは、握手を済ませたつなぎ。数を確かめてから足すまでを、ロックの中で 1 度にする(同時に来ても上限を超えないように)。
- `/api/status` の `live` の形を変える(2026-12-01、利用者): `connected`(1 本でもつながっているか。今と同じ意味で残す)、`count`、`max`、`sessions`(1 本ずつの様子に、相手のアドレス `peer` を足す)。細かい形は `server.py` の頭に書く。
  - 読んでいる所: spark-ai-lab のコードには見つからなかった(2026-12-01 に grep)。リポジトリの中では `tests/test_listen.py` と `docs/specs/local-ai-server.md`。
- ログの「文字起こしのつなぎ: 始まり / 終わり」に、相手のアドレスと、いまの本数を足す(どの PC のつなぎか分かるように)。

## 影響範囲

- `server.py`(`App` のつなぎの持ち方、`/api/listen` の受け方、`status`、頭の説明)
- `localai/listen.py`(`status` に `peer`、頭の説明の「新しいつなぎが来た」を消す)
- `localai/config.py`(`live_max` と環境変数の表)
- `tests/test_listen.py`(「2 つ目が 1 つ目を閉じる」を「2 本とも続く」に変え、上限と、`off` で全部閉じるのを足す)
- `docs/specs/local-ai-server.md`(流れてくる音の文字起こしの節)
- 呼んでいるアプリ(spark-ai-lab の pc-audio-log の中継): 口の頼み方と返りは変わらない。変えなくてよい。

## テスト方針

- `tests/test_listen.py`(偽の worker。どのマシンでも動く):
  - 2 本を同時につなぎ、両方に `segment` が返り、どちらも閉じられない。`/api/status` の `live.count` が 2。
  - 上限(試しでは 2)を超えたつなぎは 503。1 本が終われば、また受ける。
  - 手で `off` にすると、2 本とも `error` を受けて閉じる。ゲームの見張りの `off` では、2 本とも続く。
- titan(サーバが常駐している所): 入れて起こし直し、本物の worker で 2 本を同時につなぐ(spark-ai-lab の `apps/pc-audio-log/worker/run.sh` を 2 つ起こす)。両方に `segment` が返り、どちらも切られないこと、GPU のメモリの増え方を測って、[結果](live-multi-results.md)に書く。sx360 の pc-audio-log の文字起こしが続いていることも確かめる。

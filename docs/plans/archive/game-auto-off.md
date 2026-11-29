# ゲームを起こしたら、自動でモデルを降ろす

**済み(2026-11-29)。** 結果は [game-auto-off-results.md](game-auto-off-results.md)。測った道具は [tools/game_off_check.py](../../../tools/game_off_check.py)。運用は [docs/specs/local-ai-server.md](../../specs/local-ai-server.md) の「ゲームを起こしたら、自動で降ろす」。

## 目的・背景

利用者の言葉(2026-11-29): 「ゲームを起こしたら自動で off にする仕組みを作って」。

local-ai-server は `keep` で、STT と TTS(約 6.4 GB)を GPU に載せたままにしている。titan ではゲームもする(GPU は 24 GB の 1 枚)。いまは、ゲームの前に手で `POST /api/mode` を `off` にし、終わったら `keep` に戻すしかない。忘れると、ゲームが使える GPU のメモリが約 6.4 GB 減ったままになる。

## 調べたこと(2026-11-29、titan)

- titan の WSL から、Windows の `tasklist.exe`(プロセスの一覧)が 0.17 秒で動く。systemd のユーザー サービスの中からも動く(local-ai-server は systemd で常駐している)。
- Steam は、いま動いているゲームの番号をレジストリに書いている(`HKCU\Software\Valve\Steam` の `RunningAppID`。動いていなければ 0)。`reg.exe` で WSL から読める。
- titan の Steam には、ゲームのほかに、ゲームでないもの(Animaze、SteamVR など)も入っている。これらも `RunningAppID` に出るはず(TBD。動かして確かめる)。
- Steam の外のゲーム(Microsoft Store の Minecraft など)は、`RunningAppID` に出ない。

## 対応方針

窓口(`server.py`)の中に、ゲームを見張るもの(`localai/games.py`)を足す。標準のライブラリだけで、Windows のコマンドを数秒ごとに呼ぶ。

### 見分け方

次のどちらかなら「ゲーム中」とする。

1. **Steam のゲーム:** `RunningAppID` が 0 でなく、`steam.exe` が動いている(Steam が落ちて番号が残ったままのときに、ずっと降ろしたままにならないように)。除く番号(ゲームでない Steam のアプリ)を設定で並べられる。名前は、Steam の `appmanifest_<番号>.acf` から読めれば、ログと様子に出す。
2. **名前を挙げたプロセス:** 設定で並べたプログラムの名前(`Minecraft.Windows.exe` など)のどれかが動いている。Steam の外のゲームのため。

どちらを見るか、何を並べるかは環境変数で決める(マシンごとの値なので `.env`。リポジトリには書かない)。既定は見張らない(Windows でないマシンでは動かないので)。

### 切り替え

- ゲームが始まった(見えた)とき: いまの載せ方を覚えて、`off` にする。わけ(「ゲーム中: 名前」)を、ログ、`/api/status`、断るときの 503 の文に出す。
- ゲームが終わった(見えなくなって、しばらくたった)とき: 覚えておいた載せ方に戻す。`keep` なら、worker を起こし直す(使えるまで約 13 秒)。
  - しばらく(既定 30 秒)待つのは、ゲームの起こし直しや、読み込みのあいだのプロセスの入れ替わりで、降ろす・載せるを繰り返さないため。
- 手で変えたときは、手を優先する:
  - ゲーム中に、利用者が `POST /api/mode` で `keep` にしたら、そのゲームが終わるまで、もう降ろさない。
  - ゲームが終わったとき、載せ方が `off` でなくなっていたら(手で変えた)、戻さない。
  - ゲームが始まったとき、もう `off`(手で降ろしてある)なら、何もしない(終わっても戻さない)。
- 窓口を起こし直したときは、`.env` の載せ方から始め、最初の見張りでゲーム中なら降ろす。

### 降ろさないもの

- spark-ai-lab の pc-audio-log の文字起こし(`live.py`、約 1.3 GB)は、local-ai-server の外で動いているので、降ろさない。

## 進め方

- Step 1: 見張るもの(`localai/games.py`)と、窓口の切り替え、設定、様子、503 の文を書く。偽の見分け方で、GPU の要らない試しを書く。
- Step 2: titan で確かめる
  - 試しのポートで、名前を挙げたプロセス(害のないもの。メモ帳など)を起こして閉じ、`off` になって戻ることと、かかる秒を見る。
  - 本物の Steam のゲームを起こして閉じ、`off` になり、`keep` に戻ることを確かめる(利用者にゲームを起こしてもらう)。GPU のメモリを数字で残す。
  - ゲームでない Steam のアプリ(Animaze、SteamVR)が `RunningAppID` に出るかを見て、除く番号を決める(利用者)。
- Step 3: 常駐の設定(titan の `.env`)に入れ、`docs/specs/local-ai-server.md` に運用(止め方、除き方)を書く。

## 影響範囲

- `server.py`(見張りを起こす、わけを出す)、`localai/games.py`(新しく)、`localai/config.py`(設定の表)、`tests/`。
- titan の `.env`(見張りを入れる、並べるゲームの名前)。
- 呼ぶアプリ(spark-ai-lab の pm-voice、voice-chat、pc-audio-log の読み上げ): ゲーム中は 503 が返る(いまも手で `off` にすれば同じ)。断る文に「ゲーム中」が入る。
- titan の CPU: 数秒ごとに `tasklist.exe` と `reg.exe` を呼ぶ(1 回 0.2 秒ほど)。

## テスト方針

- GPU の要らない試し(`tests/`): 見分け方を偽物に替え、始まる → `off`、終わってすぐ → まだ `off`、しばらくたつ → 戻る、手で変えたときに手を優先する、を確かめる。`tasklist.exe` の CSV と `reg.exe` の出力を読むところは、出力の写しで確かめる。
- titan: 上の Step 2。

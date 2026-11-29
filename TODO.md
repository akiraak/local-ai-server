# TODO

- [ ] 画像を読むモデルを足す(利用者、2026-11-28。入れるかもしれない)
  - 関連: spark-ai-lab の「画像から文字を起こすモデルを調査する」
  - 着手するときに決める(TBD): どのモデルか、API の形
- [ ] 流れてくる音を、その場で文字にする口を足す
  - spark-ai-lab の pc-audio-log が SSH で使っている形(`live.py`)。HTTP の 1 回の頼みには合わないので、WebSocket などを考える
  - 着手するときに決める(TBD): 要るか(pc-audio-log を移すか)、形
- [ ] OpenAI と同じ形の口を足すか決める(`/v1/audio/transcriptions`、`/v1/audio/speech`)
  - 派生元: local-ai-server を作る の「あとで」
  - 着手するときに決める(TBD): 要るか
- [~] ゲームを起こしたら、自動で `off` にする(利用者、2026-11-29) [plan](docs/plans/game-auto-off.md)
  - 派生元: local-ai-server を作る の「あとで」。いまは `POST /api/mode` で手で切り替える
  - 決定(2026-11-29、利用者): 作る
  - 見分け方: Steam の `RunningAppID`(と `steam.exe` が動いていること)と、名前を挙げたプロセス。終わってから 30 秒で戻す。手で変えたら手を優先する
  - [x] Step 1: 見張るもの(`localai/games.py`)と切り替えを書き、GPU の要らない試しを通す
    - `LOCAL_AI_GAME_*` で設定(既定は見張らない)。断る 503 の文と `/api/status` の `offReason`、`game` に、わけが出る
  - [ ] Step 2: titan で確かめる(メモ帳で試し、本物の Steam のゲームで確かめる。ゲームでない Steam のアプリを除くか決める)
  - [ ] Step 3: titan の `.env` に入れ、`docs/specs/local-ai-server.md` に運用を書く

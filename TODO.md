# TODO

- [ ] 画像を読むモデルを足す(利用者、2026-11-28。入れるかもしれない)
  - 関連: spark-ai-lab の「画像から文字を起こすモデルを調査する」
  - 着手するときに決める(TBD): どのモデルか、API の形
- [~] 流れてくる音を、その場で文字にする口を足す(利用者、2026-11-29) [plan](docs/plans/live-transcribe.md)
  - 決定(2026-11-29、利用者): pc-audio-log の文字起こしを移すので、作る
  - 関連: spark-ai-lab の「pc-audio-log の文字起こしを、local-ai-server に移す」
  - 案: `GET /api/listen` を WebSocket に。つなぎ 1 つにつき live の worker(pc-audio-log の `live.py` の写し)を 1 つ起こす
  - [x] Step 0: ゲーム中に、流し続ける文字起こしも止めるか決める
    - 決定(2026-11-29、利用者): 続ける。STT と TTS は降ろす。手で `off` にしたときは止める
  - [x] Step 1: WebSocket の部品、`/api/listen`、`models/live/`、試し
  - [x] Step 2: titan で、今の `live.py` と同じ文字が返ることと、遅れを確かめる [結果](docs/plans/live-transcribe-results.md)
    - 23 本で `segment` が全部同じ(205 個)。遅れの中央値 0.54 → 0.51 秒(増えていない)
  - [~] Step 3: 常駐に入れ、運用を書く
    - 常駐の窓口を起こし直した(2026-11-29 14:04)。titan で中継(spark-ai-lab の `run.sh`)から常駐の窓口に音を流し、`segment` と `end` が返った。運用は `docs/specs/local-ai-server.md` の「流れてくる音の文字起こし」
    - 残り: sx360 のアプリが新しい道でつながり、文字が今までどおり出ること(spark-ai-lab の Step 3。利用者)
- [ ] OpenAI と同じ形の口を足すか決める(`/v1/audio/transcriptions`、`/v1/audio/speech`)
  - 派生元: local-ai-server を作る の「あとで」
  - 着手するときに決める(TBD): 要るか

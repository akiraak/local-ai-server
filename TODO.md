# TODO

- [ ] 読み上げを、作りながら細かく返す口を足す(2026-11-28)
  - TTS の worker にはもうある(`stream`。0.6 秒ほどの音ごとに返す)。窓口の `Worker` は 1 つの頼みに 1 つの返りしか扱えないので、複数の行を返す頼みを扱えるようにする
  - spark-ai-lab の pc-audio-log の通訳の読み上げが使う。無くても、最初の音が遅くなるだけで動く
  - 関連: spark-ai-lab の「声のアプリの STT と TTS を、local-ai-server に移す」の Step 3
- [ ] 画像を読むモデルを足す(利用者、2026-11-28。入れるかもしれない)
  - 関連: spark-ai-lab の「画像から文字を起こすモデルを調査する」
  - 着手するときに決める(TBD): どのモデルか、API の形
- [ ] 流れてくる音を、その場で文字にする口を足す
  - spark-ai-lab の pc-audio-log が SSH で使っている形(`live.py`)。HTTP の 1 回の頼みには合わないので、WebSocket などを考える
  - 着手するときに決める(TBD): 要るか(pc-audio-log を移すか)、形
- [ ] OpenAI と同じ形の口を足すか決める(`/v1/audio/transcriptions`、`/v1/audio/speech`)
  - 派生元: local-ai-server を作る の「あとで」
  - 着手するときに決める(TBD): 要るか
- [ ] ゲームを起こしたら、自動で `off` にするか決める
  - 派生元: local-ai-server を作る の「あとで」。いまは `POST /api/mode` で手で切り替える
  - 着手するときに決める(TBD): 要るか、何で気づくか

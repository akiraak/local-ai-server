# TODO

- [~] local-ai-server を作る(利用者、2026-11-28) [plan](docs/plans/local-ai-server.md)
  - 決定(2026-11-28、利用者): 窓口は 1 つ、中で STT と TTS を別のプロセスで動かす。Wi-Fi(LAN)の中から呼ぶ。モデルはずっと載せる(ゲームにも GPU を使うので、あとで変えられるように)。公開のリポジトリで、設定は環境変数で決める
  - [~] Phase 1: 窓口を作り、titan で動かして測る
    - [x] 部品を写し、窓口、設定、モデルの載せ方、待ち受けの試し直しを書く(GPU の要らない試し 46 件が通る)
    - [ ] titan で setup.sh を動かし、試しのポート(3044)で起こして、pm-voice の worker と同じ結果になることを確かめる
    - [ ] titan で速さと GPU のメモリを測り、`docs/plans/local-ai-server-results.md` に残す
  - [ ] Phase 2: titan で常駐させ、LAN から呼べるようにする
    - [ ] systemd で常駐させる
    - [ ] LAN から届くようにする(titan の Windows のファイアウォールを変えるなら、先に利用者に聞く)
    - [ ] titan の LAN のアドレスを固定するか決める(ルータの設定。利用者)
    - [ ] Sx360 から LAN を通して呼んで確かめる
    - [ ] `docs/specs/local-ai-server.md` を書く
- [ ] 画像を読むモデルを足す(利用者、2026-11-28。入れるかもしれない)
  - 関連: spark-ai-lab の「画像から文字を起こすモデルを調査する」
  - 着手するときに決める(TBD): どのモデルか、API の形
- [ ] 流れてくる音を、その場で文字にする口を足す
  - spark-ai-lab の pc-audio-log が SSH で使っている形(`live.py`)。HTTP の 1 回の頼みには合わないので、WebSocket などを考える
  - 着手するときに決める(TBD): 要るか(pc-audio-log を移すか)、形

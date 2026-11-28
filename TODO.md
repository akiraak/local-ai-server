# TODO

- [~] local-ai-server を作る(利用者、2026-11-28) [plan](docs/plans/local-ai-server.md)
  - 決定(2026-11-28、利用者): 窓口は 1 つ、中で STT と TTS を別のプロセスで動かす。Wi-Fi(LAN)の中から呼ぶ。モデルはずっと載せる(ゲームにも GPU を使うので、あとで変えられるように)。公開のリポジトリで、設定は環境変数で決める
  - [x] Phase 1: 窓口を作り、titan で動かして測る [結果](docs/plans/local-ai-server-results.md)
    - pm-voice の worker と、読み上げの音も文字も同じ。`keep` で GPU +6,424 MiB、`off` で全部空く(titan で測った値)
  - [~] Phase 2: titan で常駐させ、LAN から呼べるようにする
    - [x] systemd で常駐させる(2026-11-28。`127.0.0.1` と LAN のアドレスで待ち受け)
    - [ ] LAN から届くようにする: titan の Hyper-V のファイアウォール(WSL の分)に、3041 を LAN の中からだけ許すルールを足す(利用者が管理者の PowerShell で)
    - [ ] titan の LAN のアドレスを固定するか決める(ルータの設定。利用者)
    - [ ] Sx360 から LAN を通して呼んで確かめる
    - [ ] `docs/specs/local-ai-server.md` を書く
- [ ] 画像を読むモデルを足す(利用者、2026-11-28。入れるかもしれない)
  - 関連: spark-ai-lab の「画像から文字を起こすモデルを調査する」
  - 着手するときに決める(TBD): どのモデルか、API の形
- [ ] 流れてくる音を、その場で文字にする口を足す
  - spark-ai-lab の pc-audio-log が SSH で使っている形(`live.py`)。HTTP の 1 回の頼みには合わないので、WebSocket などを考える
  - 着手するときに決める(TBD): 要るか(pc-audio-log を移すか)、形

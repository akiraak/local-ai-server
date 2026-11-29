# local-ai-server を作る

**完了(2026-11-28)。** 運用は [docs/specs/local-ai-server.md](../../specs/local-ai-server.md)。結果は [local-ai-server-results.md](local-ai-server-results.md)。

## 目的・背景

利用者の言葉(2026-11-28): 「STT、TTS を 1 つもしくは個別でサーバにして titan で起動し、API から呼び出せるような形にしたい」。

spark-ai-lab では、声を扱うアプリ(pm-voice、voice-chat、pc-audio-log)が、それぞれ自分で STT と TTS の worker を起こしていた。

- 同じモデルが、アプリの数だけ GPU に載る(STT と TTS の 1 組で約 6.9GB。2 組で最大 16,248 / 24,564 MiB。titan で測った値)。
- TTS は使えるまでに 10〜16 秒かかり、アプリごとに冷えた状態から始まる。
- Python の環境(約 7.8GB)も、アプリの数だけある。

titan で常駐する 1 つのサーバにまとめ、どのアプリも HTTP で呼ぶ形にする。

## 決めたこと(2026-11-28、利用者)

| 項目 | 決めたこと |
|---|---|
| 形 | 窓口は 1 つ(1 つのポート)。中で STT と TTS を別の子のプロセスで動かす(spark-ai-lab で検討した案 C。案 A「1 つのプロセスに両方」と案 B「別々のサーバ」は採らない) |
| アプリが頼ること | よい。spark-ai-lab のアプリは、このサーバに頼る |
| 呼ぶ範囲 | 家の Wi-Fi(LAN)の中から |
| モデルの載せ方 | ずっと載せる。ゲームにも GPU を使うので、あとで変えられるようにしておく |
| 名前 | ローカルの AI モデルのサーバとわかる名前。画像を読むモデルも入れるかもしれない → `local-ai-server` |
| 置き場所 | 別の GitHub のリポジトリ(公開)。設定は環境変数などで決める |
| 管理画面 | project-manager の `projects.yaml` に載せる |

## 対応方針

- spark-ai-lab の `libs/pcaudio/` から、STT、TTS、worker の起こし方、HTTP の口を写す(写したあとは、別々に直す)。
- 設定は環境変数と `.env`(`localai/config.py`)。マシンごとの値をリポジトリに書かない。
- 待ち受けは `LOCAL_AI_HOSTS` に並べたアドレス。titan では `127.0.0.1` と LAN のアドレスの両方にする(titan の上のアプリは `127.0.0.1` を呼ぶ。LAN のアドレスが変わっても、titan の上のアプリは止まらない)。
- モデルの載せ方は `keep` / `idle` / `off` の 3 つ。動いているあいだに `POST /api/mode` で変えられる。ゲームのときは `off` にして GPU を空ける。
- 声の分け方の数字(`timing`)を、`/api/speak-stream` の頼みで渡せるようにした。アプリが自分の分け方(pm-voice と voice-chat は既定と違う数字)を使えるように。

## 進め方

- Phase 1: 窓口を作り、titan で動かして測る
  - [x] 部品を写し、窓口(`server.py`)、設定、モデルの載せ方、待ち受けの試し直しを書く。GPU の要らない試しが通る(2026-11-28、Sx360)
  - [x] titan で `setup.sh` を動かし、試しのポート(3044)で起こす。pm-voice の worker と、読み上げの音(WAV のバイト)も、文字にした結果も、3 つの文とも同じだった(2026-11-28)
  - [x] titan で測る。`keep` で載せたまま +6,424 MiB、`off` で全部空く。読み上げの最初の音まで 0.44 秒、文字にする 0.14〜0.26 秒([結果](local-ai-server-results.md))
- Phase 2: titan で常駐させ、LAN から呼べるようにする
  - [x] systemd で常駐させる(`systemd/install.sh`)。`127.0.0.1` と LAN のアドレスで待ち受けている(2026-11-28)
  - [x] LAN から届くようにする(2026-11-28。ルール `local-ai-server-3041-lan` を足した)。titan の WSL は mirrored で、WSL の中では LAN のアドレスで待ち受けているが、Windows の Hyper-V のファイアウォール(WSL の分)が入ってくるつなぎを断る(既定が Block。2026-11-28 に確かめた)。3041 への入りを LAN の中からだけ許すルールを、titan の管理者の PowerShell で足した
  - [x] titan の LAN のアドレスが変わらないようにするか: このままにする(2026-11-28、利用者)。利用者の認識ではルータで固定してある(titan は DHCP で取っている。予約かはルータを見ないとわからない)。待ち受けも呼ぶ側もルータの DNS の名前で書くので、変わっても起こし直せば追う
  - [x] Sx360 から LAN を通して呼んで確かめる(2026-11-28。鍵なしは 401、読み上げと文字にするのも動いた)
  - [x] [`docs/specs/local-ai-server.md`](../specs/local-ai-server.md) に、運用の手順と障害のメモを書く(2026-11-28)
- Phase 3: spark-ai-lab のアプリを、ここを呼ぶ形に移す(spark-ai-lab の TODO で進める)
- あとで(TBD)
  - 画像を読むモデルを足す(`models/vision/` など)。モデルは spark-ai-lab の「画像から文字を起こすモデルを調査する」で選ぶ
  - 流れてくる音を、その場で文字にする口(pc-audio-log が使っている形。WebSocket か)
  - OpenAI と同じ形の口(`/v1/audio/transcriptions`、`/v1/audio/speech`)
  - ゲームを起こしたら自動で `off` にするか(いまは手で切り替える)

## 影響範囲

- このリポジトリ。titan の `~/local-ai-server`(クローン)、`~/.local/share/local-ai-server/`(環境、重み、手本の声、鍵)、ユーザーの systemd。
- titan の GPU のメモリ: `keep` で約 6.9GB を載せたままにする(spark-ai-lab のアプリが移り終えるまでは、アプリの worker と重なる)。
- titan の Windows のファイアウォール(Phase 2。変える前に聞く)。

## テスト方針

- GPU の要らない試し(`tests/`): 偽の worker で、API、鍵、モデルの載せ方の切り替え、落ちた worker の起こし直し、待ち受けの試し直しを確かめる。
- titan: 本物のモデルで、spark-ai-lab の pm-voice の worker と同じ結果になること、速さと GPU のメモリを数字で残す。
- LAN: Sx360 から呼んで、届くことと、鍵が無いと断られることを確かめる。

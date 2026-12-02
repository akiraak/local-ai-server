# local-ai-server の運用

全体像と API は [README.md](../../README.md)。作ったときの記録は [plans/archive/local-ai-server.md](../plans/archive/local-ai-server.md) と [結果](../plans/archive/local-ai-server-results.md)。

## どこで動いているか

| 項目 | 中身 |
|---|---|
| マシン | titan(Windows の WSL2、ネットワークは mirrored、RTX 3090 Ti 24GB) |
| クローン | `~/local-ai-server`(systemd のユニットが `%h/local-ai-server` を指すので、この場所に置く) |
| データ | `~/.local/share/local-ai-server/`: 鍵(`token`)、`venv-stt`、`venv-tts`、`venv-ocr`、`venv-ocr-glm`(入れたときだけ)、重み(`hf/`)、手本の声(`voice/`) |
| 設定 | `~/local-ai-server/.env`(リポジトリに入れない)。`LOCAL_AI_HOSTS` は `127.0.0.1` と、titan の LAN の名前(ルータの DNS が答える名前。2026-11-28 から。名前は `.env` にだけ書く) |
| 常駐 | ユーザーの systemd の `local-ai-server.service`(`systemd/install.sh` で入れる) |
| ポート | 3041 |

### 再起動のあとに上がるまで

1. Windows が起きると、タスク スケジューラのタスク `wsl-autostart` が、ログインしなくても WSL を起こす(titan にあるもの。このリポジトリの外)。
2. WSL の systemd が起き(`/etc/wsl.conf` の `[boot] systemd=true`)、linger が有効なので、ログインしなくてもユーザーの systemd が動く。
3. `local-ai-server.service` が起き、`mode` が `keep` なら STT、TTS、OCR の worker を起こす。
4. LAN の名前がまだ引けない、または LAN のアドレスがまだ無ければ、窓口は 30 秒ごとに待ち受けを試し直す(`127.0.0.1` は先に使える)。

2026-11-29 に titan を再起動し、ログインせずに、この流れで上がって LAN から使えることを確かめた([結果](../plans/archive/local-ai-server-results.md))。

## よく使う手順

titan の WSL の中で動かす。

```bash
# 様子
systemctl --user status local-ai-server
journalctl --user -u local-ai-server -f            # worker の出力も、ここに [stt] [tts] を付けて出る
TOKEN=$(cat ~/.local/share/local-ai-server/token)
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:3041/api/status

# 止める / 起こす / 起こし直す
systemctl --user stop local-ai-server
systemctl --user start local-ai-server
systemctl --user restart local-ai-server
```

### ゲームなどで GPU を空ける

```bash
curl -s -H "Authorization: Bearer $TOKEN" -d '{"mode": "off"}'  http://127.0.0.1:3041/api/mode   # 全部降ろす
curl -s -H "Authorization: Bearer $TOKEN" -d '{"mode": "keep"}' http://127.0.0.1:3041/api/mode   # 戻す(worker がそろうまで少しかかる)
```

`off` のあいだ、STT、TTS、OCR の頼みは 503 で断る。起こし直すと `.env` の `LOCAL_AI_MODE` に戻る。空く GPU のメモリは、titan で測った値が [結果](../plans/archive/local-ai-server-results.md) にある。

### ゲームを起こしたら、自動で降ろす(2026-11-29 から)

titan では、窓口がゲームを見張っている(`.env` の `LOCAL_AI_GAME_WATCH=1`)。Steam のゲームが動いているか、`LOCAL_AI_GAME_PROCESSES` に挙げたプログラムが動いていると、自動で `off` にし、見えなくなってから 30 秒で、もとの載せ方に戻す。見分け方と切り替えの決まりは `localai/games.py` の頭、設定は `localai/config.py` の表、測った数字は [結果](../plans/archive/game-auto-off-results.md)。

- いまゲーム中とみなしているか: `/api/status` の `game`(`playing`、`autoOff`)と `offReason`。ログには「ゲームが始まった」「ゲームが終わった」が出る。
- ゲーム中でも声を使いたいとき: 手で `{"mode": "keep"}` にする。そのゲームが終わるまで、もう降ろさない。
- ゲームが終わっても戻らないとき: ゲーム中に手で載せ方を変えていた(手を優先する)。手で `keep` にする。
- ゲームでない Steam のアプリで降りてしまうとき: その番号(`/api/status` の `game.playing` に出る)を `LOCAL_AI_GAME_IGNORE_STEAM_APPS` に足して、起こし直す。
- Steam の外のゲーム: プログラムの名前(タスク マネージャーの「詳細」の名前)を `LOCAL_AI_GAME_PROCESSES` に足して、起こし直す。
- 見張りを止める: `.env` の `LOCAL_AI_GAME_WATCH` を消すか `0` にして、起こし直す。
- 流れてくる音の文字起こし(`/api/listen`)は、ゲーム中も止めない(`LOCAL_AI_GAME_KEEP_LIVE`。下の「流れてくる音の文字起こし」)。

### 流れてくる音の文字起こし(2026-11-29 から)

spark-ai-lab の pc-audio-log(sx360 のアプリ)が、SSH で titan の `~/spark-ai-lab/apps/pc-audio-log/worker/run.sh` を起こす。`run.sh` は中継(`live_relay.py`)で、音をこの窓口の `/api/listen`(WebSocket)に流す。窓口は、つなぎ 1 つにつき live の worker(`models/live/`)を 1 つ起こす。決まりは `localai/listen.py` と `server.py` の頭、titan で確かめた結果は [結果](../plans/archive/live-transcribe-results.md)。

- いくつもの PC から同時につなげる(2026-12-01 から。sx360 と spark の pc-audio-log)。上限は `LOCAL_AI_LIVE_MAX` 本(既定 4)。GPU は 1 枚をゲームなどと分け合うので、つなぎ 1 本で約 1.3 GB 使うのに合わせて上限を置いた。上限を超えたつなぎは 503 で断る(アプリは、間を空けてつなぎ直す)。
- いまつながっているか: `/api/status` の `live`(`count` と、1 本ずつの `sessions`。どこからか(`peer`)、`ready`、`audioSeconds`)。ログには「文字起こしのつなぎ: 始まり(アドレス、N 本目)」「終わり(アドレス、音 N 秒、残り N 本)」が出る。
- ゲームの見張りが `off` にしても、文字起こしは続ける(STT、TTS、OCR だけ降ろす)。手で `off` にしたときは、つないでいるものを全部閉じ、新しいつなぎを断る。アプリは、つながらないあいだの音を捨てるので、手で `off` にしているあいだは、PC の音の記録も止まる。
- 窓口を起こし直すと、つないでいたものは切れる。アプリは、間を空けて、ひとりでにつなぎ直す。
- 窓口のコードを新しくするときは、先にこちらを起こし直してから、spark-ai-lab を `git pull` する(spark-ai-lab の中継が、新しい口を前提にすることがあるため)。

### OCR の 2 つ目のモデル(GLM-OCR。2026-11-30 から)

`POST /api/ocr?model=glm-ocr` で、YomiToku の代わりに GLM-OCR で読む。作りの違うモデルで読み比べて、YomiToku の読み違いを確かめるためのもの。決まりは `server.py` と `localai/ocr_glm.py` の頭、測った数字は [結果](../plans/archive/ocr-models-results.md)。

- 入れる: `./setup.sh --with-glm-ocr`(環境 `venv-ocr-glm` と重み)。一度入れれば、あとの `./setup.sh` は付けなくても入れ直す。入れたかは `/api/status` の `ocrModels`。
- 外す: `venv-ocr-glm` を消す(`/api/ocr?model=glm-ocr` は 503 になる)。
- 載せ方: `keep` のときも、頼まれたときに起こし(6〜7 秒)、`LOCAL_AI_IDLE_SECONDS` 秒使われなければ降ろす。載せているあいだ GPU のメモリを約 2.5 GB(読んでいるあいだ約 4.2 GB)使う。`off` で降ろす。
- 読むのは YomiToku より遅い(1 枚 1〜12 秒)。同じ行を止まらずに出し続けたら、打ち切って `truncated` を返す。

### コードを新しくする

```bash
cd ~/local-ai-server && git pull
./setup.sh                                  # models/*/lock.txt か voices.json が変わったときだけ
systemd/install.sh                          # systemd/ が変わったときは入れ直す。そうでなければ restart だけでよい
systemctl --user restart local-ai-server
```

### 鍵を変える

`~/.local/share/local-ai-server/token` を消して起こし直すと、新しい鍵を作る(パーミッション 600)。呼んでいるアプリの鍵も変える。

## LAN から呼べるようにする(Windows の側)

titan の WSL は mirrored なので、WSL の中で LAN のアドレスに待ち受ければ、Windows と同じアドレスで届く。ただし、WSL に入ってくるつなぎは、Windows の Hyper-V のファイアウォール(WSL の分)が見る。既定は `DefaultInboundAction: Block` で、3041 を許すルールを足さないと LAN からは届かない(2026-11-28 に確かめた)。

ルールは、titan の**管理者の** PowerShell で足す。`RemoteAddresses` は家の LAN の範囲(例: `192.168.1.0/24`)にして、LAN の外(Tailscale など)からは許さない。

```powershell
# 足す
New-NetFirewallHyperVRule -Name "local-ai-server-3041-lan" -DisplayName "local-ai-server (TCP 3041, LAN only)" `
  -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' `
  -Protocol TCP -LocalPorts 3041 -RemoteAddresses <LAN の範囲> -Action Allow

# 見る(管理者でなくてよい)
Get-NetFirewallHyperVRule -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' | Format-Table Name,Action,Protocol,LocalPorts,RemoteAddresses
Get-NetFirewallHyperVVMSetting -PolicyStore ActiveStore -Name '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}'

# 外す
Remove-NetFirewallHyperVRule -Name "local-ai-server-3041-lan"
```

`{40E0AC32-...}` は WSL の VMCreatorId(Microsoft の文書にある決まった値)。

LAN から SSH(22)で WSL に入れるのは、Windows の普通のファイアウォールにある 22 を許すルールが、WSL にも効いているから(WSL の分の設定が `AllowHostPolicyMerge: True`。2026-11-28)。上のルールは WSL の分だけに足すので、Windows の側のほかのプログラムには効かない。

`ping` は、届くかを見るのに使えない。WSL の分のルールは ICMP の echo を許していないので、titan の LAN のアドレスに `ping` しても返らない(2026-11-28)。届くかは `curl` で見る。

### LAN の中のほかのマシンから確かめる

```bash
curl -s -m 5 http://<titan の LAN の名前>:3041/health                       # {"ok": true}
curl -s -m 5 -o /dev/null -w '%{http_code}\n' http://<titan の LAN の名前>:3041/api/status   # 鍵が無いので 401
```

## 障害のメモ

| 起きたこと | わけ | 直し方 |
|---|---|---|
| titan の中からは LAN のアドレスで届くが、ほかのマシンからは時間切れ | Hyper-V のファイアウォール(WSL の分)が断っている | 上の「LAN から呼べるようにする」のルールを足す |
| SSH で titan に入れるのに、3041 だけ届かない | SSH の名前が Tailscale のアドレスを指していて LAN を通っていない、または Windows の側に 22 を許すルールがあるだけ(上の節) | `echo $SSH_CONNECTION` で、どのアドレスを通ったかを見る。3041 には上のルールを足す |
| ログに `待ち受けられない: <LAN の名前>:3041` が続く | 名前が引けない(ルータの DNS に届かない)、または引いたアドレスがこのマシンに無い(起きた直後でネットワークがまだ無い) | 起きた直後なら待つ。`getent hosts <LAN の名前>` で引けるかを見る |
| titan の LAN のアドレスが変わったあと、LAN から届かない | 名前は起きたときに 1 度だけ引くので、窓口は前のアドレスのまま | 起こし直す(`.env` は直さなくてよい) |
| STT、TTS、OCR が 503 | `mode` が `off`、または worker を起こしている途中・起こせなかった | `/api/status` の `mode` と `workers` を見る。起こせないときはログの `[stt]` `[tts]` `[ocr]` `[ocr-glm]` を見る(GPU のメモリが足りないなど) |
| `/api/ocr?model=glm-ocr` だけ 503(「入っていない」) | `venv-ocr-glm` が無い | `./setup.sh --with-glm-ocr` |
| pc-audio-log の文字が出ず、つなぎ直しを繰り返す | 窓口が止まっている、手で `off` にしている、または鍵が違う | `systemctl --user status local-ai-server` と `/api/status` の `mode` を見る。中継のわけは、アプリの画面(標準エラーの最後の行)に出る |
| ゲームをしていないのに 503(「ゲーム中: …」) | ゲームの見張りが、ゲームでないもの(Steam のアプリなど)をゲームとみなしている | `/api/status` の `game.playing` を見て、除く(上の「ゲームを起こしたら、自動で降ろす」)。すぐ使うなら手で `keep` にする |

## アドレスについて

titan の LAN のアドレスは、ルータの DHCP で取る(利用者の認識では、ルータで固定してある。2026-11-28)。待ち受けも呼ぶ側もルータの DNS の名前で書くので、アドレスが変わっても窓口を起こし直せば追う。ファイアウォールのルールは LAN の範囲で書くので、範囲が変わらないかぎり直さなくてよい。

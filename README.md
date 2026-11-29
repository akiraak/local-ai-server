# local-ai-server

家の GPU のマシンで、ローカルの AI モデルを動かし、HTTP の API で出すサーバ。家の Wi-Fi(LAN)の中のアプリから呼ぶ。

いま出しているのは、声を文字にする(STT)と、文字を読み上げる(TTS)。画像を読むモデルも、あとで足すかもしれない。

titan で常駐させている。運用の手順は [docs/specs/local-ai-server.md](docs/specs/local-ai-server.md)、作ったときの記録は [docs/plans/archive/local-ai-server.md](docs/plans/archive/local-ai-server.md)。

## モデル

| 種類 | モデル | ライセンス | 取ってくる場所 |
|---|---|---|---|
| STT | Whisper large-v3-turbo(faster-whisper、CTranslate2 に変えたもの) | MIT | Hugging Face `mobiuslabsgmbh/faster-whisper-large-v3-turbo` |
| STT の声の区切り | Silero VAD v6 | MIT | faster-whisper に入っているもの |
| TTS | Qwen3-TTS-12Hz-1.7B-Base(手本の声をまねる) | Apache-2.0 | Hugging Face `Qwen/Qwen3-TTS-12Hz-1.7B-Base` |
| TTS の作る輪 | faster-qwen3-tts(同じ重みのまま、CUDA Graphs で速くしたもの) | MIT | PyPI |

モデルの重み、手本の声の音、鍵は、リポジトリに入れない(置き場所は下の「設定」)。

## 形

```
アプリ ── HTTP(LAN か 127.0.0.1)──→ server.py(窓口。標準のライブラリだけ)
                                       ├─ 子のプロセス: models/stt/run.sh → worker.py(GPU、venv-stt)
                                       └─ 子のプロセス: models/tts/run.sh → worker.py(GPU、venv-tts)
```

- 窓口と worker は、標準入出力で 1 行ずつの JSON をやり取りする。worker はポートを開けない。音も文字も残さない。
- STT と TTS は、別のプロセスと別の Python の環境で動く(faster-whisper と torch の組み合わせがぶつからないように)。
- worker が落ちても、窓口は残り、起こし直す。
- 1 つの worker は、1 度に 1 件ずつ処理する。STT と TTS は同時に動ける。

| ディレクトリ | 中身 |
|---|---|
| `server.py` | 窓口。API、モデルの載せ方、待ち受け |
| `localai/` | 部品。窓口の側(`config.py`、`worker.py`、`voice.py`、`voicehttp.py`、`speechparts.py`)と、worker の側(`stt.py`、`asr.py`、`vad.py`、`tts.py`、`textnorm.py`) |
| `models/stt/`、`models/tts/` | worker の入口(`run.sh`、`worker.py`)と、入れる版(`lock.txt`)。TTS は声の一覧(`voices.json`)も |
| `systemd/` | 常駐させる設定 |
| `tests/` | GPU の要らない試し |
| `tools/` | 動いている窓口を呼んで測る道具(標準のライブラリだけ。相手と鍵は環境変数 `HOST`、`TOKEN`) |
| `work/` | 作業中のファイル(作った音など)。リポジトリには入れない(`.gitignore`)。`docs/plans/` の文書からリンクする |

## 使い方

```bash
cp .env.example .env               # マシンに合わせて直す
./setup.sh <手本の音のあるフォルダ>   # 初回だけ。Python の環境(約 8GB)、モデルの重み、手本の声
python3 server.py                  # 前で動かして試す
systemd/install.sh                 # 常駐させる(ユーザーの systemd)
python3 -m pytest -q tests/        # 試し(GPU は要らない。numpy が要る試しもある)
```

## 設定

どれも環境変数で決める。リポジトリの直下の `.env` があれば、窓口が起きるときに読む(すでにある環境変数が先)。全部の項目は [`localai/config.py`](localai/config.py) の頭の表。

| 環境変数 | 既定 | 中身 |
|---|---|---|
| `LOCAL_AI_HOSTS` | `127.0.0.1` | 待ち受けるアドレス。`,` で区切って並べる。LAN から呼ぶなら、このマシンの LAN のアドレスか、それに引ける名前(ルータの DNS の名前など)を足す。名前は起きたときに 1 度だけ引く。待ち受けられないアドレス(名前が引けないときも)(起きた直後で、まだネットワークが無いなど)は、30 秒ごとに試し直す |
| `LOCAL_AI_PORT` | `3041` | ポート |
| `LOCAL_AI_DATA_DIR` | `~/.local/share/local-ai-server` | 鍵(`token`)、Python の環境、手本の声(`voice/`) |
| `HF_HOME` | `<DATA_DIR>/hf` | モデルの重み |
| `LOCAL_AI_MODE` | `keep` | モデルの載せ方(下の表) |
| `LOCAL_AI_TOKEN` | (無し) | 鍵。無ければ `<DATA_DIR>/token`(無ければ作る。パーミッション 600) |

## モデルの載せ方(`mode`)

| mode | 動き |
|---|---|
| `keep` | 起きたときに worker を起こし、ずっと載せておく。落ちたら起こし直す(起こせなければ、間隔を延ばしながら試し直す) |
| `idle` | 頼まれたときに起こし、`LOCAL_AI_IDLE_SECONDS` 秒使われなければ降ろす |
| `off` | worker を終わらせて GPU のメモリを空け、頼みを断る(503)。ほかで GPU を使うとき(ゲームなど)に |

動いているあいだに `POST /api/mode` で変えられる。起こし直すと `LOCAL_AI_MODE` に戻る。

```bash
curl -s -H "Authorization: Bearer $TOKEN" -d '{"mode": "off"}' http://127.0.0.1:3041/api/mode
```

## API

`/health` のほかは、どれも `Authorization: Bearer <鍵>` が要る。

| 口 | 中身 |
|---|---|
| `GET /health` | `{"ok": true}`。鍵は要らない |
| `GET /api/status` | mode、待ち受けているアドレス、worker の様子 |
| `POST /api/mode` | `{"mode": "keep" \| "idle" \| "off"}` |
| `GET /api/voices` | 読み上げの声の一覧と、既定の声 |
| `POST /api/warmup` | `{"seconds"?}`(省くと 15、0 より大きく 120 まで)。worker を先に起こし、`seconds` 秒 GPU を省電力に落とさない(待たずに返る)。もう長く起こしてあれば縮めない。録り始めたときに呼ぶと、最初の頼みが速い |
| `POST /api/transcribe?lang=auto\|ja\|en` | 本文が録った音(WAV、m4a など。25MB まで)。`{"text", "lang", "audioSeconds", "modelSeconds", "segments"}` |
| `POST /api/speak` | `{"text", "lang"?, "voice"?, "trim_head"?}`(300 字まで)。`audio/wav`(24 kHz)。同じ頼みの音は 300 秒取っておく |
| `POST /api/speak-stream` | `{"text", "lang"?, "voice"?, "timing"?, "chunks"?}`。文字をまるごと受け取り、文で分けて、できた順に 1 行ずつの JSON(`application/x-ndjson`)で流す。はじめに `start` の行(区切りの並び)、続けて区切りごとに `audio` の行(`wav` は base64)。`timing` は分け方の数字(`localai/speechparts.py` の `Timing`)。`"chunks": true` なら、区切りの音を作りながら 0.6 秒ほどの音ごとに `audio` の行で流し(行に `chunk`。`last` はいつも偽)、終わりに `end` の行(`chunks`、`audio_seconds`、`first_seconds`)。最初の音が早い |
| `GET /api/voice` | worker の様子(`/api/status` の `workers`) |

```bash
TOKEN=$(cat ~/.local/share/local-ai-server/token)
curl -s -H "Authorization: Bearer $TOKEN" --data-binary @voice.m4a "http://127.0.0.1:3041/api/transcribe?lang=ja"
curl -s -H "Authorization: Bearer $TOKEN" -d '{"text": "こんにちは。"}' http://127.0.0.1:3041/api/speak -o hello.wav
```

## 守り

- 鍵が無いと、`/health` のほかは使えない。
- LAN の中は、HTTP のまま(暗号にしない)。鍵は LAN の中では見られうる。インターネットには出さない。
- 待ち受けは、`LOCAL_AI_HOSTS` に書いたアドレスだけ(`0.0.0.0` は書かない)。

## 由来

STT と TTS の部品は、作り手の別のリポジトリ(spark-ai-lab、非公開)の `libs/pcaudio/` から、2026-11-28 に写した。コードの説明の中の `spark-ai-lab/docs/plans/...` は、そのリポジトリの記録を指す。

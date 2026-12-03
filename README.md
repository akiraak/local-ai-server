# local-ai-server

家の GPU のマシンで、ローカルの AI モデルを動かし、HTTP の API で出すサーバ。家の Wi-Fi(LAN)の中のアプリから呼ぶ。

いま出しているのは、声を文字にする(STT)、文字を読み上げる(TTS)、画像から文字を起こす(OCR)。

titan で常駐させている。運用の手順は [docs/specs/local-ai-server.md](docs/specs/local-ai-server.md)、作ったときの記録は [docs/plans/archive/local-ai-server.md](docs/plans/archive/local-ai-server.md)。

## モデル

| 種類 | モデル | ライセンス | 取ってくる場所 |
|---|---|---|---|
| STT | Whisper large-v3-turbo([faster-whisper](https://github.com/SYSTRAN/faster-whisper)、CTranslate2 に変えたもの) | MIT | Hugging Face [`mobiuslabsgmbh/faster-whisper-large-v3-turbo`](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo) |
| STT の声の区切り | [Silero VAD](https://github.com/snakers4/silero-vad) v6 | MIT | faster-whisper に入っているもの |
| TTS | [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)-12Hz-1.7B-Base(手本の声をまねる) | Apache-2.0 | Hugging Face [`Qwen/Qwen3-TTS-12Hz-1.7B-Base`](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) |
| TTS の作る輪 | [faster-qwen3-tts](https://github.com/andimarafioti/faster-qwen3-tts)(同じ重みのまま、CUDA Graphs で速くしたもの) | MIT | PyPI [`faster-qwen3-tts`](https://pypi.org/project/faster-qwen3-tts/) |
| OCR | [YomiToku](https://github.com/kotaro-kinoshita/yomitoku) 0.16.3(文字を見つける、読む、レイアウト、表、ゆがみ直しの 5 つの部品。量子化なし) | CC BY-NC-SA 4.0(非商用。商用にしないので使う。2026-11-29、利用者) | PyPI [`yomitoku`](https://pypi.org/project/yomitoku/)、重みは Hugging Face [`KotaroKinoshita/yomitoku-*`](https://huggingface.co/KotaroKinoshita) |
| OCR(2 つ目。`?model=glm-ocr`) | GLM-OCR 0.9B(transformers、bf16。量子化なし。配置を見分ける部品は使わない) | MIT | Hugging Face [`zai-org/GLM-OCR`](https://huggingface.co/zai-org/GLM-OCR)(`./setup.sh --with-glm-ocr` で入れたときだけ) |

モデルの重み、手本の声の音、鍵は、リポジトリに入れない(置き場所は下の「設定」)。

## 形

```
アプリ ── HTTP(LAN か 127.0.0.1)──→ server.py(窓口。標準のライブラリだけ)
                                       ├─ 子のプロセス: models/stt/run.sh → worker.py(GPU、venv-stt)
                                       ├─ 子のプロセス: models/tts/run.sh → worker.py(GPU、venv-tts)
                                       ├─ 子のプロセス: models/live/run.sh → worker.py(GPU、venv-stt。/api/listen のつなぎのあいだだけ)
                                       ├─ 子のプロセス: models/ocr/run.sh → worker.py(GPU、venv-ocr。YomiToku)
                                       └─ 子のプロセス: models/ocr-glm/run.sh → worker.py(GPU、venv-ocr-glm。GLM-OCR。頼まれたときだけ)
```

- 窓口と worker は、標準入出力で 1 行ずつの JSON をやり取りする。worker はポートを開けない。音も文字も残さない。
- STT、TTS、OCR は、別のプロセスと別の Python の環境で動く(faster-whisper、torch、yomitoku の組み合わせがぶつからないように)。
- worker が落ちても、窓口は残り、起こし直す。
- 1 つの worker は、1 度に 1 件ずつ処理する。STT、TTS、OCR は同時に動ける。
- OCR は、モデルごとに worker と Python の環境を分ける。`POST /api/ocr?model=<名前>` で選び、付けなければ YomiToku。2 つ目の GLM-OCR は、作りの違うモデルで読み比べて、YomiToku の読み違いを確かめるためのもの(2026-11-30、利用者)。たまにしか使わないので、`keep` のときも頼まれたときに起こし、使われなければ降ろす。入れるかは選べる(`./setup.sh --with-glm-ocr`。入れていなければ 503)。
- YomiToku の worker は、STT と TTS と同じく `mode` に従う。声の口(`/api/warmup`、GPU を起こしておく計算)は、OCR の worker を起こさない。頼みが 5 秒来なければ、PyTorch が取っておいた GPU のメモリを返す(GPU を分け合うので。使う量は [結果](docs/plans/archive/image-ocr-results.md))。
- YomiToku の worker には、返る文字を変えずに速くする工夫を入れてある(中身は `localai/ocr.py` の頭、選んだ経緯と数字は [結果](docs/plans/archive/ocr-speedup-results.md))。YomiToku の版を上げると工夫は入らなくなるので、上げたら見直す。
- 流れてくる音の文字起こし(`/api/listen`)は、WebSocket のつなぎ 1 つにつき、live の worker を 1 つ起こす。録った音を文字にする worker(`/api/transcribe`)とは分けてある(押して話す頼みと、流し続ける文字起こしが、互いを待たないように)。live の worker は、STT と同じ部品の版なので、`venv-stt` を使う(自分の `lock.txt` は持たない)。
- ゲームの見張りが `off` にしても、流れてくる音の文字起こしは続ける(止めると、つないでいるアプリが音を捨てるので。2026-11-29、利用者)。手で `off` にしたときは止める。

| ディレクトリ | 中身 |
|---|---|
| `server.py` | 窓口 |
| `localai/` | 部品(窓口の側と worker の側。どちらの側かは、それぞれの頭の説明) |
| `models/<種類>/` | worker の入口(`run.sh`、`worker.py`)と、入れる版(`lock.txt`) |
| `systemd/` | 常駐させる設定 |
| `tests/` | GPU の要らない試し |
| `tools/` | 動いている窓口を呼んで測る道具 |
| `work/` | 作業中のファイル(作った音など)。リポジトリには入れない。`docs/plans/` の文書からリンクする |

## 使い方

```bash
cp .env.example .env               # マシンに合わせて直す
./setup.sh <手本の音のあるフォルダ>   # 初回だけ。Python の環境(約 15GB)、モデルの重み、手本の声
python3 server.py                  # 前で動かして試す
systemd/install.sh                 # 常駐させる(ユーザーの systemd)
python3 -m pytest -q tests/        # 試し(GPU は要らない。numpy が要る試しもある)
```

## 設定

どれも環境変数で決める。リポジトリの直下の `.env` があれば、窓口が起きるときに読む(すでにある環境変数が先)。項目と既定は [`localai/config.py`](localai/config.py) の頭の表。鍵、Python の環境、重み、手本の声は、`LOCAL_AI_DATA_DIR` の下に置く(リポジトリの外)。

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

`/health` のほかは、どれも `Authorization: Bearer <鍵>` が要る。頼み方と返りの形は、コードの説明に書いてある(ここには写さない)。

- 窓口全体の口: [`server.py`](server.py) の頭
- 声の口: [`localai/voicehttp.py`](localai/voicehttp.py) の頭。読み上げを流す行の形は [`localai/voice.py`](localai/voice.py) の `speak_stream`

| 口 | 何をするか |
|---|---|
| `GET /health` | 動いているか(鍵は要らない) |
| `GET /api/status` | mode、待ち受けているアドレス、worker の様子、OCR のモデル、文字起こしのつなぎ |
| `POST /api/mode` | モデルの載せ方を変える |
| `GET /api/voices` | 読み上げの声の一覧 |
| `POST /api/ocr` | 画像(PNG、JPEG)から文字を起こす(飾りの無い文字と Markdown)。`?model=` で読むモデルを選ぶ |
| `GET /api/voice` | worker の様子 |
| `POST /api/warmup` | worker を先に起こし、しばらく GPU を省電力に落とさない |
| `POST /api/transcribe` | 録った音を文字にする |
| `POST /api/speak` | 文字を読み上げた音(WAV)を返す |
| `POST /api/speak-stream` | 長い文字を分けて、できた順に音を流す(`chunks` で、区切りの中も作りながら細かく) |
| `GET /api/listen` | WebSocket。流れてくる音を、その場で文字にする(送るもの、返るものは [`localai/listen.py`](localai/listen.py) の頭) |

```bash
TOKEN=$(cat ~/.local/share/local-ai-server/token)
curl -s -H "Authorization: Bearer $TOKEN" --data-binary @voice.m4a "http://127.0.0.1:3041/api/transcribe?lang=ja"
curl -s -H "Authorization: Bearer $TOKEN" -d '{"text": "こんにちは。"}' http://127.0.0.1:3041/api/speak -o hello.wav
curl -s -H "Authorization: Bearer $TOKEN" --data-binary @page.png http://127.0.0.1:3041/api/ocr
curl -s -H "Authorization: Bearer $TOKEN" --data-binary @page.png "http://127.0.0.1:3041/api/ocr?model=glm-ocr"
```

## 守り

- 鍵が無いと、`/health` のほかは使えない。
- LAN の中は、HTTP のまま(暗号にしない)。鍵は LAN の中では見られうる。インターネットには出さない。
- 待ち受けは、`LOCAL_AI_HOSTS` に書いたアドレスだけ(`0.0.0.0` は書かない)。

## 由来

STT と TTS の部品は、作り手の別のリポジトリ(spark-ai-lab、非公開)の `libs/pcaudio/` から、2026-11-28 に写した。OCR のモデルの選び方と呼び方は、同じリポジトリの「画像から文字を起こすモデルを調査する」(2026-11-29)から。コードの説明の中の `spark-ai-lab/docs/plans/...` は、そのリポジトリの記録を指す。

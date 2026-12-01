# OCR でモデルを選べるようにする(2 つ目のモデルに GLM-OCR)

## 目的・背景

- いまの `POST /api/ocr` は、YomiToku だけで読む。
- 呼ぶアプリの側で、YomiToku の読み違い(小さい字の読み違い、列の読み落とし)を確かめたいことが出てきた。作りの違うモデルで同じ画像を読み、食い違った所だけを人が見る、という使い方をする(2026-11-30、利用者)。
- 利用者の案(2026-11-30):「local-ai-server での文字起こし時に AI モデルを指定できるようにして、今後のチェックにも使えるようにしておく」。
- 読み比べのほかにも、YomiToku が苦手なもの(看板などの写真。作った側が対象外としている)を、別のモデルで読む使い方ができる。

## 対応方針

### 口

- `POST /api/ocr?model=<名前>` で、読むモデルを選べるようにする。`model` を付けなければ、いまと同じ YomiToku。いまのアプリは変えずに済む。
- 名前(案): `yomitoku`(既定)、`glm-ocr`。
- 知らない名前は 400(選べる名前を、わけに入れる)。入れていないモデル(環境が無い)は 503(わけ: 入っていない)。
- 返りの形は、いまと同じ(`text`、`markdown`、`width`、`height`、`modelSeconds`)に、使ったモデルの名前(`model`)を足す。足すだけなので、いまのアプリは困らない。
- `GET /api/status` に、OCR のモデルの一覧と、それぞれの worker の様子を出す。
- 口は増えない(クエリが増えるだけ)。`server.py` の頭の説明と `README.md` を直す。

### worker

- モデルごとに、別の worker と別の Python の環境にする(作りの決まりのとおり)。`models/ocr-glm/`(`run.sh`、`worker.py`、`lock.txt`)、環境は `<DATA_DIR>/venv-ocr-glm`。
- やり取りの行の形は、`models/ocr/` と同じ(`ready`、`text`、`error`)。窓口の側は、モデルの名前で worker を選ぶだけにする。
- GLM-OCR([`zai-org/GLM-OCR`](https://huggingface.co/zai-org/GLM-OCR)、0.9B、MIT): transformers で bf16 のまま動かす。頼み方は、作った側の決まった言葉(`Text Recognition:`)。作った側がすすめる配置を見分ける部品(PP-DocLayout-V3)は、まず使わない(ページを丸ごと 1 枚で読む)。
- そろえる: GLM-OCR の書き出しは Markdown ふうなので、`markdown` にはそのまま、`text` には飾りを取ったものを入れる(YomiToku の `text` と同じく、段落を空の行で区切る)。
- 止まらないとき: 出す長さに上限を付ける(既定 4,096 トークン)。同じ行が続けて何度も出たら打ち切る。打ち切ったことは返りに出す(`truncated`)。小さい VLM 系の OCR は、同じ行を止まらずに出し続けることがある、と記事にある。
- 待つ秒: YomiToku より遅い(作った画像の試しで 1 枚 4.9 秒、字の多いページはもっと)ので、モデルごとに待つ秒の上限を持つ。

### 載せ方

- 2 つ目のモデルは、`keep` のときでも `idle` と同じにする(頼まれたときに起こし、`LOCAL_AI_IDLE_SECONDS` 秒使われなければ降ろす)。読み比べはたまにしか使わないので、普段は GPU のメモリを使わないように。YomiToku は、いまのまま `mode` に従う。
- `off`(手で降ろす、ゲームの見張り)では、2 つ目も降ろして断る。
- GPU のメモリ: GLM-OCR は、作った画像の試しで PyTorch の最大 2,440 MiB(titan)。いまの titan は、ほかの worker を載せたままで 24,564 MiB のうち 13,000 MiB ほどを使っているので、載る。

### 入れるか選べる形

- `setup.sh` で、2 つ目のモデルの環境を作るかを選べるようにする(作らなければ、`model=glm-ocr` は 503)。重みは、初めて起こしたときに Hugging Face から取ってくる(2GB ほど)。

### 決めること(利用者)

1. 2 つ目のモデルは、`keep` のときも、使わなければ降ろしてよいか。案: 降ろす(上のわけ)。
2. 縦書きを GLM-OCR が読めなかったら、どうするか。GLM-OCR は、モデルのページに縦書きのことが書いていない(日本語は書いてある)。案: Step 1 で縦書きのページを試し、読めなければ、2 つ目は Qwen3-VL-8B-Instruct([`Qwen/Qwen3-VL-8B-Instruct`](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct)、Apache-2.0。作った画像の試しで 1 枚 11.9 秒、nf4 で PyTorch の最大 6,660 MiB)にするか、両方入れるかを決める。

## 影響範囲

- 変えるもの: `server.py`(OCR の worker をモデルの名前で選ぶ、`model` のクエリ、`/api/status`)、`localai/config.py`(要れば、モデルごとの設定)、`models/ocr-glm/`(足す)、`setup.sh`、`tests/`、`README.md`(口の説明、モデルの表、形の図)、`docs/specs/local-ai-server.md`(運用: 2 つ目のモデルの入れ方、降ろし方)。
- いまの `POST /api/ocr` の頼み方と返りは変わらない(`model` を足すだけ)。呼んでいるアプリへの影響は無い見込み(返りに `model` が増える)。

## テスト方針

- `tests/`(GPU の要らない偽の worker): `model` を付けないと YomiToku の worker に行く、`model=glm-ocr` で別の worker に行く、知らない名前は 400、環境の無いモデルは 503、返りに `model` が入る、`keep` のときも 2 つ目は使わなければ降ろす、`off` で 2 つ目も断る。
- titan(GPU): GLM-OCR の worker で、次を測って結果の文書に書く。1 枚の秒、GPU のメモリ(PyTorch の最大と、GPU 全体の増え方)、起こすのにかかる秒、降ろしたあとにメモリが戻るか。
- 読めるかの試し(Step 1): 作った画像(横書きと縦書き、ふりがなのあるページ)と、縦書きの本のページの画像。本のページは、利用者の持っている本のものなので、画像も文字もリポジトリと結果の文書に入れない(数字と、読み違いの種類だけ書く)。

## Step

- Step 1(titan): GLM-OCR を、試しのスクリプトで縦書きのページと作った画像に当て、読めるか、秒、GPU のメモリを見る。利用者が「決めること」を決める
- Step 2: 窓口で、`model` のクエリで OCR の worker を選べるようにする(2 つ目の載せ方、`/api/status`)。偽の worker の試し
- Step 3(titan): GLM-OCR の worker(`models/ocr-glm/`)、`setup.sh`、`lock.txt`。`README.md` のモデルの表
- Step 4(titan): 常駐のサーバで測って、結果の文書と仕様書を書く

## 結果

[ocr-models-results.md](ocr-models-results.md)。

- Step 1(2026-11-30): 作った縦書きのページは、GLM-OCR で読めた(CER 0.009〜0.016)。本物の本のページは試さずに閉じる(利用者)。
- Step 2(2026-11-30): 窓口でモデルを選べるようにした。決めること 1 は案のまま(2 つ目は `keep` でも使わなければ降ろす)で作り、利用側から試して問題が無かった(利用者)。
- Step 3(2026-11-30): GLM-OCR の worker を作り、試しの窓口(3044)で測った。1 枚 4.2 秒(中央値)、GPU 全体 +2.5 GB(読んでいるあいだ +4.2 GB)。
- Step 4(2026-11-30): 常駐の窓口を新しくし、利用者がアプリの側から試して問題が無いことを確かめた。

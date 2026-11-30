# 画像を読むモデルを足す(画像から文字にする口)

## 目的・背景

画像(画面の写し、書類、本のページ、写真)から文字を起こす口を、LAN の中のアプリに出す。まとめる、訳すはアプリの側でするので、ここでは文字にするところだけ(2026-11-29、利用者)。

モデルは、spark-ai-lab の「画像から文字を起こすモデルを調査する」で選んだ YomiToku 0.16.3(ゆがみ直しあり、ルビは無視)。titan で 17 枚が CER 0.027、F1 0.995、1 枚 0.2〜1.6 秒、PyTorch の最大 1,750 MiB。ライセンスは CC BY-NC-SA 4.0(非商用)。商用にしないので困らない(2026-11-29、利用者)。調査からの引き継ぎは `TODO.md` の「画像を読むモデルを足す」の下。

## 対応方針

### 口

- `POST /api/ocr`。本文は画像のファイルの中身そのもの(PNG、JPEG。Pillow で開けるもの)。`/api/transcribe` と同じく、`multipart` にしない。
- 鍵はほかの口と同じ。`off` のあいだは 503。
- 返りは JSON。`text`(飾りの無い文字)、`markdown`(YomiToku の Markdown。見出し、表)、画像の大きさ、かかった秒。形はコードの説明(`server.py` の頭)にだけ書く。
- `text` は、Markdown と同じ読む順で、段落の文字(段落の中の改行は残す)と、表(行ごと、欄はタブで区切る)を、空の行で区切って並べたもの。Markdown の逃がし(`\[`)は入らない。
- 本文の上限は 20 MB(iPhone の写真は数 MB)。画素の上限は 4,000 万(大きすぎる画像で、メモリを使い切らないように)。
- 写真の向き(EXIF の Orientation)は、読む前に直す(iPhone の写真は、画素を横のまま、向きを EXIF に書く)。
- HEIC は、いまは受けない(Pillow だけでは開けない。400 で、そう返す)。要るかは、spark-ai-lab の Step 5 で、iPhone から送るときに決める(TBD)。
- 1 枚を何ページかに分ける読み方(見開き。YomiToku の `analyze_pages`)は、いまは使わない(TBD)。

### worker

- `models/ocr/`(`run.sh`、`worker.py`、`lock.txt`)。中身は `localai/ocr.py`(STT の `localai/stt.py` と同じ分け方)。窓口とは 1 行ずつの JSON。画像は base64 で渡す。
- Python の環境は `venv-ocr`。版は spark-ai-lab の調査で動いた組み合わせ(yomitoku 0.16.3、torch 2.11.0+cu128)。`lock.txt` に、入れた版を全部書く。`setup.sh` が作る。
- 重みは `HF_HOME` に、初めて使うときに取ってくる。titan では調査のときに取ったものがある。
- 読み込みのあとに、小さい画像で 1 度読んでから `ready` を出す(最初の 1 枚が遅くならないように)。
- 画像も文字も残さない。ポートを開けない。

### 載せ方

- STT、TTS と同じく、`mode`(`keep` / `idle` / `off`)に従う。`keep` なら起きたときに載せ、`off`(手でも、ゲームの見張りでも)で降ろす。GPU のメモリは、読んでいないとき約 1.1 GB、読んでいるあいだ約 3.5 GB 増える(titan で測った。[結果](image-ocr-results.md))。
- 頼みが 5 秒来なければ、PyTorch が取っておいた GPU のメモリを返す(Step 3 で足した。返さないと約 3.5 GB のまま残る)。
- 声の口(`/api/warmup`、GPU を起こしておく `wake`)は、OCR の worker を起こさない。
- OCR だけ別の載せ方にする設定は、いまは作らない。要るようになったら足す(載せ方を変えられる形は保つ)。

## 影響範囲

- 新しく: `models/ocr/`、`localai/ocr.py`、`tests/test_ocr.py`、`tools/ocr_compare.py`。
- 変える: `server.py`(口、worker、`/api/status` の `workers` に `ocr` を足す、頭の説明)、`setup.sh`(`venv-ocr`)、`README.md`(モデルの表、形、口の一覧)、`docs/specs/local-ai-server.md`(データの中身、運用)。
- いまの口の形は変えない(`/api/status` の `workers` に `ocr` が増えるだけ)。spark-ai-lab のアプリは、いまの呼び方のまま動く。
- titan の GPU のメモリ: `keep` で、読んでいないとき約 1.1 GB、読んでいるあいだ約 3.5 GB 増える。

## テスト方針

- `tests/test_server.py` と `tests/test_ocr.py` に、偽の worker で: 画像が worker に届き、返りの形になる、空の本文は 400、大きすぎる本文は 400、worker のエラーは 400、`off` のあいだは 503 で worker を起こさない、`keep` で起こし `off` で降ろす。
- `localai/ocr.py` の、結果から `text` を作るところを、偽の結果で試す(GPU も yomitoku も要らない)。
- titan で(Step 3): 試しのポートで窓口を起こし、spark-ai-lab の 17 枚を口に通して、調査のときの文字(`out/yomitoku-dewarp/<名前>.txt`)と Markdown が同じかを比べる。秒と GPU のメモリを測る。道具は `tools/ocr_compare.py`、結果は [image-ocr-results.md](image-ocr-results.md)。

# TODO

- [ ] OCR でモデルを選べるようにする(2 つ目のモデルに GLM-OCR)(利用者、2026-11-30) [plan](docs/plans/ocr-models.md)
  - 利用者の案: 「local-ai-server での文字起こし時に AI モデルを指定できるようにして、今後のチェックにも使えるようにしておく」
  - 使い道: 呼ぶアプリの側で、YomiToku の読み違いを、作りの違うモデルで読み比べて確かめる
  - 決定(2026-11-30、利用者): 形はプランのとおり(`POST /api/ocr?model=<名前>`、既定は YomiToku のまま、2 つ目は GLM-OCR を別の worker で)
  - [ ] Step 1(titan): GLM-OCR を縦書きのページと作った画像で試し、読めるか、秒、GPU のメモリを見る。利用者が決める(2 つ目は `keep` でも使わなければ降ろすか、縦書きを読めなければどうするか)
  - [ ] Step 2: 窓口で、`model` のクエリで OCR の worker を選べるようにする(2 つ目の載せ方、`/api/status`)。偽の worker の試し
  - [ ] Step 3(titan): GLM-OCR の worker(`models/ocr-glm/`)、`setup.sh`、`lock.txt`。`README.md` のモデルの表
  - [ ] Step 4(titan): 常駐のサーバで測って、結果の文書と仕様書を書く

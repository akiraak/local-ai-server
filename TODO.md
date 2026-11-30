# TODO

- [ ] 画像を読むモデルを足す(利用者、2026-11-28。入れるかもしれない)
  - 関連: spark-ai-lab の「画像から文字を起こすモデルを調査する」(プランは spark-ai-lab の `docs/plans/image-ocr.md`、結果は `docs/plans/image-ocr-results.md`)
  - 決定(2026-11-29、利用者): 入れるのは、画像から文字にするところだけ。精度が高く、速く、無料のもの。まとめや訳すはアプリの側なので入れない
  - 決定(2026-11-29、spark-ai-lab の調査の Step 4): モデルは YomiToku 0.16.3(PyPI `yomitoku`、重みは Hugging Face の `KotaroKinoshita/yomitoku-*`)。ゆがみ直しあり、ルビは無視。titan で 1 枚 0.5 秒、PyTorch の最大 1,750 MiB。ライセンスは CC BY-NC-SA 4.0(非商用。自分で使う分には無料)
    - 決定(2026-11-29、利用者): 非商用のライセンスで困らない(「商用にしないので大丈夫」)。入れるときに、`README.md` の「モデル」の表に、ライセンス(CC BY-NC-SA 4.0、非商用)と取ってくる場所を書く
    - 看板などの写真の中の文字は、作った側が対象外としている。入れたあと、spark-ai-lab の調査の Step 5 で、本物の写真を送って確かめる。読めなければ GLM-OCR(`zai-org/GLM-OCR`、MIT、4.9 秒、2,440 MiB)に替えるか足す
  - 案(入れる形。着手するときにプランで決める):
    - 口: `POST /api/ocr`。本文に画像(PNG、JPEG)。返りは JSON(書き出した文字、Markdown、かかった秒)。ほかの口と同じ鍵。LAN の中から呼べる
    - worker: `models/ocr/`。STT や TTS と同じく子のプロセスで、1 行ずつの JSON でやり取りする。環境は別の `venv-ocr`(yomitoku は torch と onnxruntime と opencv を入れる。spark-ai-lab の試しでは、torch 2.11.0+cu128 と同じ環境で動いた)
    - 載せ方: `keep`、`idle`、`off` に従う。ゲームの見張りの `off` で降ろす。GPU のメモリは約 1.7 GB 増える
    - 試し: GPU の要らない偽の worker。titan では、spark-ai-lab の `experiments/image-ocr/` の 17 枚で、同じ文字が返ることを確かめる
- [ ] OpenAI と同じ形の口を足すか決める(`/v1/audio/transcriptions`、`/v1/audio/speech`)
  - 派生元: local-ai-server を作る の「あとで」
  - 着手するときに決める(TBD): 要るか

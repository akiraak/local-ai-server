"""ローカルの AI モデルを HTTP で出すサーバの部品。

- 窓口の側(標準のライブラリだけで動く): `config.py`、`worker.py`、`voice.py`、`voicehttp.py`、`speechparts.py`
- worker の側(GPU を使う。子のプロセスで動く): `stt.py`、`asr.py`、`vad.py`、`tts.py`、`textnorm.py`、`ocr.py`

STT と TTS の部品は、spark-ai-lab(作り手の別のリポジトリ)の `libs/pcaudio/` から 2026-11-28 に写した。
説明の中の `spark-ai-lab/docs/plans/...` は、そのリポジトリの記録を指す(このリポジトリには無い)。
"""

#: 文字にする worker が扱う音の速さ(Hz)。
RATE = 16000

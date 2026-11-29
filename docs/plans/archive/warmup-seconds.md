# `/api/warmup` に、起こしておく秒を渡せるようにする

## 目的・背景

`POST /api/warmup` のあと GPU を起こしておく長さは、15 秒に決まっている(`VoiceSettings.wake_after_warmup`)。spark-ai-lab の pm-voice と voice-chat は、返事を待つあいだ 30 秒起こしておくので、local-ai-server に移すときに長さを渡せないと困る。

## 対応方針

- 本文に `{"seconds": 30}` を書けるようにする。省くと(本文が空、`{}` も)いままでどおり 15 秒。
- `seconds` は 0 より大きく、`VoiceSettings.wake_max`(120 秒)までの数。外れたら 400。起こしているあいだ GPU は約 100 W 使うので、長すぎる頼みは断る。
- 返りの形は変えない(`voice_status()`。`awakeSeconds` で延びたことが見える)。
- もう長く起こしてあれば、短い頼みで縮めない(`wake` は長いほうを取る。いまのまま)。

## 影響範囲

- `localai/voice.py`(`warmup(seconds)`、`wake_max`)、`localai/voicehttp.py`(本文を読む)、`server.py` と `README.md` の API の説明。
- 口を足すだけで、いまの呼び方(本文なし、`{}`)は同じに動く。呼んでいるアプリの変更は要らない。

## テスト方針

- `tests/test_server.py` に、偽の worker で: 省くと 15 秒、`seconds` で延びる、範囲外と数でないものは 400。
- titan の常駐の窓口で、`seconds` を渡して `awakeSeconds` とログを見る。

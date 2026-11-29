# DONE

- [x] 2026-11-28 `/api/warmup` に、起こしておく秒を渡せるようにする(2026-11-28) [plan](docs/plans/archive/warmup-seconds.md)
  - いまは 15 秒に決まっている。spark-ai-lab の pm-voice と voice-chat は、返事を待つあいだ 30 秒起こしておくので、移すときに要る
  - 関連: spark-ai-lab の「声のアプリの STT と TTS を、local-ai-server に移す」の Step 1、2
  - 本文に `{"seconds"}`(0 より大きく 120 まで。省くと 15)。titan で確かめた [結果](docs/plans/archive/warmup-seconds-results.md)

# DONE

- [x] 2026-11-28 `/api/warmup` に、起こしておく秒を渡せるようにする(2026-11-28) [plan](docs/plans/archive/warmup-seconds.md)
  - いまは 15 秒に決まっている。spark-ai-lab の pm-voice と voice-chat は、返事を待つあいだ 30 秒起こしておくので、移すときに要る
  - 関連: spark-ai-lab の「声のアプリの STT と TTS を、local-ai-server に移す」の Step 1、2
  - 本文に `{"seconds"}`(0 より大きく 120 まで。省くと 15)。titan で確かめた [結果](docs/plans/archive/warmup-seconds-results.md)

- [x] 2026-11-28 LAN から届くようにする: titan の Hyper-V のファイアウォール(WSL の分)に、3041 を LAN の中からだけ許すルールを足す
  - 派生元: local-ai-server を作る の Phase 2
  - `local-ai-server-3041-lan`(TCP 3041、RemoteAddresses は LAN の範囲だけ)。利用者に頼まれて、titan の管理者の PowerShell から Claude が足した。届くかは「Sx360 から LAN を通して呼んで確かめる」で見る

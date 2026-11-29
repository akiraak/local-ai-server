# ゲームを起こしたら自動でモデルを降ろす: 結果

プランは [game-auto-off.md](game-auto-off.md)。測った道具は [tools/game_off_check.py](../../../tools/game_off_check.py)。

## ゲームの代わりのプログラムで確かめた(2026-11-29、titan)

titan(RTX 3090 Ti 24,564 MiB、WSL2)で、常駐の窓口とは別に、試しのポート(3044)で窓口を起こした。ゲームの代わりに、窓の出ない Windows のプログラム `PING.EXE`(25 秒で終わる)を `LOCAL_AI_GAME_PROCESSES` に挙げた。見張る間隔は 2 秒、終わってから戻すまでの待ちは 6 秒(常駐の既定は 5 秒と 30 秒)。

| 項目 | 値 |
|---|---|
| `PING.EXE` を起こしてから `off` になるまで | 1.02 秒 |
| worker が止まったとみなされるまで | 1.22 秒 |
| GPU のメモリが落ち着くまで | 2.29 秒 |
| GPU 全体のメモリ(載せたまま → `off`) | 15,163 → 8,674 MiB(6,489 MiB 空いた。常駐の窓口の 1 組は載ったまま) |
| `off` のあいだの `/api/transcribe` | 503。「モデルを降ろしてある(mode が off。ゲーム中: PING.EXE)。POST /api/mode で keep か idle にする」 |
| `PING.EXE` が終わってから `keep` に戻るまで | 5.50 秒 |
| `PING.EXE` が終わってから、2 つの worker が使えるまで | 18.70 秒 |
| 戻したあとの GPU 全体のメモリ | 15,163 MiB(もとどおり) |

- 1 回目は、`off` のすぐあとに GPU のメモリを測って、1.3 GB しか減っていなかった。worker の様子は、プロセスが終わりきる前に「止まった」になるため。道具を、メモリが落ち着くまで待って測るように直した。
- `off` にした直後に、見回り(止まった worker を起こし直すもの)が重なって、「起こせなかった」のログが 1 行出た。害は無いが、見回りが `off` を見てから起こすように直した。

## titan の Steam に入っているアプリ(2026-11-29)

`steamapps/appmanifest_*.acf` に載っていたのは、Puzzle Together、Forza Horizon 6、Species: Unknown、theHunter: Call of the Wild と、共有の部品(Steamworks Common Redistributables)だけ。どれもゲームなので、除く番号は決めていない。

## 本物のゲーム(theHunter: Call of the Wild)で確かめた(2026-11-29、titan)

常駐の窓口(見張る間隔 5 秒、戻すまでの待ち 30 秒)で、利用者が theHunter を起こして閉じた。

| 時刻 | 起きたこと |
|---|---|
| 12:11:16 | 「ゲームが始まった: theHunter: Call of the Wild™(Steam 518790)」。`keep` → `off`、STT と TTS の worker を終わらせた |
| 12:12:37 | GPU 全体 9,804 / 24,564 MiB、使用率 78%、363 W(ゲーム中)。`steam.exe` と `theHunterCotW_F.exe` が動き、`RunningAppID` は 518790 |
| 12:14 ごろ | sx360 の pc-audio-log で読み上げを押すと、503 で断られた(文に「ゲーム中: theHunter…」)。アプリの赤い文字がすぐ消えて読めなかったのは、spark-ai-lab の側で直した |
| 12:26:34 | theHunter が終わった(`theHunterCotW_F.exe` が無くなった) |
| 12:27:05 | 「ゲームが終わった」。`off` → `keep`(終わってから 31 秒) |
| 12:27:25 | STT と TTS が使えるようになった(終わってから 51 秒。用意は STT 3.96 秒、TTS 19.9 秒)。GPU 全体 10,780 MiB |

- 見つけたこと: ゲーム中、ログに「stt/tts の worker を起こせなかった」が 1 秒に 2 行ずつ出ていた。アプリが使いそうなあいだ 1 秒ごとに `/api/warmup` を頼み、`off` なのに worker を起こしに行っていた。`off` のあいだは起こしに行かないように直した(`server.py` の `ModelWorker.warmup`)。

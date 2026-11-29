# ゲームを起こしたら自動でモデルを降ろす: 結果

プランは [game-auto-off.md](game-auto-off.md)。測った道具は [tools/game_off_check.py](../../tools/game_off_check.py)。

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

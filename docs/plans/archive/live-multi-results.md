# 文字起こしのつなぎを同時に複数持てるようにする: 結果

プラン: [live-multi.md](live-multi.md)

## テスト(GPU の要らない形)

- `tests/test_listen.py`: 18 件が通った(2026-12-01、titan)。2 本が同時に続く、上限を超えたつなぎは 503、1 本が終わればまた受ける、手で `off` にすると全部閉じる、ゲームの見張りの `off` では全部続く(`LOCAL_AI_GAME_KEEP_LIVE=0` なら全部閉じる)。
- ほかの `tests/` も通った。

## titan で 2 本を同時につなぐ(2026-12-01 17:21)

- 入れて起こし直した(`systemctl --user restart local-ai-server`)。`/api/status` の `live` が新しい形(`{"connected": false, "count": 0, "max": 4, "sessions": []}`)になった。
- sx360 の pc-audio-log は、起こし直しで切れてから、ひとりでにつなぎ直した(17:20:47 のログに「始まり(…、1 本目)」)。
- 道具: [tools/live_multi_check.py](../../../tools/live_multi_check.py)。spark-ai-lab の中継(`apps/pc-audio-log/worker/run.sh`)を 2 つ起こし、採点用の音(`ja-ref-01`、`en-news-01`。どちらも 90 秒)を実際の速さで流した。結果の JSON: [work/live-multi/check-2.json](../../../work/live-multi/check-2.json)。
- 同時のつなぎは、sx360 の 1 本と合わせて最大 3 本(`live.count` の最大が 3)。

| 音 | 終わりの番号 | `segment` | `partial` | 最初の `segment` までの秒 | `error` |
|---|---|---|---|---|---|
| ja-ref-01 | 0 | 7 | 0 | 16.1 | 無し |
| en-news-01 | 0 | 7 | 82 | 16.1 | 無し |

- どちらも、最後まで流して `end` を受け取り、0 で終わった。sx360 のつなぎも、試しのあいだ止められなかった(ログに「止める」の行が無い)。
- GPU のメモリ(titan、`nvidia-smi`、ほかの worker を載せたまま): 試しの前 9,133 MiB → 2 本を足した最大 12,059 MiB(+2,926 MiB、1 本あたり約 1,460 MiB)→ 終わったあと 9,133 MiB。上限の 4 本では約 5.8 GB になる。
  - sx360 のつなぎは、試しの前から載っていた(前の値に入っている)。
- 気づいたこと: 中継は titan の中から窓口につなぐので、`sessions` の `peer` はどれも `127.0.0.1` になる。どの PC のつなぎかは `peer` からは分からない。分けたくなったら、中継から名前を渡す形を考える(TBD)。

## sx360 の文字起こしが続いているか

- 続いていた(2026-12-01 20:03〜20:06。spark-ai-lab の「pc-audio-log を spark に入れる」の Step 4 で、sx360 と spark を同時に動かしたとき。記録は spark-ai-lab の `docs/plans/pc-audio-log-spark-results.md`)。
  - 利用者が sx360 と spark の両方で音を鳴らし、両方で文字が入ったのを、画面で確かめた。
  - titan の `/api/status` の `live` は `count: 2`。sx360 のつなぎの `audioSeconds` が 0.0 → 46.0 に進み、spark のつなぎと、どちらも切られなかった。
  - titan の中継のプロセスは、sx360 のものが 17:20:47(起こし直しのあとの、つなぎ直し)から同じ pid のままで、つなぎ直していない。
- sx360 の `%LOCALAPPDATA%\spark-ai-lab\pc-audio-log\app.log` は見ていない(spark の WSL から sx360 に ssh が通らない)。上の 3 つで済んだとして、タスクを閉じた(2026-12-03、利用者)。
- 17:23 の時点で、sx360 のつなぎは `ready` だが、`audioSeconds` が 0.0(起こし直す前のつなぎも 0.0 だった。sx360 で音が鳴っていないと見られる)。

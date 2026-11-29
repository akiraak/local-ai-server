# 読み上げを、作りながら細かく返す口を足す

## 目的・背景

`POST /api/speak-stream` は、文字を文で分けて、区切りの音が 1 つできるごとに返す。区切りの音ができあがるまで待つので、最初の音は、1 つ目の区切りを作り終えるまで届かない。

TTS の worker には、作りながら 0.6 秒ほどの音ごとに返す頼み(`stream`)がもうある(`localai/tts.py` の `serve_stream`)。spark-ai-lab の pc-audio-log の通訳の読み上げは、SSH で worker を直に呼び、これを使って最初の音を早くしている。local-ai-server に移すには、HTTP の口でも同じことができる必要がある。

窓口の `Worker.request` は、1 つの頼みに 1 つの返りしか扱えないので、複数の行が返る頼みを扱えるようにする。

## 対応方針

- `POST /api/speak-stream` の本文に `"chunks": true` を書けるようにする。省くと、いままでどおり(区切りごとに 1 つの音)。
  - 分け方は、いままでと同じ(窓口の `speech_parts`。はじめの `start` の行も同じ)。
  - 区切りごとに、worker に `stream` で頼み、返ってくる細かい音を、そのまま `audio` の行で流す。行には `part`、`parts`、`chunk`(1 からの通し番号)が付き、`last` はいつも偽。
  - 全部流したら `end` の行(`chunks`、`audio_seconds`、`synth_seconds`、`first_seconds`)。作れなかったら、いままでと同じ `error` の行。
  - worker の `stream` と同じ「`last` が偽の `audio` が続き、`end` で終わる」形にする。pc-audio-log の読み方(`parse_answer`)をそのまま使える。
  - 頭の無音を切るのは、1 つ目の区切りだけ(いままでと同じ。切るのは worker の `HeadTrimmer`)。
- `Worker.request_stream(payload, timeout)` を足す。頼みの行を送り、同じ `id` の行を、`end` か `error` が来るまで 1 行ずつ渡す。そのあいだ worker の `lock` を持つ。
  - 途中でやめられたら(アプリがつなぎを切った)、その区切りの残りの行を、`end` まで読み捨ててから `lock` を放す。worker には止める頼みが無く、残りを作り続けるので、放すと、GPU を起こしておく頼み(`wake`)の返事が 10 秒で来ずに、worker を落としてしまう。区切りは短いので、読み捨てる長さも短い。次の区切りは頼まない(いままでと同じ)。
- 取っておいた音(`make_audio`、`prepare`)は、`chunks` のときは使わない(細かい音で返すので)。pm-voice の先回りと同じ区切りを作っていても、もう 1 度作る。

## 影響範囲

- `localai/worker.py`(`request_stream`)、`localai/voice.py`(`speak_stream` の `chunks`)、`localai/voicehttp.py`(本文の `chunks`)、`README.md`、`server.py` の API の説明。
- 口に頼み方を足すだけ。`chunks` を書かなければ、返りの形は変わらない。呼んでいるアプリの変更は要らない。

## テスト方針

- `tests/test_server.py`: 偽の worker に `stream` を足し、`chunks` の行の並び(`start`、`audio` の `part` と `chunk`、`end`)、`error`、途中で切ったときに次の頼みが動くことを見る。
- titan の常駐の窓口で、同じ文を `chunks` あり・なしで頼み、最初の音までの秒、全部の秒を比べ、結果の文書に数字で残す。

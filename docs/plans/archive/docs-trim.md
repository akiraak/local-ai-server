# 文書を、実装とずれにくい形に見直す

## 目的・背景

細かい仕様を文書に写すと、実装とずれる(利用者、2026-11-29)。すでに、`README.md` の設定の表は `localai/config.py` の表の一部しか写していない。API の頼み方と返りは、`README.md`、`server.py`、`localai/voicehttp.py` の 3 か所に書いてある。

## 対応方針

- 頼み方、返りの形、既定値、環境変数の一覧は、コードの説明の 1 か所にだけ書く(窓口全体は `server.py` の頭、声の口は `localai/voicehttp.py` の頭、行の形は `localai/voice.py`、設定は `localai/config.py` の頭)。
- `README.md` は、全体の形、口の一覧(何をするかを一言)、コードの説明への道案内、最小の例にする。モデルの表は残す(CLAUDE.md の決まり)。
- `docs/specs/local-ai-server.md` は、コードから分からない運用の手順と、障害のメモにする。直し終えた障害の記録、`TODO.md` と重なる「決めていないこと」、測った数字(結果の文書にあるもの)は外す。
- `CLAUDE.md` に、この決まりを書く。
- `docs/plans/archive/` は、そのときの記録なので直さない。

## 影響範囲

- `README.md`、`docs/specs/local-ai-server.md`、`server.py` の頭の説明、`CLAUDE.md`。コードの動きは変えない。

## テスト方針

- 文書の中のリンクと、指しているコードの名前があることを確かめる。`python3 -m pytest -q tests` が通る(説明しか変えないが、念のため)。

# PIR-JUDGE-SIR-WORDING: 主題判定 (pir_llm_judge) の見出しを「SIR」に替える旗 `PIR_JUDGE_SIR_WORDING=1` の効果の事前登録

- 下書き: 2026-11-28 (JST)。**この文書の main へのコミットが、標本の抽出・2 文面の実行・Opus の判定より前**
- 背景: 本番の fast ティア `kuebiko-sft:s26r` は `data/mlx/dataset_s26_rb5_sirword` (pir タスクの入力の見出しが「収集要求 (SIR)」) で
  学習済み。本番の `src/pir/llm_judge.py:build_judge_prompt` は旧文面「情報要求 (PIR)」のまま。旗 `PIR_JUDGE_SIR_WORDING`
  は branch `feat/pir-judge-sir-wording` (c94ab1cb, 7eaa8417) にだけある (0 = 旧文面とバイト一致、1 = SIR 文面)。本番を 1 にする前に効果を測る
- 対象の判断: 本番で `PIR_JUDGE_SIR_WORDING=1` にするか (s27 切替と同時の予定を前倒しできるか)

## 1. 標本

- 母集団: `pir_llm_judgments` (writer = `src/pir/llm_judge.py:judge_pending` → `repo_pir.upsert_pir_llm_judgment`。行がある = LLM を呼んだ)
  のうち `judged_at` が直近 7 日 (>= 2026-11-21T07 UTC 以降)。作成時点で matched=0 が 300 行・matched=1 が 36 行 (SELECT のみで確認)
- **50/50 の層化は matched=1 が 36 行しかなく不可能** → 逸脱として **matched=1 は全 36 行、matched=0 は 64 行**を抽出 (合計 100)。窓は広げない
- matched=0 の抽出: 乱数 seed = 20261128 (`random.Random(seed).sample`、`(article_id, pir_id)` の辞書順に並べた母集団から)
- 現行の PIR 定義 (`pir_judge_rev`) と行の `pir_rev` が違う行 (stale) は、入力が保存時と変わるため外し数える (外した分は補充しない)
- 凍結: `data/eval/pir_sir_wording_1128/items.jsonl` (article_id, pir_id, stored_matched, stored_reason(先頭 200 字), pir_rev)。sha256 を実行前に
  `items.sha256` に書く。本文は持たない (実行時に DB から引く)

## 2. 実行

- 使い捨てコンテナ (本番コンテナの中では回さない)。branch の worktree の `src` を :ro でマウントし、本番の判定の経路
  (`build_judge_prompt` + 本番と同じ client `Step.PIR_LLM_JUDGE` の解決先、`generate_structured(temperature=0, max_tokens=400, think=False)`) で
  `PIR_JUDGE_SIR_WORDING=0` と `=1` の 2 回、同じ 100 組を判定。`LLM_USAGE_LOCAL=0`・`GENERATION_INPUT_RECORD=0`。DB は読むだけ
- 重い job (朝夕ブリーフ・pir-spotlight・深夜バッチ) の最中は避ける。約 200 呼び出し
- 整合の確認: 旗 0 の判定は保存済みの本番判定と一致するはず (一致率を報告。温度 0 でも保存時から本文・実装が変わりうる)

## 3. 指標

- 主: **反転率** = (旗 0 の matched ≠ 旗 1 の matched) の組 / 実行できた組。方向別 (0→1, 1→0) も出す
- 副: 保存済み本番判定との一致 (旗 0・旗 1 それぞれ)

## 4. Opus の裁定

- 対象: 反転した全組 + 反転しなかった組から 20 組 (seed 20261129、matched 層ごとに半々を目安) の対照
- 問い: 「この記事の主題は、この SIR の関心事の範囲内か」。入力は判定器が見るものと同じ (SIR の題・記述・判定基準 + 記事の題・要約・本文の頭 2000 字)。
  どちらの文面の判定も見せない (盲検)。Opus 5.5・effort high・1 回、`scripts.s26_imp.opus` (OpusBudget ≤ 80、キャッシュ経由)
- 指標: 反転した組のうち、**旗 1 (SIR 文面) の答えが Opus と一致する割合**。対照の一致率は参考 (判定の質が全体で落ちていないかの目安)

## 5. 線 (結果を見る前に固定)

- 反転率 ≤ 3% → **1 にする** (差がほぼ無く、学習時の文面に合う)
- 反転率 > 3% かつ 反転した組で旗 1 の答えが Opus と一致する割合 ≥ 60% → **1 にする**
- それ以外 → 1 にしない (旧文面のまま、s27 の再学習・評価で扱う)
- 反転の組が 5 未満で一致率が測れないときは、反転率の線だけで判定する。限界: 標本 100 (matched=1 は全数、0 は 64/300 の抽出) で、
  反転率の区間は広い。判定は定義の問い一つに依る

## 結果

実施 2026-11-28 07:0x JST (使い捨てコンテナ・worktree の src を :ro・モデル `kuebiko-sft:s26r`・本番と同じ `generate_structured` の呼び出し・同時実行 1)。

### 標本 (逸脱は §1 のとおり)
- 母集団 336 行 (matched=1 が 36・0 が 300)。抽出 100 = matched=1 全 36 + matched=0 64 (seed 20261128)。stale (pir_rev 不一致) 0 件、実行失敗 0 件。
  `data/eval/pir_sir_wording_1128/items.jsonl` sha256 `58152e9c7547aa1b88e28f0a21e08da68e85b5e91e2dae16cd5db518b43e761c` (実行前に固定)

### 反転率
- 旗 0 は保存済みの本番判定と **100/100 一致** (入力・実装の再現を確認)。旗 1 は 98/100 一致
- **反転 2/100 = 2.0%** (0→1 が 2、1→0 が 0。pir_state_ransomware 1・pir_geopolitical_cyber 1)。プロンプトは 100 件全てで文面が違う (hash 不一致) のに答えはほぼ動かない

### Opus の裁定 (盲検・effort high・1 回・22 呼び出し / 上限 80)
- 反転 2 組: SIR 文面の答え (matched=1) は **Opus (範囲外) と 0/2 一致**。旗 0 (matched=0) は 2/2 一致。つまり反転 2 件は SIR 文面側の誤り寄り (n=2 で一致率の線 60% の判定は不能)
- 対照 20 組 (両文面とも同じ答え): Opus との一致 18/20 (matched=1 の 10 組中 8、matched=0 の 10 組中 10)。不一致 2 は両文面とも同じ側の判定で文面と無関係
- 裁定の記録: `data/eval/pir_sir_wording_1128/opus_results.jsonl`

### 判定
- §5 の線: 反転率 2.0% ≤ 3% → **旗を 1 にする** (差がほぼ無く、学習時の文面に合う)。反転が 5 未満なので一致率の線は使わない (§5 の最後の規則)
- 注意 (線の外の所見): 反転 2 件はどちらも「該当にする」側で、Opus は範囲外とした (n=2)。実害は 1 日あたり反転率 2% × 毎時の判定数で、matched=1 の偽陽性が週に数件増える程度。
  切替後は `pir_llm_judgments` の matched=1 の件数が前の週より増えていないかを数日見る
- 戻し: `.env` の `PIR_JUDGE_SIR_WORDING` を消す (旗はコードの branch `feat/pir-judge-sir-wording` を main に入れるまで本番には存在しない)。本番への適用 (branch の merge と `.env`) は本記録の範囲外

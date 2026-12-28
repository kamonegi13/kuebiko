# V08 — PIR デイリーフォーカス未判定記事の判定 (IN-09) 事前登録

## 1. 仮説
`pir_daily_focus` に入る記事のうち `pir_llm_judgments` に未登録の組 (段 0 実測: 直近 30 日で 813/878 組、旧案の既判定除外は効果 0 件) を、既存の `Step.PIR_LLM_JUDGE` (`build_judge_prompt` + `JudgeVerdict`) に通してから渡すことで、不該当の記事を 70% 以上落としつつ、該当する記事の取りこぼしを 5% 以下に抑えられる。

## 2. 母集団と標本
- 母集団: 直近 30 日の `generation_inputs` (`step='pir_daily_focus'`) に含まれる全 `(pir_id, article_id)` 組のうち、`pir_llm_judgments` に現版 (`pir_rev`) の判定が無い未判定組かつ `articles` に本文/要約が残る一意な組。
- 標本: PIR ごとの層に均等に配分し、各 PIR 内を `md5(f"{pir_id}:{article_id}")` 昇順で **120 組** 固定。
- モデル: `Step.PIR_LLM_JUDGE` の本番設定 (`build_llm_for(Step.PIR_LLM_JUDGE, cfg)`、`kuebiko-sft:s27det28c`、`temperature=0.0`、`max_tokens=400`、`think=False`、`JudgeVerdict`、本番と同じ `TaskPrefixClient`)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、毎時の空き時間 (`:20〜:29` / `:35〜:59`、停止なし)。

## 3. 腕
| 腕 | 扱い |
|---|---|
| A | 現行本番（未判定はそのまま全件 `pir_daily_focus` へ通す） |
| B | `Step.PIR_LLM_JUDGE` に通し、`matched=false` の組を外す |

*(文言を変える腕は行わない: 過去 2 回とも長さ +43% か事実誤り 19→32/80 で失敗済み。)*

## 4. 指標と合否の線 (`verification.md` V08 / §5.0)
- **機械指標**: `parsed_ok` 率、`hit_cap` 件数、`elapsed_s` 中央値、`matched=true/false` 比率、PIR 別除外率。
- **主指標（人の読みを正解とする）**:
  - 適合率・再現率、特に「不該当の除外率」と「該当の誤除外率」。
  - **合格**: 不該当を **70% 以上** 落とし、かつ該当を落とすのが **5% 以下**。
  - **不合格**: 旗 (`PIR_FOCUS_JUDGE_UNJUDGED`) もコードも作らない。
  - **決められない**: 標本を 240 件まで 1 回だけ増やす。

## 5. 変更履歴
- 2026-12-28: 初版作成 (束 4-12 `W-4-12-112`、実行前事前登録)。

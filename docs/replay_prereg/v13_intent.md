# V13 — 判断分類の版 4 (LM-10) 事前登録

## 1. 仮説
判断分類器 (`judgment_classifier` / `judgment_rubric`) の `article_type` 節を教師の長定義＋「recap にしないもの」に揃え、`time_axes` 節に「`article_type=recap` は `event_date=null`」の 1 行を足した **版 4（腕 B4）** へ更新しても（`time_axes` の例外 3 行および `intent` / `subject_actor` 節は版 3 のまま維持）、`article_type` と `event_date` の判定が現行（版 3）から悪化せず、かつ `intent` の `medium/high → unknown` 崩れが増えない。

※ P1 パイロット結果 (`pilot_result.md`) に従い、弱い意図の文言変更腕 B (`IS-09`) は実施しない（`IS-09` は現状維持・監視追加済・次期教師送り）。

## 2. 母集団と標本
- 母集団: 直近 30 日の `articles` のうち `judgment_json`（または `intent`・`intent_confidence`・`article_type`）が保存済みで、本文 (`full_text` または `summary`) が空でない記事。
- 標本: 意図の確信度層で層化し、`md5(article_id)` 昇順で **200 件** 固定:
  - `intent_confidence = 'low'`: **100 件**
  - `intent_confidence IN ('medium', 'high')`: **50 件**
  - `intent = 'unknown'`（または `intent_confidence IS NULL` / `'none'`）: **50 件**
- モデル: `Step.JUDGMENT_CLASSIFY` (`kuebiko-sft:s27det28c`、本番と同一の `TaskPrefixClient`・スキーマ・温度)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、毎時の空き時間 (`:18〜:28` / `:34〜:57`、停止なし)。

## 3. 腕
| 腕 | プロンプト |
|---|---|
| A | 現行本番 (`judgment_rubric` 版 3) |
| A2 | 現行本番の再実行対照 (`judgment_rubric` 版 3、揺れ計測) |
| B4 | LM-10 版 4 (`article_type` を教師の長定義へ、`time_axes` に `recap=null` の 1 行を追加。例外 3 行・`intent`・`subject_actor` は版 3 のまま) |

## 4. 指標と合否の線 (`verification.md` V13・V18 / §5.0)
- **機械一致線**:
  - `agree_article_type(A, B4) >= agree_article_type(A, A2) - 0.01`（−1 ポイント以上）
  - `agree_event_date(A, B4) >= agree_event_date(A, A2) - 0.01`（−1 ポイント以上）
- **意図崩れ守り**: `medium/high` 層（50 件）で `intent` が `unknown` になる件数が A2 より **2 件以上増えない**（`B4_medhigh_unknown - A2_medhigh_unknown <= 1`）。
- **差分盲検読み**: `article_type` または `event_date` で A と B4 が異なった最大 30 件を Claude Opus bridge × Antigravity Gemini 二重盲検で読み、悪化が改善を大きく上回らない。
- **合格**: 承認後に `judgment_rubric` 版 4 を DB 保存し、`config/prompts/judgment_rubric.yaml` を同期する (`W-4-12-129`)。
- **不合格**: 版 3 のまま維持し、`scripts/check_prompt_parity.py` の許可リストに理由つきで載せる。

## 5. 変更履歴
- 2026-12-28: 初版作成 (束 4-12 `W-4-12-121`、実行前事前登録)。

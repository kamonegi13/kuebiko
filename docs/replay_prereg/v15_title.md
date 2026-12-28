# V15t — event_kind の要約文末切り一致確認 (IS-05) 事前登録

## 1. 仮説
`src/eventnews/event_kind.py::classify` の要約切詰め `summary[:400]` を `trim_to_boundary(summary, 400)[0]` に替えても、`event_kind` 分類結果の A 対 B 一致率が A 対 A2 の再実行一致率 − 1 ポイント以上を維持し、下流の ML 群化特徴量を壊さない。

## 2. 母集団と標本
- 母集団: 直近 30 日の `articles` のうち、`char_length(summary) > 400` かつ `title` が空でない記事。
- 標本: `md5(article_id)` 昇順で **200 件** 固定。
- モデル: `Step.EVENT_KIND` (`kuebiko-sft:s27det28c`、`KindVerdict`、`system=system_prompt()`、`think=False`、本番と同一の `TaskPrefixClient`)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、毎時の空き時間 (`:20〜:29` / `:35〜:59`、停止なし)。

## 3. 腕
| 腕 | 要約切詰め |
|---|---|
| A | `summary[:400]`（現行本番） |
| A2 | `summary[:400]`（揺れ計測の再実行対照） |
| B | `trim_to_boundary(summary, 400)[0]`（IS-05 案） |

## 4. 指標と合否の線 (`verification.md` V15 / §5.0)
- **主指標（機械）**:
  - `agree(A, A2)`: 現行同士の再実行一致率
  - `agree(A, B)`: 現行 vs 文末切りの一致率
- **合格**: `agree(A, B) >= agree(A, A2) - 0.01`（−1 ポイント以上）かつ `parsed_ok`・`elapsed_s` が悪化しない。
- **不合格**: `event_kind` は `SUMMARY_TRIM_BOUNDARY` に含めない。

## 5. 変更履歴
- 2026-12-28: 初版作成 (束 4-12 `W-4-12-139`、実行前事前登録)。

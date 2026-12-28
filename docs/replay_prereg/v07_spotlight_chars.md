# V07 — Spotlight 候補要約の 600 字文末切り (IN-08 b) 事前登録

## 1. 仮説
Spotlight (`pir_spotlight`) の候補記事要約の切詰めを現行 `summary[:300]` から `trim_to_boundary(summary, 600)[0]` に広げることで、要約の後半欠落に起因する「与えた要約にも元記事にも無い補い（ハルシネーション）」が減り、かつ上限到達 (`hit_cap`) や所要時間が悪化しない。

## 2. 母集団と標本
- 母集団: `generation_inputs` (`step='pir_spotlight'`) のうち、候補記事に `char_length(summary) > 300` の記事を 1 本以上含む直近 30 日の実行。
- 標本: PIR ごとに均等に配分し、`md5(product_id)` 昇順で **40 件** 固定。
- モデル: `Step.PIR_SPOTLIGHT` (`kuebiko-sft:n21b_sft`、本番と同一の `TaskPrefixClient`・スキーマ)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、毎時の空き時間 (`:20〜:29` / `:35〜:59`、停止なし)。

## 3. 腕
| 腕 | 候補要約の切り方 |
|---|---|
| A | `summary[:300]`（現行本番とバイト一致） |
| B | `trim_to_boundary(summary, 600)[0]`（600 字・文末切り） |

## 4. 指標と合否の線 (`verification.md` V07 / §5.0)
- **機械守り**: `parsed_ok` 率、`hit_cap` が増えない、`elapsed_s` 中央値、`key_events` 数の維持。
- **主指標（盲検読み）**: 与えた要約にも元の記事にも無い主張を含む件の率。
- **合格**: 根拠の無い補いが減り、守りを満たす → `SPOTLIGHT_SUMMARY_CHARS=600` を実装・承認後有効化。
- **不合格**: 300 のまま旗を消す。
- **決められない**: 件数を 1 回だけ 2 倍 (80 件) にする。

## 5. 変更履歴
- 2026-12-28: 初版作成 (束 4-12 `W-4-12-103`、実行前事前登録)。

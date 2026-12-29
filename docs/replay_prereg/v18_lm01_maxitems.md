# V18 (`LM-01`) — `mitre_evidence` `maxItems` 30→12 事前登録

## 1. 背景と仮説
`W-3-1-17` の `summary_output_shape` 集計（`n = 386 >= 300`, `cap_hit = 4`, `2026-12-27 15:02 UTC` 〜 `2026-12-29 00:04 UTC`）の結果、`raw_chars` 上位 10% と残り 90% の文字数差が最大の「支配する欄」は **`len_mitre_evidence`**（`top10 = 901.84` 字 vs `rest90 = 53.79` 字、差 **`+848.05` 字**、`n_mitre_evidence` `8.55` vs `0.56`）と特定された（次点 `len_summary` `+681.33` 字、`ws_ratio` `0.08` vs `0.06` で空白暴走なし）。

`models.md` `LM-01` 判定表に従い、`SummaryEvidenceOutput.mitre_evidence` の `maxItems` を **30 → 12** に引き下げても、JSON スキーマ形式失敗・出力上限到達・重要項目（`summary`, `mitre_techniques`, `iocs`, `victim_orgs` 等）の欠落が悪化せず、出力 p90 と上限到達率を抑えられることを検証する。

## 2. 腕
| 腕 | スキーマ |
|---|---|
| A | 現行本番 (`mitre_evidence` `maxItems = 30`) |
| B | 対策 (`mitre_evidence` `maxItems = 12`、`mitre_techniques` 等その他の欄は不変) |

## 3. 母集団と標本
- 直近 14 日の `generation_inputs` (`step = 'article_summary'`) から、本番の保存済み入力プロンプトをそのまま使用し `md5(article_id)` 昇順で **100 件** 固定（上位 30 件は TTP/技術記述が多い長文層、残り 70 件は一般層）。
- モデル: `Step.ARTICLE_SUMMARY` (`kuebiko-sft:s27det28c`、本番同一 `TaskPrefixClient`・`temperature`・`max_tokens=4096`)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、毎時の空き時間または停止の窓。

## 4. 指標と合否の線 (`verification.md` V18 / `models.md` LM-01)
- **守り（必須）**:
  - JSON パース/スキーマ失敗が A より **2 件以上増えない** (`b_parse_fail - a_parse_fail <= 1`)。
  - 上限到達 (`hit_cap`) が A より **2 件以上増えない** (`b_hit_cap - a_hit_cap <= 1`)。
  - 保存主要項目（`summary` 非空率、`mitre_techniques` 保持率、`iocs`・`victim_orgs` 件数、引用照合通過後の有効 TTP 数）が A より悪化しない（欠落純増 `<= 5%`）。
  - 所要時間中央値が A の 1.2 倍以下。
- **合格**: 守りをすべて通る → `src/pipeline/summary.py` の `mitre_evidence` `maxItems` を 30 → 12 へ変更し、`docs/s_switch_retrain.md` §4 に出力 p90 と上限到達率の関門を追記して配備 (`W-3-1-18`)。
- **不合格**: 形式失敗または欠落が悪化 → 上限を入れず現状維持。

## 5. 変更履歴
- 2026-12-29: 初版作成 (`W-3-1-14`, `W-3-1-17` 集計完了後・実行前事前登録)。

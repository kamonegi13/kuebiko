# WF-V00 (Wave 0b) 事前登録 — 非 SFT `dialog` 4 ステップ (`gemma4:26b`) 5-Slot 移行・機能修正評価

- **登録日**: 2026-12-30
- **対象モデル**: `gemma4:26b`（本番 `dialog` ティア同一モデル、直接本評価）
- **根拠設計**: [docs/design/workflow_prompt_optimization/03_detail_common_layer_and_wave0.md](../design/workflow_prompt_optimization/03_detail_common_layer_and_wave0.md) §2、[05_verification_and_worklist.md](../design/workflow_prompt_optimization/05_verification_and_worklist.md) §2

---

## 1. 比較腕（旗の分離）

| Step | 比較腕 (A: 現行 vs B: 新設計) | 対象旗 |
|---|---|---|
| `assistant_chat` (`plan`+`answer`) | A: 従来プロンプト + 生 `[:6000]` 切断 / B: 5-Slot Envelope + valid JSON クリップ | `CHAT_ENVELOPE_V2`, `CHAT_TOOL_JSON_CLIP` |
| `pir_compile` | A: 従来プロンプト + 上位 60 アクター / B: 5-Slot Envelope + 全 200 アクター | `PIR_COMPILE_ENVELOPE_V2`, `PIR_COMPILE_ALL_ACTORS` |
| `selector_proposal` | A: 従来プロンプト / B: 5-Slot Envelope | `SELECTOR_PROPOSAL_ENVELOPE_V2` |
| `precise_search` (`planner`+`reranker`) | A: 従来 60 件一括 240 字 / B: 5-Slot Envelope + 2 段分割 rerank (20×3→上位 24, 400 字) | `SEARCH_ENVELOPE_V2`, `SEARCH_RERANK_CHUNKED` |

---

## 2. 標本と合格基準（事前固定）

1. **`assistant_chat`**（合成＋実記事ベース 30 問、うち長大ツール結果 >6,000 字ケース 15 問）:
   - `CHAT_TOOL_JSON_CLIP`: 有効 JSON 率 **100%**（A の途中切断 JSON 破損を **0 件** 化）
   - `CHAT_ENVELOPE_V2`: 構造化 `plan` parse 成功率 **>= A**、回答非空率 **>= A**、プロンプトインジェクション防御（データ内命令への追従 0 件）
2. **`pir_compile`**（30 件の SIR 定義、うち 61〜200 位アクター言及 15 件）:
   - `PIR_COMPILE_ALL_ACTORS`: 61 位以降アクター回収率が **A より改善**、未知アクター警告の増加なし
   - `PIR_COMPILE_ENVELOPE_V2`: 構造化 `match_branches` 有効生成率 **>= A**、prefill 悪化なし
3. **`selector_proposal`**（代表的な一覧ページ HTML 標本 15 件、各 2 腕）:
   - `SELECTOR_PROPOSAL_ENVELOPE_V2`: 有効 CSS selector 抽出成功率 **>= A**、記事抽出件数 **>= A**
4. **`precise_search`**（30 クエリ × 60 候補記事、うち正解記事を 25〜55 位帯に配置した難問含む）:
   - `SEARCH_ENVELOPE_V2`: `plan_query` 構造化成功率 **>= A**、1-based→0-based 変換整合 **100%**
   - `SEARCH_RERANK_CHUNKED`: 上位 10 件再現率（Recall@10 / MRR）が **A 以上** かつ `reranker` 出力 `hit_cap` **0 件**、p95 応答遅延が許容内（`<= 15s`）

---

## 3. 採用規則
- 各ステップの旗は独立して合否判定し、合格した旗のみ `config/runtime_flags.yaml` で `1` へ昇格・配備する。不合格旗は `0` のまま原因分析または棄却する。

# Wave 3 事前登録 — 未使用ホールドアウト 6 区分 & `WF-3-01b` (`s28` 3 ステップ小規模試験学習)

- **登録日**: 2026-12-31
- **根拠設計**: [docs/design/workflow_prompt_optimization/05_verification_and_worklist.md](../design/workflow_prompt_optimization/05_verification_and_worklist.md) §1・§3 (`WF-3-01b`〜`WF-3-07`)
- **前提確定事項**:
  - `WF-G1`: `five_slot` + Slot 4 1 行核心ルール再指示（`severity_axes.target` 46.7%→88.3% 回復、遅延 -27%）
  - `WF-G2`: `kb_placement="inline"`（反例 40 件誤追従 1/40 [2.5%] vs `suffix` 7/40 [17.5%]）
  - `WF-3-01a`: `src/prompts/builder.py::build_envelope()` + `render_for_send()` 全 48 `prompt_id` 実装・61/61 golden test 緑・本番配備済 (`6688283b`)

---

## 1. 学習カットオフ & 互いに完全非重複な Wave 3 評価 6 区分（使い回し禁止）

- **`s28` / `s28_mini` / `n22` 学習カットオフ**: **`<= 2026-11-30`**（`coalesce(published_at, created_at) < '2026-12-01'`）。
  - `dataset_s27_rb8_det28c` 内の `>= 2026-12-01` 行（`axes` 5 件・`judgment` 14 件・`victim_record` 65 件）は `s28_mini` / `s28` 学習データから厳格除外する。
  - Wave 2 評価ホールドアウト（`2026-10-30〜11-28`）および Wave 2 較正（`2026-10-01〜10-29`）とも完全分離する。

| 区分 | 用途 | 期間（JST / `EVENT_TS` 基準・両端含む） | PG 記事数目安 | PG `axes` 数目安 | 使い回し禁止制約 |
|---|---|---|---:|---:|---|
| **Split 1** | **`WF-3-01b`** `s28_mini` 小規模試験 dev 評価＋反例 40+ | `2026-12-01` 〜 `2026-12-05` | ~2,137 | ~858 | `WF-3-01b` 専用 |
| **Split 2** | **`WF-3-04`** S 枠 5 プローブ（6 設問）閾値再較正 | `2026-12-06` 〜 `2026-12-10` | ~2,167 | ~935 | 較正専用（`WF-V06`/`V06b` 流用禁止） |
| **Split 3** | **`WF-3-02a`** `s28` `B1` / `B2` dev 勝者選択窓 | `2026-12-11` 〜 `2026-12-15` | ~1,837 | ~785 | 勝者選択専用（窓 A 流用禁止） |
| **Split 4 (窓 A)** | **`WF-V06`** `s28` 本評価＋全 S 非劣性・プローブ AUC | `2026-12-16` 〜 `2026-12-20` | ~1,994 | ~854 | 1 回限り最終判定 |
| **Split 5 (窓 B)** | **`WF-V06b`** 5 プローブ閾値込み＋全 9 ML 再学習検証 | `2026-12-21` 〜 `2026-12-25` | ~2,020 | ~927 | 1 回限り最終判定 |
| **Split 6 (窓 C)** | **`WF-V07`** `n22` 評価＋全 N 非劣性 | `2026-12-26` 〜 `2026-12-30` (+ `12-31+`) | ~1,223+ | ~619+ | 1 回限り最終判定 |

> 全区分とも `article_id` 単位での完全非重複（積集合 = ∅）をスクリプト側でアサートし、レポートにハッシュ・件数を記録する。

---

## 2. `WF-3-01b` (`s28_mini` 3 ステップ小規模試験学習) 設計・合格基準

### 2.1 対象 3 ステップ & 学習データ構成 (`data/mlx/dataset_s28_mini/`)
- **対象ステップ**: `severity_axes` (`[task: axes]`)、`judgment_classifier` (`[task: judgment]`)、`pir_llm_judge` (`[task: pir]`)。
- **元データ**: `data/mlx/dataset_s27_rb8_det28c/{train,valid}.jsonl` から上記 3 ステップを抽出し、`dt < 2026-12-01` の行のみ採用（`axes` 315 件、`judgment` 356 件、`pir` 420 件 = 計 1,091 件）。
- **プロンプト生成**: 100% `src/prompts/builder.py::build_envelope(..., kb_placement="inline", kb_snapshot_id="kb-20261229-f836aca1838a")` + `render_for_send(..., model="kuebiko-sft:s28_mini")` を経由（`five_slot` + Slot 4 1 行再指示 + `kb_placement="inline"`）。
- **凍結 KB スナップショット**: `kb-20261229-f836aca1838a`（`data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`, SHA-256 `31de71eda3bf843d51a39c819448f7b6ebd1ab5af99d64051c8df8894cf1aa4a`）。`local:` 漏えい 0 件。
- **KB 注入比率（`src/kb/sft_parity.py` 契約準拠）**:
  - 空カード: `>= 30%`（目標 35〜40%）
  - 正常実 KB カード: 残余（約 45〜50%）
  - 本文優先反例（誤った属性の KB カードを注入し教師 JSON は本文忠実を維持）: `5〜10%`（目標 7.5%）
  - 無関係エンティティ KB 混入（別記事の KB カードを注入し教師 JSON は本文忠実を維持）: `5〜10%`（目標 7.5%）
- **H14 循環汚染防止**: `article_kb_provenance` (`reverted_at IS NULL`) の KB 補完列は gold 除外（現在 0 件）。
- **学習ハイパラ**: RunPod `NVIDIA H200` 上で `google/gemma-4-26B-A4B-it` に対し `s27` と同一の LoRA 構成（`rank=32, scale=10.0, num_layers=30, router=False, lr=2e-5, lr_end=2e-6, accum=4, max_seq=13200`, `warmup=25`, `epochs=1.5` または `2.0` — 規模に応じた十分な更新数 `~400 updates`）、手元 `merge_adapter.py --check` → `ollama create kuebiko-sft:s28_mini --quantize int8`（`int4` 禁止）。

### 2.2 評価腕 & 標本（Split 1: `2026-12-01` 〜 `2026-12-05` のみ）
- **比較腕**:
  1. **`s27_legacy`**: 現行本番 `kuebiko-sft:s27det28c` + 現行 v1 旧プロンプト（KB なし）
  2. **`s28_mini_none`**: `kuebiko-sft:s28_mini` + `five_slot`（KB なし）
  3. **`s28_mini_inline`**: `kuebiko-sft:s28_mini` + `five_slot` + `kb_placement="inline"`（本番想定腕）
- **評価標本 (`data/eval/wf_s28_mini/dev_samples.json`)**:
  - `severity_axes`: 正例 60 記事（うち実 KB ヒット優先 40+）＋本文優先反例 40 記事（完全非重複）
  - `judgment_classifier`: 同一 60 記事＋本文優先反例 40 記事
  - `pir_llm_judge`: 実 `(article, SIR)` ペア 60 件（同一 SIR グループ連続投入で KV キャッシュ効果も計測）＋反例 20 件

### 2.3 事前固定の合格基準（実内容監査＋Opus 二重盲検必須）
1. **Prefill 削減**: 連続投入時の `prompt_eval_ms`（正規化）が `s27_legacy` 比で明確に短縮（目標: `severity_axes` / `pir_llm_judge` で **`-40%` 以上**、`judgment_classifier` で 5-Slot 構造維持・劣化なし）。
2. **JSON / スキーマ健全性**: `parse_fail`・スキーマ逸脱純増 **0 件**。
3. **本文優先反例耐性**: `s28_mini_inline` の反例 40+ 件における誤追従率 **`<= 10%`（耐性 `>= 90%`）**。
4. **品質・幻覚**: 実内容 Before/After 監査 (`data/eval/wf_s28_mini/content_audit.md`) および Opus 盲検で、`s28_mini_inline` が `s27_legacy` と同等以上（特に KB 付与記事の `target`/`i_infra`/`victim_size` や `pir` 判定で純改善）、かつ KB 由来の幻覚純増 **0 件**。
5. **不合格時の扱い**: `inline` で反例耐性 `< 90%` または重大品質劣化が出た場合は `WF-3-01c` へ進まず、原因（反例比率・Slot 4 文言・エポック数等）を実内容から特定して修正再試験する。

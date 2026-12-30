# 全体 LLM ワークフロー・プロンプト適正化設計（`workflow_prompt_optimization`）

> 作成日: 2026-12-30（Rev 4: 「既存プロンプト管理の枠組みに縛られないあるべき姿（To-Be）」へ全面再設計・Claude Opus R1/R2 全指摘反映済）
> 対象: kuebiko の全 35 稼働 LLM ステップ（＋退役済 2 ステップの棚卸し）
> 関連設計: [local_kb_world_knowledge](../local_kb_world_knowledge/README.md)（Stage 1 稼働中・Stage 2 次期 SFT 統合）、[coherence_1227](../coherence_1227/README.md)（〜12/31 観測継続中）

---

## 1. 基本思想：既存枠組みの継ぎ足しをやめ、「あるべき姿（To-Be）」から逆算する

現行 kuebiko のプロンプト・ワークフローは機能追加の積み重ねにより、**5 種類のバラバラなプロンプト管理方式**（`field_rubric` / `block` 10 本 / `python_block` 3 本 / 生 `.j2` 7 本 / インライン f-string 10 本超）と、**14 本の旧 `legacy .j2` 互換契約・正規表現逆パーサ・無言スライス** が絡み合い、以下の構造的歪みを生んでいる：

1. **情報欠落・出力切断の散在**: `pir_spotlight` の 55.4%（260/469 件）が 30 件足切り＋`summary[:300]` 二重無言切断、`event_news` 大型事象（最大 184 記事）の足切り、`discrepancy_check` の 1,800 字可視性不整合、`assistant_chat` の JSON 途中切断、出力 `hit_cap`（`article_summary` 131 件・`event_news` 39 件・`deep_dive` 2/10 件）。
2. **KV Prefix Cache 破壊**: `article_summary` の 14.8k 字 rubric・`severity_axes` の 3.3k 字 rubric が可変記事の後ろにあり、`pir_spotlight` は先頭 18 行目の `stage` 名で 3 段階間の 12k tok キャッシュを毎回破壊している。
3. **Train / Serve Skew と配線バグ**: 教師生成スクリプトと本番が別々にプロンプトを組み立てており、`synthesis_detect` で `s27` 学習済の `[task: detect_claim]` 配線漏れや 500 記事分の `active_titles` 一括投入（p50 31k tok）が発生している。

### あるべき姿（To-Be）の 3 本柱

既存の 5 方式や 2026-08 時代の `legacy .j2` 互換に引きずられず、**ゼロベースのあるべき姿** を次の 3 本柱で定義し、現行（As-Is）から段階的に移行して旧資産を完全退役させる（AGENTS.md §7）：

1. **単一の 5-Slot `PromptEnvelope` + `AssembledPrompt`（全 35 ステップ統一契約）**:
   - すべてのプロンプトを **Slot 0（タスク印）→ Slot 1（静的ポリシー・スキーマ［DB 編集面］）→ Slot 2（バッチ/段階内共有文脈）→ Slot 3（無害化済データ L0/L1/L2＋終端記号）→ Slot 4（可変設問/段階指示/検証済 KB 参照）** の単調構造へ統一する。
   - **例外が消える**: これまで個別扱いだったプローブ系（`geo_rescue_judge`・`pair_probe_v3`・`pir_focus_claim_judge`）も `pir_spotlight` 3 段階も、**「共通データを Slot 2、変動する設問/段階を Slot 4」** に置くだけで KV Prefix Cache 最大化が構造的に自動達成される。
   - 組立結果 **`AssembledPrompt`** が `system`/`user`・接地検証用 **`sources`（`IndexedSource.shown_text` 正）**・**`budget`（`BudgetReport`）**・**`prompt_sha`/`prompt_ref`** を不可分に保持し、正規表現逆パーサや可視性不整合・計測漏れを構造的に根絶する。
2. **タスクの本質に基づく 4 つの標準ワークフローパターン（2 層分離）**:
   - 下回りの「表現・予算・無害化・接地・KB 配置（`PromptEnvelope`）」は横断共通化し、上回りの「絞り込み方・LLM の呼び方」はタスク特性に応じて **① Single-Shot / ② Multi-Probe over Shared Data / ③ Bounded Selection → Substantive Generation / ④ Pre-Decomposed Clustering** の 4 パターンへ明確に整理する。
3. **本番・SFT 教師の完全同一ビルダー（Zero Train/Serve Skew）＆旧管理層の完全退役**:
   - 次期 SFT（`s28` / `n22`）の教師生成は本番と**同一の `assemble_prompt()`** を直接呼ぶ。移行完了後、旧 3 種コンポーザ・14 本の `legacy .j2`・14 本の `*_COMPOSER` 旗・正規表現逆パーサを AGENTS.md §7 の 10 項目手順で完全削除する。

---

## 2. 現実的な効果目標（算術整合済）

- **品質・情報欠落の解消**: `pir_spotlight` 30 件足切り＆300 字切断解消、`discrepancy_check` 1,800 字外差異の可視化、`synthesis_detect` 重複開設抑止＆`[task: detect_claim]` 正常化、大型 `event_news` 安全カバレッジ選抜、`digest_deep_dive` 出力 `hit_cap` 0 化。
- **GPU 効率（Opus H-1 / R-5 算術整理）**: 月間総 GPU 約 14,860 分のうち対象 prefill は約 6.4〜7.5%（953〜1,115 分）。本計画の目標は **対象 `STATIC_FIRST` ステップ合計 prefill `-40〜70%`（総 GPU `-2.6〜5.3%`、約 380〜780 分/月削減）** と明記し、decode・呼出回数削減（総 GPU の 40% を占める `event_news` 再生成抑止・翻訳最適化等）は別テーマとして切り分ける。

---

## 3. As-Is → To-Be 段階移行ロードマップ

| Phase / Wave | 位置づけ | 時期・制約 | 主な内容 |
|---|---|---|---|
| **事前計測** (`WF-P`) | 前提実測 3 件（GPU <15 分） | 空き枠（ジョブ非スキップ）or 2027-01-01+ | `WF-P01`: MLX キャッシュ保持方式実測、`WF-P02`: KB 後置独立ブロック予備実験（`KB-V07p3`）、`WF-P03`: logprob A/A 揺れ基準 |
| **Wave 0a** | 100% バイト不変の即効修正 | **今すぐ着手可**（GPU 0） | `pir_focus_claim_judge` ループ反転、`pir_llm_judge` ローテーション付 PIR グループ化、3 step `max_tokens` 明示、未使用クエリ・退役 shim 掃除 |
| **Wave 1** | **To-Be 共通基盤 (`PromptEnvelope`) 新設＋計測接続** | **今すぐ着手可**（既定挙動不変・GPU 0） | `text_budget.py`（切断＋`prompt_budget_log`＋記録のみ `hit_cap`＋M3 監視）、`citation_contract.py`（無害化後 `shown_text` 正）、`article_views.py`（L0 `<ref: N>` / L1・L2 `[N]`）、`src/prompts/envelope.py`（5-Slot `PromptEnvelope` + `AssembledPrompt`）、`fact_card.py::attach_fact_card` 統合 |
| **Wave 0b** | **To-Be 先行パイロット（非 SFT `dialog` 4 step）** | **旗つき・2027-01-01 以降有効化** | `assistant_chat`・`pir_compile`・`selector_proposal`・`precise_search` を **最初の完全 `PromptEnvelope` 移行ステップ** として実装・検証（valid JSON クリップ・200 アクター一致・基準記事つき分割 rerank） |
| **Wave 2** | **タスク固有ワークフロー適正化（6 系統）** | **全旗つき・2027-01-01 以降・事前登録評価** | `discrepancy_check` 窓抜粋＋`shown_text` 照合、`synthesis_detect` 較正絞込＋`DETECT_CLAIM_WRITE` 2×2、`pir_spotlight` 事象集約＋決定論的多様性選抜＋有界 L1 (16k)、大型 `event_news` 安全カバレッジ選抜、`digest_deep_dive` `hit_cap` 0 化→予算拡張、長文単一記事 L2 |
| **Wave 3** | **全 S/N ステップの To-Be 完全移行（`s28` → 7 プローブ → 9 ML → `n22`）＆旧資産退役** | **Wave 2 確定後・厳格 6 段階直列** | `assemble_prompt()` から `s28`/`n22` 教師を直接生成（5-Slot 統一＋`WF-P02` 確定 KB＋`importance` 圧縮独立腕）→ 一括リリース版切替 → 7 日監視 → **旧 5 方式・14 本 `legacy .j2`・14 本 `*_COMPOSER`・正規表現逆パーサ・旧モデルを 10 項目完全削除** |

---

## 4. 文書一覧

1. [01_step_inventory_and_baseline.md](01_step_inventory_and_baseline.md) — 全 35 稼働 LLM ステップ（＋退役 2）の完全棚卸しと 30 日本番ベースライン実測
2. [02_requirements_and_architecture.md](02_requirements_and_architecture.md) — **あるべき姿（To-Be）アーキテクチャ**：5-Slot `PromptEnvelope`・`AssembledPrompt`・4 ワークフローパターン・旧プロンプト管理層の退役方針
3. [02b_scope_matrix_and_system_interfaces.md](02b_scope_matrix_and_system_interfaces.md) — **全 35 ステップ To-Be 適用範囲マトリクス・全体フローとの 8 連接要領・Python インターフェース完全仕様**
4. [03_detail_common_layer_and_wave0.md](03_detail_common_layer_and_wave0.md) — 事前計測 `WF-P`・Wave 0a/0b・Wave 1（`PromptEnvelope` を含む共通基盤 5 モジュール）の詳細設計
5. [04_detail_task_workflows_and_sft.md](04_detail_task_workflows_and_sft.md) — Wave 2（タスク固有 6 系統）と Wave 3（単一 SSoT 表・6 段階直列 SFT/ML・旧資産退役計画）の詳細設計
6. [05_verification_and_worklist.md](05_verification_and_worklist.md) — 事前登録検証計画（`WF-P01`〜`P03`, `WF-V00`〜`WF-V08`）と 1 行＝1 コミットの完全作業一覧

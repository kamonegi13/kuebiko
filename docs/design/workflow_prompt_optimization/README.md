# 全体 LLM ワークフロー・プロンプト適正化設計（`workflow_prompt_optimization`）

> 作成日: 2026-12-30（**Rev 6 — 実コード突合監査完了・1 行＝1 コミット実装可能確定版**: Claude Opus 独立レビュー R1/R2/Rev4/Rev5 全件＋実コード全ファイル・自動関門［`test_size_ratchet.py`・`test_data_registry.py`・`test_runtime_flags_registry.py`・`test_write_policy.py`・`test_prompts_referenced.py`・`test_schema_parity.py`］突合監査の全 C-1〜C-5 / H-1〜H-7 / M-1〜M-9 反映済）
> 対象: kuebiko の全 35 稼働 LLM ステップ（サブプロンプト含む全 `prompt_id` 網羅）
> 関連設計: [local_kb_world_knowledge](../local_kb_world_knowledge/README.md)（Stage 1 稼働中・Stage 2 次期 SFT 統合）、[coherence_1227](../coherence_1227/README.md)（〜12/31 観測継続中）

---

## 1. 基本思想：既存枠組みの継ぎ足しをやめ、「あるべき姿（To-Be）」から逆算する

現行 kuebiko のプロンプト・ワークフローは、**5 種類のバラバラなプロンプト管理方式**（`field_rubric` 1 本 / `block` 10 本 / `python_block` 3 本 / `registry.py` 非管理の生 `.j2` **13 本** / インライン f-string 10 本超）と旧互換契約（10 本 `legacy .j2` ＋ 10 本 `*_skeleton.j2` ＋ 3 本 `_build_prompt_legacy` ＋ 14 本 `*_COMPOSER` 旗 ＋ 正規表現逆パーサ）が絡み合い、情報欠落・KV キャッシュ破壊・Train/Serve Skew を生んでいる。

本書は **ゼロベースのあるべき姿（To-Be）** を次の 4 本柱で定義し、非 SFT `gemma4:26b` 先行評価（`WF-G`）と `s28` 小規模試験学習で高額投資前に設計の妥当性を確かめた上で段階移行し、旧資産を完全退役させる：

1. **単一の 5-Slot `PromptEnvelope` + `DataBlock` 統合 + `AssembledPrompt`（`prompt_id` キーで全 35 ステップ・全サブプロンプトを完全包含）**:
   - `EnvelopeSpec` は `step` ではなく **`prompt_id: str`** を主キー（`step: Step` は多対一属性）とし、複数プロンプトを持つステップ（`ledger_ach_aux` 4 本、`synthesis_narrative` 4 本、`article_translate` 2 本、`assistant_chat` 2 本、`precise_search` 2 本 等）を漏れなく表現する（C-2）。
   - 全プロンプトを **Slot 0（タスク印）→ Slot 1（静的ポリシー［DB 編集面］）→ Slot 2（共有 `DataBlock` 群）→ Slot 3（可変 `DataBlock` 群＋`END_DATA_MARKER`）→ Slot 4（KB 事実 → 設問/段階指示の固定順）** へ統一する。
   - 接地検証用 `sources`（引用 `[N]`）および番号なし `evidence_texts`（KB 対象全 6 ステップ必須）は **`DataBlock` から自動導出**し、Slot 2・Slot 3 の双方を同一契約で無害化（行頭 `[N]`/`##`/`---`/`<ref: N>`/`END_DATA_MARKER`/`[task:`・チャット制御トークン）する。
   - 変更不要なステップには `layout="verbatim"`（`verbatim_segments` 任意順連結＋DB v2 ポリシー読込対応）を設け、全プロンプトを `PromptEnvelope` 傘下へ収めた後（`WF-3-00`）で旧管理層を安全に退役させる。
2. **`InputBudget`（組立時）と `CallOutcome`（呼出後）の分離＆`call_id` 結合**:
   - `assemble_prompt()` は副作用のない純関数とし、`budget_scope(InputBudget)` ContextVar 経由で `ProvenanceClient`（`generate` と `generate_structured` 双方で `watch_truncation()` 適用）が呼出ごとの `call_id`（UUID）を発行し、`prompt_budget_log`・`llm_usage`（再試行考慮 1:N・NULL 許容）・`generation_inputs` を結合記録する。
   - **800 行ラチェット関門 (`test_size_ratchet.py`) 遵守**: `pg_schema.py`・`schema_sql.py`・`model_tiers.py`・`runner.py`・`stateful.py`・`generator.py` 等の既存長大ファイルを膨らませず、新規 DDL・選抜・ヘルパは必ず専用モジュール（`src/storage/prompt_budget_schema.py`, `src/storage/repo_prompt_budget.py`, `src/spotlight/selection.py`, `src/eventnews/coverage_select.py` 等）へ分離する。
3. **非 SFT `gemma4:26b` 先行評価束（`WF-G`）＋ 3 値判定 ＋ `s28` 小規模試験学習**:
   - ローカル常駐の非 SFT `gemma4:26b` で `{gemma, s27/n21b} × {As-Is, To-Be}` の切り分け（`WF-G`: G0〜G4、Spotlight には **Opus 選抜＋L1** の上限ベンチマークを含む）を行い、Wave 2 の判定を **「採用／Wave 3 へ持越し／棄却」の 3 値** にする。
   - 本学習（~75 GPU 時間＋全 9 ML 再学習）の前に 3 ステップ限定の **`s28` 小規模試験学習** を挟む。
4. **`build_envelope(prompt_id, inputs, as_of, release_id)` の本番・教師完全共有＆`release_manifest` 原子切替**:
   - `WF-3-00c`（`release_manifest` 読取り先行・既定 v1）→ `WF-3-00b`（`app_config_versions.schema_version=1/2` 併存・UI/API/週次統治対応・JSON `{...}` を誤拒否しない変数検査）の正しい依存順で移行し、7 日監視完了後に旧資産を 10 項目削除する。

---

## 2. 現実的な効果目標（算術整合済・呼出正規化）

- **GPU 効率**: 対象 `STATIC_FIRST` ステップ合計の prefill は月間約 953〜1,115 分（総 GPU 14,860 分の 6.4〜7.5%）。主指標は **「対象ステップ合計の 1,000 入力トークン／呼出あたり prefill 時間 `-40〜70%`」**（`WF-P01` でキャッシュ保持可の場合。保持不可時は `WF-3-08a2` でバッチ順変更を同時適用、未適用時参考値 `-10〜20%`）。総 GPU 時間換算（参考値）は **`-2.6〜5.3%`**。decode・呼出回数削減は別テーマへ切り分ける。

---

## 3. 段階移行ロードマップ（DAG 順完全整合）

| 束 | 位置づけ | 時期・前提 | 主な内容 |
|---|---|---|---|
| **WF-P** | 前提実測 2 件（GPU <10 分） | 2027-01-01+（またはジョブ非スキップ空き枠） | `WF-P01`: `s27` MLX キャッシュ保持方式、`WF-P03`: logprob A/A 揺れ基準 |
| **WF-0a** | ゼロリスク即効最適化 | コード実装は今すぐ可、配備は 2027-01-01+ | `pir_focus_claim_judge` ループ反転（本番既定 `_shadow_claim_gate`＋`_score_claim_sentences` 両対応・skip なし）、`pir_llm_judge` ローテーション付 PIR グループ化、3 step `max_tokens` 明示（`ProvenanceClient` 経由テスト）、未使用 `fetch_published` 呼出削除（※ `SemanticGateScopeProvider` は 4 本番参照あり削除対象外） |
| **WF-1** | **To-Be 共通基盤 5 モジュール新設＋計測接続** | **今すぐ着手可**（100% 既定挙動不変・GPU 0） | `text_budget.py`、`prompt_budget_schema.py`＋`repo_prompt_budget.py`＋`src/ops/monitors/prompt_budget.py`（`finding_runner.py::MONITORS` 登録）＋`budget_scope`/`call_id`、`citation_contract.py`、`article_views.py`、`envelope.py`（`prompt_id` キー＋`verbatim_segments`）、明示 10 ステップ計測接続 |
| **WF-0b** | **To-Be 先行完全移行（非 SFT `dialog` 4 step / 6 prompt）** | 2027-01-01+（`gemma4:26b` 本評価） | `assistant_chat`（plan+answer 2 本・全 6 ツール配列キー対応）、`pir_compile`（Slot 2 全 200 アクター）、`selector_proposal`、`precise_search`（`planner`+`reranker`・1-based→0-based 変換・20×3→上位 24 最終 rerank） |
| **WF-2 実装 → WF-G → WF-2 評価** | **タスク固有適正化（実装 → `gemma4:26b` 診断 `WF-G` → 本番 3 値評価）** | 2027-01-01+ | `discrepancy_check`（`EVENTNEWS_CONFLICT_ROWS=1` 明記・1,800 字維持＋最大 3 窓）、`synthesis_detect`/`detect_claim_write`（較正＋210+ クラスタ 2×2）、`pir_spotlight`（`src/spotlight/selection.py` 事象集約＋多様性選抜＋有界 L1 16k＋`.j2` `[:300]` 解除）、大型 `event_news`（`src/eventnews/coverage_select.py`＋`preselected` 二重呼出防止）、`digest_deep_dive`（12k `hit_cap` 原因解消→予算拡張）、`adversarial`（`salience`＋`entities_by_sid`）、長文単一記事 L2 |
| **WF-3** | **全プロンプト移行・`s28` 小規模試験→本学習→5+1 プローブ→9 ML→`n22`→原子切替→完全退役** | Wave 2 3 値確定後・**厳格 DAG 順** | `WF-3-00c`（`release_manifest` 読取り先行）→ `WF-3-00`（残り全プロンプト `verbatim` 移行）→ `WF-3-00b`（DB v1/v2 併存・UI/API/統治対応）→ `build_envelope()`＋golden → `s28` 3 step 小規模試験 → `B1/B2`＋dev 勝者 → `C` → `WF-V06`（全 S 非劣性）→ プローブ再較正（`config/models/probe_thresholds.json` 実 5 S ステップ＋`calibrate_probes.py` 復元）→ 9 ML 再学習（`WF-V06b`）→ `n22` 学習＆`WF-V07`（全 N 非劣性）→ `release_manifest` 一括切替（バージョン別 ML 配置含む）→ 7 日監視（`WF-V08`）→ 旧資産 10 項目完全退役 |

---

## 4. 文書一覧

1. [01_step_inventory_and_baseline.md](01_step_inventory_and_baseline.md) — 全 35 稼働 LLM ステップ（＋退役 2）の完全棚卸しと 30 日本番ベースライン実測
2. [02_requirements_and_architecture.md](02_requirements_and_architecture.md) — あるべき姿（To-Be）アーキテクチャ：5-Slot `PromptEnvelope`・`DataBlock`・`EvidenceText`・4 パターン・非 SFT `WF-G` の位置づけ
3. [02b_scope_matrix_and_system_interfaces.md](02b_scope_matrix_and_system_interfaces.md) — 全 35 ステップ（全 `prompt_id`）To-Be マトリクス・全体フロー 8 連接要領・Python インターフェース完全仕様
4. [03_detail_common_layer_and_wave0.md](03_detail_common_layer_and_wave0.md) — 事前計測 `WF-P`・非 SFT 検証束 `WF-G`・Wave 0a/0b・Wave 1 共通基盤 5 モジュール詳細設計
5. [04_detail_task_workflows_and_sft.md](04_detail_task_workflows_and_sft.md) — Wave 2（タスク固有 6 系統の実装契約）と Wave 3（単一 SSoT 表・厳格直列 SFT/ML・DB/UI/統治・`release_manifest`・退役計画）詳細設計
6. [05_verification_and_worklist.md](05_verification_and_worklist.md) — 事前登録検証計画（`WF-P`, `WF-G`, `WF-V00`〜`V08`）と **厳格 1 行＝1 コミット・実コード検証済の完全作業一覧**

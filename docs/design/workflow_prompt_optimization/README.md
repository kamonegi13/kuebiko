# 全体 LLM ワークフロー・プロンプト適正化設計（`workflow_prompt_optimization`）

> 作成日: 2026-12-30（**Rev 5**: To-Be 5-Slot `PromptEnvelope` 基準・Claude Opus 独立レビュー R1/R2/Rev4 全件［H-1〜H-12 / M-1〜M-13 / Low 9 件］反映・**非 SFT `gemma4:26b` 先行評価束 `WF-G`＋`s28` 小規模試験学習**統合済）
> 対象: kuebiko の全 35 稼働 LLM ステップ（＋退役済 2 ステップの棚卸し）
> 関連設計: [local_kb_world_knowledge](../local_kb_world_knowledge/README.md)（Stage 1 稼働中・Stage 2 次期 SFT 統合）、[coherence_1227](../coherence_1227/README.md)（〜12/31 観測継続中）

---

## 1. 基本思想：既存枠組みの継ぎ足しをやめ、「あるべき姿（To-Be）」から逆算する

現行 kuebiko のプロンプト・ワークフローは、**5 種類のバラバラなプロンプト管理方式**（`field_rubric` 1 本 / `block` 10 本 / `python_block` 3 本 / 生 `.j2` 7 本 / インライン f-string 10 本超）と旧互換契約（10 本の `legacy .j2` ＋ 3 本の `_build_prompt_legacy` ＋ 14 本の `*_COMPOSER` 旗 ＋ 正規表現逆パーサ）が絡み合い、情報欠落・KV キャッシュ破壊・Train/Serve Skew を生んでいる。

本書は **ゼロベースのあるべき姿（To-Be）** を次の 4 本柱で定義し、非 SFT `gemma4:26b` 先行評価（`WF-G`）と `s28` 小規模試験学習で高額投資前に設計の妥当性を確かめた上で段階移行し、旧資産を完全退役させる：

1. **単一の 5-Slot `PromptEnvelope` + `DataBlock` 統合 + `AssembledPrompt`（全 35 ステップ統一契約）**:
   - 全ステップを **Slot 0（タスク印）→ Slot 1（静的ポリシー［DB 編集面］）→ Slot 2（共有 `DataBlock` 群）→ Slot 3（可変 `DataBlock` 群＋`END_DATA_MARKER`）→ Slot 4（KB 事実 → 設問/段階指示の固定順）** へ統一する。
   - 接地検証用 `sources`（引用 `[N]`）および番号なし `evidence_texts`（KB 対象全 6 ステップ用、H-12）は **`DataBlock` から自動導出**し、Slot 2・Slot 3 の双方を同一契約で無害化（行頭 `[N]`/`##`/`---`/`<ref: N>`/`END_DATA_MARKER`/`[task:`・チャット制御トークン）する（H-2）。
   - 変更不要な 16 ステップにも `layout="verbatim"` モードを設け、全 35 ステップを `PromptEnvelope` 傘下へ収めた後（`WF-3-00`）で旧管理層を安全に退役させる（H-1）。
2. **`InputBudget`（組立時）と `CallOutcome`（呼出後）の分離＆`call_id` 1:1 結合（H-4）**:
   - `assemble_prompt()` は副作用のない純関数とし、`call_id` をキーに `prompt_budget_log`・`llm_usage`・`generation_inputs` を 1:1 結合する。`prompt_sha` はタスク印付与後の実送信直前に計算する。
3. **非 SFT `gemma4:26b` 先行評価束（`WF-G`）＋ 3 値判定 ＋ `s28` 小規模試験学習**:
   - 現行 `s27`/`n21b` だけで評価すると「設計不良」と「SFT 分布外劣化」が区別できない。ローカル常駐の非 SFT `gemma4:26b` で `{gemma, s27/n21b} × {As-Is, To-Be}` の切り分け（`WF-G`: G0〜G4、Spotlight には **Opus 選抜＋L1** の上限ベンチマークを含む）を行い、Wave 2 の判定を **「採用／Wave 3 へ持越し／棄却」の 3 値** にする（H-8）。
   - 本学習（75 GPU 時間＋全 ML 再学習）の前に 3 ステップ限定の **`s28` 小規模試験学習** を挟み、「SFT 後も 5-Slot 配置と KB の効果が残るか」を確定させる。
4. **`build_envelope(step, inputs, as_of, release_id)` の本番・教師完全共有＆一括 `release_manifest` 運用（H-3・H-5・H-10）**:
   - 選抜・整形・DB Policy 版解決まで含めた `build_envelope()` を本番と `scripts/training/` で共有し、`generation_inputs` 再生バイト一致テストで Zero Train/Serve Skew を機械保証する。
   - `release_manifest` によりモデル・DB Policy 版・旗・9 ML モデル・7 プローブ閾値・KB 旗を原子的に切替・復旧する。

---

## 2. 現実的な効果目標（算術整合済・呼出正規化）

- **GPU 効率（Opus H-1 / R-5 / H-11 / M-9）**:
  - 対象 `STATIC_FIRST` ステップ合計の prefill は月間約 953〜1,115 分（総 GPU 14,860 分の 6.4〜7.5%）。
  - 主指標は日次記事量変動の影響を受けない **「対象ステップ合計の 1,000 入力トークンあたり／呼出あたり prefill 時間 `-40〜70%`」**（`WF-P01` でキャッシュ保持可の場合。保持不可で `WF-2-14` バッチ順変更を行わない場合の参考値は `-10〜20%`）。
  - 総 GPU 時間換算（参考値）は **`-2.6〜5.3%`**（約 380〜780 分/月削減）。decode・呼出回数削減（`event_news` 再生成抑止・翻訳最適化等）は別テーマとして切り分ける。

---

## 3. As-Is → To-Be 段階移行ロードマップ

| 束 | 位置づけ | 時期・前提 | 主な内容 |
|---|---|---|---|
| **WF-P** | 前提実測 2 件（GPU <10 分） | 2027-01-01 以降（またはジョブ非スキップ空き枠） | `WF-P01`: `s27`/`n21b` 自身の MLX キャッシュ保持方式実測、`WF-P03`: logprob A/A 揺れ基準（旧 `WF-P02` は 5-Slot 比較の `WF-G2` へ統合、H-7） |
| **WF-0a** | ゼロリスク即効修正（実装は今すぐ、配備は 1/1 以降安全） | GPU 0 | `pir_focus_claim_judge` ループ反転、`pir_llm_judge` ローテーション付 PIR グループ化（`yday + hour`）、3 step `max_tokens` 明示、未使用クエリ・退役 shim 掃除 |
| **WF-1** | **To-Be 共通基盤 5 モジュール新設＋計測接続** | **今すぐ着手可**（100% 既定挙動不変・GPU 0） | `text_budget.py`（`InputBudget`/`CallOutcome` 分離・`call_id` 結合・`prompt_budget_log`・記録のみ `hit_cap`）、`citation_contract.py`（`DataBlock` 自動導出・`EvidenceText`・制御トークン含む無害化・`END_DATA_MARKER` 統一）、`article_views.py`、`envelope.py`（5-Slot + `verbatim` + `EnvelopeSpec`）、`fact_card.py::attach_fact_card`（To-Be `prefix` 禁止・`KB→設問` 順） |
| **WF-0b** | **To-Be 先行完全移行（非 SFT `dialog` 4 step）** | 2027-01-01 以降（`gemma4:26b` 本番直接評価） | `assistant_chat`・`pir_compile`（Slot 1 規則 / Slot 2 200 アクター語彙）・`selector_proposal`・`precise_search`（1-based 統一・基準記事つき分割 rerank）。Envelope 移行と機能修正の旗を分離（M-7） |
| **WF-G** | **非 SFT `gemma4:26b` 設計検証束（G0〜G4）** | `WF-1-04` 後、`WF-2` 評価前 | **設計不良 vs SFT 分布外の切り分け専用**（本番合格代替には使わない）：G0 決定論的被覆（GPU 0）・G1 5-Slot 配置・G2 5-Slot 上 KB 配置（なし/枠内/後置・反例 40 件+）・G3 Spotlight（現行/決定論/LLM/**Opus 上限**）・G4 `event_news` 選抜 |
| **WF-2** | **タスク固有ワークフロー適正化（3 値判定）** | 2027-01-01 以降・`WF-G` 結果併用 | `discrepancy_check`（1,800 字維持＋最大 3 窓上限 3,600 字）、`synthesis_detect`（210 クラスタ+ 2×2 評価）、`pir_spotlight`（事象集約＋決定論的選抜＋有界 L1 16k）、大型 `event_news`、`digest_deep_dive`（`OUTPUT_CAP_STRICT_RETRY` ステップ別 allowlist → 予算拡張）、長文単一記事 L2、（`WF-P01` 結果次第で条件付き `WF-2-14` バッチ順変更） |
| **WF-3** | **全 35 ステップ移行・`s28` 小規模試験→本学習→7 プローブ→9 ML→`n22`→原子切替→完全退役** | Wave 2 3 値確定後 | `WF-3-00`（残り 16 ステップ `verbatim` 移行）→ `WF-3-00b`（DB `config_store` 移行・UI 編集・変数禁止・週次統治ジョブ・`trained_policy_sha` 警告）→ `s28` 3 step 小規模試験 → `B1/B2` 学習＆dev 勝者選択 → `C` 学習 → `WF-V06`（全 S ステップ非劣性含む）→ 7 プローブ再較正 → 9 ML 再学習（`WF-V06b`）→ `n22` 学習＆`WF-V07`（全 N 非劣性含む）→ `release_manifest` 実装＆一括切替 → 7 日監視（`WF-V08`）→ 旧 5 方式・旧 `.j2`・逆パーサ 10 項目完全退役 |

---

## 4. 文書一覧

1. [01_step_inventory_and_baseline.md](01_step_inventory_and_baseline.md) — 全 35 稼働 LLM ステップ（＋退役 2）の完全棚卸しと 30 日本番ベースライン実測
2. [02_requirements_and_architecture.md](02_requirements_and_architecture.md) — あるべき姿（To-Be）アーキテクチャ：5-Slot `PromptEnvelope`・`DataBlock`・`EvidenceText`・4 パターン・非 SFT `WF-G` の位置づけ
3. [02b_scope_matrix_and_system_interfaces.md](02b_scope_matrix_and_system_interfaces.md) — 全 35 ステップ To-Be マトリクス・全体フロー 8 連接要領（UI/DB 移行・`release_manifest` 含む）・Python インターフェース完全仕様
4. [03_detail_common_layer_and_wave0.md](03_detail_common_layer_and_wave0.md) — 事前計測 `WF-P`・非 SFT 検証束 `WF-G`・Wave 0a/0b・Wave 1 共通基盤 5 モジュール詳細設計
5. [04_detail_task_workflows_and_sft.md](04_detail_task_workflows_and_sft.md) — Wave 2（3 値判定・タスク固有 6 系統＋条件付き `WF-2-14`）と Wave 3（単一 SSoT 表・`s28` 小規模試験→本学習→7 プローブ→9 ML→`n22`→旧資産退役）詳細設計
6. [05_verification_and_worklist.md](05_verification_and_worklist.md) — 事前登録検証計画（`WF-P`, `WF-G`, `WF-V00`〜`V08`、全ステップ非劣性表・統計修正済）と厳格 1 行＝1 コミットの完全作業一覧

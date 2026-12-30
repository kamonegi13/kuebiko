# 02. 要件定義 & あるべき姿（To-Be）アーキテクチャ

> 前提: [01_step_inventory_and_baseline.md](01_step_inventory_and_baseline.md)（Rev 6: 実コード突合監査 C-1〜C-5 / H-1〜H-7 / M-1〜M-9 全件反映済）。

---

## 1. なぜ既存の枠組み（5 方式混在）を前提にすべきでないか

現行の `src/prompts/` および各呼び出し側には、歴史的経緯で **5 種類のプロンプト管理方式** が併存している：
1. `field_rubric`（`summarizer_composer.py` 1 本：記事本文を先頭 400 字目に埋め、14.8k rubric を後ろに置く構造）
2. `block`（10 本の Jinja skeleton ＋ DB YAML blocks ＋ **10 本の凍結 `legacy .j2`** ＋ 10 本の `*_COMPOSER` 旗）
3. `python_block`（3 本の動的 Python 合成 ＋ **3 本の `_build_prompt_legacy`** ＋ 3 本の `*_COMPOSER` 旗）
4. `registry.py` 非管理の **生 `.j2` 13 本**（`weekly_recap_v3`, `discrepancy_check`, `refine_v7`, `refine_v8`, `refine_v9_slim`, `pir_spotlight_staged_v7`, `claim_direction_rewrite`, `claim_rewrite`, `detect_cluster_claim`, `detect_ml_select`, `overall_assessment`, `render_patterns`, `render_v9`。他に共通 `_persona.j2` / `_persona_local.j2`）
5. インライン Python f-string（`severity_axes.py`, `pir/llm_judge.py`, `pair_judge.py`, `assistant/orchestrator.py`, `pir/compiler.py`, `search/planner.py`, `search/reranker.py` 等 10 本超）

本書では、**「最初に理想の最終形（To-Be）を 1 つ定義し、全 `prompt_id`（全 35 ステップ＋全サブプロンプト）を `PromptEnvelope` 傘下へ収めた後、旧 5 方式・11 本 `legacy .j2`・10 本 `*_skeleton.j2`・3 本 `_build_prompt_legacy`・生 `.j2` 13 本・14 本 `*_COMPOSER`・Wave 0b 旧経路/旗・正規表現逆パーサを Wave 3 完了時に完全退役させる」** 方針を採る（B-6・C-2・`test_prompts_referenced.py` 遵守）。

---

## 2. あるべき姿（To-Be）：単一 5-Slot `PromptEnvelope` + `DataBlock` 統合 + `AssembledPrompt`

### 2.1 5-Slot `PromptEnvelope`（全 35 ステップを例外なく表現する単一構造）

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ Slot 0: Task Switch                                                      │
│   [task: <marker>] (TaskPrefixClient が実送信直前に付与・ロール不変)      │
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 1: Policy & Schema（100% 静的・DB config_store で版管理する唯一の面）│
│   Persona + 判定基準・採点ルール・出力スキーマ・Few-shot 例              │
│   ※ 動的変数 ({candidates} 等) の混入を DB 保存時に機械拒否 (H-5)        │
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 2: Shared Context (`tuple[DataBlock, ...]`)                         │
│   バッチ / 段階 / プローブ群で共有する文脈（SIR 定義・語彙・共通記事・    │
│   pir_spotlight の 3 段階共通 18 候補など）。外部テキストはすべて無害化   │
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 3: Variable Data Payload (`tuple[DataBlock, ...]`)                  │
│   毎呼出で変わる外部データ（L0 `<ref: N>` / L1・L2 `[N]` 等）。           │
│   ★ 外部データを含む最後の Slot (Slot 2 または Slot 3) の直後に          │
│     `END_DATA_MARKER` (`<!-- END_DATA -->`) + 1 行の再指示を自動挿入(H-2)│
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 4: Verified KB Reference → Ephemeral Query（順序固定、H-7）          │
│   1. 先に検証済 KB 事実ブロック (`attach_fact_card()`, local: 0, <=300字) │
│      ※ To-Be では `prefix` 禁止。`suffix` vs `inline` は WF-G2+小規模SFT │
│   2. 最後に設問・段階指示 (`events`/`notes`/`outlook`・QW/QC/QD・判定文)  │
│      ※ 前段 LLM 出力を含む場合は非信頼データとして無害化 (H-2)            │
└──────────────────────────────────────────────────────────────────────────┘
```

**Rev 5 で強化した 5 つの構造的不変条件（Opus H-1〜H-5・H-12 反映）**:
1. **`DataBlock` からの `sources` / `evidence_texts` 自動導出（H-2・H-12）**:
   - Slot 2・Slot 3 の外部データはすべて `DataBlock` として渡し、`assemble_prompt()` が **`sources`（引用番号 `[N]` つき）** と **番号なし `evidence_texts`（KB 対象全 6 ステップ必須の元記事根拠テキスト、H-12）** を同一オブジェクトから自動導出する。
   - 無害化対象を拡張し、行頭 `[N]`/`##`/`---` に加え **`<ref: N>`・`END_DATA_MARKER`・`[task:`・Gemma/Chat 制御トークン（`<start_of_turn>`/`<end_of_turn>`/`<|...|>` 等）** を全廃エスケープする（H-2）。
2. **`layout="verbatim"` による全 35 ステップ完全包含（H-1）**:
   - 配置変更しない 16 ステップも `layout="verbatim"`（区切り・終端・無害化を追加せず既存バイト完全一致）で `PromptEnvelope` 傘下へ移管（`WF-3-00`）してから旧管理層を削除する。
3. **`build_envelope(prompt_id, inputs, as_of, release_id)` の本番・教師完全共有（H-3・C-2）**:
   - 連結だけの `assemble_prompt()` ではなく、**選抜・L1/L2 整形・`active_titles`・DB Policy 版解決まで含む `build_envelope()`** をステップ別に定義し、本番と `scripts/training/` の双方がこれを呼ぶ。さらに `generation_inputs` 再生でタスク印・`system`・chat template を含む **最終送信バイト一致 golden test** を `WF-3-01` の合格条件にする。
4. **`InputBudget`（組立時）と `CallOutcome`（呼出後）の厳格分離 & `call_id` 結合（H-4）**:
   - `assemble_prompt()` は DB 書き込みを一切しない純関数とし、`InputBudget` のみを確定する。
   - `ProvenanceClient` 層が呼出単位の `call_id`（UUID、未設定は `NULL` 許容・内部リトライ/`decision_probe.py` による `llm_usage` 1:N 対応）を発行し、タスク印付与後の実送信文字列から `prompt_sha` を計算、応答受信後に `CallOutcome(hit_output_cap, salvage_used)` と合体させて `prompt_budget_log`・`llm_usage`・`generation_inputs` へ記録する（`PROMPT_BUDGET_LOG=0` でテスト・教師生成時は DB 記録を無効化）。
5. **KB 由来事実の次工程汚染防止（H-12）**:
   - `event_news` 等の生成物を後続工程へ再入力する場合、接地照合は元記事の `evidence_texts` まで遡って確認する契約を明記する。

---

## 3. タスク固有層（4 標準パターン）と非 SFT `gemma4:26b` 先行評価（`WF-G`）の位置づけ

下回り（`PromptEnvelope` + `DataBlock` + `AssembledPrompt`）を全 35 ステップで共通化した上で、上回りの処理フローは **P1 (Single-Shot) / P2 (Multi-Probe over Shared Data) / P3 (Bounded Selection → Substantive Generation) / P4 (Pre-Decomposed Clustering)** の 4 パターンへ分離する。

### 3.1 非 SFT `gemma4:26b` 先行評価（束 `WF-G`）の役割と厳格な境界

`s27det28c` / `n21b_sft` だけで新設計を評価すると「設計自体が悪いのか、SFT の分布外劣化なのか」が切り分けられない。そこで、Wave 1 完了後にローカル常駐の非 SFT `gemma4:26b` を用いた **診断・足切り束 `WF-G`（G0〜G4）** を組み込む：

- **使ってよい判断（同一モデル内差分のみ比較）**:
  1. `{gemma4:26b, s27/n21b} × {As-Is, To-Be}` の 2×2 診断による **Wave 2 の 3 値判定（採用 / Wave 3 へ持越し / 棄却）**（H-8）。
  2. 5-Slot 配置（G1）および 5-Slot 上の KB 配置（G2: なし/枠内/後置・反例 40 件+）で明らかに劣る候補の事前足切り（H-7）。
  3. Spotlight 入力設計（G3）で **決定論的選抜＋L1 vs LLM 選抜＋L1 vs Opus 選抜＋L1（上限天井）** を比較し、Opus でも決定論的選抜に勝てなければ `pir_spotlight_select` の教師作成を中止。
  4. `dialog` 4 ステップ（Wave 0b）は本番自体が `gemma4:26b` のため直接の本評価として採用可。
- **絶対に使ってはならない判断（外挿禁止）**:
  - `WF-V01`〜`WF-V08` の合格代替、S/N 枠の本番旗有効化
  - S 枠 5 プローブ（6 設問）閾値・9 ML モデル・特徴量ドリフトの合否判定
  - `s28`/`n22` の prefill 削減率（`WF-P01` は `s27`/`n21b` 自身で計測）・`parse_fail`・`hit_cap`・日本語文体の予測
  - KB 反例耐性 `>= 90%` の最終証明
- **SFT 本学習への橋渡し**: `WF-G` の後いきなり全 75 GPU 時間＋全タスク本学習へ進まず、**3 ステップ限定（`severity_axes`・`judgment_classify`・`pir_llm_judge`）の `s28` 小規模試験学習** を挟み、「SFT 後も 5-Slot 配置と KB の効果が残るか」を実測確認する。

---

## 4. 要件定義（FR / NFR）

### 4.1 機能要件（FR）
- **FR-01（全 35 ステップの `PromptEnvelope` 傘下統一）**: 変更ステップは 5-Slot、維持 16 ステップは `layout="verbatim"` で `PromptEnvelope` へ統一し、全プロンプトに `build_envelope(prompt_id, inputs, as_of, release_id)` を設ける（H-1・H-3・C-2）。
- **FR-02（切断基本処理と段階的記事ビューの分離）**: 切断は `text_budget.py`、整形は `article_views.py`（割当 `<ref: N>` の L0 と引用 `[N]` の有界 L1/L2 を厳格分離）へ集約し、新規生スライスを AST ゲートで禁止。
- **FR-03（`InputBudget`/`CallOutcome` 分離・`call_id` 結合・記録のみ Wave 1）**: 専用テーブル `prompt_budget_log`（30 日自動 purge）へ `call_id` で結合記録し、M3 監視 `prompt_budget_health` は各ステップのジョブ周期（毎時/日次/週次）に応じて記録 0 件を検知する（Low 誤報防止）。Wave 1 は記録のみで挙動不変、`OUTPUT_CAP_STRICT_RETRY` はステップ別 allowlist 旗として Wave 2 へ分離（M-6）。
- **FR-04（`DataBlock` 自動導出 `sources`/`evidence_texts` と制御トークン含む無害化）**: `layout="five_slot"` の Slot 2・Slot 3 双方を `DataBlock` 化し、`END_DATA_MARKER` 一本化・無害化・KB 除外・番号なし `EvidenceText`（全 6 KB ステップ必須）を強制（H-2・H-12）。※`layout="verbatim"`（維持 16 ステップ）は既存バイト完全一致を保つため無害化・区切り追加の対象外（例外明記）。
- **FR-05（DB `config_store`・UI 編集画面・週次統治ジョブの新形式対応、`WF-3-00b`）**: 現行 DB 編集済版を seed で上書きせず自動マイグレーションし、`schema_version` 列・形式跨ぎ `revert` 拒否・保存時変数混入検査・`trained_policy_sha` 不一致警告・週次統治ジョブ対応を実装（H-5）。
- **FR-06（原子 `release_manifest` と旧資産完全退役）**: モデル・DB Policy 版・旗・9 ML モデル・S 枠 5 プローブ（6 設問）閾値・特徴量表（`(article_id, model)` 複合 PK）・KB 旗を 1 つの `release_manifest` で切替・復旧可能にし、新コードの v1 配備＋復旧演習を経てから manifest 切替を行う。7 日監視完了後（`WF-3-10`）に旧 5 方式・11 本 `legacy .j2`・10 本 `*_skeleton.j2`・3 本 `_build_prompt_legacy`・退役対象生 `.j2`・14 本 `*_COMPOSER`・Wave 0b 旧旗/旧経路・逆パーサ・v1 復旧 API を 10 項目削除する（H-10・C-2・B-4〜B-6）。

### 4.2 非機能要件（NFR）
- **NFR-01（現行 SFT 保護・3 値判定）**: 現行 `s27`/`n21b` 学習済みステップの配置変更は Wave 3 とセットのみ。Wave 2 評価は `WF-G` と組み合わせて「採用／Wave 3 へ持越し／棄却」の 3 値で判定する（H-8）。
- **NFR-02（厳格直列 SFT/ML 依存順＋全ステップ非劣性）**: `Wave 2 3 値確定` → `WF-3-00c (release_manifest 読取り)` → `WF-3-00 (全 prompt_id verbatim 移管)` → `WF-3-00b (DB v1/v2 併存・UI/統治)` → `s28 小規模試験` → `s28 B1/B2 学習 → dev 勝者選択 → C 学習 → 未使用窓 A WF-V06（全 S 非劣性含む）` → `config/models/probe_thresholds.json の S 枠 5 プローブ（6 設問）再較正` → `s28 特徴量再生成 (~75 GPU 時間) & 全 9 ML モデル再学習（窓 B WF-V06b）` → `s28 実要約からの n22 教師生成・学習 → 未使用窓 C WF-V07（全 N 非劣性含む）` → `release_manifest 一括切替（条件付きバッチ順変更含む）→ 7 日監視 (WF-V08) → 旧資産退役`。
- **NFR-03（正規化 prefill 目標＋条件付きバッチ順変更）**: 対象ステップ合計の **呼出/1k トークンあたり prefill `-40〜70%`**（`WF-P01` でキャッシュ保持可の場合。保持不可時は `WF-3-08a2` でステップ連続バッチ順変更＋途中再開＋速報遅延上限を同時適用、未実施時参考目標 `-10〜20%`）。総 GPU 時間 `-2.6〜5.3%` は参考値。
- **NFR-04（退役後ロールバック定義）**: 退役前の即時戻しは `release_manifest` 切替、退役後の戻し先は **「旧コンテナイメージ ＋ DB Policy 版 ＋ 旧モデル 1 世代」の組** として明文化する（H-10）。
- **NFR-05（インジェクション緩和・`local:` 隔離・時間的漏えい防止）**: `layout="five_slot"` 対象ステップの外部データ＋前段 LLM 出力を無害化＋`END_DATA_MARKER`＋末尾再指示で防御し、攻撃文テストを固定（`layout="verbatim"` 16 ステップは既存バイト一致保護のため例外）。`local:` 漏えい 0 件を維持。

# 02. 要件定義 & あるべき姿（To-Be）アーキテクチャ

> 前提: [01_step_inventory_and_baseline.md](01_step_inventory_and_baseline.md)（Rev 4: 既存プロンプト管理の制約を外した「あるべき姿（To-Be）」基準で再設計済）。

---

## 1. なぜ既存の枠組み（5 方式混在）を前提にすべきでないか

現行の `src/prompts/` および各呼び出し側には、歴史的経緯で **5 種類のプロンプト管理方式** が併存している：
1. `field_rubric`（`summarizer_composer.py`：記事本文を先頭 400 字目に埋め、14.8k rubric を後ろに置く構造）
2. `block`（10 本の Jinja skeleton ＋ DB YAML blocks ＋ 10 本の凍結 `legacy .j2` ＋ 10 本の `*_COMPOSER` 旗）
3. `python_block`（3 本の動的 Python 合成 ＋ 3 本の `_build_prompt_legacy`）
4. `registry.py` 非管理の生 `.j2`（`refine_v9_slim.j2`, `discrepancy_check.j2`, `pir_spotlight_staged_v7.j2`, `weekly_recap_v3.j2`, `detect_cluster_claim.j2`, `overall_assessment.j2`, `render_patterns.j2`）
5. インライン Python f-string（`severity_axes.py`, `pir/llm_judge.py`, `pair_judge.py`, `assistant/orchestrator.py`, `pir/compiler.py` 等 10 本超）

この 5 方式を維持したまま部分改修すると、① KV キャッシュ規約・無害化・予算計測・KB 配置を 5 か所で重複実装することになり、② 本番と `scripts/training/` の間でプロンプトが再び乖離し、③ 2026-08 時代の `legacy .j2` バイト一致テストや正規表現逆パーサが改善の足かせになり続ける。

よって本書では、**「最初に理想の最終形（To-Be）を 1 つ定義し、既存 5 方式と旧 `legacy .j2`・逆パーサは Wave 3 完了時に完全退役させる」** 方針を採る。

---

## 2. あるべき姿（To-Be）：単一 5-Slot `PromptEnvelope` + `AssembledPrompt`

### 2.1 5-Slot `PromptEnvelope`（全 35 ステップを例外なく表現する単一構造）

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ Slot 0: Task Switch                                                      │
│   [task: <marker>] (model_registry / task_prefix が所有・ロール不変)     │
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 1: Policy & Schema（100% 静的・DB config_store で版管理する唯一の面）│
│   Persona + 判定基準・採点ルール・出力スキーマ・Few-shot 例              │
│   → 全記事・全バッチ間で KV Prefix Cache が 100% ヒットする              │
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 2: Shared Context（バッチ / 段階 / プローブ群の共通文脈）            │
│   - 単一記事系: 空、または共通 SIR 定義 (`pir_llm_judge`)                │
│   - プローブ系: 基準記事 (`geo_rescue_judge` / `pir_focus_claim` /       │
│     `pair_probe_v3` の Article A) または 基準情勢 (`assign_evidence`)    │
│   - 複数記事系: 候補記事プール (`pir_spotlight` の 3 段階共通 18 件)     │
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 3: Variable Data Payload（毎呼出で変わる外部データ・必ず無害化済）   │
│   - 割当・俯瞰用 L0 (<ref: N>) と 引用用 L1/L2 ([N], IndexedSource 正)   │
│   - すべての外部テキストは sanitize 済 (行頭 [N]/##/---/終端/[task: 無害化)│
│   - 末尾に明示的終端記号 <!-- END_DATA --> + 1 行の再指示                │
├──────────────────────────────────────────────────────────────────────────┤
│ Slot 4: Ephemeral Query & Verified KB Reference（任意・末尾隔離）         │
│   - 段階指示 (`events`/`notes`/`outlook`)・個別設問 (QW/QC/QD)・判定文    │
│   - 検証済 KB 事実ブロック (`attach_fact_card()`, local: 0, 300字上限)   │
│     ※ 最終配置は WF-P02 実測で確定。inline 採用時も shown_text から除外  │
└──────────────────────────────────────────────────────────────────────────┘
```

**この 5-Slot 構造がもたらす本質的な統一**:
1. **「例外ステップ」の消滅**:
   - `article_summary` / `severity_axes` / `triage` / `judgment_classify` / `event_news` → Slot 1 に静的 rubric、Slot 3 に記事 → **全記事間でキャッシュ**。
   - `pir_spotlight`（3 段階 `events`→`notes`→`outlook`）→ Slot 2 に共通 18 候補、Slot 4 に `stage` 指示 → **3 段階間で 95%+ キャッシュ**。
   - `geo_rescue_judge`（3 問）・`pir_focus_claim_judge`（文単位）・`pair_probe_v3`（A×複数 B）・`assign_evidence_judge`（情勢×40 記事）→ Slot 2 に共通記事/情勢、Slot 4 に設問/相手記事 → **同一モデルで自然に表現**。
2. **編集面（DB `config_store`）と構造面（Python コード）の純粋分離**:
   - **DB `config_store` が所有するもの**: Slot 1 のテキスト（`policy_text` / `field_rubric`）のみ。UI 編集・版履歴・`revert` は引き続き全ステップ共通で機能する。
   - **Python コードが所有するもの**: `PromptEnvelope` の 5-Slot 組立、予算制御、無害化、`IndexedSource` 構築、終端記号、出力スキーマ（Pydantic）。
   - **廃止するもの（Wave 3 完了後）**: 3 種分裂コンポーザ（`field_rubric` / `block` / `python_block`）、14 本の `legacy .j2`、14 本の `*_COMPOSER` 旗、正規表現逆パーサ（`parse_prompt_member_texts` / `prompt_candidates`）。
3. **`AssembledPrompt` による構造的不変条件の強制**:
   - プロンプト組立の戻り値を単なる `str` ではなく **`AssembledPrompt(system, user, sources, budget, prompt_sha, prompt_ref, kb_snapshot_id)`** とする。
   - 接地検証（`v8_gate`・`staged.py`・`discrepancy_check`・`evidence_verify`・`point_grounding`）は **必ず `assembled.sources`（無害化後・KB 除外済 `shown_text`）だけ** を読む。
   - 計測記録は `assembled.budget` と `provenance.py` ContextVar を通じ `prompt_budget_log` へ自動記録される。
   - **SFT 教師生成 (`scripts/training/`) も本番と同一の `assemble_prompt()` を直接呼ぶ**（Train / Serve Skew ゼロ）。

---

## 3. タスク固有層：全 35 ステップを整理する 4 つの標準ワークフローパターン

下回り（`PromptEnvelope` + `AssembledPrompt`）を全ステップで共通化した上で、**上回りの「絞り込み方・LLM の呼び方」** はタスクの本質に応じて以下の 4 パターンに分離する（全タスクに一律の 2 段階後読みを押し付けない）：

```mermaid
flowchart TD
    subgraph Foundation["横断共通基盤 (To-Be Foundation)"]
        ENV["src/prompts/envelope.py<br>5-Slot PromptEnvelope + AssembledPrompt"]
        TB["src/tools/text_budget.py<br>切断基本処理・prompt_budget_log・hit_cap 計測"]
        CC["src/tools/citation_contract.py<br>無害化・IndexedSource.shown_text 正・終端記号"]
        AV["src/tools/article_views.py<br>L0 (&lt;ref: N&gt;) / 有界 L1 ([N]) / L2 ([N])"]
        KB["src/kb/fact_card.py::attach_fact_card<br>本番・教師同一 KB 配置 (local: 0)"]
        TB --> CC --> AV --> ENV
        KB --> ENV
    end

    subgraph Patterns["タスク固有ワークフロー層 (4 Standard Patterns)"]
        P1["Pattern 1: Single-Shot (単一記事 1 発)<br>triage / summary / judgment / axes / ioc / pir_judge / translate 等<br>Slot 1 キャッシュ + 必要時のみ L2 優先段落"]
        P2["Pattern 2: Multi-Probe over Shared Data (共通データ×多設問)<br>geo_rescue / pir_focus_claim / pair_probe_v3 / assign_evidence / spotlight 3段階<br>Slot 2 共通データ固定 + Slot 4 設問/段階を連続ループ"]
        P3["Pattern 3: Bounded Selection -> Substantive Generation (絞り込み→根拠生成)<br>pir_spotlight (事象集約+多様性選抜->有界 L1) / event_news (安全カバレッジ->L2)<br>digest_deep_dive (チャンク採点->L1) / assistant_chat (plan->fetch->answer)"]
        P4["Pattern 4: Pre-Decomposed Clustering (事前分解→束単位判定)<br>synthesis_detect / detect_claim_write (事前クラスタ+較正 active_titles)<br>synthesis_analysis / ledger_ach_aux / ioc_verify / article_translate (チャンク)"]
    end

    Foundation --> Patterns
```

---

## 4. 要件定義（FR / NFR）

### 4.1 機能要件（FR）
- **FR-01（単一 `PromptEnvelope` + `AssembledPrompt` への統一）**: 新規・移行ステップはすべて `src/prompts/envelope.py::assemble_prompt()` を経由し、`system`/`user`/`sources`/`budget`/`prompt_sha`/`prompt_ref` を一括生成する。
- **FR-02（切断基本処理と段階的記事ビューの責務分離）**: すべての切断は `text_budget.py`、すべての記事整形は `article_views.py`（割当専用 `<ref: N>` の L0 と引用専用 `[N]` の有界 L1/L2 を厳格分離）へ集約し、新規生スライスを AST ゲートで禁止する。
- **FR-03（別表 `prompt_budget_log` と出力 `hit_cap` 可視化）**: `generation_inputs.input_json` を汚さず専用テーブル `prompt_budget_log`（30 日自動 purge）へ省略・切断・`hit_output_cap` を記録し、M3 監視 `prompt_budget_health` で記録 0 件も検知する。Wave 1 は記録のみで挙動不変（R-1）、厳格再試行・破棄規約は Wave 2 旗（`OUTPUT_CAP_STRICT_RETRY`）へ分離。
- **FR-04（無害化後 `IndexedSource.shown_text` 正の接地契約）**: 行頭 `[N]`/`##`/`---`・`<!-- END_DATA -->`・`[task:` を無害化した文字列のみを `IndexedSource.shown_text` とし、KB カード文面は絶対に含めない（KB 限定 CVE が記事接地テストで必ず不通過）。`article_id` 前方一致は最小 16 字かつ一意一致のみ許可。
- **FR-05（タスク固有ワークフロー 6 系統の適正化）**: `discrepancy_check`（1,800 字維持＋最大 3 窓上限 3,600 字＋`shown_text` 照合）、`synthesis_detect`/`detect_claim_write`（較正期間分離のクラスタ別 `active_titles`＋2×2 評価＋大型クラスタ `<ref: N>` L0 併用）、`pir_spotlight`（`event_items` 事前事象集約＋決定論的多様性選抜最大 18 件＋有界 L1 総予算 16k 字）、大型 `event_news`（類似度下限・まとめ除外・加点上限・前回優先カバレッジ選抜）、`digest_deep_dive`（出力 `hit_cap` 0 化→予算拡張）、単一記事長文（定型除去・見出し共起優先段落抽出）。
- **FR-06（旧プロンプト管理層の計画的退役）**: Wave 3 の `s28`/`n22` 切替・7 日監視合格後に、旧 3 種コンポーザ・14 本 `legacy .j2`・14 本 `*_COMPOSER` 旗・正規表現逆パーサを AGENTS.md §7 の 10 項目手順で完全削除する。

### 4.2 非機能要件（NFR）
- **NFR-01（現行 SFT パリティ厳守・段階移行）**: 理想の To-Be（`PromptEnvelope`）を設計基準にしつつ、現行 `s27det28c`/`n21b_sft` が学習済みのステップのトークン配置変更は **Wave 3（`s28`/`n22` 再学習）とセットでのみ** 本番適用する。非 SFT の `dialog` 系（Wave 0b）から先行して To-Be へ完全移行し実戦検証する。
- **NFR-02（厳格 6 段階直列 SFT/ML 依存順）**: `Wave 2 確定` → `s28 学習 (WF-V06)` → `全 7 プローブ閾値再較正` → `s28 特徴量再生成 (~75 GPU 時間) & 全 9 ML モデル再学習 (WF-V06b)` → `s28 実要約からの n22 教師生成・学習 (WF-V07)` → `一括リリース版切替 → 7 日監視 (WF-V08) → 旧資産退役`。
- **NFR-03（現実的 GPU 目標とキャッシュ前提実測）**: 対象 `STATIC_FIRST` ステップ合計の **prefill `-40〜70%`（総 GPU `-2.6〜5.3%`、380〜780 分/月削減）**。Wave 3 前に `WF-P01` で MLX キャッシュ保持方式を実測確認する。
- **NFR-04（一括リリース版ロールバック）**: Wave 3 切替時はモデル・DB Policy 版・テンプレート・9 ML モデル・7 プローブ閾値・KB 旗を 1 つの版として切替・即時復旧可能にし、7 日監視完了まで旧モデル（`ollama rm`）と旧資産を削除しない。
- **NFR-05（インジェクション緩和・`local:` 隔離・時間的漏えい防止）**: 外部記事テキストは Slot 3 へ隔離・無害化＋終端記号＋末尾再指示で防御し、攻撃文テストを固定。バッチ工程に自律ツールループを持たない。`local:` 漏えい 0 件を維持。過去記事評価・SFT 教師では静的基礎属性のみを KB カード対象とする。

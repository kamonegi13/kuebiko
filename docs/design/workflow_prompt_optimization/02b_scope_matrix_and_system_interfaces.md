# 02b. 適用範囲マトリクス（全 35 ステップ）・全体フロー連接仕様・詳細インターフェース

> 本書は [02_requirements_and_architecture.md](02_requirements_and_architecture.md) を補完し、① **「2 層分離設計」を全 35 稼働ステップのどこに適用し、どこを意図的に適用外とするか** の網羅判定、② **kuebiko 全体フロー（取込〜配信・公開面・DB・ジョブ・SFT/ML）との 8 つの連接点と整合規約**、③ **共通層 4 モジュールの厳密なインターフェース仕様（型・関数署名・依存グラフ・異常時挙動）** を定義する。

---

## 1. 全 35 稼働ステップ × 2 層分離 適用範囲マトリクス

凡例:
- **`◎ 適用`**: 本モジュールの変換・規約を実装適用（Wave 1〜3）
- **`○ 計測のみ`**: 既存プロンプト・挙動は変えず、`prompt_budget_log` への省略/出力切断計測のみ接続
- **`△ Wave 3`**: 次期 SFT（`s28`/`n22`）と同時適用（現行モデルでは不変）
- **`× 適用外`**: 構造的に不適合または既存設計が最適のため意図的に適用しない（理由を右列に明記）

| # | Step (`STEP_REGISTRY`) | 所属段 / APScheduler ジョブ | `text_budget` & 計測 | `article_views` (L0/L1/L2) | `citation_contract` (`[N]`/無害化) | `STATIC_FIRST` + KB | 適用外・特記事項の理由 |
|---:|---|---|---|---|---|---|---|
| 1 | `triage` | Filter / `hourly-collect` | ○ 計測 → △ | × 適用外 | × 適用外 | △ `STATIC_FIRST` (KB 対象外) | 1,500 字プレビュー単一分類。L0/L1/L2 変換不要 |
| 2 | `triage_geo_rescue` | Filter / `hourly-collect` | ○ 計測 | × 適用外 | × 適用外 | × 非学習維持 (`rubric` 同期のみ) | `KNOWN_UNTRAINED`・ML 強依存 (`geo_rescue_model*`) |
| 3 | `geo_rescue_judge` | Filter / `hourly-collect` | ○ 計測 | × 適用外 | × 適用外 | × 適用外（現行最適） | 同一記事 3 問 (QW/QC/QD) 間で記事先頭キャッシュが最適 |
| 4 | `thin_body_judge` | Extract / `hourly-collect` | × 適用外 | × 適用外 | × 適用外 | × 適用外 | `<600` 字ガード済・末尾 85 字のみで切り詰めもキャッシュ損も極小 |
| 5 | `article_summary` | Extract / `hourly-collect` | ○ 計測＋`hit_cap` | × 適用外（40k 上限 0.35% 超過のみ） | × 適用外（単一記事） | △ `STATIC_FIRST`＋rubric 検証 (KB 保留 H13) | 14.8k rubric 先頭化が最大の prefill 効き目 |
| 6 | `article_translate` *(本文+見出し)* | Extract / `hourly-collect`, `body-translate-backlog` | ○ `hit_cap` 計測 | × 適用外（5k 段落チャンク済） | × 適用外 | × 適用外（既に `system` 先頭 GOOD） | 既に段落チャンク翻訳＋静的先頭で完成済 |
| 7 | `judgment_classify` | Extract / `hourly-collect` | ◎ W0a `max_tokens`・W2 L2 優先段落検証 | ◎ W2 L2 (`>8k` 9.3% のみ) | × 適用外（単一記事） | △ `STATIC_FIRST`＋KB 対象 | `{candidates}` 末尾寄せで 3.6k 完全キャッシュ化 |
| 8 | `severity_axes` | Extract / `hourly-collect`, `severity-axes-hourly` | ◎ W2 L2 優先段落検証 | ◎ W2 L2 (`>12k` 4.5% のみ) | × 適用外（単一記事） | △ `STATIC_FIRST`＋KB 対象 | `# 欄` 3.3k 先頭化で prefill 3.3 倍高速化 |
| 9 | `victim_record` | Extract / 待機（呼出なし） | ○ 将来接続 | × 適用外 | × 適用外 | × 適用外（既に GOOD・SHA-256 固定） | 4.5k 静的指示先頭済・本番呼出開始時に計測接続 |
| 10 | `ioc_llm_verify` | Extract / `hourly-collect` | ○ 計測（CVE 50 上限可視化） | × 適用外（±80 字窓専用） | × 適用外 | × 適用外（既に前半 581 字先頭） | 40 件チャンク＋±80 字窓の専用形式が最適 |
| 11 | `event_kind` | EventNews / `eventnews-hourly` | ◎ W0a `max_tokens=64` | × 適用外（V15t で境界カット不合格） | × 適用外 | × 適用外（既に `system` 先頭 GOOD） | ML 7 モデル強依存・`summary[:400]` は実測固定 |
| 12 | `pair_judge` | EventNews / `eventnews-hourly`, `eventnews-merge` | ○ 計測（v3 要約長可視化） | × 適用外（ペア専用形式） | × 適用外 | × 適用外（現行最適） | v3 は `DEF + Article A` 先頭キャッシュ済 |
| 13 | `org_identity_judge` | EventNews / `eventnews-hourly`, `eventnews-merge` | × 適用外 | × 適用外（±130 字名対窓） | × 適用外 | × 適用外（既に静的先頭 GOOD） | 130 字窓＋静的先頭 305 字で既に最適 |
| 14 | `dedup_cluster_judge` | Filter / `hourly-collect`（既定無効） | ◎ W0a `max_tokens=256` | × 適用外（見出しのみ） | × 適用外 | × 適用外（既に `system` 先頭 GOOD） | 既定 `DEDUP_CLUSTER_SKIP=0` |
| 15 | `event_news` | EventNews / `eventnews-hourly` | ◎ W1 計測・W2 L2 予算 | ◎ W2 L2（安全カバレッジ選抜 8 件） | ◎ `shown_text` 正・終端記号・実質 L0 禁止 | △ `STATIC_FIRST`＋KB 対象 | 最優先 N 枠。L0 のみ記事の `[N]` 混入厳禁 |
| 16 | `discrepancy_check` | EventNews / `eventnews-hourly` | ◎ W2 `excerpt_head_plus_windows` (3,600 字) | ◎ W2 L2（1,800 字維持＋差異窓） | ◎ `shown_excerpt` 照合統一 | △ `STATIC_FIRST` (KB 対象外) | 1,800 字外差異の可視性不整合を解消 |
| 17 | `pir_llm_judge` | PIR / `pir-judge-hourly`, 夜間 | ◎ W0a ローテーション PIR グループ化・○ 計測 | × 適用外（単一記事） | × 適用外 | △ `STATIC_FIRST`＋KB 対象 | グループ化で SIR キャッシュ即効 |
| 18 | `pir_daily_focus` | Digest / `morning-brief` | ○ `hit_cap` 計測 | × 適用外（3 件完全要約済） | ○ 識別子照合整合 | △ `STATIC_FIRST` (KB 対象外) | 既に非切り詰め 3 記事要約 |
| 19 | `pir_focus_claim_judge` | Digest / `morning-brief` | ◎ W0a ループ順反転 | × 適用外（文単位 NLI 専用） | × 適用外 | × 適用外（`test_claim_support_form` バイト固定） | ループ反転のみで同一記事キャッシュ復活 |
| 20 | `pir_spotlight` | Spotlight / `pir-spotlight` (深夜) | ◎ W1 計測・W2 有界 L1 (16k/1.2k) | ◎ W2 事象集約＋有界 L1 (最大 18 件) | ◎ `shown_text` 正・無害化・終端記号 | △ `stage` 行後置＋KB 対象 | 最大の足切り/切断改善＋3 段階間キャッシュ解放 |
| 21 | `synthesis_detect` | Ledger / `auto-trigger-synthesis`, `ledger-reassess-hourly` | ◎ W2 計測・クラスタ予算 | ◎ W2 大型クラスタ残余 `<ref: N>` L0 | × 適用外（割当専用 `<ref: N>`） | × 適用外（`DETECT_CLAIM_WRITE` へ正常化） | W2-02 で `Step.DETECT_CLAIM_WRITE` へ配線修正 |
| 22 | `detect_claim_write` | Ledger / `auto-trigger-synthesis`, `ledger-reassess-hourly` | ◎ W2 クラスタ別 `active_titles` 較正 | ◎ W2 L1＋残余 `<ref: N>` L0 | × 適用外（クラスタ構造所有） | △ `STATIC_FIRST` (KB 対象外) | 配線修正＋`s28` で入力形を正規学習 |
| 23 | `synthesis_analysis` | Ledger / `ledger-reassess-hourly`, `auto-trigger-synthesis` | ◎ W1 計測・W2 `truncate_body` 移行 | ◎ W2 L2（4,000 字境界カット） | ◎ `shown_text` 正・16 字一意解決 | △ `STATIC_FIRST` (KB 保留) | `evidence_verify` との整合を維持 |
| 24 | `ledger_ach_aux` | Ledger / `ledger-reassess-hourly`, `auto-trigger-synthesis` | ◎ W2 `cut_at_sentence`＋`adversarial` チャンク旗 | ◎ W2 L2（4k/1.5k 境界移行） | ◎ `shown_text` 正・`judgment_id` 一致 | △ `STATIC_FIRST` (KB 対象外) | `ground_ach`/`adversarial`/`claim_rewrite` 3 呼出統合 |
| 25 | `synthesis_narrative` | Synthesis / `auto-trigger-synthesis`, `weekly-status-synthesis` | ○ 計測（上限 5 件等の可視化） | × 適用外（構造化台帳ビュー専用） | ○ `source_corpus` 整合維持 | △ KB 対象（既に静的先頭 GOOD） | 既に `STATIC_FIRST` 達成済 |
| 26 | `digest_deep_dive_select` | Digest / `weekly-recap` | ◎ W2 プール 60→100・計測 | ◎ W2 L1（600 字境界維持） | ○ チャンク `no` 解決 | × 適用外（既にチャンク間キャッシュ GOOD） | 先頭 rubric 共有済 |
| 27 | `digest_deep_dive` | Digest / `weekly-recap` | ◎ W2 `hit_cap` 0 化→予算 24k 拡張 | ◎ W2 有界 L1（600 字確保） | ◎ `shown_text` 正・`point_grounding` 整合 | △ `STATIC_FIRST` (KB 対象外) | まず 20% `hit_cap` 解消が前提 |
| 28 | `assign_evidence_judge` | Ledger / `ledger-reassess-hourly` | ○ 計測 | × 適用外（`SEED_PROBE_QUESTION_SHA` 固定） | × 適用外 | × 適用外（既に同一情勢 40 件キャッシュ GOOD） | `seed_probe` 同一情勢内で既に高キャッシュ |
| 29 | `subject_harm_judge` | Filter / `hourly-collect` | ○ W2 `body_head` を `text_budget` へ移行 | × 適用外（単一記事 4k 段落抜粋） | × 適用外 | × 適用外（既に静的先頭 GOOD） | 既に `cut_at_paragraph` 相当＋静的先頭 |
| 30 | `claim_support_judge` | Ledger / `ledger-reassess-hourly` | × 適用外（shadow・抜粋 300 字） | × 適用外 | × 適用外 | × 適用外（末尾 113 字のみで極小） | 低頻度 shadow（月 147 回・1.6 分） |
| 31 | `assistant_chat` | Dialog / UI オンデマンド | ◎ W0b valid JSON クリップ (`6000` 字) | ○ ツール結果 `summary` 境界カット | ○ `SPEC_CHAT_ANSWER` 維持 | × 適用外（既に静的先頭 GOOD・非 SFT） | 読取専用 3 ツール上限を維持 |
| 32 | `precise_search` | Dialog / UI オンデマンド | ◎ W0b 基準記事つき分割 rerank | ○ L0/L1 整合 | ○ 0-based `[i]` 維持 | ○ 静的先頭化（非 SFT） | 順位品質 (nDCG) と p95 遅延を両計測 |
| 33 | `pir_compile` | Dialog / UI オンデマンド | ◎ W0b `known_actors` 200 件一致 | × 適用外（SIR 定義文） | × 適用外 | ◎ W0b `STATIC_FIRST`（非 SFT） | 60 件 vs 200 件の不整合解消 |
| 34 | `selector_proposal` | Dialog / UI オンデマンド | ○ 計測（12k HTML 切断） | × 適用外（HTML 専用） | × 適用外 | ◎ W0b `STATIC_FIRST`（非 SFT） | HTML 抽出専用のまま静的先頭化 |
| 35 | `actor_sync` | Ops / `mitre-actor-sync` (週次) | ○ `hit_cap` 計測 | × 適用外（MITRE 英語解説） | × 適用外 | × 適用外（既に `system` 先頭 GOOD） | 週次 4 回・0.2 分 |

**適用範囲の要約（全 35 ステップ）**:
- **`prompt_budget_log` 計測対象**: 実質的な切り詰め/足切り/`hit_cap` が起き得る **24 ステップ**（残り 11 ステップは固定小入力・既定無効のため対象外）
- **`article_views` (L0/L1/L2) 適用**: 複数記事または 8k/12k 超長文を扱う **11 ステップ**（単一短文・ペア専用・HTML・MITRE 解説の 24 ステップは適用外）
- **`citation_contract` (`IndexedSource.shown_text`) 適用**: 複数記事から `[N]` 引用・アンカー照合を行う **6 ステップ**（`event_news`, `discrepancy_check`, `pir_spotlight`, `synthesis_analysis`, `ledger_ach_aux`, `digest_deep_dive`）
- **`STATIC_FIRST` 適用**: 非 SFT の **2 ステップ**（Wave 0b: `pir_compile`, `selector_proposal`）＋次期 SFT 対象の **13 ステップ**（Wave 3: 04 §2.1 SSoT 表）。既に静的先頭・キャッシュ最適な **14 ステップ** は変更しない。

---

## 2. 全体フローとの連接マップ & 8 つの連接要領

### 2.1 End-to-End パイプライン連接図

```mermaid
flowchart LR
    subgraph Ingest["1. 収集・抽出 (hourly-collect)"]
        S1["RSS / Scraper / Grok"] --> CE["content_extractor<br>body_limits 100k/40k"]
        CE --> TR["triage / geo_rescue"]
        TR --> SUM["article_summary (S)"]
        SUM --> EXT["judgment / severity_axes / ioc_verify (S)"]
    end

    subgraph Struct["2. 構造化・集約 (毎時/深夜)"]
        EXT --> EN["eventnews-hourly<br>event_kind / pair_judge / org_identity<br>event_news / discrepancy_check (N)"]
        EXT --> PIR["pir-judge-hourly -> pir-spotlight (深夜 N)"]
        EXT --> LED["ledger-reassess / auto-trigger-synthesis<br>detect_claim_write -> synthesis_analysis / ach_aux (S)<br>-> synthesis_narrative (N)"]
    end

    subgraph Deliver["3. 配信・公開・監視"]
        EN & PIR & LED --> DIG["morning/evening-brief<br>weekly-recap (deep_dive N)"]
        DIG --> DISC["Discord 5 ch"]
        EN & PIR & LED --> UI["Web UI (Tier2 local / Tier1 Access)<br>assistant_chat / precise_search"]
        EN & PIR & LED --> PUB["export_public_site / export_mirror<br>(Tier0: /news & /app)"]
    end

    subgraph Common["横断共通基盤 (Wave 1)"]
        PROV["provenance.py ContextVar<br>(prompt_sha / prompt_ref)"]
        BUD["text_budget.py -> prompt_budget_log<br>-> daily-maintenance (30日 purge)<br>-> ops/findings.py"]
        KB["src/kb/ (KnowledgeResolver)<br>-> attach_fact_card()"]
        PROMPTS["src/prompts/registry.py (14本)<br>config_store DB SSoT"]
    end

    Common -.-> Ingest & Struct & Deliver
    PUB -. "Tier0 非出力・local: 遮断" .- Common
```

### 2.2 8 つの主要連接点（Joints）と整合規約

| # | 連接先サブシステム | 具体的な連接要領と不変条件（ヌケモレ防止） |
|---|---|---|
| **J-1** | **上流取込 & 事象時刻の錨**<br>(`body_limits.py`, `src/storage/event_time.py`) | ・`ArticleViewInput.anchor_ts` は必ず `event_time.py`（`EVENT_TS_EXPR` 由来）を渡し、DB 書込時刻 `created_at` を時系列ソート・表示の錨に使わない（AGENTS.md §7・`test_event_time_anchor.py` 遵守）。<br>・`articles.body` 保存上限（100k）と `article_summary` 投入上限（40k）は `body_limits.py` を唯一の正とし、下流 L2 は常に `articles.body`（空なら `summary`）から生成する。 |
| **J-2** | **既存プロンプト管理層（14 本）& `config_store` DB**<br>(`src/prompts/registry.py`, `prompt_store.py`, `rubric_store.py`) | ・既存 14 本（`summarizer`, `status_synthesis`, `weekly_recap`, `pir_daily_focus`, `deep_dive_rubric`, `pir_spotlight`, `ground_ach`, `ground_incremental`, `nominate`, `detect_new`, `adversarial`, `ioc_llm_verifier`, `judgment_classifier`, `article_triage`）は **「骨格 (code) vs rubric (DB `config_store`)」** の 2 層を既に持つ。<br>・今回の `STATIC_FIRST` 化は **骨格（`summarizer_composer.py` / `*_skeleton.j2` / `python_block` 合成関数）の並び替え** であり、DB `config_store` の rubric 構造を壊さない。Wave 3 で `summarizer_rubric` の `importance` 圧縮を行う場合のみ、**DB 新版投入（`config_store`）＋`config/prompts/summarizer_rubric.yaml` 同期＋golden byte-parity テスト更新** を一括実施する。緊急ロールバックは既存 `POST /api/v1/config-history/<key>/revert` と `*_COMPOSER=0` がそのまま機能する。 |
| **J-3** | **来歴 ContextVar & 既存計測テーブル**<br>(`src/tools/provenance.py`, `llm_usage`, `generation_inputs`) | ・`LLMClient` の呼出署名は一切変えない。`provenance.py` の既存 `ContextVar`（`CallProvenance(prompt_sha, prompt_ref, step)`）と連動する `record_prompt_budget(report)` を用意し、LLM 呼出前後の `prompt_sha`・`prompt_ref`・`step` で **`prompt_budget_log` ↔ `llm_usage` ↔ `generation_inputs` を 1:1 結合** できるようにする。<br>・`generation_inputs.input_json` 自体はハッシュ互換保護のため無変更（M-6）。 |
| **J-4** | **DB デュアルバックエンド・台帳・自動 Purge・M3 監視**<br>(`pg_schema.py`, `schema_sql.py`, `data_registry.yaml`, `registry_purge.py`, `ops/findings.py`) | ・`prompt_budget_log` の DDL は PostgreSQL (`pg_schema.py`) と SQLite (`schema_sql.py`) の双方へ同時追加し、`BOOL` を使わず `SMALLINT` / `INTEGER`（dual-backend 規律）で定義する。<br>・`config/data_registry.yaml` に `retention: {purge: registry, days: 30, column: ts}` を登録することで、既存の `daily-maintenance`（`registry_purge.py`）が自動 purge する（独自 purge スクリプト不要）。<br>・`src/ops/findings.py` に `Monitor(name="prompt_budget_health", ...)` を登録（`READ_ONLY=1` 時は write 抑止・表不在時はフェイルオープン）。heartbeat 文字列へは足さない（AGENTS.md §7）。 |
| **J-5** | **ローカル KB & 下流ゲート群**<br>(`src/kb/`, `content_gates/`, `semantic_gates/`, `v8_gate`, `staged.py`, `revision_grounding`, `point_grounding`) | ・`src/kb/fact_card.py::attach_fact_card()` が本番と SFT 教師（`sft_parity.py`）の唯一の配置実装。KB 由来テキストは **`IndexedSource.shown_text` に絶対に含めない** ことで、KB にしか無い CVE/組織名が `v8_gate`・`staged._anchor_ok`・`evidence_verify`・`point_grounding` をすり抜ける事故を構造的に遮断する。<br>・既存の `content_gates/`（`article_fields`, `chat_answer`, `event_supersede`, `generation_checks`, `ledger_escalation`）と `semantic_gates/` の入出力スキーマは変えない。 |
| **J-6** | **公開面・アクセス制御・機密隔離**<br>(`export_public_site.py`, `export_mirror.py`, `mirror_allow.json`, `read_only_policy.py`, `write_policy.py`) | ・`prompt_budget_log` は **Tier2 ローカル運用データ** であり、① `PUBLIC_GET_ALLOWLIST`（`read_only_policy.py`）へ追加しない、② `export_public_site.py` / `export_mirror.py` / `mirror_allow.json` へ一切出力しない、③ 記事本文・URL・PII を一切保存せず件数・字数・step 名・`prompt_sha` のみを記録する（AGENTS.md §4・§9・§12 遵守）。 |
| **J-7** | **APScheduler ジョブ帯 & タイムアウト枠**<br>(`src/scheduler/job_registry.py`, `job_recovery.py`, `PIPELINE_TIMEOUT_SECONDS`) | ・毎時（`hourly-collect` / `eventnews-hourly` / `severity-axes-hourly` / `pir-judge-hourly` / `ledger-reassess-hourly`）、朝夕（06:30 / 19:30）、深夜（00:10〜03:30: `pir-spotlight`, `daily-maintenance`, `synthesis`）、週次（`weekly-recap`, `mitre-actor-sync`）の各ジョブ枠を圧迫しない。<br>・具体影響: Wave 0a は短縮のみ。Wave 2 の `pir_spotlight` は決定論的選抜（GPU 0）＋18 件 L1（16k 字）で既存 6,000s 枠内（増加 `<= +10%`）。`weekly-recap` の `RUBRIC_POOL_MAX=100` は +78 秒/週で既存 2,700s 枠に対し余裕。`WF-P` は空き枠のみで実行し、朝夕・深夜帯に入れない。 |
| **J-8** | **SFT 学習・ML 依存・プローブ閾値・原子リリース版**<br>(`model_registry.py`, `task_prefix.py`, `check_prompt_parity.py`, `ml_s_dependency.py`, `probe_thresholds.json`) | ・Wave 3 の切替時は **1 つのリリース版 ID** に ① `model_tiers`（`s28`/`n22`）、② `config_store` rubric 版、③ テンプレート切替旗、④ 9 ML モデル成果物、⑤ `probe_thresholds.json`（7 プローブ）、⑥ `KB_PROMPT_FACT_CARD_STEPS` を束ねて記録（`docs/llm_stack_history.md`＋`docs/changelog_flags.md`）し、異常時は単一手順で旧版へ即時復旧可能にする。7 日監視完了まで旧モデル（`ollama rm`）を消さない。 |

---

## 3. 共通層 4 モジュールの詳細インターフェース仕様

### 3.1 モジュール依存グラフ（循環 import ゼロ保証）

```text
src/tools/sentences.py (既存・葉モジュール)
        │
        ▼
src/tools/text_budget.py      ← 切断基本処理・BudgetReport・prompt_budget_log 記録
        │
        ├──► src/tools/citation_contract.py  ← 無害化・IndexedSource・参照解決 (text_budget のみ参照)
        │            │
        │            ▼
        └──► src/tools/article_views.py      ← L0 (<ref: N>) / L1 ([N]) / L2 ([N]) 整形
                                               (text_budget + citation_contract を参照)

src/kb/fact_card.py::attach_fact_card()      ← KB 配置の単一実装 (article_views へ非依存)
        │
        ▼
src/kb/sft_parity.py                         ← 教師生成ラッパ・manifest/parity 検証
```
*不変条件*: `src/tools/{text_budget,citation_contract,article_views}.py` は `src/pipeline/`・`src/eventnews/`・`src/spotlight/`・`src/assessment/`・`src/kb/` を一切 import しない（一方向依存を徹底）。

### 3.2 `src/tools/text_budget.py` インターフェース仕様

```python
@dataclass(frozen=True)
class CutResult:
    text: str
    original_chars: int
    emitted_chars: int
    omitted_units: int       # 省略した行数・段落数・窓外候補数
    was_truncated: bool

@dataclass(frozen=True)
class BudgetReport:
    step: str
    total_items: int
    included_items: int
    omitted_items: int
    original_chars: int
    emitted_chars: int
    truncated_items: int
    hit_output_cap: bool = False
    salvage_used: bool = False
    prompt_sha: str = ""
    prompt_ref: str = ""

def cut_at_paragraph(text: str, max_chars: int, *, marker: str = "") -> CutResult: ...
def cut_at_sentence_with_report(text: str, max_chars: int, *, marker: str = "") -> CutResult: ...
def excerpt_head_plus_windows(
    text: str,
    *,
    head_chars: int = 1800,
    needles: Sequence[str] = (),
    window_radius: int = 300,
    max_windows: int = 3,
    total_cap: int = 3600,
) -> tuple[CutResult, tuple[str, ...]]:
    """先頭 head_chars を保持し、head 外の needles に最大 max_windows 個の ±window_radius 窓を追加。
    戻り値: (抜粋結果, 予算内に収まった covered_needles)。収まらない needle は呼び出し側で diff_lines から除外可。"""
    ...

def extract_priority_paragraphs(
    text: str,
    *,
    title: str,
    max_chars: int,
    head_ratio: float = 0.60,
) -> CutResult:
    """定型フッタ・関連記事を除去し、先頭 head_ratio 予算＋見出し/導入と共起する高密度後半段落を元順で抽出。"""
    ...

def record_prompt_budget(report: BudgetReport, *, con: Any | None = None) -> None:
    """prompt_budget_log へ記録＋structlog 出力。DB 障害・表不在時はフェイルオープン (WARNING のみ、本番処理を止めない)。"""
    ...
```

**`prompt_budget_log` テーブル DDL（PG / SQLite 共通設計）**:
```sql
CREATE TABLE IF NOT EXISTS prompt_budget_log (
    id              BIGSERIAL PRIMARY KEY,  -- SQLite: INTEGER PRIMARY KEY AUTOINCREMENT
    ts              TEXT NOT NULL,          -- ISO-8601 UTC (registry_purge.py の retention.column)
    step            TEXT NOT NULL,
    prompt_sha      TEXT NOT NULL DEFAULT '',
    prompt_ref      TEXT NOT NULL DEFAULT '',
    total_items     INTEGER NOT NULL,
    included_items  INTEGER NOT NULL,
    omitted_items   INTEGER NOT NULL,
    original_chars  INTEGER NOT NULL,
    emitted_chars   INTEGER NOT NULL,
    truncated_items INTEGER NOT NULL,
    hit_output_cap  SMALLINT NOT NULL DEFAULT 0,
    salvage_used    SMALLINT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_prompt_budget_log_ts_step ON prompt_budget_log (ts, step);
```

### 3.3 `src/tools/citation_contract.py` インターフェース仕様

```python
END_CANDIDATES_MARKER = "<!-- END_CANDIDATES -->"
MIN_SUBSTANTIVE_CHARS = 20
MIN_ID_PREFIX_CHARS = 16

@dataclass(frozen=True)
class IndexedSource:
    index: int                           # 1-based [1]..[K]
    article_id: str
    view_level: Literal["L1", "L2"]
    shown_text: str                      # sanitize 後・KB 補足文を含まない実要約/実本文

def sanitize_article_text_for_prompt(text: str) -> str:
    """行頭 [N] / # 見出し / --- および <!-- END_CANDIDATES --> / [task: を安全文字へ無害化する。"""
    ...

def assert_substantive_citation_pool(sources: Sequence[IndexedSource]) -> None:
    """fail-closed: view_level が L1/L2 以外、または shown_text.strip() < 20 字の項目が 1 件でもあれば ValueError。"""
    ...

def resolve_citation_index(
    raw_ref: int | str,
    sources: Sequence[IndexedSource],
) -> IndexedSource | None:
    """[N] / 整数 index を優先解決。article_id 文字列は完全一致、または >=16 字の一意前方一致のみ受理 (曖昧一致は None)。"""
    ...
```

### 3.4 `src/tools/article_views.py` インターフェース仕様

```python
@dataclass(frozen=True)
class ArticleViewInput:
    article_id: str
    title: str
    anchor_ts: str                       # 必須: event_time.py (EVENT_TS_EXPR) 由来 ISO-8601
    feed_title: str = ""
    source_tier: str = ""
    importance: str = ""
    category: str = ""
    summary: str = ""
    body: str = ""
    tags: tuple[str, ...] = ()           # 国・業種・CVE・アクター・TTP (最大 8 件表示)

def render_l0_list(
    items: Sequence[ArticleViewInput],
    *,
    max_summary_chars: int = 120,
    max_tags: int = 8,
) -> tuple[str, BudgetReport]:
    """割当・俯瞰専用の L0 一覧 (<ref: 1> .. <ref: N>) を生成。引用用 [N] は絶対に出力しない。"""
    ...

def render_l1_citation_pool(
    items: Sequence[ArticleViewInput],
    *,
    step: str,
    total_budget_chars: int,             # 必須引数 (例: 16000) — 無制限展開を型で禁止
    per_item_max_chars: int,             # 必須引数 (例: 1200)
) -> tuple[str, tuple[IndexedSource, ...], BudgetReport]:
    """引用用 [1]..[K] の有界 L1 ブロック (末尾に END_CANDIDATES_MARKER) と IndexedSource 列を返す。
    要約が空の項目は引用プールへ入れず omitted として記録 (assert_substantive_citation_pool 通過保証)。"""
    ...

def render_l2_citation_pool(
    items: Sequence[ArticleViewInput],
    *,
    step: str,
    total_budget_chars: int,
    per_item_min_chars: int,
    per_item_max_chars: int,
    use_priority_paragraphs: bool = False,
) -> tuple[str, tuple[IndexedSource, ...], BudgetReport]:
    """引用用 [1]..[K] の L2 本文ブロックと IndexedSource 列を返す (実本文/要約なし項目は除外)。"""
    ...
```

### 3.5 `src/kb/fact_card.py` 共通配置インターフェース仕様

```python
FactCardPlacement = Literal["prefix", "suffix", "inline"]

def attach_fact_card(
    prompt: str,
    card: str,
    *,
    placement: FactCardPlacement = "prefix",  # 本番既定は Wave 3 切替まで現行互換を維持 (H-10)
    inline_marker: str | None = None,
) -> str:
    """本番推論と sft_parity.py の双方から呼ばれる唯一の KB 事実カード配置関数。
    card が空のときは prompt を 1 バイトも変えず返す。"""
    ...
```

### 3.6 エラー・異常時のフェイルモード一覧

| 障害・異常ケース | フェイルモード | 理由 |
|---|---|---|
| `prompt_budget_log` への DB 書込失敗・表不在 | **Fail-Open** (`WARNING` ログのみ) | 計測障害で本番収集・配信パイプラインを止めない |
| `assert_substantive_citation_pool` 違反（空要約の `[N]` 混入） | **Fail-Closed** (`ValueError` / 該当記事の事前除外) | 見出しのみ `[N]` による CVE 捏造（実測 4/4 事象）を構造的に防ぐ |
| `resolve_citation_index` の曖昧な ID 前方一致 | **Fail-Closed** (`None` 返却＋ドロップ記録) | 誤った記事への根拠帰属を防止 |
| `attach_fact_card` への `local:` ID 混入 | **Fail-Closed** (`render_fact_card` で強制除外＋単体テスト固定) | AGENTS.md §4 / M-a の非公開情報漏えい防止 |
| `extract_priority_paragraphs` で共起段落 0 件 | **Graceful Fallback**（先頭 `max_chars` の段落境界カットへ戻る） | 特殊形式記事でも空本文にしない |

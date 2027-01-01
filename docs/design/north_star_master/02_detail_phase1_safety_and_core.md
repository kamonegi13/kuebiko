# Phase 1 詳細設計：安全契約・L0/L1/L2 基盤・レーン A/B・需要駆動転換（`$0`）

> **[クローズ / 統合済 — 2027-01-01]**: Phase 1 の実施は完了（`P1-10`/`P1-11`/`P1-12b` の残件はそれぞれ `P4-01b`/`G-0228`/`P4-02c` へ移管、`org_identity_cache`/`event_pair_cache` 結線は YAGNI 廃止確定）。本書は設計記録として保持し、以後の現役タスク・期日管理は唯一の統合マスター計画 [04_master_worklist_by_phase.md](04_master_worklist_by_phase.md) を参照する。
> **上位文書**: [00_overview.md](00_overview.md)（v4・Opus Go 確定）
> **前提**: Phase 0（`P0-0` 定義固定・`P0-1` 遡及ベースライン確定・`P0-2..P0-5` 無リスク衛生）の完了。
> **厳格順序**: `P1-1`（同一性土台）→ `P1-2`（9 安全契約・fail-closed 先行有効化）→ `P1-3`（プロンプト・ゲート）→ `P1-4`（L1 戦域/レーン/`victim_record` 実装）→ `P1-5`（翻訳・Spotlight 効率化）→ `P1-6`（`event_news` 差分更新化）→ `P1-7`（チャット 2 ツール & 主要 `final` 死分岐 35 本焼却）。

---

## 1. P1-1：L2 同一性土台（`pair_judge_v3` 診断 → 失効キー付キャッシュ 2 表 → 旧資産退役）

### 1.1 `pair_judge_v3.json` の `event_kind` `s26r` 不一致診断・解消
- **現状不具合**: `scripts/s_switch_retrain.py plan` により `pair_judge_v3.json` の `event_kind` 特徴量が `s26r` 学習のまま（本番は `s27det28c`）であることが確認済。
- **手順**:
  1. `scripts/diagnose_pair_v3_mismatch.py` で Disjoint 標本（`n=200` ペア）上の `s26r` vs `s27det28c` `event_kind` 差分と `pair_judge_v3` 出力 AUC/F1 差を計測。
  2. 差分が無視できない（AUC 低下 `> 0.005` または不一致率 `> 2%`）場合は、`s27det28c` の `event_kind` で `pair_judge_v3.json` を再学習し `trained_models` メタを整合。

### 1.2 失効キー付き永続キャッシュ（2 表分離 DDL — `src/storage/schema_sql.py` / `pg_schema.py`）
組織ペアと記事ペアはキー構造・失効条件が異なるため、明示的に **2 表** に分離する（`config/data_registry.yaml` へ同時登録、retention 180 日）：

```sql
-- 表 1: 組織名寄せ永続キャッシュ (否定結果含む・KB 更新で自動失効)
CREATE TABLE IF NOT EXISTS org_identity_cache (
    norm_a          TEXT NOT NULL,
    norm_b          TEXT NOT NULL,
    kb_snapshot_id  TEXT NOT NULL,
    judge_version   TEXT NOT NULL,
    verdict         TEXT NOT NULL,  -- 'same' | 'different' | 'uncertain'
    score           REAL,
    source          TEXT NOT NULL,  -- 'kb_exact' | 'kb_nta' | 'llm_probe'
    created_at      TEXT NOT NULL,
    PRIMARY KEY (norm_a, norm_b, kb_snapshot_id, judge_version)
);
CREATE INDEX IF NOT EXISTS idx_org_id_cache_created ON org_identity_cache(created_at);

-- 表 2: 記事ペア同一事象判定キャッシュ (入口 dedup / 毎時群化 / 統合で共有)
CREATE TABLE IF NOT EXISTS event_pair_cache (
    article_a       TEXT NOT NULL,
    article_b       TEXT NOT NULL,
    input_sha       TEXT NOT NULL,
    judge_version   TEXT NOT NULL,
    p_same          REAL NOT NULL,
    p_contain       REAL NOT NULL DEFAULT 0.0,
    verdict         TEXT NOT NULL,  -- 'same' | 'different' | 'uncertain'
    created_at      TEXT NOT NULL,
    PRIMARY KEY (article_a, article_b, input_sha, judge_version)
);
CREATE INDEX IF NOT EXISTS idx_event_pair_cache_created ON event_pair_cache(created_at);
```

- **運用契約**:
  - `norm_a <= norm_b` / `article_a <= article_b` の正規化順でキー化。
  - `org_identity_cache` は KB スナップショット切替時（`kb_snapshot_id` 変化）に否定キャッシュが自動失効するため、別名追加後の再結合漏れが構造的に発生しない。
  - **`event_pair_cache` の `input_sha` と共有値**:
    - `input_sha = sha256(f"{title_a}|{summary_a}|{kind_a}|{kind_model_a}||{title_b}|{summary_b}|{kind_b}|{kind_model_b}")` とし、`event_kind` の値とモデル版を含める（モデル切替時の古いキャッシュ誤再利用を防止）。
    - 用途別に閾値が異なるため、下流（重複抑止・毎時群化・統合）は `verdict` ではなく **確率値 `p_same`（および `p_contain`）を共有** し、各自の閾値で判定する（`verdict` 列は診断参照用）。
  - **CVE は強い錨にしない**（候補生成のみに使用。同一組織再被害は時間窓条件必須）。

### 1.3 旧判定器・死滅ステップの退役（`P1-1` 診断＋キャッシュ配備後、ベースライン確定済）
- `src/` 呼出元ゼロ化の上で、以下 4 件を AGENTS.md §7 の 10 項目削除手順で退役：
  1. `config/models/pair_judge_v2.json`（`pair_judge_v3` 不一致解消・キャッシュ配備後）
  2. `config/models/assign_model_probe.json`（現行 fallback 済・未使用）
  3. `Step.DEDUP_CLUSTER_JUDGE`（`DEDUP_CLUSTER_SKIP=0` で入口廃止済）
  4. `Step.EMBED`（`STEP_REGISTRY` 上 caller 0 の整理確認、埋込自体は `EmbeddingClient` 経由）

---

## 2. P1-2：9 つの安全・運用契約の実装（公開面 fail-closed 先行有効化）

### 2.1 公開面（Tier0）全自由文 fail-closed ＋ Grok 単独根拠遮断 ＋ 緊急パージ
- **対象**: `src/export/projection.py`, `src/ui/api/public_news.py`, `scripts/export_public_site.py`, `scripts/export_mirror.py`, `scripts/purge_public_entity.sh`（新設）。
- **厳格仕様**:
  1. **fail-closed 関数 `src/export/public_safety_filter.py` 新設 + 緊急非公開 DDL**:
     - DB 列追加（`schema_sql.py`/`pg_schema.py`）: `articles.public_suppressed INTEGER NOT NULL DEFAULT 0`・`articles.public_suppressed_reason TEXT` および `event_items.public_suppressed INTEGER NOT NULL DEFAULT 0`（緊急パージ時の永続非公開フラグ）。
     - 記事・事象に紐付く被害組織ごとの `confirmation`（`article_victims` 参照、導入前は未判定扱い）から、`confirmed` 以外（`claimed_only`・`possible`・欠損/未判定すべて）の被害組織名を **「未公開組織マスク対象集合」** として構築。
     - **素通り防止（未解決被害事案の完全遮断）**: 記事種別が被害事案（`breach`/`ransomware`/`intrusion`/`disruption` 等）であるにもかかわらず `article_victims` 行が 0 件または被害組織が未解決のエントリは、**自由文に実名が残る恐れがあるため公開面へ一切出力しない（fail-closed）**。
     - **自由文・派生物すべてに適用**: 構造化フィールドだけでなく、公開面へ出力する **見出し・要約・`event_news` 本文・地図ラベル・検索索引（`index.json` / shard JSON）** にマスク対象組織名が含まれる場合は一般表現へ置換するか、当該エントリ自体を公開面から除外する。
     - **Grok 単独根拠の遮断**: 事象またはブリーフ項目の根拠記事がすべて `source_type == "grok"` のみで構成される場合、Tier0 公開面への書き出しを自動除外する。
  2. **順序厳守（先行配備 `P1-DEPLOY-A`）**: 安全契約群（P1-04/05/06/08）は Phase 1 末尾を待たず **`P1-DEPLOY-A` で先行配備＋公開面全件再ビルド** を実施し、全件 fail-closed を即時有効化する。その後、P1-12a/b で `article_victims` DDL＋shadow 書込＋60 記事監査に合格した段階で初めて `confirmed` 組織のマスクを自動解除する。
  3. **緊急パージスクリプト `scripts/purge_public_entity.sh --article-id <id> | --event-id <id> | --org <name>`**:
     - 対象の `public_suppressed=1` を DB へ即時設定 → 静的ファイル（`/news`＋`/app` shard＋`index.json` 検索索引）を即時再ビルド → Cloudflare Pages 即時再デプロイ＆CDN キャッシュ無効化（次サイクルを待たない）。

### 2.2 `claimed_only` の速報分離 & `SUBJECT_HARM_GATE` 維持
- `src/cti/jp_urgent_alert.py` および `ransomware-live-ingest` のルーティング経路で、`confirmation == "claimed_only"`（およびリークサイト単独公表）は **`#alert` 送信を型/コードレベルで禁止** し、`#japan-watch` へのみプレフィックス **`[攻撃者主張・未確認]`** 付きで配信する単体テストを固定。
- `SUBJECT_HARM_GATE`（`src/semantic_gates/subject_harm.py`）は Phase 4 で `victim_record` 単独の実証が終わるまで削除禁止。

### 2.3 訂正伝播（Correction Propagation）& PIR/KEV 再評価トリガ
- **`src/eventnews/correction_propagation.py` 新設（既存列再利用）**:
  - `src/ui/services/eventnews_merge_undo.py`・`scripts/retro_split_events.py`・L1 訂正 API の完了フックから呼び出し、影響を受ける `event_item_versions` は **既存列 `invalidated_at`** に現在時刻を書き込み、`situation_evidence` は **既存列 `assessed_at = NULL`**（再評価待ち化）へリセットして次サイクルで自動再整合する（重複列を増やさない。配信済 Discord 通知はサイレント削除せず必要時のみ追記訂正）。
- **再評価トリガ**:
  - `POST /api/v1/pir` 変更時: 過去 7 日の記事・事象に対し `pir-entity-rebuild` 相当の差分再評価キューを積む（単体テストで発火・更新を確認）。
  - `kev-refresh-hourly` で新規 KEV 検知時: **7 日窓に依らず** 全過去関連記事を `kev-rederive` で再導出し、関連記事が 0 件の新規 KEV であっても **KEV 登録日を錨（`EVENT_TS_EXPR` 例外）として単独事象化** する。単独 KEV 事象には **`event_items` の既存列 `origin = 'kev_standalone'`** を設定し（新列不要）、既存の空事象掃除・監視モニター（`empty_events`）から明示的に除外する。

### 2.4 既存 `src/ops/monitors/` への自律監視 4 モニター統合（車輪の再発明禁止）
`src/ops/monitors/` 既存 14 モニターに以下 4 本を新規 Monitor（`src/ops/findings.py` 登録）として追加：
1. **`recall_audit.py`**: 3 系統見逃し監視（① KEV/JPCERT 脆弱性系外部捕捉率［収集段・判定段分離］、② 月次国内侵害外部照合［公的公表・適時開示・JVN］、③ 週次棄却標本 Opus 盲検キュー［一般層＋`geo_cue` 層］）。
2. **`pir_lifecycle.py`**: 月次 PIR 健全性監査（30 日全記事 `>15%` 過広 PIR・Jaccard `>0.7` 重複 PIR・60 日 `high/critical=0` 陳腐化 PIR の決定論検知＋新規急増テーマ提示）。
3. **`source_sn.py`**: 既存 `subscription_analytics.py` (`FeedStats`) を拡張し、月 20 本以上投稿かつレーン A/B 到達 `<1%` の低 S/N フィードを月次警告。
4. **`storage_growth.py`**: `articles`・2 重埋込・`event_edge_records` の容量閾値監視＋定期 `pg_dump` 復元試験の最終成功日監視（45 日超で WARN）。

### 2.5 4 障害パターンの自律縮退 & 敵対的入力回帰テスト
- **Ollama 過負荷縮退 (`src/scheduler/overload_guard.py` 新設)**:
  - **発動閾値**: 直近 15 分の `llm_usage` で Ollama P95 遅延 `> 30,000ms` または `hourly-collect` 経過 `> 20 分` または直近 10 呼出中 timeout `>= 3 件`。
  - **復帰条件**: 直近 15 分の Ollama P95 遅延 `<= 15,000ms` かつ timeout `0 件` が 2 周期連続。
  - **縮退動作**: 発動中はバックログ（`body-translate-backlog`, `pir-spotlight`, 非優先 `eventnews` 補完）を自動スキップし、**速報経路全体（`triage`・`triage_geo_rescue`・`article_summary`・`subject_harm_judge`、導入後は `victim_record`）** を最優先確保する。
  - **関門不能時の安全側フォールバック**: 関門（`subject_harm_judge` / `victim_record`）がタイムアウト等で判定不能の場合は **`#alert` には送らず「未確認（縮退判定）」と明記して `#japan-watch` へ送り、`articles.overload_recheck_pending = 1` 列へ記録** し、復帰後に次周期で自動再判定する。
- **Claude Bridge 停止縮退**: `dialog` は既存 `FallbackLLMClient` で `gemma4:26b` 自動縮退、週次 Opus 盲検は延期キュー化（本体パイプライン不停止）。公開面ビルド失敗時は前回正常版を維持し `#ops` 通知。
- **敵対的入力回帰テスト (`tests/unit/test_prompt_injection_resilience.py`)**: 収集本文内へのプロンプト注入（システム指示上書き・架空 CVE/組織挿入・ツール呼出誘導）に対し、`five_slot` 境界分離・構造化スキーマ・出力決定論関門・read-only ツール固定が遮断することをテスト固定。

---

## 3. P1-3：L0 共通プロンプト基盤・`s27_structural_gates` 4 旗・`geo_rescue` 是正

1. **共通プロンプト基盤 (`W3-D1`/`W3-D2`)**:
   - Opus Go 済の [06_wave3_sft_overview_design.md](../workflow_prompt_optimization/06_wave3_sft_overview_design.md) / [07_wave3_sft_detailed_design.md](../workflow_prompt_optimization/07_wave3_sft_detailed_design.md) をそのまま実装：
     - `src/prompts/v2_compiler.py`（全 15 DB rubric＋33 code-owned spec の単一コンパイル、`ioc_llm_verifier_rubric` キー統一、48-spec `{{}}`/`{%` ゼロ漏れゲート。**※Phase 1 時点では本番プロンプトへ未接続の shadow/compile 基盤として配備し、現行本番出力と 100% 一致することを単体テスト固定**）
     - Compact Slot 4 導入
     - `scripts/eval_wave3_sft.py` 整備（`format=schema`・Disjoint Split 1..6 対応）
2. **`s27_structural_gates` 4 旗 `$0` 層化評価 (`scripts/eval_s27_structural_gates.py`)**:
   - 12 月ホールドアウトで `CI_POSTURE_SIGNAL_V2`, `IMPORTANCE_RECOVERY_SUMMARY_V2`, `VULN_SUBJECT_SCOPE_V2`（＋`vuln_notability` P1 18 日集計）, `DETECT_NONCLAIM_GATE` の反転差分を全抽出＋Opus 盲検。
   - 採用基準（正当率 `>=85%`・`DETECT_NONCLAIM_GATE` は誤スキップ 0 件）通過分を `code_default=1`（必要時 `RULE_VERSION` 1 回更新）、却下分は 10 項目削除。
3. **`geo_rescue` `qc`/`qd` 弱点診断・是正 (`scripts/audit_geo_rescue_qc_qd.py`)**:
   - 429 行＋12 月標本で `qc`/`qd` 誤判定を Type A（質問文曖昧）/ B（KB 解決済）/ C（モデル能力）/ D（ラベル誤り）へ分類。
   - Type A/B の修正（`$0`）で目標達成すれば `geo_rescue_model.json`（旧 s26r）の非使用を確認して退役（レーン A3 が `geo_rescue_model_gemma4.json` のみ使用することを検証）。Type C 残存時は Phase 2 のモデル比較へ引き継ぐ。

---

## 4. P1-4：L1 実装（`victim_record` 監査・戦域属性実装・レーン判定器・Morning Triage View）

> **重要**: `P1-5`（翻訳オンデマンド化）・`P1-6`（`event_news` 優先差分）・`P1-7`（チャット戦域照会）の **すべてが本節の完了を前提とする**。

1. **`article_victims` テーブル DDL＆shadow 書込前倒し＋十分性監査 (`P1-12a` → `P1-12b`)**:
   - **P1-12a（DDL・shadow 書込前倒し）**: Phase 4 から `article_victims` テーブル DDL（`03 §3.1` 定義、`schema_sql.py`/`pg_schema.py`/`data_registry.yaml`/`fill_rate_audit.py` 同時登録）と `Step.VICTIM_RECORD` shadow 書込を本工程へ前倒し実装し、`confirmation` の永続保存先を確保する。
   - **P1-12b（60 記事監査 `scripts/audit_victim_record_v5_fusion.py`）**: 12 月層化 60 記事（E1 委託先型 20 / 複数被害 20 / 海外単一・CI 20）で `s27det28c` `victim_record` v5.1 × `local_kb` 行単位解決を C1〜C12 基準で検証。
   - **合格時**（`check_record` 違反 `<5%`・E1 誤発火 `0/20`・`local_kb` 空欄救済 `+15pp` 以上）→ 公開面への `article_victims.confirmation` 接続を有効化し、`confirmed` 組織の公開面マスクを自動解除する。
   - **不合格時の分岐（ブロック回避）**: 不合格なら **公開面は全件 fail-closed を維持したまま、`P1-14` のレーン A1 は現行 `importance_v2`＋`local_kb` ベースで続行** し、`victim_record` 改善を Phase 2/3 のモデル課題へ引き継ぐ。
2. **戦域・主題国・レーン保存列の実装＋過去 90 日以上決定論遡及（新ステップ 0・新表 0・LLM 0 呼出）**:
   - 既存の `articles` テーブルへ `subject_country_iso TEXT`・`theatre TEXT`・`lanes_json TEXT` 列（nullable、ライブ PG で既存列との衝突なし確認済）を追加し、`judgment_classify` 出力および決定論ルール（`geo_rescue_cues`＋`local_kb`）から格納する（多言語表記揺れは `local_kb` Wikidata 多言語ラベル＋NTA＋アクター辞書 421 体で統一）。
   - `scripts/backfill_theatre_90d.py` は過去 90 日（ライブ実測 `29,689` 件）に対して **100% 決定論（LLM 0 呼出：`geo_rescue_cues`＋`local_kb`＋既存 `article_entities`/`title`/`summary` 規則、所要 `<30 秒`）** で遡及付与し、E3 混入率（47% → `<10%` 目標）を検証する。
   - **P1-12b 合格時の過去記事扱い**: `article_victims` 行のない過去被害記事の扱い（公開面非表示のまま新着から適用 vs 直近 30 日のみ遡及付与）は `P1-12b` 承認時に明示決定する。
3. **レーン A1〜A4 / B 判定器・理由タグ・日次上限の実装 (`src/cti/lane_classifier.py` 新設)**:
   - `config/cti/lanes_and_theatres.yaml` を読み込み、全記事/事象へ決定論で `lanes`（例: `["A1:jp_confirmed", "B:pir_03"]`）と `priority_rank` を算出し **`articles.lanes_json` へ永続格納**（`P1-15` の翻訳 SQL はこの列を参照）。
   - A3/A4 の即時 Push 例外条件と、レーン別日次上限（超過分折りたたみ＋総件数返却）を実装。
4. **ダッシュボード Morning Triage View 実装 (`frontend/src/pages/DashboardPage.tsx` + `src/ui/services/overview.py`)**:
   - 朝夕 5 分の単一起点として、トップ上段に **「今日の必読（レーン A1〜A4 理由タグ付・日次上限/折りたたみ）」**、中段に **「PIR/SIR 重要変化（レーン B）」**、下段に **「海外軍事×CTI 注目（戦域別・平常時基準率付）」** を配置し、各項目から記事詳細（先行翻訳済）・専門盤・チャットへ 1 クリック遷移できる導線を実装。

---

## 5. P1-5：需要駆動翻訳・`hourly-upkeep` 順序変更・差分 `pir-spotlight`（切戻し条件付）

1. **`body_translate_backlog.py` のレーン A/B 優先化**:
   - 有効化前に、既存の未訳記事（ライブ実測 30 日 `108` 件）へ `articles.lanes_json` を決定論遡及付与して漏れを防ぐ。
   - 対象取得 SQL を「無条件全未訳記事」から **「レーン A1〜A4 または レーン B 該当の未訳記事のみ（新しい順）」** へ変更（残り ~85–90% は既存オンデマンド API `src/ui/api/article_ops.py` で閲覧時即時翻訳・キャッシュ。Tier1 認証済 `readonly` からも `remote_allowed` で起動可）。
   - **ロールバック契約**: 環境変数 `BODY_TRANSLATE_LANE_ONLY`（`1|0`, `decide_by: '2027-02-28'`）を設け、オンデマンド翻訳 P95 `> 25s` または失敗率 `> 5%` が 24h 継続したら `0` へ即時切戻し。
2. **`hourly-upkeep` 順序変更 (`src/scheduler/job_registry.py:849`)**:
   - `"body-translate-backlog"` を `hourly-upkeep` の先頭から **末尾（オフピーク）** へ移動し、速報帯の `severity-axes-hourly`・`ledger-reassess-hourly`・`hourly-collect` との Ollama 競合を解消。
3. **`pir-spotlight` の差分トリガ化 (`src/spotlight/runner.py`)**:
   - `run_pir_spotlights` 内で各 PIR の最終生成時刻（`generated_at_by_pir[p.id]`）以降に新規一致記事（または更新事象）が **0 件の PIR はスキップ（`skipped_unchanged`）** する決定論判定を追加（週 1 回の強制リフレッシュは維持）。

---

## 6. P1-6：需要駆動 `event_news`（`REWRITE_MODE` 盲検後・5 条件差分更新・切戻し条件付）

1. **事前必須盲検**: `v05_v19_rewrite.md` に沿い `EVENTNEWS_REWRITE_MODE=always` vs `drop_first` を 12 月標本 `n=40` で Opus 盲検比較し、品質非劣性（勝率・根拠違反率悪化なし）を確認する。
2. **レーン A/B＋複数報道優先 & 5 条件差分更新 (`src/eventnews/runner.py` / `stale_regen.py`)**:
   - 単独記事かつレーン A/B 非該当（低重要度）は `event_news` 散文生成をスキップし、UI は L1 要約を表示。
   - 再生成トリガを **① 新記事/新事実追加、② 撤回、③ 訂正（`stale_reason`）、④ 確認度低下、⑤ 事象分割** の 5 条件に統一。
   - **ロールバック契約**: 48–72h 観測で O3 根拠整合違反 `> 2%` または保存遅延悪化時は即座に旧モードへ切戻し。

---

## 7. P1-7：対話 2 ツール実装 & 主要 `final` 死分岐 ~35 本焼却

### 7.1 `src/assistant/tools.py` へ 2 新ツール追加（非 SFT 即効価値）
1. **`actor_graph_neighborhood`**:
   - 引数: `name: str`（別名可、clamp 200 字）, `days: int`（1..365, 既定 120）, `limit: int`（1..15, 既定 8）, `include_incident_edges: bool = True`。
   - `event_edge_records`＋`relations_by_event` から **`edge_type IN ('same_actor', 'incident')` のみ** を取得（**`lineage` は SQL/Python 両方で恒久除外**）。関連被害組織の `kb_entities` 静的属性を補助添付。
2. **`theatre_cyber_timeline`**:
   - 引数: `theatre: str`（10 戦域 enum 厳格検証）, `nation: str = ""`（`cn|kp|ru|ir|""`）, `days: int`（7..90, 既定 14）。
   - **`EVENT_TS_EXPR`（事象発生/初報時刻）を錨** に、① 該当戦域の海外軍事・安全保障事象（`QW`/`QC`/`QD`）と ② 該当注視国系アクター／標的国のサイバー事象を並列 JSON で返却。
   - **必須付帯値**: 当該戦域の **直近 90 日週平均ベースライン件数** と **実カバー日数 (`baseline_coverage_days`)** を併記し、`note: "並列表示のみ・因果関係は未確認"` を必ず付与（黒海等常時活発戦域での見かけの相関を防止）。

### 7.2 主要 `final` 二値トグル ~35 本の焼却 + ラチェット型再膨張防止ゲート
- L0/L1/L2・プロンプト経路に直結する `final` 二値トグル（`*_COMPOSER` 14 本・`AXES_FROM_BODY`・`EVENTNEWS_SUBJECT_SCHEMA`・`EVENTNEWS_SPLIT_DISCREPANCY`・`DEDUP_CLUSTER_SKIP`・`DECISION_PROBE_GEMMA4_FORMAT`・`KB_*` Stage 1 完了分 5 本 等、計 ~35 本）の旧分岐を AGENTS.md §7 の 10 項目削除手順で一括撤去。
- **`tests/unit/gates/test_flag_governance.py` 強化（ラチェット方式）**:
  - ① 残存する `final` 二値トグル（Phase 4 焼却予定の ~41 本＋常設安全スイッチ ~5 本）を `tests/unit/gates/allow/final_binary_toggles.txt` に明示列挙し、**そこからの増加を 1 本でも禁止（ラチェット）** して、Phase 4 (`P4-05`) で安全スイッチ ~5 本のみへ縮減する（Phase 1 時点で即落ちしない設計）。
  - ② 新設非 `final` 旗に `decide_by` が必須であることを機械強制する。

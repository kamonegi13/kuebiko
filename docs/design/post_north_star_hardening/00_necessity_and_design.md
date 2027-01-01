# Post–North Star 必要性評価・統合設計書 v3.1（実コード突合＋Opus 2 段階監査反映・最終確定版）

> **[クローズ / 統合済 — 2027-01-01]**: `H7`/`B1`/`B2a`/`B2b`/`B3 Phase 1`/`B4`/`A1..A4`/`C`/`R1..R5` はすべて本番反映済（`39e307bd`..`a12bf704`）。唯一の残件である **Step B3 Phase 2（CSP 強制切替）** は唯一の統合マスター計画 [04_master_worklist_by_phase.md](../north_star_master/04_master_worklist_by_phase.md)（`P4-09`）へ移管済。以後の更新は行わない。
> **作成日**: 2026-12-31（`HEAD = a0f414e6`、GitHub Actions CI `52976295550` 全緑確認済）
> **監査履歴**:
> 1. 実コード 2 系統突合監査（Track 1 / Track 2〜4 全対象ファイル行単位検証）
> 2. Opus 独立設計監査 第 1 回（`data/eval/opus_audit_post_north_star_v2.md`、必須修正 17 件・YAGNI 8 件を反映）
> 3. Opus 最終確認監査 第 2 回（`data/eval/opus_audit_post_north_star_v3_signoff.md`、追加必須 7 件＋実装詳細 5 件＋実行順最適化を本書 v3.1 へ完全反映 → 全 Step **Go** 条件充足）
> 4. **スコープ除外**: 利用者方針により **外部（オフサイト）バックアップは今回対象外**。

---

## 0. ライブデータ再確認 & 実コード監査で見つかった重要事実

### 回復済・健全確認済（対処不要）
- **GitHub Actions CI (`52976295550`)**: `python: success` / `frontend: success` 全緑。
- **`grok-briefing`**: 直近 12 回連続 `succeeded`。
- **`rocket-boys.co.jp` 遮断**: 12/28〜31 は 106/106 正常・遮断 0 件（単一媒体集中 63.9% の構造課題のみ 4A で対処）。
- **ESET / Jamestown / arXiv / ZDI**: 現行 `source_key` は全 4 本 `HTTP 200`・`streak=0`（実原因は URL 変更前の孤立 4 行）。
- **PIR 全 24 本**: `EVENT_TS_EXPR` 錨で最大 7d **`8.9%`**、全本 15% 基準内で健全（再編集不要）。
- **翻訳失敗 (`translate_attempts`)**: `P1-DEPLOY-B` 以降の失敗は 1 件のみ。

### 実残存・新規発見のライブ欠陥（今回解決する核心）
1. **既存の隠れセキュリティ境界露出 2 件（Opus 指摘 C4・H7、最優先修正対象）**:
   - **C4**: `readonly` コンテナが Docker 内部ネットワーク経由で `http://kuebiko:8000` へ無認証到達可能。`kuebiko_ro` だけでは迂回されるため、転送専用ポート＋共有シークレットでの隔離が必要。
   - **H7**: `GET /api/v1/sources/proxy_page`（SSRF 検証と `READ_ONLY=1` 無効化は実装済）が応答ヘッダ `Content-Security-Policy: sandbox allow-scripts` を返しておらず、直接アクセス時に同一オリジン実行リスクがある。
2. **North Star 実装済だが未結線／バグで空回りしている機能**:
   - `public_safety_filter.py` / `public_suppressed` の公開面未結線（1A）
   - `lane_classifier.py` のライブ取込未結線（1B）
   - `article_victims` 0 行のまま毎時未稼働（1C）
   - `alert_demotion.py:62,77-82` の metadata キー誤参照（`_severity_axes` / `routing_snapshot`）、`claimed_only_guard.py:66-72` の非日本→`japan_watch` 誤降格、`event_alert_cooldown.py:145` の `confirmation="confirmed"` ハードコード（1E）
   - `sources.py:74` の存在しない列 `triage_rejections.created_at`（実列 `ts`）参照、4 モニターの無音例外、孤立 `source_fetch_health` 4 行、`ops_notices` 23 件の永久警告（1F）

---

## 1. 最終スコープ & YAGNI 削減結果

Opus 監査の過設計（YAGNI）判定を採用し、価値の低い複雑さを削ぎ落として **高 ROI・安全確実な範囲** に絞り込んだ。

| 区分 | 対象 | 採否理由 |
|---|---|---|
| **実施（先行 / Wave B1-B2 前倒し可）** | **C4**（`readonly`→`full` 転送専用ポート＆トークン隔離）、**H7**（`proxy_page` 応答ヘッダ `CSP: sandbox allow-scripts`） | 既存環境のセキュリティ露出。影響範囲が狭く即効性が高い。 |
| **実施（Wave A: A1→A4）** | **1F**（モニター修正・`sources.py` バグ・孤立行掃除・`notify.abandoned`）、**1D**（`MorningTriageWidget`・10 戦域統一・キャッシュキー分離）、**1B**（単一関数でのレーン分類結線＋90 日バックフィル）、**1C**（独立 `victim_record` ジョブ＋ransomware 決定論書込＋30 日 shadow 時計）、**1A**（切替時刻方式＋SQL 全除外＋`X-Public-Safe-Applied` 契約＋パージ手順）、**1E**（`alert_demotion` / `claimed_only_guard` / `event_alert_cooldown` 修正＋再生検証＋`stale_regen` 変化判定） | North Star 完遂と実バグ修正の必須セット。 |
| **実施（Wave B: B1→B4）** | **2A**（fail-closed＋`tier1_write` 監査必須化）、**2B**（Host/CSRF 検査・レート制限・JWKS クールダウン・CSP `Report-Only`→段階強制）、**2C**（転送専用ポート・`/translate` 非同期/タイムアウト整備・`kuebiko_ro` 表単位最小権限＋`restore_db.sh` ロール復元）、**2D-Local**（`restore_db.sh` trap・`rehearsal_stale` 統合・sidecar 監視・`offsite_stale` 無効化可）、**3A（厳選）**（実効索引 5 本＋`app_config_versions` 全キー圧縮＋`data_registry.yaml` 旧 30 表削除）、**3B**（CI 並列化＋キャッシュ＋pytest 警告 80 件根本修正）、**3C（厳選）**（Leaflet＋重い画面の `React.lazy`＋`ErrorBoundary`＋`/assets/*` 404＋`Dockerfile` `npm ci`） | AGENTS.md §12 契約違反解消・防御強化・開発速度向上。\$0。 |
| **実施（Wave C）** | **4B**（履歴テーブル不要の軽量 FIRST EPSS 日次同期＋`(vendor, product)` ウォッチリスト）、**4A**（IPA / 国家サイバー統括室 / 警察庁 / PPC の現行 URL 確認後追加＋TDnet は規約確認後の 2 週間表題試行） | 国内一次情報補完と KEV 前 CVE 昇格。\$0。 |
| **YAGNI 廃止・延期（今回やらない）** | ・**`org_identity_cache` / `event_pair_cache` 結線**（既存 `org_identity_pairs` / `pair_probes_v2` と二重管理になるため不採用）<br>・**`same_actor_context` テンプレート変更**（旗 `off` のままプロンプト変更リスクを負わない）<br>・**`overload_guard` 自動スキップ**（過負荷実測なし。1C 締切時刻を優先し将来必要時のみログ計測から開始）<br>・**`cve_epss_history` テーブル**（H13 により当日＋7 日前 CSV ストリーム方式で完全代替）<br>・**日次手動 `VACUUM`・未実証索引（`WHERE public_suppressed=1` 等）**（PG `autovacuum` 調整で十分、部分索引は `COALESCE=0` に効かない）<br>・**全 20 画面一括 lazy 化**（Leaflet＋重い画面に限定）<br>・**外部（オフサイト）バックアップ全般**（利用者方針で対象外） | 運用負債・二重管理・未実証の複雑さを徹底排除。 |

---

## 2. 横断制約（自動関門・既存テスト整合）

1. **サイズラチェット 0 残余回避**（`tests/unit/gates/test_size_ratchet.py`）: `repo_eventnews.py`, `repo_articles.py`, `repo_dedup.py`, `job_registry.py`, `pipeline_runner.py`, `articles_feed.py`, `eventnews.py`（残余 0 行）、`app.py`（残余 1 行）へは新規ヘルパモジュール切り出し・既存ブロック抽出で対応する。
2. **Allowlist & 境界テスト**: `tests/unit/gates/allow/step_call_sites.txt:2` から `VICTIM_RECORD` 削除、`tests/unit/test_eventnews_boundary.py::_ALLOWLIST` 登録、`src/ui/write_policy.py` 分類、`config/data_registry.yaml`（`purge` は `registry|custom|cascade|none` のみ）＋PG/SQLite 両 DDL 同時登録。
3. **ホスト側 Claude bridge 維持**: `com.cti.claude-code-bridge.plist` (`127.0.0.1:8010`) は絶対に削除しない（AGENTS.md §14）。

---

## 3. 詳細設計（デプロイ順 `A1 → A4`, `B1 → B4`, `C` に沿った分割仕様）

### Step A1：モニター修正・隠れバグ修正・Dashboard/戦域統一（1F ＋ 1D）

#### 1F. モニター・通知・孤立ソース整理
- **4 モニター無音例外廃止**（`recall_audit.py`, `pir_lifecycle.py`, `source_sn.py`, `storage_growth.py`）:
  - 無ログ `except Exception: return None` を削除し `finding_runner.py` の `jobs.monitor_failed:<name>` で検知。
  - **H5 対策**: `finding_runner.py` でモニターごとに例外時の安全な後始末（独立接続／失敗時 rollback）を保証し連鎖 `InFailedSqlTransaction` を防止。
  - `recall_audit.py`: 直近 24h の `triage_rejections` を読み Python で `geo_cue_reasons(title, "")` を評価。
  - `pir_lifecycle.py` / `source_sn.py`: `a.created_at` → `EVENT_TS_EXPR`、`pir_lifecycle.py` 分母を `COUNT(DISTINCT a.article_id)` へ統一。
  - `storage_growth.py`: 内側 `try/except` によるトランザクション汚染を除去。
- **`sources.py:74` 修正**: `triage_rejections WHERE created_at >= ?` → **`WHERE ts >= ?`** へ修正（**H5**: 初稼働となるため、まずライブ実測値で閾値を確認し誤報しないことを確認する）。
- **`source_fetch_health` 孤立行の安全掃除（M4 対策）**:
  - 現行 DB 設定（`feeds`/`watchers`/`scrapers`）から有効 URL 集合を取得。**取得が空または例外時は掃除を中止（fail-safe）**、削除割合が全体の 20% 超なら中止、URL 正規化差・一時無効化直後を考慮し `updated_at < now - 48h` の行のみ対象とする。
- **滞留 `ops_notices` 23 件の根本解消（H4 対策）**:
  - `sent = -1` は使わない（truthy 誤認防止）。`ops_notices` へ **`expired_at TEXT DEFAULT ''`** 列（PG+SQLite）を追加し、`daily-maintenance` で「30 日超 または `attempts >= 5`」の未送信行へ `expired_at` を記録する。
  - **送信処理側 (`repo_ops_notices.py`) でも `AND COALESCE(expired_at, '') = ''` を必ず条件に加え**、退避済行を再送しない。
  - `queue.py` は `sent = 0 AND COALESCE(expired_at, '') = ''` を `notify.unsent` としつつ、**直近 24h に `expired_at` が付いた行（配信断で 5 回失敗した通知）を `notify.abandoned` として 1 件に集約発報**し、無音故障を絶対に作らない。既存 23 件は内容確認のうえ退避する。

#### 1D. `MorningTriageWidget` & 戦域 10 軸統一
- **`dashboard_layout.py`（C3 キャッシュキー修正込み）**:
  - `_DEFAULT_WIDGETS` 先頭へ `morning_triage` 追加（後続 `y` シフト）。※既存保存済レイアウトへは反映されないため、デプロイ後に UI ツールボックスから手動追加する（L2）。
  - `/api/v1/dashboard/morning-triage` の SWR キャッシュキーに **`(db_path_or_default, public_safe, auth_tier, hours)`** を必ず含め、認証済データと匿名データの混線を構造的に遮断する。
- **UI 改善**（`morningTriage.tsx`, `DashboardPage.tsx`, `ThreatSituationPage.tsx`, `TheatreCorrelationPanel.tsx`, `MapPage.tsx`）:
  - セマンティックトークン化、`reason_tags` バッジ、`baseline_coverage_days` 表示、`GlobalWindowSelector` 連動（`Math.min(days * 24, 168)` 上限明示）、WebSocket invalidation へ `["morning-triage"]` 追加。
  - `theatre_correlation.py` を `config/cti/lanes_and_theatres.yaml` の正規 9 戦域（`none` 除外）＋`articles.theatre` へ統一（`test_theatre_correlation.py` / `TheatreCorrelationPanel.test.tsx` 更新）。
  - `ThreatSituationPage.tsx` は `isStatic` 時に空 `<section>` 見出しごと非表示、ライブエラー時は `<QueryError>` 表示、`MapPage.tsx` にも `cap.mode !== "static"` ガード付きで戦域相関パネルを追加。

---

### Step A2：単一関数レーン分類 ＆ 独立 `victim_record` ジョブ始動（1B ＋ 1C）

> **重要（C2 / H12）**: この段階では 1A の公開切替時刻をまだ設定しない。まず 1B・1C を稼働させ、処理率と遅延が安定していることを実測確認してから A3（1A 切替）へ進む。

#### 1B. 単一関数によるレーン分類の統一（H6・M5 対策）
- 新設 `src/cti/lane_persistence.py` に **`recompute_and_save_article_lanes(repo, article_ids: Sequence[str])`** の**単一関数**を用意する。
  - DB（`articles`, `article_entities`, `article_severity_axes`, `kev_observations`）から全入力を一括読込して `classify_article_lanes()` を呼び、`lanes_json` / `theatre` / `subject_country_iso` を更新する。
  - これにより「通常取込（`persistence.py` `_persist_article_entities` 直後）」「`ransomware_ingest.py`（`add_article_entities` 直後）」「`severity_axes_job.py`（axes 保存直後）」「KEV 更新後の該当 CVE 記事再計算」「`lanes_json IS NULL` の取りこぼし拾い」の **全経路が完全に同一入力・同一ロジック** となり、部分入力による上書き消失が構造的に起きない。
- **バックフィル（M5 対策）**: 14 日ではなく **90 日分** を `scripts/backfill_theatre_90d.py --days 90 --apply` で一括充填する（LLM 不使用・数秒）。これにより戦域 90 日ベースラインの偽陽性と読取時フォールバック依存を解消する。

#### 1C. 独立 `victim_record` ジョブ & C1–C7 shadow 始動（H1・M1・M2 対策）
- **開始前必須（M1）**: `victim_record.py:164` の `is_harm_confirmed` と `victim_shadow.py:118` の確認度判定を**実装開始前に単一関数へ統一**し、30 日計測の途中変更をゼロにする。
- **スキーマ拡張（M2・H1）**（`north_star_schema.py` PG+SQLite 両対応）:
  - `articles` へ 3 列を追加：`victim_record_checked_at TEXT DEFAULT ''`, `victim_record_model TEXT DEFAULT ''`, `victim_record_attempts INTEGER DEFAULT 0`。
- **構造化ソースの 0-LLM 決定論書込（H1 省力化）**:
  - `src/sources/ransomware_ingest.py` は `inc.victim` が構造化済のため、取込時に LLM を使わず直接 `article_victims`（`confirmation='claimed_only'`, `role='subject'`）＋KB 解決＋`victim_record_checked_at` を書き込む。
- **独立ジョブ配置（H1 配置・占有・無音化対策）**:
  - `job_registry.py` から既存定義ブロックを小型モジュールへ抽出してサイズラチェット枠を空け、**独立ステップ `victim-record-hourly`** を `hourly-upkeep` チェーン（`severity-axes-hourly` 直後、`body-translate-backlog` 前）へ登録する（`test_job_registry.py`・`test_p1_15_demand_driven.py` 整合）。
  - 新設 `src/ui/services/victim_record_job.py`:
    - **選択条件**: `articles a LEFT JOIN article_severity_axes s ON s.article_id = a.article_id` で `a.status = 'posted' AND COALESCE(a.victim_record_checked_at, '') = '' AND COALESCE(a.victim_record_attempts, 0) < 3 AND COALESCE(s.scope, '') <> 'no_victim'` かつ（`victim_org` あり OR `category IN ('breach','incident','apt','apt_leak','malware')`）。**`ORDER BY EVENT_TS_EXPR DESC`**（公開候補の新着を最優先）。
    - **件数＋時間締切の二重上限**: 1 回あたり最大 `VICTIM_RECORD_HOURLY_CAP=25` 件 **かつ** ジョブ全体締切 **300 秒**、1 件タイムアウト **45 秒**。推論中は DB トランザクションを保持しない。
    - **失敗時の詰まり防止**: 例外・タイムアウト時は `victim_record_attempts += 1` を記録し、3 回失敗で自動スキップ（毎時 25 枠の詰まりを完全防止）。正常完了（`victims=[]` 含む）時は `victim_record_checked_at` と `victim_record_model` を記録し、`evaluate_article_victims_shadow()` を実行。
    - **可視化・停滞監視**: 処理数・失敗数・残滞留数を構造化ログ＋`job_run_log` へ記録し、滞留が閾値超過（例：切替後の未処理被害記事が 3 時間以上滞留）または全件失敗時に `ops/monitors/` で警告発報。30 日卒業条件に **処理率 >= 95%** を含める。
  - `tests/unit/gates/allow/step_call_sites.txt:2` から `VICTIM_RECORD` を削除。

---

### Step A3：Tier0 公開面 fail-closed & 緊急パージ完全化（1A、C1・C2・C3 対策）

> **前提（A3 切替ゲート）**: Step A2 稼働後に取り込んだ対象記事（分母）で **`victim-record-hourly` 処理率 >= 95%** を確認し、**かつ `confirmed` 判定の標本を目視確認して実名誤露出がないことを確認**してから切替時刻（`PUBLIC_VICTIM_GATE_SINCE`）を設定する。

1. **全公開・ミラー API の fail-closed 契約（C1 対策）**:
   - `READ_ONLY=1` かつ匿名アクセス時は、クエリパラメータ有無に依存せず **サーバ側で `public_safe=True` を強制適用** する（未指定による迂回を不可能にする）。
   - `export_mirror.py` が呼び出す全 API（`articles`, `eventnews`, `geo`, `intel-graph`, `dashboard`, 検索、詳細取得、統合レポート）へ `public_safe` フィルタを実装し、**共通ミドルウェアではなく実際にフィルタを実行したハンドラ／ヘルパ側で** **`X-Public-Safe-Applied: 1`** ヘッダを付与する。
   - **`export_mirror.py` は `X-Public-Safe-Applied: 1` ヘッダが無いレスポンスを受信した瞬間に異常終了（fail-closed）** し、未対応 API からのサイレント漏洩を物理的に不可能にする。
   - `EventItemRecord` / `ArticleRecord` への `public_suppressed` 読込は欠損時に既定 `0` とせず **列欠損なら `KeyError` 例外** とする（`public_safety_filter.py:55` の `sanitized_fields` も `field(default_factory=dict)` へ修正）。
   - **網羅テスト**: 全 GET ルートを列挙し、`public_suppressed=1` の記事/事象に埋めたカナリア文字列が `public_safe=1` 応答に 1 文字も現れないことを検証する `tests/unit/test_public_safety_wiring.py` を追加。
2. **切替時刻方式（取込時刻基準）& SQL 全除外 & 公開検索マスク（C2 対策）**:
   - 切替時刻 **`PUBLIC_VICTIM_GATE_SINCE`（ISO8601 UTC）** は発行日時ではなく **取込時刻（`articles.created_at`）** と比較する（古い発行日の新着記事が緩い旧条件をすり抜けるのを防止）。
   - **切替時刻以降の被害系カテゴリ記事**の SQL 公開条件（`no_victim` や正当な `victims=[]` 記事の誤遮断防止）：
     - `COALESCE(s.scope, '') = 'no_victim'`（1C 対象外の非被害記事はそのまま公開可）
     - **OR** `COALESCE(a.victim_record_checked_at, '') != ''` **AND**（`article_victims` 行が 0 件［正当な被害者なし解析記事］ **OR** `article_victims` に `confirmation = 'confirmed'` が 1 件以上［混在時の未確認名はマスク］）
     - 上記を満たさない新着（未処理または未確認被害者のみ）は SQL 層で保留・非公開とする。
   - **切替時刻以前**の既存記事は、`public_suppressed = 0`・Grok 単独除外・`ransomware.live` 除外・`claimed_only` 除外・`article_victims` 存在時は `confirmed >= 1` を SQL 層で強制する。
   - **除外条件は 100% SQL の `WHERE` 句（`LIMIT/OFFSET` 前）に置き**、Python 層は `scrub_unconfirmed_names()` によるマスクのみ担当する（ページング空バッチ途中終了を根絶）。
   - **公開検索の漏洩防止**: 公開検索 API / 静的検索索引は生の `articles.title` / `summary` を直接 SQL 検索せず、**マスク済みの公開射影テキスト／公開検索索引のみ**を検索対象とする（伏せた社名で検索してヒット件数から存在を推測されるのを防止）。URL スラッグ・エンティティ・タグ・グラフノードも同様にマスクする。
3. **緊急パージ End-to-End 手順（C3 対策）**:
   - `scripts/purge_public_entity.sh` を以下の一連フローへ拡充する：
     1. DB 抑止（対象記事 `articles.public_suppressed=1` ＋ 抑止記事を 1 件でも含む親 `event_items.public_suppressed=1` — 再生成完了まで非公開固定）。
     2. **SWR キャッシュ即時無効化（`:8002` へ write ルートを足さない設計）**: DB `config_store`（または軽量メタ列）の単調増加カウンタ `public_purge_epoch` をインクリメントし、`:8001`・`:8002` 双方の SWR キャッシュキーに `public_purge_epoch` を含めることで、追加の write API なしに両プロセスのキャッシュを即時失効させる。
     3. `scripts/deploy_site.sh public --force` & `mirror --force` による再出力（旧ファイル削除含むクリーンビルド・Cloudflare Pages 再配備）。
     4. 外形確認（指定カナリア文字列が生成物・公開 URL に残っていないことを自動検査し終了コード返却）。

---

### Step A4：通知降格・クールダウン・`stale_regen` の安全結線（1E、C5・H2・H3 対策）

1. **`alert_demotion.py` / `claimed_only_guard.py`（H2 対策）**:
   - `alert_demotion.py:62,77-82`: `meta.get("_severity_axes")` と `meta.get("routing_snapshot")` を正しく参照するよう修正。
   - `claimed_only_guard.py`: `enforce_claimed_only_routing(..., is_japan: bool)` で **`is_japan` を既定値なしの必須引数** とし、`#alert` 降格先を「日本 → `japan_watch`」「非日本 → `watch`」へ厳密分離。接頭辞 `[攻撃者主張・未確認]` の二重付与を防止。
   - `orchestrator.py`: 対象は `alert` と `japan_watch` のみとし、**`vuln` は対象外**（脆弱性速報へ被害確認度を適用しない）。
   - **安全ロールアウト（H2）**: 本番有効化前に過去 30 日分のライブ記事でドライラン再生スクリプトを実行し、降格・抑止対象一覧を目視確認する。`ALERT_DEMOTION_V2` 旗（`decide_by` 付き）と、毎日「止めた通知一覧」を確認できる監査ログ（再現率確認用）を備える。
2. **`event_alert_cooldown.py`（C5 対策）**:
   - **CVE 単独一致では抑止しない**（PoC 公開→翌日実悪用確認の続報を絶対に止めない）。同一事案判定は `event_item` または `(dedup_key)` または `(同一 victim_org かつ 72h 以内の同一攻撃種別)` に限定する。
   - **再送（昇格）条件を拡張**: ① `confirmation` の `claimed_only → confirmed` 昇格（`unknown → confirmed` は大量再送防止のため既定では昇格扱いしない旨を明文化）、② **`exploitation` の上昇（例 `poc → in_the_wild`）**、③ **KEV 新規追加**、④ **日本関連化（`jp=False → True`）**。
   - **履歴検索範囲**: `#alert` のみでなく全通知チャンネル（`alert`, `japan_watch`, `watch`）の直近 72h 履歴＋`article_severity_axes.confirmation`（未存在時は `ransomware.live` / 接頭辞）を参照し、降格済記事からの昇格検知を確実に到達可能にする。
3. **`stale_regen.py`（H3 対策）**:
   - 状態ではなく **変化（タイムスタンプ比較）** で判定する：
     - `has_correction`: `latest_valid_version.created_at IS NULL` または `MAX(event_item_versions.invalidated_at) > COALESCE(latest_valid_version.created_at, '')`
     - `was_split`: `event_item_members` の `join_signal LIKE '%split%'` 記録時刻 `> COALESCE(latest_valid_version.created_at, '')`（`related_to IS NOT NULL` のみでは再生成ループになるため使用しない）
     - 有効版がない（NULL）状態での再生成失敗ループを防ぐため、再生成失敗の試行上限（例：3 回）を設ける。
   - `should_skip_solo_non_lane_prose()` は `lanes_json IS NULL`（未分類）時にスキップしない（fail-open to prose）。

---

### Step H7（単独先行）＋ Step B1：認証 fail-closed・Host/CSRF 検証・`proxy_page` 隔離（2A ＋ 2B 一部、H7・H8・L3）

> **分割デプロイ方針**: **H7（`proxy_page` 隔離）を単独で最優先デプロイ**し、その後 **B1（2A fail-closed・Host/CSRF・レート制限・JWKS）** を別デプロイで適用する（Host/CSRF 検証による正規通信への影響を切り分けるため）。

1. **Step H7（単独先行）：`proxy_page` 隔離（H7 対策）**:
   - `src/ui/api/sources.py:123` の `GET /api/v1/sources/proxy_page` レスポンスへ **`Content-Security-Policy: sandbox allow-scripts`** と `X-Frame-Options: SAMEORIGIN` を付与し、直接 URL を開いてもアプリと同一オリジンで動作しないよう完全隔離する。
   - **B3 共通 CSP 非重複**: 後続 B3 の共通 CSP ミドルウェアは `/api/v1/sources/proxy_page` に重ねない（nonce なし注入スクリプト停止防止）。また `VisualSelectorPicker` の `postMessage` 動作を実画面/テストで検証する。
   - `url_guard.assert_safe_public_url` のリダイレクト先・DNS 再解決と `READ_ONLY=1` での無効化をテストで固定する。
2. **Step B1：2A（fail-closed ＆ 監査失敗時拒否 L3）＋ Host/CSRF/レート制限/JWKS（H8）**:
   - `read_only_policy.py:303-305`: `POST /api/v1/assistant/chat`・`POST /api/v1/articles/{id}/translate` を `identity is None` で常に `403`（`verifier is None` でも fail-closed、`test_read_only_middleware.py` 更新）。
   - Tier1 write 時は `_record_audit(..., event="tier1_write")` を必須とし、**監査書込失敗時は閲覧と異なり `503`/拒否とする**（L3 対策）。
   - 新設 `src/ui/security_middleware.py`（純粋 ASGI ミドルウェア、ストリーミング/SSE 非阻害）：
     - **Host 許可リスト**（DNS リバインディング対策）: `full` は `127.0.0.1:8001` / `localhost:8001` / `kuebiko:8000`、`readonly` は `ALLOWED_HOSTS`（環境変数、`PUBLIC_SITE_URL` のホスト等）のみ許可。
     - **Same-Origin CSRF（`POST`/`PUT`/`PATCH`/`DELETE`）**: `Origin: null` を明示拒否、`Sec-Fetch-Site: cross-site` を拒否、`Origin` がある場合は許可オリジン集合（開発時 `VITE_DEV_ORIGIN=1` 時のみ `localhost:5173`）と厳密一致確認。
     - **WebSocket Origin 検査**: `ws_router` 接続ハンドラでも同一オリジン検証を実施。
     - **レート制限**: `readonly` 側で `(subject_hash or client_ip)` 単位に適用（`/assistant/chat` 10/min、`/translate` 15/min、`/jobs/{id}/run` 6/min）。
     - **JWKS クールダウン**: `cf_access.py` で未知 `kid` 再取得後 60 秒クールダウン（初回未知 `kid` は従来どおり許可、`test_cf_access.py` 互換）。

---

### Step B2a（前倒し可能）：Docker ネットワーク物理分離・中継サイドカー ＆ `/translate` 非同期化（C4・H9 対策）

1. **Docker ネットワーク完全分離＋小型中継コンテナ `write-relay`（C4 対策）**:
   - 同一 Docker ネットワーク上の別ポートでは `readonly` 侵害時に `kuebiko:8000` への到達を防げないため、**`readonly` と `kuebiko` が共有ネットワークを一切持たないトポロジー**へ分離する：
     - `net_tunnel`: `tunnel` ↔ `readonly`
     - `net_db_ro`: `readonly` ↔ `postgres`（`kuebiko` は不参加）
     - `net_db_rw`: `kuebiko` / `backup` ↔ `postgres`（`readonly` は不参加）
     - `net_relay_in`: `readonly` ↔ `write-relay`
     - `net_relay_out`: `write-relay` ↔ `kuebiko`
   - **小型中継コンテナ `write-relay`**（非 root・`cap_drop: ["ALL"]`・`read_only: true`・超軽量 nginx または専用最小 ASGI アプリ）は、**共有シークレット `X-Internal-Proxy-Secret` を検証し、許可された下記経路のみを `kuebiko:8000` へ中継**する（その他全パスは `404`/`403` で物理遮断）：
     - `POST /api/v1/jobs/{id}/run`
     - `POST /api/v1/assistant/chat`
     - `POST /api/v1/articles/{id}/translate`
     - **`GET /api/v1/articles/{id}/translate/status`**（非同期翻訳のポーリング用 — H9 対策）
2. **`readonly` 側プロキシ安全化 & `/translate` 非同期化（H9 対策）**:
   - 外部からの `X-Kuebiko-*`, `X-Internal-*`, `X-Forwarded-*`, `Origin` ヘッダを除去して中継（full 側 CSRF での自己遮断・ヘッダ偽装防止）。
   - `/assistant/chat`: `readonly` 側で許可フィールドのみ（`question`, `session_id` 等）を再構成して **`model` フィールドを完全除去** し、タイムアウト `120.0s` で転送（JSON 応答確認済）。
   - `/articles/{id}/translate`: Cloudflare 100 秒応答上限を回避するため、キャッシュ済なら `200` 即返却、未翻訳なら **`202 Accepted`（同一 `article_id` 重複実行防止ロック付きバックグラウンド実行）** を返し、フロントエンドは **`GET /api/v1/articles/{id}/translate/status`**（`write-relay` 経由または `kuebiko_ro` が読める DB 状態）をポーリングして完了本文を取得する（`raw_path` 保持で URL 型 `article_id` を安全転送）。

---

### Step B2b（事前承認制 DDL）：`kuebiko_ro` 表単位最小権限化 ＆ `readonly` 硬化（2C 後半・H10 対策）

1. **PG ロール `kuebiko_ro` の表単位最小権限化（H10 対策）**:
   - 全表 `SELECT`・`ALTER DEFAULT PRIVILEGES` を避け、**公開・Tier1 閲覧に必要な表の明示的許可リスト**（Webhook URL や資格情報を持ちうる表を除外、`config_store` 内に機密が無いことを事前監査）のみ `GRANT SELECT` し、`access_audit` へ `INSERT`＋`USAGE, SELECT ON SEQUENCE access_audit_id_seq` を付与する。
   - **冪等ロール作成スクリプト**（`scripts/ensure_ro_role.sh`）を作成し、**`scripts/restore_db.sh` 末尾へ組み込み**、新クラスタ復元後も `readonly` が確実に起動できるようにする。
   - **コード 3 箇所の安全修正**:
     - `repo_base.py:77`: `READ_ONLY=1` 時は DDL スキップ＋起動時スキーマ版チェック（`docker-compose.yml` の `readonly` `depends_on: kuebiko: condition: service_healthy` で起動順を保証）。
     - `config_store.py:58-72`: SQLSTATE `42501` の無視は **`READ_ONLY=1` のときのみ限定**（full 側の権限設定ミスを隠さない）。
     - `app.py:561,596`: `cleanup_orphan_article_entities()` と `purge_old_dedup_entries()` を `if not READ_ONLY_FLAG:` でガード。
   - `readonly` から `./.env:/app/.env:ro` マウントを撤去し最小環境変数のみ渡す（`gen_compose_env.py`・`test_runtime_flags_registry.py` 整合）。`readonly` / `write-relay` / `tunnel` / `claude-bridge` へ `no-new-privileges:true`・`cap_drop: ["ALL"]` を適用（`postgres`/`backup` は対象外、`kuebiko` は Playwright 検証後）。

---

### Step B3：CSP 段階導入（`Report-Only` → 強制、2B 後半・H11 対策）

1. **フェーズ 1（`Content-Security-Policy-Report-Only`）**:
   - per-request nonce（HTML 応答は `Cache-Control: no-store`）を `app.py:1149`・`frontend/index.html:16`・`auth.py:52,81` へ注入。
   - `connect-src 'self' ws://<self-host> wss://<self-host>`（任意 `ws:`/`wss:` 禁止）、Google Fonts、`img-src 'self' data:`、`frame-src 'self'`。
   - 静的公開サイト（Cloudflare Pages `/news`・`/app`）には動的 nonce 発行サーバが無いため、静的ビルド向けにはインラインスクリプトの外部ファイル化または SHA-256 ハッシュ方式を採用する。
   - 実画面（ローカル・Cloudflare Access 認証済・ログアウト・`VisualSelectorPicker`・静的公開面）で Console 違反 0 件を確認する。
2. **フェーズ 2（強制切替）**: 違反 0 件確認後、`Content-Security-Policy` へ昇格。

---

### Step B4：CI 高速化・厳選 DB 衛生・フロント分割・ローカル信頼性（3A〜3C ＋ 2D-Local）

1. **3A（厳選）**:
   - `EXPLAIN` で有効な 5 本（`summary_embeddings(created_at)`, `shadow_events(ts)`, `event_draft_rejects(created_at)`, `job_run_log(ran_at)`, `article_victims(country_resolved, confirmation)`）を追加（`WHERE public_suppressed=1` は `COALESCE=0` に効かないため除外）。
   - 手動日次 `VACUUM` は廃止し、PG `run_logs` 等の表単位 `autovacuum` パラメータ調整のみ検討（M6）。
   - `app_config_versions` 全キー圧縮（最新 20 版保持）＋ライブ PG 0 表確認済の `config/data_registry.yaml` 旧 `_backup_*`/`_bak_*` 30 エントリ削除。
2. **3B（CI 高速化＋警告 80 件根本修正、M7・M8）**:
   - まず 21 分の CI 内訳（ruff / mypy / pytest / setup）を計測したうえで、`setup-uv` キャッシュ・`.mypy_cache`・Node 24 action SHA・`pytest-xdist`（`-n auto --dist loadscope`、PG テストは `KUEBIKO_PG_TESTS=0` の unit のみ並列）を導入。
   - `pyproject.toml` に `"unit"` マーカー追加（59 件解消）。
   - **`persistence.py:948`（M8 対策）**: `.close()` で握り潰さず、なぜテストのモックが coroutine を返しているか（`AsyncMock` に非同期でない `last_fetch_health` が自動生成されている点）を特定し、**テスト側のモック定義 (`MagicMock` / `spec`) を根本修正**して 21 件をゼロ化する。
3. **3C（厳選、M9 対策）**:
   - 全 20 画面一括ではなく、**`LeafletThreatMap`（`SituationGeoWidget` 経由を含む）・`MapPage`・`ThreatSituationPage`・`DeepDivePage`・`ConfigPage`・`IntelGraphPage`** の重い画面・地図群を named-export 対応 `React.lazy`＋`ErrorBoundary`（デプロイ直後の旧チャンク 404 時に 1 回だけ自動リロードするガード付き）で分割する。
   - `app.py` の SPA フォールバックで **`/assets/*` の不在時は `index.html` ではなく HTTP 404 を返す** よう修正（白画面・MIME エラー防止）。
   - `Dockerfile`: `npm ci --no-audit --no-fund`（`package-lock.json` 併用）＋ランタイム未使用の `git` 削除。
4. **2D-Local（ローカル信頼性、外部バックアップ対象外）**:
   - `scripts/restore_db.sh` の `trap` へ異常終了時の復旧手順（停止中コンテナ起動・`maintenance_pause.json` 解除）と `ensure_ro_role.sh` 呼出を追加。
   - 重複 `rehearsal_stale` 統合（`storage_growth.py` 側を削除し `host_findings.py` `backup.rehearsal_stale` へ一本化、`ok_ts == 0` 欠如検知を補完）。
   - `docker-compose.yml` の `backup` へ `healthcheck:` 追加、`host_checks.py` へ `backup`/`tunnel`/`claude-bridge` 監視追加（`container_backup` を `_CONTAINER_SUPPRESSED_BY_MARKER` へ登録）。
   - `OFFSITE_BACKUP_REQUIRED=0`（または `offsite.conf` 不在時の対象外モード）で `backup.offsite_stale` 偽クリティカルを抑止。`com.cti.claude-code-bridge.plist` は維持。

---

### Step C：CTI 本質価値の厳選拡張（Wave C: Track 4A〜4B、H13・M10 対策）

1. **4B. 履歴テーブルなしの軽量 FIRST EPSS ＋ `(vendor, product)` ウォッチリスト（H13 対策）**:
   - **`cve_epss_history` は作らない**。テーブルは `cve_epss (cve_id PK, epss REAL, percentile REAL, epss_7d_ago REAL, model_version TEXT, updated_at TEXT)` のみ（`data_registry.yaml` `purge: none`、PG+SQLite 両 DDL）。
   - `src/tools/epss_client.py`: 日次同期時に FIRST の **当日 CSV と 7 日前 CSV**（`epss_scores-YYYY-MM-DD.csv.gz`）をストリーム読込し、**「DB 記事に出現済の CVE」＋「ウォッチリスト該当 CVE」のみ**を抽出して `cve_epss` へ upsert する（数千行規模で PG 肥大化ゼロ）。
   - CSV 先頭コメントの `model_version` を比較し、**当日と 7 日前でモデル版が異なる場合は `delta_7d` 判定を自動無効化**（モデル刷新日の全件誤昇格を防止）。
   - **A2 昇格条件の適正化**: 単なる `epss >= 0.50` ではなく、**(a) `epss >= 0.50` かつ CVE 公開 180 日以内**、または **(b) `delta_7d >= 0.25` の急騰** に厳格限定し、古い有名 CVE のノイズ昇格を防ぐ。
   - `asset_watchlist`（`config_store`、`write_policy.py::_LOCAL_ONLY`、`config_history.py::_KNOWN_KEYS`）：`(vendor, product, criticality)` で既存 NVD キャッシュ＋**CNA affected / 記事テキストの製品名照合**を補助併用（NVD CPE 付与遅延を補完）。
2. **4A. 日本の公的一次ソース追加 ＆ TDnet 2 週間試行（M10 対策）**:
   - **期待効果の明確化**: 公的機関（IPA・国家サイバー統括室［旧 NISC、2025 年 7 月改組］・警察庁・PPC）は「脆弱性・制度・行政指導・大規模注意喚起」の一次裏付け強化であり、**個社侵害の `rocket-boys.co.jp` 63.9% 依存解消には直結しない**（効果指標を「一次ソース由来の公的注意喚起・漏えい公表捕捉率」と「個社侵害捕捉率」に分離定義）。
   - 上記 4 機関の現行 URL・RSS/HTML 構造を事前実測確認し、HTTP 200 安定取得を確認した 5 経路を seed 登録（IPA `https://www.ipa.go.jp/security/rss/alert.rdf`、国家サイバー統括室 `https://www.cyber.go.jp/`、警察庁サイバー警察局 `https://www.npa.go.jp/bureau/cyber/index.html`、PPC 注意喚起 `https://www.ppc.go.jp/news/careful_information/`・報道発表 `https://www.ppc.go.jp/news/press/`）＋ `source_reliability.yaml` へ `official` 登録済。
   - **TDnet 実測結果（2026-12-31 確認）**: `https://www.release.tdnet.info/inbs/I_main_00.html` は自動 HTTP 取得に対し HTTP 403 を返却（規約・自動アクセス制限あり）。スクレイピング回避策は取らず**無効・不採用**として記録し、公的 4 機関＋JPCERT/CC の一次ソースで運用する。

---

## 4. 推奨デプロイ順（Opus 監査反映・細粒度ロールアウト計画）

推奨順: **`H7 → B1 → B2a → A1 → A2 → A3 → A4 → B2b → B3 → B4 → C`**（A1・A2 および B4 の CI 高速化は独立並行可）

| 順 | 内容 | 先行・前提条件 | 費用 |
|---|---|---|---|
| **1. H7** | `proxy_page` 応答ヘッダ隔離（`CSP: sandbox allow-scripts`・`X-Frame-Options: SAMEORIGIN`） | 既存露出・単独最優先デプロイ | \$0 |
| **2. B1** | 2A（fail-closed＋`tier1_write` 監査必須）・Host 許可リスト・CSRF・WebSocket Origin・レート制限・JWKS クールダウン | H7 完了 | \$0 |
| **3. B2a** | Docker ネットワーク物理分離＋小型中継サイドカー `write-relay`（C4）・`/translate` 非同期化＋`status` ポーリング（H9） | B1 完了 | \$0 |
| **4. A1** | 1F モニター・`sources.py` バグ・`notify.abandoned`・1D（キャッシュキー分離込み） | B1/B2a と並行可 | \$0 |
| **5. A2** | 1B（単一関数レーン分類＋90 日バックフィル）・1C（独立 `victim-record-hourly`＋ransomware 決定論書込） | A1 安定確認 | \$0 |
| **6. A3** | 1A（取込時刻基準切替・`no_victim`/0 件許容 SQL 全除外・`X-Public-Safe-Applied`・`public_purge_epoch` パージ） | A2 後対象記事の処理率 >= 95% **かつ** `confirmed` 標本目視確認 | \$0 |
| **7. A4** | 1E（`alert_demotion` / `claimed_only_guard` / `event_alert_cooldown` / `stale_regen` 変化判定＋試行上限） | 過去 30 日再生確認・旗付き | \$0 |
| **8. B2b** | `kuebiko_ro` 表単位最小権限化・`readonly` 最小 env 化・`restore_db.sh` ロール復元組込 | PG ロール作成の事前承認 | \$0 |
| **9. B3** | CSP `Report-Only` 検証 → 強制切替（`proxy_page` 除外） | B1・B2 安定確認 | \$0 |
| **10. B4** | CI 高速化（独立前倒し可）・警告 80 件根本修正・厳選索引 5 本・Leaflet 等 `React.lazy`＋`/assets/*` 404・ローカル信頼性 | なし | \$0 |
| **11. C** | 軽量 FIRST EPSS（履歴表なし）・`(vendor, product)` ウォッチリスト・公的 4 機関・TDnet 2 週間試行 | 現行 URL・規約確認 | \$0 |

---

## 5. 補完メモ（設計書外で確認・維持すべき運用項目）

1. **間接プロンプトインジェクション確認**: `assistant/chat` が参照するツールは既存で決定論 read-only のみだが、Step B1/B2 実施時に記事本文由来のプロンプト注入耐性（出力制約・ツール境界）を単体テストで再点検する。
2. **デプロイ時確認**: `data/` の 84 GB 学習キャッシュ（`cloud-base-hf` 48 GB / `cloud-runs` 22 GB / `mlx` 14 GB）と旧破損 SQLite（108 MB）の削除可否は利用者判断待ちのまま維持する。

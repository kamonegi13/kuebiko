"""PostgreSQL schema definition (Phase Y-2)。

SQLite ``_SCHEMA_SQL`` を PG dialect に翻訳。

主な翻訳ルール:
- ``INTEGER PRIMARY KEY AUTOINCREMENT`` → ``BIGSERIAL PRIMARY KEY``
- ``REAL`` → ``DOUBLE PRECISION``
- ``BLOB`` → ``BYTEA``
- ``TEXT`` はそのまま
- 日時は ``TIMESTAMPTZ`` に翻訳 (SQLite は TEXT に ISO-8601 を入れていた)
- ``CREATE INDEX IF NOT EXISTS`` は PG でも互換
"""

from __future__ import annotations

PG_SCHEMA_SQL = """
-- ===== runs (パイプライン実行履歴) =====
CREATE TABLE IF NOT EXISTS runs (
    id              BIGSERIAL PRIMARY KEY,
    started_at      TIMESTAMPTZ NOT NULL,
    finished_at     TIMESTAMPTZ,
    pipeline        TEXT        NOT NULL,
    -- BOOL 系は SQLite との互換性のため SMALLINT (0/1) で統一
    dry_run         SMALLINT    NOT NULL DEFAULT 0,
    triggered_by    TEXT        NOT NULL DEFAULT 'scheduler',
    status          TEXT        NOT NULL DEFAULT 'running',
    total_fetched   INTEGER     NOT NULL DEFAULT 0,
    summarized      INTEGER     NOT NULL DEFAULT 0,
    posted          INTEGER     NOT NULL DEFAULT 0,
    marked_read     INTEGER     NOT NULL DEFAULT 0,
    error_count     INTEGER     NOT NULL DEFAULT 0,
    note            TEXT,
    log_line_count  INTEGER     NOT NULL DEFAULT 0,
    log_truncated   SMALLINT    NOT NULL DEFAULT 0,
    triage_error_count INTEGER  NOT NULL DEFAULT 0,
    partial_fetch   SMALLINT    NOT NULL DEFAULT 0,
    partial_fetch_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_runs_started_at ON runs(started_at);

-- ===== articles (記事処理結果) =====
CREATE TABLE IF NOT EXISTS articles (
    id               BIGSERIAL PRIMARY KEY,
    run_id           BIGINT      NOT NULL,
    article_id       TEXT        NOT NULL,
    title            TEXT        NOT NULL,
    url              TEXT        NOT NULL,
    feed_title       TEXT,
    -- 安定 source キー (= ManagedSource.url)。表示名 feed_title と結合キーを分離するため永続化。
    feed_url         TEXT,
    importance       TEXT,
    category         TEXT,
    status           TEXT        NOT NULL,
    failure_reason   TEXT,
    posted_channel   TEXT,
    duration_seconds DOUBLE PRECISION,
    dedup_key        TEXT,
    discord_message_id TEXT,
    discord_channel_id TEXT,
    summary          TEXT,
    body             TEXT,
    body_fetched_at  TIMESTAMPTZ,
    victim_sector_canonical TEXT,
    victim_sector_raw TEXT,
    victim_country_iso TEXT,
    victim_country_raw TEXT,
    -- Phase Diamond-Axes: Diamond Model meta-feature 軸
    -- (socio_political = Adversary⇄Victim 意図 enum, technical = Capability⇄Infra narrative)
    socio_political_intent    TEXT,
    socio_political_rationale TEXT,
    technical_axis_summary    TEXT,
    -- Phase H: PMESII-PT 8 軸 (1=該当)
    pmesii_p         SMALLINT NOT NULL DEFAULT 0,
    pmesii_m         SMALLINT NOT NULL DEFAULT 0,
    pmesii_e         SMALLINT NOT NULL DEFAULT 0,
    pmesii_s         SMALLINT NOT NULL DEFAULT 0,
    pmesii_i_infra   SMALLINT NOT NULL DEFAULT 0,
    pmesii_i_cyber   SMALLINT NOT NULL DEFAULT 0,
    pmesii_p_env     SMALLINT NOT NULL DEFAULT 0,
    pmesii_t         SMALLINT NOT NULL DEFAULT 0,
    -- Phase B-R5b: LLM 判定 editorial_stance (factual_report/analytical/opinion/propaganda/unknown)
    editorial_stance TEXT,
    -- 記事の公開時刻 (RSS pubDate)。created_at(取得/処理時刻) と区別して表示に使う。
    published_at     TIMESTAMPTZ,
    -- 時間軸レイヤ b/c (2026-06-27): 事象の「実発生(または検知/公表)日」を published_at
    -- (報道時刻)・created_at(取得時刻) と分離。明示時のみ、推測しない (YYYY-MM-DD)。
    -- event_date_basis = occurred|detected|disclosed|reported|relative (date が何を指すか=正直さ)。
    -- compromise_date = 初期侵害開始日 (明示時のみ)。dwell = event_date - compromise_date。
    event_date       TEXT,
    event_date_basis TEXT,
    compromise_date  TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_p ON articles(created_at) WHERE pmesii_p=1;
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_m ON articles(created_at) WHERE pmesii_m=1;
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_e ON articles(created_at) WHERE pmesii_e=1;
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_s ON articles(created_at) WHERE pmesii_s=1;
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_i_infra
    ON articles(created_at) WHERE pmesii_i_infra=1;
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_i_cyber
    ON articles(created_at) WHERE pmesii_i_cyber=1;
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_p_env ON articles(created_at) WHERE pmesii_p_env=1;
CREATE INDEX IF NOT EXISTS idx_articles_pmesii_t ON articles(created_at) WHERE pmesii_t=1;
CREATE INDEX IF NOT EXISTS idx_articles_victim_sector
    ON articles(victim_sector_canonical, created_at)
    WHERE victim_sector_canonical IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_articles_victim_country
    ON articles(victim_country_iso, created_at)
    WHERE victim_country_iso IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_articles_editorial_stance
    ON articles(editorial_stance, created_at)
    WHERE editorial_stance IS NOT NULL;
-- 注: idx_articles_socio_political_intent は新規列のため、既存テーブルでは
-- 末尾の ALTER TABLE ADD COLUMN で列が追加された **後** に作る必要がある。
-- ここ (CREATE TABLE 直後) で作ると既存 DB で列未追加のまま参照して失敗するため、
-- 末尾の migration セクションで CREATE する (Phase Diamond-Axes)。
CREATE INDEX IF NOT EXISTS idx_articles_run_id      ON articles(run_id);
CREATE INDEX IF NOT EXISTS idx_articles_importance  ON articles(importance);
CREATE INDEX IF NOT EXISTS idx_articles_status      ON articles(status);
CREATE INDEX IF NOT EXISTS idx_articles_created_at  ON articles(created_at);
CREATE INDEX IF NOT EXISTS idx_articles_dedup_key   ON articles(dedup_key)
    WHERE dedup_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_articles_url         ON articles(url);

-- ===== run_logs (ライブログ永続化) =====
-- FK 無し: subprocess の同時 INSERT INTO run_logs と UPDATE runs.log_line_count
-- の deadlock を構造的に排除する (Phase Y-4 で実発生、 DEFERRABLE でも解決せず)。
-- orphan row は cleanup job で別途対応。
CREATE TABLE IF NOT EXISTS run_logs (
    run_id   BIGINT  NOT NULL,
    seq      INTEGER NOT NULL,
    ts       TIMESTAMPTZ NOT NULL,
    stream   TEXT    NOT NULL DEFAULT 'stdout',
    line     TEXT    NOT NULL,
    PRIMARY KEY (run_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_run_logs_ts ON run_logs(ts);

-- ===== article_entities (Diamond Model entities) =====
CREATE TABLE IF NOT EXISTS article_entities (
    id          BIGSERIAL PRIMARY KEY,
    article_id  TEXT        NOT NULL,
    entity_type TEXT        NOT NULL,
    value       TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(article_id, entity_type, value)
);
CREATE INDEX IF NOT EXISTS idx_article_entities_article_id ON article_entities(article_id);
CREATE INDEX IF NOT EXISTS idx_article_entities_type_value ON article_entities(entity_type, value);
CREATE INDEX IF NOT EXISTS idx_article_entities_created_at ON article_entities(created_at);
-- 監査 backlog 2026-07-05: LOWER(value) 照合クエリ用の式索引 (SQLite _SCHEMA と対)
CREATE INDEX IF NOT EXISTS idx_article_entities_type_value_lower
    ON article_entities(entity_type, LOWER(value));

-- ===== dedup_seen_urls (URL 重複排除) =====
CREATE TABLE IF NOT EXISTS dedup_seen_urls (
    url_hash    TEXT        NOT NULL PRIMARY KEY,
    url         TEXT        NOT NULL,
    article_id  TEXT,
    title       TEXT,
    first_seen  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    seen_count  INTEGER     NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_dedup_first_seen ON dedup_seen_urls(first_seen);

-- ===== article_embeddings (意味的重複排除) =====
CREATE TABLE IF NOT EXISTS article_embeddings (
    url_hash   TEXT        NOT NULL PRIMARY KEY,
    url        TEXT        NOT NULL,
    title      TEXT,
    model      TEXT        NOT NULL,
    dim        INTEGER     NOT NULL,
    vector     BYTEA       NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (url_hash) REFERENCES dedup_seen_urls(url_hash) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_article_embeddings_created ON article_embeddings(created_at);
CREATE INDEX IF NOT EXISTS idx_article_embeddings_model   ON article_embeddings(model);

-- ===== summary_embeddings (群化の 2 本目の埋込、2026-09-21) =====
-- ⭐ **本文の埋込 (article_embeddings) とは別に持つ**。あちらは意味的重複排除も
--    使っており、入れ替えると別の機能に影響する。群化には「書式の揃った要約」の
--    埋込の方が効く (実測 +4pt)。
-- ⚠ 以前はシャドー観測用にその場で作って捨てていたが、**事象どうしの統合を毎時
--    回すには永続化が要る** — 全期間で総当たりすると 13,000 件を毎回作り直すことに
--    なり、ML は一瞬なのに埋込生成で数十分かかっていた (2026-09-21 に実測)。
-- キーは article_id (本文側は url_hash)。記事の本文が差し替わっても要約は
-- article_id に紐づくため。
CREATE TABLE IF NOT EXISTS summary_embeddings (
    article_id TEXT        NOT NULL PRIMARY KEY,
    model      TEXT        NOT NULL,
    dim        INTEGER     NOT NULL,
    vector     BYTEA       NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_summary_embeddings_model ON summary_embeddings(model);

-- ===== ops_notify_log (rate limit 用) =====
CREATE TABLE IF NOT EXISTS ops_notify_log (
    pipeline_name TEXT        NOT NULL PRIMARY KEY,
    last_sent_at  TIMESTAMPTZ NOT NULL,
    last_status   TEXT        NOT NULL
);

-- ===== f1_selections (F1 deep dive 履歴) =====
CREATE TABLE IF NOT EXISTS f1_selections (
    id              BIGSERIAL PRIMARY KEY,
    run_id          BIGINT      NOT NULL,
    article_id      TEXT        NOT NULL,
    dedup_key       TEXT,
    composite_score DOUBLE PRECISION NOT NULL,
    pir             DOUBLE PRECISION NOT NULL,
    roi             DOUBLE PRECISION NOT NULL,
    timeliness      DOUBLE PRECISION NOT NULL,
    novelty         DOUBLE PRECISION NOT NULL,
    selected_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_f1_selections_selected_at ON f1_selections(selected_at);
CREATE INDEX IF NOT EXISTS idx_f1_selections_dedup_key   ON f1_selections(dedup_key);

-- ===== weekly_recaps (段5: F1 recap 本文の永続化 → Retrospect 連携) =====
-- 旧来 recap 本文は Discord のみで蒸発し f1_selections は id+score のみ → 過去 recap を
-- 後から読めなかった。本文を保存し Retrospect の週 window で参照する。
CREATE TABLE IF NOT EXISTS weekly_recaps (
    id              BIGSERIAL PRIMARY KEY,
    run_id          BIGINT,
    period_label    TEXT        NOT NULL,
    recap_text      TEXT        NOT NULL,
    candidate_count INTEGER     NOT NULL DEFAULT 0,
    generated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_weekly_recaps_generated_at ON weekly_recaps(generated_at);

-- ===== daily_briefs (W1 通知再設計: 日次ブリーフ本文の永続化 → Web pull 閲覧) =====
-- 旧来ブリーフ (朝刊/夕刊) 本文は Discord のみで蒸発していた。Web「日次ブリーフ」ビューで
-- 通読できるよう本文 (synthesis + PIR focus) を保存する。sources は JSON 文字列 (TEXT、
-- 中身を SQL で問い合わせないため weekly_recaps 同様 dialect 非依存に保つ)。
CREATE TABLE IF NOT EXISTS daily_briefs (
    id              BIGSERIAL PRIMARY KEY,
    run_id          BIGINT,
    slot            TEXT        NOT NULL,
    period_label    TEXT        NOT NULL,
    title           TEXT        NOT NULL,
    bluf            TEXT        NOT NULL DEFAULT '',
    summary         TEXT        NOT NULL,
    section_count   INTEGER     NOT NULL DEFAULT 0,
    sources         TEXT        NOT NULL DEFAULT '[]',
    payload         TEXT,
    generated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_daily_briefs_generated_at ON daily_briefs(generated_at);

-- ===== status_synthesis (PMESII-PT 状況総括) =====
CREATE TABLE IF NOT EXISTS status_synthesis (
    id              BIGSERIAL PRIMARY KEY,
    period_type     TEXT        NOT NULL,
    period_start    TIMESTAMPTZ NOT NULL,
    period_end      TIMESTAMPTZ NOT NULL,
    headline        TEXT        NOT NULL,
    weight_section  TEXT        NOT NULL,
    chain_section   TEXT        NOT NULL,
    cog_section     TEXT        NOT NULL,
    spillover_section TEXT      NOT NULL,
    pir_section     TEXT        NOT NULL,
    axes_evidence   JSONB       NOT NULL,
    tradecraft      JSONB,
    article_count   INTEGER     NOT NULL,
    llm_model       TEXT,
    generated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(period_type, period_start)
);
CREATE INDEX IF NOT EXISTS idx_synthesis_period
    ON status_synthesis(period_type, period_start DESC);

-- ===== editorial_stance_reviews (Phase B-R5b analyst flag) =====
CREATE TABLE IF NOT EXISTS editorial_stance_reviews (
    id               BIGSERIAL PRIMARY KEY,
    article_id       TEXT        NOT NULL,
    original_stance  TEXT,
    corrected_stance TEXT        NOT NULL,
    reviewer         TEXT,
    comment          TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(article_id)
);

-- ===== taxonomy_review_proposals (Phase H taxonomy review) =====
CREATE TABLE IF NOT EXISTS taxonomy_review_proposals (
    id              BIGSERIAL PRIMARY KEY,
    run_id          BIGINT,
    proposal_type   TEXT NOT NULL,
    tier            TEXT NOT NULL,
    target_yaml     TEXT NOT NULL,
    target_canonical TEXT,
    proposed_change TEXT NOT NULL,
    rationale       TEXT NOT NULL,
    confidence      TEXT NOT NULL,
    evidence_count  INTEGER DEFAULT 0,
    evidence_ids    TEXT,
    status          TEXT DEFAULT 'pending',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at      TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_taxonomy_review_status ON taxonomy_review_proposals(status);

-- ===== actor_update_proposals (Actors Stage 4: MITRE 同期レビュー提案) =====
CREATE TABLE IF NOT EXISTS actor_update_proposals (
    id              BIGSERIAL PRIMARY KEY,
    run_id          BIGINT,
    proposal_type   TEXT NOT NULL,
    mitre_group     TEXT NOT NULL,
    dedup_key       TEXT NOT NULL,
    actor_id        TEXT,
    payload         TEXT NOT NULL,
    rationale       TEXT NOT NULL,
    status          TEXT DEFAULT 'pending',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at      TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_actor_proposals_status ON actor_update_proposals(status);

-- ===== pir_spotlight (PIR Spotlight narrative 永続化) =====
CREATE TABLE IF NOT EXISTS pir_spotlight (
    id              BIGSERIAL PRIMARY KEY,
    pir_id          TEXT        NOT NULL,
    pir_title       TEXT        NOT NULL,
    period_type     TEXT        NOT NULL,
    period_start    TIMESTAMPTZ NOT NULL,
    period_end      TIMESTAMPTZ NOT NULL,
    headline        TEXT        NOT NULL,
    outlook         TEXT        NOT NULL,
    key_events      JSONB       NOT NULL,
    article_count   INTEGER     NOT NULL,
    llm_model       TEXT,
    generated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(pir_id, period_type, period_start)
);
CREATE INDEX IF NOT EXISTS idx_pir_spotlight_period
    ON pir_spotlight(pir_id, period_type, period_start DESC);

-- ===== 既存テーブルへの列追加 (idempotent migration) =====
-- CREATE TABLE IF NOT EXISTS は既存テーブルに列を足さないため、後から増えた列は
-- ADD COLUMN IF NOT EXISTS で明示的に追加する (PG 9.6+ 対応)。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ;
-- published_at の出どころ (article_model.PUBLISHED_SOURCES、T4)。旧行は NULL = 不明
ALTER TABLE articles ADD COLUMN IF NOT EXISTS published_at_source TEXT;
-- Phase Diamond-Axes: Diamond Model meta-feature 軸の列を既存 articles に追加
ALTER TABLE articles ADD COLUMN IF NOT EXISTS socio_political_intent TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS intent_confidence TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS remediation TEXT;
-- アナリスト所見 (2026-08-18): Discord のみで永続化されず後から追えなかったため列を持つ。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS analyst_note TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS socio_political_rationale TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS technical_axis_summary TEXT;
-- intent 集計 (actor×intent クロス) 高速化 partial index。上の ADD COLUMN の後に作る。
CREATE INDEX IF NOT EXISTS idx_articles_socio_political_intent
    ON articles(socio_political_intent, created_at)
    WHERE socio_political_intent IS NOT NULL;
-- Source Identity Decoupling: 安定 source キー feed_url を既存 articles に追加。
-- 表示名 (feed_title) を改名キーから外し、統計を feed_url で結合するため。
-- index は ADD COLUMN の後に作る (memory pg_schema_index_ordering 厳守)。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS feed_url TEXT;
CREATE INDEX IF NOT EXISTS idx_articles_feed_url
    ON articles(feed_url, created_at)
    WHERE feed_url IS NOT NULL;
-- Phase 2 K6: synthesis / spotlight の Discord 配信済時刻 (再配信 dedup)。
-- NULL=未配信。UPSERT (再生成) では touch しないので一度配信したら再投稿しない。
-- 自然キー (period_type, period_start) / (pir_id, period_type, period_start) は既存
-- UNIQUE 索引があり、posted_at 自体への index は不要。
ALTER TABLE status_synthesis ADD COLUMN IF NOT EXISTS posted_at TIMESTAMPTZ;
-- S2 (analytic tradecraft): 主見立て + 対立仮説 + 前提 + 覆る指標 (ICD 203)。
ALTER TABLE status_synthesis ADD COLUMN IF NOT EXISTS tradecraft JSONB;
ALTER TABLE pir_spotlight    ADD COLUMN IF NOT EXISTS posted_at TIMESTAMPTZ;
-- schema 整合 (2026-09-07): 不確実性の明示欄 (JSON list[str])。旧行 NULL = 空。
ALTER TABLE pir_spotlight    ADD COLUMN IF NOT EXISTS caveats  TEXT;
ALTER TABLE pir_spotlight    ADD COLUMN IF NOT EXISTS unknowns TEXT;
-- flow Phase 3: 投稿先決定の監査情報 (記事単位の「なぜこのチャンネルか」)。
-- article_id (PK) で引くだけで集計用途は無いため index は不要。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS routing_rule_id TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS routing_reason TEXT;

-- ランサム識別フラグ (category と直交)。ransomware.live 由来 / 攻撃者が ransom_group で 1。
-- 地図「ランサム/その他」分割用。index は ADD COLUMN の後 (pg_schema_index_ordering 厳守)。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS is_ransomware SMALLINT NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_articles_is_ransomware
    ON articles(created_at) WHERE is_ransomware=1;

-- 時間軸レイヤ b/c (2026-06-27): 事象発生日 / 基準 / 侵害開始日 (報道時刻と分離)。
-- index は ADD COLUMN の後 (pg_schema_index_ordering 厳守)。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS event_date TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS event_date_basis TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS compromise_date TEXT;
-- 日付の粒度 (2026-10-18): day|month|relative|unknown。NULL=未記録 (計測用)。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS event_date_precision TEXT;
CREATE INDEX IF NOT EXISTS idx_articles_event_date
    ON articles(event_date) WHERE event_date IS NOT NULL;

-- 主題アクター層 (2026-07-17、docs/subject_actor_attribution_design.md):
-- 言及 (article_entities actor) と分離した「記事の主語」。PIR evaluator の主題ゲート用。
-- NULL = 未評価 (legacy 照合に fallback)。行 SELECT でのみ読むため index 不要。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS subject_actor_ids TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS subject_actor_source TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS subject_actor_confidence TEXT;

-- アクター辞書 D1 (2026-07-26): 主題判定 LLM 層の生入力 (summarizer の
-- routing_flags.primary_actor_id / confidence、辞書解決前)。判定の再導出・
-- 新アクター承認時の全期間遡及帰属・fill-rate 監査に使う。index 不要。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS llm_primary_actor_raw TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS llm_primary_confidence TEXT;

-- 記事本文のオンデマンド日本語訳キャッシュ (2026-07-25 記事詳細 UI)。翻訳ボタン押下時に
-- LLM 全訳を保存し、以後は DB から返す (バッチ全訳はしない)。body と同時に NULL 化されうる
-- (BODY_PURGE_DAYS>0 のときだけ。既定 0 = 消さない、repo_dedup.purge_article_bodies_older_than)。
-- article_id (PK) 引きのみのため index 不要。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS body_ja TEXT;

-- 本文完全性 (2026-07-27, docs/body_extraction_and_entity_integrity_redesign.md):
-- body_source = body の由来 (full_extract / playwright_extract / prefetch / scraper /
-- grok / feed_summary / none)、extraction_failure_reason = 全文取得失敗時の理由。
-- 全文失敗→feed 抜粋への無音 fallback を監査可能にし、切り株の再取得キュー対象を抽出する。
-- 不変条件: body 非 NULL ⇒ body_source 非 NULL (書込 seam=update_article_body)。
-- 行 SELECT + WHERE body_source= のみのため index 不要 (再取得ジョブは限定件数走査)。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS body_source TEXT;
ALTER TABLE articles ADD COLUMN IF NOT EXISTS extraction_failure_reason TEXT;
-- 記事タイプ (breaking/advisory/recap/…)。judgment_classifier が分類済だが未永続だった
-- (2026-07-27 露出)。記事詳細 UI で表示。行 SELECT のみ = index 不要。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS article_type TEXT;
-- Grok 投稿が貼った外部リンク先の取得結果 (JSON: url/final_url/ok/reason/text/elapsed_ms、
-- 2026-10-24 GROK_LINK_FETCH)。body (= 投稿の本文、body_source='grok') とは由来も失敗状態も
-- 違うので別列。body を混ぜると保存 ⊇ 検出の保証と fill-rate の全文判定が崩れる。
-- 行 SELECT のみ = index 不要。本文 purge と同時に NULL 化する。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS linked_context TEXT;
-- body_source 状態機械化 (2026-07-29, docs/body_source_state_machine_design.md B1):
-- 再取得試行回数。pending_refetch が N 回失敗で blocked 昇格させる恒久失敗判定に使う。
-- 行 SELECT/UPDATE のみ = index 不要 (index を張る場合はこの ADD COLUMN より後に CREATE)。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS refetch_attempts INTEGER NOT NULL DEFAULT 0;
-- 既存行の遡及分類 (heuristic、body_source 未設定行のみ = 初回 migration 時)。
UPDATE articles SET body_source =
    CASE WHEN body IS NULL OR body='' THEN 'none'
         WHEN body LIKE '%appeared first on%' OR body LIKE '%[…]%'
           OR length(body) < 800 THEN 'feed_summary'
         ELSE 'full_extract' END
    WHERE body_source IS NULL;

-- ===== forecast_indicators (Phase 4 将来予測 FC2) =====
CREATE TABLE IF NOT EXISTS forecast_indicators (
    id              BIGSERIAL PRIMARY KEY,
    period_type     TEXT        NOT NULL,
    period_start    TIMESTAMPTZ NOT NULL,
    scope           TEXT        NOT NULL,
    target_value    TEXT        NOT NULL,
    direction       TEXT        NOT NULL,
    z_score         DOUBLE PRECISION NOT NULL DEFAULT 0,
    baseline_avg    DOUBLE PRECISION NOT NULL DEFAULT 0,
    latest_count    INTEGER     NOT NULL DEFAULT 0,
    rationale       TEXT        NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    verified_at     TIMESTAMPTZ,
    hit             SMALLINT,
    observed_count  INTEGER     NOT NULL DEFAULT 0,
    UNIQUE(period_type, period_start, scope, target_value)
);
CREATE INDEX IF NOT EXISTS idx_forecast_indicators_period
    ON forecast_indicators(period_type, period_start DESC);
CREATE INDEX IF NOT EXISTS idx_forecast_indicators_open
    ON forecast_indicators(period_type, verified_at);

-- ===== article_notes (Phase 5 学習・記憶: memo/bookmark/tag/judgment) =====
CREATE TABLE IF NOT EXISTS article_notes (
    article_id  TEXT        NOT NULL PRIMARY KEY,
    bookmarked  SMALLINT    NOT NULL DEFAULT 0,
    note        TEXT        NOT NULL DEFAULT '',
    tags        TEXT        NOT NULL DEFAULT '[]',
    judgment    TEXT        NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_article_notes_bookmarked
    ON article_notes(bookmarked, updated_at DESC);

-- ===== event_item_notes (事象単位の memo/bookmark) =====
-- 記事単位のメモ (article_notes) と別テーブルにする。事象は記事の集合であり、
-- 「この事象を継続監視する」は個々の記事に付ける判断とは粒度が違う (2026-08-24)。
CREATE TABLE IF NOT EXISTS event_item_notes (
    item_id     TEXT        NOT NULL PRIMARY KEY,
    bookmarked  SMALLINT    NOT NULL DEFAULT 0,
    note        TEXT        NOT NULL DEFAULT '',
    tags        TEXT        NOT NULL DEFAULT '[]',
    judgment    TEXT        NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_event_item_notes_bookmarked
    ON event_item_notes(bookmarked, updated_at DESC);

-- ===== Situation Ledger (状況台帳、段A) =====
-- 設計: docs/synthesis_situation_ledger_design.md。時刻列は TEXT (ISO8601, UTC 固定) —
-- store は文字列比較/Python 側パースのみで SQL 日時関数を使わず、SQLite と挙動を揃える。
CREATE TABLE IF NOT EXISTS situations (
    situation_id     TEXT NOT NULL PRIMARY KEY,
    title            TEXT NOT NULL,
    domain           TEXT NOT NULL DEFAULT 'unclassified',
    status           TEXT NOT NULL DEFAULT 'active',
    anchors          TEXT NOT NULL DEFAULT '[]',
    pir_ids          TEXT NOT NULL DEFAULT '[]',
    opened_at        TEXT NOT NULL,
    last_evidence_at TEXT NOT NULL,
    closed_at        TEXT,
    kind             TEXT NOT NULL DEFAULT 'event'
);
CREATE INDEX IF NOT EXISTS idx_situations_status
    ON situations(status, last_evidence_at DESC);

CREATE TABLE IF NOT EXISTS situation_revisions (
    id                 BIGSERIAL PRIMARY KEY,
    situation_id       TEXT    NOT NULL,
    rev                INTEGER NOT NULL,
    run_id             TEXT    NOT NULL DEFAULT '',
    claim              TEXT    NOT NULL,
    claim_type         TEXT    NOT NULL DEFAULT 'ongoing_activity',
    leading_hypothesis TEXT    NOT NULL,
    confidence         TEXT    NOT NULL,
    confidence_basis   TEXT    NOT NULL DEFAULT '',
    hypotheses         TEXT    NOT NULL DEFAULT '[]',
    assumptions        TEXT    NOT NULL DEFAULT '[]',
    missing            TEXT    NOT NULL DEFAULT '[]',
    indicators         TEXT    NOT NULL DEFAULT '[]',
    implication        TEXT    NOT NULL DEFAULT '',
    delta_type         TEXT    NOT NULL,
    delta_note         TEXT    NOT NULL DEFAULT '',
    created_at         TEXT    NOT NULL,
    UNIQUE(situation_id, rev)
);
CREATE INDEX IF NOT EXISTS idx_situation_revisions_sid
    ON situation_revisions(situation_id, rev DESC);

CREATE TABLE IF NOT EXISTS situation_evidence (
    situation_id      TEXT NOT NULL,
    article_id        TEXT NOT NULL,
    polarity          TEXT NOT NULL DEFAULT 'neutral',
    attribution_basis TEXT NOT NULL DEFAULT 'unattributed',
    excerpt           TEXT NOT NULL DEFAULT '',
    source_tier       TEXT NOT NULL DEFAULT 'unknown',
    added_at          TEXT NOT NULL,
    assigned_by       TEXT NOT NULL DEFAULT 'anchor',
    PRIMARY KEY (situation_id, article_id)
);
CREATE INDEX IF NOT EXISTS idx_situation_evidence_article
    ON situation_evidence(article_id);

CREATE TABLE IF NOT EXISTS situation_relations (
    a_id       TEXT NOT NULL,
    b_id       TEXT NOT NULL,
    rel_type   TEXT NOT NULL,
    basis      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (a_id, b_id, rel_type)
);

CREATE TABLE IF NOT EXISTS situation_detection_log (
    id           BIGSERIAL PRIMARY KEY,
    run_at       TEXT NOT NULL,
    article_id   TEXT NOT NULL,
    decision     TEXT NOT NULL,
    reason       TEXT NOT NULL DEFAULT '',
    situation_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_situation_detection_run
    ON situation_detection_log(run_at DESC);

-- P0 収集飢餓修正 (2026-07-05): dedup purge を last_seen 基準に変更したため index を追加。
-- last_seen は既存列 (新列ではない) なのでここで CREATE INDEX してよい。
CREATE INDEX IF NOT EXISTS idx_dedup_last_seen ON dedup_seen_urls(last_seen);

-- 監査 2026-07-05 P6: taxonomy_review_proposals の列 drift 修正。SQLite 側は
-- reviewed_at/reviewed_by を持ち INSERT/UPDATE が両列を書くが、PG には無かった
-- (GROUP_CONCAT 沈黙死で INSERT 自体が走らず隠れていた複合故障)。
-- decided_at は pg_schema 初版の残骸だが live PG に存在するため残置 (未使用)。
ALTER TABLE taxonomy_review_proposals ADD COLUMN IF NOT EXISTS reviewed_at TEXT;
ALTER TABLE taxonomy_review_proposals ADD COLUMN IF NOT EXISTS reviewed_by TEXT DEFAULT 'manual';

-- 監査 2026-07-05 P4 (将来予測): Situation indicators の forecast lifecycle (open→scored)。
CREATE TABLE IF NOT EXISTS situation_forecasts (
    id           BIGSERIAL PRIMARY KEY,
    situation_id TEXT    NOT NULL,
    indicator    TEXT    NOT NULL,
    opened_at    TEXT    NOT NULL,
    horizon_days INTEGER NOT NULL DEFAULT 30,
    status       TEXT    NOT NULL DEFAULT 'open',
    scored_at    TEXT,
    note         TEXT
);
-- 較正 (2026-08-14): この指標を LLM に何回提示したか。0 = 一度も照会していない
-- → 未発火でも外れとは採点できない (unevaluated)。判定 SSoT は forecast.py _terminal_status。
ALTER TABLE situation_forecasts ADD COLUMN IF NOT EXISTS presented_count INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_situation_forecasts_open
    ON situation_forecasts(situation_id, status);
CREATE INDEX IF NOT EXISTS idx_situation_forecasts_scored
    ON situation_forecasts(scored_at);

-- 監査 2026-07-05: article_id 索引 (PK は id serial)。記事引き / orphan 掃除の全 scan 解消。
CREATE INDEX IF NOT EXISTS idx_articles_article_id ON articles(article_id);

-- 監査 2026-07-05 P2: per-feed fetch 結果の永続化 (feed 死活検知)。
-- 「エラーにならない失敗」(恒常無産出) を run 成否と独立に観測する。
CREATE TABLE IF NOT EXISTS source_fetch_health (
    source_key           TEXT    NOT NULL PRIMARY KEY,
    name                 TEXT    NOT NULL,
    last_ok_at           TEXT,
    last_error_at        TEXT,
    last_error           TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_article_count   INTEGER NOT NULL DEFAULT 0,
    updated_at           TEXT    NOT NULL
);

-- 認証の監査証跡 (2026-08-02、SQLite _SCHEMA と対)。Tier1 の成功・失敗を両方残す。
-- stdout ログは deploy とローテーションで消えるため監査には DB 永続が要る。
-- §4 により email は保存しない (識別は subject の SHA-256 先頭 12 桁)。
CREATE TABLE IF NOT EXISTS access_audit (
    id           BIGSERIAL PRIMARY KEY,
    at           TEXT NOT NULL,
    event        TEXT NOT NULL,
    subject_hash TEXT NOT NULL DEFAULT '',
    method       TEXT NOT NULL DEFAULT '',
    path         TEXT NOT NULL DEFAULT '',
    client_ip    TEXT NOT NULL DEFAULT '',
    country      TEXT NOT NULL DEFAULT '',
    detail       TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_access_audit_at ON access_audit(at);

-- 背景ジョブの最終実行 (2026-07-06 統一ジョブ制御、SQLite _SCHEMA と対)
CREATE TABLE IF NOT EXISTS job_last_run (
    job_id      TEXT NOT NULL PRIMARY KEY,
    last_run_at TEXT NOT NULL,
    status      TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT ''
);

-- 背景ジョブの実行履歴 (2026-07-07 実行状況一覧性、SQLite _SCHEMA と対)
CREATE TABLE IF NOT EXISTS job_run_log (
    id       BIGSERIAL PRIMARY KEY,
    job_id   TEXT NOT NULL,
    ran_at   TEXT NOT NULL,
    status   TEXT NOT NULL,
    detail   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_job_run_log_job ON job_run_log(job_id, ran_at DESC);

-- M2: ジョブ結果の契約 (outcome / reason / counts_json)
ALTER TABLE job_run_log ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE job_run_log ADD COLUMN IF NOT EXISTS reason TEXT NOT NULL DEFAULT '';
ALTER TABLE job_run_log ADD COLUMN IF NOT EXISTS counts_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE job_last_run ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE job_last_run ADD COLUMN IF NOT EXISTS reason TEXT NOT NULL DEFAULT '';
ALTER TABLE job_last_run ADD COLUMN IF NOT EXISTS counts_json TEXT NOT NULL DEFAULT '{}';
CREATE INDEX IF NOT EXISTS idx_job_run_log_outcome ON job_run_log(job_id, outcome, ran_at DESC);

-- 日次ブリーフ構造化 payload (2026-07-12): Web はテキストでなく構造から描画する。
-- 既存 DB への新列は末尾 ALTER (本体 CREATE に index を足すと既存 DB で crash する既知 gotcha)。
ALTER TABLE daily_briefs ADD COLUMN IF NOT EXISTS payload TEXT;
-- Discord に投稿した要点版の本文 (2026-10-22)
ALTER TABLE daily_briefs ADD COLUMN IF NOT EXISTS discord_text TEXT;

-- 常設情報要求 standing situations (段A, 2026-07-13): event/standing の種別。
-- 設計: docs/prepositioning_posture_ledger_design.md
ALTER TABLE situations ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'event';

-- 証拠台帳の状態分離 (2026-07-16): 割当 (観測) と ACH 評価 (判断) を別状態にする。
-- read_at = 接地 prompt に本文が供給された最終時刻 / assessed_at = ACH 引用の最終時刻。
-- polarity/excerpt 等の評価フィールドは assessed_at IS NOT NULL の行でのみ有意。
ALTER TABLE situation_evidence ADD COLUMN IF NOT EXISTS read_at TEXT;
ALTER TABLE situation_evidence ADD COLUMN IF NOT EXISTS assessed_at TEXT;
-- 宣言的 backfill (冪等・初回のみ実質作用): 旧 rich 行 (excerpt あり = ACH 引用済) を
-- 評価済みに刻む。新規行は record_assessment が常に assessed_at を書くため再 match しない。
UPDATE situation_evidence SET assessed_at = added_at, read_at = added_at
 WHERE assessed_at IS NULL AND excerpt <> '';
-- 弱い証拠の印 (2026-09-27): 割当の関門 (assign_gate) が入る前に規則で入った証拠を同じ関門で
-- 採点し直し、落ちるものに刻む。行は消さない (戻せるように)。評価 (ACH・総括) の読み取りから外す。
ALTER TABLE situation_evidence ADD COLUMN IF NOT EXISTS weak_at TEXT;
-- 逐語の照合に落ちた抜粋の記録 (2026-10-18): 先頭 300 字 / 最良一致率 / 9 割一致が 1 か所か。
ALTER TABLE situation_evidence ADD COLUMN IF NOT EXISTS excerpt_rejected TEXT;
ALTER TABLE situation_evidence ADD COLUMN IF NOT EXISTS excerpt_best_match DOUBLE PRECISION;
ALTER TABLE situation_evidence ADD COLUMN IF NOT EXISTS excerpt_match_unique INTEGER;
-- 台帳の型 (2026-09-27、docs/research/event_knowledge_graph.md §18): event の台帳を
-- 'actor' (主題アクターを追う持続的な主体 = STIX Intrusion Set) / 'campaign' (期間と標的で
-- 区切られた活動 = STIX Campaign) に分ける。standing は NULL。
ALTER TABLE situations ADD COLUMN IF NOT EXISTS track TEXT;

-- 概念 PIR の LLM 主題判定 verdict (2026-07-23、docs/pir_concept_llm_judge_design.md)。
-- 負の verdict も保存 (再判定防止)。pir_rev = PIR description+question ハッシュ (編集で stale)。
CREATE TABLE IF NOT EXISTS pir_llm_judgments (
    article_id TEXT NOT NULL,
    pir_id     TEXT NOT NULL,
    matched    SMALLINT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    pir_rev    TEXT NOT NULL,
    judged_at  TEXT NOT NULL,
    PRIMARY KEY (article_id, pir_id)
);
CREATE INDEX IF NOT EXISTS idx_pir_llm_judgments_pir
    ON pir_llm_judgments(pir_id, judged_at DESC);

-- 外部 LLM 呼出のトークン消費記録 (2026-07-24、接続先レジストリ)。UI の消費表示
-- (5h窓/今日/7日) 用。claudecode は bridge 自己観測が SSoT のためここには記録しない。
CREATE TABLE IF NOT EXISTS llm_usage (
    id            BIGSERIAL PRIMARY KEY,
    ts            TEXT NOT NULL,
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    duration_ms   INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd      DOUBLE PRECISION NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_llm_usage_provider_ts
    ON llm_usage(provider, ts DESC);
-- 消費台帳の一本化 (2026-07-26): claudecode (サブスク) も llm_usage に記録する。
-- cache_read_tokens / cost_usd は bridge が CLI から得る値 (他 provider は 0)。
-- 既存 DB 向けの冪等追加。
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS cache_read_tokens INTEGER NOT NULL DEFAULT 0;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0;
-- P0-16 (2026-10-29): ローカル (provider='ollama') の step 別の記録 (外部の行は NULL、本文なし)。
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS step TEXT;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS max_tokens INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS hit_token_cap INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS structured INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS output_chars INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS error_class TEXT;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS choices_present INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS floor_used INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS fallback INTEGER;
-- Ollama の時間の内訳 (ms、2026-10-30)
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS load_ms INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS prompt_eval_ms INTEGER;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS eval_ms INTEGER;
CREATE INDEX IF NOT EXISTS idx_llm_usage_ts ON llm_usage(ts);

-- アクター辞書 Phase1 F7 (2026-07-26): アクター行動史の月次期間行 (決定論蒸留)。
-- 詳細コメントは schema_sql.py 側を参照 (両 backend で列名統一、JSON 列は PG=JSONB)。
CREATE TABLE IF NOT EXISTS actor_observed_profile (
    actor_id         TEXT NOT NULL,
    month            TEXT NOT NULL,
    subject_articles INTEGER NOT NULL DEFAULT 0,
    distinct_sources INTEGER NOT NULL DEFAULT 0,
    sectors          JSONB NOT NULL DEFAULT '{}',
    countries        JSONB NOT NULL DEFAULT '{}',
    malware          JSONB NOT NULL DEFAULT '{}',
    ttps             JSONB NOT NULL DEFAULT '{}',
    campaigns        JSONB NOT NULL DEFAULT '{}',
    japan_targeted   INTEGER NOT NULL DEFAULT 0,
    kev_hits         INTEGER NOT NULL DEFAULT 0,
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (actor_id, month)
);

-- アクター辞書 Phase2 F5 (2026-07-26): alias 使用統計 (詳細は schema_sql.py 側)。
CREATE TABLE IF NOT EXISTS actor_alias_usage (
    article_id TEXT NOT NULL,
    actor_id   TEXT NOT NULL,
    name       TEXT NOT NULL,
    month      TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (article_id, actor_id, name)
);
CREATE INDEX IF NOT EXISTS idx_alias_usage_actor
    ON actor_alias_usage(actor_id, month);

-- 被害国スコープ (監査 2026-08-01 ⑥): ISO2 に解決できない "global"/"EU"/複数国の受け皿。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS victim_country_scope TEXT;
-- 発信者種別 (2026-08-24): Grok/X の account_class。著名研究者の一次情報と
-- リークサイト転載 bot を下流で区別する唯一の手掛かり。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS account_class TEXT;

-- 主題判定の根拠文 (2026-08-13 可視化): 特に「主題なし」の理由を記事詳細に表示する。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS subject_actor_rationale TEXT;

-- 重複元の記事 id (2026-10-02): 投稿直前の重複判定に当たった記事は Discord へ流さず
-- status='posted' (posted_channel=NULL) で分析に残し、一致先をここに記録する。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS duplicate_of TEXT;

-- 取得時の元の見出し (2026-10-18): title は要約後の日本語見出し。LLM の入力 (要約・triage) には
-- 元の見出し (多くは英語) が渡るため、教師・評価の入力を本番と揃える目的で保存する。index なし。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS original_title TEXT;

-- 分析専用の印 (2026-10-30): 配信せず分析 (PIR 評価・台帳・群化) にだけ残した行の理由
-- (geo_rescue = 地政学の救済 GEO_RESCUE_MODE=analysis)。NULL = 通常の行。index なし。
ALTER TABLE articles ADD COLUMN IF NOT EXISTS analysis_only TEXT;

-- 本文日本語訳のチャンク単位キャッシュ (2026-08-06 resumable 翻訳)。
-- 詳細コメントは schema_sql.py の同表を参照 (SQLite と対)。
CREATE TABLE IF NOT EXISTS body_ja_chunks (
    article_id TEXT    NOT NULL,
    seq        INTEGER NOT NULL,
    total      INTEGER NOT NULL,
    body_hash  TEXT    NOT NULL,
    text       TEXT    NOT NULL,
    created_at TEXT    NOT NULL,
    PRIMARY KEY (article_id, seq)
);

-- ops 通知の永続化 (2026-08-21、SQLite _SCHEMA と対)。post_ops_message は従来 Discord ops
-- webhook へ送るだけで DB に残さず、webhook 不達・未設定の警告が痕跡なく消えていた
-- (確立教訓「stdout は監査にならない」「成功も記録しないと沈黙の意味を決められない」に
-- 反する)。webhook 送信の成否に関わらず必ず 1 行残す (access_audit と同型の設計)。
CREATE TABLE IF NOT EXISTS ops_notices (
    id         BIGSERIAL PRIMARY KEY,
    created_at TEXT     NOT NULL,
    title      TEXT     NOT NULL,
    body       TEXT     NOT NULL,
    importance TEXT     NOT NULL DEFAULT 'low',
    sent       SMALLINT NOT NULL DEFAULT 0,
    attempts   INTEGER  NOT NULL DEFAULT 1
);

ALTER TABLE ops_notices ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 1;

CREATE INDEX IF NOT EXISTS idx_ops_notices_created_at ON ops_notices(created_at);

-- triage の落選記録 (2026-10-02、SQLite _SCHEMA と対)。詳細は schema_sql.py の同表。
CREATE TABLE IF NOT EXISTS triage_rejections (
    id          BIGSERIAL PRIMARY KEY,
    article_id  TEXT      NOT NULL,
    url         TEXT      NOT NULL,
    title       TEXT      NOT NULL,
    feed_title  TEXT      NOT NULL,
    feed_url    TEXT      NOT NULL,
    importance  TEXT      NOT NULL,
    reason      TEXT      NOT NULL,
    ts          TEXT      NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_triage_rejections_ts ON triage_rejections(ts);

-- 被害組織名の別名判定のキャッシュ (2026-10-12、SQLite _SCHEMA と対)。詳細は schema_sql.py の同表。
CREATE TABLE IF NOT EXISTS org_identity_pairs (
    key_a     TEXT             NOT NULL,
    key_b     TEXT             NOT NULL,
    form      TEXT             NOT NULL,
    logit     DOUBLE PRECISION NOT NULL,
    judged_at TEXT             NOT NULL,
    PRIMARY KEY (key_a, key_b, form)
);

-- 被害組織名の別名辞書 (2026-10-31、ORG-D-IMPL、SQLite _SCHEMA と対)。詳細は schema_sql.py の同表。
CREATE TABLE IF NOT EXISTS org_alias_dict (
    alias_key     TEXT NOT NULL PRIMARY KEY,
    canonical_key TEXT NOT NULL,
    source        TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

-- triage 影子記録 (2026-10-08、M4、SQLite _SCHEMA と対)。詳細コメントは schema_sql.py の同表。
CREATE TABLE IF NOT EXISTS triage_shadow (
    id                  BIGSERIAL PRIMARY KEY,
    article_id          TEXT      NOT NULL,
    url                 TEXT      NOT NULL,
    title               TEXT      NOT NULL,
    feed_title          TEXT      NOT NULL,
    feed_url            TEXT      NOT NULL,
    current_importance  TEXT      NOT NULL,
    current_kept        SMALLINT  NOT NULL,
    flat_importance     TEXT      NOT NULL,
    hint_fired          SMALLINT  NOT NULL,
    hint_reasons        TEXT      NOT NULL,
    new_kept            SMALLINT  NOT NULL,
    created_at          TEXT      NOT NULL
);
-- 日本関連性 ML カスケード (M4、2026-10-08)。SQLite _SCHEMA と対。
ALTER TABLE triage_shadow ADD COLUMN IF NOT EXISTS jp_prob REAL;
ALTER TABLE triage_shadow ADD COLUMN IF NOT EXISTS jp_ml_fired SMALLINT;
ALTER TABLE triage_shadow ADD COLUMN IF NOT EXISTS jp_cascade SMALLINT;
ALTER TABLE triage_shadow ADD COLUMN IF NOT EXISTS new_kept_v2 SMALLINT;
CREATE INDEX IF NOT EXISTS idx_triage_shadow_created_at ON triage_shadow(created_at);

-- routing v2 の shadow 記録 (2026-10-10、M3b 段1、SQLite _SCHEMA と対)。詳細コメントは
-- schema_sql.py の同表を参照。
CREATE TABLE IF NOT EXISTS routing_v2_shadow (
    id              BIGSERIAL PRIMARY KEY,
    article_id      TEXT      NOT NULL,
    created_at      TEXT      NOT NULL,
    old_channel     TEXT      NOT NULL,
    old_rule_id     TEXT      NOT NULL,
    new_channel     TEXT      NOT NULL,
    new_rule_id     TEXT      NOT NULL,
    severity        TEXT      NOT NULL,
    severity_basis  TEXT      NOT NULL,
    jp              TEXT      NOT NULL,
    relevant        SMALLINT  NOT NULL,
    importance      TEXT      NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_routing_v2_shadow_created_at ON routing_v2_shadow(created_at);


-- Grok の描画されなかったレポートの取り直しの記録 (2026-10-29 P0-25、SQLite _SCHEMA と対)。
-- メール (IMAP UID) ごとに
-- 連続の失敗回数を持ち、通知の間引き (最初と N 回目ごと) に使う。取得窓から外れる前の
-- 警告は 1 回だけ。メールの件名・本文・差出人は持たない。purge は last_failed_at 基準で 30 日。
CREATE TABLE IF NOT EXISTS grok_fetch_attempts (
    email_uid          TEXT PRIMARY KEY,
    received_at        TEXT NOT NULL,        -- ISO8601 UTC (取得窓から外れる時刻の計算用)
    fail_count         INTEGER NOT NULL DEFAULT 0,
    first_failed_at    TEXT NOT NULL,
    last_failed_at     TEXT NOT NULL,
    last_reason        TEXT NOT NULL DEFAULT '',
    expiry_warned_at   TEXT                  -- 「取得窓から外れる」を警告した時刻
);
CREATE INDEX IF NOT EXISTS idx_grok_attempts_failed ON grok_fetch_attempts(last_failed_at);

-- 翻訳キューの失敗の印 (2026-10-29 P0-24、SQLite _SCHEMA と対)。
-- 同じ未訳の先頭 40 件が毎時選び直されてキューが詰まるのを防ぐ
-- (失敗回数に応じて一定時間 list_articles_untranslated から外す)。
-- 本文・訳文は持たない。purge は last_failed_at 基準で 90 日。
CREATE TABLE IF NOT EXISTS translate_attempts (
    article_id     TEXT PRIMARY KEY,
    fail_count     INTEGER NOT NULL DEFAULT 0,
    last_failed_at TEXT NOT NULL,             -- ISO8601 UTC
    last_reason    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_translate_attempts_last_failed ON translate_attempts(last_failed_at);

-- 深刻さ C の影の記録 (2026-10-22、SQLite _SCHEMA と対)。詳細は schema_sql.py。
CREATE TABLE IF NOT EXISTS severity_c_shadow (
    id             BIGSERIAL        PRIMARY KEY,
    article_id     TEXT             NOT NULL UNIQUE,
    created_at     TEXT             NOT NULL,
    skip_reason    TEXT,
    p_s3           DOUBLE PRECISION,
    would_s3       SMALLINT,
    threshold      DOUBLE PRECISION,
    probe_model    TEXT,
    trained_model  TEXT,
    model_match    SMALLINT,
    probs_json     TEXT,
    a_severity     TEXT,
    a_basis        TEXT
);
CREATE INDEX IF NOT EXISTS idx_severity_c_shadow_created_at ON severity_c_shadow(created_at);

-- 事象どうしの導いた線の日次の観測の写し (2026-11-02 GRAPH-G0)。
-- SQLite _SCHEMA と対、詳細は schema_sql.py。
CREATE TABLE IF NOT EXISTS event_edge_records (
    id            BIGSERIAL        PRIMARY KEY,
    derived_at    TEXT             NOT NULL,
    edge_key      TEXT             NOT NULL,
    item_a        TEXT             NOT NULL,
    item_b        TEXT             NOT NULL,
    root_a        TEXT             NOT NULL,
    root_b        TEXT             NOT NULL,
    edge_type     TEXT             NOT NULL,
    rel_type      TEXT             NOT NULL DEFAULT '',
    source        TEXT             NOT NULL DEFAULT '',
    basis_json    TEXT             NOT NULL DEFAULT '[]',
    score         DOUBLE PRECISION,
    rule_version  TEXT             NOT NULL DEFAULT '',
    model_sha     TEXT             NOT NULL DEFAULT '',
    tier          TEXT             NOT NULL DEFAULT 'check',
    created_at    TEXT             NOT NULL,
    UNIQUE (derived_at, edge_key)
);
CREATE INDEX IF NOT EXISTS idx_event_edge_records_derived ON event_edge_records(derived_at);
CREATE INDEX IF NOT EXISTS idx_event_edge_records_item_a ON event_edge_records(item_a);
CREATE INDEX IF NOT EXISTS idx_event_edge_records_item_b ON event_edge_records(item_b);

-- 地政学の救済の判定 v2 の影の記録 (2026-10-31、SQLite _SCHEMA と対)。詳細は schema_sql.py。
CREATE TABLE IF NOT EXISTS geo_rescue_shadow (
    id                  BIGSERIAL        PRIMARY KEY,
    article_id          TEXT             NOT NULL,
    created_at          TEXT             NOT NULL,
    flat                TEXT             NOT NULL,
    prompt_mode         TEXT             NOT NULL,
    pir                 TEXT,
    status              TEXT             NOT NULL,
    cue_types           TEXT             NOT NULL,
    p_qw                DOUBLE PRECISION,
    p_qc                DOUBLE PRECISION,
    p_qd                DOUBLE PRECISION,
    judged              SMALLINT,
    model               TEXT,
    model_digest        TEXT,
    judge_model         TEXT,
    judge_model_digest  TEXT,
    flat_error          SMALLINT         NOT NULL,
    pir_error           SMALLINT         NOT NULL,
    judge_failed        SMALLINT         NOT NULL,
    input_kind          TEXT,
    input_sha256        TEXT,
    title               TEXT,
    input_text          TEXT,
    feed_title          TEXT,
    url                 TEXT,
    judged_at           TEXT
);
CREATE INDEX IF NOT EXISTS idx_geo_rescue_shadow_created_at ON geo_rescue_shadow(created_at);
CREATE INDEX IF NOT EXISTS idx_geo_rescue_shadow_status ON geo_rescue_shadow(status, created_at);
-- 記事ごとに 1 行 (2026-10-31)。繰り越した救済の候補が毎時 pending で積み増されていたため、
-- 既存の重複は**最も古い行 (最小 id) を残して**後ろを削除し (idempotent。重複が無ければ 0 件)、
-- そのうえで一意制約を張る。書き込み側は ON CONFLICT DO NOTHING (record_geo_rescue_shadow)。
DELETE FROM geo_rescue_shadow
 WHERE id NOT IN (SELECT MIN(id) FROM geo_rescue_shadow GROUP BY article_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_geo_rescue_shadow_article ON geo_rescue_shadow(article_id);

-- 地政学の救済の学習版 (GEO_RESCUE_LEARNED=shadow、2026-11-17)。ML の確率・判定と本番の v2 の判定を
-- 記事ごとに 1 行。本文・題は持たない (入力は geo_rescue_shadow)。
-- 本番の救済は変えない。retention 180 日。
-- 群化の対の判定 v2 (2026-11-27、docs/eventnews_grouping_plan_v2.md §15)。
-- 問いの確率の使い回しと、新旧の判定の影の記録。
CREATE TABLE IF NOT EXISTS event_pair_probe (
    pair_key          TEXT    NOT NULL,
    question_version  TEXT    NOT NULL,
    model             TEXT    NOT NULL,
    p_def_json        TEXT,
    p_cur             DOUBLE PRECISION,
    created_at        TEXT    NOT NULL,
    PRIMARY KEY (pair_key, question_version, model)
);
CREATE INDEX IF NOT EXISTS idx_event_pair_probe_ts ON event_pair_probe(created_at);
CREATE TABLE IF NOT EXISTS pair_judge_v2_shadow (
    id           BIGSERIAL PRIMARY KEY,
    observed_at  TEXT    NOT NULL,
    a            TEXT    NOT NULL,
    b            TEXT    NOT NULL,
    item_a       TEXT    NOT NULL,
    item_b       TEXT    NOT NULL,
    source       TEXT    NOT NULL,
    p_old        DOUBLE PRECISION,
    approve_old  SMALLINT NOT NULL,
    p_new        DOUBLE PRECISION    NOT NULL,
    approve_new  SMALLINT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pair_judge_v2_shadow_ts ON pair_judge_v2_shadow(observed_at);

CREATE TABLE IF NOT EXISTS geo_rescue_learned_shadow (
    id                BIGSERIAL PRIMARY KEY,
    article_id        TEXT    NOT NULL UNIQUE,
    created_at        TEXT    NOT NULL,
    p_ml              DOUBLE PRECISION    NOT NULL,
    ml_rescued        SMALLINT NOT NULL,
    v2_judged         SMALLINT,
    flat              TEXT    NOT NULL,
    pir               TEXT,
    threshold         DOUBLE PRECISION    NOT NULL,
    probe_model       TEXT,
    probe_model_match SMALLINT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_geo_rescue_learned_ts
    ON geo_rescue_learned_shadow(created_at);

-- 影の記録の構造化ログ (SHADOW_EVENT_SINK、2026-11-27)。コンテナ再作成で stdout が消えるため、
-- 許可リストの shadow イベントだけを payload (機密キー除外) つきで残す。retention 180 日。
CREATE TABLE IF NOT EXISTS shadow_events (
    id           BIGSERIAL PRIMARY KEY,
    ts           TEXT NOT NULL,
    event        TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shadow_events_event_ts ON shadow_events(event, ts);

-- 遅延正解ラベル = 凍結資産 (2026-08-21 導入・08-22 producer 撤収、SQLite _SCHEMA と対)。
-- 詳細コメントは schema_sql.py の同表を参照。
CREATE TABLE IF NOT EXISTS tuning_labels (
    id            BIGSERIAL PRIMARY KEY,
    dedup_key     TEXT      NOT NULL UNIQUE,
    article_id    TEXT,
    field         TEXT      NOT NULL,
    label_value   TEXT      NOT NULL,
    source        TEXT      NOT NULL,
    strength      TEXT      NOT NULL,
    arrived_at    TEXT      NOT NULL,
    provenance    TEXT      NOT NULL,
    superseded_by BIGINT,
    snapshot      TEXT
);

ALTER TABLE tuning_labels ADD COLUMN IF NOT EXISTS snapshot TEXT;

-- 情勢どうしの統合 (2026-09-22)。吸収された側が統合先を指す (redirect + 墓標)。
ALTER TABLE situations ADD COLUMN IF NOT EXISTS merged_into TEXT;

CREATE INDEX IF NOT EXISTS idx_tuning_labels_field_source
    ON tuning_labels(field, source);
CREATE INDEX IF NOT EXISTS idx_tuning_labels_article
    ON tuning_labels(article_id);

-- goldset 切替評価の記録 (2026-08-22、SQLite _SCHEMA と対)。
-- 詳細コメントは schema_sql.py の同表を参照。
CREATE TABLE IF NOT EXISTS tuning_evals (
    id           BIGSERIAL PRIMARY KEY,
    prompt_id    TEXT NOT NULL,
    kind         TEXT NOT NULL,
    from_version BIGINT,
    to_version   BIGINT,
    verdict      TEXT NOT NULL,
    mode         TEXT NOT NULL,
    detail       TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tuning_evals_lookup
    ON tuning_evals(prompt_id, kind, to_version);

-- 事象単位ニュース (event news) v1 (2026-08-23、SQLite _SCHEMA と対)。
-- 詳細コメントは schema_sql.py の同表を参照。
CREATE TABLE IF NOT EXISTS event_items (
    id                    TEXT     PRIMARY KEY,
    origin                TEXT     NOT NULL,
    first_reported_at     TEXT     NOT NULL,
    last_reported_at      TEXT     NOT NULL,
    status                TEXT     NOT NULL DEFAULT 'new',
    change_kind           TEXT,
    current_version       INTEGER  NOT NULL DEFAULT 0,
    merged_into           TEXT,
    related_to            TEXT,
    importance            TEXT     NOT NULL DEFAULT '',
    best_source_tier      TEXT     NOT NULL DEFAULT '',
    independent_sources   INTEGER  NOT NULL DEFAULT 0,
    state_media_count     INTEGER  NOT NULL DEFAULT 0,
    unclassified_sources  INTEGER  NOT NULL DEFAULT 0,
    created_at            TEXT     NOT NULL,
    updated_at            TEXT     NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_items_origin_status
    ON event_items(origin, status, last_reported_at);

-- 群化のシャドー記録 (2026-08-31)。本番の挙動は変えず、ML 判定の材料を貯める。
CREATE TABLE IF NOT EXISTS event_pair_shadow (
    id             BIGSERIAL PRIMARY KEY,
    observed_at    TEXT      NOT NULL,
    left_id        TEXT      NOT NULL,
    right_id       TEXT      NOT NULL,
    features_json  TEXT      NOT NULL,
    llm_same       INTEGER,
    rule_joined    INTEGER   NOT NULL,
    cos            REAL      NOT NULL,
    ml_proba       REAL,
    ml_joined      INTEGER
);
-- (順序の不変条件: ALTER は対応する CREATE TABLE の後。tests/unit/test_pg_schema_order.py)
-- 群化シャドーへ ML の判定を併記する (2026-08-31)。既存行は NULL のまま。
ALTER TABLE event_pair_shadow ADD COLUMN IF NOT EXISTS ml_proba REAL;
ALTER TABLE event_pair_shadow ADD COLUMN IF NOT EXISTS ml_joined INTEGER;

-- 統合の判断記録 (2026-10-22)。吸収された事象 1 つ = 1 行。どの記事対 (cos・ML 確率) と
-- どの関門の状態で結んだかを残し、誤統合を戻せるようにする。戻したら undone_at を立てる。
CREATE TABLE IF NOT EXISTS event_merge_decisions (
    id             BIGSERIAL PRIMARY KEY,
    decided_at     TEXT     NOT NULL,
    run_kind       TEXT     NOT NULL,
    target_id      TEXT     NOT NULL,
    absorbed_id    TEXT     NOT NULL,
    edges_json     TEXT     NOT NULL,
    edge_count     INTEGER  NOT NULL DEFAULT 0,
    rescued        INTEGER  NOT NULL DEFAULT 0,
    flags_json     TEXT     NOT NULL DEFAULT '{}',
    undone_at      TEXT,
    undone_reason  TEXT,
    focus_class    TEXT     NOT NULL DEFAULT '',
    focus_json     TEXT     NOT NULL DEFAULT ''
);
ALTER TABLE event_merge_decisions ADD COLUMN IF NOT EXISTS focus_class TEXT NOT NULL DEFAULT '';
ALTER TABLE event_merge_decisions ADD COLUMN IF NOT EXISTS focus_json TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_event_merge_decisions_absorbed ON event_merge_decisions(absorbed_id);
CREATE INDEX IF NOT EXISTS idx_event_merge_decisions_target ON event_merge_decisions(target_id);
CREATE INDEX IF NOT EXISTS idx_event_merge_decisions_decided ON event_merge_decisions(decided_at);

-- 焦点の照合で止めた統合の組 (2026-10-24 F2)。同じ組は毎時の再検出で times_seen が進むだけ。
-- action: blocked (結ばなかった) / shadow (conflict だが結んだ) / relation_candidate (lineage)
-- sampled_at: 週次の Opus 裁定に回した印 (scripts/sample_focus_vetoes.py)
CREATE TABLE IF NOT EXISTS event_merge_vetoes (
    id            BIGSERIAL PRIMARY KEY,
    item_a        TEXT    NOT NULL,
    item_b        TEXT    NOT NULL,
    klass         TEXT    NOT NULL,
    detail        TEXT    NOT NULL DEFAULT '',
    edge_count    INTEGER NOT NULL DEFAULT 0,
    action        TEXT    NOT NULL,
    mode          TEXT    NOT NULL DEFAULT '',
    first_seen_at TEXT    NOT NULL,
    last_seen_at  TEXT    NOT NULL,
    times_seen    INTEGER NOT NULL DEFAULT 1,
    sampled_at    TEXT,
    UNIQUE (item_a, item_b)
);
CREATE INDEX IF NOT EXISTS idx_event_merge_vetoes_seen ON event_merge_vetoes(last_seen_at);

-- 事象の焦点 (2026-10-24 F0、docs/eventnews_focus_redesign.md §2.3)。
-- キャッシュ — compute_focus で作り直せる。
CREATE TABLE IF NOT EXISTS event_item_focus (
    item_id        TEXT    PRIMARY KEY,
    rule_version   TEXT    NOT NULL,
    anchor_article TEXT    NOT NULL DEFAULT '',
    names_json     TEXT    NOT NULL,
    kind           TEXT    NOT NULL DEFAULT '',
    supporters     INTEGER NOT NULL DEFAULT 0,
    outsiders      INTEGER NOT NULL DEFAULT 0,
    updated_at     TEXT    NOT NULL
);

-- 焦点が変わった記録 (追記のみ、180 日)。cause = seed / join / merge / undo / split / rebuild
CREATE TABLE IF NOT EXISTS event_item_focus_log (
    id           BIGSERIAL PRIMARY KEY,
    item_id      TEXT    NOT NULL,
    changed_at   TEXT    NOT NULL,
    cause        TEXT    NOT NULL,
    decision_id  BIGINT,
    added_json   TEXT    NOT NULL DEFAULT '[]',
    removed_json TEXT    NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_event_item_focus_log_item ON event_item_focus_log(item_id);
CREATE INDEX IF NOT EXISTS idx_event_item_focus_log_changed ON event_item_focus_log(changed_at);

-- 記事の種別キャッシュ (event_kind、2026-09-03)。群化の特徴量。記事ごとに 1 回だけ分類する
CREATE TABLE IF NOT EXISTS article_kinds (
    article_id  TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    model       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

-- 深刻度の軸 (2026-09-25、src/cti/severity_axes.py)。detect ML の特徴量。記事ごとに 1 回付ける
-- model = 付けたモデル (ML は軸を付けたモデルの癖ごと学習するので、照合のために残す)
CREATE TABLE IF NOT EXISTS article_severity_axes (
    article_id    TEXT PRIMARY KEY,
    scope         TEXT NOT NULL,
    impact        TEXT NOT NULL,
    confirmation  TEXT NOT NULL,
    magnitude     TEXT NOT NULL,
    exploitation  TEXT NOT NULL,
    actor         TEXT NOT NULL,
    target        TEXT NOT NULL,
    model         TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
-- s23 (2026-10-08、docs/importance_relevance_redesign.md §4.1): 本文から付ける 5 欄。
-- 欠測は NULL のまま (false に既定しない — 消費者が「無い」と読んでしまう)。真偽値は 0/1
ALTER TABLE article_severity_axes ADD COLUMN IF NOT EXISTS recent_action INTEGER;
ALTER TABLE article_severity_axes ADD COLUMN IF NOT EXISTS victim_size TEXT;
ALTER TABLE article_severity_axes ADD COLUMN IF NOT EXISTS recoverability TEXT;
ALTER TABLE article_severity_axes ADD COLUMN IF NOT EXISTS credential_compromise INTEGER;
ALTER TABLE article_severity_axes ADD COLUMN IF NOT EXISTS distribution_compromise INTEGER;

-- 重要度の再設計 (2026-10-03、src/cti/importance_v2.py)。深刻さ (事象) と
-- 関連性 (日本・注視国・SIR) を分けて記録するだけの段 (M1・M2)。いまの
-- articles.importance は置き換えない。rule_version が古い行は毎時の段が付け直す。
-- nations / sir_ids はカンマ区切り
CREATE TABLE IF NOT EXISTS article_importance_v2 (
    article_id        TEXT PRIMARY KEY,
    severity          TEXT,
    severity_basis    TEXT NOT NULL,
    strategic_weight  TEXT,
    jp                TEXT NOT NULL,
    nations           TEXT NOT NULL,
    sir_ids           TEXT NOT NULL,
    relevant          INTEGER NOT NULL,
    rule_version      TEXT NOT NULL,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_article_importance_v2_version ON article_importance_v2(rule_version);

-- detect ML の shadow 記録 (2026-09-17、SYNTHESIS §47)。ML が「開設する」と判定した候補を
-- 記録するだけで開設は現行 (LLM detect) のまま。切替判断の差分比較に使う。
CREATE TABLE IF NOT EXISTS detect_ml_shadow (
    run_at       TEXT    NOT NULL,
    article_id   TEXT    NOT NULL,
    probability  REAL    NOT NULL,
    kind         TEXT    NOT NULL,
    llm_opened   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_at, article_id)
);

-- detect ML の候補ごとの確率の記録 (P0-17、DETECT_SCORE_RECORD=1)。採点した全候補の確率と
-- 前段 (上位 K + 下限保証) の扱い。記録だけで開設は変えない。本文は持たない。
CREATE TABLE IF NOT EXISTS detect_candidate_records (
    run_at        TEXT    NOT NULL,
    article_id    TEXT    NOT NULL,
    probability   REAL    NOT NULL,
    kind          TEXT    NOT NULL,
    in_llm_input  INTEGER NOT NULL DEFAULT 0,
    is_floor      INTEGER NOT NULL DEFAULT 0,
    is_rollup     INTEGER NOT NULL DEFAULT 0,
    threshold     REAL    NOT NULL,
    axes_model    TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (run_at, article_id)
);
CREATE INDEX IF NOT EXISTS idx_detect_candidate_records_article
    ON detect_candidate_records(article_id);

-- detect が束ねた記事の記録 (2026-10-16、M2)。LLM の束ね (llm_article_ids) と後処理後の塊
-- (final_article_ids)・開設/合流/見送りの結果を残す。variant: current = 本番の detect、
-- decompose_shadow / decompose = 分けた形 (DETECT_DECOMPOSE)。記録だけで挙動は変えない。
CREATE TABLE IF NOT EXISTS detect_bundles (
    id                 BIGSERIAL PRIMARY KEY,
    run_at             TEXT    NOT NULL,
    run_date           TEXT    NOT NULL,
    variant            TEXT    NOT NULL,
    claim_id           TEXT    NOT NULL,
    origin             TEXT    NOT NULL,
    claim              TEXT    NOT NULL,
    domain             TEXT    NOT NULL DEFAULT '',
    llm_article_ids    TEXT    NOT NULL DEFAULT '[]',
    final_article_ids  TEXT    NOT NULL DEFAULT '[]',
    outcome            TEXT    NOT NULL,
    situation_id       TEXT,
    reason             TEXT    NOT NULL DEFAULT '',
    probability        REAL,
    model              TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_detect_bundles_run ON detect_bundles(run_at);
CREATE INDEX IF NOT EXISTS idx_detect_bundles_claim ON detect_bundles(claim_id);

-- 関門に落ちた草稿 (DPO の rejected 側、2026-09-03)。採用版 (event_item_versions) と
-- 対で読む: 基底プロンプトと採用本文は版の側に既にある。書き直しが走った版にだけ 1 行
CREATE TABLE IF NOT EXISTS event_draft_rejects (
    id          BIGSERIAL PRIMARY KEY,
    item_id     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    model       TEXT NOT NULL,
    hints       TEXT NOT NULL,
    draft_json  TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_item_versions (
    item_id         TEXT     NOT NULL,
    version         INTEGER  NOT NULL,
    generated_at    TEXT     NOT NULL,
    model           TEXT     NOT NULL,
    prompt_version  TEXT     NOT NULL,
    headline        TEXT     NOT NULL,
    body_json       TEXT     NOT NULL,
    new_facts_json  TEXT     NOT NULL,
    verified_at     TEXT,
    dropped_lines   INTEGER  NOT NULL DEFAULT 0,
    repaired_ids    INTEGER  NOT NULL DEFAULT 0,
    PRIMARY KEY (item_id, version)
);
-- SFT 教師データ用: 生成に使った基底プロンプト (書き直しヒント抜き) を版と対で残す。
-- メンバー記事は後から合流して動くため、事後の再構成では正確な対にならない
-- (2026-08-27)。公開 API には出さない (内部の学習データ)。
ALTER TABLE event_item_versions ADD COLUMN IF NOT EXISTS prompt_text TEXT;
-- DA-11: 構成記事を抜いた事象の旧い版を無効化する時刻。NULL なら有効。
ALTER TABLE event_item_versions ADD COLUMN IF NOT EXISTS invalidated_at TEXT;
-- CT-16: 生成時の出典記事 id 配列 (JSON)。表示番号と生成時の [N] を一致させるため。
ALTER TABLE event_item_versions ADD COLUMN IF NOT EXISTS source_ids TEXT;

-- BOOL は使わない (dual-backend 規律) ため contributed_new_facts は SMALLINT (0/1)。
CREATE TABLE IF NOT EXISTS event_item_members (
    item_id               TEXT     NOT NULL,
    article_id            TEXT     NOT NULL,
    joined_at             TEXT     NOT NULL,
    contributed_new_facts SMALLINT NOT NULL DEFAULT 0,
    join_signal           TEXT     NOT NULL DEFAULT '',
    PRIMARY KEY (item_id, article_id)
);
CREATE INDEX IF NOT EXISTS idx_event_item_members_article
    ON event_item_members(article_id);

CREATE TABLE IF NOT EXISTS dedup_semantic_skips (
    id            BIGSERIAL PRIMARY KEY,
    skipped_url   TEXT      NOT NULL,
    skipped_title TEXT      NOT NULL,
    skipped_host  TEXT      NOT NULL,
    feed_title    TEXT      NOT NULL,
    feed_url      TEXT      NOT NULL,
    tier          TEXT      NOT NULL,
    matched_kind  TEXT      NOT NULL,
    matched_key   TEXT      NOT NULL,
    ts            TEXT      NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dedup_semantic_skips_ts ON dedup_semantic_skips(ts);
CREATE INDEX IF NOT EXISTS idx_event_pair_shadow_observed ON event_pair_shadow(observed_at);

-- 生成物の入力 (P0-18): prompt 本文を含む。ローカル専用・年齢による削除はしない。
CREATE TABLE IF NOT EXISTS generation_inputs (
    id            BIGSERIAL PRIMARY KEY,
    recorded_at   TEXT NOT NULL,
    step          TEXT NOT NULL,
    model         TEXT NOT NULL,
    product_kind  TEXT NOT NULL,
    product_id    TEXT NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    prompt_chars  INTEGER NOT NULL,
    prompt_text   TEXT NOT NULL,
    input_json    TEXT
);
ALTER TABLE generation_inputs ADD COLUMN IF NOT EXISTS input_json TEXT;
CREATE INDEX IF NOT EXISTS idx_generation_inputs_product
    ON generation_inputs(product_kind, product_id);
CREATE INDEX IF NOT EXISTS idx_generation_inputs_recorded
    ON generation_inputs(recorded_at);
-- 実行時の構成変更 (2026-11-20、11-19 監査 P1-5)。起動のたびにコードの指紋と秘密を
-- 含まない旗の値を集め、前回と違うときだけ 1 行 (src/ops/runtime_changes.py)
CREATE TABLE IF NOT EXISTS runtime_change_events (
    id          BIGSERIAL PRIMARY KEY,
    recorded_at TEXT NOT NULL,
    code_sha    TEXT NOT NULL,
    flags_sha   TEXT NOT NULL,
    detail      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runtime_change_events_recorded
    ON runtime_change_events(recorded_at);

-- triage の判定の記録 (2026-11-20、TRIAGE_DECISION_REUSE)。鍵 = sha256(URL・モデル・プロンプト)。
-- 本文は持たない (理由は LLM の短い判定理由のみ)。48h より古い行は書き込みのついでに消す
CREATE TABLE IF NOT EXISTS triage_decision_cache (
    decision_key TEXT PRIMARY KEY,
    importance   TEXT NOT NULL,
    reason       TEXT NOT NULL,
    decided_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_triage_decision_cache_decided
    ON triage_decision_cache(decided_at);

-- 意味の関門の判定の記録 (2026-11-28、src/semantic_gates/、
-- docs/dictionary_replacement_design.md §3.2)。鍵 = (関門, 対象, 入力の sha, モデル,
-- probe の形式, 問いの版)。本文は持たない (確率とラベルのみ)。
-- 同じ対象の判定を 1 度だけ計算して消費者が使い回す。180 日より古い行は段のついでに消す
CREATE TABLE IF NOT EXISTS semantic_gate_decisions (
    gate             TEXT NOT NULL,
    subject_id       TEXT NOT NULL,
    input_sha        TEXT NOT NULL,
    model            TEXT NOT NULL,
    probe_format     TEXT NOT NULL,
    question_version TEXT NOT NULL,
    probs_json       TEXT NOT NULL,
    label            TEXT NOT NULL,
    calibrated       INTEGER NOT NULL,
    baseline         TEXT,
    decided_at       TEXT NOT NULL,
    PRIMARY KEY (gate, subject_id, input_sha, model, probe_format, question_version)
);
CREATE INDEX IF NOT EXISTS idx_semantic_gate_decisions_decided
    ON semantic_gate_decisions(decided_at);
CREATE INDEX IF NOT EXISTS idx_semantic_gate_decisions_subject
    ON semantic_gate_decisions(gate, subject_id);

-- KEV 入り後の深刻度の再導出の結果 (shadow、2026-12-13、P1。vuln_notability_1213.md §8.3)。
-- 本番の article_importance_v2 は書き換えない。(記事, KEV 状態の署名) ごとに 1 行、本文なし
CREATE TABLE IF NOT EXISTS kev_rederive_shadow (
    article_id     TEXT NOT NULL,
    state_sig      TEXT NOT NULL,
    old_severity   TEXT,
    old_basis      TEXT,
    new_severity   TEXT,
    new_basis      TEXT,
    new_relevant   INTEGER NOT NULL,
    posted_channel TEXT,
    rederived_at   TEXT NOT NULL,
    PRIMARY KEY (article_id, state_sig)
);
CREATE INDEX IF NOT EXISTS idx_kev_rederive_shadow_at
    ON kev_rederive_shadow(rederived_at);

-- KEV 入りを自分たちがいつ知ったか (2026-12-13、P0。vuln_notability_1213.md §8)。
-- 掲載日 (dateAdded) との差が検知の遅れ。最初に知った時刻だけを残す (再記録は無視)。本文なし
CREATE TABLE IF NOT EXISTS kev_observations (
    cve         TEXT PRIMARY KEY,
    kev_added   TEXT,
    observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kev_observations_observed
    ON kev_observations(observed_at);

-- 地政学の救済の判定の記録 (2026-11-28、GEO_RESCUE_DECISION_REUSE)。
-- 鍵 = 判定を変えうる入力の sha256。
-- 本文は持たない。48h より古い行は書き込みのついでに消す
CREATE TABLE IF NOT EXISTS geo_rescue_decision_cache (
    decision_key TEXT PRIMARY KEY,
    rescued      INTEGER NOT NULL,
    reason       TEXT NOT NULL,
    decided_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_geo_rescue_decision_cache_decided
    ON geo_rescue_decision_cache(decided_at);

-- RSS の繰り越し回数 (2026-11-28、RSS_LOOP_PRIORITY の shadow。エイジングの材料)。
-- 鍵 = URL の sha256 (本文・URL は持たない)。14 日より古い行は書き込みのついでに消す
CREATE TABLE IF NOT EXISTS rss_carryover (
    url_key       TEXT PRIMARY KEY,
    seen_count    INTEGER NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rss_carryover_last
    ON rss_carryover(last_seen_at);

-- 記憶を持つ健全性の所見 (M3: health_findings、SQLite _SCHEMA と対)
CREATE TABLE IF NOT EXISTS health_findings (
    key               TEXT PRIMARY KEY,
    monitor           TEXT NOT NULL,
    severity          TEXT NOT NULL,
    title             TEXT NOT NULL,
    detail_json       TEXT NOT NULL DEFAULT '{}',
    first_seen        TEXT NOT NULL,
    last_seen         TEXT NOT NULL,
    resolved_at       TEXT,
    resolved_by       TEXT NOT NULL DEFAULT '',
    ack_until         TEXT,
    ack_note          TEXT NOT NULL DEFAULT '',
    reopen_count      INTEGER NOT NULL DEFAULT 0,
    last_escalated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_health_findings_open
    ON health_findings(resolved_at, monitor);
"""


def get_schema_sql() -> str:
    """全 schema を 1 つの SQL string で返す (idempotent、CREATE TABLE IF NOT EXISTS のみ)。"""
    return PG_SCHEMA_SQL

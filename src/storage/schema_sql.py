"""SQLite スキーマ SQL テキスト (run_history 分割の一部)。

``_SCHEMA_SQL`` は ``src.storage.run_history`` から re-export され、
``situation_store`` 等が参照する idempotent なスキーマ定義。
"""

from __future__ import annotations

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at      TEXT    NOT NULL,
    finished_at     TEXT,
    pipeline        TEXT    NOT NULL,
    dry_run         INTEGER NOT NULL DEFAULT 0,
    triggered_by    TEXT    NOT NULL DEFAULT 'scheduler',
    status          TEXT    NOT NULL DEFAULT 'running',
    total_fetched   INTEGER NOT NULL DEFAULT 0,
    summarized      INTEGER NOT NULL DEFAULT 0,
    posted          INTEGER NOT NULL DEFAULT 0,
    marked_read     INTEGER NOT NULL DEFAULT 0,
    error_count     INTEGER NOT NULL DEFAULT 0,
    note            TEXT
    -- Phase 5P: log_line_count / log_truncated / triage_error_count /
    -- partial_fetch / partial_fetch_count は _apply_migrations で付与する
    -- (旧 DB との互換のため CREATE TABLE には含めない)
);

CREATE INDEX IF NOT EXISTS idx_runs_started_at ON runs(started_at);

CREATE TABLE IF NOT EXISTS articles (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           INTEGER NOT NULL,
    article_id       TEXT    NOT NULL,
    title            TEXT    NOT NULL,
    url              TEXT    NOT NULL,
    feed_title       TEXT,
    -- 安定 source キー (= ManagedSource.url)。表示名 feed_title と結合キーを分離するため永続化。
    feed_url         TEXT,
    importance       TEXT,
    category         TEXT,
    status           TEXT    NOT NULL,
    failure_reason   TEXT,
    posted_channel   TEXT,
    duration_seconds REAL,
    -- Phase 5L-4: 同事象クラスタリング用キー (LLM 提供 dedup_key or CVE-ID)。
    -- 同 key の article は同事象として扱い ch 横断で重複抑制できる。
    dedup_key        TEXT,
    -- Phase 5T-K: Discord 投稿時 (wait=true) に取得した message_id/channel_id。
    -- digest pipeline が「digest 項目 → 元 Discord 投稿への 1-click 遷移」を生成。
    -- 投稿失敗 / 取得失敗時は NULL (digest 側で元記事 URL に fallback)。
    discord_message_id TEXT,
    discord_channel_id TEXT,
    -- Phase 5T-P: BriefingMessage.summary を永続化 (E1/F1 digest 生成で活用)。
    -- 過去レコード (5T-P 以前) は NULL、digest 側で title fallback。
    summary          TEXT,
    -- Phase Diamond L2: trafilatura で取得した記事本文 (~3-5KB/件)。
    -- 主用途: IoC / TTP / malware 再抽出 (article_entities backfill)。
    -- 保持はローカルのみ・既定は無期限 (BODY_PURGE_DAYS=0、2026-10-29)。>0 で N 日 retention。
    body             TEXT,
    body_fetched_at  TEXT,
    created_at       TEXT    NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_articles_run_id ON articles(run_id);
CREATE INDEX IF NOT EXISTS idx_articles_importance ON articles(importance);
CREATE INDEX IF NOT EXISTS idx_articles_status ON articles(status);
CREATE INDEX IF NOT EXISTS idx_articles_created_at ON articles(created_at);
-- 監査 2026-07-05: PK は id (serial)。article_id での記事引き / orphan 掃除 anti-join /
-- get_articles_by_ids が最大テーブルを全 scan していたため索引を追加。
CREATE INDEX IF NOT EXISTS idx_articles_article_id ON articles(article_id);
-- Phase 5L-4: idx_articles_dedup_key は _apply_migrations で作る
-- (古い DB では dedup_key カラムが先に追加される必要があるため _SCHEMA_SQL では作らない)

CREATE TABLE IF NOT EXISTS run_logs (
    run_id   INTEGER NOT NULL,
    seq      INTEGER NOT NULL,
    ts       TEXT    NOT NULL,
    stream   TEXT    NOT NULL DEFAULT 'stdout',
    line     TEXT    NOT NULL,
    PRIMARY KEY (run_id, seq),
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_run_logs_ts ON run_logs(ts);

-- Phase Diamond: 1 article から抽出された Diamond Model 4 軸の entities
-- (Capability: cve / ttp / malware_family / tool, Infrastructure: ioc_ip / ioc_domain /
--  ioc_sha256 / ioc_sha1 / ioc_md5 / ioc_url)。Adversary / Victim は articles 表に直接列
--  として持つ (actor_aliases.yaml で正規化、victim_sector_canonical / victim_country_iso)。
-- UNIQUE 制約で同一 (article, type, value) を 1 行に集約 (post 経路の冪等性確保)。
CREATE TABLE IF NOT EXISTS article_entities (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id  TEXT    NOT NULL,
    entity_type TEXT    NOT NULL,
    value       TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    UNIQUE(article_id, entity_type, value)
);

CREATE INDEX IF NOT EXISTS idx_article_entities_article_id ON article_entities(article_id);
CREATE INDEX IF NOT EXISTS idx_article_entities_type_value ON article_entities(entity_type, value);
CREATE INDEX IF NOT EXISTS idx_article_entities_created_at ON article_entities(created_at);
-- 監査 backlog 2026-07-05: LOWER(value) 照合クエリ (situation board / threat ops /
-- entity 検索の 8 箇所) が全件 scan だった。式索引で解消 (両 backend 対応)。
CREATE INDEX IF NOT EXISTS idx_article_entities_type_value_lower
    ON article_entities(entity_type, LOWER(value));

-- Phase 3a: 投稿済み記事 URL の重複排除キャッシュ
-- url_hash で完全一致を判定する。
CREATE TABLE IF NOT EXISTS dedup_seen_urls (
    url_hash    TEXT    NOT NULL PRIMARY KEY,
    url         TEXT    NOT NULL,
    article_id  TEXT,
    title       TEXT,
    first_seen  TEXT    NOT NULL,
    last_seen   TEXT    NOT NULL,
    seen_count  INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_dedup_first_seen ON dedup_seen_urls(first_seen);
CREATE INDEX IF NOT EXISTS idx_dedup_last_seen ON dedup_seen_urls(last_seen);

-- 監査 2026-07-05 P4 (将来予測): Situation indicators の forecast lifecycle (open→scored)。
-- indicators は「観測されれば判定が変わる」反証可能な予測 — 発火 (hit) / 期限切れ (expired)
-- を採点して的中率 (較正) を実測可能にする (設計 doc §3.6 の実装)。
CREATE TABLE IF NOT EXISTS situation_forecasts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    situation_id TEXT    NOT NULL,
    indicator    TEXT    NOT NULL,
    opened_at    TEXT    NOT NULL,
    horizon_days INTEGER NOT NULL DEFAULT 30,
    status       TEXT    NOT NULL DEFAULT 'open',
    scored_at    TEXT,
    note         TEXT,
    -- 較正 (2026-08-14): この指標を LLM に何回提示したか。0 = 一度も照会していない
    -- → 未発火でも外れとは採点できない (unevaluated)。判定 SSoT は forecast.py
    -- _terminal_status。revision の有無から推測せず「提示した事実」を直接記録する。
    presented_count INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_situation_forecasts_open
    ON situation_forecasts(situation_id, status);
CREATE INDEX IF NOT EXISTS idx_situation_forecasts_scored
    ON situation_forecasts(scored_at);

-- 監査 2026-07-05 P2: per-feed fetch 結果の永続化 (feed 死活検知)。
-- 「エラーにならない失敗」(恒常無産出) を run 成否と独立に観測する。
CREATE TABLE IF NOT EXISTS source_fetch_health (
    source_key           TEXT    NOT NULL PRIMARY KEY,  -- feed URL (名前より安定)
    name                 TEXT    NOT NULL,
    last_ok_at           TEXT,
    last_error_at        TEXT,
    last_error           TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_article_count   INTEGER NOT NULL DEFAULT 0,
    updated_at           TEXT    NOT NULL
);

-- 認証の監査証跡 (2026-08-02)。公開 instance の Tier1 (Cloudflare Access) について
-- **成功・失敗の両方**を残す。stdout ログだけでは deploy (コンテナ再作成) や docker の
-- ログローテーションで消えるため、監査には DB 永続が要る (実測 2026-08-02: 再作成で
-- 40 時間分のログが失われ、ログイン実績の有無を判定できなくなった)。
-- §4 の機密規約により **email は保存しない** — 識別は subject の SHA-256 先頭 12 桁。
CREATE TABLE IF NOT EXISTS access_audit (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    at           TEXT NOT NULL,               -- ISO8601 UTC
    event        TEXT NOT NULL,               -- authenticated / rejected / tier1_write
    subject_hash TEXT NOT NULL DEFAULT '',    -- 認証済みのみ (email は保存しない)
    method       TEXT NOT NULL DEFAULT '',
    path         TEXT NOT NULL DEFAULT '',
    client_ip    TEXT NOT NULL DEFAULT '',
    country      TEXT NOT NULL DEFAULT '',    -- Cf-Ipcountry (異常な所在地の検知用)
    detail       TEXT NOT NULL DEFAULT ''     -- 拒否理由の型名など
);

CREATE INDEX IF NOT EXISTS idx_access_audit_at ON access_audit(at);

-- Phase 3b: 投稿済み記事の embedding (意味的重複排除用)
-- 個人運用規模 (年間数千件) では SQLite の BLOB + numpy で十分高速。
-- Phase 5 でスケールが必要になったら ChromaDB / pgvector に移行する。
CREATE TABLE IF NOT EXISTS article_embeddings (
    url_hash   TEXT    NOT NULL PRIMARY KEY,
    url        TEXT    NOT NULL,
    title      TEXT,
    model      TEXT    NOT NULL,
    dim        INTEGER NOT NULL,
    vector     BLOB    NOT NULL,        -- float32 little-endian
    created_at TEXT    NOT NULL,
    FOREIGN KEY (url_hash) REFERENCES dedup_seen_urls(url_hash) ON DELETE CASCADE
);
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
    vector     BLOB       NOT NULL,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_summary_embeddings_model ON summary_embeddings(model);

CREATE INDEX IF NOT EXISTS idx_article_embeddings_created ON article_embeddings(created_at);
CREATE INDEX IF NOT EXISTS idx_article_embeddings_model ON article_embeddings(model);

-- Phase 5L-1: ops 通知の rate limit 用の最終送信時刻記録
-- pipeline 名ごとに「直近の成功 ops 通知」を記録し、interval 経路では
-- 24h 以内の連続通知を抑制する (失敗時は別経路で常時通知)。
CREATE TABLE IF NOT EXISTS ops_notify_log (
    pipeline_name TEXT NOT NULL PRIMARY KEY,
    last_sent_at  TEXT NOT NULL,
    last_status   TEXT NOT NULL  -- 'success' | 'failure'
);

-- Phase 5T-T1: F1 (weekly deep dive) 選定履歴。
-- novelty 判定で過去 N 時間以内の同 dedup_key を検索し、
-- 5T-T6 で composite score 重みの post-hoc 回帰にも使う。
CREATE TABLE IF NOT EXISTS f1_selections (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER NOT NULL,
    article_id      TEXT    NOT NULL,
    dedup_key       TEXT,
    composite_score REAL    NOT NULL,
    pir             REAL    NOT NULL,
    roi             REAL    NOT NULL,
    timeliness      REAL    NOT NULL,
    novelty         REAL    NOT NULL,
    selected_at     TEXT    NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_f1_selections_selected_at
    ON f1_selections(selected_at);
CREATE INDEX IF NOT EXISTS idx_f1_selections_dedup_key
    ON f1_selections(dedup_key);

-- 段5: F1 weekly recap 本文の永続化 (Retrospect で「あの週の深掘り」を読めるように)。
-- generated_at は ISO 文字列で保存し、Retrospect の週 window と文字列比較する (dialect 非依存)。
CREATE TABLE IF NOT EXISTS weekly_recaps (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER,
    period_label    TEXT    NOT NULL,
    recap_text      TEXT    NOT NULL,
    candidate_count INTEGER NOT NULL DEFAULT 0,
    generated_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_weekly_recaps_generated_at
    ON weekly_recaps(generated_at);

-- W1 (通知再設計): 日次ブリーフ (朝刊/夕刊) 合成本文の永続化。
-- 旧来ブリーフ本文は Discord のみで蒸発していた。Web「日次ブリーフ」ビューで pull 閲覧
-- できるよう本文 (synthesis + PIR focus) を保存する。generated_at は ISO 文字列で保存。
CREATE TABLE IF NOT EXISTS daily_briefs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER,
    slot            TEXT    NOT NULL,         -- 'morning' (朝刊) / 'evening' (夕刊)
    period_label    TEXT    NOT NULL,         -- 'YYYY-MM-DD' (JST)
    title           TEXT    NOT NULL,
    bluf            TEXT    NOT NULL DEFAULT '',
    summary         TEXT    NOT NULL,
    section_count   INTEGER NOT NULL DEFAULT 0,
    sources         TEXT    NOT NULL DEFAULT '[]',  -- JSON: [{title,url}]
    payload         TEXT,                           -- JSON: 構造化 payload (Web 構造描画用)
    discord_text    TEXT,                           -- Discord に投稿した要点版の本文 (2026-10-22)
    generated_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_briefs_generated_at
    ON daily_briefs(generated_at);

-- Phase 3 (Phase H 後継): 状況総括 synthesis の永続化。
-- 週次 / 月次 で生成され、PMESII-PT 軸を関係性で総括した narrative + 軸別 evidence
-- を保存。当該期間 (period_type + period_start) ごとに 1 行 (再生成は上書き)。
CREATE TABLE IF NOT EXISTS status_synthesis (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    period_type     TEXT    NOT NULL,  -- 'weekly' / 'monthly'
    period_start    TEXT    NOT NULL,  -- ISO date (UTC)
    period_end      TEXT    NOT NULL,
    headline        TEXT    NOT NULL,
    weight_section  TEXT    NOT NULL,  -- 軸別 weight 分類 (markdown)
    chain_section   TEXT    NOT NULL,  -- 軸間連鎖 narrative
    cog_section     TEXT    NOT NULL,  -- 重心 (CoG)
    spillover_section TEXT  NOT NULL,  -- 波及解釈
    pir_section     TEXT    NOT NULL,  -- PIR 達成度
    axes_evidence   TEXT    NOT NULL,  -- JSON: 軸別 evidence (drill-down 用)
    tradecraft      TEXT,              -- S2: JSON 主見立て+対立仮説+前提+覆る指標 (ICD 203)
    article_count   INTEGER NOT NULL,
    llm_model       TEXT,
    generated_at    TEXT    NOT NULL,
    UNIQUE(period_type, period_start)
);

CREATE INDEX IF NOT EXISTS idx_synthesis_period
    ON status_synthesis(period_type, period_start DESC);

-- Phase Diamond verify-spotlight: PIR Spotlight (PIR 縦断 narrative) の永続化。
-- weekly pir-spotlight pipeline が config/delivery/pir.yaml の spotlight.enabled=true な
-- PIR each に対して narrative 生成 → UPSERT。global synthesis との補完関係。
CREATE TABLE IF NOT EXISTS pir_spotlight (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    pir_id          TEXT    NOT NULL,
    pir_title       TEXT    NOT NULL,
    period_type     TEXT    NOT NULL,  -- 'daily' / 'weekly' / 'monthly'
    period_start    TEXT    NOT NULL,  -- ISO datetime (UTC)
    period_end      TEXT    NOT NULL,
    headline        TEXT    NOT NULL,
    outlook         TEXT    NOT NULL,
    key_events      TEXT    NOT NULL,  -- JSON: list[KeyEvent] (PG は JSONB、列名は両 backend 統一)
    article_count   INTEGER NOT NULL,
    llm_model       TEXT    NOT NULL,
    generated_at    TEXT    NOT NULL,
    caveats         TEXT,              -- JSON list[str] (schema 整合 2026-09-07)
    unknowns        TEXT,              -- JSON list[str]
    UNIQUE(pir_id, period_type, period_start)
);

CREATE INDEX IF NOT EXISTS idx_spotlight_pir_period
    ON pir_spotlight(pir_id, period_type, period_start DESC);

-- Phase H: taxonomy review LLM 提案の永続化。
-- weekly-taxonomy-review pipeline (月曜 10:00 JST) が 8 パターン分の
-- 提案を生成、user が UI で review (Tier 1: 1-click / Tier 2/3: 個別)。
CREATE TABLE IF NOT EXISTS taxonomy_review_proposals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER,
    proposal_type   TEXT    NOT NULL,
    tier            TEXT    NOT NULL,
    target_yaml     TEXT    NOT NULL,
    target_canonical TEXT,
    proposed_change TEXT    NOT NULL,
    rationale       TEXT    NOT NULL,
    confidence      TEXT    NOT NULL,
    evidence_count  INTEGER DEFAULT 0,
    evidence_ids    TEXT,
    status          TEXT    DEFAULT 'pending',
    created_at      TEXT    NOT NULL,
    reviewed_at     TEXT,
    reviewed_by     TEXT    DEFAULT 'manual',
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_taxonomy_status_tier
    ON taxonomy_review_proposals(status, tier);
CREATE INDEX IF NOT EXISTS idx_taxonomy_created_at
    ON taxonomy_review_proposals(created_at);

-- Actors Stage 4: MITRE 同期のレビュー提案 (新規 actor 追加 / alias 衝突)。
-- 安全な追加系差分は自動適用されるため、ここには判断が必要なものだけが入る。
-- dedup_key で同一提案の再挿入を防ぐ (rejected も含む → 却下が記憶される)。
CREATE TABLE IF NOT EXISTS actor_update_proposals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER,
    proposal_type   TEXT    NOT NULL,  -- 'mitre_new_actor' / 'mitre_alias_conflict'
    mitre_group     TEXT    NOT NULL,
    dedup_key       TEXT    NOT NULL,
    actor_id        TEXT,              -- alias_conflict: MITRE 側の帰属先 actor
    payload         TEXT    NOT NULL,  -- JSON: 提案内容 (新規 actor dict / alias 付替え情報)
    rationale       TEXT    NOT NULL,
    status          TEXT    DEFAULT 'pending',  -- 'pending' / 'accepted' / 'rejected'
    created_at      TEXT    NOT NULL,
    decided_at      TEXT,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_actor_proposals_status
    ON actor_update_proposals(status);

-- Phase 4 (将来予測 FC2): spike から導いた監視指標 + 翌期間の的中検証。
CREATE TABLE IF NOT EXISTS forecast_indicators (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    period_type     TEXT    NOT NULL,  -- 'weekly' / 'monthly'
    period_start    TEXT    NOT NULL,  -- 予測を立てた期間の開始 (ISO)
    scope           TEXT    NOT NULL,  -- 'actor' / 'intent' / 'cve' / 'malware_family'
    target_value    TEXT    NOT NULL,
    direction       TEXT    NOT NULL,  -- 'rising' / 'watch'
    z_score         REAL    NOT NULL DEFAULT 0,
    baseline_avg    REAL    NOT NULL DEFAULT 0,
    latest_count    INTEGER NOT NULL DEFAULT 0,
    rationale       TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL,
    verified_at     TEXT,               -- NULL=未検証
    hit             INTEGER,            -- NULL/0/1
    observed_count  INTEGER NOT NULL DEFAULT 0,
    UNIQUE(period_type, period_start, scope, target_value)
);
CREATE INDEX IF NOT EXISTS idx_forecast_indicators_period
    ON forecast_indicators(period_type, period_start DESC);
CREATE INDEX IF NOT EXISTS idx_forecast_indicators_open
    ON forecast_indicators(period_type, verified_at);

-- Phase 5 (学習・記憶): 記事への個人 memo / bookmark / 自由 tag / judgment log。
-- 1 article = 1 行 (article_id PK で upsert)。tags は JSON array 文字列 (TEXT)。
CREATE TABLE IF NOT EXISTS article_notes (
    article_id  TEXT    NOT NULL PRIMARY KEY,
    bookmarked  INTEGER NOT NULL DEFAULT 0,
    note        TEXT    NOT NULL DEFAULT '',
    tags        TEXT    NOT NULL DEFAULT '[]',
    judgment    TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS event_item_notes (
    item_id     TEXT NOT NULL PRIMARY KEY,
    bookmarked  INTEGER NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT '',
    tags        TEXT NOT NULL DEFAULT '[]',
    judgment    TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_article_notes_bookmarked
    ON article_notes(bookmarked, updated_at DESC);

-- Situation Ledger (状況台帳): 持続する情勢ライン + 判定 revision + 証拠 + 関係 + 選定台帳。
-- 設計: docs/synthesis_situation_ledger_design.md (段A)。SYNTHESIS_STATE flag 裏。
CREATE TABLE IF NOT EXISTS situations (
    situation_id     TEXT    NOT NULL PRIMARY KEY,  -- 's-'+sha1(title) 短縮。standing は明示 id
    title            TEXT    NOT NULL,
    domain           TEXT    NOT NULL DEFAULT 'unclassified',
    status           TEXT    NOT NULL DEFAULT 'active',  -- active / dormant / closed
    anchors          TEXT    NOT NULL DEFAULT '[]',  -- JSON ["type:value", ...] (identity/割当キー)
    pir_ids          TEXT    NOT NULL DEFAULT '[]',  -- JSON (証拠記事の pir entity 由来)
    opened_at        TEXT    NOT NULL,
    last_evidence_at TEXT    NOT NULL,
    closed_at        TEXT,
    kind             TEXT    NOT NULL DEFAULT 'event',  -- event / standing (常設情報要求、段A)
    -- 統合で吸収された側が指す統合先 (2026-09-22)。⭐ **redirect + 墓標** — 行は消さず
    -- 全経路から外す。closed にするだけでは open_situation が同一 title ハッシュの行を
    -- status を問わず返すため、同じ題名の claim で吸収された側が復活する (ゾンビ経路)。
    merged_into      TEXT
);
CREATE INDEX IF NOT EXISTS idx_situations_status
    ON situations(status, last_evidence_at DESC);

CREATE TABLE IF NOT EXISTS situation_revisions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    situation_id       TEXT    NOT NULL,
    rev                INTEGER NOT NULL,
    run_id             TEXT    NOT NULL DEFAULT '',
    claim              TEXT    NOT NULL,
    claim_type         TEXT    NOT NULL DEFAULT 'ongoing_activity',
    leading_hypothesis TEXT    NOT NULL,
    confidence         TEXT    NOT NULL,
    confidence_basis   TEXT    NOT NULL DEFAULT '',
    hypotheses         TEXT    NOT NULL DEFAULT '[]',  -- JSON ACH 行列
    assumptions        TEXT    NOT NULL DEFAULT '[]',
    missing            TEXT    NOT NULL DEFAULT '[]',
    indicators         TEXT    NOT NULL DEFAULT '[]',
    implication        TEXT    NOT NULL DEFAULT '',
    delta_type         TEXT    NOT NULL,  -- opened/strengthened/weakened/hypothesis_flip/... (§2.1)
    delta_note         TEXT    NOT NULL DEFAULT '',
    created_at         TEXT    NOT NULL,
    UNIQUE(situation_id, rev)
);
CREATE INDEX IF NOT EXISTS idx_situation_revisions_sid
    ON situation_revisions(situation_id, rev DESC);

-- 観測と判断は別状態 (2026-07-16 状態分離): read_at = 接地 prompt に本文が供給された
-- 最終時刻 (NULL=未読)、assessed_at = ACH が証拠として引用した最終時刻 (NULL=未評価)。
-- polarity/attribution_basis/excerpt/source_tier は assessed_at IS NOT NULL の行でのみ有意
-- (割当だけの行を「中立の証拠」と混同しない)。
CREATE TABLE IF NOT EXISTS situation_evidence (
    situation_id      TEXT NOT NULL,
    article_id        TEXT NOT NULL,
    polarity          TEXT NOT NULL DEFAULT 'neutral',
    attribution_basis TEXT NOT NULL DEFAULT 'unattributed',
    excerpt           TEXT NOT NULL DEFAULT '',
    source_tier       TEXT NOT NULL DEFAULT 'unknown',
    added_at          TEXT NOT NULL,
    assigned_by       TEXT NOT NULL DEFAULT 'anchor',  -- seed / anchor / nation / token / llm
    read_at           TEXT,
    assessed_at       TEXT,
    PRIMARY KEY (situation_id, article_id)
);
CREATE INDEX IF NOT EXISTS idx_situation_evidence_article
    ON situation_evidence(article_id);

CREATE TABLE IF NOT EXISTS situation_relations (
    a_id       TEXT NOT NULL,
    b_id       TEXT NOT NULL,
    rel_type   TEXT NOT NULL,  -- same_actor / same_campaign / shared_nation / temporal_sequence
    basis      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (a_id, b_id, rel_type)
);

CREATE TABLE IF NOT EXISTS situation_detection_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at       TEXT NOT NULL,
    article_id   TEXT NOT NULL,
    decision     TEXT NOT NULL,  -- assigned / opened / rejected / unassigned
    reason       TEXT NOT NULL DEFAULT '',
    situation_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_situation_detection_run
    ON situation_detection_log(run_at DESC);

-- 背景ジョブの最終実行 (2026-07-06 統一ジョブ制御)。bespoke/reactive ジョブの
-- 「いつ最後に走り成否は」を 1 行/job で記録 (K1 pipeline は runs テーブルが持つ)。
CREATE TABLE IF NOT EXISTS job_last_run (
    job_id      TEXT NOT NULL PRIMARY KEY,
    last_run_at TEXT NOT NULL,
    status      TEXT NOT NULL,  -- succeeded / failed / partial_failure / running
    detail      TEXT NOT NULL DEFAULT '',
    outcome     TEXT,           -- ok / empty / skipped / degraded / failed (M2)
    reason      TEXT NOT NULL DEFAULT '',
    counts_json TEXT NOT NULL DEFAULT '{}'
);

-- 背景ジョブの実行履歴 (2026-07-07 実行状況一覧性)。bespoke/reactive ジョブの
-- 複数実行記録を append で残す (K1 pipeline は runs テーブルが履歴を持つ)。
-- 詳細パネルの実行履歴表示用。30 日超は起動時 purge。
CREATE TABLE IF NOT EXISTS job_run_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      TEXT NOT NULL,
    ran_at      TEXT NOT NULL,
    status      TEXT NOT NULL,  -- succeeded / failed / partial_failure
    detail      TEXT NOT NULL DEFAULT '',
    outcome     TEXT,           -- ok / empty / skipped / degraded / failed (M2)
    reason      TEXT NOT NULL DEFAULT '',
    counts_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_job_run_log_job ON job_run_log(job_id, ran_at DESC);
CREATE INDEX IF NOT EXISTS idx_job_run_log_outcome ON job_run_log(job_id, outcome, ran_at DESC);

-- 概念 PIR の LLM 主題判定 verdict (2026-07-23、docs/pir_concept_llm_judge_design.md)。
-- 負の verdict も保存する (不適合候補を毎日再判定しないための要)。
-- pir_rev = PIR title+description+question のハッシュ — PIR 編集で自動 stale になり
-- 次回バッチが再判定する。verdict は category と同格の「永続化された意味的事実」で、
-- 消費 (rebuild/KPI/preview) は決定論のまま。
CREATE TABLE IF NOT EXISTS pir_llm_judgments (
    article_id TEXT NOT NULL,
    pir_id     TEXT NOT NULL,
    matched    INTEGER NOT NULL,           -- 1/0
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
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    provider      TEXT NOT NULL,          -- "anthropic" / "claudecode" / 接続先 slug
    model         TEXT NOT NULL,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    duration_ms   INTEGER NOT NULL DEFAULT 0,
    -- 消費台帳の一本化 (2026-07-26): claudecode (サブスク) も本テーブルへ記録。
    -- cache_read_tokens / cost_usd は bridge が CLI から得る自己観測値 (他 provider は 0)。
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd      REAL NOT NULL DEFAULT 0,
    -- P0-16 (2026-10-29): ローカル (provider='ollama') の step 別の記録。外部の行は NULL。
    -- 本文は持たない。容量の計画 (回/日 × 秒/回、hit_token_cap の率) 用。
    step          TEXT,
    max_tokens    INTEGER,
    hit_token_cap INTEGER,
    structured    INTEGER,
    output_chars  INTEGER,
    error_class   TEXT,
    -- logprob 経路 (provider='ollama-probe') の選択肢の有無 / floor で補ったか、受け皿に落ちた回
    choices_present INTEGER,
    floor_used    INTEGER,
    fallback      INTEGER,
    -- Ollama の時間の内訳 (ms、2026-10-30)。prefill / decode / load を分けて速度低下を診断する
    load_ms       INTEGER,
    prompt_eval_ms INTEGER,
    eval_ms       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_llm_usage_provider_ts
    ON llm_usage(provider, ts DESC);
CREATE INDEX IF NOT EXISTS idx_llm_usage_ts
    ON llm_usage(ts);

-- アクター辞書 Phase1 F7 (2026-07-26): アクター行動史の月次期間行 (決定論蒸留)。
-- subject 記事 (articles.subject_actor_ids、主題判定層 2026-07-17 稼働) の月次集計を
-- 週次 actor-history-distill ジョブが当月+前月のみ UPSERT (それ以前の月は不干渉)。
-- 行は判断記録ではなく決定論射影 — 上流訂正時の窓内再蒸留は正当。再計算不能域
-- (body purge 後) では「当時の identity モデル下の観測記録」として立つ (観測≠世界)。
-- actor_id は書込時 canonical のまま不改変、merge 後の合算は表示時 resolve_actor_id()。
CREATE TABLE IF NOT EXISTS actor_observed_profile (
    actor_id         TEXT NOT NULL,
    month            TEXT NOT NULL,               -- 'YYYY-MM' (JST 境界)
    subject_articles INTEGER NOT NULL DEFAULT 0,  -- distinct article_id (run 横断重複排除)
    distinct_sources INTEGER NOT NULL DEFAULT 0,  -- distinct feed_url (量的支配の区別用)
    sectors          TEXT NOT NULL DEFAULT '{}',  -- JSON: {sector: count} (PG は JSONB)
    countries        TEXT NOT NULL DEFAULT '{}',  -- JSON: {iso2: count}
    malware          TEXT NOT NULL DEFAULT '{}',  -- JSON: {family: count}
    ttps             TEXT NOT NULL DEFAULT '{}',  -- JSON: {ttp_id: count}
    campaigns        TEXT NOT NULL DEFAULT '{}',  -- JSON: {name: count}
    japan_targeted   INTEGER NOT NULL DEFAULT 0,  -- 日本標的 subject 記事数 (japan_relevance SSoT)
    kev_hits         INTEGER NOT NULL DEFAULT 0,  -- KEV 掲載 CVE を含む subject 記事数
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (actor_id, month)
);

-- アクター辞書 Phase2 F5 (2026-07-26): alias 使用統計。取込時の本文照合で実際に
-- ヒットした名前 (canonical/alias) を記事単位で記録し、「どの別名が実際に発火して
-- いるか」を辞書 UI に開示する (死に alias の整理判断の材料)。記事単位 PK により
-- run 横断の重複行でも二重計上しない (INSERT OR IGNORE)。purge 対象外。
CREATE TABLE IF NOT EXISTS actor_alias_usage (
    article_id TEXT NOT NULL,
    actor_id   TEXT NOT NULL,
    name       TEXT NOT NULL,   -- ヒットした名前 (canonical or alias、辞書表記)
    month      TEXT NOT NULL,   -- 'YYYY-MM' (JST)
    created_at TEXT NOT NULL,
    PRIMARY KEY (article_id, actor_id, name)
);
CREATE INDEX IF NOT EXISTS idx_alias_usage_actor
    ON actor_alias_usage(actor_id, month);

-- 本文日本語訳のチャンク単位キャッシュ (2026-08-06 resumable 翻訳)。
-- 翻訳器はチャンク 1 つ訳すごとにここへ確定保存し、失敗・時間切れ後は
-- 未訳チャンクだけを続きから処理する。全チャンク完了で articles.body_ja へ
-- 連結保存し本表の行は削除する (= 平常時は空。行が残る = 翻訳が途中)。
-- body_hash は分割元本文の指紋で、reprocess の本文差し替えを検知して
-- 古い部分訳を無効化する。
CREATE TABLE IF NOT EXISTS body_ja_chunks (
    article_id TEXT    NOT NULL,
    seq        INTEGER NOT NULL,   -- 0 始まりのチャンク番号
    total      INTEGER NOT NULL,   -- 分割時のチャンク総数 (進捗表示用)
    body_hash  TEXT    NOT NULL,   -- 分割元本文の SHA-256 先頭 16 桁
    text       TEXT    NOT NULL,
    created_at TEXT    NOT NULL,
    PRIMARY KEY (article_id, seq)
);

-- ops 通知の永続化 (2026-08-21、PG _SCHEMA と対)。post_ops_message は従来 Discord ops
-- webhook へ送るだけで DB に残さず、webhook 不達・未設定の警告が痕跡なく消えていた
-- (確立教訓「stdout は監査にならない」「成功も記録しないと沈黙の意味を決められない」に
-- 反する)。webhook 送信の成否に関わらず必ず 1 行残す (access_audit と同型の設計)。
CREATE TABLE IF NOT EXISTS ops_notices (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT    NOT NULL,               -- ISO8601 UTC
    title      TEXT    NOT NULL,
    body       TEXT    NOT NULL,
    importance TEXT    NOT NULL DEFAULT 'low',  -- high/medium/low (vocab "importance" 流用)
    sent       INTEGER NOT NULL DEFAULT 0,      -- 1/0 (webhook 送信成否)
    attempts   INTEGER NOT NULL DEFAULT 1       -- 送信試行回数 (JB-16)
);

CREATE INDEX IF NOT EXISTS idx_ops_notices_created_at ON ops_notices(created_at);

-- 記憶を持つ健全性の所見 (M3: health_findings、PG _SCHEMA と対)
CREATE TABLE IF NOT EXISTS health_findings (
    key               TEXT PRIMARY KEY,
    monitor           TEXT NOT NULL,
    severity          TEXT NOT NULL,            -- info | warn | critical
    title             TEXT NOT NULL,
    detail_json       TEXT NOT NULL DEFAULT '{}',
    first_seen        TEXT NOT NULL,            -- ISO8601 UTC
    last_seen         TEXT NOT NULL,
    resolved_at       TEXT,
    resolved_by       TEXT NOT NULL DEFAULT '', -- auto | manual
    ack_until         TEXT,
    ack_note          TEXT NOT NULL DEFAULT '',
    reopen_count      INTEGER NOT NULL DEFAULT 0,
    last_escalated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_health_findings_open
    ON health_findings(resolved_at, monitor);

-- triage の落選記録 (2026-10-02、PG _SCHEMA と対)。落選した記事は articles に行を作らず
-- URL 既読化だけされ、理由は 30 日で消える run_logs にしか無かった = 誤った落選を後から
-- 確かめられない。理由つきで残し、購読ソース画面で媒体ごとに読む。retention 180 日。
CREATE TABLE IF NOT EXISTS triage_rejections (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id  TEXT    NOT NULL,
    url         TEXT    NOT NULL,
    title       TEXT    NOT NULL,
    feed_title  TEXT    NOT NULL,
    feed_url    TEXT    NOT NULL,
    importance  TEXT    NOT NULL,
    reason      TEXT    NOT NULL,
    ts          TEXT    NOT NULL                -- ISO8601 UTC
);
CREATE INDEX IF NOT EXISTS idx_triage_rejections_ts ON triage_rejections(ts);

-- 被害組織名の別名判定のキャッシュ (2026-10-12、PG _SCHEMA と対)。群化が「被害者が食い違う
-- 別事象」と塞ぐ組のうち、別名 (日本語 ⇔ 英語・略称・旧社名・親子会社) を判定役の logit で畳む
-- (src/eventnews/org_identity.py)。名前の組ごとに 1 度だけ判定する。
-- form は問いの版 + probe 形式 (@gemma4) + 判定モデル (#<model>)。
CREATE TABLE IF NOT EXISTS org_identity_pairs (
    key_a     TEXT NOT NULL,
    key_b     TEXT NOT NULL,
    form      TEXT NOT NULL,
    logit     REAL NOT NULL,
    judged_at TEXT NOT NULL,                    -- ISO8601 UTC
    PRIMARY KEY (key_a, key_b, form)
);

-- 被害組織名の別名辞書 (2026-10-31、ORG-D-IMPL、PG _SCHEMA と対)。
-- org_identity_pairs の「同一」判定を連結した写像 (照合キー → 代表キー) を実体化したもの。
-- EVENTNEWS_ORG_ALIAS_SOURCE=dict のときだけ読まれる (既定 pairs では未使用)。
-- source='pairs' は build_org_alias_dict.py が作る行。
CREATE TABLE IF NOT EXISTS org_alias_dict (
    alias_key     TEXT NOT NULL PRIMARY KEY,
    canonical_key TEXT NOT NULL,
    source        TEXT NOT NULL,
    updated_at    TEXT NOT NULL                 -- ISO8601 UTC
);

-- triage 影子記録 (2026-10-08、M4、docs/importance_relevance_redesign.md §6)。s23 投入前に
-- 「平たい triage (TRIAGE_FLAT) + 取り込み時ヒント (src.cti.ingest_relevance)」の新しい
-- 取り込み判定を、本番 (現行 triage) の判定と並べて記録する安全網。本番の判定は変えない
-- (記録のみ)。1 run あたりの件数上限あり (停止・旗撤去済)。retention 60 日。
-- title/feed_title は articles 行に依存しない (落選記事は articles 行が無い、
-- triage_rejections と同じ理由で直接保存する)。
CREATE TABLE IF NOT EXISTS triage_shadow (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id          TEXT    NOT NULL,
    url                 TEXT    NOT NULL,
    title               TEXT    NOT NULL,
    feed_title          TEXT    NOT NULL,
    feed_url            TEXT    NOT NULL,
    current_importance  TEXT    NOT NULL,
    current_kept        INTEGER NOT NULL,       -- 0/1
    flat_importance      TEXT    NOT NULL,
    hint_fired          INTEGER NOT NULL,       -- 0/1
    hint_reasons        TEXT    NOT NULL,       -- 発火理由をカンマ区切りで保存 (空文字=未発火)
    new_kept            INTEGER NOT NULL,       -- 0/1 (flat_importance>=medium OR hint_fired)
    created_at          TEXT    NOT NULL,               -- ISO8601 UTC
    -- 日本関連性 ML カスケード (M4、2026-10-08)。既存 DB への追加は _apply_migrations で行う。
    jp_prob             REAL,       -- src.cti.relevance_ml の y_jp 確率 (モデル不在/失敗=NULL)
    jp_ml_fired         INTEGER,    -- 0/1/NULL (99%-recall 閾値、カスケード前)
    jp_cascade          INTEGER,    -- 0/1/NULL (帯外=LLM 未呼出、NULL)
    new_kept_v2         INTEGER     -- 0/1/NULL (flat>=medium OR jp_final OR 決定論ヒント)
);
CREATE INDEX IF NOT EXISTS idx_triage_shadow_created_at ON triage_shadow(created_at);

-- routing v2 の shadow 記録 (2026-10-10、M3b 段1、docs/importance_relevance_redesign.md)。
-- 重要度の再設計ベースの新ルール (M3B_RULES) を、本番の投稿先 (現行 v12 ルール) と並べて
-- 記録する安全網。本番の投稿先は変えない (記録のみ)。1 記事 = route() 時点の 1 回のみ記録。
-- retention は triage_shadow と同じ 60 日。
CREATE TABLE IF NOT EXISTS routing_v2_shadow (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id      TEXT    NOT NULL,
    created_at      TEXT    NOT NULL,       -- ISO8601 UTC
    old_channel     TEXT    NOT NULL,       -- 現行 v12 ルールの投稿先 (本番で実際に使われた)
    old_rule_id     TEXT    NOT NULL,
    new_channel     TEXT    NOT NULL,       -- M3B_RULES の判定 (shadow、未登録 channel 可)
    new_rule_id     TEXT    NOT NULL,
    severity        TEXT    NOT NULL,       -- ImportanceV2.severity (S3/S2/S1/空=None)
    severity_basis  TEXT    NOT NULL,
    jp              TEXT    NOT NULL,       -- ImportanceV2.jp (targeted/affected/mentioned/none)
    relevant        INTEGER NOT NULL,       -- 0/1
    importance      TEXT    NOT NULL        -- 投稿時の articles.importance (high/medium/low)
);
CREATE INDEX IF NOT EXISTS idx_routing_v2_shadow_created_at ON routing_v2_shadow(created_at);


-- Grok の描画されなかったレポートの取り直しの記録 (2026-10-29 P0-25)。メール (IMAP UID) ごとに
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

-- 翻訳キューの失敗の印 (2026-10-29 P0-24)。同じ未訳の先頭 40 件が毎時選び直されて
-- キューが詰まるのを防ぐ (失敗回数に応じて一定時間 list_articles_untranslated から外す)。
-- 本文・訳文は持たない。purge は last_failed_at 基準で 90 日。
CREATE TABLE IF NOT EXISTS translate_attempts (
    article_id     TEXT PRIMARY KEY,
    fail_count     INTEGER NOT NULL DEFAULT 0,
    last_failed_at TEXT NOT NULL,             -- ISO8601 UTC
    last_reason    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_translate_attempts_last_failed ON translate_attempts(last_failed_at);

-- 深刻さ C (Jev 型の問い + ML) の影の記録 (2026-10-22)。配信・重要度は変えない (記録のみ)。
-- 1 記事 1 行 (article_id UNIQUE)。skip_reason あり = A の決まりごとが外した記事
-- (問いは当てていない)。
CREATE TABLE IF NOT EXISTS severity_c_shadow (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id     TEXT    NOT NULL UNIQUE,
    created_at     TEXT    NOT NULL,       -- ISO8601 UTC
    skip_reason    TEXT,                   -- non_cyber / derivative / roundup / NULL (問いを当てた)
    p_s3           REAL,                   -- RF の P(S3)。skip 時は NULL
    would_s3       INTEGER,                -- 0/1 (p_s3 >= threshold)。skip 時は NULL
    threshold      REAL,
    probe_model    TEXT,                   -- 問いを当てたモデル (その時の fast ティアの割当)
    trained_model  TEXT,                   -- RF を学習したときのモデル
    model_match    INTEGER,                -- 0/1 (probe_model == trained_model)
    probs_json     TEXT,                   -- {問い id: P(はい)} (欠測は null)
    a_severity     TEXT,                   -- そのときの A (決まりごと) の S1〜S3 / NULL
    a_basis        TEXT                    -- A の根拠名 (SEVERITY_BASES)
);
CREATE INDEX IF NOT EXISTS idx_severity_c_shadow_created_at ON severity_c_shadow(created_at);

-- 事象どうしの導いた線の日次の観測の写し (2026-11-02 GRAPH-G0)。導出 (relations.py・焦点の
-- 照合) が SSoT で、これは作り直せる写し。1 日 1 回、同じ日の再実行は derived_at の行を置き換える。
-- 記録だけ (EVENT_EDGES_RECORD)。本文は持たない。retention 180 日。
CREATE TABLE IF NOT EXISTS event_edge_records (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    derived_at    TEXT    NOT NULL,       -- 写した日 (UTC, YYYY-MM-DD)
    edge_key      TEXT    NOT NULL,       -- min(a,b)|max(a,b)|edge_type|rule_version
    item_a        TEXT    NOT NULL,
    item_b        TEXT    NOT NULL,
    root_a        TEXT    NOT NULL,       -- merged_into をたどった根
    root_b        TEXT    NOT NULL,
    edge_type     TEXT    NOT NULL,       -- same_actor / incident / lineage
    rel_type      TEXT    NOT NULL DEFAULT '',  -- 導出の元の種類 (follow_up / side / contains 等)
    source        TEXT    NOT NULL DEFAULT '',  -- derived / veto / decision
    basis_json    TEXT    NOT NULL DEFAULT '[]',
    score         REAL,                   -- incident=確率 / same_actor=cos / lineage=NULL
    rule_version  TEXT    NOT NULL DEFAULT '',
    model_sha     TEXT    NOT NULL DEFAULT '',
    tier          TEXT    NOT NULL DEFAULT 'check',  -- 写した時点の edge_tiers の値
    created_at    TEXT    NOT NULL,
    UNIQUE (derived_at, edge_key)
);
CREATE INDEX IF NOT EXISTS idx_event_edge_records_derived ON event_edge_records(derived_at);
CREATE INDEX IF NOT EXISTS idx_event_edge_records_item_a ON event_edge_records(item_a);
CREATE INDEX IF NOT EXISTS idx_event_edge_records_item_b ON event_edge_records(item_b);

-- 地政学の救済の判定 v2 の影の記録 (2026-10-31)。本番の救済 (flat) は変えない (記録のみ)。
-- 救済の候補 1 件 = 1 行。triage の時点で写し (pending)、毎時保守チェーンの段で判定する。
-- 判定が見た入力 (題・本文プレビュー) を正解付けのために持つ (ローカルのみ。公開面の書き出しは
-- 読まない・集計 API は件数だけ)。retention 180 日。
CREATE TABLE IF NOT EXISTS geo_rescue_shadow (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id          TEXT    NOT NULL,
    created_at          TEXT    NOT NULL,       -- ISO8601 UTC (triage の時点で写した時刻)
    flat                TEXT    NOT NULL,       -- 本番の救済の判定 (high/medium/low/error)
    prompt_mode         TEXT    NOT NULL,       -- 本番の救済の prompt の選択 (flat / pir)
    pir                 TEXT,                   -- pir の判定 (判定の段で埋める)
    status              TEXT    NOT NULL,       -- pending / ok / error / expired
    cue_types           TEXT    NOT NULL,       -- 手掛かりの種類のカンマ区切り (空 = 手掛かりなし)
    p_qw                REAL,
    p_qc                REAL,
    p_qd                REAL,
    judged              INTEGER,                -- 0/1 (status=ok のときだけ)
    model               TEXT,                   -- pir の判定のモデル
    model_digest        TEXT,
    judge_model         TEXT,                   -- 問いのモデル (Step.GEO_RESCUE_JUDGE の解決先)
    judge_model_digest  TEXT,
    flat_error          INTEGER NOT NULL,
    pir_error           INTEGER NOT NULL,
    judge_failed        INTEGER NOT NULL,
    input_kind          TEXT,                   -- body / summary
    input_sha256        TEXT,                   -- 題 + 本文プレビューの sha256
    title               TEXT,                   -- 判定が見た題 (ローカルのみ。公開面・ログ不可)
    input_text          TEXT,                   -- 判定が見た本文プレビュー (≤ 1,500 字)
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
    p_cur             REAL,
    created_at        TEXT    NOT NULL,
    PRIMARY KEY (pair_key, question_version, model)
);
CREATE INDEX IF NOT EXISTS idx_event_pair_probe_ts ON event_pair_probe(created_at);
CREATE TABLE IF NOT EXISTS pair_judge_v2_shadow (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    observed_at  TEXT    NOT NULL,
    a            TEXT    NOT NULL,
    b            TEXT    NOT NULL,
    item_a       TEXT    NOT NULL,
    item_b       TEXT    NOT NULL,
    source       TEXT    NOT NULL,
    p_old        REAL,
    approve_old  INTEGER NOT NULL,
    p_new        REAL    NOT NULL,
    approve_new  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pair_judge_v2_shadow_ts ON pair_judge_v2_shadow(observed_at);

CREATE TABLE IF NOT EXISTS geo_rescue_learned_shadow (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id        TEXT    NOT NULL UNIQUE,
    created_at        TEXT    NOT NULL,
    p_ml              REAL    NOT NULL,
    ml_rescued        INTEGER NOT NULL,
    v2_judged         INTEGER,
    flat              TEXT    NOT NULL,
    pir               TEXT,
    threshold         REAL    NOT NULL,
    probe_model       TEXT,
    probe_model_match INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_geo_rescue_learned_ts
    ON geo_rescue_learned_shadow(created_at);

-- 影の記録の構造化ログ (SHADOW_EVENT_SINK、2026-11-27)。コンテナ再作成で stdout が消えるため、
-- 許可リストの shadow イベントだけを payload (機密キー除外) つきで残す。retention 180 日。
CREATE TABLE IF NOT EXISTS shadow_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    event        TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shadow_events_event_ts ON shadow_events(event, ts);

-- 遅延正解ラベル = **凍結資産** (2026-08-21 導入、2026-08-22 に producer 撤収)。
-- 「当時の判定 vs 後日確定した事実」の突合結果を証拠源層 (source=E0..E3) 付きで蓄積した
-- 78 件。新規収穫は行われない — 供給が構造的に不足していた (独立ラベル 8 件/65 日・
-- 国家系 APT はゼロ) ため自己進化チューニングごと撤収した。蓄積分は将来の評価母集団
-- として残す。経緯は docs/self_evolving_tuning_design.md §0。
CREATE TABLE IF NOT EXISTS tuning_labels (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key     TEXT    NOT NULL UNIQUE,
    article_id    TEXT,                       -- NULL = 記事に紐づかない事実 (識別系など)
    field         TEXT    NOT NULL,           -- subject_actor / editorial_stance / ...
    label_value   TEXT    NOT NULL,
    source        TEXT    NOT NULL,           -- 証拠源層: E0/E1/E2/E3 (P1 は E1/E3 のみ)
    -- strong / weak / self_source (突合の両辺が同一ソース由来 = 不変条件14 で
    -- 独立ラベルとして数えない隔離マーカー、2026-08-22。削除でなく strength 更新で隔離)
    strength      TEXT    NOT NULL,
    arrived_at    TEXT    NOT NULL,           -- ISO8601 UTC (正解が確定した時刻)
    provenance    TEXT    NOT NULL,           -- JSON: 由来 (producer / 根拠 id)。自由文は入れない
    superseded_by INTEGER,                    -- 後続ラベルによる置換 (NULL = 現行)
    -- 学習テキストの凍結 (§13-3、2026-08-22): 本文は purge されうる (BODY_PURGE_DAYS>0) ため、
    -- 収穫時に (title/本文抜粋/候補/分類) を JSON で写経する — ラベルは残るのに教材が
    -- 消える「恒久資産の時限崩壊」の根治。goldset と同じ凍結原理
    snapshot      TEXT
);

CREATE INDEX IF NOT EXISTS idx_tuning_labels_field_source
    ON tuning_labels(field, source);
CREATE INDEX IF NOT EXISTS idx_tuning_labels_article
    ON tuning_labels(article_id);

-- goldset 切替評価の記録 (2026-08-22)。
-- goldset 3 者比較 (kind=goldset_cutover) の結果を weekly-goldset-eval が
-- 永続化する。(prompt_id, kind, to_version) の既存行チェックが冪等性と flip-flop 防止の
-- 状態を兼ねる (成功も記録する — 記録が無いと「評価済み」と「未評価」を区別できない)。
CREATE TABLE IF NOT EXISTS tuning_evals (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_id    TEXT    NOT NULL,   -- summarizer / judgment ...
    kind         TEXT    NOT NULL,   -- goldset_cutover
    from_version INTEGER,            -- 比較元の旧版 / rollback の復元先
    to_version   INTEGER,            -- 比較先の新版 / 劣化を検出した版
    verdict      TEXT    NOT NULL,   -- pass / degraded / would_rollback / rolled_back 等
    mode         TEXT    NOT NULL,   -- measure / shadow / applied
    detail       TEXT    NOT NULL,   -- JSON (自由文は入れない)
    created_at   TEXT    NOT NULL    -- ISO8601 UTC
);

CREATE INDEX IF NOT EXISTS idx_tuning_evals_lookup
    ON tuning_evals(prompt_id, kind, to_version);

-- 事象単位ニュース (event news) v1 (2026-08-23、docs/event_news_design.md §11)。
-- 収集した記事を事象単位に群化し、群ごとに LLM が 1 本の「ニュース」を精製する層。
-- v1 は shadow (本番配信・スケジューラには未接続)。id は grouping モジュールが指定する。
CREATE TABLE IF NOT EXISTS event_items (
    id                    TEXT    PRIMARY KEY,
    -- 'live' | 'replay' — replay 行 (評価用の逐次再適用) の本番混入を防ぐ区別 (§2)
    origin                TEXT    NOT NULL,
    first_reported_at     TEXT    NOT NULL,
    last_reported_at      TEXT    NOT NULL,
    -- 'new' | 'updated' | 'reinforced' | 'dormant' (§7、判定はすべて決定論)
    status                TEXT    NOT NULL DEFAULT 'new',
    change_kind           TEXT,                            -- 'add' | 'correct' | NULL (§7)
    -- 0 = 未生成 (生成失敗含む)。version=0 は状態に関わらず無条件に再生成対象 (§7)
    current_version       INTEGER NOT NULL DEFAULT 0,
    merged_into           TEXT,                             -- v1 は未使用 (将来の手動併合)
    related_to            TEXT,                             -- 遡及分割の子→分割元
    importance            TEXT    NOT NULL DEFAULT '',      -- 構成記事の最大値 (集約のみ、§10)
    best_source_tier      TEXT    NOT NULL DEFAULT '',
    independent_sources   INTEGER NOT NULL DEFAULT 0,
    -- NULL が 0 と読まれる二重の嘘を型で防ぐため NOT NULL DEFAULT 0 (§8)
    state_media_count     INTEGER NOT NULL DEFAULT 0,
    unclassified_sources  INTEGER NOT NULL DEFAULT 0,
    created_at            TEXT    NOT NULL,
    updated_at            TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_items_origin_status
    ON event_items(origin, status, last_reported_at);

-- 版履歴 (§6/§9)。保持上限 20/item、ただし version=1 は常に保持 (訂正の追跡可能性)。
-- 群化のシャドー記録 (2026-08-31)。ML 判定の材料を実トラフィックで貯める。
-- 本番の挙動は変えない — 現行の規則の判定 (rule_joined) と並べて残すだけ。
CREATE TABLE IF NOT EXISTS event_pair_shadow (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    observed_at    TEXT     NOT NULL,
    left_id        TEXT     NOT NULL,
    right_id       TEXT     NOT NULL,
    features_json  TEXT     NOT NULL,
    llm_same       INTEGER,
    rule_joined    INTEGER  NOT NULL,
    cos            REAL     NOT NULL,
    ml_proba       REAL,
    ml_joined      INTEGER
);

-- 統合の判断記録 (2026-10-22)。吸収された事象 1 つ = 1 行。どの記事対 (cos・ML 確率) と
-- どの関門の状態で結んだかを残し、誤統合を戻せるようにする。戻したら undone_at を立てる。
CREATE TABLE IF NOT EXISTS event_merge_decisions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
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
CREATE INDEX IF NOT EXISTS idx_event_merge_decisions_absorbed ON event_merge_decisions(absorbed_id);
CREATE INDEX IF NOT EXISTS idx_event_merge_decisions_target ON event_merge_decisions(target_id);
CREATE INDEX IF NOT EXISTS idx_event_merge_decisions_decided ON event_merge_decisions(decided_at);

-- 焦点の照合で止めた統合の組 (2026-10-24 F2)。同じ組は毎時の再検出で times_seen が進むだけ。
-- action: blocked (結ばなかった) / shadow (conflict だが結んだ) / relation_candidate (lineage)
-- sampled_at: 週次の Opus 裁定に回した印 (scripts/sample_focus_vetoes.py)
CREATE TABLE IF NOT EXISTS event_merge_vetoes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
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
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id      TEXT    NOT NULL,
    changed_at   TEXT    NOT NULL,
    cause        TEXT    NOT NULL,
    decision_id  INTEGER,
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
    created_at    TEXT NOT NULL,
    -- s23 (2026-10-08): 本文から付ける 5 欄。既存 DB への追加は _apply_migrations で行う。
    -- 欠測は NULL (false に既定しない)。真偽値は INTEGER (0/1/NULL)
    recent_action             INTEGER,
    victim_size               TEXT,
    recoverability            TEXT,
    credential_compromise     INTEGER,
    distribution_compromise   INTEGER
);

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
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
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
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    model       TEXT NOT NULL,
    hints       TEXT NOT NULL,
    draft_json  TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_pair_shadow_observed ON event_pair_shadow(observed_at);

CREATE TABLE IF NOT EXISTS event_item_versions (
    item_id         TEXT    NOT NULL,
    version         INTEGER NOT NULL,
    generated_at    TEXT    NOT NULL,
    model           TEXT    NOT NULL,
    prompt_version  TEXT    NOT NULL,
    headline        TEXT    NOT NULL,
    body_json       TEXT    NOT NULL,   -- structured 出力 (散文は表示層で組む、§9)
    new_facts_json  TEXT    NOT NULL,   -- 決定論の版差分 (§6、プロセ差分は監査用に留める)
    verified_at     TEXT,               -- 識別子照合の実施時刻 (本文 purge 済で不能なら NULL)
    dropped_lines   INTEGER NOT NULL DEFAULT 0,
    prompt_text     TEXT,
    invalidated_at  TEXT,
    source_ids      TEXT,
    repaired_ids    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (item_id, version)
);

-- アイテムの構成記事 (群化のメンバー)。BOOL は使わない (dual-backend 規律) ため
-- contributed_new_facts は 0/1 の INTEGER。
CREATE TABLE IF NOT EXISTS event_item_members (
    item_id                 TEXT    NOT NULL,
    article_id              TEXT    NOT NULL,
    joined_at               TEXT    NOT NULL,
    contributed_new_facts   INTEGER NOT NULL DEFAULT 0,
    join_signal             TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (item_id, article_id)
);
CREATE INDEX IF NOT EXISTS idx_event_item_members_article
    ON event_item_members(article_id);

-- 意味 dedup (cluster tier 中心) の破棄記録 (§8b — v1 は記録の蓄積のみ、裏取り算入は
-- しない)。書込は orchestrator の既存 not dry_run ブロックが担う (filters.py は
-- record を返すのみ、レビュー A H3)。retention 90 日 (dedup と連動)。
CREATE TABLE IF NOT EXISTS dedup_semantic_skips (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    skipped_url   TEXT    NOT NULL,
    skipped_title TEXT    NOT NULL,
    skipped_host  TEXT    NOT NULL,
    feed_title    TEXT    NOT NULL,
    feed_url      TEXT    NOT NULL,
    tier          TEXT    NOT NULL,   -- 'hard' | 'cluster' | 'intra_batch'
    matched_kind  TEXT    NOT NULL,   -- 'url_hash' | 'article_id'
    matched_key   TEXT    NOT NULL,
    ts            TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dedup_semantic_skips_ts ON dedup_semantic_skips(ts);

-- 生成物の入力 (P0-18、2026-10-31): 物語系の生成物 (事象ニュース・Spotlight・状況総括・
-- PIR 日次要点) の LLM に渡した prompt 本文を残す。**本文を含む**ためローカル (Tier2) 専用、
-- 公開面の書き出しは prompt_text を禁止キーで止める (§9)。**年齢による削除はしない**
-- (purge 関数・保持日数の定数を置かない — 利用者判断)。記録は GENERATION_INPUT_RECORD=0 で止まる。
CREATE TABLE IF NOT EXISTS generation_inputs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at   TEXT NOT NULL,
    step          TEXT NOT NULL,
    model         TEXT NOT NULL,
    product_kind  TEXT NOT NULL,
    product_id    TEXT NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    prompt_chars  INTEGER NOT NULL,
    prompt_text   TEXT NOT NULL,
    -- prompt の元の構造化入力 (id・欄の JSON、上限あり、NULL 可)。本文を含むため公開しない
    input_json    TEXT
);
CREATE INDEX IF NOT EXISTS idx_generation_inputs_product
    ON generation_inputs(product_kind, product_id);
CREATE INDEX IF NOT EXISTS idx_generation_inputs_recorded
    ON generation_inputs(recorded_at);
-- 実行時の構成変更 (2026-11-20、11-19 監査 P1-5)。起動のたびにコードの指紋と秘密を
-- 含まない旗の値を集め、前回と違うときだけ 1 行 (src/ops/runtime_changes.py)
CREATE TABLE IF NOT EXISTS runtime_change_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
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
"""

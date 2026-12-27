# データ層の詳細設計 (DA-01〜DA-24、M10 表の部、M9 の共有ヘルパ)

> [全体の整合の立て直し](../README.md) の詳細設計 — データ。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約
- 対象は 24 項目 (5 巡目 で DA-22〜24 を足した)。基準は `main` = e04164b4。行番号は目安である。本番 DB は 2026-12-27 に読み取りで確認した。
- この文書が全体を定める仕組みは 2 つ。M10 の表の部 (`config/data_registry.yaml` と purge) と、M9 のうち事象の根と記事の母集団のヘルパ。
- 表は 100 個。内訳は通常の表 81 個と退避の表 19 個 (DA-24 の退避表を含む)。
- すぐ直す不具合は DA-24 (手で分けた巨大事象が 2 日後に再び結ばれた。HIGH。分け直しは 12-27 に適用済みで、再発の防止と確認が残る)、DA-01、DA-08、DA-19 (HIGH)。次が DA-11 (出典番号がずれる) と DA-12。
- 本番 DB への書き込みが要るのは DA-05/08/09/11/12/16/17/18/24。どれも退避を先に取り、利用者の承認の後に行う。
- 各節の「利用者の判断」は、[04_decisions.md](../04_decisions.md) §1 で推奨どおりに決定済み。DB への書き込みと削除の実行の承認は、そのつど別に取る。
- 2 巡目の調査の訂正: DA-07、DA-09、DA-10、DA-11、DA-14 の 5 件。各節の「現状」に書いた。
- 起動時 DDL (`src/storage/db_backend.py::ensure_pg_schema`) は `PG_SCHEMA_SQL` 全体を 1 トランザクションで流す。列の削除などの一度きりの変更はここに入れない。
- `ALTER TABLE` は列が既にあっても ACCESS EXCLUSIVE ロックを取る。デプロイ前に長いトランザクションが無いことを確認する (M4 の preflight)。
- テストは実行していない。コード、DB、コンテナは変更していない。

## M10 保存物の台帳 (表の部) の仕様

### 目的
表ごとに「誰が書き、誰が読み、いつまで残すか」を 1 か所で持つ。書き手を止めたのに監視・読み手・表が残る事故と、保持期間の書き忘れを、テストで止める。モデル成果物の部は models の台帳が定める。

### 構成
| もの | 場所 | 役割 |
|---|---|---|
| 台帳 | `config/data_registry.yaml` (新規) | 表 1 個につき 1 項目 |
| 読み込み | `src/storage/data_registry.py` (新規) | yaml を型にする |
| purge | `src/storage/registry_purge.py` (新規) | 台帳の保持日数で削除する |
| 呼び出し | `src/ui/services/maintenance.py::run_daily_maintenance` | 日次で 1 回 |
| 点検 | `src/ops/data_integrity.py` (新規) | M3 の finding を返す |

### yaml の形
```yaml
tables:
  <表名>:
    purpose: prod | eval | shadow
    disposition: keep | stop_writing | drop_after_export | add_reader
    retention:
      current_days: int | null     # 今の実装の値 (移行後に消してよい記録欄)
      days: int | null             # 適用する値。null = 期限なし
      column: str | null           # 期限を測る列 (ISO 文字列か timestamptz)
      purge: registry | custom | cascade | none
    linked_flag: str | null        # この表の書き込みを左右する旗。runtime_flags.yaml に在る名前
    writers: ["path.py::Class.func", ...]
    readers: ["path.py::func", ...]   # 代表を 3 個まで。監視だけの読み取りは monitors に分ける
    reader_scope: src | scripts | monitor | none   # 全読み手を見た結果
    monitors: ["path.py::symbol"]     # 任意
    note: str                         # 任意
backups:
  <表名>: {expires: YYYY-MM-DD}
```
`purge` の意味: `registry` は共通ループが消す。`custom` は専用の関数が消す (下の表)。`cascade` は外部キーで消える。`none` は消さない。

| custom の表 | 専用の関数 |
|---|---|
| articles | `purge_article_bodies_older_than` (本文だけ NULL。`BODY_PURGE_DAYS`) |
| dedup_seen_urls | `purge_old_dedup_entries` |
| run_logs | `purge_old_logs(days=run_logs_retention_days())` |
| event_item_versions | `_prune_event_versions` (件数の上限) |
| detect_bundles / detect_candidate_records / situation_detection_log | `maintenance._purge_detection_log` |
| triage_decision_cache / geo_rescue_decision_cache | 書き込み時の TTL 削除 (`pipeline/triage_reuse.py`、`pipeline/geo_rescue_reuse.py`) |

### 型とインターフェース
```python
# src/storage/data_registry.py
@dataclass(frozen=True)
class Retention:
    days: int | None
    column: str | None
    purge: Literal["registry", "custom", "cascade", "none"]

@dataclass(frozen=True)
class TableEntry:
    name: str
    purpose: Literal["prod", "eval", "shadow"]
    disposition: Literal["keep", "stop_writing", "drop_after_export", "add_reader"]
    retention: Retention
    linked_flag: str | None
    writers: tuple[str, ...]
    readers: tuple[str, ...]
    reader_scope: Literal["src", "scripts", "monitor", "none"]

def load_data_registry(path: Path = DEFAULT_PATH) -> tuple[dict[str, TableEntry], dict[str, date]]: ...

# src/storage/registry_purge.py
PURGE_BATCH = 5000
PURGE_MAX_BATCHES = 200
PURGE_STATEMENT_TIMEOUT = "30s"
PURGE_LOCK_TIMEOUT = "3s"

def purge_by_registry(
    entries: Mapping[str, TableEntry], *, now: datetime, db_path: Path = DEFAULT_DB_PATH
) -> dict[str, int]: ...
```

### purge ループの規則
1. 対象は `retention.purge == "registry"` かつ `days` が非 null の項目。
2. 表名と列名は `^[a-z_][a-z0-9_]*$` で検査する。外れたら `ValueError`。
3. 1 回の削除は 1 トランザクション。PG では先に `SET LOCAL statement_timeout='30s'; SET LOCAL lock_timeout='3s';` を流す。
4. PG の SQL は `DELETE FROM {t} WHERE ctid IN (SELECT ctid FROM {t} WHERE {col} < ? LIMIT 5000)`。SQLite は `ctid` を `rowid` にする。分岐は `db_backend.is_pg_enabled()`。
5. 削除が 5000 未満になるか 200 回で終える。200 回に達した表は finding `data.purge_backlog` にする。
6. 切り捨て日は `(now - timedelta(days=days)).isoformat()`。`event_edge_records.derived_at` は日付文字列なので `.date().isoformat()` を使う (列名で分岐せず、今の `repo_event_edge_records._cutoff_date` と同じ値になることをテストで固定する)。
7. 1 つの表の失敗は記録して次へ進む。失敗した表は finding `data.purge_failed`。

### 新しい表に保持の指定が無いとき
- `tests/unit/test_data_registry.py::test_every_ddl_table_is_registered` が落ちる。
- 同ファイル `::test_every_entry_has_complete_retention` は、`purge: registry` なのに `days` か `column` が無い項目、`purge` キーが無い項目を落とす。
- `purge: none` は明示が要る。省略はできない。

### 監視指標 (fill-rate) と書き手の規則
規則: `fill_rate_audit.METRICS` の条件に出る表は、台帳で `disposition: keep` か `add_reader` で、`writers` に `src/` の関数が 1 つ以上あること。
削除する指標は 6 個: `triage_shadow`、`geo_rescue_shadow`、`geo_rescue_shadow_input`、`geo_rescue_learned_shadow`、`rss_carryover`、`pair_judge_v2_shadow`。あわせて `_RETIRED_SHADOW_METRIC_KEYS` とその 2 か所の条件 (`fill_rate_audit.py:1076-1091` 付近) を消す。

### 移行の順 (小さなコミット)
1. `feat(data): add data_registry.yaml and loader with completeness tests` — 下の全文を置く。
2. `chore(metrics): drop fill metrics for stopped writers` (DA-04/05)。
3. `feat(maintenance): purge tables from the data registry` — `run_daily_maintenance` の次の呼び出しを `purge_by_registry` に置き換える: `purge_old_access_audit`、`purge_old_ops_notices`、`purge_semantic_skips`、`purge_triage_rejections`、`purge_triage_shadow`、`purge_routing_v2_shadow`、`purge_severity_c_shadow`、`purge_geo_rescue_shadow`、`purge_pair_judge_v2`、`purge_shadow_events`、`purge_event_edge_records`、`purge_translate_attempts`、`purge_grok_fetch_attempts`、`purge_old_llm_usage`。`pair_judge` の purge は `event_pair_probe` も消していた。台帳の `event_pair_probe` が引き継ぐ。`eventnews_focus_job.py:268` の `purge_focus_log` は台帳に移して呼び出しを消す。置き換えた repo の purge 関数は、grep で呼び出しが無いことを確かめて消す。
4. 同じコミットで `src/ui/app.py:462-467` の `repo.purge_old_logs()` と `repo.purge_old_job_run_log()` を消す (前者は既定 180 日で、日次の 30 日と食い違う)。
5. `feat(ops): data integrity findings` — 下の点検 (M3 の後)。

### テスト (`tests/unit/test_data_registry.py`)
- `test_every_ddl_table_is_registered`: `pg_schema.py`、`repo_base.py`、`config_store.py` の `CREATE TABLE` の名前がすべて `tables` にある。
- `test_every_registered_symbol_exists`: `writers` / `readers` / `monitors` を `ast` で解決する。import はしない。
- `test_keep_entries_have_writer_and_reader`: `purpose: prod` かつ `disposition: keep` は writers と readers が非空。`geo_*` (書き手は scripts) と `tuning_labels` は許可リストにする。
- `test_linked_flags_are_registered_flags`: `linked_flag` は `config/runtime_flags.yaml` にある。
- `test_fill_metric_tables_have_live_writers`: 上の規則。
- `tests/unit/test_registry_purge.py::test_purge_deletes_only_older_rows_in_batches`、`::test_purge_rejects_bad_identifier`、`::test_purge_continues_after_table_error`。

### 点検の finding (`src/ops/data_integrity.py`)
`def check_data_integrity(repo, now) -> list[Finding] | None` (M3 の `Monitor.check` の形。確かめられなければ None)。`Finding` の型は M3 が定める。key は jobs の予約表に載せた。`MONITORS` に `data_integrity` として登録する (M3 の形)。`health_findings` 表を足すコミット (M3) で台帳に `health_findings` (prod・keep・保持は M3 の「解消から 90 日」・purge custom) を登録する。すべて SELECT だけで、`SET statement_timeout='20s'` の中で流す。`detail` は件数と id の先頭 5 個 (カンマ区切りの 1 つの文字列) だけにする。

| key | severity | 条件 |
|---|---|---|
| data.unregistered_table | warn | `pg_stat_user_tables` にあって `tables` にも `backups` にも無い |
| data.backup_table_expired | info | `backups` の `expires` が今日より前で表が在る |
| data.purge_backlog / data.purge_failed | warn | purge ループの結果 |
| data.event_item_without_members | warn | `merged_into IS NULL` でメンバー 0 (DA-17) |
| data.merge_not_applied | warn | 直近 30 日の `event_merge_decisions` で `undone_at` が空なのに、`target_id` と `absorbed_id` の根が違う (DA-18、DA-24) |
| data.event_importance_empty | warn | `merged_into IS NULL` で `importance` が空 (DA-08) |
| data.orphan_rows | warn | members→items/articles、entities→articles、evidence→situations の孤児が 1 件以上 |
| data.shadow_queue_stale | info | `purpose: shadow` の表で 7 日の行があるのに成功が 0 (今は対象なし。新しい shadow を足すときに条件を登録する) |

`data.merge_not_applied` は SQL だけでは書かない。直近 30 日の `undone_at` が空の決定を引き、`event_roots.item_roots` で両方の根を引いて比べる (`merged_into` を直接比べると、統合先が後で別の事象へ吸収された決定まで拾う)。

### 戻し方
台帳の purge コミットを revert する。台帳の yaml とテストは残してよい。削除した行は `data/backups` の dump から戻す。

### この仕組みで構造的に解決する項目
DA-02、DA-03、DA-04、DA-05、DA-09、DA-13、DA-16 の再発。

### 初期の中身 (全 100 表)
下の yaml は e04164b4 と 12-27 の本番の状態である。台帳を作る束 2-2 の時点では、先に入った項目の変化を反映する: `health_findings` (M3) の登録、`source_fetch_health` の保持 (JB-09)、`semantic_gate_decisions` の `linked_flag` (FL-08)、本番に増えた `_backup_*` 表 (DA-08/17/18、CT、訂正 3。`SELECT relname FROM pg_stat_user_tables WHERE relname LIKE '%bak%' OR relname LIKE '\_backup%';` で確かめる)。

`writers` と `readers` は e04164b4 の SQL を全件拾い、動的な表名の箇所 (`source_health`、`repo_severity_axes.replace_severity_axes` など) を手で解き、呼び出しの無い関数を外したもの。`writers` は全件、`readers` は代表 3 個まで。`reader_scope` は全読み手の区分で、`none` は読み手が無い表 (`dedup_semantic_skips`、`event_item_focus_log`、`shadow_events`)、`monitor` は監視の件数だけ (`detect_candidate_records`、`pair_judge_v2_shadow`、`rss_carryover`)、`scripts` はオフラインの道具だけ (`axes_backfill_log`、`intent_backfill_log`、`detect_bundles`、`detect_ml_shadow`、`event_pair_shadow`、`situation_detection_log`)。実装時に呼び出しの無い関数も消す: `get_embedding`、`is_url_seen`、`get_article_entities`、`get_victim_orgs_ordered`、`list_event_notes`、`count_merge_decisions_since`、`purge_geo_rescue_learned_shadow`、`record_pair_judge_v2_shadow`、`delete_runs_older_than`、`count_shadow_events`、`revision_latest_created_at`、`get_translate_attempt` (テストも直す)。
```yaml
tables:
  access_audit:
    purpose: prod
    disposition: keep
    retention: {current_days: 180, days: 180, column: at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_dedup.py::DedupMixin.record_access_audit"]
    readers: ["src/storage/repo_dedup.py::DedupMixin.list_access_audit"]
    reader_scope: src
  actor_alias_usage:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_actor_profile.py::ActorProfileMixin.record_alias_usage"]
    readers: ["src/storage/repo_actor_profile.py::ActorProfileMixin.alias_usage_names_by_actor", "src/storage/repo_actor_profile.py::ActorProfileMixin.alias_usage_totals"]
    reader_scope: src
  actor_observed_profile:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_actor_profile.py::ActorProfileMixin.replace_actor_month_profiles"]
    readers: ["src/storage/repo_actor_profile.py::ActorProfileMixin.count_actor_profile_rows", "src/storage/repo_actor_profile.py::ActorProfileMixin.list_actor_month_profiles", "src/storage/repo_actor_profile.py::ActorProfileMixin.actor_profile_summaries"]
    reader_scope: src
  actor_update_proposals:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_knowledge.py::KnowledgeMixin.insert_actor_update_proposal", "src/storage/repo_knowledge.py::KnowledgeMixin.decide_actor_update_proposal"]
    readers: ["src/ui/services/source_health.py::_build_proposals_line", "src/storage/repo_knowledge.py::KnowledgeMixin.find_actor_update_proposal", "src/storage/repo_knowledge.py::KnowledgeMixin.list_actor_update_proposals"]
    reader_scope: src
  app_config_versions:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/config_store.py::save_config"]
    readers: ["src/ui/services/output_drift_watch.py::_collect_events", "src/storage/config_store.py::get_config", "src/storage/config_store.py::save_config"]
    reader_scope: src
    note: "config の版履歴そのもの"
  article_embeddings:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: cascade}
    linked_flag: null
    writers: ["src/storage/repo_dedup.py::DedupMixin.add_article_embedding"]
    readers: ["src/ui/services/eventnews_hourly_job.py::_load_vectors", "src/storage/repo_dedup.py::DedupMixin.find_similar_embedding", "src/storage/repo_dedup.py::DedupMixin.find_similar_embeddings"]
    reader_scope: src
    note: "dedup_seen_urls の削除に連動"
  article_entities:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_articles.py::ArticlesMixin.add_article_entities", "src/storage/repo_knowledge.py::KnowledgeMixin.promote_provisional_actor"]
    readers: ["src/ui/services/situation.py::_face_rows", "src/ui/services/situation.py::_cyber_mention_rows", "src/ui/services/situation.py::_victim_cyber_face"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_sections.py::_actor_skew_lines"]
  article_importance_v2:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: IMPORTANCE_V2_RECORD
    writers: ["src/storage/repo_importance_v2.py::ImportanceV2Mixin.save_importance_v2", "src/storage/repo_severity_axes.py::SeverityAxesMixin.replace_severity_axes"]
    readers: ["src/ui/services/vuln_notability_query.py::_load_rows", "src/ui/services/vuln_notability_query.py::_event_jp_rows", "src/ui/services/kev_rederive_job.py::_old_values"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  article_kinds:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.set_article_kind"]
    readers: ["src/ui/services/jp_ci_board.py::_load_ci_signals", "src/ui/services/vuln_notability_query.py::_load_rows", "src/ui/services/semantic_gates_job.py::_SCOPE_SQL"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  article_notes:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_synthesis.py::SynthesisMixin.upsert_article_note"]
    readers: ["src/storage/repo_synthesis.py::SynthesisMixin.get_article_note", "src/storage/repo_synthesis.py::SynthesisMixin.list_article_notes"]
    reader_scope: src
  article_severity_axes:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: SEVERITY_AXES_HOURLY
    writers: ["src/storage/repo_severity_axes.py::SeverityAxesMixin.set_severity_axes", "src/storage/repo_severity_axes.py::SeverityAxesMixin.replace_severity_axes"]
    readers: ["src/ui/services/jp_ci_board.py::_load_ci_signals", "src/ui/services/severity_axes_job.py::_SQL", "src/storage/repo_severity_axes.py::SeverityAxesMixin.get_severity_axes"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  articles:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: custom}
    linked_flag: BODY_PURGE_DAYS
    writers: ["src/storage/original_title_backfill.py::UPDATE_SQL", "src/storage/repo_dedup.py::DedupMixin.backfill_feed_url_by_title", "src/storage/repo_dedup.py::DedupMixin.purge_article_bodies_older_than", "src/storage/repo_articles.py::ArticlesMixin.add_article", "src/storage/repo_articles.py::ArticlesMixin.update_article_body", "src/storage/repo_articles.py::ArticlesMixin.set_linked_context", "src/storage/repo_articles.py::ArticlesMixin.mark_extraction_state", "src/storage/repo_articles.py::ArticlesMixin.record_refetch_failure", "src/storage/repo_articles.py::ArticlesMixin.reset_refetch_attempts", "src/storage/repo_articles.py::ArticlesMixin.update_article_body_ja", "src/storage/repo_articles.py::ArticlesMixin.clear_article_body_ja", "src/storage/repo_articles.py::ArticlesMixin.update_article_enrichment", "src/storage/repo_articles.py::ArticlesMixin.promote_recovered_thin_body", "src/storage/repo_articles.py::ArticlesMixin.promote_late_body", "src/storage/repo_articles.py::ArticlesMixin.set_article_status", "src/storage/repo_articles.py::ArticlesMixin.set_is_ransomware", "src/storage/repo_articles.py::ArticlesMixin.update_article_editorial_stance", "src/storage/repo_actor_profile.py::ActorProfileMixin.update_subject_actor_fields", "src/storage/event_date_precision_backfill.py::build_backfill_statements", "src/storage/repo_base.py::RunHistoryRepositoryBase._apply_migrations"]
    readers: ["src/assistant/tools.py::_article_stats", "src/ui/api/deep_dives.py::_selections", "src/ui/api/situations.py::situation_detail"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_sections.py::fetch_duplicate_body_rows"]
    note: "行は消さない。本文は BODY_PURGE_DAYS (既定 0)"
  axes_backfill_log:
    purpose: eval
    disposition: drop_after_export
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["scripts/backfill_axes.py::run"]
    readers: ["scripts/backfill_axes.py::_select_targets"]
    reader_scope: scripts
  body_ja_chunks:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_translation.py::TranslationChunksMixin.save_body_ja_chunk"]
    readers: ["src/storage/repo_translation.py::TranslationChunksMixin.get_body_ja_chunks"]
    reader_scope: src
    note: "翻訳の途中結果。完了時に削除"
  daily_briefs:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_knowledge.py::KnowledgeMixin.record_daily_brief"]
    readers: ["src/digest/brief_alert_digest.py::load_previous_evening_payload", "src/storage/repo_knowledge.py::KnowledgeMixin.list_daily_briefs", "src/storage/repo_knowledge.py::KnowledgeMixin.get_daily_brief"]
    reader_scope: src
  dedup_seen_urls:
    purpose: prod
    disposition: keep
    retention: {current_days: 90, days: 90, column: last_seen_at, purge: custom}
    linked_flag: null
    writers: ["src/storage/repo_dedup.py::DedupMixin.filter_seen_and_touch", "src/storage/repo_dedup.py::DedupMixin.mark_url_seen"]
    readers: ["src/storage/original_title_backfill.py::_SOURCE_TITLE", "src/storage/repo_dedup.py::DedupMixin.get_seen_url"]
    reader_scope: src
  dedup_semantic_skips:
    purpose: prod
    disposition: add_reader
    retention: {current_days: 365, days: 365, column: ts, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.record_semantic_skips"]
    readers: []
    reader_scope: none
  detect_bundles:
    purpose: eval
    disposition: keep
    retention: {current_days: 180, days: 180, column: run_at, purge: custom}
    linked_flag: null
    writers: ["src/assessment/situation_store.py::SituationStore.record_detect_bundles"]
    readers: ["scripts/generation_length_report.py::_TEXT_FIELDS", "scripts/replay_seed_cluster_filter.py::_openings"]
    reader_scope: scripts
  detect_candidate_records:
    purpose: eval
    disposition: keep
    retention: {current_days: 180, days: 180, column: run_at, purge: custom}
    linked_flag: null
    writers: ["src/assessment/situation_store.py::SituationStore.record_detect_candidates"]
    readers: []
    reader_scope: monitor
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  detect_ml_shadow:
    purpose: shadow
    disposition: drop_after_export
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: DETECT_ML_PREFILTER
    writers: ["src/assessment/situation_store.py::SituationStore.record_detect_shadow"]
    readers: ["scripts/s26_ml_gold/db.py::detect_shadow_ids"]
    reader_scope: scripts
    note: "最終書込 11-13"
  editorial_stance_reviews:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_articles.py::ArticlesMixin.upsert_editorial_stance_review"]
    readers: ["src/storage/repo_articles.py::ArticlesMixin.get_editorial_stance_review"]
    reader_scope: src
  event_draft_rejects:
    purpose: eval
    disposition: keep
    retention: {current_days: null, days: 180, column: created_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.record_draft_reject"]
    readers: ["src/storage/repo_eventnews.py::EventNewsMixin.list_draft_rejects"]
    reader_scope: src
  event_edge_records:
    purpose: eval
    disposition: keep
    retention: {current_days: 180, days: 180, column: derived_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_event_edge_records.py::EventEdgeRecordsMixin.replace_event_edge_records"]
    readers: ["src/storage/repo_event_edge_records.py::EventEdgeRecordsMixin.edge_record_stats"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  event_item_focus:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_event_focus.py::EventFocusMixin.upsert_item_focus"]
    readers: ["src/storage/repo_event_focus.py::EventFocusMixin.list_focus_candidates", "src/storage/repo_event_focus.py::EventFocusMixin.get_item_focuses", "src/storage/repo_event_focus.py::EventFocusMixin.count_focus_audit"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_focus_section.py::collect_focus_audit_stats"]
  event_item_focus_log:
    purpose: prod
    disposition: stop_writing
    retention: {current_days: 180, days: 180, column: changed_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_event_focus.py::EventFocusMixin.append_focus_log"]
    readers: []
    reader_scope: none
  event_item_members:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.add_event_member", "src/storage/repo_eventnews.py::EventNewsMixin.move_event_member"]
    readers: ["src/ui/services/vuln_notability_query.py::_event_roots", "src/ui/services/vuln_notability_query.py::_event_jp_rows", "src/digest/high_threat_digest.py::collect_event_info"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  event_item_notes:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.upsert_event_note"]
    readers: ["src/storage/repo_eventnews.py::EventNewsMixin.get_event_note"]
    reader_scope: src
  event_item_versions:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: custom}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.record_event_version"]
    readers: ["src/ui/services/vuln_notability_query.py::_headlines", "src/ui/services/source_health.py::_build_external_tier_line", "src/digest/high_threat_digest.py::_current_headlines"]
    reader_scope: src
    note: "VERSION_CAP=20"
  event_items:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.create_event_item", "src/storage/repo_eventnews.py::EventNewsMixin.update_event_item"]
    readers: ["src/ui/services/vuln_notability_query.py::_event_roots", "src/ui/services/vuln_notability_query.py::_headlines", "src/ui/services/vuln_notability_query.py::_event_jp_rows"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  event_merge_decisions:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_merge_decisions.py::MergeDecisionsMixin.record_merge_decisions", "src/storage/repo_merge_decisions.py::MergeDecisionsMixin.mark_merge_decisions_undone"]
    readers: ["src/ui/services/recent_merge_sample.py::_SQL", "src/storage/repo_event_focus.py::EventFocusMixin.latest_merge_decision_id", "src/storage/repo_merge_decisions.py::MergeDecisionsMixin.list_merge_decisions"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_merge_section.py::collect_merge_audit_stats"]
  event_merge_vetoes:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_merge_decisions.py::MergeDecisionsMixin.record_merge_vetoes", "src/storage/repo_merge_decisions.py::MergeDecisionsMixin.mark_merge_vetoes_sampled"]
    readers: ["src/storage/repo_merge_decisions.py::MergeDecisionsMixin.list_merge_vetoes"]
    reader_scope: src
  event_pair_probe:
    purpose: prod
    disposition: keep
    retention: {current_days: 180, days: 180, column: created_at, purge: registry}
    linked_flag: PAIR_MODEL_CHECK
    writers: ["src/storage/repo_pair_judge_v2.py::PairJudgeV2Mixin.put_pair_probes", "src/storage/repo_pair_judge_v2.py::PairJudgeV2Mixin.fill_failed_pair_probes"]
    readers: ["src/storage/repo_pair_judge_v2.py::PairJudgeV2Mixin.get_pair_probes"]
    reader_scope: src
  event_pair_shadow:
    purpose: eval
    disposition: keep
    retention: {current_days: null, days: 180, column: observed_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_eventnews.py::EventNewsMixin.record_pair_shadow"]
    readers: ["scripts/show_pair_shadow.py::main", "scripts/pair_shift_report.py::_ROWS_SQL", "scripts/pair_same_input_control.py::fetch_shadow_features"]
    reader_scope: scripts
  f1_selections:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: cascade}
    linked_flag: null
    writers: ["src/storage/repo_knowledge.py::KnowledgeMixin.record_f1_selections"]
    readers: ["src/ui/api/deep_dives.py::_selections", "src/storage/repo_knowledge.py::KnowledgeMixin.find_recent_f1_dedup_keys"]
    reader_scope: src
    note: "runs の削除に連動"
  forecast_indicators:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_synthesis.py::SynthesisMixin.upsert_forecast_indicator", "src/storage/repo_synthesis.py::SynthesisMixin.mark_forecast_indicator_verified"]
    readers: ["src/assessment/context.py::build_forecast_indicators", "src/storage/repo_synthesis.py::SynthesisMixin.upsert_forecast_indicator", "src/storage/repo_synthesis.py::SynthesisMixin.list_forecast_indicators"]
    reader_scope: src
  generation_inputs:
    purpose: eval
    disposition: keep
    retention: {current_days: null, days: 180, column: recorded_at, purge: registry}
    linked_flag: GENERATION_INPUT_RECORD
    writers: ["src/storage/repo_generation_inputs.py::GenerationInputsMixin.record_generation_input"]
    readers: ["src/storage/repo_generation_inputs.py::GenerationInputsMixin.generation_inputs_counts"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  geo_admin1:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["scripts/ingest_geonames_admin1.py::main"]
    readers: ["src/cti/geocoder.py::Geocoder.admin1"]
    reader_scope: src
    note: "静的な参照データ"
  geo_cities:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["scripts/ingest_geonames_cities.py::main"]
    readers: ["src/cti/geocoder.py::Geocoder.city"]
    reader_scope: src
    note: "静的な参照データ"
  geo_orgs:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["scripts/ingest_wikidata_orgs.py::main"]
    readers: ["src/cti/geocoder.py::Geocoder.org"]
    reader_scope: src
    note: "静的な参照データ"
  geo_rescue_decision_cache:
    purpose: prod
    disposition: keep
    retention: {current_days: 2, days: 2, column: decided_at, purge: custom}
    linked_flag: null
    writers: ["src/pipeline/geo_rescue_reuse.py::GeoRescueDecisionCache.put"]
    readers: ["src/pipeline/geo_rescue_reuse.py::GeoRescueDecisionCache.get"]
    reader_scope: src
  geo_rescue_learned_shadow:
    purpose: shadow
    disposition: drop_after_export
    retention: {current_days: 180, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_geo_rescue_learned.py::GeoRescueLearnedMixin.record_geo_rescue_learned"]
    readers: ["src/storage/repo_geo_rescue_learned.py::GeoRescueLearnedMixin.list_geo_rescue_learned_shadow"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  geo_rescue_shadow:
    purpose: shadow
    disposition: drop_after_export
    retention: {current_days: 180, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_geo_rescue_shadow.py::GeoRescueShadowMixin.record_geo_rescue_shadow", "src/storage/repo_geo_rescue_shadow.py::GeoRescueShadowMixin.update_geo_rescue_judgement", "src/storage/repo_geo_rescue_shadow.py::GeoRescueShadowMixin.expire_geo_rescue_shadow"]
    readers: ["src/storage/repo_geo_rescue_shadow.py::GeoRescueShadowMixin.list_geo_rescue_shadow", "src/storage/repo_geo_rescue_shadow.py::GeoRescueShadowMixin.list_pending_geo_rescue_shadow"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  grok_fetch_attempts:
    purpose: prod
    disposition: keep
    retention: {current_days: 30, days: 30, column: last_failed_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_grok_attempts.py::GrokAttemptsMixin.record_grok_failure", "src/storage/repo_grok_attempts.py::GrokAttemptsMixin._set_grok_mark"]
    readers: ["src/storage/repo_grok_attempts.py::GrokAttemptsMixin.get_grok_attempt"]
    reader_scope: src
  intent_backfill_log:
    purpose: eval
    disposition: drop_after_export
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["scripts/backfill_intent.py::run"]
    readers: ["scripts/backfill_intent.py::_select_targets"]
    reader_scope: scripts
  job_last_run:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_runs.py::RunsMixin.record_job_run", "src/storage/repo_runs.py::RunsMixin.mark_job_running", "src/storage/repo_runs.py::RunsMixin.fail_dangling_job_runs"]
    readers: ["src/scheduler/job_recovery.py::_job_history", "src/storage/repo_runs.py::RunsMixin.runs_for_job", "src/storage/repo_runs.py::RunsMixin.get_job_last_runs"]
    reader_scope: src
  job_run_log:
    purpose: prod
    disposition: keep
    retention: {current_days: 180, days: 180, column: ran_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_runs.py::RunsMixin.record_job_run"]
    readers: ["src/ui/services/collection_gap_watch.py::build_collection_gap_line", "src/ui/services/source_health.py::_build_chain_gap_line", "src/storage/repo_runs.py::RunsMixin.runs_for_job"]
    reader_scope: src
  kev_observations:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/cti/kev_observation_store.py::record_observations"]
    readers: ["src/cti/kev_observation_store.py::fetch_lags"]
    reader_scope: src
  kev_rederive_shadow:
    purpose: eval
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/cti/kev_rederive_store.py::record"]
    readers: ["src/cti/kev_rederive_store.py::processed_sigs", "src/cti/kev_rederive_store.py::fetch_recent"]
    reader_scope: src
  llm_usage:
    purpose: prod
    disposition: keep
    retention: {current_days: 365, days: 365, column: ts, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_llm_usage.py::LlmUsageMixin.record_llm_usage", "src/storage/repo_llm_usage.py::LlmUsageMixin.record_local_llm_usage_batch"]
    readers: ["src/ui/services/token_cap_watch.py::build_token_cap_line", "src/storage/repo_llm_usage.py::LlmUsageMixin.list_local_llm_usage", "src/storage/repo_llm_usage.py::LlmUsageMixin.llm_usage_summary"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  ops_notices:
    purpose: prod
    disposition: keep
    retention: {current_days: 180, days: 180, column: created_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_ops_notices.py::OpsNoticesMixin.record_ops_notice"]
    readers: ["src/storage/repo_ops_notices.py::OpsNoticesMixin.list_ops_notices"]
    reader_scope: src
  ops_notify_log:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_runs.py::RunsMixin.record_ops_notification"]
    readers: ["src/storage/repo_runs.py::RunsMixin.get_last_ops_notification"]
    reader_scope: src
  org_alias_dict:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: EVENTNEWS_ORG_ALIAS_SOURCE
    writers: ["src/storage/repo_org_identity.py::OrgIdentityMixin.replace_org_alias_dict"]
    readers: ["src/storage/repo_org_identity.py::OrgIdentityMixin.load_org_alias_dict", "src/storage/repo_org_identity.py::OrgIdentityMixin.org_alias_dict_stats"]
    reader_scope: src
    note: "現在 0 行"
  org_identity_pairs:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: EVENTNEWS_ORG_IDENTITY
    writers: ["src/storage/repo_org_identity.py::OrgIdentityMixin.put_org_identity_logits"]
    readers: ["src/storage/repo_org_identity.py::OrgIdentityMixin.get_org_identity_logits", "src/storage/repo_org_identity.py::OrgIdentityMixin.list_org_identity_same_pairs"]
    reader_scope: src
  pair_judge_v2_shadow:
    purpose: shadow
    disposition: drop_after_export
    retention: {current_days: 180, days: null, column: null, purge: none}
    linked_flag: null
    writers: []
    readers: []
    reader_scope: monitor
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  pir_llm_judgments:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_pir.py::PirJudgmentsMixin.upsert_pir_llm_judgment"]
    readers: ["src/storage/repo_pir.py::PirJudgmentsMixin.fetch_pir_llm_state", "src/storage/repo_pir.py::PirJudgmentsMixin.pir_judgment_rates_since", "src/storage/repo_pir.py::PirJudgmentsMixin.fetch_pir_llm_confirmed"]
    reader_scope: src
  pir_spotlight:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_synthesis.py::SynthesisMixin.upsert_pir_spotlight", "src/storage/repo_synthesis.py::SynthesisMixin.mark_spotlight_posted"]
    readers: ["src/storage/repo_synthesis.py::SynthesisMixin.upsert_pir_spotlight", "src/storage/repo_synthesis.py::SynthesisMixin.get_latest_spotlight", "src/storage/repo_synthesis.py::SynthesisMixin.get_previous_spotlight"]
    reader_scope: src
  routing_v2_shadow:
    purpose: shadow
    disposition: keep
    retention: {current_days: 180, days: 180, column: created_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_routing_v2_shadow.py::RoutingV2ShadowMixin.record_routing_v2_shadow"]
    readers: ["src/storage/repo_routing_v2_shadow.py::RoutingV2ShadowMixin.summarize_routing_v2_shadow", "src/storage/repo_routing_v2_shadow.py::RoutingV2ShadowMixin.list_routing_v2_shadow_changed"]
    reader_scope: src
  rss_carryover:
    purpose: shadow
    disposition: drop_after_export
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: []
    readers: []
    reader_scope: monitor
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
    note: "writer は f472827a で削除済"
  run_logs:
    purpose: prod
    disposition: keep
    retention: {current_days: 30, days: 30, column: ts, purge: custom}
    linked_flag: RUN_LOGS_RETENTION_DAYS
    writers: ["src/storage/repo_runs.py::RunsMixin.append_log_line"]
    readers: ["src/storage/repo_runs.py::RunsMixin.get_log_lines", "src/storage/repo_knowledge.py::KnowledgeMixin.db_stats"]
    reader_scope: src
  runs:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_runs.py::RunsMixin.start_run", "src/storage/repo_runs.py::RunsMixin.finish_run", "src/storage/repo_runs.py::RunsMixin.fail_dangling_runs", "src/storage/repo_runs.py::RunsMixin.append_log_line"]
    readers: ["src/ui/services/zero_output_watch.py::build_zero_output_line", "src/scheduler/job_recovery.py::_job_history", "src/scheduler/job_recovery.py::_timeout_failed_since_success"]
    reader_scope: src
  runtime_change_events:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/ops/runtime_changes.py::record_runtime_change"]
    readers: ["src/ui/services/output_drift_watch.py::_collect_events", "src/ops/runtime_changes.py::_last_row", "src/ops/runtime_changes.py::build_runtime_change_line"]
    reader_scope: src
  semantic_gate_decisions:
    purpose: prod
    disposition: keep
    retention: {current_days: 180, days: 180, column: decided_at, purge: registry}
    linked_flag: ARTICLE_SCOPE_GATE   # flags FL-08 8-1 が旗を消すコミットで null にする (writers/readers の semantic_gates_job 分も同じコミットで直す)
    writers: ["src/semantic_gates/store.py::DecisionStore.put"]
    readers: ["src/semantic_gates/store.py::DecisionStore.get", "src/semantic_gates/store.py::DecisionStore.latest"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  severity_c_shadow:
    purpose: shadow
    disposition: drop_after_export
    retention: {current_days: 180, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_severity_c_shadow.py::SeverityCShadowMixin.record_severity_c_shadow"]
    readers: ["src/storage/repo_severity_c_shadow.py::SeverityCShadowMixin.record_severity_c_shadow", "src/storage/repo_severity_c_shadow.py::SeverityCShadowMixin.list_severity_c_shadow"]
    reader_scope: src
  shadow_events:
    purpose: shadow
    disposition: keep
    retention: {current_days: 180, days: 180, column: ts, purge: registry}
    linked_flag: SHADOW_EVENT_SINK
    writers: ["src/storage/repo_shadow_events.py::ShadowEventsMixin.record_shadow_events"]
    readers: []
    reader_scope: none
  situation_detection_log:
    purpose: eval
    disposition: keep
    retention: {current_days: 365, days: 365, column: run_at, purge: custom}
    linked_flag: null
    writers: ["src/assessment/situation_store.py::SituationStore.log_detection"]
    readers: ["scripts/purge_replay_revisions.py::_COUNTS", "scripts/purge_replay_revisions.py::apply"]
    reader_scope: scripts
  situation_evidence:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/assessment/situation_store_marks.py::SituationMarksMixin.mark_weak", "src/assessment/situation_store.py::SituationStore.merge_situation", "src/assessment/situation_store.py::SituationStore.record_assignment", "src/assessment/situation_store.py::SituationStore.record_assessment", "src/assessment/situation_store.py::SituationStore.mark_read", "src/storage/repo_base.py::RunHistoryRepositoryBase._apply_migrations"]
    readers: ["src/ui/api/situations.py::situation_detail", "src/ui/services/standing_posture.py::_window_counts", "src/ui/services/ledger_unread_watch.py::_SQL"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  situation_forecasts:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/assessment/situation_store.py::SituationStore.mark_forecasts_presented", "src/assessment/situation_store.py::SituationStore.open_forecast", "src/assessment/situation_store.py::SituationStore.score_forecast"]
    readers: ["src/ui/services/standing_posture.py::build_standing_posture", "src/assessment/situation_store.py::SituationStore.open_forecast_rows", "src/assessment/situation_store.py::SituationStore.open_indicators_for"]
    reader_scope: src
  situation_relations:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/assessment/situation_store.py::SituationStore.add_relation"]
    readers: ["src/assessment/situation_store.py::SituationStore.relations_for"]
    reader_scope: src
  situation_revisions:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/assessment/situation_store.py::SituationStore.add_revision"]
    readers: ["src/ui/api/situations.py::situation_detail", "src/ui/services/standing_posture.py::build_standing_posture", "src/ui/services/semantic_gates_job.py::_direction_sql"]
    reader_scope: src
  situations:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/assessment/situation_store_marks.py::SituationMarksMixin.set_track", "src/assessment/situation_store.py::SituationStore.merge_situation", "src/assessment/situation_store.py::SituationStore.open_situation", "src/assessment/situation_store.py::SituationStore.touch_situation", "src/assessment/situation_store.py::SituationStore.update_pir_ids", "src/assessment/situation_store.py::SituationStore.update_title", "src/assessment/situation_store.py::SituationStore.set_status", "src/assessment/situation_store.py::SituationStore.reopen_situation"]
    readers: ["src/ui/services/ledger_unread_watch.py::_SQL", "src/assessment/standing_proximity.py::_WINDOW_SQL", "src/assessment/situation_store_marks.py::SituationMarksMixin.situations_for_article"]
    reader_scope: src
  source_fetch_health:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}   # jobs JB-09 が入るコミットで {days: 30, column: updated_at, purge: custom} にする (purge_stale_source_health)
    linked_flag: null
    writers: ["src/storage/repo_dedup.py::DedupMixin.upsert_source_fetch_health"]
    readers: ["src/storage/repo_dedup.py::DedupMixin.list_source_fetch_health"]
    reader_scope: src
  status_synthesis:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_synthesis.py::SynthesisMixin.upsert_status_synthesis", "src/storage/repo_synthesis.py::SynthesisMixin.mark_synthesis_posted"]
    readers: ["src/storage/repo_synthesis.py::SynthesisMixin.upsert_status_synthesis", "src/storage/repo_synthesis.py::SynthesisMixin.get_latest_synthesis", "src/storage/repo_synthesis.py::SynthesisMixin.list_synthesis"]
    reader_scope: src
  summary_embeddings:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: 180, column: created_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_summary_embeddings.py::SummaryEmbeddingMixin.save_summary_embeddings"]
    readers: ["src/storage/repo_summary_embeddings.py::SummaryEmbeddingMixin.load_summary_embeddings"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_merge_section.py::collect_merge_audit_stats"]
  taxonomy_review_proposals:
    purpose: prod
    disposition: keep   # jobs JB-13 が読み書きを消すコミットで drop_after_export にし writers/readers を空にする
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_knowledge.py::KnowledgeMixin.insert_taxonomy_proposal", "src/storage/repo_knowledge.py::KnowledgeMixin.update_taxonomy_proposal_status", "src/storage/repo_knowledge.py::KnowledgeMixin.refresh_proposal_evidence"]
    readers: ["src/storage/repo_knowledge.py::KnowledgeMixin.list_taxonomy_proposals", "src/storage/repo_knowledge.py::KnowledgeMixin.get_taxonomy_proposal", "src/storage/repo_knowledge.py::KnowledgeMixin.find_pending_proposal"]
    reader_scope: src
  translate_attempts:
    purpose: prod
    disposition: keep
    retention: {current_days: 90, days: 90, column: last_failed_at, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_translate_attempts.py::TranslateAttemptsMixin.record_translate_failure"]
    readers: ["src/storage/repo_translate_attempts.py::TranslateAttemptsMixin.list_articles_untranslated_backoff"]
    reader_scope: src
  triage_decision_cache:
    purpose: prod
    disposition: keep
    retention: {current_days: 2, days: 2, column: decided_at, purge: custom}
    linked_flag: null
    writers: ["src/pipeline/triage_reuse.py::TriageDecisionCache.put"]
    readers: ["src/pipeline/triage_reuse.py::TriageDecisionCache.get"]
    reader_scope: src
  triage_rejections:
    purpose: prod
    disposition: keep
    retention: {current_days: 180, days: 180, column: ts, purge: registry}
    linked_flag: null
    writers: ["src/storage/repo_triage_rejections.py::TriageRejectionsMixin.record_triage_rejections"]
    readers: ["src/storage/repo_triage_rejections.py::TriageRejectionsMixin.list_triage_rejections", "src/storage/repo_triage_rejections.py::TriageRejectionsMixin.count_triage_rejections_by_feed"]
    reader_scope: src
  triage_shadow:
    purpose: shadow
    disposition: drop_after_export
    retention: {current_days: 180, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_triage_shadow.py::TriageShadowMixin.record_triage_shadow"]
    readers: ["src/storage/repo_triage_shadow.py::TriageShadowMixin.summarize_triage_shadow", "src/storage/repo_triage_shadow.py::TriageShadowMixin.summarize_triage_shadow_v2", "src/storage/repo_triage_shadow.py::TriageShadowMixin.list_triage_shadow_disagreements"]
    reader_scope: src
    monitors: ["src/ui/services/fill_rate_audit.py::METRICS"]
  tuning_evals:
    purpose: eval
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_tuning_labels.py::TuningLabelsMixin.record_tuning_eval"]
    readers: ["src/storage/repo_tuning_labels.py::TuningLabelsMixin.find_tuning_eval", "src/storage/repo_tuning_labels.py::TuningLabelsMixin.list_tuning_evals"]
    reader_scope: src
  tuning_labels:
    purpose: eval
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: []
    readers: ["src/storage/repo_tuning_labels.py::TuningLabelsMixin.summarize_tuning_labels", "src/storage/repo_tuning_labels.py::TuningLabelsMixin.list_tuning_labels", "src/storage/repo_tuning_labels.py::TuningLabelsMixin.export_tuning_labels"]
    reader_scope: src
    note: "writer なし。正解ラベルとして保持"
  weekly_recaps:
    purpose: prod
    disposition: keep
    retention: {current_days: null, days: null, column: null, purge: none}
    linked_flag: null
    writers: ["src/storage/repo_knowledge.py::KnowledgeMixin.record_weekly_recap"]
    readers: ["src/ui/api/deep_dives.py::_recaps", "src/storage/repo_knowledge.py::KnowledgeMixin.get_weekly_recap_in_window"]
    reader_scope: src
backups:   # 1 件ずつ登録する。expires を過ぎたら finding data.backup_table_expired。DA-08/11/12/17/18 が作る `_backup_*_20261227` も、作るコミットでここに足す (足さないと data.unregistered_table)
  _backup_actor_fp_entities_20261219: {expires: 2027-02-17}
  _backup_decisions_repair_20261225: {expires: 2027-01-26}
  _backup_digest_kind_20261122: {expires: 2027-01-31}
  _backup_entity_norm_20261219: {expires: 2027-02-17}
  _backup_ithome_published_20261120: {expires: 2027-01-31}
  _backup_qilin_agenda_rw_20261219: {expires: 2027-02-17}
  _backup_rl_relative_url_20261128: {expires: 2027-01-31}
  _backup_sector_display_20261119: {expires: 2027-01-31}
  _backup_self_duplicate_20261128: {expires: 2027-01-31}
  _backup_subject_actor_fp_20261219: {expires: 2027-02-17}
  _backup_thin_entities_20261120: {expires: 2027-01-31}
  _backup_thin_reprocess_20261127_233830: {expires: 2027-01-31}
  _backup_unsafe_url_requeue_20261120: {expires: 2027-01-31}
  _backup_victim_org_non_incident_20261220: {expires: 2027-02-18}
  _bak_actor_proposals_1119: {expires: 2027-01-31}
  _bak_leakeddata_1119: {expires: 2027-01-31}
  _bak_leakeddata_ent_1119: {expires: 2027-01-31}
  article_importance_v2_bak_d1: {expires: 2027-02-25}
  article_severity_axes_bak_d1: {expires: 2027-02-25}
```

## M9 (データ層の担当分): 事象の根と記事の母集団のヘルパ

### 目的
「統合先の事象」と「どの記事を数えるか」を各画面が自分で書かないようにする。どの画面どうしを一致させるかは analysis の台帳が定める。

### 事象の根 — `src/storage/event_roots.py` (新規)
`repo_merge_decisions.py` の `_merged_into_map` と `_follow`、定数 `MAX_ROOT_HOPS` をここへ移す。
```python
MAX_ROOT_HOPS = 8

def item_roots(conn: Any, item_ids: Sequence[str]) -> dict[str, str]:
    """item_id → merged_into を最後までたどった根。入力の全 id が鍵になる。"""

def article_roots(conn: Any, article_ids: Sequence[str]) -> dict[str, str]:
    """article_id → 事象の根。事象に無い記事は欠ける。複数なら id の小さい方。"""
```
`RunHistoryRepository.event_roots` (`repo_event_edge_records.py:127`) と `event_roots_by_article` (`repo_merge_decisions.py:326`) は接続を開いて上を呼ぶだけにする。`eventnews_merge_undo.py:27` の import 元を差し替える。

### 母集団 — `src/storage/article_population.py` (新規)
```python
Anchor = Literal["event", "ingest"]

@dataclass(frozen=True)
class Population:
    where: str               # 先頭に AND を含まない WHERE 断片
    params: tuple[str, ...]
    time_expr: str           # ORDER BY と列の取り出しに使う式

def population(
    *,
    alias: str = "",                     # "a." のように末尾ドット込み
    since: datetime | None = None,
    until: datetime | None = None,
    anchor: Anchor = "event",
    exclude_duplicates: bool = True,     # duplicate_of IS NULL
    exclude_analysis_only: bool = True,  # analysis_only IS NULL
    one_row_per_article: bool = True,
    status: str = "posted",
) -> Population: ...
```
- `anchor="event"` の `time_expr` は `event_time.event_ts_dt_sql(alias)`。錨の式はここで書き直さない。`"ingest"` は `datetime({alias}created_at)`。
- 比較は `{time_expr} >= datetime(?)` と `< datetime(?)`。
- `one_row_per_article` は `{alias}id IN (SELECT MIN(id) FROM articles WHERE <同じ status・除外条件> GROUP BY article_id)`。内側にも同じ除外を入れる。入れないと、最小 id の行が重複行のとき記事ごと消える。
- `alias` は `^([a-z]+\.)?$`、`status` は `^[a-z_]+$` で検査する。

### 移行する呼び出し (全件)
「束」は同じコミットにするまとまり。数字が変わるので、1 束ごとに前後の値を 14 日分出して読む (`scripts/compare_population.py` を新規。引数は関数名、出力は旧件数・新件数・差の記事 id 先頭 20)。

| 束 | 場所 (関数) | 今の時刻列 | 新しい錨 | 重複の扱い | 変更 |
|---|---|---|---|---|---|
| A | `ui/services/overview.py::_grouped_counts` | created_at | event | 除外、1 記事 1 行 | `population()` に置換 |
| A | `overview.py::_japan_targeted_count` | created_at | event | 同上 | 同上。既存の `analysis_only IS NULL` はヘルパが持つ |
| A | `overview.py::_actionable_count` | a.created_at | event | 同上 | `alias="a."`。distinct のキーを `a.article_id` にする |
| A | `overview.py::_source_confidence` | created_at | event | 同上 | 置換 |
| A | `overview.py::_actor_nation_counts` | created_at | event | 同上 | 置換 |
| A | `overview.py::_adversary_actors_in_window` | a.created_at | event | DISTINCT actor なので `one_row_per_article=False` | 置換 |
| B | `assistant/tools.py::_article_stats` | created_at | event | 除外、1 記事 1 行 | 置換 |
| B | `digest/trend_aggregator.py::_fetch_articles` | created_at | event | 同上 | 置換。`SELECT` に `{time_expr} AS created_at` は付けず、表示の列は今のまま |
| B | `assessment/aggregate_signal.py::_fetch_axis_candidates` | created_at | event | 同上 | 置換。`recap` の除外は残す |
| C | `ui/services/standing_posture.py::_window_counts` | a.created_at | event | `COUNT(DISTINCT e.article_id)` にする | 時刻式だけ `event_ts_dt_sql("a.")` に替える。重複記事は証拠なので除外しない |
| C | `assessment/standing_proximity.py::count_proximity` | a.created_at | event | 既に article_id で畳む | 時刻式だけ替える |
| D | `storage/repo_articles.py::articles_for_entity_keys` | a.created_at | event | `duplicate_of IS NULL` を足す | 条件と `MAX(...) AS ts` を `event_ts_dt_sql("a.")` に |
| D | `storage/repo_actor_profile.py::list_subject_article_rows` | created_at | event | 呼び手が畳む (変えない) | 条件だけ替える。`actor_observed_profile` の月次値が変わる。再計算は次の月次に任せる |
| E | `synthesis/generator.py::_build_high_importance_cross_axis` | created_at | ingest | 重複記事も `analysis_only` も残す、1 記事 1 行 | `population(anchor="ingest", exclude_duplicates=False, exclude_analysis_only=False)`。事象単位の 1 行化は analysis (AN-09) が定める |
| F | `storage/repo_knowledge.py::list_provisional_with_article_context` | ae.created_at | event | 呼び手が畳む | `ae.created_at >= ?` を `event_ts_dt_sql("a.") >= datetime(?)` に |
| F | `ui/services/rubric_field_stats.py::_fetch_entity_counts` | e.created_at | ingest (記事の取込) | 今のまま | `e.created_at` の条件とその引数を消す。記事の `a.created_at` の条件 (`_posted_exists`) だけで絞る |
| F | `rubric_field_stats.py::_fetch_entity_top` | e.created_at | ingest | 今のまま | 同上 |
| F | `storage/repo_synthesis.py::recent_cve_values` | entity の created_at | ingest | 値の集計 | `JOIN articles a` を足し `a.created_at >= ?` にする。件数は `COUNT(DISTINCT e.article_id)` |

変えないもの: `pir/evaluator.py::_load_posted_rows` は「新しく届いた記事」の窓なので ingest が正しい。時系列に使う側は `PirMatch` の錨の欄を使う。Inventory 3 (`data.md`) の「ops/queue」の行も ingest のままとする。

### テスト
- `tests/unit/test_article_population.py::test_backfilled_article_falls_outside_recent_event_window`
- `::test_one_row_per_article_keeps_article_whose_min_id_row_is_duplicate`
- `tests/unit/test_event_roots.py::test_item_roots_follows_three_hops`、`::test_cycle_is_bounded`
- `tests/unit/test_event_time_anchor.py::test_no_entity_created_at_window_in_analysis_modules` (新規): `ui/services`、`storage`、`digest`、`assistant`、`assessment` の SQL 文字列を走査し、`article_entities` の別名の `created_at` を WHERE に使うものを落とす。purge と書き込みは許可リスト。

### コミット
`feat(storage): add event_roots and article_population helpers` → 束 A〜F を 1 束 1 コミット (`fix(metrics): window <surface> by event time`)。戻し方は束ごとの revert。

## DA-01 `axes_evidence` が常に `{}` で、2 画面が空のまま
- 重大度・規模: HIGH・M　依存: なし
- 現状: `synthesis/grounded/render.py:865,895` が `axes_evidence="{}"` を書く。直近 30 日は 0/35。読み手は `ui/api/v1.py::_compute_synthesis` (385 行付近) と `ui/services/synthesis_by_nation.py::structure_synthesis_by_nation`。画面は `SynthesisTab.tsx:204-232` の「軸別の証拠」と `NationDetailPanel.tsx:319-332` の「現況の関連事案」。判定の根拠記事は `tradecraft.grounded_estimate.judgments[].evidence[].article_id` に在る。`SynthesisTab` は判定ごとの根拠を別の節で既に出している。
- 原因: 生成を grounded 経路に替えたとき、読み手を移さずに定数を書いた。
- 変更 (案 a、推奨。2 画面の props と型は変えない):
  1. 新規 `src/ui/services/estimate_events.py`
     ```python
     AXIS_COLUMNS: tuple[tuple[str, str], ...] = (("P","pmesii_p"),("M","pmesii_m"),("E","pmesii_e"),
         ("S","pmesii_s"),("I-infra","pmesii_i_infra"),("I-cyber","pmesii_i_cyber"),("P-env","pmesii_p_env"))
     MAX_EVENTS_PER_AXIS = 8

     def derive_axis_events(
         judgments: Sequence[Mapping[str, Any]], articles: Mapping[str, ArticleRecord]
     ) -> dict[str, list[dict[str, Any]]]:
     ```
     判定を順に、その `evidence` を順に見る。`article_id` が `articles` に無ければ飛ばす。記事の真の軸それぞれに `{"label": article.title, "summary": judgment["claim"], "article_ids": [aid]}` を足す。同じ軸で同じ記事は 1 回。軸ごとに 8 件まで。空の軸は鍵を作らない。本文の抜粋 (`excerpt`) は使わない。
  2. `ui/api/v1.py::_compute_synthesis`: `latest.axes_evidence` の parse を消す。`tradecraft` を parse した後で `axes_evidence = derive_axis_events(judgments, repo.get_articles_by_ids(ids, prefer_delivered=True))` を作り、今の `source_basis` の付与をその後に移す。
  3. `ui/services/synthesis_by_nation.py::structure_synthesis_by_nation`: `axes_raw` を読む 2 行を同じ関数の結果に替える。記事は `repo.get_articles_by_ids` で取る。`_collect_article_ids` の第 2 引数は不要になるので消す。`_place_events` と `_classify_event` は変えない。
  4. フロントは変えない。`SynthesisEvent` と `SynthesisByNationEvent` の形は同じ。
  5. `status_synthesis.axes_evidence` 列と `render.py` の定数は残す (旧い行がある)。
- 案 b (1 行): 2 画面の節、`types.ts` の `SynthesisEvent` / `SynthesisByNationEvent`、`AxisCard`、両 API の `axes_evidence` / `events`、`_place_events` と `_classify_event` を消す。
- データの移行: なし。
- テスト: `tests/unit/test_estimate_events.py::test_events_grouped_by_article_axes`、`::test_empty_when_no_judgments`。`tests/unit/test_synthesis_by_nation.py::test_events_come_from_estimate_when_axes_evidence_is_empty_object`。
- 確認: `curl -s 'http://127.0.0.1:8001/api/v1/intel-graph/synthesis/by-nation?period_type=daily'` で、判定に根拠がある国の `events` が 1 件以上。
- 戻し方: revert。
- 完了の条件: 2 画面に節が出る。アドバンスドの書き出しに同じ内容が出る。M6 の許可一覧に `label, summary, article_ids, source_basis` が入る。
- 利用者の判断: a か b。推奨は a。
- コミット: `fix(synthesis): derive axis events from grounded estimate evidence`

## DA-02 地政学の救済の shadow が積まれるだけで判定されない
- 重大度・規模: MEDIUM・S　依存: JB-14 (毎時の段の撤去)。再 triage の skip は LM-08。
- 現状: `pipeline/orchestrator.py:156-171,697-723` が候補を `geo_rescue_shadow` に `pending` で積む。`judge_pending(per_run=0)` は判定しない。14 日で expired 1786、pending 224、ok 0。
- 原因: 12-19 に判定の予算だけを 0 にした (e2634731)。
- 変更 (配信に使う `geo_rescue_judge.py`、`geo_rescue_v2.py`、`geo_rescue_learned.py`、`geo_rescue_reuse*.py`、`geo_rescue_cues.py` は残す):
  1. `pipeline/orchestrator.py`: `_record_geo_rescue_pending`、`geo_shadow_candidates` の 3 か所、45 行付近の import を消す。
  2. `pipeline/filters.py`: 25 行の import、引数 `geo_shadow_out` (184) と `shadow_out` (415)、288 行の受け渡し、501 行付近の `GeoRescueCandidate` を作る分岐を消す。
  3. ファイルを消す: `pipeline/geo_rescue_shadow.py`、`ui/services/geo_rescue_shadow_job.py` (段の削除の持ち主は jobs JB-14。同じコミット)、`ui/services/geo_rescue_shadow_summary.py`、`storage/repo_geo_rescue_shadow.py`、`storage/repo_geo_rescue_learned.py`。
  4. `storage/run_history.py:58-59` の 2 つの mixin を外す。`ui/app.py:285,318` と `scheduler/job_registry.py:422-440,897` は JB-14 と同じコミット。
  5. `ui/api/pages.py:835-860` の `/geo-rescue-shadow/summary` を消す。`ui/read_only_policy.py:78` のコメントを消す。
  6. `ui/services/maintenance.py` の `purge_geo_rescue_shadow` 呼び出し (M10 で消えていれば不要)。
  7. 指標 3 個は DA-04/05 のコミットで消す。
  8. テストを消す: `tests/unit/test_geo_rescue_shadow.py`。`test_geo_rescue_learned.py:19-20` の `JudgeContext`・shadow 行を使うテストを消し、モデルの読み込みと推論のテストは残す。
  9. 旗の行は flags の台帳 (FL) が扱う。
- データの移行: 表の削除は DA-05 の手順。
- テスト: `tests/unit/test_orchestrator_geo_rescue.py::test_run_does_not_record_shadow_rows` (新規。repo の mock に shadow のメソッドが呼ばれない)。
- 確認: DDL (`pg_schema.py`, `schema_sql.py`) の CREATE も同じコミットで消したうえで、`grep -rn "record_geo_rescue_shadow\|GeoRescueCandidate\|geo_rescue_shadow_job" src/` が 0 件。台帳の `geo_rescue_shadow` と `geo_rescue_learned_shadow` は、表を DROP するまで `writers`・`readers` を空にして残す。
- 戻し方: revert。表が残っていればそのまま動く。
- 完了の条件: 収集 1 回の後に `geo_rescue_shadow` の行が増えない。
- 利用者の判断: なし。
- コミット: `refactor(geo-rescue): remove unjudged shadow producer, route and repos`

## DA-03 severity_c shadow の指標 (修正済み)
- 重大度・規模: LOW・S　依存: なし
- 現状: ea45aca7 で指標と呼び出しを外した (FIXED)。表、repo、route、job の module は残る。残りは DA-05 で消す。

## DA-04 `rss_carryover` の指標が偽の崩落を出す
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: 7028 行、最終 12-25。書き手は f472827a で消えた。指標は `fill_rate_audit.py:473-485` に残り、抑止の一覧に無い。
- 原因: 書き手を消すときに指標を消さなかった。
- 変更:
  1. `ui/services/fill_rate_audit.py`: `FillMetric("rss_carryover", …)` を消す。
  2. `storage/pg_schema.py` と `schema_sql.py` の `CREATE TABLE rss_carryover` と索引を消す。
  3. 台帳の `rss_carryover` は表を消すコミットで消す。
- データの移行: DA-05 の手順。
- テスト: `tests/unit/test_data_registry.py::test_fill_metric_tables_have_live_writers`。
- 確認: `grep -rn rss_carryover src/` が 0 件。
- 戻し方: revert。
- 完了の条件: 次の週次の監査に「RSSの繰り越し回数」の警告が無い。
- 利用者の判断: なし。
- コミット: `chore(metrics): drop fill metrics for stopped writers` (DA-05 と同じ)

## DA-05 止まった書き手の指標・API・表が残る
- 重大度・規模: LOW・M　依存: DA-02、DA-04、FL-11 (旗と登録の側)
- 現状: `triage_shadow` (最終 11-28)、`geo_rescue_learned_shadow` (11-28)、`pair_judge_v2_shadow` (12-12)、`detect_ml_shadow` (11-13)、`severity_c_shadow`。前の 3 つの指標は警告だけ抑止している。
- 原因: 抑止の一覧で対処し、指標と表を残した (8a88ea8a)。
- 変更:
  1. 指標 6 個と `_RETIRED_SHADOW_METRIC_KEYS` を消す (M10 の節)。
  2. triage shadow: `pipeline/triage_shadow_deferred.py`、`tools/triage_shadow.py`、`storage/repo_triage_shadow.py` を消す。`pipeline/orchestrator.py:69` の import とその呼び出し、`pipeline/filters.py:354-380` の同期の経路、`ui/api/pages.py:664-738` の `/triage-shadow/summary` を消す。実装前に `grep -rn "triage_shadow\|TriageShadow" src tests` を取り、出た行がすべて上の一覧か DDL であることを確かめる。配信の判定に使う行が出たら止めて報告する。
  3. severity C shadow (`ui/services/severity_c_shadow_job.py` は束 1-6 の FL-11 で削除済み): `cti/severity_c_summary.py`、`storage/repo_severity_c_shadow.py`、`pages.py:785-805` を消す。`cti/severity_c.py` は消さない (`scripts/train_severity_s3_model.py`、`scripts/s_switch_retrain.py`、`tests/unit/test_s_switch_*.py`、`test_llm_report_date.py` が使う)。
  4. pair judge v2: `repo_pair_judge_v2.py::record_pair_judge_v2_shadow` と `PairJudgeV2ShadowRow`、同 `purge_pair_judge_v2` の shadow 側の DELETE を消す。`event_pair_probe` は現役なので残す。
  5. detect ML shadow: `assessment/detect_step.py:159` の呼び出し、`assessment/stateful.py:2597` の `_record_detect_ml_shadow`、`situation_store.py` の insert (860-882) を消す。`scripts/gpu_window/detect_arms.py:193` の patch も消す。
  6. `ui/read_only_policy.py:66-75` の該当コメントを消す。あわせて `ops/shadow_event_sink.py:44` の `pair_judge_v2_shadow` と `.env.example:107-108` の `DETECT_ML_SHADOW` を消す。コメントだけの参照 (`cti/relevance_ml.py:9,128`、`tools/article_triage.py:117`、`storage/repo_routing_v2_shadow.py:4`) も直す。
  7. DDL の CREATE / ALTER / INDEX を `pg_schema.py` と `schema_sql.py` と `repo_base.py` から消す。対象: `triage_shadow`、`severity_c_shadow`、`pair_judge_v2_shadow`、`detect_ml_shadow`、`geo_rescue_shadow`、`geo_rescue_learned_shadow`、`rss_carryover`、`intent_backfill_log`、`axes_backfill_log`。起動時 DDL から消すだけでは表は消えない。
  8. 台帳はこのコミットでは項目を消さない。9 表の `writers`・`readers`・`monitors` を空にする (消した関数を指すと `test_every_registered_symbol_exists` が落ちる。項目を消すと DROP まで `data.unregistered_table` が出る)。DROP を実行した後に項目を消す。
- データの移行 (コードのデプロイ後に手で 1 回。利用者の承認が要る):
  ```bash
  docker exec postgres pg_dump -U kuebiko -d kuebiko -Fc \
    -t triage_shadow -t severity_c_shadow -t pair_judge_v2_shadow -t detect_ml_shadow \
    -t geo_rescue_shadow -t geo_rescue_learned_shadow -t rss_carryover \
    -t intent_backfill_log -t axes_backfill_log > data/backups/dropped_shadow_20261227.dump
  ```
  `docker exec -i postgres pg_restore -l < data/backups/dropped_shadow_20261227.dump` で 9 表があることを確かめてから:
  ```sql
  SET lock_timeout='3s'; SET statement_timeout='30s';
  DROP TABLE IF EXISTS triage_shadow, severity_c_shadow, pair_judge_v2_shadow, detect_ml_shadow,
    geo_rescue_shadow, geo_rescue_learned_shadow, rss_carryover, intent_backfill_log, axes_backfill_log;
  SELECT count(*) FROM pg_stat_user_tables WHERE relname IN ('triage_shadow','rss_carryover');  -- 0
  ```
  DROP は各表に ACCESS EXCLUSIVE を取る。読み手はコードから消えているので待たない。`scripts/` で読むもの (`s26_ml_gold/db.py`) は dump から復元して使う。ファイル名は `kuebiko_` で始めないので 14 日の削除に掛からない。
- テスト: `test_data_registry.py` の 2 本。既存のテストは次のとおり直す。
  - 消す: `test_triage_shadow.py`、`test_triage_shadow_api.py`、`test_triage_shadow_deferred.py`、`test_triage_shadow_repo.py`、`test_main.py::TestTriageShadowDeferred`。
  - 該当の行だけ直す: `test_retention_constants.py` (triage / severity C / geo rescue の 3 件)、`test_fill_rate_audit.py`、`test_pair_judge_v2.py`。
  - `test_severity_c.py` は job と repo と集計を使う部分を消し、`cti/severity_c.py` の部分を残す。
  - `scripts/s26_ml_gold/db.py` は表を SQL で読む。DROP の後は動かないので、冒頭に「dump から復元した DB で使う」と書く。
- 確認: `uv run mypy src/ tests/` と `uv run pytest tests/unit` が通る。`/api/v1/triage-shadow/summary` が 404。
- 戻し方: revert と `docker exec -i postgres pg_restore -U kuebiko -d kuebiko < data/backups/dropped_shadow_20261227.dump` (承認が要る)。
- 完了の条件: 9 表と 6 指標が無い。台帳から 9 項目を消した。
- 利用者の判断: 表を残すか消すか。推奨は dump して消す。残す場合は台帳を `purpose: eval`、`disposition: keep`、writers 空の許可リストにする。
- コミット: `chore(metrics): …` → `refactor: remove stopped shadow writers, routes and repos` → `chore(db): drop shadow tables` (記録のみ。SQL は `scripts/db_migrations/20261227_drop_shadow_tables.sql` に置く)

## DA-06 事象ニュースの日付・根拠の欄が保存で落ちる
- 誘発の除去との関係: 誘発の除去 (IN-07 (a)) は別の列 `rows_json` に `subject` と `status` を足して保存する。本節は残る (`body_json` の `date`・`date_role` の正)。anchor はどちらも保存しない。順は本節が先。
- 重大度・規模: MEDIUM・M　依存: M6 (書き出しの許可一覧)
- 現状: `v8_rows.py::DiscrepancyV8.to_plain` (94-100) と `fact_anchor.py::SubjectFactItem.to_plain` (305-311) が `FactItem` の 4 欄だけを返す。`identifier_gate.py:145-200` は `FactItem(...)` を作り直すので、足した欄はここでも落ちる。
- 原因: 新しい生成の形を、旧い保存の形に変換して合わせた。
- 変更 (`FactItem` は LLM の出力の型でもあるので欄を足さない。保存用の派生型を足す):
  1. `eventnews/models.py`
     ```python
     class StoredFactItem(FactItem):
         date: str = ""
         date_role: str = ""
         kind: str = ""          # discrepancies のみ: conflict / absence
         source_b: int = 0
     ```
     anchor と subject は保存しない (原文の逐語を持たないため)。
  2. 同ファイル `EventNewsDraft` の `facts`、`discrepancies`、`caveats` の型を `list[SerializeAsAny[FactItem]]` にする。JSON schema は変わらない。変わらないことをテストで固定する。
  3. `v8_rows.py`: `FactRowV8.to_plain` を新設して `date, date_role` を持つ `StoredFactItem` を返す。`DiscrepancyV8.to_plain` は `kind, source_b` を持たせる。`paragraph=1, section="what"` は今のまま (表示に使わない)。
  4. `identifier_gate.py` の 3 か所の `FactItem(...)` を `item.model_copy(update={"text": text, "source_index": …})` にする。paragraph と section は copy が保つ。
  5. `frontend/src/api/eventnews.ts::EventNewsFact` に `date?: string; date_role?: string; kind?: string; source_b?: number;` を足す。表示は別の作業。
  6. 書き出し: anchor を保存しないので `_FORBIDDEN_KEYS` は変えない。M6 の許可一覧に上の 4 欄を入れるかは表示を作るときに決める。入れなければ落ちる。手順 5 で型を足すので、同じコミットで surfaces の契約テストの `OMITTED` と `mirror_drop.json` に理由つきで載せる (載せないとテスト失敗と `surfaces.export_unknown_key`)。
  7. 教師データを DB の `body_json` から作る scripts (`grep -ln body_json scripts`) は、行を `(text, source_index, paragraph, section)` に射影してから使う。`eventnews/models.py` に `plain_row(row: Mapping) -> dict` を置き、それを使う。
- データの移行: なし (過去の版は欄が無いまま)。
- テスト: `tests/unit/test_eventnews_stored_fields.py::test_to_plain_keeps_date_kind_source_b`、`::test_identifier_gate_keeps_extra_fields`、`::test_body_json_contains_extra_fields`、`::test_llm_schema_of_event_news_draft_is_unchanged`。
- 確認: デプロイ後の新しい版の `body_json->'facts'->0` に `date` がある。
- 戻し方: revert (読み手は `.get` なので旧新どちらも読める)。
- 完了の条件: 上の SELECT と、schema のテスト。
- 利用者の判断: anchor も保存するか。推奨は保存しない (2 巡目の調査の推奨を改めた。原文の逐語が版・書き出し・教師データに広がるため)。保存する場合は欄 2 個を足し、全ての書き出しで除く。
- コミット: `feat(eventnews): persist fact dates and discrepancy sources`

## DA-07 entity を書いた時刻で窓を切る
- 重大度・規模: MEDIUM・M　依存: M9
- 現状: `rubric_field_stats.py:318,342`、`repo_knowledge.py:308` が `article_entities.created_at` を使う。`repo_synthesis.py:407` の `recent_cve_values` も同じ。
- 原因: 共有のヘルパを使う義務が無い。
- 変更: M9 の表の束 F。2 巡目の調査の訂正: `rubric_field_stats` は抽出の品質の集計なので、事象時刻ではなく記事の取込時刻が正しい。entity 側の条件を消すだけにする。
- データの移行: なし。
- テスト: M9 の `test_no_entity_created_at_window_in_analysis_modules`。`tests/unit/test_rubric_field_stats.py::test_backfilled_entity_rows_count_for_their_article_window`。
- 確認: 上のテストが通る。
- 戻し方: revert。
- 完了の条件: 走査テストの許可リストが purge と書き込みだけ。
- 利用者の判断: なし。
- コミット: `fix(metrics): stop windowing on entity write time`

## DA-08 low だけの事象の重要度が空になる
- 重大度・規模: HIGH・S　依存: なし (AN-11 はこの節を参照)
- 現状: 311 件 (直近 14 日は 118 件)。`eventnews/runner.py:147-148` の `_max_importance` は空文字を `low` と同じ 0 にする。`eventnews_merge_job.py:531` と `eventnews_merge_undo.py:69` は `""` から畳み込む。
- 原因: 番兵の空文字が実の値と同じ順位を持つ。
- 変更:
  1. `eventnews/runner.py::_max_importance`: `_IMPORTANCE_RANK.get(a, -1) >= _IMPORTANCE_RANK.get(b, -1)`。
  2. 2 か所の畳み込みは `importance = ""` のまま。全て空の入力では空が残るので、書く直前に `importance or "low"` にする。
- データの移行 (承認が要る):
  ```sql
  SET statement_timeout='20s';
  CREATE TABLE _backup_event_importance_20261227 AS
    SELECT id, importance FROM event_items WHERE merged_into IS NULL AND coalesce(importance,'')='';
  UPDATE event_items i SET importance = s.imp
  FROM (SELECT m.item_id,
          CASE max(CASE a.importance WHEN 'high' THEN 2 WHEN 'medium' THEN 1 ELSE 0 END)
            WHEN 2 THEN 'high' WHEN 1 THEN 'medium' ELSE 'low' END AS imp
        FROM event_item_members m JOIN articles a ON a.article_id = m.article_id
        WHERE m.item_id IN (SELECT id FROM _backup_event_importance_20261227)
        GROUP BY m.item_id) s
  WHERE i.id = s.item_id AND coalesce(i.importance,'')='';
  SELECT count(*) FROM event_items WHERE merged_into IS NULL AND coalesce(importance,'')='';
  ```
  最後の値が 0 (メンバー 0 の 3 件は DA-17 を先に行う)。`updated_at` は変えない。退避の表は台帳の `backups` に足す。
- テスト: `tests/unit/test_eventnews_merge.py::test_max_importance_prefers_low_over_empty`、`tests/unit/test_eventnews_merge_undo.py::test_refresh_all_low_members_yields_low`。
- 確認: 上の SELECT。以後は finding `data.event_importance_empty`。
- 戻し方: `UPDATE event_items i SET importance=b.importance FROM _backup_event_importance_20261227 b WHERE b.id=i.id;`
- 完了の条件: 空が 0 件で、1 週間増えない。
- 利用者の判断: なし。
- コミット: `fix(eventnews): rank empty importance below low`

## DA-09 書くだけで読まれないデータ
- 重大度・規模: MEDIUM・M　依存: M10
- 現状と扱い:

| 対象 | 扱い |
|---|---|
| `article_severity_axes.recent_action / recoverability / credential_compromise` | 生成は続ける (学習済みの出力の形を変えない)。fill-rate に 3 指標を足す。台帳の note に「評価の材料」と書く |
| `dedup_semantic_skips` | 読み手を足す: `fill_rate_merge_section.py` の週次の節に「意味の重複で落とした件数 (7 日)」の 1 行 |
| `event_item_focus_log` | 書き込みを止める: `repo_event_focus.py:137` の INSERT と `purge_focus_log`、`eventnews_focus_job.py:268`。表は DA-05 と同じ手順 (dump → 確認 → DROP、承認) で消す。ただし DA-05 の DROP とは別に、本項のコードが本番に出て 1 週間の後に行う (先に消すと INSERT が失敗する) |
| `articles.linked_context` | 残す。2 巡目の調査の訂正: `scripts/gpu_window/` の評価が読む。台帳の note に書く |
| `situation_evidence.excerpt_*` 3 列 | 残す (関門の診断)。台帳の note |
| `event_edge_records` の root_a ほか | 残す (180 日で消える写し) |
| `event_pair_shadow`、`detect_bundles`、`situation_detection_log`、`generation_inputs` | `purpose: eval` と保持日数 (DA-13) |
| `article_importance_v2.nations / sir_ids`、`article_severity_axes` 以外の shadow の確率欄、`org_identity_pairs.judged_at`、`llm_usage.max_tokens / structured / output_chars`、`forecast_indicators.observed_count`、`dedup_seen_urls.seen_count`、`event_item_versions.verified_at`、`event_merge_decisions.undone_reason / focus_json`、`articles.victim_country_scope` | 残す (診断と評価の材料)。src に読み手が無いことを台帳の note に書く。全列の一覧は非公開の台帳 |

- 原因: 読み手を決めずに記録を始めた。
- 変更: 上の表のとおり。指標は `FillMetric("sev_recent_action", "深刻度軸 recent_action", "EXISTS (SELECT 1 FROM article_severity_axes x WHERE x.article_id=a.article_id AND x.recent_action IS NOT NULL)", None)` と同じ形で 3 個。
- データの移行: `event_item_focus_log` の dump と DROP (承認が要る。DA-05 と同じ形で、ファイルは `data/backups/dropped_focus_log_20261227.dump`、`SET lock_timeout='3s'; SET statement_timeout='30s';` の後に `DROP TABLE IF EXISTS event_item_focus_log;`)。起動時 DDL の CREATE は書き込みを止めるコミットで消す。
- テスト: `tests/unit/test_fill_rate_merge_section.py::test_reports_semantic_skip_count`、`tests/unit/test_eventnews_focus_job.py::test_focus_job_does_not_write_log`。
- 確認: 週次の監査の文面に新しい行が出る。
- 戻し方: revert。
- 完了の条件: 台帳の `disposition` が全て実態と一致する。
- 利用者の判断: 深刻度の 3 欄を残すか。推奨は上のとおり。消す場合は抽出の schema と学習データの形を models の台帳と合わせて変える。
- コミット: 対象ごとに 1 コミット (`feat(metrics): …`、`refactor(focus): stop writing focus log`)

## DA-10 事象の根を 1 段しかたどらない
- 重大度・規模: MEDIUM・S　依存: M9
- 現状: `vuln_notability_query.py:190-200` (`_event_roots`)、`:229` (`_event_jp_rows`)、`repo_judgment_attrs.py:40` が `COALESCE(i.merged_into, …)`。2 段以上の連鎖は 449 件 (2026-12-27 の再測定。統合と手直しで増減する)。吸収された事象はメンバー行を持ち続ける (5,240 行、うち 5,231 行は統合先にもある) ので、`merged_into` で絞らずに `event_item_members` を join する問い合わせは記事を重ねて数える。`repo_judgment_attrs.py` の 3 の直しでは、取得後に (根, article_id) で重複を除く。2 巡目の調査の訂正: 全段をたどる公開メソッド (`event_roots`、`event_roots_by_article`) は既に在る。
- 原因: 画面ごとに SQL を書いた。
- 変更:
  1. `vuln_notability_query.py::_event_roots` を消し、356 行は `event_roots.article_roots(con, ids)` を呼ぶ。
  2. `_event_jp_rows`: `COALESCE(i.merged_into, i.id)` をやめ、`m.item_id AS root` と `m.item_id IN (roots)` にする。`event_items` の join は消す。統合はメンバー行を統合先へ写すので、根の行に全記事がある。
  3. `repo_judgment_attrs.py`: SQL の `root` を `m.item_id AS root` にし、`event_items` の join を消す。取得後に `item_roots` で根にし、根の `origin` を 1 回の SELECT で引いて `_LIVE_ORIGIN` を判定する。
  4. `ui/api/eventnews.py:836-837`: 404 の文面の id を `item_roots` の根にする。
- データの移行: なし。
- テスト: `tests/unit/test_vuln_notability_query.py::test_two_hop_merged_event_counts_once`、`tests/unit/test_repo_judgment_attrs.py::test_root_follows_chain`、`tests/unit/test_eventnews_api.py::test_merged_404_points_to_final_root`。
- 確認: `grep -rn "COALESCE(i.merged_into" src/` が 0 件。
- 戻し方: revert。
- 完了の条件: 上の grep とテスト。
- 利用者の判断: なし。
- コミット: `fix(eventnews): resolve merge roots through the whole chain`

## DA-11 分割の後も分割前の本文が出る
- 重大度・規模: MEDIUM・M　依存: なし
- 現状: 16 件が `current_version=0` で版を持つ。メンバーは各 1 件だが本文は `[2]`〜`[8]` を引く。`ui/api/eventnews.py:45-53` と `public_news.py:599-612` は先頭の版を出す。16 件は今の公開サイトとアドバンスドの書き出しには入っていない (全ファイルを検索した)。見えるのは運用画面だけである。出典番号はメンバーの並び順なので、メンバーを抜くと番号が別の記事を指す (2 巡目の調査の指摘より重い)。合流で `current_version=0` になった事象は、旧い本文が部分として正しいので出してよい。
- 原因: 「本文を作り直す」と「本文が無効」を同じ値で表した。
- 変更:
  1. `pg_schema.py` に `ALTER TABLE event_item_versions ADD COLUMN IF NOT EXISTS invalidated_at TEXT;`。`schema_sql.py` の CREATE と `repo_base.py` の migration にも足す。起動時に ACCESS EXCLUSIVE を一瞬取る。
  2. `repo_eventnews.py::move_event_member`: 同じ接続で `UPDATE event_item_versions SET invalidated_at=? WHERE item_id=? AND invalidated_at IS NULL` (from 側の item)。
  3. `repo_merge_decisions.py::delete_event_members`: 1 行以上消したら同じ UPDATE。
  4. `repo_eventnews.py::list_event_versions` (922) と `latest_event_versions` (945): `AND invalidated_at IS NULL` を足す。版の採番は `max_event_version` を使うので影響しない。`_prune_event_versions` は変えない。
- データの移行 (列ができた後、承認が要る):
  ```sql
  SET statement_timeout='20s'; SET lock_timeout='3s';
  CREATE TABLE _backup_stale_versions_20261227 AS
    SELECT v.item_id, v.version FROM event_item_versions v JOIN event_items i ON i.id=v.item_id
    WHERE i.merged_into IS NULL AND i.current_version=0 AND i.updated_at < '2026-12-20';
  UPDATE event_item_versions v SET invalidated_at = now()::text
    FROM _backup_stale_versions_20261227 b WHERE b.item_id=v.item_id AND b.version=v.version;
  SELECT count(DISTINCT item_id) FROM _backup_stale_versions_20261227;  -- 16
  ```
  対象の 16 件: 上の SELECT で決まる (事象 id は非公開の台帳 `data/eval/coherence_1227/ledgers/`)。各 1 記事なので再生成はしない。詳細は記事 1 件の表示になる。
- テスト: `tests/unit/test_eventnews_version_invalidation.py::test_move_member_hides_old_versions`、`::test_merge_keeps_old_body_visible`、`::test_next_version_counts_invalidated`。
- 確認: 16 件の `GET /api/v1/eventnews/{id}` の `news` が null。
- 戻し方: `UPDATE event_item_versions SET invalidated_at=NULL`、revert。
- 完了の条件: 上の確認。
- 利用者の判断: なし。
- コミット: `fix(eventnews): invalidate versions when members are removed`

## DA-12 `generation_inputs` の版名が違う (データの直し)
- 重大度・規模: MEDIUM・S　依存: LM-05 (コードの修正)
- 現状: `event_item_versions` と突き合わせると 3604 行中 3344 行で版名が違う。そのうち生成時刻が 1 時間以内で対応が確かなものは 1776 行、直すのは 1616 行。
- 原因: LM-05 を参照。
- 変更: コードは LM-05。ここはデータだけ。
- データの移行 (LM-05 のデプロイ後。承認が要る):
  ```sql
  SET statement_timeout='20s'; SET lock_timeout='3s';
  CREATE TABLE _backup_gi_prompt_version_20261227 AS
  SELECT g.id, g.input_json FROM generation_inputs g
  JOIN event_item_versions v ON v.item_id = g.input_json::jsonb->>'item_id'
   AND v.version = (g.input_json::jsonb->>'version')::int
  WHERE g.product_kind='eventnews'
    AND abs(extract(epoch FROM (g.recorded_at::timestamptz - v.generated_at::timestamptz))) <= 3600
    AND v.prompt_version IS DISTINCT FROM g.input_json::jsonb->>'prompt_version';
  UPDATE generation_inputs g
  SET input_json = jsonb_set(g.input_json::jsonb, '{prompt_version}', to_jsonb(v.prompt_version))::text
  FROM event_item_versions v, _backup_gi_prompt_version_20261227 b
  WHERE b.id=g.id AND v.item_id = g.input_json::jsonb->>'item_id'
    AND v.version = (g.input_json::jsonb->>'version')::int;
  ```
  確認の SELECT: 上の CREATE の SELECT を数えて 0 件。時刻が合わない行は直さない。教師データで版名を使うときは `event_item_versions` を正とする。
- テスト: なし (データのみ)。
- 戻し方: `UPDATE generation_inputs g SET input_json=b.input_json FROM _backup_gi_prompt_version_20261227 b WHERE b.id=g.id;`
- 完了の条件: 確認が 0 件。
- 利用者の判断: なし。
- コミット: `chore(db): backfill eventnews prompt_version in generation_inputs` (SQL ファイルのみ)

## DA-13 保持期間の欠けと文書との食い違い
- 実測 (2026-12-27): DB は 2,737 MB、週の増分は合計で約 288 MB (削除で戻る分を引く前)。大きいのは `run_logs` 513 MB (30 日分、週 119 MB)、`event_edge_records` 181 MB (週 28 MB、180 日の定常で約 700 MB)、`llm_usage` 148 MB (週 18 MB、365 日で約 950 MB)、`articles` 459 MB、`summary_embeddings` 244 MB (週 6 MB)、`generation_inputs` 113 MB (週 18 MB)。全表の一覧は非公開の台帳。
- 重大度・規模: MEDIUM・S　依存: M10
- 現状: `generation_inputs` 113 MB、`summary_embeddings` 244 MB、`event_pair_shadow` 53 MB は削除が無い。`run_logs` は実装 30 日、AGENTS.md §11 は 180 日。`data/backups` に改名前の名前の dump が 15 個残る。
- 原因: 保持を表ごとに手で書く。
- 変更:
  1. 保持日数は台帳に置く。新たに期限を付ける値: `generation_inputs` 180、`event_pair_shadow` 180、`summary_embeddings` 180、`event_draft_rejects` 180。他は今の値。
  2. AGENTS.md §11 と `docs` の「180 日より古い run_logs を起動時に purge」を「30 日 (`RUN_LOGS_RETENTION_DAYS`)、日次の衛生バッチ」に直す。
  3. `storage/records.py:26` の `DEFAULT_LOG_RETENTION_DAYS` を 30 にする。`repo_llm_usage.py:27` の `_RETENTION_DAYS` を 365 にする。
  4. 古い dump は利用者が手で消す: `ls data/backups/cti_briefing_*.dump` で 15 個を確かめてから削除。`backup_loop.sh` は変えない。
  5. 退避の表は台帳の `expires` を過ぎたら finding が出る。削除は dump を取ってから手で行う。
- データの移行: purge が行う。初回に消えるのは 180 日より古い行だけで、3 表とも 9 月以降なので当面 0 行。
- テスト: M10 の purge のテスト。
- 確認: `daily_maintenance_done` のログに表ごとの件数が出る。
- 戻し方: 台帳の `days` を null にする。
- 完了の条件: `purge: none` 以外の全表に日数がある。
- 利用者の判断: 日数と古い dump の削除。推奨は上のとおり。`summary_embeddings` を残すなら `days: null`。
- コミット: `feat(data): set retention for unbounded tables`、`docs: run_logs retention is 30 days`

## DA-14 不在の行が食い違いとして書き出される
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `eventnews/discrepancy_view.py::split_absence_rows` は v8 と v9-slim の行を分ける。画面と公開面は通す。`cti/stix/event.py:89-91` は通さない。2 巡目の調査の訂正: `graph/context.py` は discrepancies を読まないので対象外。
- 原因: 直しを読み手の一部にだけ入れた。
- 変更:
  1. `cti/stix/event.py`: `body` を読んだ後で `conflicts, unknowns = split_absence_rows(latest.prompt_version if latest else "", body)`。`"discrepancies": _sourced(conflicts, member_ids)`、`"unknowns": [str(u) for u in unknowns if u]`。
- データの移行: なし。v6 と v7 の行は 0 番が不在と限らないので直さない。
- テスト: `tests/unit/test_stix_event.py::test_absence_rows_are_exported_as_unknowns`。
- 確認: テスト。
- 戻し方: revert。
- 完了の条件: `grep -rn 'get("discrepancies"' src/` が `discrepancy_view.py` だけ。
- 利用者の判断: 旧版の扱い。content CT-02 が `split_absence_rows` で旗 0 の間の旧版の行を隠すので、STIX も同じ扱いになる (本節では別に決めない)。作り直す場合は直近分の再生成になる。
- コミット: `fix(stix): move absence rows to unknowns`

## DA-15 `article_id` が一意でない
- 重大度・規模: LOW・S　依存: M9
- 現状: 591 の id に余分な行が 3835。大半は 7 月の `skipped_duplicate`。直近 14 日は 1 行。
- 原因: 表は run ごとに 1 行の設計。
- 変更: 一意制約は付けない。数える問い合わせは M9 の `population()` か `COUNT(DISTINCT)` を使う。束 A〜E が該当箇所を移す。
- データの移行: なし。
- テスト: M9 のテスト。
- 確認・戻し方: M9 と同じ。
- 完了の条件: 束 A〜E の完了。
- 利用者の判断: なし。
- コミット: M9 に含む。

## DA-16 使われない列
- 全列を走査した結果 (2026-12-27): `runs.marked_read` は 12,843 行のうち 20 行が 0 以外 (すべて 2026-05-25/26)。以後は書かれていない。`situations.closed_at` は 1,664 行のうち 86 行に値があるので、消す列に入れない。
- 重大度・規模: LOW・M　依存: M9 (束の後が楽)
- 現状: `articles.pmesii_t` (軸は 07-16 に廃止)、`articles.duration_seconds` (INSERT しない)、`runs.marked_read` (0/977)。他の 0 の列 (`situations.closed_at` ほか) は機能があるので残す。
- 原因: 機能を消すとき列と読み取りを残した。
- 変更 (順序は「読みを止める → デプロイ → 列を消す」):
  1. `pmesii_t`: (`ui/services/intel_graph_analytics.py` の注記も直す) `ui/api/eventnews.py:224`、`ui/api/articles_feed.py:653` の `"t"`、`ui/services/situation.py:98`、`geo_cyber_map.py:271`、`synthesis/generator.py:136,158`、`persistence.py:335`、`reprocess.py:305`、`repo_articles.py:84,126,404`、`row_mappers.py:184`、`records.py:132`、`repo_base.py:293`、`pg_schema.py:80,104`、`schema_sql.py`、`scripts/{sample_pmesii_for_label,evaluate_pmesii,reclassify_pmesii}.py`、`scripts/gpu_window/detect_snapshot.py:49,94`、`tests/unit/test_run_history.py:292`。`frontend` に `.t` を読む箇所が無いことを `grep -rn "pmesii" frontend/src` で確かめる。
  2. `duration_seconds`: `records.py:116`、`row_mappers.py:172`、`pg_schema.py:56`、`schema_sql.py:45`、`test_run_history.py:132` のテスト。LLM クライアントの同名の欄は別物で触らない。
  3. `marked_read`: `pipeline/result.py:17`、`orchestrator.py:1108,1575,1591`、`runners.py` の 5 か所、`dispatch.py:299,310`、`postprocess.py:254`、`main.py:261`、`sources/ransomware_ingest.py:405`、`ui/services/pipeline_runner.py:217,234,501,528,557,632,732,748,759,788`、`ui/api/runs.py:41`、`repo_runs.py:39,53,75,88,99`、`records.py:84`、`row_mappers.py:130`、`pg_schema.py:30`、`schema_sql.py:21`、`frontend/src/api/runs.ts:14`。`records.py:36` と `vocab/registry.py:177` の `"marked_read"` は記事の状態の値なので残す。
- データの移行 (コードのデプロイ後。承認が要る)。先に 3 列の値を書き出す:
  ```bash
  docker exec postgres psql -U kuebiko -d kuebiko -c "SET statement_timeout='60s';" -c "COPY (SELECT id, pmesii_t, duration_seconds FROM articles WHERE pmesii_t IS NOT NULL OR duration_seconds IS NOT NULL) TO STDOUT CSV HEADER" > data/backups/dropped_columns_articles_20261227.csv
  docker exec postgres psql -U kuebiko -d kuebiko -c "SET statement_timeout='60s';" -c "COPY (SELECT id, marked_read FROM runs WHERE marked_read<>0) TO STDOUT CSV HEADER" > data/backups/dropped_columns_runs_20261227.csv
  ```
  次に `scripts/db_migrations/20261227_drop_dead_columns.sql`:
  ```sql
  SET lock_timeout='3s'; SET statement_timeout='30s';
  DROP INDEX IF EXISTS idx_articles_pmesii_t;
  ALTER TABLE articles DROP COLUMN IF EXISTS pmesii_t, DROP COLUMN IF EXISTS duration_seconds;
  ALTER TABLE runs DROP COLUMN IF EXISTS marked_read;
  SELECT count(*) FROM information_schema.columns
   WHERE table_name IN ('articles','runs') AND column_name IN ('pmesii_t','duration_seconds','marked_read'); -- 0
  ```
  DROP COLUMN は表を書き直さない。ACCESS EXCLUSIVE を一瞬取る。ロックが取れなければ 3 秒で失敗するので、空き時間にやり直す。`CREATE INDEX … pmesii_t` を起動時 DDL に残したまま列を消すと次の起動が失敗する。先にコードを出す。
  `runs.marked_read` は `NOT NULL DEFAULT 0` なので、コードのデプロイから DROP までの間の INSERT は成功する。
- テスト: 既存の全テスト。
- 確認: 上の SELECT と `uv run mypy src/ tests/`、`cd frontend && npx tsc --noEmit`。
- 戻し方: `ALTER TABLE … ADD COLUMN` と revert。値は上の CSV を一時表に読み込んで `UPDATE` で戻す。
- 完了の条件: 3 列が無い。
- 利用者の判断: 3 列を消すか。推奨は消す。`marked_read` は変更箇所が多いので、残す場合は台帳の note だけにする。
- コミット: `refactor(articles): stop using pmesii_t and duration_seconds`、`refactor(runs): remove marked_read`、`chore(db): drop dead columns`

## DA-17 メンバーの無い事象 3 件
- 重大度・規模: LOW・S　依存: なし (データの削除は DA-08 より先。束 0-5。finding は M10 の点検と一緒に後で入れる)
- 現状: メンバーの無い事象が 3 件 (id は非公開の台帳 `data/eval/coherence_1227/ledgers/`)。版は無い。
- 原因: 作成の呼び出しだけが成功し、メンバーの追加が行われなかった。3 件の id は起点の記事 id から決まる値と一致し、その記事はどの事象にも入っておらず、`updated_at` は作成時のまま (メンバーを抜く操作は `updated_at` を進める)。当時は 2 つの書き込みが別の取引だった。今の `eventnews/runner.py` は `repo.atomic()` で 1 取引にしているので、この経路では再発しない。止まった直接の理由はログが残っていないので分からない。
- 変更: データの削除と finding `data.event_item_without_members`。
- データの移行 (承認が要る):
  ```sql
  SET statement_timeout='20s';
  CREATE TABLE _backup_empty_events_20261227 AS SELECT * FROM event_items
   WHERE merged_into IS NULL
     AND NOT EXISTS (SELECT 1 FROM event_item_members m WHERE m.item_id=event_items.id);
  SELECT count(*) FROM _backup_empty_events_20261227;  -- 3。違えば DELETE せず、退避表を消して調べる
  DELETE FROM event_items WHERE id IN (SELECT id FROM _backup_empty_events_20261227);
  SELECT count(*) FROM event_items i WHERE merged_into IS NULL
     AND NOT EXISTS (SELECT 1 FROM event_item_members m WHERE m.item_id=i.id);  -- 0
  ```
- テスト: `tests/unit/test_data_integrity.py::test_reports_item_without_members`。
- 戻し方: `INSERT INTO event_items SELECT * FROM _backup_empty_events_20261227;`
- 完了の条件: 0 件。
- 利用者の判断: なし。
- コミット: M10 の点検のコミットに含む。

## DA-18 決定の記録と実体の食い違い 1 件
- 重大度・規模: LOW・S　依存: DA-24 (同じ原因)
- 現状: 12-15 の決定 1 件 の吸収側の事象は `merged_into` が空で、2 記事がそれぞれ別の生きた事象にも入っている。公開サイトにも単独の事象として出ている。
- 原因: 12-25 の手作業の修復 (巨大な事象の分割)。統合は正しく適用されていたが、修復がメンバー行と `merged_into` を直接書き換え、決定の記録に戻した印を付けなかった。`data/backups/` に修復前の写しがある。コードの不具合ではない。同じ修復で 46 件の吸収側の行き先も書き換わっている。
- **取り下げ: 旧い直し方「事象を統合し直す」は実行しない**。理由: 12-25 の手作業の分割を打ち消し、分けた事象を再び結ぶ。
- 変更: この決定に戻した印を付ける (データ)。finding `data.merge_not_applied`。再発を防ぐ変更は DA-24。
- データの移行 (承認が要る。決定 id は、非公開の台帳 `ledgers/data.md` の DA-18 の節にある。台帳が無いときは、点検 `data.merge_not_applied` の条件 (下の表) で DA-24 の適用の後に残る 1 件を引く。1 件でなければ止めて聞く):
  ```sql
  SET statement_timeout='20s';
  CREATE TABLE _backup_decision_mismatch_20261227 AS SELECT * FROM event_merge_decisions WHERE id=<決定 id>;
  UPDATE event_merge_decisions SET undone_at=now()::text, undone_reason='manual split 2026-12-25'
   WHERE id=<決定 id> AND undone_at IS NULL;
  ```
  吸収側の事象を残すか消すかは利用者が決める (2 記事とも他の事象にある)。
- テスト: `tests/unit/test_data_integrity.py::test_reports_decision_whose_roots_differ`。
- 戻し方: `UPDATE event_merge_decisions SET undone_at=NULL, undone_reason=NULL WHERE id=<決定 id>;`
- 完了の条件: 点検が 0 件 (DA-24 の移行の後)。
- 利用者の判断: 残った事象の扱い。推奨は残す (害は重複 1 件)。
- コミット: M10 の点検のコミットに含む。

## DA-19 Web の朝夕ブリーフに速報の節と別チャンネルの行が無い
- 重大度・規模: HIGH・M　依存: M6 (書き出しの許可一覧)
- 現状: `pipeline/runners.py:557-562` が `other_channels` と `alert_digest` を payload に足す。`types.ts:596-602` の `DailyBriefPayload` と `DailyBriefPage.tsx::StructuredBrief` (193-238) は扱わない。Discord は `discord_brief.py:215-241` で出す。
- 原因: Discord 向けに欄を足し、Web の型と画面を直さなかった。payload の契約テストが無い。
- 変更:
  1. 契約ファイル `config/contracts/daily_brief_payload.json` (新規):
     ```json
     {"keys": ["pir_brief", "high_threats", "synthesis", "pir", "other_channels", "alert_digest"],
      "optional": ["other_channels", "alert_digest"]}
     ```
  2. `types.ts`:
     ```ts
     export interface BriefAlertEvent { event_id: string; headline: string; articles: number; is_japan: boolean; }
     export interface BriefAlertDigest {
       counts: Partial<Record<"alert" | "vuln" | "japan_watch", number>>;
       events: BriefAlertEvent[];
       event_total: number;
     }
     // DailyBriefPayload に追加
     alert_digest?: BriefAlertDigest | null;
     other_channels?: Partial<Record<"alert" | "japan_watch", number>> | null;
     ```
  3. 新規 `frontend/src/pages/brief/AlertDigestSection.tsx` (props `{ digest: BriefAlertDigest }`): 見出し「速報で配信」。件数の行 `alert N 件 · vuln N 件 · 日本関連の注視 N 件` (0 件も出す)。`events` があれば「alert で配信した主な事案」の一覧。各行は `is_japan` の旗、`headline`、`articles > 1` のとき「(alert N 件)」。リンクは付けない (画面に事象の詳細の URL が無い)。見出しの class は `HighThreatsSection.tsx` と同じ `SUBHEAD` を使う。末尾に `event_total - events.length > 0` なら「他 N 事象」。
  4. 新規 `frontend/src/pages/brief/OtherChannelsNote.tsx` (props `{ counts: Record<string, number> }`): 0 より大きい値が 1 つ以上あるとき「別のチャンネル: alert N 件・日本関連の注視 N 件」。
  5. `DailyBriefPage.tsx::StructuredBrief`: `HighThreatsSection` の直後に `payload.alert_digest ? <AlertDigestSection/> : payload.other_channels ? <OtherChannelsNote/> : null`。277-280 行の「中身があるか」の条件に `!!selected.payload.alert_digest` を足す。Discord は薄い回だけ別チャンネルの行を出すが、Web は常に出す。
  6. アドバンスドは `/api/v1/intel-graph/daily-briefs/{id}` を写すので payload は今も含まれる。M6 の許可一覧に `alert_digest.{counts,events.{event_id,headline,articles,is_japan},event_total}` と `other_channels` を入れる。
  7. `high_threats.items[].evening_skipped` と `pir[].high` は画面で使わない。契約の対象は最上位の鍵だけ。
- データの移行: なし (過去の行にも欄がある)。
- テスト: `tests/unit/test_brief_payload_contract.py::test_runner_payload_keys_match_contract` (`build_brief_payload` の結果に runners の 2 鍵を足した集合が契約と一致。runners の足し方は `_with_channel_blocks(payload, lookback)` に切り出して、それを呼ぶ)。`frontend/src/pages/brief/AlertDigestSection.test.tsx`、`DailyBriefPage` の `renders alert digest from contract keys` (同じ json を import)。
- 確認: `cd frontend && npx tsc --noEmit && npx vitest run`。画面で直近の朝刊に節が出る。
- 戻し方: revert。
- 完了の条件: Discord の節と Web の節の件数が同じ brief で一致する。
- 利用者の判断: Web に出すか Discord だけか。推奨は出す。出さない場合は契約に `web: false` を付けて理由を書く。
- コミット: `feat(brief): show alert digest and other channels on the web brief`

## DA-20 状況総括の留保が brief に来ない
- 重大度・規模: LOW・S　依存: DA-19 (同じ画面)
- 現状: `digest/brief_payload.py:38,70-96` は `leading_assessment, alternatives, key_assumptions, indicators` だけ通す。`source_caveat` と `freshness_note` は文字列で、直近 20 件の全てにある。
- 原因: 許可の一覧を鍵の追加に合わせなかった。
- 変更:
  1. `_parse_tradecraft`: `_TRADECRAFT_TEXT_KEYS = ("leading_assessment", "source_caveat", "freshness_note")` を回し、空でなければ通す。
  2. `types.ts::BriefTradecraft` に `source_caveat?: string; freshness_note?: string;`。`DailyBriefPage.tsx::TradecraftCard` の末尾に小さい注記 2 行。 surfaces の許可木 (付録 A の daily-briefs/{id} の `tradecraft`) にも 2 欄を足す (付録は直し済み)。
  3. Discord は変えない。
- データの移行: なし。
- テスト: `tests/unit/test_brief_payload.py::test_tradecraft_passes_caveat_and_freshness`。
- 確認: 翌朝の payload に鍵がある。
- 戻し方: revert。
- 完了の条件: 画面に注記が出る。
- 利用者の判断: 出す欄。推奨は留保 2 つ。`overall_assessment` は辞書で形が別なので今は通さない。
- コミット: `feat(brief): carry source caveat and freshness note`

## DA-21 記事の処理で落ちる構造の値
- 重大度・規模: LOW・S　依存: なし
- 現状: `mitre_evidence[].quote`、`routing_flags` の 2 つの真偽値、triage の `reason` (不採用の分は残る) が保存されない。
- 原因: 使う画面が無い。
- 変更: 保存しない (変更なし)。台帳は列を持たないので記録は本節だけ。
- データの移行: なし。
- テスト・確認・戻し方: なし。
- 完了の条件: 利用者の確認。
- 利用者の判断: 引用や理由を画面に出すか。推奨は出すまで保存しない。出す場合は `article_entities` に `evidence_quote` 列、`articles` に `triage_reason` 列を足し、AGENTS.md §7 の 3 点 (消費者・指標・語彙) を同じコミットで満たす。
- コミット: なし。

## DA-22 同じ記事の複数行を文字列の MAX で畳む
- 重大度・規模: LOW・S　依存: M9
- 現状: `ui/services/eventnews_hourly_job.py:63-80` (`_SQL_CANDIDATES`) が `MAX(importance)`、`MAX(category)`、`MAX(status)`、`MAX(body)` などを `article_id` ごとに取る。`ui/api/deep_dives.py:43` も `MAX(importance)`。文字列の順は medium > low > high。high の行があるのに high にならない記事は 8 件 (直近 14 日は 0 件)。列ごとに別の行の値が混ざる。
- 原因: 代表の行を選ぶ規則を使わず、列ごとに集約した。
- 変更: 両方の副問い合わせを「代表の 1 行」の join にする。代表は `status='posted'` を優先し、次に重要度の順位 (`CASE importance WHEN 'high' THEN 2 WHEN 'medium' THEN 1 ELSE 0 END`)、次に `id` の大きい行。式は M9 のヘルパに `representative_row_sql()` として置く。
- データの移行: なし。
- テスト: `tests/unit/test_article_population.py::test_representative_row_ranks_high_above_medium`、`tests/unit/test_eventnews_hourly.py::test_candidate_uses_one_row_per_article`。
- 確認: 同じ入力で候補の件数が変わらず、high の件数が減らない。
- 戻し方: revert。
- 完了の条件: `grep -rn "MAX(importance)" src/` が 0 件。
- 利用者の判断: なし。
- コミット: `fix(eventnews): pick one representative article row`

## DA-23 配信しなかった重複が投稿件数に入る
- 重大度・規模: LOW・S　依存: M9
- 現状: 重複と判定した記事は分析に残すため `status='posted'`、`posted_channel=NULL`、`duplicate_of` で保存する (`pipeline/orchestrator.py:455-467`)。直近 30 日の posted 9,258 行のうち 947 行 (10%) がこれ。`storage/repo_knowledge.py` の `daily_post_counts` と `importance_breakdown` (ダッシュボードの投稿件数と重要度の分布、`ui/api/runs.py:151,154`) は除いていない。
- 原因: `status` の意味が「配信した」から「分析に残す」に広がったとき、件数の側を直さなかった。
- 変更: 上の 2 関数に `duplicate_of IS NULL` を足す。分析の母集団 (PIR・台帳・被害業種の集計) は重複を含めるのが設計なので変えない。
- データの移行: なし。
- テスト: `tests/unit/test_repo_knowledge.py::test_dashboard_counts_exclude_duplicates`。
- 確認: 直近 30 日の合計が 947 件前後減る。
- 戻し方: revert。
- 完了の条件: テスト。
- 利用者の判断: ダッシュボードの「投稿件数」を配信した記事の数にするか。推奨はする。
- コミット: `fix(dashboard): exclude duplicate articles from post counts`

## DA-24 手で分けた巨大な事象が統合の段で再び結ばれた
- 重大度・規模: HIGH・S　依存: なし (grouping を持つ台帳と同じ話。統合の条件の見直しはそちら)
- 現状: 12-25 に、古い事象が無関係な脆弱性の大きな事象を吸い込んだ状態を手で分けた。12-27 の毎時の統合が同じ 2 事象を再び結んだ。いま公開サイトでは、10 月の別の話題の事象の URL に脆弱性の見出しと 229 記事が載っている。
- 原因: 戻した組を結び直さない仕組み (`list_undone_merge_pairs`) は、決定の `undone_at` だけを読む。手作業の修復はメンバー行を直接書き換え、決定に印を付けなかった (関係する 75 件の決定で印は 0)。分割の正しい入口 (`scripts/undo_event_merge.py`) は印を付ける。
- **適用済み (12-27)**: 下の変更 1 (`scripts/undo_event_merge.py` で 2 事象を分けた) と 2 (退避表 `_backup_decisions_repair_20261225` を作って決定 46 行の行き先を直した) は本番で実行した。**再実行しない**。残るのは 3 と、24 時間後の確認。退避表は M10 の台帳の `backups` に期限 (+30 日) で登録する。
- 変更:
  1. データ: 再び結んだ決定の吸収側を `scripts/undo_event_merge.py --absorbed <id>` で戻す (まず dry-run、次に `--apply`)。これで同じ組の 2 決定に印が付き、結び直しが止まる。本文の再生成はモデルを呼ぶので、時間帯は利用者が決める。
  2. 手作業の修復で `merged_into` が書き換わった 46 件の決定は `target_id` を実体の行き先に直す (退避を取る)。直さないと 1 の後に根が食い違う。
  3. コード: メンバー行と `merged_into` を書き換える操作は `ui/services/eventnews_merge_undo.py` と `scripts/retro_split_events.py` だけを通すと AGENTS.md に書く。点検 `data.merge_not_applied` が直接の書き換えを翌日に拾う。
- データの移行 (承認が要る。id は非公開の台帳): **実行済み。以下は記録。**
  ```sql
  SET statement_timeout='20s';
  CREATE TABLE _backup_decisions_repair_20261225 AS
   SELECT d.* FROM event_merge_decisions d JOIN event_items i ON i.id=d.absorbed_id
   WHERE d.target_id='<事象 id 古い方>' AND d.undone_at IS NULL AND i.merged_into='<事象 id 分けた方>';
  UPDATE event_merge_decisions SET target_id='<事象 id 分けた方>'
   WHERE id IN (SELECT id FROM _backup_decisions_repair_20261225);
  ```
- テスト: `tests/unit/test_eventnews_merge_undo.py::test_undone_pair_is_not_replanned` (既にあれば足さない)、`tests/unit/test_data_integrity.py::test_reports_decision_whose_roots_differ`。
- 確認: 次の毎時の統合の後も 2 事象が別のまま。公開サイトの次の配信で 2 つに分かれる。
- 戻し方: 決定の印を外す (`undone_at=NULL`)。次の毎時で再び結ばれる。
- 完了の条件: 24 時間後も別のままで、点検が 0 件。
- 利用者の判断: なし (分け直しは決定済みで適用済み。04_decisions #52)。
- コミット: データの操作はコミットなし。3 は `docs: event membership changes go through undo or split`

## 作業の順
印: [D] 本番デプロイ、[W] DB 書き込み (承認)、[F] 旗や設定の変更 (承認)、[H] ホストの操作。

| 順 | 項目 | 理由 | 印 |
|---|---|---|---|
| 0 | DA-24 の残り (変更 3 と 24 時間後の確認)、DA-18 の印 | 分け直しは 12-27 に適用済み。結び直しが起きていないことを確かめる | W |
| 1 | DA-17 のデータの削除 → DA-08 | 今の誤り。小さい (束 0-5) | D W |
| 2 | DA-19、DA-20 | 配信した内容が画面に無い | D |
| 3 | DA-11 (content CT-16 と同じ配備。束 0-11) | 出典番号が別の記事を指す | D W |
| 4 | M10 の台帳とテスト | 以後の削除を台帳で追う (束 2-2) | (なし) |
| 5 | DA-04、DA-05 の指標 | 偽の警告を止める。テストが台帳を使う | D |
| 6 | DA-02、DA-05 のコード | 書き手と読み手を消す | D |
| 7 | M10 の purge、DA-13 | 台帳が入ってから | D |
| 8 | DA-01 | 判断 (a/b) の後 | D |
| 9 | M9 のヘルパ、DA-10、DA-07 | ヘルパが先 | D |
| 10 | M9 の束 A〜E (DA-15)、DA-22、DA-23 | 数字が変わるので 1 束ずつ読む | D |
| 11 | DA-12 | LM-05 のデプロイの後 | W |
| 12 | DA-06、DA-14 | 独立。DA-06 は M6 と調整 | D |
| 13 | M10 の点検 (DA-17・DA-18・DA-24 の finding) | M3 の後 | D |
| 14 | DA-09 | 判断の後 | D |
| 15 | DA-05 の DROP、DA-16 | コードが本番に出てから | W |
| 16 | DA-13 の古い dump、退避の表 | 利用者の確認の後 | H W |

`[F]` が要る項目は無い。DA-02/05 の旗の行は flags の台帳が扱う。

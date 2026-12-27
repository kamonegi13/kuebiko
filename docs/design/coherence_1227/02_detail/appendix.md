# 付録 — 共有する名前と、新しく足すものの一覧

> [全体の整合の立て直し](../README.md) の詳細設計を突き合わせた結果である。名前や引数が食い違っていた箇所は、仕組みの持ち主の定義に合わせて直してある。実装のとき、ここにある名前と違う名前を使わない。

## 1. 共有名の表

| 名前 | 定義する文書 | 使う文書 | 状態 |
|---|---|---|---|
| `src/tools/env.py` の `flag()` / `secret()` / `UnregisteredFlagError` | flags M1 | jobs, analysis, host | 直した (host HO-05 は secret() を使わない形に) |
| `config/runtime_flags.yaml` の欄 (compose_default 廃止、evidence_source, judge_cmd, requires, overridden_by) | flags M1 | jobs, analysis, surfaces | 直した (analysis の compose_default を削除、必須欄を追加)。一部の decide_by は未決 (O-4) |
| `scripts/check_flags.py [--strict] [--json] [--allow-overdue NAME ...] [--list-redundant]`、終了 0/1/2 | flags M1 | host (deploy_app) | 直した (`--allow-overdue-flags` → `--allow-overdue NAME`) |
| `scripts/gen_compose_env.py [--check]` | flags M1 | flags, jobs | 一致 |
| `JobOutcome(status, counts, reason)`、job_run_log / job_last_run の `outcome, reason, counts_json` | jobs M2 | analysis, data | 一致 |
| `health_findings` DDL、`Finding(key, severity info\|warn\|critical, title, detail)`、`Monitor`、`run_monitors` | jobs M3 | flags, models, data, host, analysis, surfaces | 直した (severity 語、key の `.`→`:`、host の独自型、analysis の署名) |
| finding key の一覧 | jobs M3 (+予約表) | 全文書 | 直した (予約表と接頭辞を追加)。host/backup の扱いは未決 (O-3) |
| `flag_drift.build_flag_findings()` | flags M1 | jobs JB-15 | 直した |
| `data/maintenance_pause.json` の書式・上限 4h・mode | host M4 | jobs JB-01/02 | 直した (`until`/12h → `until_epoch`/4h) |
| `scripts/prod_pause.sh [--max-minutes N] [--reason] [--allow-skip] [--dry-run] -- CMD` | host HO-03 | models, jobs | 直した (仮定の記述を置換) |
| `scripts/gpu_window/pause_jobs.py` (pstop.py を置換) | host | jobs | 直した |
| `scripts/deploy_app.sh` の事前確認 | host HO-14/15 | flags, jobs JB-18, data | 直した (JB-18 の `.env` 確認を追加) |
| health-status `collection.{last_success_at, age_minutes, maintenance_until}` | jobs JB-01 | host | 直した (`hourly_collect_age_minutes` → `age_minutes`)。閾値は未決 (O-1) |
| health-status `webhooks_missing` | jobs JB-18 | host (点検表に無い) | 未決 (O-2) |
| scheduler の一時停止 API | (どこにも無い) | host が仮定していた | 直した (前提を削除。toggle と印で行う) |
| health-status `model_artifacts`、`ARTIFACT_SPECS`、`models.artifact_mismatch` | models M10 | jobs | 直した (key `model.` → `models.`) |
| `provenance.py`、`llm_usage.prompt_sha/prompt_ref`、`summarize_article` | models M8 | data DA-12、jobs JB-10 | 一致 (DA-12 は LM-05 の後) |
| `config/data_registry.yaml` の書式 | data M10 | jobs, analysis, models | 直した (後から変わる表の扱いを追記) |
| 影の記録 = `shadow_events` + `SHADOW_EVENT_ALLOWLIST` | flags FL-10 | jobs, analysis | 直した (新しい名前を許可リストへ) |
| `event_roots.py` `item_roots` / `article_roots`、既存 `event_roots_by_article` | data M9 | analysis | 直した (呼び口は残ると明記) |
| `population()` と錨・重複の扱い | 関数=data M9、扱い=analysis M9(c) | data | 直した (束 E を取込時刻・重複を残すに)。brief_alert_digest は未決 (O-5) |
| `effective_tier`、`articles.importance_tier`、`event_items.best_level`、`routing_*` 4 列 | analysis M9 | surfaces (M6) | 一致 (DDL の二重指定なし)。routing_snapshot は OMITTED に (直した) |
| M6 許可木 (`src/export/*_allow.json`、`OMITTED`、`mirror_drop.json`) | surfaces | data DA-01/06/19/20、analysis AN-06/09/12 | 直した (付録 A が DA-01 の事象を全部落とす不具合を修正) |
| `useCapability` / `QueryState` / `write_policy` | surfaces M6/M7 | jobs M3, JB-13 | 直した |
| geo-rescue shadow の撤去 (producer=DA-02、段=JB-14、再判定=LM-08) | data / jobs / models | 相互 | 直した (`shadow_out`、テスト削除、作業の順) |
| severity C・triage shadow の撤去 | data DA-05 (コード・表)、flags FL-11 (登録簿) | models LM-07、surfaces SF-20 | 直した |
| `AGENTS.md` のモデル名の段落 | models LM-12 | flags FL-03 | 直した (参照に) |
| eventnews の prompt_version | models LM-05 | data DA-12 | 一致 |
| 事象の重要度が空 | data DA-08 | analysis AN-11 | 一致 |
| PIR/SIR の語 `src/pir/labels.py` | surfaces SF-17 | analysis AN-15 | 一致 |
| 未送信の運用通知 | jobs JB-16 | analysis AN-18 | 一致 |
| 配信の印の可視化 | host HO-12 | jobs JB-21 | 一致 (`surfaces.site_stale` と `site.deploy_stale` は別条件として予約表に) |
| M14 誘発の除去 (台帳 `config/inducements.yaml`、`Inducement`、再生 `scripts/replay_generation.py`、`REPLAY_STEPS`、合格の線) | inducement.md | inducement_steps.md、content / models / data / jobs / analysis の関係の行 | 第 4 回で一本化 |
| `select_excerpt` (`src/tools/excerpt.py`) | inducement_steps.md IS-03 | IS-04、IN-11 | 一致 |

## 2. 新しく足すもの

### 2.1 新しい旗

| 旗 | 既定 | state | 定義 |
|---|---|---|---|
| `LEDGER_SEED_E2` (`LEDGER_SEED_PROBE` を置換) | 1 | judging (2027-01-15) | flags FL-01 |
| `CONFIG_SEED_ALLOW_EMPTY` | 0 | final | flags FL-12 |
| `HEALTH_FINDINGS` | 0 | judging (入れた日 +14 日。後で削除) | jobs M3 |
| `DENIED_DETERMINISTIC_FILL` | shadow | shadow (入れた日 +21 日) | jobs JB-10 |
| `DEDUP_VICTIM_CONFLICT` | shadow | shadow (2027-01-15) | analysis AN-01 |
| `FOLLOWUP_EVENT` | shadow | shadow (2027-01-31) | analysis AN-04 |
| `IMPORTANCE_TIER_CONSUMERS` | '' | off | analysis AN-05 |
| `SYNTHESIS_POOL_PER_EVENT` | 0 | off | analysis AN-09b |
| `RECAP_IDENTIFIER_CHECK`, `FOCUS_NUMBER_CHECK`, `FOCUS_REPETITION_CHECK`, `SPOTLIGHT_NUMBER_CHECK`, `LEDGER_IDENTIFIER_CHECK`, `SYNTHESIS_IDENTIFIER_CHECK` | shadow | shadow (2027-01-31) | analysis AN-13 |
| `EVENTNEWS_COUNT_SUPERSEDE`, `EVENTNEWS_CAVEAT_ASOF` | shadow | shadow (2027-01-31) | content M13 (CT-03) |
| `SUMMARY_EVENT_DATE_CHECK`, `LEDGER_ESCALATION_EVIDENCE`, `ASSISTANT_ANSWER_CHECK` | shadow | shadow (2027-01-31) | content M13 |
| `CLAIM_SUPPORT_PROBE` | shadow | shadow (2027-01-31) | content CT-04 |
| `LEDGER_REFRESH_GATE` | shadow | shadow (2027-01-15) | analysis AN-21 |
| `EVENTNEWS_VETO_JUDGED_NAMES` | shadow | shadow (2027-01-31) | analysis AN-20 |

値だけ変える既存の旗: `SUMMARY_IDENTIFIER_CHECK` (AN-13 G1 = CT-06 c)、`LEDGER_SEED_CLUSTER_FILTER` (FL-08 の 8-2 で削除。CT-07 (b) の有効化は取り下げ)、`EVENTNEWS_CONFLICT_ROWS` (CT-02 は値を変えず読み手を増やす)。flags M1 は src が今読んでいる未登録の名前も登録する (新設ではない。一覧は flags.md)。

| 旗 (誘発の除去。欄の正は inducement.md M14) | 既定 | 定義 |
|---|---|---|
| `EVENTNEWS_UNKNOWNS_STATED` | 0 | IN-02 |
| `EVENTNEWS_TIMELINE_BLOCK` | 0 | IN-03 |
| `EVENTNEWS_MIXED_HINT` | 0 | IN-04 |
| `EVENTNEWS_COVERAGE_REWRITE` | 1 | IN-05 |
| `SUMMARY_ANALYST_NOTE` | 1 | IN-06 |
| `SYNTHESIS_CASE_EVIDENCE` | 0 | IN-07 |
| `SPOTLIGHT_SUMMARY_CHARS` | 300 | IN-08 |
| `LEDGER_PRIOR_ASOF` | 0 | IN-10 |
| `EVENTNEWS_BODY_EXCERPT` | 0 | IN-11 |
| `SUMMARIZER_RUBRIC_CANDIDATE` | 0 | IS-01 |
| `LEDGER_EXCERPT_MODE` | head | IS-03 |
| `EXCERPT_MODE_STEPS` | 空 | IS-04 |
| `SUMMARY_TRIM_BOUNDARY` | 空 | IS-05 |
| `TITLE_SYSTEM` | 0 | IS-07 |
| `JUDGMENT_RUBRIC_CANDIDATE` | 0 | IS-09 |
| `LEDGER_RUBRIC_CANDIDATE` | 0 | IS-10 |
| `EVENTNEWS_REWRITE_MODE` | always | IN-14 |
| `EVENTNEWS_LEAD_CONSISTENCY` | 0 | IN-15 |
| `EVENTNEWS_SPEAKER_COLUMN` | 0 | IN-17 |
| `EVENTNEWS_ISOLATED_MEMBER` | 0 | IN-18 |
| `PIR_FOCUS_JUDGE_UNJUDGED` (V08 の後) | 0 | IN-09 |
| `SUMMARY_TTP_AXIS_FILTER` | 0 | IS-01 |
| `LEDGER_IMPLICATION_GATE` | 0 | IS-10 |

repo.md は製品の旗を足さない。テストだけの環境変数 `KUEBIKO_PG_TESTS` (registry には載せず、M11 の環境変数テストの専用一覧に入れる)。
ホスト側の環境変数・設定キー (旗の登録簿の対象外または host 専用の一覧): `KUEBIKO_DOCKER_BIN`, `KUEBIKO_APP_URL`, `KUEBIKO_OLLAMA_URL`, `HEALTH_PING_URL`, `OLLAMA_CONTEXT_LENGTH_EXPECTED`, `BRIDGE_TOKEN_FILE`, `AGE_IDENTITY` (host)。flags FL-02 の文書テストの host 専用一覧に入れる。

### 2.2 新しい表・列・削除

| 種類 | 名前 | 定義 |
|---|---|---|
| 表 | `health_findings` | jobs M3 |
| 表 (今は作らない) | `situation_items` | analysis AN-09c |
| 列 | `job_run_log` / `job_last_run`: `outcome`, `reason`, `counts_json` | jobs M2 |
| 列 | `source_fetch_health`: `newest_item_at`, `items_offered`, `items_distinct`, `last_http_status` | jobs JB-08 |
| 列 | `ops_notices.attempts` | jobs JB-16 |
| 列 | `translate_attempts.model` | jobs JB-17 |
| 列 | `llm_usage.prompt_sha`, `llm_usage.prompt_ref` | models M8 |
| 列 | `event_item_versions.invalidated_at` | data DA-11 |
| 列 | `articles.importance_tier`, `event_items.best_level` | analysis AN-05 |
| 列 | `articles.routing_severity`, `routing_severity_basis`, `routing_jp`, `routing_relevant` | analysis AN-06 |
| 退避表 | `_backup_event_importance_20261227`, `_backup_stale_versions_20261227`, `_backup_gi_prompt_version_20261227`, `_backup_empty_events_20261227`, `_backup_decision_1450_20261227` | data DA-08/11/12/17/18 |
| 退避表 (適用済み) | `_backup_decisions_repair_20261225` | data DA-24 |
| 列 | `event_item_versions.source_ids` | content CT-16 |
| 列 | `event_item_versions.rows_json` | IN-07 |
| 設定ファイル | `config/inducements.yaml`、`config/prompts/summarizer_rubric_v9_ttp.yaml`、`config/prompts/ground_incremental_rubric_empty_ok.yaml` | M14・IS-01・IS-10 |
| 退避表 | `_backup_article_entities_ct05`, `_backup_articles_ct12`, `_backup_status_synthesis_ct01`, `_backup_victim_country_fill_<時刻>` (作るコミットで台帳に `expires` を登録) | content CT-05/12/01・訂正 3 |
| 設定ファイルの欄 (DB の列ではない) | `actor_aliases.yaml` の `alias_rules` | content CT-05 |
| DROP (表) | `triage_shadow`, `severity_c_shadow`, `pair_judge_v2_shadow`, `detect_ml_shadow`, `geo_rescue_shadow`, `geo_rescue_learned_shadow`, `rss_carryover`, `intent_backfill_log`, `axes_backfill_log`, `event_item_focus_log` | data DA-02/04/05/09 |
| DROP (列) | `articles.pmesii_t`, `articles.duration_seconds`, `runs.marked_read` | data DA-16 |

### 2.3 新しいスクリプト (scripts/ と data/eval/)

| スクリプト | 定義 |
|---|---|
| `scripts/check_flags.py` | flags M1 |
| `scripts/gen_compose_env.py` | flags M1 |
| `scripts/export_config_seeds.py` | flags FL-12 |
| `scripts/judge_seed_e2.py` | flags FL-01 |
| `scripts/judge_hostile_framing.py` | flags |
| `data/eval/jp_victim_floor_v2/run.py` | flags (data/eval は git 管理外) |
| `data/eval/jp_victim_floor_1128/run.py, data/eval/translate_prod_1212/judge_slots.py` | flags が参照 (ローカルの評価。repo には無い) |
| `scripts/check_prompt_parity.py` | models LM-10 |
| `scripts/restamp_pair_features.py` | models LM-09 |
| `scripts/compare_population.py` | data M9 |
| `scripts/db_migrations/20261227_drop_shadow_tables.sql` | data DA-05 |
| `scripts/db_migrations/20261227_drop_dead_columns.sql` | data DA-16 |
| `scripts/replay_denied_fill.py` | jobs JB-10 |
| `scripts/prod_pause.sh` | host HO-03 |
| `scripts/gpu_window/pause_jobs.py` | host HO-03 |
| `scripts/deploy_app.sh` | host HO-14/15 |
| `scripts/host_checks.py` | host HO-03/04 |
| `scripts/offsite_backup.sh` | host HO-01 |
| `scripts/install_offsite_backup_launchagent.sh` | host |
| `scripts/restore_rehearsal.sh` | host HO-06/07 |
| `scripts/install_ollama_env_launchagent.sh` | host |
| `scripts/ollama_env.sh` | host |
| `scripts/measure_overmerge.py` | analysis AN-03 |
| `scripts/update_standing_ci_sectors.py` | analysis AN-07 |
| `scripts/backfill_standing_ci.py` | analysis AN-07 |
| `scripts/importance_tier_diff.py` | analysis AN-05 |
| `scripts/read_content_gate_hits.py` | content M13 |
| `scripts/replay_generation.py` | inducement M14 (モジュール `src/replay/variants.py`・`src/tools/inducement_register.py`) |
| `scripts/githooks/pre-commit`, `scripts/githooks/pre-push` | repo M12 (CI は `.github/workflows/ci.yml`) |
| `scripts/correct_situation_claim.py` | content 訂正 1 |
| `scripts/content_audit_sample.py` | content 監査 |
| `scripts/content_audit_score.py` | content 監査 |
| `scripts/backfill_event_source_ids.py` | content CT-16 |

作り直す既存のスクリプト: `scripts/restore_db.sh`, `scripts/orbstack_watchdog.sh` (host)、`scripts/retro_victim_country_fill.py` (`--rule`、CT-01)、`scripts/cleanup_stale_actor_entities.py` (`--actor-id`、CT-05)、`scripts/backfill_weekly_synthesis.py` (`--period daily`、訂正 3)、`scripts/check_unpushed_private_terms.sh` (`--tree`、RP-16)、`scripts/gpu_window/detect_arms.py`・`grok_link_arms.py` (RP-01)。`scripts/archive/`・`scripts/training/` への移動 (RP-14)。

### 2.4 新しい finding key

| key | 重要度 | 定義 |
|---|---|---|
| jobs M3 の「key の一覧」の全行 (`sources.*`, `collect.*`, `brief.missing:`, `jobs.*`, `queue.*`, `delivery.*`, `notify.unsent`, `eval.*`, `flags.drift:`, `flags.overdue:`, `flags.runtime_change`, `models.*` 4 種, `analysis.*`, `data.*` 7 種, `content.*`, `surfaces.site_stale:`, `surfaces.unreachable`, `surfaces.probe_broken`, `host.webhook_missing`) | jobs.md の表 | jobs M3 (多くは既存の監視の移し替え) |
| `flags.contradiction:<NAME>` | info | flags |
| `config.seed_stale` | info | flags FL-12 |
| `models.artifact_mismatch` | warn | models |
| `data.unregistered_table` | warn | data |
| `data.backup_table_expired` | info | data |
| `data.purge_backlog` | warn | data |
| `data.purge_failed` | warn | data |
| `data.event_item_without_members` | warn | data |
| `data.merge_not_applied` | warn | data |
| `data.event_importance_empty` | warn | data |
| `data.orphan_rows` | warn | data |
| `data.shadow_queue_stale` | info | data |
| `sameness.split_suppression` | warn | analysis |
| `sameness.double_push` | info | analysis |
| `sameness.multi_situation` | info | analysis |
| `sameness.ml_llm_disagree` | info | analysis |
| `host.watchdog_stale` | warn | host |
| `host.ollama_down` | critical | host |
| `host.ollama_settings` | warn | host |
| `host.disk_low` | warn/critical | host |
| `host.checkout_drift` | warn | host |
| `host.maintenance_long` | warn | host |
| `backup.stale` | warn/critical | host |
| `backup.failed` | warn/critical | host |
| `backup.offsite_stale` | warn/critical | host |
| `backup.rehearsal_stale` | warn | host |
| `backup.rehearsal_failed` | critical | host |
| `bridge.token_unavailable` | warn | host HO-05 |
| `site.deploy_stale` | warn | host HO-12 |
| `surfaces.export_unknown_key` | warn | surfaces M6 |
| `content.gate_silent` | info | content M13 |

inducement・inducement_steps が足す finding key は無い。repo.md が足す finding key・表・列は無い (ファイルは `tests/unit/gates/` の検査・`baseline.json`・`allow/`、`docs/history/agents_md_1227.md`、`docs/open_decisions.md`)。

## 3. 同じファイル・関数を変える項目 (着地の順)

各文書の「作業の順」と明記の依存から並べた。`→` は並びで、依存が書かれていない組はどちらが先でもよい (後の方が取り込み直す)。ファイルの表は各項目の「変更」欄と仕組みの節に出るパスを機械で集めたもの。読むだけの言及が混ざることがある。文書がファイル名だけで書いていて一意に決まらないものは「略記」の行にした (実装前に場所を確かめる)。

### 3.1 必ず守る順

- RP-05/21/06 → RP-01〜03 → 他のすべてのテスト変更。
- LM-05 のデプロイ → DA-12。M8 → LM-06・LM-07・CT-09。
- FL-08 の削除 → FL-11 → M1 の 1〜5 → M1 の 6 (FL-09・FL-13・FL-03)。M1 は触るファイルが広いので、その間は同じファイルの別ブランチを作らない。
- JB-10 → CT-01 b。DA-05 のコードが本番に出る → 表の DROP。DA-02 と JB-14 は同じ配備。
- M9 のヘルパ → DA-10・DA-07・DA-15 → AN の利用側。content M13 の土台 → CT-12・CT-05・AN-13 の G。
- SF-04 → SF-03。SF-05・SF-08 → SF-09 → pre-push/CI の `test:dead`。
- script (`prod_pause.sh`・`deploy_app.sh`) ができる → AGENTS.md の停止・デプロイの文。
- `prod_pause.sh` (host M4) → M14 の再生 → IN・IS の旗の採否。M8 → IS-06。IS-03 の抜粋の関数 → IN-11・IS-04。CT-06 a・IN-12 → IN-05。DA-06 → IN-07 (a)。

### 3.2 関数・衝突の多い箇所

| 場所 | 順 |
|---|---|
| `src/eventnews/runner.py::_generate_version` | IN-01 → LM-05 → CT-16 (`source_ids`) → IN-05 → IN-14 → M8 (`record_sent`) → AN-05 → CT-03 → IN-16 → IN-18 |
| `src/pipeline/briefing.py` の拒否記事の分岐 (~l.1060) | JB-10 → CT-01 b |
| 同 要約の後処理 (`summarize_article`) | LM-01/LM-01b・LM-02 → M8 (`src/pipeline/summarize.py` へ移す) → CT-09・CT-13 (M8 の後は移した先に書く) → CT-12・CT-15。IN-06 (注記を空にする行) は CT-09 より前、IS-04 (切れ印) は最後 |
| `src/assessment/stateful.py` | RP-03 (指示文だけ) → FL-01 → AN-21 → CT-10 → FL-08 (8-2 を含む) → M1 → DA-05 → AN-05 → CT-07 a → IS-03 (抜粋の呼び手) → AN-09 |
| `src/ui/services/semantic_gates_job.py`・`semantic_gates/registry.py` | FL-08 8-1 → CT-04 |
| `src/ops/shadow_event_sink.py` | JB-10 → FL-06 → FL-08 → FL-10 → M13 (analysis の旗のイベント名も同じ行の追記。各項目のコミットで 1 行ずつ) |
| `tests/conftest.py` | M12 (RP-05/21) → M1 |
| `cti/stix/event.py`・`discrepancy_view.py` | DA-14 と CT-02 はどちらが先でもよい (別のファイル) |
| `src/eventnews/generator.py` (`build_prompt`・本文の切り方) | LM-07 (v6 の削除) と IN-02・IN-03・IN-04・IN-11 は別の行。IN の旗は 1 つずつ再生して合格順に入れる (IN-11 → IN-03 → IN-04) |
| `prompts/synthesis/ground_incremental_skeleton.j2`・台帳の rubric | RP-03 (旧 `.j2` のみ) / IN-10 → 再生は IS-03・IS-10 と同じ回で腕を分ける |
| `src/tools/model_tiers.py` `StepSpec` | FL-08 8-1 (step の削除) → M8 → IS-06 (`salvage`) → CT-04 (step の追加)。CT-04・IS-06 の順は自由 |
| `AGENTS.md` | LM-12 → FL-02 → JB-01 → その他の追記 → RP-10 → RP-11 (追記を残して縮める) |

### 3.3 ファイル別

| ファイル | 項目 (着地の順) |
|---|---|
| `AGENTS.md` | LM-12 → HO-02 → HO-01 → M12 → FL-02 → FL-03 → JB-01 → HO-03 → M11 → M3 → DA-13 → HO-14 → HO-17 → SF-03 → SF-23 → RP-14 |
| `src/ui/app.py` | HO-05 → M12 → JB-01 → FL-08 → M1 → M2 → M10 → FL-12 → DA-02 → HO-10 → SF-09 → SF-22 → JB-03 → JB-14 |
| `config/runtime_flags.yaml` | FL-01 → FL-02 → FL-05 → JB-10 → IN-05 → IN-06 → M11 → M1 → M3 → LM-06 → M10 → AN-01 → M13 → IN-07 → IN-08 → IN-02 → IS-03 → IN-11 → IN-03 → IN-04 → SF-03 → CT-07 → IS-01 → IS-04 → IS-05 → IS-07 → IS-09 → IS-10 → IN-10 |
| `src/ui/api/pages.py` | JB-01 → M6 → FL-11 → M1 → JB-08 → M10 → DA-02 → DA-05 → AN-05 → SF-04 → SF-03 → SF-20 → JB-13 |
| `src/pipeline/briefing.py` | LM-01 → JB-10 → CT-01 → IN-06 → M8 → AN-06 → AN-05 → M13 → CT-12 → CT-05 → CT-09 → IS-04 |
| `src/storage/pg_schema.py` | DA-11 → DA-04 → M8 → M2 → M3 → JB-08 → M10 → DA-05 → AN-05 → IN-07 → DA-16 |
| `docker-compose.yml` | HO-05 → FL-01 → M11 → M1 → LM-06 → M13 → HO-10 → HO-11 → SF-03 |
| `src/assessment/stateful.py` | RP-03 → FL-01 → CT-10 → FL-08 → M1 → DA-05 → AN-05 → IS-03 → CT-07 → AN-09 |
| `src/storage/repo_base.py` | DA-11 → M8 → M2 → M10 → DA-05 → AN-06 → AN-05 → DA-16 |
| `docs/changelog_flags.md` | FL-01 → FL-02 → FL-06 → M11 → M1 → M13 → RP-15 |
| `frontend/src/pages/DailyBriefPage.tsx` | DA-19 → DA-20 → SF-08 → M7 → SF-06 → SF-07 → SF-17 |
| `src/pipeline/filters.py` | FL-08 → M1 → DA-02 → DA-05 → AN-01 → AN-05 → LM-08 |
| `src/storage/schema_sql.py` | DA-11 → DA-04 → M2 → M3 → JB-08 → DA-05 → IN-07 → DA-16 |
| `src/tools/model_tiers.py` | M6 → FL-08 → M11 → M1 → M8 → IS-06 → CT-04 → LM-08 |
| `src/ui/services/fill_rate_audit.py` | M12 → IN-06 → DA-04 → FL-08 → M10 → M9 → AN-05 → IN-07 → SF-17 |
| `.env.example` | M12 → FL-02 → HO-04 → FL-08 → M11 → SF-03 |
| `src/ops/shadow_event_sink.py` | JB-10 → FL-06 → FL-08 → M1 → FL-10 → M13 |
| `src/tools/model_registry.py` | LM-12 → M5 → M12 → M1 → M8 → LM-11 |
| `src/ui/api/articles_feed.py` | JB-10 → M1 → AN-06 → AN-05 → DA-16 → SF-20 |
| `frontend/src/api/types.ts` | DA-19 → DA-20 → M6 → SF-21 → DA-01 |
| `scripts/export_mirror.py` | SF-01 → M6 → SF-13 → M7 → SF-03 |
| `src/eventnews/runner.py` | LM-05 → DA-08 → IN-01 → IN-05 → M8 → AN-02 → AN-05 → CT-03 |
| `src/pipeline/persistence.py` | JB-08 → AN-06 → AN-05 → DA-16 → SF-24 |
| `src/storage/repo_articles.py` | M10 → M9 → AN-06 → AN-05 → DA-16 |
| `src/ui/read_only_policy.py` | M12 → M1 → DA-02 → DA-05 → SF-03 |
| `src/ui/services/file_catalog.py` | LM-12 → FL-02 → M11 → LM-06 → SF-17 |
| synthesis の `render.py` (grounded) | FL-11 → M8 → LM-06 → AN-09 → DA-01 |
| `docs/deployment.md` | M5 → HO-04 → M11 → HO-17 |
| `frontend/src/App.tsx` | SF-05 → SF-08 → M7 → SF-09 |
| `frontend/src/api/pages.ts` | M6 → M3 → SF-04 → JB-13 |
| `frontend/src/pages/PirDetailPage.tsx` | SF-08 → AN-12 → M7 → SF-16 |
| `scripts/backup_loop.sh` | M5 → HO-06 → HO-08 → DA-13 |
| `src/assistant/tools.py` | AN-16 → M10 → M9 → CT-05 |
| `src/digest/pir_daily_focus.py` | IN-09 → M1 → M8 → AN-05 → SF-17 |
| `src/main.py` | M1 → FL-12 → DA-16 → JB-03 |
| `src/pipeline/orchestrator.py` | JB-18 → M1 → DA-02 → DA-05 |
| `src/pipeline/runners.py` | DA-16 → SF-17 → JB-03 → JB-13 |
| `src/scheduler/job_recovery.py` | M1 → M2 → M10 → JB-03 |
| `src/scheduler/job_registry.py` | DA-02 → JB-05 → JB-13 → JB-14 |
| `src/storage/records.py` | M12 → DA-13 → AN-06 → DA-16 |
| `src/storage/repo_dedup.py` | JB-09 → JB-08 → M10 → AN-04 |
| `src/storage/repo_knowledge.py` | M10 → M9 → AN-05 → JB-13 |
| `src/synthesis/generator.py` | M8 → M9 → AN-05 → DA-16 |
| `src/ui/api/eventnews.py` | CT-02 → IN-05 → DA-10 → AN-05 → IN-07 → DA-16 |
| `src/ui/api/spotlight.py` | LM-12 → M6 → AN-12 → SF-17 |
| `src/ui/services/eventnews_hourly_job.py` | M1 → M10 → AN-02 → AN-05 |
| `src/ui/services/severity_c_shadow_job.py` | FL-11 → M1 → M10 → DA-05 |
| `src/vocab/registry.py` | M2 → JB-08 → DA-16 → SF-16 |
| `tests/unit/test_read_only_middleware.py` | M3 → SF-03 → SF-20 → JB-13 |
| `docs/pir_system.md` | M12 → FL-02 → M11 |
| `docs/s_switch_retrain.md` | LM-01 → LM-09 → LM-10 |
| `frontend/src/api/runs.ts` | M6 → SF-04 → DA-16 |
| `frontend/src/components/nav.ts` | M12 → SF-10 → SF-09 |
| `frontend/src/components/tabs/SynthesisTab.tsx` | SF-08 → M7 → SF-09 |
| `frontend/src/components/tabs/ThreatsTab.tsx` | SF-08 → M7 → SF-07 |
| `frontend/src/pages/FlowPage.tsx` | SF-08 → M7 → SF-17 |
| `frontend/src/pages/PirEditPage.tsx` | SF-08 → M7 → SF-16 |
| `frontend/src/pages/ThreatSituationPage.tsx` | SF-05 → M7 → SF-06 |
| `frontend/src/utils/intelNav.ts` | SF-05 → SF-08 → SF-07 |
| `scripts/replay_seed_cluster_filter.py` | FL-08 → M1 → M10 |
| `scripts/restore_db.sh` | M5 → HO-07 → HO-15 |
| `src/cti/body_translator.py` | IS-02 → FL-08 → M1 → M8 |
| `src/cti/ingest_relevance.py` | CT-01 → AN-16 → CT-05 |
| `src/cti/jp_victim_floor.py` | FL-08 → M1 → AN-05 |
| `src/ops/flag_drift.py` | FL-05 → M1 → M3 |
| `src/ops/runtime_changes.py` | M1 → M3 → M10 |
| `src/pipeline/dispatch.py` | M1 → DA-16 → JB-03 |
| `src/pipeline/geo_rescue_v2.py` | M1 → DA-02 → AN-05 |
| `src/pipeline/summary.py` | LM-01 → M1 → JB-13 |
| `src/pir/compiler.py` | M8 → AN-05 → SF-16 |
| `src/pir/evaluator.py` | M9 → AN-05 → CT-05 |
| `src/prompts/registry.py` | M1 → LM-06 → FL-12 |
| `src/storage/repo_llm_usage.py` | M8 → M10 → DA-13 |
| `src/storage/repo_merge_decisions.py` | DA-11 → M10 → M9 |
| `src/storage/repo_runs.py` | M2 → M10 → DA-16 |
| `src/tools/flag_scan.py` | FL-05 → M1 → FL-04 |
| `src/tools/task_prefix.py` | FL-08 → M11 → M1 |
| `src/tools/triage_shadow.py` | M1 → DA-05 → AN-05 |
| `src/ui/api/model_tiers.py` | M1 → SF-03 → SF-17 |
| `src/ui/api/v1.py` | SF-21 → AN-05 → DA-01 |
| `src/ui/services/eventnews_merge_job.py` | FL-08 → M1 → AN-02 |
| `src/ui/services/maintenance.py` | M1 → M10 → DA-02 |
| `src/ui/services/output_drift_watch.py` | M10 → AN-05 → LM-03 |
| `src/ui/services/overview.py` | AN-16 → M9 → AN-05 |
| `src/ui/services/pipeline_runner.py` | M1 → DA-16 → JB-03 |
| `src/ui/services/semantic_gates_job.py` | FL-08 → M10 → CT-04 |
| `src/ui/services/severity_axes_job.py` | M1 → M10 → AN-05 |
| `src/ui/services/situation.py` | AN-16 → M10 → DA-16 |
| `src/ui/services/vuln_notability_query.py` | M1 → M10 → DA-10 |
| `tests/unit/test_ui_app.py` | M12 → SF-20 → JB-13 |
| `health.py` (略記) | HO-05 → M4 |
| `orchestrator.py` (文書の略記。pipeline 側か確認する) | AN-04 → DA-16 |
| `routing_rules.py` (略記) | M6 → AN-05 |
| `config/models/pair_judge_v3.json` | M10 → LM-09 |
| `config/models/pair_model.v1.bak.json` | M10 → LM-09 |
| `docs/design/per_org_record.md` | FL-08 → M1 |
| `docs/mobile-access.md` | M11 → SF-04 |
| `frontend/src/api/article.ts` | M6 → AN-06 |
| `frontend/src/api/eventnews.ts` | M6 → DA-06 |
| `frontend/src/api/pir.ts` | M6 → SF-16 |
| `frontend/src/api/spotlight.ts` | M6 → AN-12 |
| `frontend/src/components/CommandPalette.tsx` | SF-08 → M7 |
| `frontend/src/components/analysis/ArticleSituations.tsx` | M7 → SF-06 |
| `frontend/src/components/news/facets.tsx` | M9 → M7 |
| `frontend/src/components/news/useNewsViews.ts` | M7 → SF-03 |
| `frontend/src/components/tabs/LedgerView.tsx` | M7 → SF-17 |
| `frontend/src/components/tabs/OperationsTab.tsx` | M3 → JB-13 |
| `frontend/src/components/tabs/operations/TaxonomyView.tsx` | M7 → JB-13 |
| `frontend/src/hooks/useRuntimeFlags.ts` | M7 → SF-03 |
| `frontend/src/pages/ConfigPage.tsx` | M12 → M7 |
| `frontend/src/pages/PirListPage.tsx` | SF-08 → M7 |
| `frontend/src/pages/RunDetailPage.tsx` | SF-08 → M7 |
| `frontend/src/pages/actors/ActorDetail.tsx` | M7 → SF-06 |
| `frontend/src/pages/article/ArticleReadView.tsx` | AN-06 → M7 |
| `frontend/src/pages/brief/WeeklyRetrospectView.tsx` | M7 → SF-07 |
| `frontend/src/pages/config/SirDefinitionsView.tsx` | SF-08 → AN-08 |
| `frontend/src/pages/dashboard/widgets/holdings.tsx` | M6 → M7 |
| `frontend/src/pages/dashboard/widgets/overview.tsx` | SF-08 → M7 |
| `frontend/src/pages/dashboard/widgets/situational.tsx` | SF-21 → SF-08 |
| `frontend/src/pages/jobs/categories.ts` | M2 → JB-13 |
| `frontend/src/state/filters.ts` | SF-21 → SF-09 |
| `prompts/synthesis/ground_incremental.j2` | RP-03 → M8 |
| `prompts/synthesis/render_patterns.j2` | CT-01 → M8 → IN-07 |
| `prompts/synthesis/render_v9.j2` | M8 → LM-06 |
| `prompts/synthesis/status_synthesis.j2` | LM-12 → M8 |
| `pyproject.toml` | M12 → RP-14 |
| `scripts/check_unpushed_private_terms.sh` | M12 → RP-16 |
| `scripts/deploy_site.sh` | M6 → HO-12 |
| `scripts/gpu_eval_lock.sh` | FL-08 → LM-09 |
| `scripts/gpu_window/detect_arms.py` | M12 → DA-05 |
| `scripts/gpu_window/pstop.py` | JB-01 → M4 |
| `scripts/lib/deploy_lock.sh` | M5 → M4 |
| `scripts/s_switch_retrain.py` | DA-05 → LM-09 |
| `src/assessment/claim_guard.py` | CT-10 → M8 → IN-10 |
| `src/assessment/detect_decompose.py` | M1 → M8 |
| `src/assessment/ledger.py` | M1 → AN-05 |
| `src/assessment/ledger_flags.py` | FL-08 → M1 |
| `src/assessment/seed_probe.py` | FL-01 → M1 |
| `src/assessment/situation_store.py` | M10 → DA-05 |
| `src/assessment/standing.py` | AN-07 → M1 |
| `src/assessment/standing_proximity.py` | M10 → M9 |
| `src/assistant/orchestrator.py` | M8 → M13 |
| `src/cti/importance_v2.py` | AN-16 → M1 |
| `src/cti/importance_v2_inline.py` | M1 → AN-05 |
| `src/cti/ioc_llm_verifier.py` | M1 → M8 |
| `src/cti/router.py` | FL-02 → AN-05 |
| `src/cti/severity_axes.py` | M1 → M8 |
| `src/cti/stix/event.py` | CT-02 → DA-14 |
| `src/cti/translate_slots.py` | FL-08 → M1 |
| `src/digest/deep_dive_selector.py` | M8 → AN-05 → IS-05 |
| `src/digest/high_threat_digest.py` | M10 → AN-05 |
| `src/digest/llm_digest.py` | M8 → AN-05 → IS-05 |
| `src/digest/trend_aggregator.py` | M9 → AN-10 |
| `src/eventnews/event_kind.py` | M1 → M8 → IS-05 |
| `src/eventnews/stale_regen.py` | FL-06 → M1 |
| `src/local_overlay.py` | M12 → M1 |
| `src/ops/generation_inputs.py` | M1 → M8 |
| `src/pipeline/denied_body_grounding.py` | JB-10 → M8 |
| `src/pipeline/geo_rescue_cues.py` | DA-02 → CT-05 |
| `src/pipeline/geo_rescue_shadow.py` | M1 → DA-02 |
| `src/pipeline/loop_priority.py` | FL-08 → M1 |
| `src/pipeline/postprocess.py` | JB-16 → DA-16 |
| `src/pipeline/reprocess.py` | M1 → DA-16 |
| `src/pipeline/title_translation.py` | IS-02 → M1 → M8 → IS-07 |
| `src/pipeline/triage_reuse.py` | M10 → AN-05 |
| `src/pir/llm_judge.py` | M8 → IS-04 → SF-17 |
| `src/prompts/rubric_store.py` | M1 → FL-12 → IS-01 → IS-09 → IS-10 |
| `src/scheduler/scheduler.py` | M2 → JB-03 |
| `src/semantic_gates/claim_direction.py` | FL-08 → CT-04 |
| `src/semantic_gates/registry.py` | FL-08 → CT-04 |
| `src/spotlight/generator.py` | M8 → IN-08 → CT-14 |
| `src/spotlight/tail_gate.py` | FL-08 → M1 |
| `src/storage/repo_actor_profile.py` | M10 → M9 |
| `src/storage/repo_event_edge_records.py` | M10 → M9 |
| `src/storage/repo_eventnews.py` | DA-11 → M10 |
| `src/storage/repo_geo_rescue_learned.py` | M10 → DA-02 |
| `src/storage/repo_geo_rescue_shadow.py` | M10 → DA-02 |
| `src/storage/repo_importance_v2.py` | M10 → AN-05 |
| `src/storage/repo_judgment_attrs.py` | DA-10 → CT-05 |
| `src/storage/repo_ops_notices.py` | JB-16 → M10 |
| `src/storage/repo_pair_judge_v2.py` | M10 → DA-05 |
| `src/storage/repo_severity_axes.py` | M10 → AN-05 |
| `src/storage/repo_severity_c_shadow.py` | M10 → DA-05 |
| `src/storage/repo_synthesis.py` | M10 → M9 |
| `src/storage/repo_triage_shadow.py` | M10 → DA-05 |
| `src/storage/row_mappers.py` | AN-06 → DA-16 |
| `src/synthesis/grounded/detect_features.py` | AN-16 → AN-05 |
| `src/synthesis/grounded/detect_ml.py` | M1 → AN-05 |
| `src/synthesis/grounded/overall_render.py` | M1 → M8 |
| `src/synthesis/grounded/passes.py` | M8 → LM-06 → IS-03 |
| `src/synthesis/grounded/pattern_render.py` | CT-01 → M8 |
| `src/synthesis/grounded/patterns.py` | CT-01 → CT-05 |
| `src/synthesis/grounded/pipeline.py` | M1 → AN-05 → IS-03 |
| `src/synthesis/grounded/slot_render.py` | M8 → LM-06 |
| `src/tools/article_triage.py` | FL-02 → M8 → IS-04 |
| `src/tools/content_extractor.py` | M12 → M1 |
| `src/tools/decision_probe.py` | M8 → M10 |
| `src/tools/direct_rss_source.py` | JB-06 → JB-07 |
| `src/tools/discord_publisher.py` | JB-10 → AN-05 |
| `src/tools/host_watchdog_files.py` | M4 → M1 |
| `src/tools/llm_client.py` | M1 → M8 → IS-06 |
| `src/tools/local_usage.py` | M1 → M8 |
| `src/tools/n20_flags.py` | FL-07 → M1 |
| `src/tools/probe_format.py` | M1 → CT-04 |
| `src/ui/api/channels.py` | M6 → M1 |
| `src/ui/api/config_history.py` | M6 → SF-17 |
| `src/ui/api/grok_session.py` | M6 → HO-10 |
| `src/ui/api/jobs.py` | M6 → M2 |
| `src/ui/api/news_views.py` | M6 → SF-03 |
| `src/ui/api/pir.py` | M6 → SF-17 |
| `src/ui/api/prompt_blocks.py` | M6 → LM-10 |
| `src/ui/api/prompt_rubric.py` | M6 → M8 |
| `src/ui/api/public_news.py` | CT-02 → IN-05 → AN-05 → IN-07 |
| `src/ui/api/runs.py` | SF-04 → DA-16 |
| `src/ui/api/situations.py` | M10 → AN-09 |
| `src/ui/api/sources.py` | M6 → M1 |
| `src/ui/services/eventnews_merge_flags.py` | FL-08 → M1 |
| `src/ui/services/geo_cyber_map.py` | AN-05 → DA-16 |
| `src/ui/services/geo_rescue_shadow_job.py` | DA-02 → JB-14 |
| `src/ui/services/importance_v2_job.py` | M1 → AN-05 |
| `src/ui/services/jp_ci_board.py` | M1 → M10 |
| `src/ui/services/kev_rederive_job.py` | M10 → AN-05 |
| `src/ui/services/one_path_live.py` | FL-08 → M1 |
| `src/ui/services/ops_notify.py` | M1 → JB-16 |
| `src/ui/services/recent_merge_sample.py` | M1 → M10 |
| `src/ui/services/source_health.py` | M4 → M10 |
| `src/ui/services/standing_posture.py` | M10 → M9 |
| `tests/conftest.py` | M12 → M1 |
| `tests/unit/test_geo_rescue_shadow.py` | DA-02 → JB-14 |
| `tests/unit/test_mirror_anonymous_export.py` | M6 → SF-03 |
| `tests/unit/test_remote_write_policy.py` | SF-03 → JB-13 |

| `src/eventnews/generator.py` | IN-02 → IN-11 → IN-03 → IN-04 |
| `prompts/eventnews/refine_v9_slim.j2` | IN-02 → IN-03 → IN-04 |
| `src/eventnews/discrepancy_check.py` | IN-01 → LM-07 |
| `src/tools/excerpt.py` | IS-03 → IN-11 → IS-04 |
| `src/cti/judgment_classifier.py` | IS-04 → IS-09 |
| `src/tools/identifier_match.py` | CT-06 → IN-12 |

### 3.4 第 5 回で加わった項目の並び

| ファイル | 項目 (着地の順) |
|---|---|
| `src/ui/services/fill_rate_audit.py` | RP-23 → JB-23 (別の原因。同じ配備でよい) → 以降は 8.3 の順 |
| `src/assessment/stateful.py`・`src/synthesis/auto_trigger.py` | AN-21 を分析の段の最初に。IS-03・IS-10・IN-10 の再生は AN-21 の有効化の後の更新を標本にする |
| `src/eventnews/citation_order.py` (新)・`event_item_versions`・`src/ui/api/public_news.py`・`src/ui/api/eventnews.py`・`src/cti/stix/event.py` | DA-11 と CT-16 は同じ配備。CT-02 → DA-14 → CT-16 → IN-16。IN-18 は CT-16 の後。SF-31 は SF-24 の後で、CT-16 とは別の欄 |
| `src/eventnews/identity/focus.py`・`ui/services/eventnews_focus_job.py`・`eventnews_merge_job.py`・`one_path_live.py` | FL-08 → M1 → FL-14 → AN-20 |
| `docker-compose.yml` | FL-15 の 1 (readonly の旗) は M1 の前。HO-19 (DB パスワードの既定値を外す) は M5 の控えの後。SF-03 の前に FL-15 |
| `src/ui/app.py`・`scripts/claude_code_bridge.py` | HO-18 (Host の確認) は次のデプロイ。HO-20 (bridge の引数) と HO-05 は同じ script |
| `src/sources/ransomware_live.py` | JB-22 (M2 手順 5 と同じ配備) |
| `src/ui/services/eventnews_hourly_job.py`・`src/ui/api/deep_dives.py`・`src/storage/repo_knowledge.py` | M9 のヘルパ → DA-22・DA-23 |
| `src/ui/api/articles_feed.py`・`HistoryPage.tsx`・`digest/high_threat_digest.py`・`discord_brief.py` | SF-29 は単独で先に。SF-34 は公開面の配信だけで先に |
| `src/content_gates/`・`src/digest/pir_daily_focus.py` | IN-09 は V08 の合格の後 |
| `scripts/export_mirror.py` | SF-34 → SF-32・SF-30 (M6 の後) |


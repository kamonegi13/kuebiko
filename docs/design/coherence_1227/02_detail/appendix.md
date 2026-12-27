# 付録 — 共有する名前と、新しく足すものの一覧

> [全体の整合の立て直し](../README.md) の詳細設計を突き合わせた結果である。名前や引数が食い違っていた箇所は、仕組みの持ち主の定義に合わせて直してある。実装のとき、ここにある名前と違う名前を使わない。

## 1. 共有名の表

| 名前 | 定義する文書 | 使う文書 | 状態 |
|---|---|---|---|
| `src/tools/env.py` の `flag()` / `secret()` / `UnregisteredFlagError` | flags M1 | jobs, analysis, host | 直した (host HO-05 は secret() を使わない形に) |
| `config/runtime_flags.yaml` の欄 (compose_default 廃止、evidence_source, judge_cmd, requires, overridden_by) | flags M1 | jobs, analysis, surfaces | 直した (analysis の compose_default を削除、必須欄を追加)。decide_by の決め方は 03_procedure.md §1.6 で決着 |
| `scripts/check_flags.py [--strict] [--json] [--allow-overdue NAME ...] [--list-redundant]`、終了 0/1/2 | flags M1 | host (deploy_app) | 直した (`--allow-overdue-flags` → `--allow-overdue NAME`) |
| `scripts/gen_compose_env.py [--check]` | flags M1 | flags, jobs | 一致 |
| `JobOutcome(status, counts, reason)`、job_run_log / job_last_run の `outcome, reason, counts_json` | jobs M2 | analysis, data | 一致 |
| `health_findings` DDL、`Finding(key, severity info\|warn\|critical, title, detail)`、`Monitor`、`run_monitors` | jobs M3 | flags, models, data, host, analysis, surfaces | 直した (severity 語、key の `.`→`:`、host の独自型、analysis の署名) |
| finding key の一覧 | jobs M3 (+予約表) | 全文書 | 直した (予約表と接頭辞を追加)。`host.*`・`backup.*` はホストが通知し、M3 の heartbeat の本文・段上げからは除く (画面と API には出す)。例外は `host.webhook_missing` |
| `flag_drift.build_flag_findings()` | flags M1 | jobs JB-15 | 直した |
| `data/maintenance_pause.json` の書式・上限 4h・mode | host M4 | jobs JB-01/02 | 直した (`until`/12h → `until_epoch`/4h) |
| `scripts/prod_pause.sh [--max-minutes N] [--reason] [--allow-skip] [--dry-run] -- CMD` | host HO-03 | models, jobs | 直した (仮定の記述を置換) |
| `scripts/gpu_window/pause_jobs.py` (pstop.py を置換) | host | jobs | 直した |
| `scripts/deploy_app.sh` の事前確認 | host HO-14/15 | flags, jobs JB-18, data | 直した (JB-18 の `.env` 確認を追加) |
| health-status `collection.{last_success_at, age_minutes, maintenance_until}` | jobs JB-01 | host | 直した (`hourly_collect_age_minutes` → `age_minutes`)。しきい値は 240 分 (2 回連続) |
| health-status `webhooks_missing` | jobs JB-18 | host 点検 5b `webhooks` | 決着: 1 回で ops へ直接通知。欄が無ければ unknown |
| scheduler の一時停止 API | (どこにも無い) | host が仮定していた | 直した (前提を削除。toggle と印で行う) |
| health-status `model_artifacts`、`ARTIFACT_SPECS`、`models.artifact_mismatch` | models M10 | jobs | 直した (key `model.` → `models.`) |
| `provenance.py`、`llm_usage.prompt_sha/prompt_ref`、`summarize_article` | models M8 | data DA-12、jobs JB-10 | 一致 (DA-12 は LM-05 の後) |
| `config/data_registry.yaml` の書式 | data M10 | jobs, analysis, models | 直した (後から変わる表の扱いを追記) |
| 影の記録 = `shadow_events` + `SHADOW_EVENT_ALLOWLIST` | flags FL-10 | jobs, analysis | 直した (新しい名前を許可リストへ) |
| `event_roots.py` `item_roots` / `article_roots`、既存 `event_roots_by_article` | data M9 | analysis | 直した (呼び口は残ると明記) |
| `population()` と錨・重複の扱い | 関数=data M9、扱い=analysis M9(c) | data | 直した (束 E を取込時刻・重複を残すに)。brief_alert_digest は取込時刻のまま (04_decisions.md §2) |
| `effective_tier`、`articles.importance_tier`、`event_items.best_level`、`routing_*` 4 列 | analysis M9 | surfaces (M6) | 一致 (DDL の二重指定なし)。routing_snapshot は OMITTED に (直した) |
| M6 許可木 (`src/export/*_allow.json`、`OMITTED`、`mirror_drop.json`) | surfaces | data DA-01/06/19/20、analysis AN-06/09/12 | 直した (付録 A が DA-01 の事象を全部落とす不具合を修正) |
| `useCapability` / `QueryState` / `write_policy` | surfaces M6/M7 | jobs M3, JB-13 | 直した |
| geo-rescue shadow の撤去 (producer=DA-02、段=JB-14、再判定=LM-08) | data / jobs / models | 相互 | 直した (`shadow_out`、テスト削除、作業の順) |
| severity C・triage shadow の撤去 | flags FL-11 (登録簿と `severity_c_shadow_job.py`、束 1-6)、data DA-05 (残りのコードと表、束 2-2・5-1) | models LM-07、surfaces SF-20 | 直した |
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
| `EVENTNEWS_UNKNOWNS_STATED` (値 0・gate・1) | 0 | IN-02 |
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
| 退避表 | `_backup_body_ja_ct15`, `_backup_articles_ct05`, `_backup_event_importance_20261227`, `_backup_stale_versions_20261227`, `_backup_gi_prompt_version_20261227`, `_backup_empty_events_20261227`, `_backup_decision_mismatch_20261227` | data DA-08/11/12/17/18 |
| 退避表 (適用済み) | `_backup_decisions_repair_20261225` | data DA-24 |
| 列 | `event_item_versions.source_ids` | content CT-16 |
| 列 | `event_item_versions.rows_json` | IN-07 |
| 設定ファイル | `config/inducements.yaml`、`config/prompts/summarizer_rubric_v9_ttp.yaml` | M14・IS-01 |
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
| `scripts/update_standing_ci_sectors.py` | analysis AN-07 |
| `scripts/backfill_standing_ci.py` | analysis AN-07 |
| `scripts/importance_tier_diff.py` | analysis AN-05 |
| `scripts/read_content_gate_hits.py` | content M13 |
| `scripts/replay_generation.py` | inducement M14 (モジュール `src/replay/variants.py`・`src/tools/inducement_register.py`) |
| `scripts/githooks/pre-commit`, `scripts/githooks/pre-push` | repo M12 (CI は `.github/workflows/ci.yml`) |
| `scripts/correct_situation_claim.py` | content 訂正 1 |
| `scripts/retro_body_ja_loop.py` | content CT-15 |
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

inducement.md が足す finding key は無い。inducement_steps.md は次の 1 つを足す: `content.default_value_share:<field>` (info、IS-12)。repo.md が足す finding key・表・列は無い (ファイルは `tests/unit/gates/` の検査・`baseline.json`・`allow/`、`docs/history/agents_md_1227.md`、`docs/open_decisions.md`)。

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
- 停止の手段 (束 1-3 の前は `pstop.py`、後は `prod_pause.sh`) → M14 の再生 → IN・IS の旗の採否。M14 の仕組みは束 4-10 の先頭。M8 → IS-06。IS-03 の抜粋の関数 → IN-11・IS-04。CT-06 a・IN-12 → IN-05。DA-06 → IN-07 (a)。

### 3.2 関数・衝突の多い箇所

| 場所 | 順 |
|---|---|
| `src/eventnews/runner.py::_generate_version` | LM-05 (0-5) → IN-01 (0-10) → CT-16 (`source_ids`、0-11) → M8 (`record_sent`、3-1) → AN-05 (3-6) → CT-03 (記録、4-2) → IN-05・IN-14・IN-16・IN-18 の記録 (4-7) |
| `src/pipeline/briefing.py` の拒否記事の分岐 (~l.1060) | JB-10 → CT-01 b |
| 同 要約の後処理 (`summarize_article`) | M8 の移行 1 (来歴の包み) → LM-02・LM-01b (M8 の 5。`src/pipeline/summarize.py` へ移す) → LM-01 の対策 → CT-12・CT-09 (移した先に書く)。CT-13 (0-5) と IN-06 (0-10、注記を空にする行) は M8 より前に今の場所へ書き、M8 が一緒に移す。CT-15 は `body_translator.py` (別のファイル)。IS-04 (切れ印) は最後 |
| `src/assessment/stateful.py` | RP-03 (指示文だけ、0-0) → FL-01 → CT-10 (0-5) → FL-08 (8-2 を含む、1-6) → M1 (2-1) → DA-05 (2-2) → AN-21 (3-0) → AN-09 (3-5) → AN-05 (3-6) → CT-07 a (4-2) → IS-03 (抜粋の呼び手、4-12)。AN-21 の記録だけを前倒しするときは CT-10 の後 |
| `src/ui/services/semantic_gates_job.py`・`semantic_gates/registry.py` | FL-08 8-1 → CT-04 |
| `src/ops/shadow_event_sink.py` | JB-10 → FL-06 → FL-08 → FL-10 → M13 (analysis の旗のイベント名も同じ行の追記。各項目のコミットで 1 行ずつ) |
| `tests/conftest.py` | M12 (RP-05/21) → M1 |
| `cti/stix/event.py`・`discrepancy_view.py` | DA-14 と CT-02 はどちらが先でもよい (別のファイル) |
| `src/eventnews/generator.py` (`build_prompt`・本文の切り方) | LM-07 (v6 の削除) と IN-02・IN-03・IN-04・IN-11 は別の行。IN の旗は 1 つずつ再生して合格順に入れる (IN-11 → IN-03 → IN-04) |
| `prompts/synthesis/ground_incremental_skeleton.j2`・台帳の rubric | RP-03 (旧 `.j2` のみ) / IN-10 → 再生は IS-03 と同じ回で腕を分ける (IS-10 は指示の文を変えない) |
| `src/tools/model_tiers.py` `StepSpec` | FL-08 8-1 (step の削除) → M8 → IS-06 (`salvage`) → CT-04 (step の追加)。CT-04・IS-06 の順は自由 |
| `AGENTS.md` | FL-02・JB-01 → 段 1 までの追記 → RP-10 (LM-12 の 2 を含む) → RP-11 (追記を残して縮める)。1-8 より後の束の追記は、縮めた後の節に入れる |

### 3.3 ファイル別

並びは [03_procedure.md](../03_procedure.md) の束の順から作り直した (12-27)。03_procedure.md と [05_worklist.md](../05_worklist.md) は 12-27 に一致させた。**食い違うときの順は 05_worklist.md に従う**。括弧は束。1 つの項目が 2 つの束に分かれるときは、先の束を書いた。M9 は 3-3 (監視) と 3-4 (ヘルパ)、M7 は 0-12 (`QueryState`) と 2-5 に分かれる。同じ束の中は書いた順。

| ファイル | 項目 (着地の順) |
|---|---|
| `AGENTS.md` | M12 (0-0) → FL-02 (0-4) → JB-01 (0-4) → FL-03 (0-5) → HO-02 (0-7) → HO-01 (1-2) → HO-03 (1-3) → HO-14 (1-3) → M3 (1-5) → LM-12 の 2 (1-8、RP-10 と同じコミット) → DA-13 (2-2) → SF-03 (2-6) → SF-23 (2-6) → M11 (2-7) → HO-17 (5-2) → RP-14 (5-3) |
| `src/ui/app.py` | M12 (0-0) → JB-01 (0-4) → M2 (1-5) → FL-08 (1-6) → M1 (2-1) → FL-12 (2-1) → M10 (2-2) → DA-02 (2-2) → JB-14 (2-2) → SF-09 (2-7) → JB-03 (4-4) → HO-05 (4-5) → HO-10 (4-5) → SF-22 (5-4) |
| `config/runtime_flags.yaml` | FL-02 (0-4) → FL-01 (0-5) → JB-10 (0-8) → IN-06 (0-10) → FL-05 (1-5) → M3 (1-5) → M1 (2-1) → M10 (2-2) → SF-03 (2-6) → M11 (2-7) → LM-06 (3-1) → AN-01 (3-5) → M13 (4-2) → CT-07 (4-2) → IN-05 (4-7) → IN-07 (4-7) → IN-08 (4-7) → IN-02 (4-12) → IS-03 (4-12) → IN-11 (4-12) → IN-03 (4-12) → IN-04 (4-12) → IS-01 (4-12) → IS-04 (4-12) → IS-05 (4-12) → IS-07 (4-12) → IS-10 (4-12) → IN-10 (4-12) |
| `src/ui/api/pages.py` | JB-01 (0-4) → FL-11 (1-6) → M1 (2-1) → M10 (2-2) → DA-02 (2-2) → DA-05 (2-2) → M6 (2-4) → SF-04 (2-6) → SF-03 (2-6) → AN-05 (3-6) → JB-08 (4-1) → JB-13 (4-4) → SF-20 (5-4) |
| `src/pipeline/briefing.py` | CT-01 (0-5) → LM-01 (0-8) → JB-10 (0-8) → IN-06 (0-10) → M8 (3-1) → AN-06 (3-3) → AN-05 (3-6) → M13 (4-2) → CT-12 (4-2) → CT-05 (4-2) → CT-09 (4-2) → IS-04 (4-12) |
| `src/storage/pg_schema.py` | DA-11 (0-11) → M2 (1-5) → M3 (1-5) → M10 (2-2) → DA-04 (2-2) → DA-05 (2-2) → M8 (3-1) → DA-16 (3-4) → AN-05 (3-6) → JB-08 (4-1) → IN-07 (4-7) |
| `docker-compose.yml` | FL-01 (0-5) → M1 (2-1) → SF-03 (2-6) → M11 (2-7) → LM-06 (3-1) → M13 (4-2) → HO-05 (4-5) → HO-10 (4-5) → HO-11 (4-5) |
| `src/assessment/stateful.py` | RP-03 (0-0) → FL-01 (0-5) → CT-10 (0-5) → FL-08 (1-6) → M1 (2-1) → DA-05 (2-2) → AN-21 (3-0) → AN-09 (3-5) → AN-05 (3-6) → CT-07 (4-2) → IS-03 (4-12) |
| `src/storage/repo_base.py` | DA-11 (0-11) → M2 (1-5) → M10 (2-2) → DA-05 (2-2) → M8 (3-1) → AN-06 (3-3) → DA-16 (3-4) → AN-05 (3-6) |
| `docs/changelog_flags.md` | FL-02 (0-4) → FL-01 (0-5) → FL-06 (1-6) → RP-15 (1-8) → M1 (2-1) → M11 (2-7) → M13 (4-2) |
| `frontend/src/pages/DailyBriefPage.tsx` | DA-19 (1-7) → DA-20 (1-7) → SF-08 (2-5) → M7 (2-5) → SF-06 (2-5) → SF-07 (2-5) → SF-17 (5-4) |
| `src/pipeline/filters.py` | FL-08 (1-6) → M1 (2-1) → DA-02 (2-2) → DA-05 (2-2) → LM-08 (2-2) → AN-01 (3-5) → AN-05 (3-6) |
| `src/storage/schema_sql.py` | DA-11 (0-11) → M2 (1-5) → M3 (1-5) → DA-04 (2-2) → DA-05 (2-2) → DA-16 (3-4) → JB-08 (4-1) → IN-07 (4-7) |
| `src/tools/model_tiers.py` | FL-08 (1-6) → M1 (2-1) → LM-08 (2-2) → M6 (2-4) → M11 (2-7) → M8 (3-1) → CT-04 (4-2) → IS-06 (4-7) |
| `src/ui/services/fill_rate_audit.py` | M12 (0-0) → RP-23 (0-0) → JB-23 (0-5) → IN-06 (0-10) → FL-08 (1-6) → M10 (2-2) → DA-04 (2-2) → M9 (3-4) → AN-05 (3-6) → IN-07 (4-7) → SF-17 (5-4) |
| `.env.example` | M12 (0-0) → FL-02 (0-4) → HO-04 (1-3) → FL-08 (1-6) → SF-03 (2-6) → M11 (2-7) |
| `src/ops/shadow_event_sink.py` | JB-10 (0-8) → FL-06 (1-6) → FL-08 (1-6) → M1 (2-1) → FL-10 (2-1) → M13 (4-2) |
| `src/tools/model_registry.py` | M12 (0-0) → LM-12 (0-3) → M5 (1-2) → M1 (2-1) → M8 (3-1) → LM-11 (5-4) |
| `src/ui/api/articles_feed.py` | JB-10 (0-8) → M1 (2-1) → AN-06 (3-3) → DA-16 (3-4) → AN-05 (3-6) → SF-20 (5-4) |
| `frontend/src/api/types.ts` | DA-19 (1-7) → DA-20 (1-7) → M6 (2-4) → SF-21 (2-4) → DA-01 (3-7) |
| `scripts/export_mirror.py` | SF-01 (0-2) → SF-34 (0-11) → SF-13 (0-12) → M6 (2-4) → M7 (2-5) → SF-03 (2-6) |
| `src/eventnews/runner.py` | LM-05 (0-5) → DA-08 (0-5) → IN-01 (0-10) → CT-16 (0-11) → M8 (3-1) → AN-05 (3-6) → CT-03 (4-2) → IN-05 (4-7) → IN-14 (4-7) → IN-16 (4-7) → IN-18 (4-7) |
| `src/pipeline/persistence.py` | AN-06 (3-3) → DA-16 (3-4) → AN-05 (3-6) → JB-08 (4-1) → SF-24 (5-4) |
| `src/storage/repo_articles.py` | M10 (2-2) → AN-06 (3-3) → M9 (3-4) → DA-16 (3-4) → AN-05 (3-6) |
| `src/ui/read_only_policy.py` | M12 (0-0) → M1 (2-1) → DA-02 (2-2) → DA-05 (2-2) → SF-03 (2-6) |
| `src/ui/services/file_catalog.py` | FL-02 (0-4) → M11 (2-7) → LM-06 (3-1) → LM-12 (5-2) → SF-17 (5-4) |
| synthesis の `render.py` (grounded) | FL-11 (1-6) → M8 (3-1) → LM-06 (3-1) → AN-09 (3-5) → DA-01 (3-7) |
| `docs/deployment.md` | M5 (1-2) → HO-04 (1-3) → M11 (2-7) → HO-17 (5-2) |
| `frontend/src/App.tsx` | SF-05 (2-5) → SF-08 (2-5) → M7 (2-5) → SF-09 (2-7) |
| `frontend/src/api/pages.ts` | M3 (1-5) → M6 (2-4) → SF-04 (2-6) → JB-13 (4-4) |
| `frontend/src/pages/PirDetailPage.tsx` | SF-08 (2-5) → M7 (2-5) → AN-12 (3-3) → SF-16 (5-4) |
| `scripts/backup_loop.sh` | M5 (1-2) → HO-06 (1-2) → HO-08 (1-2) → DA-13 (2-2) |
| `src/assistant/tools.py` | M10 (2-2) → AN-16 (3-2) → M9 (3-4) → CT-05 (4-2) |
| `src/digest/pir_daily_focus.py` | M1 (2-1) → M8 (3-1) → AN-05 (3-6) → IN-09 (4-12) → SF-17 (5-4) |
| `src/main.py` | M1 (2-1) → FL-12 (2-1) → DA-16 (3-4) → JB-03 (4-4) |
| `src/pipeline/orchestrator.py` | JB-18 (1-4) → M1 (2-1) → DA-02 (2-2) → DA-05 (2-2) |
| `src/pipeline/runners.py` | DA-16 (3-4) → JB-03 (4-4) → JB-13 (4-4) → SF-17 (5-4) |
| `src/scheduler/job_recovery.py` | M2 (1-5) → M1 (2-1) → M10 (2-2) → JB-03 (4-4) |
| `src/scheduler/job_registry.py` | DA-02 (2-2) → JB-14 (2-2) → JB-05 (4-4) → JB-13 (4-4) |
| `src/storage/records.py` | M12 (0-0) → DA-13 (2-2) → AN-06 (3-3) → DA-16 (3-4) |
| `src/storage/repo_dedup.py` | JB-09 (1-5) → M10 (2-2) → AN-04 (3-5) → JB-08 (4-1) |
| `src/storage/repo_knowledge.py` | M10 (2-2) → M9 (3-4) → AN-05 (3-6) → JB-13 (4-4) |
| `src/synthesis/generator.py` | M8 (3-1) → M9 (3-4) → DA-16 (3-4) → AN-05 (3-6) |
| `src/ui/api/eventnews.py` | CT-02 (0-5) → CT-16 (0-11) → DA-10 (3-4) → DA-16 (3-4) → AN-05 (3-6) → IN-05 (4-7) → IN-07 (4-7) |
| `src/ui/api/spotlight.py` | M6 (2-4) → AN-12 (3-3) → LM-12 (5-2) → SF-17 (5-4) |
| `src/ui/services/eventnews_hourly_job.py` | M1 (2-1) → M10 (2-2) → AN-05 (3-6) |
| `src/ui/services/severity_c_shadow_job.py` | FL-11 (1-6) でファイルごと消える |
| `src/vocab/registry.py` | M2 (1-5) → DA-16 (3-4) → JB-08 (4-1) → SF-16 (5-4) |
| `tests/unit/test_read_only_middleware.py` | M3 (1-5) → SF-03 (2-6) → JB-13 (4-4) → SF-20 (5-4) |
| `docs/pir_system.md` | M12 (0-0) → FL-02 (0-4) → M11 (2-7) |
| `docs/s_switch_retrain.md` | LM-01 (0-8) → LM-09 (2-3) → LM-10 (4-7) |
| `frontend/src/api/runs.ts` | M6 (2-4) → SF-04 (2-6) → DA-16 (3-4) |
| `frontend/src/components/nav.ts` | M12 (0-0) → SF-10 (2-5) → SF-09 (2-7) |
| `frontend/src/components/tabs/SynthesisTab.tsx` | SF-08 (2-5) → M7 (2-5) → SF-09 (2-7) |
| `frontend/src/components/tabs/ThreatsTab.tsx` | SF-08 (2-5) → M7 (2-5) → SF-07 (2-5) |
| `frontend/src/pages/FlowPage.tsx` | SF-08 (2-5) → M7 (2-5) → SF-17 (5-4) |
| `frontend/src/pages/PirEditPage.tsx` | SF-08 (2-5) → M7 (2-5) → SF-16 (5-4) |
| `frontend/src/pages/ThreatSituationPage.tsx` | SF-05 (2-5) → M7 (2-5) → SF-06 (2-5) |
| `frontend/src/utils/intelNav.ts` | SF-05 (2-5) → SF-08 (2-5) → SF-07 (2-5) |
| `scripts/replay_seed_cluster_filter.py` | FL-08 (1-6) → M1 (2-1) → M10 (2-2) |
| `scripts/restore_db.sh` | M5 (1-2) → HO-07 (1-2) → HO-15 (1-3) |
| `src/cti/body_translator.py` | CT-15 (0-5) → IS-02 (0-10) → FL-08 (1-6) → M1 (2-1) → M8 (3-1) |
| `src/cti/ingest_relevance.py` | CT-01 (0-5) → AN-16 (3-2) → CT-05 (4-2) |
| `src/cti/jp_victim_floor.py` | FL-08 (1-6) → M1 (2-1) → AN-05 (3-6) |
| `src/ops/flag_drift.py` | FL-05 (1-5) → M3 (1-5) → M1 (2-1) |
| `src/ops/runtime_changes.py` | M3 (1-5) → M1 (2-1) → M10 (2-2) |
| `src/pipeline/dispatch.py` | M1 (2-1) → DA-16 (3-4) → JB-03 (4-4) |
| `src/pipeline/geo_rescue_v2.py` | M1 (2-1) → DA-02 (2-2) → AN-05 (3-6) |
| `src/pipeline/summary.py` | LM-01 (0-8) → M1 (2-1) → JB-13 (4-4) |
| `src/pir/compiler.py` | M8 (3-1) → AN-05 (3-6) → SF-16 (5-4) |
| `src/pir/evaluator.py` | M9 (3-4) → AN-05 (3-6) → CT-05 (4-2) |
| `src/prompts/registry.py` | M1 (2-1) → FL-12 (2-1) → LM-06 (3-1) |
| `src/storage/repo_llm_usage.py` | M10 (2-2) → DA-13 (2-2) → M8 (3-1) |
| `src/storage/repo_merge_decisions.py` | DA-11 (0-11) → M10 (2-2) → M9 (3-4) |
| `src/storage/repo_runs.py` | M2 (1-5) → M10 (2-2) → DA-16 (3-4) |
| `src/tools/flag_scan.py` | FL-05 (1-5) → M1 (2-1) → FL-04 (2-1) |
| `src/tools/task_prefix.py` | FL-08 (1-6) → M1 (2-1) → M11 (2-7) |
| `src/tools/triage_shadow.py` | M1 (2-1) → DA-05 (2-2) → AN-05 (3-6) |
| `src/ui/api/model_tiers.py` | M1 (2-1) → SF-03 (2-6) → SF-17 (5-4) |
| `src/ui/api/v1.py` | SF-21 (2-4) → AN-05 (3-6) → DA-01 (3-7) |
| `src/ui/services/eventnews_merge_job.py` | FL-08 (1-6) → M1 (2-1) → AN-20 (3-5) |
| `src/ui/services/maintenance.py` | M1 (2-1) → M10 (2-2) → DA-02 (2-2) |
| `src/ui/services/output_drift_watch.py` | M10 (2-2) → AN-05 (3-6) → LM-03 (5-4) |
| `src/ui/services/overview.py` | AN-16 (3-2) → M9 (3-4) → AN-05 (3-6) |
| `src/ui/services/pipeline_runner.py` | M1 (2-1) → DA-16 (3-4) → JB-03 (4-4) |
| `src/ui/services/semantic_gates_job.py` | FL-08 (1-6) → M10 (2-2) → CT-04 (4-2) |
| `src/ui/services/severity_axes_job.py` | M1 (2-1) → M10 (2-2) → AN-05 (3-6) |
| `src/ui/services/situation.py` | M10 (2-2) → AN-16 (3-2) → DA-16 (3-4) |
| `src/ui/services/vuln_notability_query.py` | M1 (2-1) → M10 (2-2) → DA-10 (3-4) |
| `tests/unit/test_ui_app.py` | M12 (0-0) → JB-13 (4-4) → SF-20 (5-4) |
| `health.py` (略記) | M4 (1-3) → HO-05 (4-5) |
| `orchestrator.py` (文書の略記。pipeline 側か確認する) | DA-16 (3-4) → AN-04 (3-5) |
| `routing_rules.py` (略記) | M6 (2-4) → AN-05 (3-6) |
| `config/models/pair_judge_v3.json` | M10 (2-2) → LM-09 (2-3) |
| `config/models/pair_model.v1.bak.json` | M10 (2-2) → LM-09 (2-3) |
| `docs/design/per_org_record.md` | FL-08 (1-6) → M1 (2-1) |
| `docs/mobile-access.md` | SF-04 (2-6) → M11 (2-7) |
| `frontend/src/api/article.ts` | M6 (2-4) → AN-06 (3-3) |
| `frontend/src/api/eventnews.ts` | M6 (2-4) → DA-06 (3-7) |
| `frontend/src/api/pir.ts` | M6 (2-4) → SF-16 (5-4) |
| `frontend/src/api/spotlight.ts` | M6 (2-4) → AN-12 (3-3) |
| `frontend/src/components/CommandPalette.tsx` | SF-08 (2-5) → M7 (2-5) |
| `frontend/src/components/analysis/ArticleSituations.tsx` | M7 (2-5) → SF-06 (2-5) |
| `frontend/src/components/news/facets.tsx` | M7 (2-5) → M9 (3-4) |
| `frontend/src/components/news/useNewsViews.ts` | M7 (2-5) → SF-03 (2-6) |
| `frontend/src/components/tabs/LedgerView.tsx` | M7 (2-5) → SF-17 (5-4) |
| `frontend/src/components/tabs/OperationsTab.tsx` | M3 (1-5) → JB-13 (4-4) |
| `frontend/src/components/tabs/operations/TaxonomyView.tsx` | M7 (2-5) → JB-13 (4-4) |
| `frontend/src/hooks/useRuntimeFlags.ts` | M7 (2-5) → SF-03 (2-6) |
| `frontend/src/pages/ConfigPage.tsx` | M12 (0-0) → M7 (2-5) |
| `frontend/src/pages/PirListPage.tsx` | SF-08 (2-5) → M7 (2-5) |
| `frontend/src/pages/RunDetailPage.tsx` | SF-08 (2-5) → M7 (2-5) |
| `frontend/src/pages/actors/ActorDetail.tsx` | M7 (2-5) → SF-06 (2-5) |
| `frontend/src/pages/article/ArticleReadView.tsx` | M7 (2-5) → AN-06 (3-3) |
| `frontend/src/pages/brief/WeeklyRetrospectView.tsx` | M7 (2-5) → SF-07 (2-5) |
| `frontend/src/pages/config/SirDefinitionsView.tsx` | SF-08 (2-5) → AN-08 (3-3) |
| `frontend/src/pages/dashboard/widgets/holdings.tsx` | M6 (2-4) → M7 (2-5) |
| `frontend/src/pages/dashboard/widgets/overview.tsx` | SF-08 (2-5) → M7 (2-5) |
| `frontend/src/pages/dashboard/widgets/situational.tsx` | SF-21 (2-4) → SF-08 (2-5) |
| `frontend/src/pages/jobs/categories.ts` | M2 (1-5) → JB-13 (4-4) |
| `frontend/src/state/filters.ts` | SF-21 (2-4) → SF-09 (2-7) |
| `prompts/synthesis/ground_incremental.j2` | RP-03 (0-0) → M8 (3-1) |
| `prompts/synthesis/render_patterns.j2` | CT-01 (0-5) → M8 (3-1) → IN-07 (4-7) |
| `prompts/synthesis/render_v9.j2` | M8 (3-1) → LM-06 (3-1) |
| `prompts/synthesis/status_synthesis.j2` | M8 (3-1) → LM-12 (5-2) |
| `pyproject.toml` | M12 (0-0) → RP-14 (5-3) |
| `scripts/check_unpushed_private_terms.sh` | M12 (0-0) → RP-16 (1-1) |
| `scripts/deploy_site.sh` | M6 (2-4) → HO-12 (4-4) |
| `scripts/gpu_eval_lock.sh` | FL-08 (1-6) → LM-09 (2-3) |
| `scripts/gpu_window/detect_arms.py` | M12 (0-0) → DA-05 (2-2) |
| `scripts/gpu_window/pstop.py` | JB-01 (0-4) → M4 (1-3) |
| `scripts/lib/deploy_lock.sh` | M5 (1-2) → M4 (1-3) |
| `scripts/s_switch_retrain.py` | DA-05 (2-2) → LM-09 (2-3) |
| `src/assessment/claim_guard.py` | CT-10 (0-5) → M8 (3-1) → IN-10 (4-12) |
| `src/assessment/detect_decompose.py` | M1 (2-1) → M8 (3-1) |
| `src/assessment/ledger.py` | M1 (2-1) → AN-05 (3-6) |
| `src/assessment/ledger_flags.py` | FL-08 (1-6) → M1 (2-1) |
| `src/assessment/seed_probe.py` | FL-01 (0-5) → M1 (2-1) |
| `src/assessment/situation_store.py` | M10 (2-2) → DA-05 (2-2) |
| `src/assessment/standing.py` | M1 (2-1) → AN-07 (3-2) |
| `src/assessment/standing_proximity.py` | M10 (2-2) → M9 (3-4) |
| `src/assistant/orchestrator.py` | M8 (3-1) → M13 (4-2) |
| `src/cti/importance_v2.py` | M1 (2-1) → AN-16 (3-2) |
| `src/cti/importance_v2_inline.py` | M1 (2-1) → AN-05 (3-6) |
| `src/cti/ioc_llm_verifier.py` | M1 (2-1) → M8 (3-1) |
| `src/cti/router.py` | FL-02 (0-4) → AN-05 (3-6) |
| `src/cti/severity_axes.py` | M1 (2-1) → M8 (3-1) |
| `src/cti/stix/event.py` | CT-02 (0-5) → CT-16 (0-11) → DA-14 (3-7) |
| `src/cti/translate_slots.py` | FL-08 (1-6) → M1 (2-1) |
| `src/digest/deep_dive_selector.py` | M8 (3-1) → AN-05 (3-6) → IS-05 (4-12) |
| `src/digest/high_threat_digest.py` | M10 (2-2) → AN-05 (3-6) |
| `src/digest/llm_digest.py` | M8 (3-1) → AN-05 (3-6) → IS-05 (4-12) |
| `src/digest/trend_aggregator.py` | M9 (3-4) → AN-10 (3-4) |
| `src/eventnews/event_kind.py` | M1 (2-1) → M8 (3-1) → IS-05 (4-12) |
| `src/eventnews/stale_regen.py` | FL-06 (1-6) → M1 (2-1) |
| `src/local_overlay.py` | M12 (0-0) → M1 (2-1) |
| `src/ops/generation_inputs.py` | M1 (2-1) → M8 (3-1) |
| `src/pipeline/denied_body_grounding.py` | JB-10 (0-8) → M8 (3-1) |
| `src/pipeline/geo_rescue_cues.py` | DA-02 (2-2) → CT-05 (4-2) |
| `src/pipeline/geo_rescue_shadow.py` | M1 (2-1) → DA-02 (2-2) |
| `src/pipeline/loop_priority.py` | FL-08 (1-6) → M1 (2-1) |
| `src/pipeline/postprocess.py` | JB-16 (1-4) → DA-16 (3-4) |
| `src/pipeline/reprocess.py` | M1 (2-1) → DA-16 (3-4) |
| `src/pipeline/title_translation.py` | IS-02 (0-10) → M1 (2-1) → M8 (3-1) → IS-07 (4-12) |
| `src/pipeline/triage_reuse.py` | M10 (2-2) → AN-05 (3-6) |
| `src/pir/llm_judge.py` | M8 (3-1) → IS-04 (4-12) → SF-17 (5-4) |
| `src/prompts/rubric_store.py` | M1 (2-1) → FL-12 (2-1) → IS-01 (4-12) |
| `src/scheduler/scheduler.py` | M2 (1-5) → JB-03 (4-4) |
| `src/semantic_gates/claim_direction.py` | FL-08 (1-6) → CT-04 (4-2) |
| `src/semantic_gates/registry.py` | FL-08 (1-6) → CT-04 (4-2) |
| `src/spotlight/generator.py` | CT-14 (0-5) → M8 (3-1) → IN-08 (4-7) |
| `src/spotlight/tail_gate.py` | FL-08 (1-6) → M1 (2-1) |
| `src/storage/repo_actor_profile.py` | M10 (2-2) → M9 (3-4) |
| `src/storage/repo_event_edge_records.py` | M10 (2-2) → M9 (3-4) |
| `src/storage/repo_eventnews.py` | DA-11 (0-11) → M10 (2-2) |
| `src/storage/repo_geo_rescue_learned.py` | M10 (2-2) → DA-02 (2-2) |
| `src/storage/repo_geo_rescue_shadow.py` | M10 (2-2) → DA-02 (2-2) |
| `src/storage/repo_importance_v2.py` | M10 (2-2) → AN-05 (3-6) |
| `src/storage/repo_judgment_attrs.py` | DA-10 (3-4) → CT-05 (4-2) |
| `src/storage/repo_ops_notices.py` | JB-16 (1-4) → M10 (2-2) |
| `src/storage/repo_pair_judge_v2.py` | M10 (2-2) → DA-05 (2-2) |
| `src/storage/repo_severity_axes.py` | M10 (2-2) → AN-05 (3-6) |
| `src/storage/repo_severity_c_shadow.py` | M10 (2-2) → DA-05 (2-2) |
| `src/storage/repo_synthesis.py` | M10 (2-2) → M9 (3-4) |
| `src/storage/repo_triage_shadow.py` | M10 (2-2) → DA-05 (2-2) |
| `src/storage/row_mappers.py` | AN-06 (3-3) → DA-16 (3-4) |
| `src/synthesis/grounded/detect_features.py` | AN-16 (3-2) → AN-05 (3-6) |
| `src/synthesis/grounded/detect_ml.py` | M1 (2-1) → AN-05 (3-6) |
| `src/synthesis/grounded/overall_render.py` | M1 (2-1) → M8 (3-1) |
| `src/synthesis/grounded/passes.py` | M8 (3-1) → LM-06 (3-1) → IS-03 (4-12) |
| `src/synthesis/grounded/pattern_render.py` | CT-01 (0-5) → M8 (3-1) |
| `src/synthesis/grounded/patterns.py` | CT-01 (0-5) → CT-05 (4-2) |
| `src/synthesis/grounded/pipeline.py` | M1 (2-1) → AN-05 (3-6) → IS-03 (4-12) |
| `src/synthesis/grounded/slot_render.py` | M8 (3-1) → LM-06 (3-1) |
| `src/tools/article_triage.py` | FL-02 (0-4) → M8 (3-1) → IS-04 (4-12) |
| `src/tools/content_extractor.py` | M12 (0-0) → M1 (2-1) |
| `src/tools/decision_probe.py` | M10 (2-2) → M8 (3-1) |
| `src/tools/direct_rss_source.py` | JB-06 (0-8) → JB-07 (0-8) |
| `src/tools/discord_publisher.py` | JB-10 (0-8) → AN-05 (3-6) |
| `src/tools/host_watchdog_files.py` | M4 (1-3) → M1 (2-1) |
| `src/tools/llm_client.py` | M1 (2-1) → M8 (3-1) → IS-06 (4-7) |
| `src/tools/local_usage.py` | M1 (2-1) → M8 (3-1) |
| `src/tools/n20_flags.py` | FL-07 (1-6) → M1 (2-1) |
| `src/tools/probe_format.py` | M1 (2-1) → CT-04 (4-2) |
| `src/ui/api/channels.py` | M1 (2-1) → M6 (2-4) |
| `src/ui/api/config_history.py` | M6 (2-4) → SF-17 (5-4) |
| `src/ui/api/grok_session.py` | M6 (2-4) → HO-10 (4-5) |
| `src/ui/api/jobs.py` | M2 (1-5) → M6 (2-4) |
| `src/ui/api/news_views.py` | M6 (2-4) → SF-03 (2-6) |
| `src/ui/api/pir.py` | M6 (2-4) → SF-17 (5-4) |
| `src/ui/api/prompt_blocks.py` | M6 (2-4) → LM-10 (4-7) |
| `src/ui/api/prompt_rubric.py` | M6 (2-4) → M8 (3-1) |
| `src/ui/api/public_news.py` | CT-02 (0-5) → CT-16 (0-11) → DA-11 (0-11) → AN-05 (3-6) → IN-05 (4-7) → IN-07 (4-7) |
| `src/ui/api/runs.py` | SF-04 (2-6) → DA-16 (3-4) |
| `src/ui/api/situations.py` | M10 (2-2) → AN-09 (3-5) |
| `src/ui/api/sources.py` | M1 (2-1) → M6 (2-4) |
| `src/ui/services/eventnews_merge_flags.py` | FL-08 (1-6) → M1 (2-1) |
| `src/ui/services/geo_cyber_map.py` | DA-16 (3-4) → AN-05 (3-6) |
| `src/ui/services/geo_rescue_shadow_job.py` | DA-02 (2-2) → JB-14 (2-2) |
| `src/ui/services/importance_v2_job.py` | M1 (2-1) → AN-05 (3-6) |
| `src/ui/services/jp_ci_board.py` | M1 (2-1) → M10 (2-2) |
| `src/ui/services/kev_rederive_job.py` | M10 (2-2) → AN-05 (3-6) |
| `src/ui/services/one_path_live.py` | FL-08 (1-6) → M1 (2-1) |
| `src/ui/services/ops_notify.py` | JB-16 (1-4) → M1 (2-1) |
| `src/ui/services/recent_merge_sample.py` | M1 (2-1) → M10 (2-2) |
| `src/ui/services/source_health.py` | M4 (1-3) → M10 (2-2) |
| `src/ui/services/standing_posture.py` | M10 (2-2) → M9 (3-4) |
| `tests/conftest.py` | M12 (0-0) → M1 (2-1) |
| `tests/unit/test_geo_rescue_shadow.py` | DA-02 (2-2) → JB-14 (2-2) |
| `tests/unit/test_mirror_anonymous_export.py` | M6 (2-4) → SF-03 (2-6) |
| `tests/unit/test_remote_write_policy.py` | SF-03 (2-6) → JB-13 (4-4) |
| `src/eventnews/generator.py` | LM-07 (3-1) → IN-02 (4-12) → IN-11 (4-12) → IN-03 (4-12) → IN-04 (4-12) |
| `prompts/eventnews/refine_v9_slim.j2` | IN-02 (4-12) → IN-03 (4-12) → IN-04 (4-12) |
| `src/eventnews/discrepancy_check.py` | IN-01 (0-10) → LM-07 (3-1) |
| `src/tools/excerpt.py` | IS-03 (4-12) → IN-11 (4-12) → IS-04 (4-12) |
| `src/cti/judgment_classifier.py` | IS-04 (4-12) |
| `src/tools/identifier_match.py` | CT-06 (0-5) → IN-12 (0-5) |

### 3.4 第 5 回で加わった項目の並び

| ファイル | 項目 (着地の順) |
|---|---|
| `src/ui/services/fill_rate_audit.py` | RP-23 → JB-23 (別の原因。同じ配備でよい) → 以降は 3.3 の順 |
| `src/assessment/stateful.py`・`src/synthesis/auto_trigger.py` | AN-21 を分析の段の最初に。IS-03・IS-10・IN-10 の再生は AN-21 の有効化の後の更新を標本にする |
| `src/eventnews/citation_order.py` (新)・`event_item_versions`・`src/ui/api/public_news.py`・`src/ui/api/eventnews.py`・`src/cti/stix/event.py` | DA-11 と CT-16 は同じ配備。CT-02 → CT-16 → DA-14 → IN-16 (DA-14 は CT-16 の前でもよい)。IN-18 は CT-16 の後。SF-31 は SF-24 の後で、CT-16 とは別の欄 |
| `src/eventnews/identity/focus.py`・`ui/services/eventnews_focus_job.py`・`eventnews_merge_job.py`・`one_path_live.py` | FL-08 → FL-14 (1-6) → M1 (2-1) → AN-20 (3-5) |
| `docker-compose.yml` | FL-15 の 1 (readonly の旗) は M1 の前。HO-19 (DB パスワードの既定値を外す) は M5 の控えの後。SF-03 の前に FL-15 |
| `src/ui/app.py`・`scripts/claude_code_bridge.py` | HO-18 (Host の確認) と HO-20 (bridge の引数) は 0-6、HO-05 の恒久の修正は 4-5 |
| `src/sources/ransomware_live.py` | JB-22 (M2 手順 5 と同じ配備) |
| `src/ui/services/eventnews_hourly_job.py`・`src/ui/api/deep_dives.py`・`src/storage/repo_knowledge.py` | M9 のヘルパ → DA-22・DA-23 |
| `src/ui/api/articles_feed.py`・`HistoryPage.tsx`・`digest/high_threat_digest.py`・`discord_brief.py` | SF-29 は単独で先に。SF-34 は公開面の配信だけで先に |
| `src/content_gates/`・`src/digest/pir_daily_focus.py` | IN-09 は V08 の合格の後 |
| `scripts/export_mirror.py` | SF-34 → SF-32・SF-30 (M6 の後) |

## 4. 最終の点検で直した食い違い

12-27 に、設計の全文を別の担当が読み直して直した。「控えめな選択」は [04_decisions.md](../04_decisions.md) 2.1 にもあり、利用者が後から変えられる。

| 場所 | 食い違い | 直し方 |
|---|---|---|
| 03 (3-1、4-7) / models / inducement_steps | 使わない経路の削除 (LM-06・LM-07・IS-08) が 2-7 と 4-7 にあり、「M8 の後にすぐ」という依存と合わない | 3-1 にまとめた |
| 03 (0-5、0-10) | IN-12 (試験だけ) が CT-06 (a) と別の束。コミットは同じ | 0-5 にまとめた |
| 03 (0-0、1-1) / repo | テストの隔離 (RP-05・RP-21) が、それを前提にする RP-01 より後 | 0-0 の最初に移した |
| 03 (0-9) / content | 訂正 3 は CT-01 (b) の補完が前提なのに、先の束にあった | 訂正 3 を 4-1 に移した |
| 03 (0-11、1-7) / data | DA-11 が 2 つの束にある | 0-11 (CT-16 と同じ配備) だけにした |
| 03 (3-4、5-1) / data | DA-16 は「コードが出て 1 週間後に列を消す」のに、コードの束が無い | コードを 3-4、DROP を 5-1 にした |
| 03 (2-5、2-7) / surfaces | SF-05・SF-08 が、それを使う SF-06・SF-07 より後 | 2-5 の先頭に移した |
| 03 (1-5、1-6) / jobs / flags | JB-15 が要る FL-05 が後の束。JB-15 は束 2-1 の関数を呼んでいた | FL-05 を 1-5 に移し、M1 までは既存の `find_value_drift`・`find_overdue` を使う |
| flags / data | FL-11 (1-6) が旗の登録を消した後も、DA-05 (2-2) まで `severity_c_shadow_job.py` が旗を読み、登録のテストが落ちる | ファイルごと FL-11 で消す。DA-05 は残りのコードと表 |
| 03 (4-12) | IN-07 (b)・IN-08 (b) がどの束にも無い。カード V06・V07 だけがあった | 4-12 に足した |
| 03 / inducement_steps | IS-12 が「変更なし」に入っているが、見張りを 1 つ足す仕様 | 4-7 に入れ、所見の名前を予約表 (2.4 と jobs) に足した |
| 03 (4-7、4-12) / models / verification | LM-10 の版 4 は学習した入力を変えるのに、実験カードが無く、保存が既定だった | **控えめな選択**: 検査は 4-7、保存は V13 の腕 B4 に合格した後 |
| verification V13 / IS-09 | カードに `low` を表示から外す腕があり、項目は行わないと書く | **控えめな選択**: 腕を外した |
| verification V21 / CT-16 / IN-16 | V21 が CT-16 の移行の前にも後にも要る | **控えめな選択**: 機械の照合 (移行の前) と読み (IN-16 の前) に分けた |
| 03 (3-5、4-12) / AN-20 | 同じ旗を 2 つの束で有効にする | **控えめな選択**: 3-5 は記録、4-12 が実験と有効化 |
| inducement / inducement_steps / verification | 標本の数と線が 2 か所で違う (IS-01・IS-03・IS-05・IS-07・IS-09、IN-05) | 標本はカード、線は M14 と 5.0 の表を正とした |
| inducement | IN-09 の取り下げた旧案が、一覧と「入力を変えずに直せる」の列挙に残る | V08 に合格したときだけ作ると書き直した |
| inducement / content / analysis | 「変更なし」の AN-03 と、取り下げた CT-07 (b) を持ち主・依存に挙げる。「変更なし」の AN-02 も並びの表にあった | AN-01・AN-21・AN-04 などの実際の持ち主に直し、表から消した |
| content | 取り下げた CT-05 (b)・CT-06 (b)・CT-08・CT-09 の注記の検査の旗、テスト、選択肢が残る | 消した。旗 `SUMMARY_NOTE_JAPAN_CHECK`・`EVENTNEWS_REWRITE_ACCEPT` は作らない |
| inducement M14 | 再生の停止が 150 分。上限は 120 分 | 120 分以内の 2 回に分けた |
| verification 9 章 | 停止の窓が「承認済み」と書いてある | 窓ごとに承認を取る |
| 03 / host / models | 承認の要る操作に印が無い (0-8、1-2、1-4、2-2、3-0、4-12、5-4 の W、3-5・3-1 の G ほか)。host の片付け 1〜3 は「承認不要」 | 印を足し、すべて承認が要るとした |
| 04 | 「採用」が、操作の承認と読める | やり方の決定だけで、操作は実行のときに承認と書いた |
| 04 / 03 | 04 の束の番号が 03 と違う (4-9、#32、#51、#55) | 03 に合わせた |
| 04 / 03 | JB-10 を読む量が「5〜7 日分」と「7 日以上かつ 30 件以上」 | 厳しい方にそろえた |
| 04 (3 章) | 決める前の「推奨」が未決に見える。FL-08 の行に別の節の本文が入る | 記録と明記し、行を直した |
| data DA-18・DA-24 | 適用済みの分け直しと決定の修復が、これから行う作業に見える。決定の番号も書いてある | 「実行済み。再実行しない」とし、番号を消した |
| surfaces SF-03・SF-04・SF-34、index | write の数、依存の向きが index と違う | 10 本と `/runs/start`、依存なし、にそろえた |
| analysis AN-09 | 公開面へ書き出さない台帳の欄を M6 の許可木に足すと書く | 足さない |
| jobs JB-13 / surfaces SF-03 | JB-13 が、先に消えるテストを直すと書く | `test_write_policy.py` を使う |
| surfaces SF-17 | LLM の指示に入る節名を変えると書く。実際は docstring だけ | 指示文は変えないと明記 |
| appendix 1 章 | 「未決 (O-1〜O-5)」が残る。本文では決着済み | 値を書いた (240 分、ホストが通知、期日は 03 の 1.6、取込時刻) |
| appendix 3.2〜3.4 | 並びが束の順と約 100 か所で違う | 束の順から作り直し、括弧に束を付けた |
| appendix 2.3・2.4 | 仕様の無い `measure_overmerge.py` がある。`retro_body_ja_loop.py`、退避の表 2 つ、所見 1 つが無い | 消した、足した |
| 03 (4-2、4-12) | 「出力の関門は 4-12 の後に読む」と、期日 01-31 が両立しない | 期日で判定し、元の修正の後に数え直す |
| 03 (4-3) | 期日 01-15 の測定が段 4 にある | 段を待たずに行うと書いた |
| 03 (1.6) | 影の旗の期日が固定の日付で、遅れて入れると記録の前に切れる | **控えめな選択**: 記録を始めた日から 14 日か 21 日 |
| 全部の束 | 後の束で作る仕組み (M1・M3・M4・M6・M8・M10) を、前の束の項目が使う | 03 の 1.5b に、入る前の書き方を決めた |
| 03 / 01 (段 0) | 完了の条件が、利用者の先送りした外の写しを要る | 0-1 か 1-2 で満たすとした。戻せない削除は写しの後 |
| 01 / README | 項目 191、束 41、判断 47、HIGH 59 が実際と違う | 数え直した: 223、50、62、58 |
| 03 / verification V21 と IN-16 | 第 2 段は束 4-10、IN-16 は束 4-7 の「第 2 段の後」で、順が循環する (作業の一覧を作る途中で見つけた) | 第 2 段を 4-7 の IN-16 の直前に置いた。直した場所: 03・引き継ぎの 4-7 と 4-10、verification V21、04 §2.1 |
| host M4 の所見と jobs M3 | 前提が「M3 の移行完了」だが、M3 の移行の最後は 3 日の観察で、配備の後になる (作業の一覧を作る途中で見つけた) | M3 の移行 3（型と監視の登録）の後に置き、同じ配備に載せる。直した場所: 03・引き継ぎの 1-5、host「M3 への所見」 |
| 03 (3-1) と models M8 | LM-02 が包み（M8 の移行 1）より先だが、`summarize_article` は `prompt_scope` を使う (作業の一覧を作る途中で見つけた) | M8 の移行 1 を先にした。直した場所: 03・引き継ぎの 3-1、models の M8 の移行の順と作業の順、appendix 3.2 |
| 03 (3-1) と verification V18 | LM-01 の対策に V18 の表の確認が要るが、V18 は束 4-10 (作業の一覧を作る途中で見つけた) | LM-01 の行の確認だけを 3-1 で行う。直した場所: 03・引き継ぎの 3-1、models の作業の順 |
| pilot_result と IS-10・V11 | 仕様は含意の欄を指示文と形から外すが、試しの結果は「形から外さず生成の後に落とす」 (作業の一覧を作る途中で見つけた) | 試しの結果に従う。生成を変えないので、V11 は保存済みの出力に当てるだけにし、GPU を使わない（この一覧の元の行は GPU の印だった。変えた）。直した場所: inducement_steps IS-10、verification V11・5.0・3.1、inducement M14 の旗の表、appendix §2、04 の #47 |
| pilot_result と V13・IS-09 | 試しの結果は「low を下流で使わない腕」を V13 に求めるが、カードと IS-09 は行わないと書く (作業の一覧を作る途中で見つけた) | どちらの腕も行わない。IS-09 は現状維持で、見張りだけを足し、次の教師の条件に入れる。V13 は LM-10 の版 4 だけを測る。直した場所: pilot_result、inducement_steps IS-09・IS-12、verification V13・5.0、03・引き継ぎの 4-7 と 4-12、04 の #46 と §2.1 |
| pilot_result と IN-02・V01 | 仕様は文言・抜き出し・欄を頼まない腕を残し、引用の長さもスキーマで縛るとしていた (作業の一覧を作る途中で見つけた) | 引用必須 + 関門だけを進め、だめなら今の出力に関門だけを当てる。件数は `maxItems` で縛り、長さは関門で見る（文字列の `maxLength` は暴走を誘発したので使わない。この一覧の元の行も変えた）。直した場所: pilot_result、inducement IN-02、verification V01・5.0 |
| 03 (M14) | M14 の台帳と再生の仕組みに束が無い (作業の一覧を作る途中で見つけた) | 束 4-10 の先頭に置いた。直した場所: 03・引き継ぎの 4-10、inducement M14 の移行の順 |
| 03 (4-2) と V03 | V03 の合格で有効にする CT-03 の旗は、前の束 4-2 で判定する (作業の一覧を作る途中で見つけた) | `EVENTNEWS_CAVEAT_ASOF` の判定は V03 の後に行う。直した場所: 03・引き継ぎの 4-2 |
| 03 (0-9) と content | 印は W だけだが、訂正のスクリプトは配備が要る (作業の一覧を作る途中で見つけた) | 0-9 に配備の行を足した。直した場所: 03・引き継ぎの 0-9 |
| 引き継ぎ (0-4) と FL-02 | 「文書だけ」だが、FL-02 の手順はコメントと script を変える (作業の一覧を作る途中で見つけた) | FL-02 のまま。動きを変えないコードの変更を含める。直した場所: 03・引き継ぎの 0-4 |
| 03 (1-6) と FL-08 8-7 | 束の印に G が無いが、生成に GPU を使う (作業の一覧を作る途中で見つけた) | 行に G を付けた。直した場所: 03・引き継ぎの 1-6 |
| host HO-19 と 03 (1-2) | `deploy_app.sh --with-backup` は束 1-3 より後にできる (作業の一覧を作る途中で見つけた) | 1-2 では手の命令で行う。直した場所: host HO-08・HO-19 と M5 の移行、03 §1.5b、引き継ぎの 1-2 |
| 03 (2-7) と repo (1-8) | 1-8 の確認が使うテストは 2-7 と 5-4 の項目 (作業の一覧を作る途中で見つけた) | 1-8 で先に作る。直した場所: 03・引き継ぎの 1-8、03 の 2-7、repo M11・M12 の移行の順 |
| repo RP-17 | 指定のテストは束 5-4 の RP-19 の一部 (作業の一覧を作る途中で見つけた) | 0-0 では grep で確かめる。直した場所: repo RP-17、03 §1.5b |
| jobs M3 の画面 | `useCapability` と `write_policy` は束 2-5・2-6 で入る (作業の一覧を作る途中で見つけた) | 1-5 では今の `canEditOperationalConfig` で出し分け、POST は遠隔の許可の名簿に足さない（未登録は拒否。元の行の「遮断の名簿に足す」は、名簿が許可の一覧なので直した）。直した場所: jobs M3、03 §1.5b、引き継ぎの 1-5 |
| models LM-12 と appendix | appendix は 0-3、03 は「残り」を 5-2 に置く (作業の一覧を作る途中で見つけた) | 3〜5 は 5-2。2（AGENTS.md）だけは 1-8 に移した。1-8 で作る `test_docs_facts` が、モデル名の無いことを求めるため。直した場所: models LM-12、appendix 3.2・3.3、03・引き継ぎの 1-8 と 5-2 |
| surfaces と 03 (5-4) | 束の印に P が無いが、画面の分は配信が要る (作業の一覧を作る途中で見つけた) | 配信の行を足した。直した場所: 03・引き継ぎの 5-4 |
| surfaces・index と 03 | SF-05・SF-08 の束と依存の書き方が違う (作業の一覧を作る途中で見つけた) | 03 に合わせて 2-5 に置いた。直した場所: surfaces の作業の順と SF-08、index |
| flags FL-08 | 2027-01-15 に記録が 1 件以上あるときの扱いが無い (作業の一覧を作る途中で見つけた) | 消さず、有効にもせず、読んで利用者に報告する。直した場所: flags FL-08、04 の (iv)、引き継ぎ §9 |
| flags `HOST_WAIT` | 期日 01-05 で判定は manual だが、行う手順の節が無い (作業の一覧を作る途中で見つけた) | 数える SQL と見る数を書いた。決めるのは利用者。束の行は無い。直した場所: flags FL-08、04 の (iv)、引き継ぎ §9、この文書の「使い方」の期日 |
| 03 / 引き継ぎ (1-5、1-6、2-3、2-4、3-1、4-4、4-5) | 束の印に、作業の一覧の行にある W・F・H・G・P が欠けている | 行の印に合わせて足した。直した場所: 03・引き継ぎの表と指示文 |

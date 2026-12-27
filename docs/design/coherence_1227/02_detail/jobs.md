# Round 3 詳細設計 — 定期ジョブ・チェーン・収集から配信までの健全性 (JB-)

> [全体の整合の立て直し](../README.md) の詳細設計 — ジョブと流れ。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

本書の SQL はすべて、先頭に `SET statement_timeout='20s';` を付けて実行する。

## 要約 (10 行)
1. 対象は 23 件 (JB-01..JB-23) と共有の仕組み 2 つ (M2・M3)。基準は main e04164b4。行番号は 12-27 に e04164b4 で照合した (~ は ±5 行)。
2. M2 は `JobOutcome` と job_run_log の列追加。旧 `status` は残し、ジョブ族ごとに移行する。
3. M3 は `health_findings` 表、監視の共通型、key の一覧、ack/resolve の API と画面。旗 `HEALTH_FINDINGS` で切り替える。
4. 最優先は JB-10 (影の記録から)、JB-06・JB-07 (収集の欠落)、JB-04=M2、JB-01/02 のアプリ側。
5. 2 巡目の調査の修正案を直した点: JB-06 (正規化を変えない・dedup 行の削除は不要)、JB-07 (行の削除は不要)、JB-09 (年齢で消す)、JB-10 (影の旗が要る)、JB-18 (原因は web-only ではない)。
6. JB-18 は原因まで分かった。host の `.env` が 12-25 14:12 に別のファイルへ置き換わり、1 ファイルの bind mount が切れた。15:00 と 16:00 の 2 回は webhook が読めなかった。
7. 秘密の値・記事本文は読んでいない。外部への取得は 3 巡目の設計ではしていない。
8. DB の書き込み・旗の変更・デプロイ・モデルの呼び出しを伴う項目は「作業の順」に印を付けた。
9. 利用者の判断 (JB-02 の自動再起動、JB-10 の適用、JB-11 の代替ソース、JB-13 の廃止、JB-08 の死んだ feed の扱いなど) は、2026-12-27 にすべて推奨を採用した (04_decisions.md §1)。代替ソースを選ぶ操作は未実施。
10. 5 巡目で残った未確認は、GCP の feed 自体の本文量だけ (外部への取得が要る)。

---

## M2 ジョブ結果の契約 の仕様

### 目的
ジョブの記録を「例外が出なかった」ではなく「仕事がどうなったか」にする。

### 構成
- 新規 `src/scheduler/job_outcome.py`
- 表 `job_run_log`・`job_last_run` に 3 列追加
- 変更: `src/ui/app.py` (`_tracked` ~219、`_await_pipeline` ~344、`_heavy_aware` ~370、`_chain_runner` ~381、`run_named_pipeline` ~565)、`src/scheduler/job_chain.py`、`src/scheduler/scheduler.py` (`_guarded` ~57、misfire)、`src/storage/repo_runs.py` (`record_job_run` ~374)、`src/scheduler/job_recovery.py` (`_job_history`)、`src/ui/api/jobs.py` (`_job_view`)、frontend

### インターフェース
```python
# src/scheduler/job_outcome.py
OutcomeStatus = Literal["ok", "empty", "skipped", "degraded", "failed"]

@dataclass(frozen=True)
class JobOutcome:
    status: OutcomeStatus
    counts: Mapping[str, int] = field(default_factory=dict)
    reason: str = ""      # 型名や固定の語。記事の本文・見出しは入れない

def outcome_from_result(result: object) -> JobOutcome: ...
def aggregate(steps: Sequence[tuple[str, JobOutcome]]) -> JobOutcome: ...
def legacy_status(outcome: JobOutcome) -> str: ...
```
状態の規則:
- `failed`: 仕事ができなかった (例外・取得不能・全件失敗)。
- `degraded`: 一部はできた。失敗も成功も 1 件以上。
- `empty`: 正常に走った。対象が 0 件か、成果が 0 件。
- `skipped`: 走らせないと決めた (旗 off・実行中・重い帯・前提なし)。
- `ok`: それ以外。

`outcome_from_result` (移行中の受け皿):
1. `JobOutcome` はそのまま返す。
2. `None` は `ok`、reason=`untyped`。
3. dict: `skipped` が空でない文字列 → `skipped` (reason=その値)。
4. dict: `error` か `probe_broken` が真 → `failed` (reason=`str(error)[:200]`)。
5. それ以外の dict → `ok`。int の値 (bool を除く) を counts に写す。

`legacy_status`: ok/empty/skipped → `succeeded`、degraded → `partial_failure`、failed → `failed`。既存の読み手を壊さない。

DDL (`src/storage/pg_schema.py` の `job_run_log` の定義と index の後 (l.653 の次)。`schema_sql.py` の CREATE TABLE にも列を足す):
```sql
ALTER TABLE job_run_log ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE job_run_log ADD COLUMN IF NOT EXISTS reason TEXT NOT NULL DEFAULT '';
ALTER TABLE job_run_log ADD COLUMN IF NOT EXISTS counts_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE job_last_run ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE job_last_run ADD COLUMN IF NOT EXISTS reason TEXT NOT NULL DEFAULT '';
ALTER TABLE job_last_run ADD COLUMN IF NOT EXISTS counts_json TEXT NOT NULL DEFAULT '{}';
CREATE INDEX IF NOT EXISTS idx_job_run_log_outcome ON job_run_log(job_id, outcome, ran_at DESC);
```
既存の SQLite ファイルには `src/storage/repo_base.py` ~196-215 と同じ型で ALTER を足す。`outcome IS NULL` は「移行前の行」。backfill はしない。

`record_job_run(job_id, *, status: str, detail: str = "", when=None, outcome: JobOutcome | None = None)`。outcome があれば 3 列を書く。reason は `mask_text` を通し 200 字で切る。`job_chain.RecordFn` は `Callable[[str, JobOutcome, str], None]` (job_id, outcome, detail) に変える。呼び出し元は `app.py:249`・`app.py:395`・`src/synthesis/auto_trigger.py:118` の 3 か所 (grep 済)。

### 記録されない経路の扱い
| 経路 | 今 | 変更 |
|---|---|---|
| `_guarded` が実行中で飛ばす | ログのみ | `BriefingScheduler.__init__` に `on_skip: Callable[[str, str], None] \| None = None` を足す。`_guarded(job_id, func, on_skip)` が `on_skip(job_id, "already_running")`。app は `skipped` を記録 |
| `run_chain` が実行中の段を `continue` | 記録なし | その段を `skipped: already_running` で record |
| misfire (grace 超過) | 記録なし | `BriefingScheduler` で `add_listener(cb, EVENT_JOB_MISSED)`。`on_skip(job_id, "misfire")` |
| 再起動で中断 | `job_last_run` だけ failed | `fail_dangling_job_runs` で該当 job_id を先に SELECT し、`job_run_log` にも `failed: interrupted` を INSERT |
| 重い帯の抑止 | succeeded | `_heavy_aware` は `JobOutcome("skipped", reason="heavy_window")` を返す |

### pipeline 段
`run_named_pipeline` に `on_skip: Callable[[str], None] | None = None` を足す (返り値の型は変えない。呼び手の変更は `_await_pipeline` だけ)。`suppressed` / `busy` (`PipelineBusyError` を別の except で受ける) / `start_failed` で呼ぶ。
`_await_pipeline(name, deadline) -> JobOutcome`:
- on_skip が `suppressed` → skipped `heavy_window`。`busy` → skipped `already_running`。`start_failed` → failed。
- run の status が `failed` → 今どおり例外。
- run が終わったら `repo.get_run(run_id)` を読む。counts={fetched: total_fetched, summarized, posted}。status `partial_failure` → degraded。`total_fetched == 0` → empty。他は ok。
- status が None (行が消えた) → degraded `run_row_missing`。

単独の pipeline ジョブ (morning-brief など cron) は `runs` 表が記録なので M2 の列は使わない。`partial_failure` は既存のまま。

### 全ジョブ・全段の対応表 (戻り値 → outcome)
| job_id | 今の戻り値 | status の決め方 | counts |
|---|---|---|---|
| direct-rss-fetch / web-scraper-watchers / grok-briefing (段) | None か `{"skipped"}` | 上の pipeline 段の規則 | fetched, summarized, posted |
| embedding-backfill | `{"skipped"}` / `{embedded, failed, skipped_empty, skipped_alias, remaining_hint}` | skipped→skipped。failed>0 かつ embedded=0→failed。failed>0→degraded。embedded=0→empty | 同左 |
| pir-judge-hourly | `{disabled, pirs, candidates, pending, judged, errors, capped_out, entities_added, aborted?}` (`disabled` は常に 0) | pirs=0→skipped。aborted→degraded。errors>0 かつ judged=0→failed。errors>0→degraded。candidates=0→empty | candidates, judged, errors |
| eventnews-hourly | `{"skipped"}` / 窓の結果 (`BackfillStats(attempted, generated, skipped, failed)`) + `focus` | skipped→skipped。failed>0 かつ generated=0→failed。failed>0→degraded。attempted=0→empty | attempted, generated, failed |
| eventnews-merge | `MergeOutcome.as_dict()` | `skipped=="ml_not_ready"` か `"cannot_link_unavailable"` → failed。flag_off→skipped。pairs_scored=0→empty | pairs_scored, applied_groups, regenerated, regen_pending |
| kev-refresh-hourly | `{total, new, recorded}`。例外時も 0 を返す | `run_kev_refresh_hourly` の except で `error` を返す → failed。new=0→empty | total, new, recorded |
| body-translate-backlog | `{picked, translated, failed, partial, skipped_*, echo_failed, attempt_record_errors}` | picked=0→empty。translated=0 かつ failed>0→failed。failed>0→degraded | 全 int |
| body-refetch-backlog | `{picked, refetched_full, still_stump, skipped, skipped_budget}` | picked=0→empty。他は ok (still_stump は失敗ではない) | 全 int |
| severity-axes-hourly | `{"skipped"}` / `{pending, saved, importance_v2}` | `importance_v2` に `error`→degraded。pending=0→empty。saved=0 かつ pending>0→failed | pending, saved |
| ledger-reassess-hourly | `{"skipped"}` / `{cap, judgments, moved}` | skipped (flag_off/ledger_off/ledger_busy)。judgments=0→empty | judgments, moved |
| nvd-cvss-refresh | None (例外を飲む。1 件ごとの取得失敗は `refresh_cvss` の中で warning だけ) | `run_cvss_refresh` を `JobOutcome` に。候補 0→empty。except→failed。`refresh_cvss` は失敗数も返すようにし、失敗>0 かつ取得 0→failed、失敗>0→degraded | candidates, fetched, errors |
| public-reachability | dict `{ok,status,elapsed_seconds,error}` / `{skipped}` / `{probe_broken,error}` | probe_broken→failed。ok=False→failed (adapter の規則では拾えないので job 側で書く)。no_public_url→skipped | status (HTTP) |
| geo-rescue-shadow-hourly | dict | JB-14 で削除 | - |
| semantic-gates-hourly | `{"skipped"}` / `{gate: stats\|{"error"}}` | 全 gate error→failed。一部→degraded。全 0→empty | gate ごとの件数の和 |
| kev-rederive-shadow | `{candidates, processed, up, error?}` | error→failed。candidates=0→empty | 同左 |
| ransomware-live-ingest | `run_ingest` の dict `{fetched,new,posted_jp,collected,duplicate,skipped,reconciled,news_tagged}` を捨てる。API の失敗は空の一覧になり成功扱い (JB-22) | `_ransomware_ingest` が dict を返す。fetched=0→failed (JB-22)。new=0→empty | fetched, new, posted_jp, collected, skipped |
| pir-entity-rebuild | None (`_pir_rebuild` は judge と rebuild の結果をログに出すだけ。judge の失敗は飲む) | `_pir_rebuild` が `JobOutcome` を返す。judge が例外→degraded `judge_failed`。rebuild の例外→failed | judged, errors, rows |
| graph-edges-daily | `{derived_at, written, ...}` | written=0→empty | written |
| daily-maintenance | None。全部の purge が 1 つの try にあり、1 つ失敗すると残りは走らず raise | purge を 1 つずつ try に分ける。失敗 1 件以上→degraded、全件失敗→failed | purge_errors, purged_rows |
| weekly-veto-sample | dict counts (`recent_merge` の失敗は鍵が無いだけ) | 全 0→empty。`recent_merge` の失敗は job 側で `JobOutcome("degraded")` にする | 全 int |
| actor-history-distill | `{swept_titles, ...}` | 全 0→empty | 全 int |
| daily-heartbeat | None (例外を飲む) | except→failed。`post_ops_message` が False→degraded `send_failed` | findings, sent |
| weekly-fill-rate-audit | None (飲む)。内側の 11 個の監査も失敗を warning にして続ける | except→failed。内側の監査の失敗 1 件以上→degraded | findings, section_errors |
| weekly-prompt-governance | None (飲む)。較正と seed の差の確認の失敗も warning だけ | except→failed。内側の失敗→degraded。違反あり→ok (所見は M3) | rules, violated |
| weekly-goldset-eval | `GoldsetCronOutcome` | ran→ok。error→failed。partial→degraded (JB-05 で追加)。skipped_no_goldset→failed。他の skipped_* と dry_run→skipped | done, total |
| weekly-triage-drift | None | drift=None→empty。通知失敗→degraded | samples, moved |
| ua-health-check | `{"status": ...}` | healthy/self_healed/updated→ok。degraded_no_fix→failed。no_canaries→empty | canaries |
| job-recovery-watchdog | `list[RecoveryDecision]` (dict でないので adapter は扱えない。`app.py:_job_recovery` は捨てる) | `_job_recovery` が `JobOutcome` を作る。再実行なし→empty。give-up あり→degraded | triggered, gave_up |
| auto-trigger-synthesis | 自分で record (`auto_trigger.py:118`) | 起動→ok、不要→empty | - |
| weekly-recap / weekly-status-synthesis / pir-spotlight / mitre-actor-sync / morning-brief / evening-brief | pipeline (runs 表) | 変更なし | - |
| hourly-collect / hourly-upkeep | `ChainResult` を捨てる | `_chain_runner._run` が `aggregate(...)` を返し `_tracked` が記録 | ok, empty, skipped, degraded, failed の段数 |

`semantic-gates-hourly` は flags FL-08 8-1 で job ごと消える場合がある (そのとき表の行も消す)。`weekly-taxonomy-review` は JB-13 で削除する。

### チェーンの集約 (`aggregate`)
上から順に最初に当たるもの:
1. 段が全部 `failed` → failed
2. `failed` か `degraded` が 1 つ以上 → degraded
3. 全部 `skipped` → skipped
4. `skipped` でない段が全部 `empty` → empty
5. ok
reason は `failed: a,b; skipped: c` の形。`ChainResult` に `outcomes: tuple[tuple[str, JobOutcome], ...]` を足し、`failed`・`skipped` は残す。

### 読み手
- `job_recovery._job_history`: 成功の判定を `outcome != 'failed'` にする。`outcome IS NULL` の行は今の `status == 'succeeded'`。degraded は再実行しない。
- `GET /api/v1/jobs`: `last_run` に `outcome: str|null`・`reason: str`・`counts: object` を足す。`GET /{job_id}/runs` も同じ 3 キー。
- frontend: `api/jobs.ts` の `JobLastRun` に 3 フィールド。`pages/jobs/categories.ts` の `jobStatus` は `last_run.outcome ?? last_run.status`。`RunHealth` に `"warn"` を足し、`degraded`/`partial_failure`→warn (`bg-warning`)、`empty`/`skipped`→none、`ok`→ok。`RunStatusDot` は warn も点を出す。
- `src/vocab/registry.py` の `_RUN_STATUS_LABELS` (~90) に `ok`="成功"、`empty`="対象なし"、`skipped`="見送り"、`degraded`="一部失敗" を足す。`canonical` は `RunStatus` と `OutcomeStatus` の和にする。

### 移行の順 (1 行 = 1 コミット)
1. `feat: add JobOutcome model and job_run_log outcome columns` (列と adapter。書くのは adapter の値)
2. `fix: record chain and skipped-step outcomes` (job_chain・`_chain_runner`・`_guarded`・misfire・dangling)
3. `fix: report pipeline step counts and start failures`
4. `refactor: typed outcomes for upkeep jobs` (embedding から ledger まで)
5. `refactor: typed outcomes for daily and weekly jobs`
6. `feat: show job outcome on jobs page`
7. `test: forbid untyped job results` (全 callable が dict か JobOutcome を返し、`reason="untyped"` にならないことを固定)

### テスト
- `tests/unit/test_job_outcome.py::test_error_dict_is_failed` — `{"error": "X"}` は failed。
- `…::test_aggregate_one_failed_step_is_degraded` — 1 段の失敗でチェーンは degraded。
- `…::test_legacy_status_mapping` — 旧 status への対応。
- `tests/unit/test_job_chain.py::test_running_step_is_recorded_as_skipped`
- `tests/unit/test_scheduler.py::test_guarded_skip_calls_recorder`
- `tests/unit/test_job_recovery.py::test_degraded_is_not_retried`
- `tests/unit/test_bespoke_jobs.py::test_start_failure_is_failed_not_skipped`

### 戻し方
列は残してよい。コードは revert。旗は作らない (旧 status を併記するので読み手は壊れない)。

### この仕組みで解決する項目
JB-04、JB-13 の「0 件で成功」、JB-14 の「空で緑」、JB-19 の見送りの記録、JB-20、JB-05 の部分完了。

---

## M3 記憶を持つ健全性の所見 の仕様

### 目的
警告を文字列ではなく記録にする。初めて出た日・続いた日数・確認済みかを持つ。

### 構成
- 新規 `src/ops/findings.py` (型)、`src/storage/repo_findings.py`、`src/ops/finding_runner.py` (実行と解消。監視の一覧 `MONITORS: tuple[Monitor, ...]` もここに置く)、`src/ops/finding_render.py` (heartbeat の文面)、`src/ui/api/health_findings.py`
- 表 `health_findings`。旗 `HEALTH_FINDINGS` (0=今の文面のまま記録だけ、1=新しい文面)。`config/runtime_flags.yaml` に登録 (code_default '0'、prod_expected '0'、values 0|1、state judging、decide_by は入れた日の 14 日後、evidence_source `table:health_findings`、judge_cmd `manual: jobs M3 移行の順 5`。1 に切り替える手順 6 の後は旗ごと削除)。M3 (束 1-5) は flags M1 (束 2-1) より先に出る。それまで旗は `os.environ.get("HEALTH_FINDINGS", "0")` で読み、compose の kuebiko に 1 行足す。M1 の移行で `flag()` に置き換える

### DDL (pg_schema.py と schema_sql.py の両方)
```sql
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
CREATE INDEX IF NOT EXISTS idx_health_findings_open ON health_findings(resolved_at, monitor);
```

### 型と監視の形
```python
Severity = Literal["info", "warn", "critical"]

@dataclass(frozen=True)
class Finding:
    key: str                     # "<area>.<name>" または "<area>.<name>:<対象>"
    severity: Severity
    title: str                   # 日本語 1 行。記事の見出しは入れない
    detail: Mapping[str, str | int | float] = field(default_factory=dict)

@dataclass(frozen=True)
class Monitor:
    name: str
    check: Callable[[RunHistoryRepository, datetime], list[Finding] | None]  # None = 確かめられなかった
```
`run_monitors(repo, monitors, *, now) -> FindingDiff(new, ongoing, resolved, failed_monitors)`:
- 返った key は upsert。解消済みの key が再び出たら `resolved_at=NULL`、`first_seen=now`、`reopen_count+1`。
- その monitor の未解消で今回返らない key は `resolved_at=now`、`resolved_by='auto'`。
- check が例外か None なら、その monitor は解消しない。`jobs.monitor_failed:<name>` (warn) を出す。
- 解消から 90 日で行を消す (daily-maintenance)。

### heartbeat の文面 (`finding_render.render`)
1. 1 行目は事実の行 (24h の run 件数・feed 数)。
2. `🆕 新規` (first_seen が 24h 以内)。critical→warn→info の順。
3. `⏳ 未解消` 古い順。各行 `title (N 日目)`。最大 15 行、残りは「ほか n 件」。
4. `✅ 解消` 24h 以内の件数と title。
5. ack 中は行を出さず「確認済み n 件」だけ。info は未解消の欄に出さない。
重要度: critical があれば high、warn があれば medium、他は low。
段上げ: `severity>=warn` かつ未確認かつ `first_seen` が 7 日以上前かつ `last_escalated_at` が 7 日以上前の行があれば、同じ heartbeat の実行で別の 1 通「未解消の所見 (7 日超)」を投稿し `last_escalated_at` を更新する。7 は定数 `ESCALATE_AFTER_DAYS`。
例外: `host.*` と `backup.*` の行は、heartbeat の本文・重要度の判定・段上げに含めない (ホストが自分で通知する)。画面と API には出す。`host.webhook_missing` だけは他の key と同じに扱う (host の設計と同じ決まり)。

### API と画面
- `GET /api/v1/health-findings?state=open|resolved|all` → `{items:[{key, monitor, severity, title, detail, first_seen, last_seen, age_days, resolved_at, ack_until, ack_note, reopen_count}]}`
- `POST /api/v1/health-findings/ack` body `{key, days: 1..90, note}`。
- `POST /api/v1/health-findings/resolve` body `{key}` (手で閉じる。次の実行でまた出れば再開)。
- 匿名公開しない。`read_only_policy.PUBLIC_GET_ALLOWLIST` に足さない (既定で拒否)。`REMOTE_WRITE_ALLOWLIST` にも足さない (ローカルのみ)。`tests/unit/test_read_only_middleware.py` に 2 件足す。
- 画面: `frontend/src/components/tabs/OperationsTab.tsx` (`/app/intel/operations`) の先頭に `HealthFindingsPanel` (新規 `frontend/src/components/HealthFindingsPanel.tsx`、props なし)。列は重要度・内容・日数・操作 (「7 日確認済みにする」「閉じる」)。`api/pages.ts` に `fetchHealthFindings` / `ackHealthFinding` / `resolveHealthFinding`。 取得の表示は surfaces の `QueryState` を使い、操作ボタンは `useCapability()` で出し分ける (surfaces の `errorNotEmpty` / `capabilityUsage` テスト)。2 つの POST は surfaces の `write_policy` の local_only の表に同じコミットで足す。 **束 1-5 の時点では `useCapability` と `write_policy` がまだ無い**。画面は今の `canEditOperationalConfig` で出し分け、POST は `REMOTE_WRITE_ALLOWLIST` に足さないことで遠隔を拒否する。`useCapability` には束 2-5、`write_policy` には束 2-6 で置き換える。

### key の一覧 (既存の監視・heartbeat の行)
条件の欄の「現行」は、今の関数の判定をそのまま使う意味。文字列を返す関数は `check_*(…) -> list[Finding]` を足し、移行後に旧 `build_*_line` を消す。
| key | 重要度 | 条件 | detail | 元の関数 |
|---|---|---|---|---|
| `sources.fetch_error:<sid>` | warn | 連続失敗が現行の閾値以上 | name, failures, last_error(160 字) | `source_health.detect_silent_feeds` |
| `sources.blocked:<sid>` | warn | JB-08 の分類 blocked | name, http_status | 新 |
| `sources.parser:<sid>` | warn | 分類 parser | name, offered | 新 |
| `sources.url_collapse:<sid>` | warn | 分類 defect (URL 重複) | name, offered, distinct | 新 |
| `sources.dead:<sid>` | info | 分類 dead | name, newest_item_at | 新 |
| `sources.filtered:<sid>` | info | 分類 filtered | name, rejections_30d | 新 |
| `sources.body_unavailable:<feed>` | warn | 現行の本文抽出の悪化 / 遮断記事が 3 件以上・24h | feed, n, sir_rate | `maintenance._check_feed_extraction_degradation`、JB-10 |
| `sources.host_blocked:<host>` | warn | host_block が open | host, until | `tools/host_block` |
| `sources.ua_degraded` | warn | degraded_no_fix | ratio | `ua_health` |
| `collect.zero_summaries:<pipeline>` | critical | 現行 (48h) | pipeline, fetched | `zero_output_watch` |
| `collect.chain_gap:<chain>` | warn | 現行 | from, to, hours | `source_health._build_chain_gap_line` |
| `collect.rss_gap` | warn | 現行 (3h 以上) | hours | `collection_gap_watch` |
| `brief.missing:<slot>` | critical | 現行 (予定 + 2h) | scheduled_at | `brief_silence` |
| `jobs.failed:<job_id>` | warn | 直近の outcome が failed | reason | M2 |
| `jobs.degraded:<job_id>` | info | 直近 3 回が全部 degraded | reason | M2 |
| `jobs.stale:<job_id>` | warn | JB-20 | last_good_at, expected | 新 |
| `jobs.recovery_gave_up:<job_id>` | critical | 復旧が 3 回失敗 | attempts | `job_recovery` |
| `jobs.monitor_failed:<monitor>` | warn | 監視が例外 | error_type | 本仕組み |
| `queue.actor_proposals` | info | 現行 (10 件以上か 14 日超) | pending, oldest_days | `_build_proposals_line` |
| `queue.translate_gave_up` | info | 7 日で 20 件以上 | count_7d, total | JB-17 |
| `queue.pending_refetch` | info | 最古が 14 日超 | count, oldest_days | JB-17 |
| `delivery.concentration:<channel>` | info | JB-11 | share_pct, n | 新 |
| `delivery.sir_drop:<feed>` | warn | JB-10 | rate_7d, rate_prior | 新 |
| `notify.unsent` | warn | 24h 超の未送信 (high/medium) | count | JB-16 |
| `eval.goldset_failed` | warn | 直近が error/partial | label, done, total | JB-05 |
| `eval.goldset_stale` | warn | rubric の版が変わり 21 日成功なし | version, days | 新 |
| `flags.drift:<NAME>` | warn | `flag_drift.find_value_drift` | expected, actual | `src/ops/flag_drift.py` |
| `flags.overdue:<NAME>` | warn | `find_overdue` | decide_by, days | 同 |
| `flags.runtime_change` | info | 現行 | summary | `src/ops/runtime_changes.py` |
| `models.external_fallback:<tier>` | warn | 現行 | count | `_build_external_tier_line` |
| `models.token_cap:<step>` | warn | 現行。対象は製品の 5 step だけで、`article_summary` の上限到達 (24h で 7/369 件、12-27) は入らない。足す | hits | `token_cap_watch` |
| `models.output_drift:<metric>` | info | 現行 | before, after | `output_drift_watch` |
| `models.triage_drift` | warn | 現行の alert 条件 | moved, sample, downgraded | weekly-triage-drift |
| `analysis.standing_stale` | warn | 現行の ⚠️ 条件 | last_evaluated | `_build_standing_line` |
| `analysis.product_stale:<product>` | warn | 現行 | last_at | `_build_product_freshness_line` |
| `data.kev_detection` | warn | 現行 | summary | `kev_detection_watch` |
| `data.kev_rederive` | info | 現行 | processed, up | `kev_rederive_watch` |
| `data.ledger_unread` | warn | 現行 | count | `ledger_unread_watch` |
| `data.fill_rate:<metric>` | warn | 現行 (日次の行と週次の監査) | ratio | `fill_rate_audit` |
| `data.rule_never_fired:<rule_id>` | info | 週次監査 | window_days | 同 |
| `data.duplicate_situations` | info | 週次監査の組が 1 件以上 | pairs, max_sim | 同 |
| `data.duplicate_body:<feed>` | info | 現行 | count | `fill_rate_sections` |
| `content.prompt_rule_violated:<rule>` | warn | governance が VIOLATED | rate | `prompt_governance` |
| `content.veto_sample` | info | 未裁定あり | unjudged | `veto_sample_job` |
| `surfaces.site_stale:<surface>` | critical | 現行 (書き出しの meta.json の古さ) **と** `data/deploy_site_last_ok.json` の古さ。今は配信の失敗を見ていない | age_hours | `site_freshness_watch` |
| `surfaces.unreachable` | critical | probe ok=False | status | `public_reachability` |
| `surfaces.probe_broken` | warn | probe_broken | error_type | 同 |
| `host.webhook_missing` | critical | JB-18 (host の点検 `webhooks` は同じ欄を読んで通知する。所見はこの monitor だけが出す) | channels | 新 |

#### 他の文書が使う key (予約)
定義は右の文書が正。ここは重複を防ぐための写し。
| key | 重要度 | 条件 | 定義 |
|---|---|---|---|
| `flags.contradiction:<NAME>` | info | `requires` / `overridden_by` の矛盾 | flags M1 |
| `config.seed_stale` | info | seed と DB の版に差がある (毎回の点検で比べる) | flags FL-12 |
| `models.artifact_mismatch` | warn | 許可期限内でない不一致が 1 件以上 | models M10 |
| `data.unregistered_table` | warn | 台帳に無い表 | data M10 |
| `data.backup_table_expired` | info | 期限切れの退避表 | data M10 |
| `data.purge_backlog` / `data.purge_failed` | warn | purge の未完・失敗 | data M10 |
| `data.event_item_without_members` | warn | メンバー 0 の事象 | data DA-17 |
| `data.merge_not_applied` | warn | 統合の未反映 | data DA-18 |
| `data.event_importance_empty` | warn | 事象の重要度が空 | data DA-08 |
| `data.orphan_rows` | warn | 孤児の行 | data M10 |
| `data.shadow_queue_stale` | info | shadow の表が積むだけ | data M10 |
| `sameness.split_suppression` | warn | 抑止した記事と根が別の割合 15% 超かつ 10 件以上 | analysis M9 |
| `sameness.double_push` / `sameness.multi_situation` / `sameness.ml_llm_disagree` | info | analysis の表 | analysis M9 |
| `host.watchdog_stale` / `host.ollama_settings` / `host.checkout_drift` / `host.maintenance_long` | warn | host の表 | host |
| `host.ollama_down` | critical | ollama が fail | host |
| `host.disk_low` | warn / critical | disk が warn / fail | host |
| `backup.stale` / `backup.failed` / `backup.offsite_stale` | warn / critical | host の表 | host |
| `backup.rehearsal_stale` | warn | host の表 | host |
| `backup.rehearsal_failed` | critical | host の表 | host |
| `bridge.token_unavailable` | warn | host HO-05 | host |
| `site.deploy_stale` | warn | 配信の印が古い (`surfaces.site_stale` は公開面の meta の古さ。別の条件) | host HO-12 |
| `surfaces.export_unknown_key` | warn | 書き出しで未知の欄を落とした | surfaces M6 |
| `content.gate_silent` | info | 旗が 0 でない検査器の対象の生成が 7 日で 100 件以上あるのに `content_gate_failed` が 10 件以上 | content M13 |
| `content.default_value_share:<field>` | info | 既定値の割合がしきい値を超えた (article_type・editorial_stance・triage_fallback) | inducement_steps IS-12 |

`host.*` と `backup.*` は host の監視が自分で通知する。M3 の投稿と段上げには `host.webhook_missing` だけを含める (上の heartbeat の文面の例外)。

`<sid>` は `sha1(source_key)[:10]`。`flags.*`・`data.*`・`models.*`・`host.*`・`surfaces.*`・`content.*`・`sameness.*`・`backup.*`・`bridge.*`・`site.*`・`config.*` の接頭辞は他の台帳が足してよい。足すときは monitor を 1 つ書き `MONITORS` に登録する。

AGENTS.md §7 に足す行: 「新しい見張りは heartbeat の文字列を足さない。`src/ops/findings.py` の Monitor として key・重要度・条件・直し方を書いて登録する。」

### 移行の順 (1 行 = 1 コミット)
1. `feat: add health_findings table, models and repo`
2. `feat: run monitors in heartbeat (record only)` (HEALTH_FINDINGS=0。文面は旧)
3. 監視を 1 つずつ: brief → collect (chain_gap, rss_gap, zero) → flags → sources → queue → models → analysis/data → surfaces → 週次監査 (`refactor: <name> watch returns findings`)
4. `feat: findings API and operations panel`
5. `feat: render heartbeat from findings` (旗 1)。3 日 `#ops` を見て問題なければ 6
6. `refactor: remove string heartbeat lines` (旧 `build_*_line` と `build_heartbeat_text` の引数、旗を削除)

週次の監査は週 1 回しか走らない。`run_monitors` は monitor 単位なので、週次ジョブの終わりに自分の monitor だけを渡して呼ぶ。

### テスト
- `tests/unit/test_findings.py::test_keeps_first_seen`
- `…::test_absent_key_is_resolved`
- `…::test_failed_monitor_does_not_resolve`
- `…::test_reopen_resets_first_seen`
- `…::test_render_new_before_old`
- `…::test_ack_hides_until_expiry`
- `…::test_escalation_after_seven_days_once_per_week`

### 戻し方
`HEALTH_FINDINGS=0` で旧文面。手順 6 の後は revert。表は残してよい。

### この仕組みで解決する項目
JB-12 (本体)。JB-08・09・11・15・17・20 の表示。他の台帳の見張り。

---

## JB-01 開発ツールが本番コンテナを止めたままにした (収集の空白)
- 重大度・規模: HIGH・S　依存: JB-02 (M4)、M2
- 現状: 12-25 19:35〜翌 06:02 と 12-26 10:29〜22:33 は `docker stop kuebiko` が原因 (12-27 確認、別ツールの実行記録と job_run_log の空白が一致)。停止の API は既にある: `POST /api/v1/jobs/{id}/toggle` (`src/ui/api/jobs.py` ~207)。`scripts/gpu_window/pstop.py` はこれを使う。チェーンの段は toggle できない。足りないのは「期限が来たら自動で戻る停止」。今の戻しは呼び手のプロセスに頼る。
- 原因: 評価のためにアプリごと止めた。禁止の規則が無い。止まらず待つ仕組みが無い。
- 変更:
  1. 新規 `src/ops/maintenance_pause.py`: `active_pause(now: datetime, path: Path = Path("data/maintenance_pause.json")) -> PauseInfo | None`。`PauseInfo(until: datetime, reason: str)`。印の書式の正は host の設計 (M4): `{"version":1,"mode":"jobs"|"container","since_epoch","until_epoch","reason","token","stopped_jobs"}`。アプリが読むのは `since_epoch`・`until_epoch`・`reason` (`until` は `until_epoch` から作る)。ファイルが無い・壊れている・期限切れは None (壊れは warning)。`until_epoch - since_epoch` が 14400 秒 (4 時間) を超える分は `since_epoch + 14400` に切る (定数 `MAX_PAUSE_SECONDS=14400`)。
  2. `src/ui/app.py` `_heavy_aware` と `run_named_pipeline`: 手動でない起動で pause があれば走らせない。outcome は skipped `maintenance` (M2 の on_skip は `maintenance`)。本項 (束 1-3) は M2 (束 1-5) より先に出るので、それまで段は今の形 `{"skipped": "maintenance"}` を返し、単独の bespoke ジョブは `record_job_run(status="succeeded", detail="skipped maintenance")` で残す。M2 で outcome に置き換える。テストと確認もこの時点の形で見る。cron の bespoke ジョブは `_tracked` の先頭で同じ判定。`daily-heartbeat` と `public-reachability` は止めない。
  3. `GET /api/v1/health-status` (`src/ui/api/pages.py` ~421) の返り値に `collection: {last_success_at: str|null, age_minutes: int|null, maintenance_until: str|null}` を足す。`runs` 表の `pipeline='direct-rss-fetch' AND status IN ('succeeded','partial_failure') AND dry_run=false` の最新 `started_at`。60 秒の SWR は今のまま。`load_error` の枝にも入れる。repo に `last_successful_run_at(pipeline: str) -> datetime | None` を足す。
  4. AGENTS.md §7 に次の文をそのまま足す (repo M12: `prod_pause.sh`・`deploy_app.sh` ができる前に入れる場合は、script 名の文を除き、できた時に足す):
     > **本番コンテナ (kuebiko) を `docker stop` / `docker compose stop` しない。** GPU を空けるときは `scripts/prod_pause.sh` (M4。`pstop.py` を置き換える) でジョブだけを止める。停止には必ず期限が付く (`data/maintenance_pause.json` の `until_epoch`、最長 4 時間)。デプロイは `scripts/deploy_app.sh`。コンテナの停止が要る作業は利用者の承認を取り、終わりの時刻を先に伝える。
- データの移行: なし
- テスト: `tests/unit/test_maintenance_pause.py::test_expired_marker_is_inactive`、`::test_until_is_capped`、`tests/unit/test_health_status_api.py::test_collection_age_from_latest_rss_run`、`tests/unit/test_bespoke_jobs.py::test_paused_scheduled_job_records_skipped`
- 確認: `curl -s http://127.0.0.1:8001/api/v1/health-status` の `collection.age_minutes` が 0〜70 (昼)。印を 5 分で置くと次の毎時が `skipped maintenance` になり、期限後は戻る。
- 戻し方: revert。印ファイルを消せば即時に解除。
- 完了の条件: 印がある間は定時の収集が走らず、期限で自動的に戻る。health-status に収集の経過が出る。
- 利用者の判断: なし (アプリの停止をエージェントに許さない、を推奨どおり規則にする)
- コミット: `feat: expiring maintenance pause honored by scheduler` / `feat: report last collection age in health-status` / `docs: forbid stopping the app container`

## JB-02 アプリが止まると見張りも止まる
- 重大度・規模: HIGH・M　依存: M4 (host 台帳 HO-03/04 が持ち主)、JB-01
- 現状: 見張りはすべてアプリ内。`scripts/orbstack_watchdog.sh` は docker の応答だけを見る (12-27 確認)。
- 原因: 「コンテナが止まった」を見る持ち主がいない。
- 変更: host 側の本体は host の設計に従う。アプリ側は JB-01 の 3 (`collection.age_minutes`) を提供する。host への要件: 収集の経過の閾値は **240 分**以上にする (重い帯の見送りは rss で最長 3 時間、JB-19。成功した run どうしの間隔は最長 4 時間 = 240 分で、次の run が終わるまでの所要が加わるので 240 分を超えうる（12-27 再計算）)。保守の印の扱いは host の定義に従う (`mode=container` の印だけが通知と自動起動を止める。`mode=jobs` は止めない)。host の点検表の閾値も 240 分。
- データの移行: なし
- テスト: JB-01 に含む
- 確認: host の設計の確認に従う
- 戻し方: host の旗
- 完了の条件: コンテナ停止が 15 分 (5 分間隔で 3 回) で通知される (host 側)。
- 利用者の判断: 自動再起動するか。推奨は host の設計の値 (15 分で通知、約 30 分で `container` の印が無ければ起動)。通知だけにする場合は host の起動処理を外す。
- コミット: host 台帳が持つ

## JB-03 遅れて作ったブリーフが生成した日の名前になる
- 重大度・規模: MEDIUM・M　依存: M2
- 現状: `src/pipeline/runners.py:423` `period_label = _today_label()`。12-26 の夕版が「12-27」で保存された (daily_briefs、12-27 確認)。
- 原因: 復旧の再実行に「本来の予定時刻」が渡らない。
- 変更 (予定時刻を端まで渡す。すべて既定 None で今の挙動):
  1. `src/scheduler/job_recovery.py`: `last_scheduled_fire(job: JobDef, now: datetime) -> datetime | None` を足す (cron のみ。`brief_silence._latest_due` を grace=0 でこの関数に移し、brief_silence も使う)。`run_job_recovery` は pipeline ジョブで `scheduler.trigger_now(job.id, source="recovery", scheduled_for=…)`。
  2. `src/scheduler/scheduler.py` `trigger_now(self, job_id=DAILY_JOB_ID, *, source="manual", scheduled_for: datetime | None = None) -> datetime`。pipeline ジョブの kwargs にだけ、None でないとき `scheduled_for` を足す。
  3. 同 ~344 の `_run(name=sp.name, *, manual=False, trigger="manual", scheduled_for: datetime | None = None)`。None でないときだけ `runner(..., scheduled_for=…)`。
  4. `src/ui/app.py` `run_named_pipeline(..., deadline=None, scheduled_for: datetime | None = None)` と `run_pipeline_to_end(name, *, manual, trigger, scheduled_for=None)`。
  5. `src/ui/services/pipeline_runner.py` `start_subprocess_run(..., deadline=None, scheduled_for=None)` → `_subprocess_lifecycle(..., scheduled_for)` → `args.extend(["--scheduled-for", scheduled_for.isoformat()])`。
  6. `src/main.py` に `--scheduled-for` (`type=datetime.fromisoformat`、既定 None)。`run_default(..., scheduled_for=None)` → `src/pipeline/dispatch.py` ~131 → `_run_daily_brief_default(..., scheduled_for: datetime | None = None)`。
  7. `runners.py`: `now = datetime.now(UTC)`。`slot_at = scheduled_for or now`。`period_label = slot_at.astimezone(JST).strftime("%Y-%m-%d")`。`late_hours = max(0, ceil((now - slot_at)/1h))`。`late_hours >= 2` なら message.title の末尾に ` (遅延生成 MM-DD HH:MM。内容は生成時点まで)`。`collect_pir_focus_sections(lookback_hours=24 + late)`、`collect_high_threats` / `_safe_other_channels` / `_safe_alert_digest` の lookback は `(24 if is_morning else 13) + late` (late は 2 未満なら 0)。
  - **状況総括 (`generate_synthesis`) には過去の時刻を渡さない。** 台帳を書き換えるため。2 巡目の調査の「now を通す」は採らない。
  8. 追い越し: `job_recovery` で、夕版は次の朝版の予定時刻が、朝版は次の夕版の予定時刻が過ぎていれば起動せず、`record_job_run(job.id, status="succeeded", outcome=JobOutcome("skipped", reason="superseded"))`。同じ欠落を毎回記録しないよう、直近の記録が同じ予定時刻の superseded なら書かない (detail に予定時刻を入れて比べる)。
- データの移行: なし (過去の 2 行は直さない)
- テスト: `tests/unit/test_daily_brief_runner.py::test_late_evening_keeps_slot_date`、`::test_late_lookback_covers_slot_window`、`tests/unit/test_job_recovery.py::test_recovery_passes_scheduled_for`、`::test_superseded_brief_is_skipped`、`tests/unit/test_main_args.py::test_scheduled_for_parsed`
- 確認: dry-run で `python -m src.main --pipeline evening-brief --dry-run --scheduled-for 2026-12-27T19:30:00+09:00` を**利用者の許可の後** (LLM を使う) に流し、題名の日付を見る。
- 戻し方: revert
- 完了の条件: 12 時間遅れの復旧でも日付が予定の日になる。
- 利用者の判断: なし (次の版の前なら「遅延生成」を付けて送る)
- コミット: `fix: keep scheduled slot date for recovered briefs` / `fix: skip briefs superseded by the next slot`

## JB-04 見送り・内部の失敗・段の失敗が「成功」になる
- 重大度・規模: HIGH・M　依存: M2
- 現状: goldset の 1 件は c0060e5c で修正済。残りは M2 の表のとおり (12-27 に全 job の関数を読んで確認)。14 日でチェーンは 306/306 と 308/308 が成功。goldset は 12-26 23:12 の失敗通知と同じ時刻の `job_last_run` が succeeded。
- 原因: 状態を「例外が出たか」で決めている。
- 変更: M2 の移行 1〜7 がそのまま作業。ここで追加の判断は無い。
- データの移行: なし
- テスト: M2 の一覧
- 確認: `SET statement_timeout='20s'; SELECT job_id, outcome, count(*) FROM job_run_log WHERE ran_at::timestamptz > now() - interval '24 hours' AND outcome IS NOT NULL GROUP BY 1,2 ORDER BY 1,2 LIMIT 100;` で `empty`/`skipped` が出る (`ran_at` は text なので型を変えて比べる)。
- 戻し方: revert
- 完了の条件: 全 job_id の直近の行に outcome がある。
- 利用者の判断: なし
- コミット: M2 の列

## JB-05 goldset の週次評価が 30 分の打ち切りで終わらない
- 重大度・規模: MEDIUM・M　依存: M2、M3
- 現状: `src/eval/goldset_cron.py` `_RUN_TIMEOUT_SEC=1800`。86 件・約 33 秒/件で 1 run 約 47 分。08-22 以降の成功なし (12-27 確認)。
- 原因: 件数に依らない打ち切り。途中の結果を使わない。理由を捨てる。
- 変更:
  1. `scripts/eval_goldset.py`: `run` に `--resume`。`_run_all(..., resume: bool = False)`: 出力があれば `_error` の無い行の `article_id` を読み、残りだけを追記 (`open("a")`)。
  2. `goldset_cron.py`: `_PER_ITEM_BUDGET_SECONDS = 60`、`run_budget = max(1800, items * 60)`、`_TOTAL_BUDGET_SECONDS = 135*60`。各 run の timeout は `min(run_budget, 全体の残り)`。全部の run に `--resume`。
  3. 旧版の再利用: `data/eval/runs/cron-v{prev}-a.jsonl` (前回の新版の run) が全件そろっていれば `label_prev` として使い、旧版は走らせない。
  4. `_run_script`: stderr を PIPE にし末尾 2000 字を返す (`-> tuple[int, str, str]`)。timeout では `proc.kill()` の後 `await proc.wait()`。失敗の通知に `n/total` と理由の最後の行を入れる。
  5. 時間切れで残りがある場合は status `partial` (M2 で degraded)。通知はしない。所見 `eval.goldset_failed` (warn、detail: label, done, total)。
  6. `_RECENT_DAYS` 14 → 28 (翌週に再開できる)。
  7. `job_registry.py` ~296: `hour=3, minute=45, max_runtime_minutes=150`。
- データの移行: なし。途中の `cron-v7.jsonl` はそのまま再開に使える (版が同じとき)。
- テスト: `tests/unit/test_goldset_cron.py::test_budget_scales_with_items`、`::test_partial_output_is_resumed`、`::test_reuses_previous_version_run`、`::test_failure_notice_contains_reason`
- 確認: 次の土曜の後に `data/eval/runs/` の行数が 86、`tuning_evals` に `goldset_cutover` の行が増える。
- 戻し方: revert と job の時刻を 04:45 に戻す
- 完了の条件: rubric の版の切替 1 回につき判定が 1 件残る。
- 利用者の判断: なし (週の GPU は約 1.6〜2.4 時間)
- コミット: `fix: resume goldset runs within a scaled budget` / `fix: include failure reason in goldset notice`

## JB-06 URL の正規化が断片を落とし、GCP の速報が全部「既読」になる
- 重大度・規模: HIGH・S　依存: なし (所見は M3)
- 現状: `src/tools/url_normalizer.py:53-96` は断片を落とす。GCP の項目の link は同じページの `#gcp-2026-NNN` だけが違う。90 日で保存 0 (12-27 確認)。feed は 14 日以内の項目を持つ (2 巡目の調査)。feed 自体の本文量は**未確認** (保存していない。外部への取得が要る)。過去に保存した GCP の本文は 100,000 字で 54 件、20,000 字で 34 件の速報 ID を含む (ページ全体)。100,000 字の行は `prefetch` なので、その時の feed の概要は 600 字未満だった。
- 原因: 断片が項目の識別子である媒体がある。
- 変更 (**`normalize_url` と `url_hash` は変えない**。変えると過去の全 URL の hash が動き、再投稿が起きる。呼び手は src に 12 行あり (12-27)、引数を足すと食い違う):
  1. `FeedDef` (`src/tools/direct_rss_source.py` ~75) に `keep_fragment: bool = False`。
  2. `_entry_to_article` (~206): `feed.keep_fragment` かつ link に断片があるとき、link を `?kb_item=<断片を quote>` を足した URL に書き換える (既にクエリがあれば `&`)。断片は残す。`url_hash` はクエリで区別できるので、他の場所は何も変えない。定数 `FRAGMENT_ITEM_PARAM = "kb_item"`。
  3. 同じ枝で、`Article.body_text` に **必ず** 値を入れる: feed の本文を `strip_html` した文。空なら見出し。`body_text` があれば thin の先行取得 (`filters.py` ~556) と本文抽出 (`briefing.py` ~126) はページを取りに行かない。取りに行くと全項目の一覧が本文になる。短い項目は `_thin_body_probe_reason` で落ちうるので、`keep_fragment` の項目は probe を飛ばす。長さは rss_source のログ `rss_fragment_item_length` に数だけ出す。
  4. 設定: `config/sources/feeds.yaml` ~294 の GCP に `keep_fragment: true` (新規環境用)。本番は DB が正なので、コンテナ内で 1 回だけ (**DB 書き込み・承認**):
     ```python
     from src.sources.source_store import load_entries, save_entries
     es = load_entries("rss")
     new = [{**e, "keep_fragment": True} if e.get("name") == "GCP Security Bulletins" else e for e in es]
     save_entries("rss", new, note="keep_fragment for GCP bulletins")
     ```
  5. `_source_manager.py` の保存が未知のキーを落とさないことをテストで固定。
- データの移行: なし。新しい URL は hash が別になるので、旧 dedup 行は消さない (2 巡目の調査の「1 行削除」は不要)。取り戻すのは直近 14 日の項目だけ (`DEFAULT_UNSEEN_MAX_AGE_DAYS`)。
- 他の該当の探し方: 失われた項目は DB に残らないので、取得時の指標で見つける (JB-08 の `items_offered` と `items_distinct`)。保存済みの確認は:
  ```sql
  SET statement_timeout='20s';
  SELECT feed_title, split_part(url,'#',1) AS base, count(DISTINCT url) AS urls, count(DISTINCT article_id) AS ids
  FROM articles WHERE url LIKE '%#%' AND created_at::timestamptz > now() - interval '90 days'
  GROUP BY 1,2 HAVING count(DISTINCT article_id) > 1 ORDER BY ids DESC LIMIT 30;
  ```
  feed 単位の検出 (JB-08 の列が入った後):
  ```sql
  SELECT name, items_offered, items_distinct FROM source_fetch_health
  WHERE items_distinct < items_offered ORDER BY items_offered - items_distinct DESC LIMIT 30;
  ```
  JPCERT の週次報告は 1 本の頁に `#` の項目が並ぶ。今は別の article_id で保存されている。週次報告を項目に分けたいかは別の話なので旗を付けない。
- テスト: `tests/unit/test_direct_rss_source.py::test_keep_fragment_items_hash_distinct`、`::test_default_feed_still_collapses_fragment`、`::test_fragment_item_uses_feed_body`、`::test_fragment_item_with_empty_summary_uses_title`
- 確認: 次の毎時の後、`SELECT count(*) FROM dedup_seen_urls WHERE url LIKE '%support/bulletins%kb_item=%';` が 1 以上。
- 戻し方: DB の設定を 1 つ前の版へ (`config-history` の feeds)、コードは revert。
- 完了の条件: GCP の新しい速報が articles か triage の落選一覧に現れる。
- 利用者の判断: なし
- コミット: `fix: keep fragment identity for feeds that need it`

## JB-07 Qualys の記事の URL がカテゴリの頁になる
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: dedup_seen_urls の blog.qualys.com は `/category/*` だけ。最後の保存は 08-20 (12-27 確認)。保存された行を見ると、feedparser が返す `link` は `/category/…` で、`id` は `https://blog.qualys.com/?p=NNN` (article_id と dedup の行で 12-27 確認)。下の条件 (b) で直る。影響が確認できた媒体は GCP と Qualys だけ (dedup 53,361 行の URL を走査。保存前に落ちた項目は行が残らないので、他が無いことまでは言えない)。
- 原因: 項目の link が固有でないことを確かめていない。
- 変更:
  0. 追加の取得は不要。
  1. `src/tools/direct_rss_source.py` `_fetch_one_feed` (~305-350): entries から link の出現数を数え、`_pick_link(entry, counts) -> str` を作る。次のどれかで `entry.id` が `http(s)` かつ link と同じ host なら `entry.id` を使う: (a) 同じ link が 2 件以上ある (b) link の path が `/category/` か `/tag/` を含む。`_entry_to_article(entry, feed, link: str)` に渡す。
  2. 置き換えた件数をログ `rss_duplicate_links` (feed, n)。
- データの移行: なし。guid の URL は別の hash になる。`/category/*` の 4 行は害が無いので残す (2 巡目の調査の削除は不要)。
- テスト: `::test_duplicate_entry_links_fall_back_to_guid`、`::test_category_link_falls_back_to_guid`、`::test_non_url_guid_is_not_used`
- 確認: 次の毎時の後、`dedup_seen_urls` に blog.qualys.com の `/category/` でない行が増える。
- 戻し方: revert
- 完了の条件: 14 日以内の Qualys の記事が保存か落選一覧に出る。
- 利用者の判断: なし
- コミット: `fix: fall back to guid permalink for non-unique entry links`

## JB-08 30 日成果ゼロの 21 ソースが「OK」に見える
- 重大度・規模: MEDIUM・M　依存: M3、JB-06、JB-07
- 現状: 「健全」は「取得して 1 件以上読めた」だけ。原因は下の表 (2 巡目の調査の表を 12-27 の保存データで直した)。有効な 174 ソース (rss 147・scraper 24・sitemap 3) のうち 30 日で 0 件は 21、90 日で 0 件は 7。
- 原因: 項目の新しさ・URL の固有性・選別の結果を記録していない。
- 変更:
  1. `source_fetch_health` に列を足す (pg_schema.py ~609、schema_sql.py ~150、repo_base の ALTER):
     ```sql
     ALTER TABLE source_fetch_health ADD COLUMN IF NOT EXISTS newest_item_at TEXT;
     ALTER TABLE source_fetch_health ADD COLUMN IF NOT EXISTS items_offered INTEGER NOT NULL DEFAULT 0;
     ALTER TABLE source_fetch_health ADD COLUMN IF NOT EXISTS items_distinct INTEGER NOT NULL DEFAULT 0;
     ALTER TABLE source_fetch_health ADD COLUMN IF NOT EXISTS last_http_status INTEGER;
     ```
  2. `SourceFetchOutcome` (`src/tools/source_fetch_outcome.py`) に同じ 4 フィールド (既定値つき)。`as_row()` を 9 要素にし、`upsert_source_fetch_health` (`repo_dedup.py:107`) を合わせる。`persistence.py` ~920 の後方互換の tuple も直す。RSS は entries から (日付の無い項目は newest_item_at=NULL)、`items_distinct=len({url_hash(link)})`。HTTP の失敗は status を入れる。html/sitemap は抽出した link 数。
  3. 新規 `src/ui/services/source_class.py`: `classify_source(h, last_article_at, rejections_30d, *, now) -> Literal["ok","blocked","fetch_error","parser","url_collapse","dead","quiet","filtered","no_yield"]`。上から順: 直近 30 日に保存あり→ok。status 401/403/429 かつ失敗 3 以上→blocked。失敗 3 以上→fetch_error。成功だが offered=0→parser。offered>distinct→url_collapse。newest が 90 日超→dead。newest が 30 日超→quiet。落選が 1 件以上→filtered。他→no_yield。
  4. UI: `pages.py` ~607 の `s_row["health"]` に `class`・`newest_item_at`・`items_offered`・`items_distinct` を足す。購読ソース画面の状態の札を class で出す (語は `src/vocab/registry.py` に `source_health_class`: 正常/遮断/取得失敗/抽出失敗/URL 重複/配信停止/更新なし/選別で全落ち/原因不明)。
  5. heartbeat は「沈黙 28/144」を消し、M3 の `sources.*` にする。
- データの移行: なし (次の取得で埋まる)
- テスト: `tests/unit/test_source_class.py::test_each_class` (9 型)、`tests/unit/test_direct_rss_source.py::test_outcome_records_newest_and_distinct`
- 確認: 1 日後 `SELECT name, items_offered, items_distinct, newest_item_at FROM source_fetch_health ORDER BY updated_at DESC LIMIT 10;` が埋まる。
- 戻し方: revert (列は残す)
- 完了の条件: 成果ゼロの全ソースに class が 1 つ付く。
- 取り下げ: lookout の無効化 (2 巡目の調査の「遮断・停止」の分類)。理由: 6 件を取得してすべて既知で、止まっていない。残す。
- 利用者の判断: 死んだ feed の扱い。推奨は「移転先があれば URL を替え、無ければ無効化」。全部残す場合は `sources.dead` を ack する運用になる。
- ソースごとの処置 (URL の差し替えと無効化は購読ソース画面で利用者が行う):
  | ソース | class | 処置 |
  |---|---|---|
  | GCP Security Bulletins | url_collapse | JB-06 |
  | Qualys Security Blog | url_collapse | JB-07 |
  | The Citizen Lab | filtered | 残す。落選一覧を 17 件読み、誤りがあれば選別の台帳へ |
  | Wilson Center | filtered / quiet (12-27 は 10 件を取得して全部既知。最後の新着 12-15。取得失敗は 11-03 が最後) | 残す |
  | Claroty Team82 | quiet (9 件を取得して全部既知。最後の新着 10-14) | 残す。一覧の頁に抽出分より新しい記事が無いかを 1 回見る |
  | lookout | quiet (6 件を取得して全部既知。最後の新着 11-09) | 残す。同上 |
  | NICTER (sitemap) | quiet (70 URL を取得して全部既知) | 残す。RSS と重なるので 1 本にする |
  | bellingcat | filtered (日付なし) | 残す |
  | Synacktiv | filtered (日付なし) | 残す |
  | CSIS ChinaPower | quiet | 残す |
  | watchTowr | quiet | 残す |
  | Binarly | quiet | 残す |
  | macnica research blog | quiet | 残す |
  | OWASP GenAI | quiet | 残す |
  | S2W TALON | quiet/移転 | 移転先を探して URL 差し替え |
  | NSHC ThreatRecon | dead | 無効化 |
  | Permiso | dead | 移転先を探し、無ければ無効化 |
  | Intrusion Truth | dead | 無効化 |
  | Red Canary | dead (この URL) | 現行の feed URL に差し替え |
  | Trend "Research, News, and Perspective" | no_yield (原因不明) | 新列で 2 週観察。12-04 の 1 件が選ばれなかった理由は未解明 |
  21 件目は NICTER の 2 本目: RSS (`NICTER Blog`) と sitemap の watcher (`NICTER blog`) が別の行 (12-27 に DB で確認)。表は 1 行にまとめた。どちらか 1 本を残す。
- コミット: `feat: record item freshness and uniqueness per source` / `feat: classify silent sources`

## JB-09 古い URL・名前の健全性の行が消えない
- 重大度・規模: LOW・S　依存: なし
- 現状: 行 194 に対し有効 174 (12-27)。
- 原因: key が URL。変更で新しい key ができる。
- 変更: 2 巡目の調査の「登録に無い key を消す」はやめ、年齢で消す (内蔵の bespoke scraper を誤って消さないため)。`repo_dedup.py` に `purge_stale_source_health(days: int = 30) -> int` (`DELETE FROM source_fetch_health WHERE updated_at < ?`)。`maintenance.run_daily_maintenance` から呼ぶ。M10 の data registry ができたらそこに 30 日で登録する。
- データの移行: 初回の daily-maintenance が行う。退避は日次 pg_dump。確認: `SELECT count(*) FROM source_fetch_health WHERE updated_at::timestamptz < now() - interval '30 days';` が 0。
- テスト: `tests/unit/test_maintenance.py::test_purges_stale_source_health`
- 確認: 上の SELECT
- 戻し方: 行は次の取得で作り直される
- 完了の条件: 30 日更新の無い行が 0。
- 利用者の判断: なし
- コミット: `chore: purge stale source health rows`

## JB-10 遮断された媒体で、被害国の補完・SIR・alert が黙って消える
- 重大度・規模: HIGH・M　依存: なし (所見は M3)
- 現状: `src/pipeline/briefing.py` ~1064 `if extraction_failure_reason not in DENIED_REASONS:` が決定的な補完 `_fill_victim_country` を飛ばす。12-11 以降、その媒体の遮断記事 89 件中 SIR 4 件。純関数を遮断の投稿 41 件に当てると 14 件が JP (規則 jp_legal_form) (12-27)。41 件の見出しを全部読んだ: 14 件はすべて日本の組織の被害 (誤り 0/14)。国が空のまま残る 23 件のうち 21 件も日本の組織の被害だった。**この規則で拾えるのは 35 件中 14 件 (40%)**。短い遮断記事は `_thin_body_probe_reason` (~146) で今も落ちる。
- 原因: 推測を消す対策 (12-25) が、LLM でない補完まで止めた。
- 変更:
  1. 旗 `DENIED_DETERMINISTIC_FILL`: `shadow` (既定) / `1` / `0`。`src/tools/env.py` の flag() (M1) で読み、`config/runtime_flags.yaml` に登録する (code_default 'shadow'、prod_expected 'shadow'、values shadow|1|0、state shadow、decide_by は入れた日の 21 日後、evidence_source `shadow_event:denied_victim_fill_shadow`、judge_cmd `uv run python scripts/replay_denied_fill.py`)。compose の行は M1 の生成。`src/ops/shadow_event_sink.py` の許可リストに `denied_victim_fill_shadow` を足す。M1 より先に入れる場合は `os.environ.get` で読み compose に 1 行足し、M1 の移行で置き換える。
  2. `briefing.py` ~1064 を次にする:
     ```python
     if extraction_failure_reason not in DENIED_REASONS:
         victim_country_iso, victim_country_raw = _fill_victim_country(…)   # 現状のまま
     else:
         victim_country_iso, victim_country_raw = fill_denied_victim_country(
             summary, article.title or "", body, victim_country_iso, victim_country_raw,
             article_id=article.id)
     ```
  3. `src/pipeline/denied_body_grounding.py` に `fill_denied_victim_country(summary, title, feed_text, country_iso, country_raw, *, article_id) -> tuple[str|None, str|None]`。`country_iso` があれば何もしない。`infer_victim_country` に渡すのは: `title`=元の見出し、`summary`=`feed_text` (配信元の概要。**LLM の要約は渡さない**)、`victim_orgs`=clamp 後 (原文にある組織だけ)、`article_type`/`category`=判定値、`org_history=None`。採用する規則は `DENIED_SAFE_RULES = {"jp_legal_form", "jp_notice_title"}` だけ (`org_legal_suffix`・`org_history` は影の記録のみ)。mode が `shadow` なら log `denied_victim_fill_shadow` (article_id, rule, iso) だけで値は変えない。
  4. 短い遮断記事を落とさない: ~147 の呼び出しを `if degenerate is None and extraction_failure_reason not in DENIED_REASONS:` にする。これは旗に依らず適用 (`_degenerate_body_reason` は既に thin_body を遮断記事に当てない。probe もそろえる)。見出しと概要だけの記事の配信が増える。
  5. 「本文未取得」の表示: `briefing.py` ~1273 の隣で `if extraction_failure_reason in DENIED_REASONS: metadata["_article_body_unavailable"] = True`。`src/tools/discord_publisher.py` `_set_footer` (~969) の bits に `"本文未取得 (見出しと配信元の概要のみ)"`。複数事象の経路 (`_build_multi_embed_webhooks`) は RSS の記事では使わないので変えない。Web: `frontend/src/components/ArticlePeek.tsx` に、`extraction_failure_reason` が `host_blocked` か `access_denied` のとき同じ文の札を出す (API は `articles_feed.py` ~617 が返している)。routing の規則は変えない。
  6. 所見: `sources.body_unavailable:<feed>` (24h で遮断 3 件以上、warn、detail: n, sir_rate)、`sources.host_blocked:<host>`、`delivery.sir_drop:<feed>` (直近 7 日の SIR 付与率が前 28 日の半分未満、かつ 7 日の件数 20 以上)。
- 影の測定と合格線:
  - `scripts/replay_denied_fill.py` (新規・読み取りのみ): `status='posted' AND extraction_failure_reason IN ('host_blocked','access_denied')` の行の `title`・`body` (=配信元の概要)・保存済みの組織で `infer_victim_country` を呼び、article_id・規則・国だけを出す。12-27 時点の 41 行から始める。
  - 影は**最短 7 日かつ発火 30 件以上** (再生分を含む)。発火した行を実装の担当が見出しと概要で「日本の組織が被害者か」を判定し、利用者が固定の 20 件を読む (`verification.md` 2.5 の順。bridge の裁定は割れた行だけ)。
  - 合格: 誤りが発火の 4% 以下 (30 件で 1 件まで)。`jp_legal_form` が、報告した会社や販売元の「株式会社」で JP にした例が 2 件以上なら不合格。
- データの移行 (旗 1 の後、**DB 書き込み・承認**): 再配信はしない。`replay_denied_fill.py --apply` が `victim_country_iso` が空の該当行だけを更新し、`victim_country_raw='inferred:<rule>'`。先に、更新の対象になりうる行を全部 (期間で絞らない)、`SELECT article_id, victim_country_iso, victim_country_raw FROM articles WHERE extraction_failure_reason IN ('host_blocked','access_denied') AND coalesce(victim_country_iso,'')='';` で `data/eval/denied_fill_backup.csv` へ退避。その後 pir-entity-rebuild を 1 回手動実行。確認: 同じ条件で `victim_country_iso='JP'` の件数と `article_entities` の `entity_type='pir'` の件数。
- テスト: `tests/unit/test_denied_body_grounding.py::test_fill_uses_feed_text_not_llm_summary`、`::test_shadow_does_not_change_values`、`::test_only_safe_rules_apply`、`tests/unit/test_briefing.py::test_denied_short_item_skips_thin_probe`、`tests/unit/test_discord_publisher.py::test_footer_marks_body_unavailable`、`frontend ArticlePeek.test.tsx` に札 1 件
- 確認: `docker logs --since 24h kuebiko 2>&1 | grep -c denied_victim_fill_shadow`
- 戻し方: `DENIED_DETERMINISTIC_FILL=0`。backfill は退避 CSV から戻す。
- 完了の条件: `jp_legal_form`・`jp_notice_title` が当たる遮断記事に JP と SIR が付き、alert の経路に乗る。当たらない分 (12-27 の標本で 6 割) は残る。札は全部の遮断記事に出る。残りは代替ソース (JB-11) で補う。
- 利用者の判断: 見出しと概要だけの根拠で alert にするか。推奨は合格線を満たした規則に限り「本文未取得」を付けて alert。しない場合は旗を shadow のままにし、代替ソース (JB-11) だけ行う。遮断の回避はしない。
- コミット: `fix: keep short denied articles` / `feat: shadow deterministic victim country for denied articles` / `feat: label articles without body` / (合格後) `chore: enable denied victim fill`

## JB-11 2 つのチャンネルが 1 つの媒体に依存する
- 重大度・規模: HIGH (構造)・S (所見) + 利用者の作業　依存: M3、JB-10
- 現状: 30 日で alert の 65.9%、japan_watch の 65.3% が 1 媒体。vuln は最大 13.1%、watch は 9.7% (12-27)。
  12-25 09:07 の遮断の後 2.39 日の alert は 19 件。前の金土日と比べた期待値は 35 件で、差は 16 件。内訳: 首位の媒体の本文取得失敗 +17.9、同じ媒体で国と SIR が空 +12.0、同じ媒体の別ルール +1.1、同じ媒体の件数が多かった分 -14.3、他の媒体の件数減 +6.8、他の媒体の配信率が高かった分 -7.5 (合計 16.0)。平日を含む 14 日と比べると期待値は 65 件・差は 46 件になる。曜日の影響が大きいので、数は幅で読む。
- 注意: この分解は、後の期間が 2.39 日で年末と重なる。alert の減少を故障のせいと断定しない。**2027-01 の中旬に平日を含む期間で測り直す**。被害国を見出しから補う決定論の直し (JB-10) は、この結果に関係なく行う。
- 原因: 日本企業の漏えいを速く本文つきで出すのが実質 1 媒体。集中を測る行が無い。
- 変更: `src/ops/` に monitor `delivery`: 30 日の `posted_channel` ごとに feed の首位の割合を計算。`alert`・`japan_watch` で件数 50 以上かつ 50% 超なら `delivery.concentration:<channel>` (info、detail: share_pct, n)。定数 `CONCENTRATION_SHARE=0.5`、`CONCENTRATION_MIN_N=50`。
- データの移行: なし
- テスト: `tests/unit/test_delivery_monitor.py::test_concentration_over_half_is_reported`
- 確認: heartbeat に 2 行出る
- 戻し方: monitor の登録を外す
- 完了の条件: 集中が所見として見え、利用者が代替を決める。
- 利用者の判断: どの代替ソースを足すか。候補は既に購読している JPCERT・Security NEXT・ScanNetSecurity・piyolog の取り分を測ってから、足りない種類 (企業の漏えいの公表) の一次情報 (適時開示、個人情報の公表一覧) を追加する。推奨は一次情報 1 種を 30 日試して割合を測る。何もしない場合は所見を ack し、1 媒体の停止で alert が 3 分の 1 になる危険を受け入れる。
- コミット: `feat: report delivery concentration per channel`

## JB-12 続く警告が段上げされず、誰も持たない
- 重大度・規模: HIGH・L　依存: M2、M3
- 現状: 87 日の heartbeat で同じ行が 87 回 (12-27)。
- 原因: 監視が記憶を持たない文字列生成。
- 変更: M3 の移行 1〜6。
- データの移行: なし
- テスト: M3
- 確認: `GET /api/v1/health-findings?state=open` に first_seen つきで出る
- 戻し方: `HEALTH_FINDINGS=0`
- 完了の条件: heartbeat が新規・未解消の日数・解消を分けて出し、7 日超は別の 1 通になる。
- 利用者の判断: 段上げは 7 日 (推奨)。変える場合は定数だけ。
- コミット: M3 の列

## JB-13 週次の分類見直しに入力が無い
- 誘発の除去との関係: 誘発の除去 (IS-11): 被害業種の「未知の値」の信号は本節の退役で足りる。追加の変更は無い。
- 重大度・規模: MEDIUM・M　依存: なし
- 現状: `src/taxonomy/proposal_generator.py:128/218` は `victim_sector_canonical='uncategorized'` だけを読む。11・12 月は 0 件 (12-27)。提案の未処理は 0。
- 原因 (確定): 10-26 20:22 の fast ティアの切替 (s24ci65) の後、`uncategorized` は 0 件 (最後は同日 17:07)。業種の生の値は月 2,291 種類から 39 種類になった。教師データ (s24c 789 行、s27 884 行) の業種は正規の 21 語と null だけ。モデルは正規の語しか出さない。`sector=other` の生の値も「その他」「Other」の 2 種類しか無い。
  国は別で、空の国コードに残る生の値は global・EU などの地域名 (12 月 327 件中 316 件) で、拾い漏れの国は無い。
- 変更 (廃止、M11 の完了定義に従う。1 コミット):
  - 削除: `src/taxonomy/` 全体、`config/pipelines.yaml` ~216 の `weekly-taxonomy-review`、`src/pipeline/runners.py` ~719 の `_run_taxonomy_review_default` と dispatch の分岐・main の再 export、`config_loader` の source type、`src/pipeline/summary.py` の該当、`job_registry.py` ~268、`src/ui/api/pages.py` ~1903 の `/taxonomy-review` の API、`src/ui/routers/intel_graph.py` の該当、`repo_knowledge.py` の提案の読み書き、frontend の `OperationsTab.tsx` の提案欄・`components/tabs/operations/TaxonomyView.tsx`・`api/pages.ts` の関数・`pages/jobs/categories.ts` の id、`tests/unit/test_taxonomy_review.py`・`test_taxonomy_apply.py`。`test_write_policy.py`・`test_read_only_middleware.py`・`test_ui_app.py`・`test_schema_parity.py` の該当行を直す。
  - grep: `grep -rn "taxonomy_review\|taxonomy-review\|src\.taxonomy\|TaxonomyReview\|taxonomy/proposals" src tests config frontend/src scripts` が schema と移行 script 以外 0 件。
  - 残す: `src/cti/taxonomy_normalizer.py`、`config/cti/victim_sectors.yaml`、表 `taxonomy_review_proposals` (消すのは data 台帳の M10。同じコミットで台帳の disposition を直す)。surfaces の write_policy の表・付録から `taxonomy-review` の経路と `taxonomy_proposal_status` の語を消す (語は他に使う箇所が無いことを grep で確かめる)。
  - DB の pipelines/job の設定に `weekly-taxonomy-review` の上書きがあれば、読み込みで未知 id を無視することをテストで確かめる。
- データの移行: なし
- テスト: 既存の job registry と pipelines の整合テストが通る。`tests/unit/test_job_registry.py` の id 一覧から外す。
- 確認: `uv run pytest tests/unit` と `npx tsc --noEmit && npx vitest run`
- 戻し方: revert
- 完了の条件: 上の grep が 0 件、ジョブ一覧に出ない。
- 利用者の判断: 廃止か作り直し (sector=other の抽出から語彙の不足を探す)。推奨は廃止。作り直す場合、生の値は使えない (正規の語しか残らない) ので、入力は `other` の記事の見出しと組織の週次標本になる (別の設計が要る)。
- コミット: `refactor: retire weekly taxonomy review`
- 補足: SF-03 (束 2-6) が先に入り、`test_remote_write_policy.py` は `test_write_policy.py` に変わっている。`src/ui/write_policy.py` の taxonomy-review の経路の行も同じコミットで消す。

## JB-14 地政学の影の段が誰も判定しない
- 重大度・規模: LOW・S　依存: data 台帳 DA-02 (producer・表・指標の削除)、models LM-08
- 現状: pending 224 件、判定は 11-28 が最後。段は残り、説明は「30 件判定する」と書く (12-27)。
- 原因: 判定だけを止めた。
- 変更 (段の削除だけ。producer は触らない):
  1. `src/scheduler/job_registry.py` ~422 の JobDef と ~897 の段の列から削除。
  2. `src/ui/app.py` ~285 の import と ~318 の登録を削除。
  3. `src/ui/services/geo_rescue_shadow_job.py` を削除。
  4. `tests/unit/test_job_registry.py` ~186・~398、`tests/unit/test_geo_rescue_shadow.py` は data DA-02 がファイルごと削除する (同じコミット)。
  5. grep: `grep -rn "geo-rescue-shadow-hourly\|run_geo_rescue_shadow_hourly\|geo_rescue_shadow_job" src tests frontend/src config` が 0 件。
  - DA-02 の producer の削除と**同じデプロイ**にする (段だけ消すと pending が増え続ける)。
- データの移行: なし (表は DA-02)。`job_last_run` の退役行は `DELETE FROM job_last_run WHERE job_id IN ('geo-rescue-shadow-hourly','weekly-shadow-panel','ledger-deep-review');` (**DB 書き込み・承認**。前後で SELECT)。
- テスト: 上の 4
- 確認: 次の毎時の job_run_log に段が出ない
- 戻し方: revert
- 完了の条件: 段が無い。
- 利用者の判断: 影の実験の終了は data 台帳で決める。
- コミット: `refactor: remove geo rescue shadow chain step`

## JB-15 旗の値のずれと期日超過
- 重大度・規模: MEDIUM・-　依存: flags 台帳 FL-05/06/08 が持ち主、M3
- 現状: ずれ 13・期日超過 13 (12-27)。ずれのうち 3 件 (`CONTENT_EXTRACTOR_*` の UA) は、compose が空文字を渡すのを「違う値」と数えた誤り (空はコードの既定が使われる)。`find_value_drift` は空文字を未設定として比べるように直す。
- 原因: `decide_by` が知らせるだけ。
- 変更: 中身は flags 台帳。こちらは `flags.drift:<NAME>`・`flags.overdue:<NAME>` を M3 の monitor にする。M3 (束 1-5) の時点では flags M1 (束 2-1) がまだ無いので、今ある `find_value_drift`・`find_overdue` (`src/ops/flag_drift.py`) の結果を Finding に包む。M1 で `flag_drift.build_flag_findings()` を monitor の check に置き換える (`flags.contradiction` はその時に加わる)。
- データの移行: なし
- テスト: `tests/unit/test_flag_drift.py::test_findings_per_flag`
- 確認: health-findings に旗ごとの行と日数
- 戻し方: M3 の旗
- 完了の条件: 超過が日数つきで見える。
- 利用者の判断: flags 台帳
- コミット: M3 手順 3 の flags

## JB-16 子 pipeline の失敗通知が記録に残らず、未送信は再送されない
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `src/pipeline/postprocess.py:222` が `publishers.get("ops")` で直接送る (grep で 1 か所だけ)。未送信の通知が残る (08-21 以降 412 件中 22 件。12-25 の 4 件を含む)。再送する処理は無い。
- 原因: 通知の経路が 2 本。
- 変更:
  1. `postprocess.py` の ops 通知を `post_ops_message(title=…, body=…, importance=…)` にする。rate limit の判定はそのまま。返り値 = 送れたか。`dry_run` では呼ばない。テスト用の repo は引数 `repo=dedup_repo`。
  2. `ops_notices` に `attempts INTEGER NOT NULL DEFAULT 1` を足す (ALTER、pg_schema ~803 と schema_sql)。`repo_ops_notices.py` に `list_unsent_ops_notices(since: datetime, limit: int = 20)` と `mark_ops_notice_retry(notice_id: int, *, sent: bool)`。
  3. `ops_notify.py` に `retry_unsent(repo) -> JobOutcome` (束 1-4 は M2 より先なので、入れる時点では送れた件数の `int` を返し、M2 で `JobOutcome` にする): 直近 24 時間・`importance in (high, medium)`・`attempts<5` を古い順に送る (新しい行は作らない。題の頭に「(再送) 」)。`hourly-upkeep` の段にせず、`job-recovery-watchdog` の実行の末尾で呼ぶ (30 分ごと)。
  4. 24 時間を超えた未送信は `notify.unsent` (warn)。
  5. 禁止テスト: `publishers.get("ops")` が `src/` に無いこと。
- データの移行: なし (過去の未送信は 24h 超なので再送しない)
- テスト: `tests/unit/test_postprocess.py::test_notice_is_persisted`、`tests/unit/test_ops_notify.py::test_retry_marks_sent`、`::test_retry_stops_after_five`
- 確認: `SELECT sent, count(*) FROM ops_notices WHERE created_at::timestamptz > now()-interval '24 hours' GROUP BY 1;`
- 戻し方: revert
- 完了の条件: すべての ops 通知が 1 行残り、一時的な送信失敗は後で届く。
- 利用者の判断: なし
- コミット: `fix: route pipeline ops notices through post_ops_message` / `feat: retry unsent ops notices`

## JB-17 翻訳の打ち切りがたまり、再試行も件数も見えない
- 重大度・規模: LOW・S　依存: M3
- 現状: 3 回以上失敗 273 件、全部 TranslationEchoError。1 日 4〜12 件。pending_refetch 51 件 (最古 08-04) (12-27)（12-27 再計算）。
- 原因: 打ち切りが永久。モデルを替えても試さない。
- 変更:
  1. `translate_attempts` に `model TEXT NOT NULL DEFAULT ''` (ALTER、pg_schema ~907)。`record_translate_failure(article_id, reason, *, when=None, model: str = "")`。`body_translate_backlog._record_failure` は `llm.model` を渡す。
  2. repo に `reset_translate_attempts_for_other_models(current: str) -> int` (`DELETE FROM translate_attempts WHERE model <> '' AND model <> ?`)。`run_body_translate_backlog` が llm を作った直後に呼び、件数を counts `reset` に入れる。
  3. 既存 273 件は `model=''` なので自動では消えない。モデル切替が 12-25 にあったので 1 回だけ手で消す (**DB 書き込み・承認**): 退避 `SELECT article_id, fail_count, last_failed_at, last_reason FROM translate_attempts WHERE fail_count>=3 LIMIT 1000;` を CSV、`DELETE FROM translate_attempts WHERE fail_count>=3 AND model='';`、確認 count=0。
  4. 所見 `queue.translate_gave_up` と `queue.pending_refetch` (M3 の表の条件)。
  - echo の原因そのもの (出力が入力の写し) は models 台帳の話。ここでは数と再試行だけ。
- データの移行: 上の 3
- テスト: `tests/unit/test_translate_attempts.py::test_reset_on_model_change`、`::test_same_model_keeps_giveup`
- 確認: 翌日 translated の件数と残りの fail_count>=3
- 戻し方: revert。消した印は次の失敗で作り直る
- 完了の条件: 打ち切りの件数が所見に出て、モデル切替で再試行される。
- 利用者の判断: なし
- コミット: `feat: retry translation give-ups after model change` / `feat: report translation and refetch backlog`

## JB-18 `.env` が置き換わりコンテナが webhook を失って 10 件が配信されなかった
- 重大度・規模: MEDIUM・S (2 巡目の調査 は LOW。原因を追って上げた)　依存: M3 (所見だけ。変更 1・2・4 と health-status の欄は束 1-4 で先に出し、所見の monitor は束 1-5 で足す)、M4 (deploy の事前確認)
- 現状 (12-27 に追跡):
  - 失敗は direct-rss-fetch の run 12755 (12-25 15:00 JST、4 件) と 12759 (16:00 JST、6 件)。`post_failed` は 10 件 (watch 8・alert 1・vuln 1)。
  - 同じ時刻の ops 通知 4 件は `sent=0`。runner (親) の通知も送れていない。
  - 14:00 JST 以前と 17:00 JST 以降の run は正常に配信。`channels` の設定の版は 10-10 以降変わっていない。
  - host の `.env` のファイルの作成時刻は **12-25 14:12:51 JST**。この時刻に別のファイルへ置き換わった。
  - `kuebiko` は `.env` を 1 ファイルの bind mount で読む。置き換わると mount は切れる。再作成していない `claude-bridge` (12-05 作成) の `/app/.env` は今も `No such file` (host 台帳 HO-05 と同じ原因)。
  - webhook は compose の環境変数では渡していない。読めるのは `/app/.env` だけ。16:16 に作ったイメージで作り直した後は直った。
- 原因: 1 ファイルの bind mount の元を host 側で置き換えた。webhook が 1 つも無くても run が始まり、通知の手段も同時に失う。**何が `.env` を置き換えたかは記録が無く分からない**。
- 変更:
  1. `src/pipeline/orchestrator.py` ~1281 と ~1419: publisher の有無の確認を `save_only` の判定 (~1432) の後に移す。push=False の channel は publisher が無くても `posted` (保存のみ) にする。
  2. 同じ run で、push する予定の channel の publisher が 1 つも無いとき (`publishers` が空) は、記事を `post_failed` にする前に run を止める: `_dedup` の既読を付けず、errors に `no webhooks configured` を 1 行。次の run が取り直せるようにする。`dry_run` は対象外。
  3. 所見 `host.webhook_missing` (critical): 有効な channel のうち push=True で URL が空のもの。monitor は heartbeat と job-recovery-watchdog で走らせる。Discord が使えないので、health-status にも `webhooks_missing: [channel]` を足し、host watchdog が読む (M4)。
  3b. app で `/app/.env` が読めないときは、新しい key を作らず `host.webhook_missing` の detail に `env_file="missing"` を入れる。`.env` を host で置き換えたときは `kuebiko`・`readonly`・`claude-bridge` を作り直す、と `docs/deployment.md` に書く。
  3c. 根本の対策: `.env` を 1 ファイルではなくディレクトリの mount にする (例 `./secrets:/app/secrets`)。移動は影響が広いので利用者の判断。
  4. M4 の `scripts/deploy_app.sh` の事前確認に「`.env` が通常ファイルで `DISCORD_WEBHOOK_*` のキーが 1 つ以上ある」を足す (値は表示しない)。worktree からのデプロイを拒む。
- データの移行: 10 件の再配信はしない (古い速報を今流さない)。
  `SELECT article_id, run_id, posted_channel, status FROM articles WHERE run_id IN (12755,12759) AND status='post_failed' LIMIT 20;` で確認する。web に出すなら `UPDATE articles SET status='posted', failure_reason=NULL, posted_channel=NULL WHERE run_id IN (12755,12759) AND status='post_failed';` (**DB 書き込み・承認**。先に同じ行を CSV に退避)。
- テスト: `tests/unit/test_orchestrator.py::test_web_only_channel_without_publisher_is_saved`、`::test_no_webhooks_keeps_articles_unseen`、`tests/unit/test_health_status_api.py::test_reports_missing_webhooks`
- 確認: テストと、`curl -s …/health-status` の `webhooks_missing` が `[]`
- 戻し方: revert
- 完了の条件: webhook の無い起動で記事を失わず、host 側から分かる。
- 利用者の判断: `.env` の置き場所をディレクトリの mount に変えるか。推奨は、まず 1〜4 と所見を入れ、変えるのは次の保守のとき。
- コミット: `fix: keep articles unseen when no webhook is configured` / `feat: report missing webhooks`

## JB-19 重い帯の抑止で仕事が遅れる (欠落は見つからない)
- 重大度・規模: LOW・-　依存: M2
- 現状: 14 日で rss 36 回・翻訳 71 回などの見送り。連続は最長 5 時間。取り直しで欠落なし (12-27)。12-19 (2 回) と 12-23 の約 2 時間の `hourly-collect` の記録の空きは収集の欠落ではない: `runs` には毎時の direct-rss-fetch が成功で残る。同じ時刻にデプロイがあり、チェーンの終わりの記録だけが失われた。見送り中に一覧から流れ出た項目があるかは、取得した link を保存していないので分からない。
- 原因: Ollama の取り合いを避ける設計 (`job_registry.py` ~982)。
- 変更: 抑止の条件は変えない。M2 で `skipped heavy_window` を記録する。`jobs.stale` (JB-20) の期待間隔は抑止を見込む。LLM を使わない段の除外はしない (rss の段は要約で LLM を使う)。
- データの移行: なし
- テスト: M2 の `test_heavy_window_is_skipped`
- 確認: job_run_log に reason `heavy_window`
- 戻し方: M2 と同じ
- 完了の条件: 遅れが記録から数えられる。
- 利用者の判断: なし
- コミット: M2 に含む

## JB-20 復旧の見張りは interval とチェーンを見ない
- 重大度・規模: MEDIUM・S　依存: M2、M3
- 現状: `job_recovery` は cron だけ。段が実行中で飛ぶと記録が無い (12-27)。
- 原因: 設計の範囲が取りこぼした cron の実行だった。
- 変更: monitor `jobs_stale` (`src/ops/monitors/jobs.py`): 有効な interval ジョブとチェーンの段 (`upkeep` と hourly-collect の段) ごとに、`outcome IN ('ok','empty','degraded')` の最新の `ran_at` を読む。期待の上限は `STALE_HOURS = 8` (重い帯の連続 5 時間 + 余裕)。interval が 1 日以上のジョブは `3 * interval`。超えたら `jobs.stale:<job_id>` (warn、detail: last_good_at)。`maintenance_pause` 中は判定しない (None)。自動の再実行は足さない。
- データの移行: なし。M2 の列が 8 時間分たまるまでは None。
- テスト: `tests/unit/test_jobs_monitor.py::test_step_without_good_run_is_reported`、`::test_skips_do_not_count_as_good`
- 確認: 段を 1 つ無効にした test 環境で所見が出る
- 戻し方: monitor の登録を外す
- 完了の条件: 毎時の段が 8 時間仕事をしないと所見になる。
- 利用者の判断: なし
- コミット: `feat: report stale interval jobs and chain steps`

## JB-21 停止中の公開の書き出し・配信の失敗が host のログだけにある
- 重大度・規模: LOW・-　依存: host 台帳 HO-12 が持ち主
- 現状: 公開の配信ログに「container … is not running」が繰り返す (12-27)。
- 原因: host の失敗を知らせる経路が無い。
- 変更: HO-12 に従う。アプリ側は M3 の `surfaces.site_stale:<surface>` のまま。重ねて実装しない。
- データの移行: なし
- テスト: HO-12
- 確認: HO-12
- 戻し方: HO-12
- 完了の条件: HO-12
- 利用者の判断: なし
- コミット: HO-12

---

## JB-22 ransomware.live の取得失敗が「成功・0 件」になる
- 重大度・規模: MEDIUM・S　依存: M2
- 現状: `src/sources/ransomware_live.py:144-159` `_fetch_json` は例外をすべて空の一覧にする。`runs` の 1,304 回のうち 14 回が `total_fetched=0` で `succeeded` (中央値は 100)。直近は 12-27 09:25。
- 原因: 失敗と「0 件」を同じ戻り値にしている。
- 変更:
  1. `_fetch_json` は失敗で `RansomwareFetchError` を投げる。`fetch_country` の国の指定なしの空は今のまま。
  2. `run_ingest` は recent の失敗をそのまま上げる (run は failed になり、次の 3 時間で取り直す)。backfill の国の失敗は warning にして続け、stats に `fetch_errors` を足す。
  3. M2 の行のとおり `fetched=0` は failed。
- データの移行: なし
- テスト: `tests/unit/test_ransomware_ingest.py::test_fetch_failure_fails_run`
- 確認: `SET statement_timeout='20s'; SELECT count(*) FROM runs WHERE pipeline='ransomware-live-ingest' AND status='succeeded' AND total_fetched=0 AND started_at::timestamptz > now()-interval '30 days' LIMIT 1;` が 0。
- 戻し方: revert
- 完了の条件: 取得の失敗が failed で残る。
- 利用者の判断: なし
- コミット: `fix: fail ransomware ingest when the source fetch fails`

## JB-23 消した仕組みの fill-rate の行が残り、週次監査が「沈黙」と出す
- 重大度・規模: LOW・S　依存: なし
- 現状: `src/ui/services/fill_rate_audit.py` ~478 の `rss_carryover` の指標は表 `rss_carryover` を読む。書き手は 12-25 の e4401881 で消えた (最後の行は 12-25 17:01 JST)。`src/` に書き込みは無い。12-21 の監査はその前。次の週次監査から 0% になる (見込み。監査はまだ走っていない)。
- 原因: 旗と書き手を消すときに指標を消していない。
- 別の原因との区別: RP-23 (母集団の引数の取り違え) とは別の不具合で、同じ `fill_rate_audit.py`。RP-23 → 本項の順、同じ配備でよい。持ち主は指標の表の削除が本項、引数の直しが RP-23。
- 変更: `METRICS` から `rss_carryover` を消す。表は data 台帳の扱いにする。「指標が読む表に `src/` の書き手がある」ことを固定するテストを足す。
- データの移行: なし
- テスト: `tests/unit/test_fill_rate_audit.py::test_every_metric_table_has_a_writer`
- 確認: 次の週次監査の本文に「RSSの繰り越し回数」が無い。
- 戻し方: revert
- 完了の条件: テストが通る。
- 利用者の判断: なし
- コミット: `fix: drop fill-rate metric for the removed carryover table`

## 作業の順
印: [D]=本番デプロイ、[W]=DB 書き込み、[F]=旗・設定の変更 (承認)、[H]=host の変更。どの印も実行の前に利用者の承認を取る。DDL の追加は起動時に走るので [D] に含む。デプロイは §7 の時間帯で app だけ。束の順は [05_worklist.md](../05_worklist.md) (03_procedure.md と一致) が正で、下は本書の中の依存の順。

1. JB-01 (規則の文・停止の印・収集の経過) [D] — 同じ停止を繰り返さない。JB-02 の host 側の前提。
2. JB-02 [H] — 止まったことが外から分かる。
3. JB-18 [D] (一部 [H][W]) — 記事の喪失と無通知を塞ぐ。所見 `host.webhook_missing` の monitor だけは 8 (M3) の後に足す。
4. JB-06、JB-07 [D][F][W] — 収集の欠落。毎日増える。
5. JB-10 の影 (短い遮断記事の保持と札を含む) [D][F] — 測定に日数が要る。
6. M2 手順 1〜3 (JB-04、JB-19) [D] — 以後の所見の土台。
7. JB-16 [D] — 通知の経路を 1 本に。M3 の前に直す。
8. M3 手順 1〜2 (JB-12) [D][F]
9. M2 手順 4〜7 [D]
10. M3 手順 3 (JB-15、JB-20、JB-09) [D] — 監視を移す。
11. JB-08、JB-11 [D] + 利用者の購読の操作 [W]
12. M3 手順 4〜6 [D][F]
13. JB-10 の適用と backfill [F][W] — 合格線の後 (5 の開始から 7 日以上、かつ発火 30 件以上)。
14. JB-05 [D] — 土曜の前。
15. JB-03 [D] — 独立。朝夕のブリーフの時間を避ける。
16. JB-13、JB-14 (DA-02 と同時) [D][W] — 削除は最後にまとめる。ただし JB-14 は data の作業の順 6 (DA-02) と同じデプロイなので、DA-02 が先に来たらその時に入れる。
17. JB-17 [D][W]
18. JB-21 — HO-12 と同時。
19. JB-22 [D] (9 の M2 手順 5 と同じデプロイ)、JB-23 [D] (次の週次監査 (月曜) の前)。

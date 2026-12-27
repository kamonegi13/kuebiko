# 詳細設計: 実行時の旗と設定の食い違い (FL)

> [全体の整合の立て直し](../README.md) の詳細設計 — 旗と設定。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

- 対象は main `e04164b4` (2026-12-27)。台帳は `data/eval/coherence_1227/ledgers/flags.md` (git 管理外)。
- 項目は FL-01 から FL-15 の 15 件。仕組みは M1 を全部ここで定める。
- M3 (health finding)、M4 (deploy)、M10、M11 は各担当の定義を使う。
- 台帳から直した点 1: `TRANSLATE_IDENTIFIER_SLOTS` は 12-12 に裁定済みで改善がない。
- 台帳から直した点 2: `AXES_LOW_JP_BREACH` は 11-28 に裁定済みで線 3 が不合格。
- 台帳から直した点 3: compose に既定値を書かない。既定値はコードに 1 つだけ置く。
- 台帳から直した点 4: 既定値の一致は final だけでなく全旗に要る。
- 利用者の判断 (E2 の継続、STALE_REGEN、HOSTILE の線、削除する旗、PIR の公開 export) は、各項目の推奨を 2026-12-27 に採用した ([04_decisions.md](../04_decisions.md) §1)。本文の「利用者の判断」「選択肢」は記録であり、聞き直さない。
- 本番の操作 (deploy、`.env`、DB への書き込み、GPU を使う測定、bridge の呼び出し) はすべて利用者の承認の後に行う。
- 本書の「Opus で裁定」「Opus の上限」は、`verification.md` 2.5 の順に読み替える: ①機械の指標で先に決める、②利用者が小さい固定の標本 (各実験 10〜20 件) を読む（12-27 再計算）、③裁定が必要なときだけ bridge (`ClaudeCodeClient`、`bridge_url="http://127.0.0.1:8010"`) を、書いてある回数を上限に使う。bridge の認証が通らない (HO-05) か契約の枠が足りないときは、①②だけで決め、決められなければ期日を延ばして理由を registry に書く。
- 順番は文末の「作業の順」に従う。

## M1 旗の読み出しと registry の一本化

### 目的
旗を読む口を 1 つにする。名前は registry にあるものだけにする。既定値はコードに 1 つだけ置く。

### 構成
| 物 | 役割 |
|---|---|
| `config/runtime_flags.yaml` | 名簿の正 |
| `src/tools/env.py` (新規) | 読み書きの唯一の口 |
| `src/tools/env_registry.py` (新規、生成物) | 名前の集合。image に焼く |
| `scripts/gen_compose_env.py` (新規) | env_registry.py と compose の block を生成する |
| `scripts/check_flags.py` (新規) | deploy の前の検査 |
| `src/ops/flag_drift.py` (変更) | 日次の finding |

`REGISTERED` を起動時に yaml から読まない。`config/` は bind mount で、image のコードより新しくなり得るためである。生成した module を image に入れ、yaml との一致をテストで固定する。

### インターフェース

```python
# src/tools/env.py  (src の他の module を import しない。env_registry だけを使う)
class UnregisteredFlagError(KeyError): ...

def flag(name: str, default: str = "") -> str:
    """name が FLAG_NAMES に無ければ UnregisteredFlagError。
    値が未設定、または strip() が空なら default。それ以外は値をそのまま返す。"""

def is_set(name: str) -> bool:          # 名前は登録必須。存在して空でなければ True
def secret(name: str) -> str:           # 名簿の検査なし。未設定は ""
def environ_view() -> Mapping[str, str]:  # MappingProxyType(os.environ)。子プロセスと監視用
def set_runtime(name: str, value: str) -> None:  # 名前は登録必須。os.environ へ書く唯一の口
```

```python
# src/tools/env_registry.py  (先頭に「生成物。手で直さない」)
FLAG_NAMES: Final[frozenset[str]]   # registry の flags[].name ∪ excluded
NAME_PREFIXES: Final[tuple[str, ...]] = ("PIPELINE_TIMEOUT_SECONDS_",)
```

- 名前の型は registry の最上位 `patterns: ["PIPELINE_TIMEOUT_SECONDS_*"]` に書く。`flag()` は prefix 一致も通す。
- `*_COMPOSER` は型にしない。1 つずつ登録する。コードの 15 個のうち `SUMMARIZER_COMPOSER` は登録済みで、下の表で足すのは 14 個である。
- 未登録は本番でも例外にする。生成物とコードが同じ image に入り、テストが一致を固定するので、本番だけで落ちる経路はない。
- 空文字は未設定と同じにする。今これで結果が変わるのは、`MODEL_TIERS_CONFIG_DB=` と `DEDUP_CLUSTER_SKIP=` のように空を明示した場合だけである。本番の container にはその指定がない (12-27 の printenv)。

### registry の項目

| 項目 | 型 | 意味 |
|---|---|---|
| `name`, `code_default`, `prod_expected`, `values`, `state`, `decide_by`, `decision`, `doc` | 今のまま | `code_default` は呼び出し側の実際の既定。null は使わない (未設定が意味を持つ旗は `''`) |
| `compose_default` | **削除** | compose の行は生成で常に `${NAME:-}` |
| `passthrough` | list | 既定 `[kuebiko, readonly]`。`READ_ONLY` は `[]`、`READ_ONLY_ALLOW_REMOTE_WRITE` は `[readonly]` (surfaces SF-03 がこの旗を撤去する。SF-03 が先に入ったら登録しない。後なら SF-03 のコミットで登録簿と compose から消す) |
| `host_override` | str または null | prod がコードの既定と違ってよい理由。既定 null |
| `evidence_source` | str | `shadow_event:<名>` / `table:<名>` / `file:<path>` / `none`。shadow と judging は必須 |
| `judge_cmd` | str | 実行できるコマンド、`manual: <文書の節>`、`none`。shadow と judging は必須 |
| `requires` | list | 例 `["EVENTNEWS_SUBJECT_SCHEMA=1"]` |
| `overridden_by` | list | この条件が成り立つと旗は効かない |

`requires` と `overridden_by` を付ける旗は次のとおり。

| 旗 | 項目 |
|---|---|
| EVENTNEWS_SPLIT_DISCREPANCY | requires: EVENTNEWS_SUBJECT_SCHEMA=1 |
| EVENTNEWS_CONFLICT_ROWS | requires: EVENTNEWS_SPLIT_DISCREPANCY=1 |
| EVENTNEWS_ORG_ALIAS_SOURCE | requires: EVENTNEWS_ORG_IDENTITY=1 |
| PIR_FOCUS_CLAIM_FORM | requires: PIR_FOCUS_CLAIM_GATE=shadow\|1 |
| EVENTNEWS_ENTITY_GATE | overridden_by: EVENTNEWS_SUBJECT_SCHEMA=1 |

pending の旗の値は次のとおり。

| 旗 | evidence_source | judge_cmd | 本書での扱い |
|---|---|---|---|
| ARTICLE_SCOPE_GATE | `shadow_event:semantic_gate` | manual: docs/dictionary_replacement_design.md §6.6 | 削除 (FL-08) |
| AXES_LOW_JP_BREACH | `shadow_event:axes_low_jp_breach_shadow` | manual: docs/replay_prereg/delivery_audit_fixes_1128.md §E | state off (FL-08) |
| CLAIM_DIRECTION_PROBE | `shadow_event:semantic_gate` | manual: docs/dictionary_replacement_design.md §6.6 | 削除 (FL-08) |
| LEDGER_SEED_CLUSTER_FILTER | `shadow_event:ledger_seed_cluster_filter_shadow` | uv run python scripts/replay_seed_cluster_filter.py --audit-dir data/eval/output_audit_1128 | 削除 (FL-08) |
| LEDGER_SEED_PROBE | `shadow_event:ledger_seed_probe_shadow` | — | LEDGER_SEED_E2 に置換 (FL-01) |
| SPOTLIGHT_TAIL_V2 | `shadow_event:spotlight_tail_v2_shadow` | manual: 本書 FL-08 の SQL | 1 に確定 (FL-08) |
| EVENTNEWS_SPLIT_DISCREPANCY | `table:llm_usage (step=discrepancy_check)` | manual: docs/design/discrepancy_check_redesign_1226.md §5.9 | judging のまま (期日 2027-01-16)。IN-01 を実施すると `discrepancy_check` の呼び出しが 0 件になる。その場合は値 1 のまま final にする (分離の文面に使うので削除しない)。`EVENTNEWS_CONFLICT_ROWS` は変えない |
| EVENTNEWS_ENTITY_GATE | `none` | none | overridden_by を付ける (FL-07) |
| EVENTNEWS_MERGE_CLOSURE_RECHECK | `shadow_event:eventnews_merge_closure_recheck` | manual: docs/replay_prereg/shadow_flags_review_1128.md §3-3 | 期日を延長 (FL-08) |
| EVENTNEWS_ORG_IDENTITY | `table:org_identity_pairs` | manual: docs/replay_prereg/org_identity_s26_eval.md | 期日 2027-01-31 のまま |
| EVENTNEWS_STALE_REGEN | `shadow_event:eventnews_stale_regen_shadow` | uv run python scripts/eventnews_stale_regen.py (一覧) | 利用者判断 (FL-06) |
| EVENT_DATE_SOURCE_RULE_ONLY | `none` | manual: docs/article_time_contract.md T8 | final に確定 |
| HOSTILE_PROMPT_FRAMING | `shadow_event:hostile_prompt_framing` | uv run python scripts/judge_hostile_framing.py score (新規) | 測定 (FL-08) |
| RECAP_EVENT_DATE_NULL | `none` | manual: docs/article_time_contract.md T6 | final に確定 |
| GEO_RESCUE_DEFER | `shadow_event:geo_rescue_defer_shadow` | none | 削除 (FL-08) |
| HOST_WAIT | `shadow_event:host_wait` | manual: src/tools/host_wait.py の条件 | 期日 2027-01-05 のまま |
| IOC_CONTEXT_DEFANG | `none` | manual: docs/changelog_flags.md 12-17 | final に確定 |
| JOB_RECOVERY_TIMEOUT_RETRY | `shadow_event:job_recovery_timeout_retry_shadow` | manual: docs/design/flag_ledger_1218.md D | 期日 2027-01-15 のまま |
| JP_VICTIM_IMPORTANCE_FLOOR | `shadow_event:jp_victim_importance_floor` | uv run python data/eval/jp_victim_floor_v2/run.py score (新規) | 測定 (FL-08) |
| PIPELINE_TIMEOUT_SLEEP_AWARE | `shadow_event:pipeline_timeout_with_clock_jump` | manual: docs/design/flag_ledger_1218.md D | 期日 2027-01-15 のまま |
| PIR_FOCUS_CLAIM_GATE | `shadow_event:daily_focus_claim_gate_shadow` | manual: docs/claim_support_probe_v2_result.md | 期日 2027-01-15 のまま |
| TRANSLATE_IDENTIFIER_SLOTS | `file:data/eval/translate_prod_1212/result_slots_ident.json` | uv run python data/eval/translate_prod_1212/judge_slots.py summarize ident | 削除 (FL-08) |
| TRANSLATE_QUANTITY_SLOTS | `file:data/eval/translate_prod_1212/items_slots_ident_qty.jsonl` | none (未裁定) | 削除 (FL-08) |
| TRANSLATE_RETAIN_LINES_V2 | `shadow_event:translate_retain_lines_v2` | manual: docs/changelog_flags.md 11-18 | 期日 2027-01-15 のまま |
| SUBJECT_HARM_GATE | `shadow_event:subject_harm_gate_shadow` | manual: docs/design/per_org_record.md §7 | state shadow に直す (FL-08) |

### 追加する登録 (今コードが読むのに名簿に無いもの)

| 名前 | compose に出す行 | 空のときの実効値 | registry state | コードの扱い |
|---|---|---|---|---|
| MODEL_REGISTRY_ENFORCE | `${MODEL_REGISTRY_ENFORCE:-}` | 1 | final | コードの既定 0 → 1 (tools/model_tiers.py:810 `_flag_on`。2 旗で既定を分ける) |
| MODEL_RESIDENT_ENFORCE | `${MODEL_RESIDENT_ENFORCE:-}` | 1 | final | 同上 |
| LATE_BODY_PROMOTE | `${LATE_BODY_PROMOTE:-}` | 1 | final | pipeline/reprocess.py:182-190 `_flag(name)` の既定 0 → 1 |
| REPROCESS_BODY_GATE | `${REPROCESS_BODY_GATE:-}` | 1 | final | 同上 |
| GROK_LINK_MAX_LINKS | `${GROK_LINK_MAX_LINKS:-}` | 2 | final | grok/link_fetch.py DEFAULT_MAX_LINKS |
| GROK_LINK_MAX_CHARS | `${GROK_LINK_MAX_CHARS:-}` | 3000 | final | DEFAULT_MAX_CHARS |
| GROK_LINK_TIMEOUT_S | `${GROK_LINK_TIMEOUT_S:-}` | 25 | final | DEFAULT_LINK_TIMEOUT_S |
| GROK_LINK_BUDGET_S | `${GROK_LINK_BUDGET_S:-}` | 120 | final | DEFAULT_REPORT_BUDGET_S |
| HOSTILE_MIN_INTERVAL_SECONDS | `${HOSTILE_MIN_INTERVAL_SECONDS:-}` | 120 | final | tools/hostile_fetch.py DEFAULT_MIN_INTERVAL_SECONDS |
| HOSTILE_MAX_WAIT_SECONDS | `${HOSTILE_MAX_WAIT_SECONDS:-}` | 300 | final | DEFAULT_MAX_WAIT_SECONDS |
| HOSTILE_INLINE_WAIT_SECONDS | `${HOSTILE_INLINE_WAIT_SECONDS:-}` | 15 | final | DEFAULT_INLINE_WAIT_SECONDS |
| PIPELINE_TIMEOUT_SECONDS | `${PIPELINE_TIMEOUT_SECONDS:-}` | 1800 | final | ui/services/pipeline_runner.py _DEFAULT_PIPELINE_TIMEOUT_SECONDS。個別の上書き表 _PIPELINE_TIMEOUT_OVERRIDES は変えない |
| PIPELINE_SHUTDOWN_GRACE_SECONDS | `${PIPELINE_SHUTDOWN_GRACE_SECONDS:-}` | 30 | final | _DEFAULT_SHUTDOWN_GRACE_SECONDS |
| SYNTHESIS_COMPOSER | `${SYNTHESIS_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| WEEKLY_RECAP_COMPOSER | `${WEEKLY_RECAP_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| PIR_DAILY_FOCUS_COMPOSER | `${PIR_DAILY_FOCUS_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| DEEP_DIVE_RUBRIC_COMPOSER | `${DEEP_DIVE_RUBRIC_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| PIR_SPOTLIGHT_COMPOSER | `${PIR_SPOTLIGHT_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| GROUND_ACH_COMPOSER | `${GROUND_ACH_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| GROUND_INCREMENTAL_COMPOSER | `${GROUND_INCREMENTAL_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| NOMINATE_COMPOSER | `${NOMINATE_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| DETECT_NEW_COMPOSER | `${DETECT_NEW_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| ADVERSARIAL_COMPOSER | `${ADVERSARIAL_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| SYNTHESIS_RENDER_COMPOSER | `${SYNTHESIS_RENDER_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| IOC_LLM_VERIFIER_COMPOSER | `${IOC_LLM_VERIFIER_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| JUDGMENT_COMPOSER | `${JUDGMENT_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |
| TRIAGE_COMPOSER | `${TRIAGE_COMPOSER:-}` | 1 | final | prompts/registry.py の env_flag。読みは prompt_store.py:66 |

各行は `values`、`state`、`decide_by: null`、`decision`、`doc: コード` を埋める。`code_default` は「空のときの実効値」の列を書く。

### 読み出し箇所の置き換え

規則。定数名はそのまま使い、読む式だけを置き換える。

| 規則 | 置き換え |
|---|---|
| R1 | `os.environ.get(X, d)` → `env.flag(X, d)`。`os.environ.get(X)` と `os.getenv(X)` → `env.flag(X)` |
| R2 | `(os.environ.get(X) or "shadow")` のような `or` は `env.flag(X, "shadow")` にする (R1 の特別な形) |
| R3 | `"PYTEST_CURRENT_TEST" in os.environ` → `env.is_set("PYTEST_CURRENT_TEST")` |
| R4 | `os.environ[k] = v` → `env.set_runtime(k, v)` |
| R5 | mapping 全体を渡す箇所 → `env.environ_view()`。子プロセスは `{**env.environ_view()}` |
| R6 | webhook と endpoint key の動的な名前 → `env.secret(k)` |

`generation_inputs.is_enabled` は `env.flag(GENERATION_INPUT_RECORD_ENV, "1").strip().lower() not in _OFF_VALUES` にする。
`from os import environ` があれば import も消す。

箇所の一覧 (109 ファイル、162 行。AST で列挙した。名前は定数の解決ができた行だけに付けた)。件数と行番号は 12-27 の値である。束 1-6 (FL-08、FL-11、FL-14) で消えたファイルと旗の行は対象外にする。下の compose の表も同じ。

| ファイル (src/) | 行: 規則 (名前) |
|---|---|
| assessment/ach_count_shadow.py | 23: R1 (ACH_COUNT_INVARIANT) |
| assessment/detect_decompose.py | 92: R1 (DETECT_NONCLAIM_GATE) |
| assessment/ledger.py | 59: R1 (SYNTHESIS_STATE) |
| assessment/ledger_flags.py | 18: R1 |
| assessment/seed_probe.py | 69: R1 (LEDGER_SEED_PROBE) |
| assessment/standing.py | 459: R1 (STANDING_RESERVE) |
| assessment/stateful.py | 292: R1 (SYNTHESIS_GEO_RESERVE); 1301: R1 (SYNTHESIS_REASSESS_CAP) |
| cti/adversary_claims.py | 25: R1 |
| cti/body_translator.py | 312: R1 (TRANSLATE_FIDELITY_GATE) |
| cti/importance_v2.py | 787: R1 (IMPORTANCE_RECOVERY_SUMMARY_V2) |
| cti/importance_v2_inline.py | 48: R1 (AXES_LOW_JP_BREACH) |
| cti/ioc_llm_verifier.py | 53: R1 (IOC_CVE_VERIFY_CAP); 240: R1 (IOC_CONTEXT_DEFANG) |
| cti/jp_victim_floor.py | 39: R1 (JP_VICTIM_IMPORTANCE_FLOOR) |
| cti/publication_event.py | 119: R1 (EVENT_DATE_SOURCE_RULE_ONLY) |
| cti/recap_event_date.py | 21: R1 (RECAP_EVENT_DATE_NULL) |
| cti/severity_axes.py | 292: R1 (AXES_FROM_BODY) |
| cti/source_basis.py | 178: R1 (SOURCE_RELIABILITY_OVERRIDES_DB) |
| cti/translate_retain_rules.py | 117: R1 (TRANSLATE_RETAIN_LINES_V2) |
| cti/translate_slots.py | 70: R1 |
| digest/claim_support_form.py | 34: R1 (PIR_FOCUS_CLAIM_FORM) |
| digest/deep_dive_ml.py | 55: R1 (DEEPDIVE_ML_PREFILTER) |
| digest/focus_v6.py | 57: R1 (PIR_FOCUS_PROMPT_V6) |
| digest/pir_daily_focus.py | 102: R1 (PIR_FOCUS_CLAIM_GATE) |
| eventnews/event_kind.py | 115: R1 (EVENT_KIND_SYSTEM_V2) |
| eventnews/org_identity.py | 93: R1; 103: R1 (EVENTNEWS_ORG_IDENTITY) |
| eventnews/pair_model.py | 95: R1 (PAIR_MODEL_CHECK) |
| eventnews/stale_regen.py | 52: R1 (EVENTNEWS_STALE_REGEN); 57: R1 |
| grok/backfill.py | 28: R1 (GROK_BACKFILL); 32: R1 (GROK_BACKFILL_LOOKBACK_MINUTES); 44: R1 (GROK_BACKFILL_UNTIL) |
| grok/link_fetch.py | 76: R1 (GROK_LINK_FETCH); 86: R1 |
| local_overlay.py | 32: R1 (KUEBIKO_LOCAL_CONFIG_DIR); 50: R3 (PYTEST_CURRENT_TEST) |
| logging_config.py | 158: R1 (LOG_LEVEL) |
| main.py | 241: R4 |
| ops/flag_drift.py | 97: R5 |
| ops/generation_inputs.py | 59: R1 (GENERATION_INPUT_RECORD) |
| ops/runtime_changes.py | 123: R5 |
| ops/shadow_event_sink.py | 132: R1 (SHADOW_EVENT_SINK); 134: R1 (READ_ONLY) |
| pipeline/dedup_pair_probe.py | 45: R1 (DEDUP_PAIR_PROBE_QUESTION) |
| pipeline/dispatch.py | 59: R1 (PIPELINE_TIME_BUDGET_SECONDS) |
| pipeline/filters.py | 117: R1 (TRIAGE_CONCURRENCY); 394: R1 (GEO_RESCUE_MODE); 405: R1 (GEO_RESCUE_PROMPT); 602: R1 (DEDUP_CLUSTER_SKIP) |
| pipeline/geo_rescue_shadow.py | 72: R1 |
| pipeline/geo_rescue_v2.py | 51: R1 |
| pipeline/loop_priority.py | 30: R1 (GEO_RESCUE_DEFER) |
| pipeline/orchestrator.py | 176: R1 (ARTICLE_CONCURRENCY); 270: R1 (PER_ARTICLE_TIMEOUT_SECONDS); 282: R1 (PIPELINE_SOFT_DEADLINE_RESERVE_SECONDS); 293: R1 (ARTICLE_TIMEOUT_BUDGET_CAP); 1187: R1 (PIPELINE_WEB_ONLY) |
| pipeline/reprocess.py | 184: R1 |
| pipeline/summary.py | 344: R1 (SFT_EVIDENCE_MODELS) |
| pipeline/summary_identifier_check.py | 48: R1 (SUMMARY_IDENTIFIER_CHECK) |
| pipeline/title_translation.py | 45: R1 (TITLE_ZH_RETRY); 53: R1 (TITLE_TRANSLATE_VIA_N) |
| prompts/prompt_store.py | 66: R1 |
| prompts/rubric_store.py | 48: R1 (SUMMARIZER_COMPOSER); 53: R1 (SUMMARIZER_RUBRIC_V8R4) |
| scheduler/job_recovery.py | 224: R1 (JOB_RECOVERY_TIMEOUT_RETRY) |
| semantic_gates/spec.py | 33: R1 |
| sources/source_store.py | 48: R1 (SOURCES_CONFIG_DB) |
| spotlight/tail_gate.py | 59: R1 (SPOTLIGHT_TAIL_V2) |
| storage/db_backend.py | 48: R1 (DATABASE_URL); 53: R1 (DATABASE_URL) |
| storage/event_time.py | 249: R1 (LLM_REPORT_DATE_TZ) |
| synthesis/grounded/detect_ml.py | 123: R1 (DETECT_ML_PREFILTER); 154: R1 (DETECT_ML_UNION) |
| synthesis/grounded/overall_render.py | 63: R1 (SYNTHESIS_OVERALL_ASSESSMENT); 271: R1 (SYNTHESIS_OVERALL_SHADOW_DIR) |
| synthesis/grounded/pipeline.py | 61: R1 (SYNTHESIS_GROUNDED) |
| tools/channel_registry.py | 343: R6 |
| tools/claude_code_client.py | 184: R1 (CLAUDECODE_EFFORT); 187: R1 (CLAUDECODE_USAGE_TAG) |
| tools/content_extractor.py | 136: R1 (PLAYWRIGHT_EXTRACT_CAP); 204: R1 (DNS_ERROR_SPLIT) |
| tools/grok_retry.py | 49: R1 (GROK_UNRENDERED_SUMMARY_EVERY) |
| tools/host_wait.py | 49: R1 (HOST_WAIT) |
| tools/host_watchdog_files.py | 27: R1 (HOST_WATCHDOG_DATA_DIR) |
| tools/hostile_fetch.py | 107: R1 (HOSTILE_FETCH_POLICY); 116: R1 (HOSTILE_FETCH_PAUSE); 120: R1; 208: R1 (HOSTILE_GEOIP_DB); 218: R1 (HOSTILE_GEOIP_DB) |
| tools/llm_client.py | 327: R1 (OLLAMA_KEEP_ALIVE) |
| tools/llm_endpoints.py | 147: R6 |
| tools/local_usage.py | 77: R1 (LLM_USAGE_LOCAL) |
| tools/mobile_tunnel_files.py | 33: R1 (MOBILE_TUNNEL_DATA_DIR) |
| tools/model_registry.py | 262: R1 (SFT_TASK_PREFIX_MODELS); 271: R1 (MODEL_EVAL_ALLOW) |
| tools/model_tiers.py | 357: R1 (MODEL_TIERS_CONFIG_DB); 560: R1 (LLM_LOCAL_FALLBACK); 810: R1 |
| tools/n20_flags.py | 41: R1; 79: R1 (SPOTLIGHT_STAGED_TIMEOUT_SECONDS) |
| tools/ops_host_guard.py | 66: R1 (CLOUDFLARE_TUNNEL_HOSTNAME) |
| tools/playwright_fetch.py | 40: R1 (PLAYWRIGHT_LISTING_CAP) |
| tools/probe_format.py | 44: R1 (DECISION_PROBE_GEMMA4_FORMAT) |
| tools/probe_thresholds.py | 116: R1 (PROBE_THRESHOLDS_TABLE) |
| tools/public_url.py | 31: R1 (CLOUDFLARE_TUNNEL_HOSTNAME) |
| tools/task_prefix.py | 213: R1 (SFT_TASK_PREFIX_MODELS); 282: R1 (SFT_TASK_PREFIX_MODELS) |
| tools/triage_shadow.py | 54: R1 (TRIAGE_SHADOW_BUDGET_SECONDS) |
| tools/user_agent.py | 82: R1 (CONTENT_EXTRACTOR_USER_AGENT); 88: R1 (CONTENT_EXTRACTOR_FIREFOX_UA); 94: R1 (CONTENT_EXTRACTOR_SAFARI_UA); 100: R1 (BOT_UA_NEUTRAL) |
| ui/api/articles_feed.py | 799: R1 (READ_ONLY) |
| ui/api/channels.py | 74: R6 |
| ui/api/model_tiers.py | 466: R4 |
| ui/api/pages.py | 1110: R4; 1111: R4 |
| ui/api/sources.py | 59: R1 (READ_ONLY) |
| ui/app.py | 136: R1 (CTI_PROJECT_ROOT); 660: R1 (SNAPSHOT_WARMUP); 661: R1 (PYTEST_CURRENT_TEST); 691: R1 (PYTEST_CURRENT_TEST); 744: R1 (READ_ONLY) |
| ui/read_only_policy.py | 287: R1 (READ_ONLY_ALLOW_REMOTE_WRITE); 359: R1 (FULL_INSTANCE_URL) |
| ui/routers/auth.py | 65: R1 (PUBLIC_SITE_URL) |
| ui/services/cf_access.py | 83: R5 |
| ui/services/embedding_backfill_job.py | 55: R1 (EMBEDDING_BACKFILL) |
| ui/services/eventnews_hourly_job.py | 187: R1 (EVENTNEWS_HOURLY) |
| ui/services/eventnews_merge_flags.py | 46: R1; 71: R1; 98: R1 (EVENTNEWS_MERGE_MAX_GAP_DAYS); 104: R1 (EVENTNEWS_MERGE_EMBED_FILL_CAP) |
| ui/services/eventnews_merge_job.py | 175: R1 (EVENTNEWS_MERGE); 179: R1 (EVENTNEWS_MERGE_REGEN_CAP); 184: R1 (EVENTNEWS_MERGE_REGEN_BUDGET_SECONDS) |
| ui/services/eventnews_org_alias.py | 29: R1 (EVENTNEWS_ORG_ALIAS_SOURCE) |
| ui/services/importance_v2_job.py | 29: R1 (IMPORTANCE_V2_RECORD) |
| ui/services/jp_ci_board.py | 85: R1 (CI_POSTURE_SIGNAL_V2) |
| ui/services/ledger_reassess_job.py | 28: R1 (LEDGER_REASSESS_HOURLY); 32: R1 (LEDGER_REASSESS_HOURLY_CAP) |
| ui/services/maintenance.py | 25: R1 (BODY_PURGE_DAYS); 55: R1 (RUN_LOGS_RETENTION_DAYS) |
| ui/services/one_path_live.py | 74: R1 (EVENTNEWS_ONE_PATH_SCOPE) |
| ui/services/ops_notify.py | 30: R1 (READ_ONLY); 42: R1 (PYTEST_CURRENT_TEST); 44: R1 (CTI_DISABLE_OPS_NOTIFY) |
| ui/services/pipeline_runner.py | 74: R1; 87: R1 (PIPELINE_TIMEOUT_SECONDS_{*}); 391: R5 |
| ui/services/recent_merge_sample.py | 47: R1 (RECENT_MERGE_SAMPLE_DIR) |
| ui/services/severity_axes_job.py | 47: R1 (SEVERITY_AXES_HOURLY); 51: R1 (SEVERITY_AXES_HOURLY_CAP) |
| ui/services/severity_c_shadow_job.py | 68: R1 (SEVERITY_C_SHADOW_BUDGET_S) |
| ui/services/sleep_aware_timeout.py | 37: R1 (PIPELINE_TIMEOUT_SLEEP_AWARE) |
| ui/services/swr_cache.py | 24: R1 (PYTEST_CURRENT_TEST) |
| ui/services/ua_health.py | 293: R4 |
| ui/services/veto_sample_job.py | 35: R1 (VETO_SAMPLE_DIR) |
| ui/services/vuln_notability_query.py | 46: R1 (VULN_SUBJECT_SCOPE_V2) |

`env.flag` に名前を変数で渡す helper (`_mode(env)`、`_flag(name)`、`_env_float(name, d)`、`spec.env_flag`、`spec.mode_env`) は、helper の中の式だけを置き換える。名前の登録は実行時の検査と下のテストが見る。

### compose の生成

`scripts/gen_compose_env.py [--check]`

1. registry を読む。`passthrough` に service を含む旗を名前順に並べる。
2. `docker-compose.yml` の `kuebiko` と `readonly` の `environment:` にある次の 2 行の間を置き換える。
   `      # >>> generated flags (scripts/gen_compose_env.py) >>>`
   `      # <<< generated flags <<<`
3. 中身は `      NAME: ${NAME:-}` の行だけにする。
4. 同じ入力から `src/tools/env_registry.py` も書く。
5. `--check` は書かずに比べる。差があれば差の行を出して exit 1。
6. marker が無ければ exit 2。

block に入る名前の手書きの行 (今 compose にある旗の行と、その説明の comment) は削除する。説明は registry の `decision` が持つ。`TZ`、`LANG`、`LC_ALL`、`LOG_LEVEL`、`OLLAMA_BASE_URL`、`DATABASE_URL`、`CF_ACCESS_*`、`PUBLIC_SITE_URL`、`FULL_INSTANCE_URL`、readonly の `READ_ONLY: "1"` は手書きのまま残す (excluded の名前と固定値)。

今 compose に無い 52 個の registry の名前は次の行になる。

| 名前 | compose に出す行 | 空のときの実効値 | service | 備考 |
|---|---|---|---|---|
| CI_POSTURE_SIGNAL_V2 | `${CI_POSTURE_SIGNAL_V2:-}` | 0 | 両方 |  |
| CLAUDECODE_EFFORT | `${CLAUDECODE_EFFORT:-}` | '' | 両方 |  |
| CLAUDECODE_USAGE_TAG | `${CLAUDECODE_USAGE_TAG:-}` | '' | 両方 |  |
| CTI_DISABLE_OPS_NOTIFY | `${CTI_DISABLE_OPS_NOTIFY:-}` | '' | 両方 |  |
| DEEPDIVE_ML_PREFILTER | `${DEEPDIVE_ML_PREFILTER:-}` | '' | 両方 |  |
| DETECT_ML_PREFILTER | `${DETECT_ML_PREFILTER:-}` | '' | 両方 |  |
| DETECT_ML_UNION | `${DETECT_ML_UNION:-}` | '' | 両方 |  |
| DETECT_NONCLAIM_GATE | `${DETECT_NONCLAIM_GATE:-}` | 0 | 両方 |  |
| EMBEDDING_BACKFILL | `${EMBEDDING_BACKFILL:-}` | 1 | 両方 |  |
| EVENTNEWS_HOURLY | `${EVENTNEWS_HOURLY:-}` | 1 | 両方 |  |
| EVENTNEWS_MERGE | `${EVENTNEWS_MERGE:-}` | 1 | 両方 |  |
| EVENTNEWS_MERGE_EMBED_FILL_CAP | `${EVENTNEWS_MERGE_EMBED_FILL_CAP:-}` | '' | 両方 |  |
| EVENTNEWS_MERGE_REGEN_BUDGET_SECONDS | `${EVENTNEWS_MERGE_REGEN_BUDGET_SECONDS:-}` | '' | 両方 |  |
| EVENTNEWS_MERGE_REGEN_CAP | `${EVENTNEWS_MERGE_REGEN_CAP:-}` | '' | 両方 |  |
| EVENTNEWS_STALE_MIN_NEW_MEMBERS | `${EVENTNEWS_STALE_MIN_NEW_MEMBERS:-}` | 3 | 両方 |  |
| EVENTNEWS_STALE_REGEN_PER_RUN | `${EVENTNEWS_STALE_REGEN_PER_RUN:-}` | 2 | 両方 |  |
| GENERATION_INPUT_RECORD | `${GENERATION_INPUT_RECORD:-}` | '' | 両方 |  |
| GEO_RESCUE_LEARNED_TIMEOUT_SECONDS | `${GEO_RESCUE_LEARNED_TIMEOUT_SECONDS:-}` | 60 | 両方 |  |
| GEO_RESCUE_V2_MIN_REMAINING_SECONDS | `${GEO_RESCUE_V2_MIN_REMAINING_SECONDS:-}` | 150 | 両方 |  |
| GEO_RESCUE_V2_TIMEOUT_SECONDS | `${GEO_RESCUE_V2_TIMEOUT_SECONDS:-}` | 90 | 両方 |  |
| GROK_BACKFILL | `${GROK_BACKFILL:-}` | 0 | 両方 |  |
| GROK_BACKFILL_LOOKBACK_MINUTES | `${GROK_BACKFILL_LOOKBACK_MINUTES:-}` | '' | 両方 |  |
| GROK_BACKFILL_UNTIL | `${GROK_BACKFILL_UNTIL:-}` | '' | 両方 |  |
| IMPORTANCE_RECOVERY_SUMMARY_V2 | `${IMPORTANCE_RECOVERY_SUMMARY_V2:-}` | 0 | 両方 |  |
| IMPORTANCE_V2_RECORD | `${IMPORTANCE_V2_RECORD:-}` | 1 | 両方 |  |
| IOC_CVE_VERIFY_CAP | `${IOC_CVE_VERIFY_CAP:-}` | '' | 両方 |  |
| LEDGER_REASSESS_HOURLY | `${LEDGER_REASSESS_HOURLY:-}` | 1 | 両方 |  |
| LEDGER_REASSESS_HOURLY_CAP | `${LEDGER_REASSESS_HOURLY_CAP:-}` | '' | 両方 |  |
| LLM_LOCAL_FALLBACK | `${LLM_LOCAL_FALLBACK:-}` | 1 | 両方 |  |
| MODEL_EVAL_ALLOW | `${MODEL_EVAL_ALLOW:-}` | '' | 両方 |  |
| MODEL_TIERS_CONFIG_DB | `${MODEL_TIERS_CONFIG_DB:-}` | 1 | 両方 |  |
| PER_ARTICLE_TIMEOUT_SECONDS | `${PER_ARTICLE_TIMEOUT_SECONDS:-}` | '' | 両方 |  |
| PIPELINE_TIME_BUDGET_SECONDS | `${PIPELINE_TIME_BUDGET_SECONDS:-}` | '' | 両方 |  |
| PIPELINE_WEB_ONLY | `${PIPELINE_WEB_ONLY:-}` | '' | 両方 |  |
| PLAYWRIGHT_EXTRACT_CAP | `${PLAYWRIGHT_EXTRACT_CAP:-}` | '' | 両方 |  |
| PLAYWRIGHT_LISTING_CAP | `${PLAYWRIGHT_LISTING_CAP:-}` | '' | 両方 |  |
| READ_ONLY | — | 0 | 出さない (readonly で "1" を手書き) |  |
| READ_ONLY_ALLOW_REMOTE_WRITE | `${READ_ONLY_ALLOW_REMOTE_WRITE:-}` | 0 | readonly |  |
| RUN_LOGS_RETENTION_DAYS | `${RUN_LOGS_RETENTION_DAYS:-}` | 30 | 両方 |  |
| SEVERITY_AXES_HOURLY | `${SEVERITY_AXES_HOURLY:-}` | 1 | 両方 |  |
| SEVERITY_AXES_HOURLY_CAP | `${SEVERITY_AXES_HOURLY_CAP:-}` | '' | 両方 |  |
| SEVERITY_C_SHADOW_BUDGET_S | — | — | 両方 | 削除するので出さない (FL-11) |
| SFT_EVIDENCE_MODELS | `${SFT_EVIDENCE_MODELS:-}` | '' | 両方 |  |
| SFT_TASK_PREFIX_MODELS | `${SFT_TASK_PREFIX_MODELS:-}` | '' | 両方 |  |
| SNAPSHOT_WARMUP | `${SNAPSHOT_WARMUP:-}` | 1 | 両方 |  |
| SOURCES_CONFIG_DB | `${SOURCES_CONFIG_DB:-}` | 1 | 両方 |  |
| STANDING_RESERVE | `${STANDING_RESERVE:-}` | '' | 両方 |  |
| SUMMARIZER_COMPOSER | `${SUMMARIZER_COMPOSER:-}` | 1 | 両方 |  |
| SYNTHESIS_GEO_RESERVE | `${SYNTHESIS_GEO_RESERVE:-}` | '' | 両方 |  |
| SYNTHESIS_REASSESS_CAP | `${SYNTHESIS_REASSESS_CAP:-}` | '' | 両方 |  |
| TRIAGE_SHADOW_BUDGET_SECONDS | `${TRIAGE_SHADOW_BUDGET_SECONDS:-}` | '' | 両方 |  |
| VULN_SUBJECT_SCOPE_V2 | `${VULN_SUBJECT_SCOPE_V2:-}` | 0 | 両方 |  |

### 既定値を揃える (生成の前に必須)

compose を `${NAME:-}` にすると、実効値はコードの既定になる。コードの既定が本番の値と違う旗は、先にコードを直す。直さないと本番の挙動が変わる。
対象は削除予定を除いて 41 個 (うち state final は 17 個)。台帳の FL-09 は compose と本番の差 (28 個) を数えた。ここはコードと本番の差なので数が違う。
表の「変更後」は 12-27 の本番の値である。FL-08 の判断で値を変える旗 (AXES_LOW_JP_BREACH、SPOTLIGHT_TAIL_V2、JP_VICTIM_IMPORTANCE_FLOOR、EVENTNEWS_MERGE_CLOSURE_RECHECK) と FL-06 の旗は、判断の後の値を使う。

| 旗 | 今の state | コードの既定 → 変更後 | 読む箇所 (src/) | registry の変更 |
|---|---|---|---|---|
| AXES_FROM_BODY | final | 0 → 1 | cti/severity_axes.py:292 | code_default: '1'; prod_expected: '1' |
| AXES_LOW_JP_BREACH | shadow | 0 → shadow | cti/importance_v2_inline.py:48 | code_default: 'shadow'; prod_expected: 'shadow' |
| DECISION_PROBE_GEMMA4_FORMAT | final | 0 → 1 | tools/probe_format.py:44 | code_default: '1'; prod_expected: '1' |
| DEDUP_CLUSTER_SKIP | off | 1 → 0 | pipeline/filters.py:602 | code_default: '0'; prod_expected: '0'; state: final, decide_by: null |
| DEDUP_PAIR_PROBE_QUESTION | final | v2 → v3 | pipeline/dedup_pair_probe.py:45 | code_default: 'v3'; prod_expected: 'v3' |
| DNS_ERROR_SPLIT | final | 0 → 1 | tools/content_extractor.py:204 | code_default: '1'; prod_expected: '1' |
| EVENTNEWS_ENTITY_GATE | shadow | 0 → shadow | tools/n20_flags.py:50 | code_default: 'shadow'; prod_expected: 'shadow' |
| EVENTNEWS_MERGE_CLOSURE_RECHECK | shadow | 0 → shadow | ui/services/eventnews_merge_flags.py:54 | code_default: 'shadow'; prod_expected: 'shadow' |
| EVENTNEWS_MERGE_FREQUENT_RECENT_GAP_HOURS | final | 24 → 72 | ui/services/eventnews_merge_flags.py:81 | code_default: '72'; prod_expected: '72' |
| EVENTNEWS_ORG_IDENTITY | shadow | 0 → shadow | eventnews/org_identity.py:103 | code_default: 'shadow'; prod_expected: 'shadow' |
| EVENTNEWS_SPLIT_DISCREPANCY | judging | 0 → 1 | tools/n20_flags.py:63 | code_default: '1'; prod_expected: '1' |
| EVENTNEWS_STALE_REGEN | shadow | 0 → 1 | eventnews/stale_regen.py:52 | code_default: '1'; prod_expected: '1'; state: final (利用者が 1 を選んだ場合) |
| EVENTNEWS_SUBJECT_SCHEMA | final | 0 → 1 | tools/n20_flags.py:55 | code_default: '1'; prod_expected: '1' |
| EVENT_DATE_SOURCE_RULE_ONLY | shadow | 0 → 1 | cti/publication_event.py:119 | code_default: '1'; prod_expected: '1'; state: final, decide_by: null |
| EVENT_KIND_SYSTEM_V2 | off | 0 → 1 | eventnews/event_kind.py:115 | code_default: '1'; prod_expected: '1'; state: final, decide_by: null |
| GEO_RESCUE_MODE | final | deliver → analysis | pipeline/filters.py:394 | code_default: 'analysis'; prod_expected: 'analysis' |
| GROK_LINK_FETCH | final | shadow → on | grok/link_fetch.py:76 | code_default: 'on'; prod_expected: 'on' |
| HOSTILE_FETCH_PAUSE | off | '' → 0 | tools/hostile_fetch.py:116 | code_default: '0'; prod_expected: '0' |
| HOSTILE_FETCH_POLICY | final | shadow → 1 | tools/hostile_fetch.py:107 | code_default: '1'; prod_expected: '1' |
| HOST_WAIT | shadow | 0 → shadow | tools/host_wait.py:49 | code_default: 'shadow'; prod_expected: 'shadow' |
| IOC_CONTEXT_DEFANG | judging | 0 → 1 | cti/ioc_llm_verifier.py:240 | code_default: '1'; prod_expected: '1'; state: final, decide_by: null |
| JOB_RECOVERY_TIMEOUT_RETRY | shadow | 0 → shadow | scheduler/job_recovery.py:224 | code_default: 'shadow'; prod_expected: 'shadow' |
| JP_VICTIM_IMPORTANCE_FLOOR | judging | 0 → shadow | cti/jp_victim_floor.py:39 | code_default: 'shadow'; prod_expected: 'shadow' |
| LLM_REPORT_DATE_TZ | off | utc → jst | storage/event_time.py:249 | code_default: 'jst'; prod_expected: 'jst'; state: final, decide_by: null |
| OLLAMA_KEEP_ALIVE | final | '' → 30m | tools/llm_client.py:327 | code_default: '30m'; prod_expected: '30m' |
| ORG_IDENTITY_CONTEXT_WINDOW | off | 0 → 1 | eventnews/org_identity.py:213 | code_default: '1'; prod_expected: '1'; state: final, decide_by: null |
| PIPELINE_TIMEOUT_SLEEP_AWARE | shadow | off → shadow | ui/services/sleep_aware_timeout.py:37 | code_default: 'shadow'; prod_expected: 'shadow' |
| PIR_FOCUS_CLAIM_FORM | off | yesno → nli3 | digest/claim_support_form.py:34 | code_default: 'nli3'; prod_expected: 'nli3'; state: final, decide_by: null |
| PIR_FOCUS_CLAIM_GATE | shadow | 0 → shadow | digest/pir_daily_focus.py:102 | code_default: 'shadow'; prod_expected: 'shadow' |
| RECAP_EVENT_DATE_NULL | shadow | 0 → 1 | cti/recap_event_date.py:21 | code_default: '1'; prod_expected: '1'; state: final, decide_by: null |
| SHADOW_EVENT_SINK | final | 0 → 1 | ops/shadow_event_sink.py:132 | code_default: '1'; prod_expected: '1' |
| SPOTLIGHT_STAGED_TIMEOUT_SECONDS | final | 3000 → 300 | tools/n20_flags.py:79 | code_default: '300'; prod_expected: '300' |
| SPOTLIGHT_TAIL_V2 | shadow | 0 → shadow | spotlight/tail_gate.py:59 | code_default: 'shadow'; prod_expected: 'shadow' |
| SUBJECT_HARM_GATE | off | 0 → shadow | semantic_gates/spec.py:33 (GateSpec.mode_env) | code_default: 'shadow'; prod_expected: 'shadow'; state: shadow, decide_by: (deploy 日 + 14 日) |
| SYNTHESIS_GROUNDED | final | 0 → 1 | synthesis/grounded/pipeline.py:61 | code_default: '1'; prod_expected: '1' |
| SYNTHESIS_OVERALL_ASSESSMENT | final | 0 → 1 | synthesis/grounded/overall_render.py:63 | code_default: '1'; prod_expected: '1' |
| SYNTHESIS_STATE | final | 0 → 1 | assessment/ledger.py:59 | code_default: '1'; prod_expected: '1' |
| TITLE_TRANSLATE_VIA_N | off | 0 → all | pipeline/title_translation.py:53 | code_default: 'all'; prod_expected: 'all'; state: final, decide_by: null |
| TITLE_ZH_RETRY | final | 0 → 1 | pipeline/title_translation.py:45 | code_default: '1'; prod_expected: '1' |
| TRANSLATE_FIDELITY_GATE | final | shadow → ident | cti/body_translator.py:312 | code_default: 'ident'; prod_expected: 'ident' |
| TRANSLATE_RETAIN_LINES_V2 | shadow | 0 → shadow | cti/translate_retain_rules.py:117 | code_default: 'shadow'; prod_expected: 'shadow' |

直し方の注意。
- `OLLAMA_KEEP_ALIVE`: `tools/llm_client.py:327` を `env.flag("OLLAMA_KEEP_ALIVE", "30m")` にする。
- `SPOTLIGHT_STAGED_TIMEOUT_SECONDS`: `tools/n20_flags.py:73` の定数を 300.0 にする。実測の最大は 169 秒。
- 定数で既定を持つ旗は定数の値を変える。
- `SHADOW_EVENT_SINK`: テストは DB に書かない。`tests/conftest.py:18-19` の autouse fixture がすでに `0` を入れている。追加は要らない。
- 落ちるテストは 12-27 に確定した。scratch の複製で 41 個の既定を新しい値に書き換え、現行との差を取った (通信と複製外への書き込みを禁じた実行)。38 file、100 件が新しく落ちる。直しは下の「既定の変更で落ちるテスト」の表。
  - 走らせたのは、旗を読む module を直接か 1 段で import する 335 file。残りの file は走らせていない。実装のコミットで `uv run pytest tests/unit` を全部流す。
  - e04164b4 の時点で落ちているテストは repo の RP-01 (表 T1) が持つ。その中のテストは既定の影響が隠れるので、RP-01 を先に直してから本項を入れる。
- `semantic_gates/spec.py:33` の `gate_mode` は 3 つの関門が共有する。既定を `shadow` にするのは FL-08 8-1 (ARTICLE_SCOPE_GATE と CLAIM_DIRECTION_PROBE の削除) の後にする。先にすると、削除予定の 2 関門の既定も `shadow` になる。
- ホストの評価 script は本番と同じ既定で動くようになる。旧腕を測る script は env を明示する。

#### 既定の変更で落ちるテスト

直し方は 2 つ。旧の挙動を試すテストは旧の値を `monkeypatch.setenv` で入れる。「未設定なら off」を確かめるテストは期待値を新しい既定にする (`delenv` は残す)。テスト名は `flags/r5` の実行記録にある。

| テスト file (tests/unit/test_*.py) | 失敗数 | 旗 | 直し |
|---|---|---|---|
| calibrate_probes_script | 2 | DECISION_PROBE_GEMMA4_FORMAT | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0) |
| claim_support_form | 3 | PIR_FOCUS_CLAIM_FORM | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (PIR_FOCUS_CLAIM_FORM=yesno)。既定を確かめる 1 件は期待値を新しい既定にする |
| dedup_pair_probe | 2 | DEDUP_PAIR_PROBE_QUESTION | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DEDUP_PAIR_PROBE_QUESTION=v2)。既定を確かめる 1 件は期待値を新しい既定にする |
| event_date_source_rule | 1 | EVENT_DATE_SOURCE_RULE_ONLY | 既定を確かめる 1 件は期待値を新しい既定にする |
| event_kind_system_v2 | 2 | EVENT_KIND_SYSTEM_V2 | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENT_KIND_SYSTEM_V2=0) |
| eventnews_entity_grounding | 3 | EVENTNEWS_SUBJECT_SCHEMA | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_SUBJECT_SCHEMA=0) |
| eventnews_fact_anchor | 4 | EVENTNEWS_SUBJECT_SCHEMA | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_SUBJECT_SCHEMA=0) |
| eventnews_merge_job | 1 | EVENTNEWS_MERGE_FREQUENT_RECENT_GAP_HOURS | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_MERGE_FREQUENT_RECENT_GAP_HOURS=24) |
| eventnews_org_identity_service | 1 | EVENTNEWS_ORG_IDENTITY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_ORG_IDENTITY=0) |
| eventnews_solo_prompt | 3 | EVENTNEWS_SUBJECT_SCHEMA, EVENTNEWS_SPLIT_DISCREPANCY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_SUBJECT_SCHEMA=0, EVENTNEWS_SPLIT_DISCREPANCY=0) |
| eventnews_subject_gate | 4 | EVENTNEWS_SUBJECT_SCHEMA, EVENTNEWS_SPLIT_DISCREPANCY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_SUBJECT_SCHEMA=0, EVENTNEWS_SPLIT_DISCREPANCY=0)。既定を確かめる 1 件は期待値を新しい既定にする |
| eventnews_v9_slim | 1 | EVENTNEWS_SPLIT_DISCREPANCY, EVENTNEWS_SUBJECT_SCHEMA | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_SPLIT_DISCREPANCY=0, EVENTNEWS_SUBJECT_SCHEMA=0) |
| eventnews_version_monotonic | 1 | EVENTNEWS_SUBJECT_SCHEMA, EVENTNEWS_SPLIT_DISCREPANCY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (EVENTNEWS_SUBJECT_SCHEMA=0, EVENTNEWS_SPLIT_DISCREPANCY=0) |
| geo_rescue_learned | 3 | DECISION_PROBE_GEMMA4_FORMAT | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0) |
| geo_rescue_threshold_by_model | 2 | DECISION_PROBE_GEMMA4_FORMAT | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0) |
| geo_rescue_v2 | 1 | DECISION_PROBE_GEMMA4_FORMAT | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0) |
| grok_link_fetch | 1 | GROK_LINK_FETCH | 既定を確かめる 1 件は期待値を新しい既定にする |
| hostile_fetch | 3 | HOSTILE_FETCH_POLICY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (HOSTILE_FETCH_POLICY=shadow)。既定を確かめる 1 件は期待値を新しい既定にする |
| hostile_gate_bypass_fixes | 2 | HOSTILE_FETCH_POLICY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (HOSTILE_FETCH_POLICY=shadow)。既定を確かめる 1 件は期待値を新しい既定にする |
| hostile_review_fixes | 1 | HOSTILE_FETCH_POLICY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (HOSTILE_FETCH_POLICY=shadow) |
| ioc_context_defang | 1 | IOC_CONTEXT_DEFANG | 既定を確かめる 1 件は期待値を新しい既定にする |
| llm_client | 1 | OLLAMA_KEEP_ALIVE | 既定を確かめる 1 件は期待値を新しい既定にする |
| llm_report_date | 2 | LLM_REPORT_DATE_TZ, RECAP_EVENT_DATE_NULL | 既定を確かめる 2 件は期待値を新しい既定にする |
| org_identity | 5 | DECISION_PROBE_GEMMA4_FORMAT, ORG_IDENTITY_CONTEXT_WINDOW, EVENTNEWS_ORG_IDENTITY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0, ORG_IDENTITY_CONTEXT_WINDOW=0, EVENTNEWS_ORG_IDENTITY=0)。既定を確かめる 2 件は期待値を新しい既定にする |
| pir_focus_claim_gate | 6 | PIR_FOCUS_CLAIM_FORM, PIR_FOCUS_CLAIM_GATE | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (PIR_FOCUS_CLAIM_FORM=yesno, PIR_FOCUS_CLAIM_GATE=0)。既定を確かめる 1 件は期待値を新しい既定にする |
| probe_format_switch | 11 | DECISION_PROBE_GEMMA4_FORMAT, DEDUP_PAIR_PROBE_QUESTION | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0, DEDUP_PAIR_PROBE_QUESTION=v2)。既定を確かめる 1 件は期待値を新しい既定にする |
| probe_thresholds | 4 | DECISION_PROBE_GEMMA4_FORMAT | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0) |
| probe_thresholds_wiring | 8 | DECISION_PROBE_GEMMA4_FORMAT, PIR_FOCUS_CLAIM_FORM | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DECISION_PROBE_GEMMA4_FORMAT=0, PIR_FOCUS_CLAIM_FORM=yesno) |
| quality_fixes_2026_06_16 | 1 | DEDUP_CLUSTER_SKIP | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (DEDUP_CLUSTER_SKIP=1) |
| semantic_gates | 3 | SUBJECT_HARM_GATE (gate_mode の既定) | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (SUBJECT_HARM_GATE=0)。既定を確かめる 1 件は期待値を新しい既定にする |
| severity_axes | 3 | AXES_FROM_BODY | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (AXES_FROM_BODY=0) |
| situation_ledger | 1 | SYNTHESIS_STATE | 既定を確かめる 1 件は期待値を新しい既定にする |
| spotlight_staged | 1 | SPOTLIGHT_STAGED_TIMEOUT_SECONDS | 既定を確かめる 1 件は期待値を新しい既定にする |
| subject_harm_gate | 1 | SUBJECT_HARM_GATE | 既定を確かめる 1 件は期待値を新しい既定にする |
| synthesis | 1 | SYNTHESIS_GROUNDED | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (SYNTHESIS_GROUNDED=0) |
| synthesis_overall_render | 1 | SYNTHESIS_OVERALL_ASSESSMENT | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (SYNTHESIS_OVERALL_ASSESSMENT=0) |
| title_translation | 8 | TITLE_TRANSLATE_VIA_N | 旧の挙動を試すテストは先頭に autouse の fixture を足し setenv (TITLE_TRANSLATE_VIA_N=0) |
| translate_retain_rules | 1 | TRANSLATE_RETAIN_LINES_V2 | 既定を確かめる 1 件は期待値を新しい既定にする |

### 束 2-1 より前に旗を足すとき
M1 より前の束で足す旗 (`LEDGER_SEED_E2`、`SUMMARY_ANALYST_NOTE`、`DENIED_DETERMINISTIC_FILL`、`HEALTH_FINDINGS` など) は、今の仕組みで入れる。
- 読み出しは `os.environ.get(<名前>_ENV, <既定>)`。定数名は `_ENV` で終える (今の走査器が拾う)。
- 登録簿は今の欄で書き、`compose_default` も書く。`evidence_source` と `judge_cmd` は先に書いてよい (今のテストは無視する)。
- `docker-compose.yml` の `kuebiko` に `NAME: ${NAME:-<compose_default>}` を手で足す。readonly が読む旗は両方に足す。
- M1 の移行がまとめて置き換える。上の件数 (52、41) に無い旗も、同じ規則で移す。

### 移行の順
1. `feat(env): add env.py, generated registry and generator` — yaml に追加の登録と新項目。読み出しはまだ変えない。
2. `refactor(env): read flags through env.flag (tools, cti, eventnews)`
3. `refactor(env): read flags through env.flag (pipeline, assessment, synthesis, digest)`
4. `refactor(env): read flags through env.flag (ui, scheduler, storage, others)`
5. `test(env): ban raw environment access under src`
6. `chore(flags): make code defaults equal production values`
7. `chore(compose): generate flag pass-through block`
8. `feat(ops): add check_flags preflight and rework flag_drift`

### テスト
| テスト | 固定する挙動 |
|---|---|
| `tests/unit/test_env.py::test_flag_returns_default_for_unset_and_blank` | 空は未設定と同じ |
| `tests/unit/test_env.py::test_flag_rejects_unregistered_name` | 未登録は例外 |
| `tests/unit/test_env.py::test_prefix_pattern_accepts_pipeline_timeout` | 型の名前を通す |
| `tests/unit/test_env_access_ban.py::test_no_raw_environ_under_src` | `src/` で `os.environ` / `os.getenv` / `from os import environ` は `tools/env.py` だけ |
| `tests/unit/test_env_access_ban.py::test_secret_is_called_only_from_secret_modules` | `secret()` は channel_registry、ui/api/channels、llm_endpoints だけ |
| `tests/unit/test_runtime_flags_registry.py::test_env_registry_and_compose_are_generated` | `gen_compose_env --check` が 0 |
| 同 `::test_every_env_constant_is_registered` | `*_ENV` と `*_FLAG` の定数、`env.flag("X")` の literal、PromptSpec.env_flag、GateSpec.mode_env がすべて名簿にある |
| 同 `::test_no_stale_registry_entries` | 名簿の名前がコードにある |
| 同 `::test_code_default_equals_prod_expected` | `host_override` が無ければ一致 |
| 同 `::test_code_default_matches_runtime` | registry の `code_default` と、env を空にして呼んだ accessor の結果が一致する (accessor の表をテストに持つ) |
| 同 `::test_pending_flags_declare_evidence_and_judge` | shadow と judging は 2 項目が必須。`shadow_event:` の名前は allowlist にある |

`src/tools/flag_scan.py` と、その走査だけのテストは削除する (`grep -rn flag_scan src tests scripts` で参照はテストだけ)。`tests/unit/test_runtime_flags_registry.py` の `scan_flags` を使うテストと、`compose_default` を使うテスト (`test_compose_default_matches_docker_compose`、FL-05 で足す `test_prod_expected_set_when_compose_default_set`) は削除し、上の表のテストに置き換える。
期日超過を日付依存の unit test にしない (M1 の決定)。今ある期日のテストがあれば残さない。

### `flag_drift.py` の変更
- `find_value_drift(entries, environ)`: 実効値 = `environ` の値が非空ならそれ、無ければ `code_default`。期待値 = `prod_expected` が null でなければそれ、無ければ `code_default`。違う名前を返す。
- `find_contradictions(entries, environ) -> list[tuple[str, str]]` を足す。`requires` が満たされない非既定の旗と、`overridden_by` が成り立つ旗 (state が shadow/judging) を返す。
- `build_flag_findings() -> list[Finding]` を足す。`Finding` の型は M3 の定義を使う。

| key | severity | 条件 | detail |
|---|---|---|---|
| `flags.drift:<NAME>` | warn | 実効値 ≠ 期待値 | 実効値と期待値 |
| `flags.overdue:<NAME>` | warn (長く残る分の段上げは M3 の `ESCALATE_AFTER_DAYS`) | state が shadow/judging で `decide_by` < 今日 | 期日と judge_cmd |
| `flags.contradiction:<NAME>` | info | 上の矛盾 | 条件の式 |

- `format_line` は M3 が入るまで残す。drift は全件を出す。超過は古い順に 5 件と残りの件数を出す。
- テスト: `tests/unit/test_flag_drift.py::test_unset_and_blank_use_code_default`、`::test_line_lists_every_value_drift`、`::test_overridden_pending_flag_is_reported`。

### deploy の前の検査 `scripts/check_flags.py`
呼び出し: `uv run python scripts/check_flags.py [--strict] [--json] [--allow-overdue NAME ...] [--list-redundant]`
`scripts/deploy_app.sh` (M4) は build の前に `--strict` で呼ぶ。

入力。
- registry。
- 次の deploy の値: `docker compose config --format json` の `services.kuebiko.environment` から **registry の名前だけ**を取り出す。他の値は読み捨て、出力もしない。
- 稼働中の値: `docker exec kuebiko printenv <NAME>` を名前ごとに呼ぶ。

出力。1 行 1 件で、順は固定する。
```
FAIL generated  docker-compose.yml is out of sync (run scripts/gen_compose_env.py)
FAIL drift      NAME next=<v> expected=<v>
FAIL overdue    NAME decide_by=YYYY-MM-DD judge: <judge_cmd>
WARN pending    NAME running=<v> next=<v>
WARN contradiction NAME <条件>
check_flags: fail=N warn=M
```
終了コード。
- 0: `--strict` でない、または FAIL が 0 件。
- 1: `--strict` で FAIL が 1 件以上。
- 2: registry が読めない、docker が使えないなど、評価できない。deploy は止める。

`--allow-overdue NAME` はその 1 件を WARN にする。緊急の deploy 用で、deploy_app.sh は引数をそのまま渡す。
テストは `tests/unit/test_check_flags.py::test_strict_exit_codes` と `::test_never_prints_unregistered_env` (入力の辞書を差し替える)。

### 戻し方
コミット単位で revert する。compose の block (7) と env.py の移行 (2-4) は一緒に戻す。古いコードは空文字を未設定と扱わない箇所があるためである。DB の変更はない。

### この仕組みで直る項目
FL-02 (名簿に無い名前を文書に書けない)、FL-03、FL-04、FL-05、FL-09、FL-13。FL-01 と FL-07 は `requires` とテストで再発を減らす。

## FL-01 `LEDGER_SEED_PROBE` が何も切り替えず、E2 が止められない
- 重大度・規模: HIGH・S (修正) と M (測定)　依存: なし。M1 より先に単独で入れる
- 現状: `assessment/stateful.py` の開設の繰り返し (l.1700-1720) が `run_seed_probe_shadow` と `apply_e2` を無条件に呼ぶ。`seed_probe.py:67 seed_probe_mode()` は src から呼ばれない。12-27 の `shadow_events` で s27det28c は 36 開設、問うた行は外す 93・残す 54。36 開設のうち 31 は `detect_bundles.claim_id` で結合できる。
- 原因: `286253bc` が `LEDGER_SEED_E2` を焼き込むとき、同じ条件式を共有していた `LEDGER_SEED_PROBE` の分岐も消した。
- 変更:
  1. `src/assessment/seed_probe.py`: `SEED_PROBE_ENV`、`seed_probe_mode`、`SeedProbeMode` を削除する。次を足す。
     ```python
     SEED_E2_ENV = "LEDGER_SEED_E2"
     def seed_e2_enabled() -> bool:
         return os.environ.get(SEED_E2_ENV, "1").strip() != "0"   # M1 後は env.flag(SEED_E2_ENV, "1")
     ```
     `run_seed_probe_shadow` に keyword 引数 `e2_applied: bool = True` を足し、記録の payload に `e2_applied` を足す。module の docstring の「開設の出力は変えない」を「問いは常に記録する。`LEDGER_SEED_E2=1` (既定) で E2 の行を開設の根拠から外す」にする。
  2. `src/assessment/stateful.py`: ループの前で `e2_on = seed_e2_enabled()`。`run_seed_probe_shadow(..., e2_applied=e2_on)`。`applied = apply_e2(expanded, hist_ids, probe_result.e2_removed if e2_on else ())`。comment も直す。
  3. `config/runtime_flags.yaml`: `LEDGER_SEED_PROBE` の項を削除し、`LEDGER_SEED_E2` (code_default '1'、prod_expected '1'、values 0|1、state judging、decide_by 2027-01-15、evidence_source `shadow_event:ledger_seed_probe_shadow`、judge_cmd `uv run python scripts/judge_seed_e2.py score`) を足す。
  4. `docker-compose.yml`: `LEDGER_SEED_PROBE` の行を `LEDGER_SEED_E2: ${LEDGER_SEED_E2:-1}` にする (M1 の生成後は自動)。
  5. `docs/changelog_flags.md` に 1 行足す (戻し方は `LEDGER_SEED_E2=0`)。
- 測定 (s27):
  - 新規 `scripts/judge_seed_e2.py freeze|label|score`。出力先は `data/eval/seed_e2_s27/`。作りは `data/eval/jp_victim_floor_1128/run.py` と同じにする (`make_opus_judge`、`OpusBudget`)。
  - freeze の標本。問うた行の全部を取る (塊の行も含む)。
    ```sql
    SET statement_timeout='20s';
    WITH e AS (
      SELECT payload_json::jsonb p FROM shadow_events
      WHERE event='ledger_seed_probe_shadow' AND ts>='2026-12-25T05'
        AND payload_json::jsonb->>'model'='kuebiko-sft:s27det28c' LIMIT 500
    ), r AS (
      SELECT p->>'situation' claim_id, x.aid, x.decision, (p->'probabilities'->>x.aid)::float prob
      FROM e, LATERAL (
        SELECT jsonb_array_elements_text(p->'e2_removed_ids') aid, 'removed' decision
        UNION ALL SELECT jsonb_array_elements_text(p->'e2_kept_ids'), 'kept') x
    )
    SELECT r.claim_id, b.claim, r.aid, r.decision, r.prob, a.title, a.summary
    FROM r LEFT JOIN detect_bundles b ON b.claim_id=r.claim_id
    JOIN LATERAL (SELECT title, summary FROM articles WHERE article_id=r.aid ORDER BY id DESC LIMIT 1) a ON true
    ORDER BY r.claim_id, r.aid LIMIT 1000;
    ```
  - 裁定。入力は claim、記事の題、要約だけにする。確率と decision は渡さない。答えは `same_event` / `downstream_victim` (同じ供給元の侵害の別の被害組織) / `other`。2 回独立で、割れた行は境界にして除く。
  - 線 (測定の前に固定する)。(1) 残した行の `other` の割合の Wilson 上限 ≤ 0.25。(2) `same_event` のうち外された割合 ≤ 0.05。`downstream_victim` は件数だけを報告する。
  - `detect_bundles` に claim の無い開設がある (36 件中 5 件)。claim が NULL の行は裁定に出さない。12-27 の裁定できる行は、残した行 47、外した行 72 (全体は 54 と 93)。
  - 以後の記録に claim を残すため、FL-01 の変更で `run_seed_probe_shadow` の payload に `claim` を足し、freeze は payload の claim を先に使う。
  - 標本が残した行 50 未満なら、開設が増えるまで待つ (現在 47)。
  - 費用は約 300 回の Opus。利用者の承認の後に行う。
  - 合格なら state final。不合格なら `.env` に `LEDGER_SEED_E2=0` を書いて kuebiko を再作成し、`code_default` を '0' にする。
- データの移行: なし
- テスト: `tests/unit/test_seed_probe.py::test_e2_flag_zero_keeps_all_rows` (stateful の経路で根拠が入力のまま)、`::test_e2_default_removes_rejected_rows`、`::test_event_records_e2_applied`。`seed_probe_mode` の `test_mode` は削除する。`test_fixed_measurement_constants` の `SEED_PROBE_ENV` の行は `SEED_E2_ENV == "LEDGER_SEED_E2"` に直す。他のテストは残す。`tests/unit/test_stateful_ledger.py:48-69` の fake probe はそのまま使える。
- 確認: `uv run pytest tests/unit/test_seed_probe.py tests/unit/test_stateful_ledger.py`。deploy の後、次の開設の記録に `e2_applied: true` が出る。
- 戻し方: コミットを revert する。
- 完了の条件: 旗 0 で E2 が止まることがテストにあり、registry と実装が一致し、測定の結果が `docs/replay_prereg/seed_filter_combo_1204.md` に追記されている。
- 利用者の判断: 測定の前の E2 をどうするか。推奨は有効のまま (12-10 から本番の挙動)。止める場合は同じ実装で `.env` に 0 を書くだけである。
- コミット: `fix(ledger): restore an off switch for the E2 seed filter` → `test(ledger): add s27 E2 adjudication script`

## FL-02 文書の戻し方 `PIR_DRIVEN_TRIAGE=0` が効かない
- 重大度・規模: HIGH・S (文書) と M (掃除)　依存: テストは M1 と M11
- 現状: `AGENTS.md:776, 795-804`、`docs/pir_system.md:135-149`、`tools/article_triage.py:159, 226, 349-353`、`cti/router.py:15, 94` に名前がある。`pir/integration.py:112 is_pir_driven_triage_enabled()` は有効な PIR があるかだけを見る。`PIR_DRIVEN_ROUTING` を読むコードもない。
- 原因: `392fa4ae` がコードと registry だけを直した。
- 変更:
  1. `AGENTS.md` l.776 の fallback の欄を「`_build_prompt_legacy_hardcoded()` (有効な PIR が 0 件か、high 基準が空のときだけ)」にする。
  2. `AGENTS.md` の「### 緊急 rollback」の節 (見出しから「即座に元の挙動に戻せる。」まで) を次に置き換える。
     ```
     ### 緊急 rollback
     環境変数の切り替えはない (2026-12-25 に撤去)。原因ごとに戻す。
     - PIR の編集が原因: `GET /api/v1/config-history/pir` で版を確かめ、
       `POST /api/v1/config-history/pir/revert` に `{"version": <戻し先>}` を送る。次の実行から反映。
     - triage の指示文の編集が原因: 同じ手順を key `triage_rubric` で行う。
       層分けそのものを外すときは `.env` に `TRIAGE_COMPOSER=0` を書き kuebiko を再作成する。
     - モデルが原因: §2 の「LLM モデルの切替手順」の 5。
     ```
     `TRIAGE_COMPOSER` が効くのは M1 の compose 生成の後である。先にこの節を入れる場合は、その 1 文を M1 と同じコミットにする。
  3. `docs/pir_system.md` の「## 緊急 rollback」の節 (l.135-149) を同じ内容にする。
  4. `tools/article_triage.py` l.159 の docstring を「有効な PIR が無いとき、hardcoded の基準を使う。」にする。l.226 の「(env `PIR_DRIVEN_TRIAGE=0` の rollback 実体)」を「(PIR が無いときの経路)」にする。l.349-353 の env に関する 3 文を削除する。
  5. `cti/router.py:15, 94` の「(PIR_DRIVEN_TRIAGE)」を削除する。
  6. `.env.example`: 次の 37 の名前の行と、その直上の説明を削除する: ACH_EVIDENCE_CAP, ACTOR_CANDIDATE_HARVEST, ADVERSARY_IOC_GATE, ADVERSARY_TIER, ALERT_EXCLUDE_LAW_ENFORCEMENT, AXES_RECOVERABILITY_FIX, DEDUP_CLUSTER_JUDGE, DETECT_ML_SHADOW, EVENTNEWS_FOCUS_RECORD, EVENTNEWS_MASKED_VICTIM_GATE, EVENTNEWS_MERGE_BULLETIN_BRIDGE_GATE, EVENTNEWS_MERGE_CVE_GATE, EVENTNEWS_MERGE_FOCUS_GATE, EVENTNEWS_MERGE_REPORT_PERIOD_GATE, EVENTNEWS_ORG_NORM, EVENT_DATE_MONTH_FORM, GEOPOLITICAL_HIGH_CAP, INGEST_GEO_THEATRE_HINT, INGEST_RULE_V2, INVOLVED_COUNTRY_GATE, PIR_JUDGE_REASON_V2, PIR_LLM_JUDGE, PIR_SIGNAL_FIRST, ROUTING_RULES_ENGINE, ROUTING_V2_INLINE_AXES, SPOTLIGHT_REPETITION_GUARD, SUMMARY_REPETITION_GUARD, SYNTHESIS_COT_NOTES, SYNTHESIS_SIR_REF, THIN_BODY_GATE, THIN_BODY_PROBE, TRANSLATE_QUEUE_BACKOFF, TRIAGE_FLAT, TTP_EVIDENCE_GATE, TTP_LIMIT, VICTIM_COUNTRY_FILL, VICTIM_COUNTRY_GATE_KEYWORD。残る旗の例の値は registry の prod_expected に直す (HOSTILE_FETCH_POLICY=1、AXES_FROM_BODY=1、GEO_RESCUE_MODE=analysis、SYNTHESIS_GROUNDED=1、SYNTHESIS_STATE=1)。
  7. `ui/services/file_catalog.py:246-270` の FACT_ANCHOR の説明を削除する。今の挙動だけを 1 文で書く。
  8. `cti/routing_rules.py:10` の ROUTING_RULES_ENGINE の記述を削除する。
  9. `docs/changelog_flags.md` の表の直前に 1 段落を足す: 「`config/runtime_flags.yaml` に無い旗の行は履歴である。その名前を設定しても何も起きない。」
  10. 削除済みの旗の名前を設定する script (DETECT_WRITER_CAP_REFILL, DETECT_WRITER_GATES, EVENTNEWS_MASKED_VICTIM_GATE, EVENTNEWS_MERGE_REPORT_PERIOD_GATE, EVENTNEWS_ORG_NORM, EVENTNEWS_SELECT_RECENT, EVENTNEWS_VERSION_EXTRACT_V2, FACT_ANCHOR, PIR_DRIVEN_TRIAGE, TRIAGE_FLAT) は `grep -rln <名前> scripts` で出し、比較の腕が同じになる script は削除する。腕が意味を持たなくなるためである。registry の `judge_cmd`、`AGENTS.md`、他の script が参照するもの (例 `scripts/eventnews_stale_regen.py`、`scripts/verify_pir_migration.py`) は消さず、旗の行だけを直す。削除の一覧は M11 に載せる。
  - src の残りの comment (84 の名前) は、そのファイルを触る作業で直す。テストの対象にしない。
- データの移行: なし
- テスト: repo M11 (`tests/unit/gates/`) の `test_env_names_in_docs.py::test_documented_env_names_are_registered` (定義はそちら。対象に `docs/pir_system.md` を含む)。本項目の文書修正はそのテストの有効化より先に入れる。
- 確認: repo M11 のテスト (有効化の前は下の grep)。`grep -rn PIR_DRIVEN AGENTS.md docs/pir_system.md src` が 0 件。
- 戻し方: revert
- 完了の条件: 文書の戻し方がすべて実際に効く手順である。
- 利用者の判断: なし
- コミット: `docs: replace the dead PIR rollback with the real ones` → `chore: drop removed flags from .env.example and comments`

## FL-03 52 の旗が container に渡らない
- 重大度・規模: HIGH・M　依存: M1
- 現状: compose に `env_file` が無い。`SOURCES_CONFIG_DB=0` (AGENTS.md:49) と `MODEL_TIERS_CONFIG_DB=0` (AGENTS.md:186) は `.env` に書いても届かない。
- 原因: passthrough が手書きで、既存のテストは「無い」と「null」を区別しない。
- 変更: M1 の「compose の生成」と「既定値を揃える」。M1 より前に急いで直す場合は、`services.kuebiko.environment` に次の 2 行だけを足す: `SOURCES_CONFIG_DB: ${SOURCES_CONFIG_DB:-1}`、`MODEL_TIERS_CONFIG_DB: ${MODEL_TIERS_CONFIG_DB:-1}`。readonly にも同じ 2 行を足し、registry の `compose_default` を '1' にする。
- 併せて直す: `AGENTS.md:186` の段落の「コード既定は s24ci65 / n19」は古い。直すのは models LM-12 の手順 2 (同じ段落を 1 回で直す。ここでは触らない)。
- データの移行: なし
- テスト: M1 の `test_env_registry_and_compose_are_generated`
- 確認: `docker compose config | grep -c SOURCES_CONFIG_DB` が 2。deploy 後に `docker exec kuebiko printenv SOURCES_CONFIG_DB` が空か値を返す (終了コード 0)。
- 戻し方: compose を revert して再作成する。
- 完了の条件: registry の `passthrough` と compose が一致する。
- 利用者の判断: 使わない切り替えを残すか焼き込むか。推奨は全部渡す。焼き込む場合は registry と分岐を消すので、block の行が減る。
- コミット: `fix(compose): pass the documented rollback flags into the containers`

## FL-04 走査器が 4 種類の読み方を見落とす
- 重大度・規模: MEDIUM・M　依存: M1
- 現状: AST の全走査は 170 名、`flag_scan.py` は 143 名（12-27 再計算）。名簿に無いのは M1 の「追加する登録」の 27 名と型 1 つ。
- 原因: 形の一致で拾う走査器は、知らない読み方を黙って通す (`c126a4ad`)。
- 変更: M1 の env.py、置き換え、禁止テスト。`flag_scan.py` を削除する。
- データの移行: なし
- テスト: `test_no_raw_environ_under_src`、`test_every_env_constant_is_registered`
- 確認: `grep -rnE "os\.(environ|getenv)" src --include=*.py` が `src/tools/env.py` だけ。
- 戻し方: revert
- 完了の条件: 上の grep と 2 テスト。
- 利用者の判断: なし
- コミット: M1 の 1-5

## FL-05 日次の drift 警告の大半が誤り
- 重大度・規模: MEDIUM・S　依存: なし。M1 より先に単独で入れる
- 現状: 12-27 の計算で値のずれ 13 件。9 件は registry の誤り、2 件は記録漏れ、2 件が本物 (`EVENTNEWS_STALE_REGEN`、`SUBJECT_HARM_GATE`)。行は名前順の 5 件で切れる。
- 原因: `prod_expected: null` は「未設定」の意味だが、compose は変数を必ず作る。
- 変更:
  1. `config/runtime_flags.yaml` の次の項の `prod_expected` を書き換える。

     | 旗 | prod_expected |
     |---|---|
     | ACH_COUNT_INVARIANT | `'0'` |
     | ARTICLE_SCOPE_GATE | `shadow` |
     | AXES_LOW_JP_BREACH | `shadow` |
     | CLAIM_DIRECTION_PROBE | `shadow` |
     | CONTENT_EXTRACTOR_USER_AGENT | `''` |
     | CONTENT_EXTRACTOR_FIREFOX_UA | `''` |
     | CONTENT_EXTRACTOR_SAFARI_UA | `''` |
     | PAIR_MODEL_CHECK | `warn` |
     | SUMMARY_IDENTIFIER_CHECK | `'0'` |
     | EVENTNEWS_MERGE_FREQUENT_RECENT_GAP_HOURS | `'72'` |
     | EVENTNEWS_MERGE_FREQUENT_RECENT_MIN_P | `'0.85'` |
     | SUBJECT_HARM_GATE | `shadow` (state `shadow`、decide_by はこの変更の日 + 14 日) |

  2. 名簿に無い 4 つ (MODEL_REGISTRY_ENFORCE、MODEL_RESIDENT_ENFORCE、LATE_BODY_PROMOTE、REPROCESS_BODY_GATE) を足す。`prod_expected: '1'`、`compose_default` は今の compose の値 ('0','0','1','1')。走査器が `*_FLAG` 定数と `_flag()` を拾えず `test_no_stale_registry_entries` が落ちるので、M1 の 1 より前なら `flag_scan.py` の `_ENV_CONST_SUFFIX` を `("_ENV", "_FLAG")` にし、`_flag("X")` の literal も拾う枝を足す。拾いすぎた名前は excluded に理由つきで足す。
  3. `ops/flag_drift.py`: M1 の「flag_drift.py の変更」のうち、期待値の扱いと全件表示を先に入れる。M1 の前は実効値の代わりに `compose_default` を使う。
- M3 の JB-15 (束 1-5) は、本項の後の `find_value_drift` と `find_overdue` を使う。`build_flag_findings()` と矛盾の検査は M1 で入る (jobs JB-15)。
- データの移行: なし
- テスト: `tests/unit/test_flag_drift.py::test_line_lists_every_value_drift`、`tests/unit/test_runtime_flags_registry.py::test_prod_expected_set_when_compose_default_set`
- 確認: M1 の前は、container の env を渡して `find_value_drift` を呼び、結果が `EVENTNEWS_STALE_REGEN` の 1 件だけになる。
- 戻し方: revert
- 完了の条件: 翌朝の ops の行のずれが本物だけになる。
- 利用者の判断: なし
- コミット: `fix(flags): record real production values and list every drift`

## FL-06 `EVENTNEWS_STALE_REGEN=1` に判定の記録がない
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: prod 1、registry shadow、期日 12-05。shadow の記録は 12-25 08:20Z で止まった。
- 原因: `.env` だけで変えられ、registry の更新を求める仕組みがなかった。
- 変更 (推奨: 1 を続ける前に確かめる):
  0. 作り直した事象を後から選ぶ記録が無い (`eventnews_stale_regen` は stdout にしか出ず、`run_logs` は 0 行。`event_item_versions` は理由を持たない)。先に `ops/shadow_event_sink.py` の allowlist に `eventnews_stale_regen` を足して deploy する (payload は item_ids と件数だけ)。FL-10 の `test_allowlist_names_are_emitted` はこの名前も通る。
  1. 3 日後に `shadow_events` の `eventnews_stale_regen` の `item_ids` から 20 件を選び、`event_item_versions` の今の版を取る。
     ```sql
     SET statement_timeout='20s';
     WITH s AS (SELECT ts, jsonb_array_elements_text(payload_json::jsonb->'item_ids') item_id
                FROM shadow_events WHERE event='eventnews_stale_regen' ORDER BY ts DESC LIMIT 200)
     SELECT s.item_id, v.version, v.generated_at, v.headline, v.body_json
     FROM s JOIN event_item_versions v ON v.item_id=s.item_id
     WHERE v.generated_at::timestamptz <= s.ts::timestamptz
     ORDER BY s.item_id, v.version DESC LIMIT 400;
     ```
     事象ごとに新しい 2 版を使う。`generated_at` と `ts` はどちらも text なので cast する。
  2. 同じ事象の直前の版と対にし、どちらが新しい版かを伏せて 2 回裁定する (20 組、裁定の上限 40 回。読む順は冒頭の決まり)。問いは「最新の事実を含むか」「誤りが増えたか」。
  3. 線: 新版が「誤りが増えた」と 2 回とも言われた組が 20 中 2 以下で、「最新の事実を含む」が過半。
  4. 合格なら registry を state final、`code_default: '1'`、`prod_expected: '1'`、`decision` に日付と結果を書き、`eventnews/stale_regen.py:52` の既定を "1" にする。`docs/changelog_flags.md` に 1 行足す。不合格なら `.env` を `shadow` にして kuebiko を再作成し、期日を 2 週間延ばす。
- データの移行: なし
- テスト: M1 の `test_code_default_equals_prod_expected`。`tests/unit/test_eventnews_stale_regen.py` の既定に依存するテストは env を明示する。
- 確認: 日次の旗の行に STALE_REGEN が出ない。M1 の後は `check_flags.py` にも出ない。
- 戻し方: `.env` を `shadow` に戻す。作った版は `current_version` を前の版に戻せる (版は残る)。
- 完了の条件: registry と本番が一致し、判定が記録されている。
- 利用者の判断: 1 を続けるか。推奨は確かめてから続ける。確かめない場合は手順 1-3 を省き、`decision` に「比較せず利用者が決定」と書く。
- コミット: `chore(ops): persist stale regeneration picks` → `chore(flags): record the stale-regeneration decision`

## FL-07 `EVENTNEWS_ENTITY_GATE` は subject schema の下で効かない
- 重大度・規模: LOW・S　依存: なし (束 1-6)。`overridden_by` を読む検査とテストは M1 (束 2-1) で入る
- 現状: `eventnews/anchored_generator.py` ~264-330 は split と schema の経路で関門を "on" に固定する。prod は両方 1。これは v8/v9 の設計である。shadow の記録は allowlist に無く 0 件。
- 原因: `803b4351` で経路が変わり、registry を直さなかった。
- 変更:
  1. registry: `overridden_by: ["EVENTNEWS_SUBJECT_SCHEMA=1"]`、`state: final`、`prod_expected: shadow`、`code_default: shadow`、`decide_by: null`、`decision: "subject schema の経路では常に on。v7 の経路を消すときに旗も消す"`。
  2. `tools/n20_flags.py:50` の既定を "shadow" にする (本番の env と同じ)。
  3. `EVENTNEWS_SUBJECT_SCHEMA=0` に戻す場合は v7 の経路が shadow になる。今と同じ。
- データの移行: なし
- テスト: M1 の束で `tests/unit/test_flag_drift.py::test_overridden_pending_flag_is_reported` (仮の登録簿を使う。本旗は final になるので実データでは確かめない)。
- 確認: 日次の旗の行の期日超過に出ない。M1 の後は `check_flags.py` に超過の FAIL が出ない。
- 戻し方: revert
- 完了の条件: 判定待ちの一覧から消える。
- 利用者の判断: なし
- コミット: `chore(flags): mark the entity gate as overridden by the subject schema`

## FL-08 期日超過の shadow と judging
- 重大度・規模: MEDIUM・L　依存: FL-01、FL-05、FL-06
- 現状: 13 本が超過。下の手順で 1 本ずつ閉じる。`.env` の値の変更と Opus の利用は利用者の承認が要る。
- 原因: 期日は切れた警告の 1 行でしか扱われず、判定に使う記録と手順が名簿になかった。
- 変更: M1 の `evidence_source` / `judge_cmd` と deploy の検査で構造化する。個々の手順は次のとおり。

### 8-1 ARTICLE_SCOPE_GATE と CLAIM_DIRECTION_PROBE → 削除
根拠: 適用 (1) は未実装。`docs/replay_prereg/semantic_gates_v2.md` §4.3 で article_scope の消費先は進めないと決まっている。
1. `src/semantic_gates/article_scope.py`、`claim_direction.py` を削除する。
2. `semantic_gates/registry.py`: import 2 行を消し `GATES = (SUBJECT_HARM,)`。
3. `ui/services/semantic_gates_job.py`: l.96-188 の 2 関門の候補集めを削除する。job と `semantic-gates-hourly` の登録は残す。content CT-04 (`claim_support`、束 4-2) がこの job を使うためである。CT-04 までの間は候補が無いので何もしない。候補が 0 件でも失敗しないことをテストで固定する。CT-04 を取りやめた場合だけ、job と `ui/app.py:293, 321` の登録と job_registry の `semantic-gates-hourly` を消す (subject_harm は配信の経路で問うので job は要らない)。
4. `tools/model_tiers.py:193, 195, 292, 293` の Step 2 つ、`tools/task_prefix.py:100` の印、`ui/services/fill_rate_audit.py:470-473` の metric を削除する。
5. `src/eventnews/article_scope.py` と `article_scope` という名の表・列は別物なので触らない。
6. テスト: `tests/unit/test_semantic_gates.py` の 2 関門のテストを削除し、subject_harm のテストは残す。`scripts/semantic_gates_v1/` は削除する。
7. 確認: `grep -rn "ARTICLE_SCOPE_GATE\|CLAIM_DIRECTION\|ARTICLE_SCOPE_JUDGE" src tests` が 0 件。`uv run pytest tests/unit` と `uv run mypy src tests` が通る。
8. 表 `semantic_gate_decisions` の行は M10 の保存期限に任せる。
- 選択肢: 消さずに 1 回裁定する場合は、114 行の claim_direction を Opus で裁定し、回収が語表以上かつ適合 0.85 以上なら実装を別に設計する。

### 8-2 LEDGER_SEED_CLUSTER_FILTER → 削除
根拠: 事前登録の線 2 が不合格 (35.2% > 23.8%)。後継の E2 が適用済み。
決定 (統合時): 削除する。事前登録の線に届かなかったものは有効にしない。content CT-07 (b) の有効化の案は取り下げた (04_decisions.md §2)。
1. `assessment/seed_cluster_filter.py`、`assessment/ledger_flags.py` (この旗だけを持つ)、`tests/unit/test_seed_cluster_filter.py`、`scripts/replay_seed_cluster_filter.py` を削除する。
2. `assessment/stateful.py`: import (l.56, 63) と l.1649-1688 の 2 回の適用を削除する。`hist_ids = list(hist_ids)` にし、`expanded` はそのまま使う。
3. `ops/shadow_event_sink.py:61` の名前を削除する。
4. registry と compose の行を削除し、changelog に 1 行足す。
5. テスト: `test_stateful_ledger.py` が通る。確認: `grep -rn seed_cluster src tests` が 0 件。

### 8-3 GEO_RESCUE_DEFER → 削除
根拠: 適用は未実装で、前提の利用者判断と本文保持の設計がない。
1. `pipeline/loop_priority.py`、`tests/unit/test_loop_priority.py` を削除する。
2. `pipeline/filters.py:29` の import と l.335-341 を削除する。救済の秒数を測る変数が他で使われていなければ消す。
3. sink の `geo_rescue_defer_shadow`、registry、compose を削除する。
4. 確認: `grep -rn "defer_mode\|geo_rescue_defer" src tests` が 0 件。
- 選択肢: 残す場合は state off にし、`.env` の値を消す。

### 8-4 TRANSLATE_IDENTIFIER_SLOTS と TRANSLATE_QUANTITY_SLOTS → 削除
根拠: `data/eval/translate_prod_1212/result_slots_ident.json` で重い誤りは枠あり 31、枠なし 24 (対 199、p=0.14)。改善がない。数量の腕は 30 件を生成しただけで裁定していない。
1. `cti/translate_slots.py` から枠の適用と旗 (l.69-85) を削除する。`find_identifier_spans` など `cti/body_translator.py:46` と化けの関門が使う関数は残す。先に `grep -n "translate_slots\." src/cti/body_translator.py` で使う名前を確かめる。
2. `cti/body_translator.py` の枠の分岐を削除する。
3. `cti/translate_slot_verify.py` は src から import されない。削除する (`scripts` と `data/eval` の参照は評価の凍結物なので直さない)。
4. registry、compose、`.env.example` の行を削除する。
5. テスト: 枠のテストを削除し、化けの関門のテストは残す。確認: `grep -rn "IDENTIFIER_SLOTS\|QUANTITY_SLOTS" src tests` が 0 件。
- 選択肢: 数量だけ残す場合は state off にし、裁定の期日を決めて `ident_qty` の 30 件を `judge_slots.py run ident_qty` にかける。

### 8-5 AXES_LOW_JP_BREACH → state off
根拠: §E の結果 (2026-11-28) で線 1、2 は合格、線 3 は 7/10 で不合格。誤りの型 2 つ (委託先全体の件数、小規模の不備への provider_org_count) を直すまで 1 にできない。
1. `.env` から旗を消す。`code_default: '0'`、`prod_expected: '0'`、`state: off`、`decide_by: null`、`decision` に上の結果と再測定の条件を書く。
2. コードは残す。
3. 確認: 翌日の `run_logs` に `axes_low_jp_breach_shadow` が出ない。
- 選択肢: 続ける場合は sink の allowlist に名前を足し、2 つの型を直した後に §E を測り直す期日を書く。

### 8-6 EVENTNEWS_MERGE_CLOSURE_RECHECK → 期日の更新
根拠: `2038aee7` の裁定は hub の関門を含む 52 組で、closure だけの判定は出ていない。
1. 次の SQL で 12-25 以降の件数を出す。
   ```sql
   SET statement_timeout='20s';
   SELECT count(*) FROM shadow_events WHERE event='eventnews_merge_closure_recheck' AND ts>='2026-12-25';
   ```
2. 記録のうち closure の組 (hub でないもの) を重複を除いて 30 組まで取り、「本当に別か」を 2 回裁定する。線は元のまま 80% 以上で 1、未満で 0 にして closure の分岐 (`eventnews_merge_flags.py:46-60`、`eventnews_merge_job.py:447-480`、`one_path_live.py:205-245` の closure 引数) を削除する。
3. それまで `decide_by: 2027-01-15`。裁定の上限は 60 回 (30 組 × 2)。

### 8-7 HOSTILE_PROMPT_FRAMING → 線を決めて測る
測るまで `decide_by: 2027-01-31` にする。使い捨て container を使う前に `scripts/gpu_eval_lock.sh` の `LOCK` の仮の置き場を直す。
1. 新規 `scripts/judge_hostile_framing.py freeze|generate|label|score`。freeze は `shadow_events` の `hostile_prompt_framing` を使う。payload は `mode` と `url` だけで記事 id は無いので、`url` で `articles` を引き (同じ url は id が最大の行)、新しい順に重複を除いて 30 件取る (12-13 以降の 382 url はすべて引ける)。
2. 同じ記事を枠あり・なしで要約する (使い捨て container、`scripts/gpu_eval_lock.sh`、本番の DB に書かない)。
3. 盲検 2 回で「発信元の主張を事実として書いているか」「要点の欠落」を判定する。
4. 線: 主張を事実として書く件数が枠ありで半分以下、かつ欠落の件数が増えない。合格は 1、不合格は 0 にして旗と枠を削除する。
- 利用者の判断: 線の形。推奨は上のとおり。測らずに 1 にする場合は、`decision` にその旨を書き `code_default` を "1" にする。

### 8-8 JP_VICTIM_IMPORTANCE_FLOOR → 2 回目の裁定
12-01〜12-10 の記録は 36 記事だが、`articles` に行があるのは 18 記事だけである (12-27 確認)。標本は 18、Opus は 36 回。
測るまで `decide_by: 2027-01-31` にする。18 件では線の余裕が小さい (18/18 で Wilson 下限 0.82、15/18 で 0.83 となり不合格)。期間を区切らず全記録を使うと、99 記事のうち行のある 63 記事になる。推奨は 63 件 (Opus 126 回)。事前登録に「期間を広げた」と書く。
1. `data/eval/jp_victim_floor_v2/run.py` を作る。`data/eval/jp_victim_floor_1128/run.py` を写し、freeze の SQL を次にする。
   ```sql
   SELECT a.article_id, coalesce(a.original_title,a.title), coalesce(a.feed_title,''), left(coalesce(a.body,a.summary,''),6000)
   FROM (SELECT DISTINCT payload_json::jsonb->>'article_id' aid FROM shadow_events
         WHERE event='jp_victim_importance_floor') s
   JOIN LATERAL (SELECT * FROM articles WHERE article_id=s.aid ORDER BY id DESC LIMIT 1) a ON true
   ORDER BY a.article_id LIMIT 80
   ```
2. score を事前登録の 2 回目の線にする: 2 回の importance が一致した全件で medium 以上 ≥ 0.85 かつ Wilson 下限 ≥ 0.70、かつ境界の印が無い件でも ≥ 0.80。
3. 合格: `cti/jp_victim_floor.py:39` の既定を "1"、`.env` を 1、registry を final。不合格: 旗と `cti/jp_victim_floor.py`、呼び出し、テスト、sink の名前を削除する。

### 8-9 SPOTLIGHT_TAIL_V2 → 1
根拠: 12-26 の n21b 以降の記録は 15 件で、うち 12 件が再サンプル 2 回。項目の増加は平均 0.8。再サンプルは生成を 2 回増やし、埋め草を促すというのが導入の理由である。
1. `.env` を 1 にする。`spotlight/tail_gate.py:59` の既定を "1"、registry を final。
2. 14 日後に `pir_spotlight` の caveats と unknowns が空の行を数える。空が半分を超えたら戻す。
- 選択肢: 残す場合は `decide_by: 2027-01-15`。

### 8-10 LEDGER_SEED_PROBE
FL-01 で置き換える。

### 8-11 EVENTNEWS_STALE_REGEN
FL-06。

### 超過でないが直すもの
- SUBJECT_HARM_GATE: FL-05 で shadow にする。期日に記録が 30 件未満なら 30 日延ばし、30 件以上なら `docs/design/per_org_record.md` §7 の線で判定する。
- EVENT_DATE_SOURCE_RULE_ONLY、RECAP_EVENT_DATE_NULL、IOC_CONTEXT_DEFANG: 48 時間の監視が済んだので final にする (M1 の既定値の表)。

- データの移行: なし。
- テスト: 各手順のとおり。全体は `test_pending_flags_declare_evidence_and_judge`。
- 確認: `find_overdue` (日次の旗の行) の超過が 0 件。M1 の後は `uv run python scripts/check_flags.py --strict` の overdue が 0 件。
- 戻し方: 削除はコミットの revert。値は `.env`。
- 完了の条件: 超過 0 件。
- 利用者の判断: 8-1、8-3、8-4 の削除、8-5 の off、8-7 の線、8-9 の 1。推奨はすべて上の見出しのとおり。
- コミット: 1 節 = 1 コミット (`chore(flags): retire <旗>` / `chore(flags): record the <旗> decision`)

### 判定 script の仕様 (8-7、8-8、FL-01)

3 本とも `<script> freeze|label|score` の 1 引数で、他の引数はない。作りは `data/eval/jp_victim_floor_1128/run.py` に合わせる: DB は `docker exec postgres psql -U kuebiko -d kuebiko -Atc "SET statement_timeout='20s'; COPY (…) TO STDOUT WITH (FORMAT csv)"` で読むだけ。裁定は `scripts/s26_imp/opus.py` の `OpusBudget` と `make_opus_judge(schema, instruction, effort="high", budget=…)` を同時 5 で呼び、`OpusStopError` は `append_ledger` に書いて上げる。`label` は利用者の承認の後に実行する。`freeze` は件数と `items.jsonl` の sha256 を印字し、既存の `items.jsonl` があれば上書きせず終了する。

| 項目 | `scripts/judge_seed_e2.py` | `scripts/judge_hostile_framing.py` | `data/eval/jp_victim_floor_v2/run.py` |
|---|---|---|---|
| 出力先 | `data/eval/seed_e2_s27/` | `data/eval/hostile_framing/` | `data/eval/jp_victim_floor_v2/` |
| freeze の問い合わせ | FL-01 の SQL | `shadow_events` の url から記事 30 件 (8-7) | 8-8 の SQL |
| `items.jsonl` の欄 | claim_id, claim, aid, decision, prob, title, summary | article_id, url, title, feed_title, body (先頭 6,000 字) | id, title, feed, body (先頭 6,000 字) |
| 裁定の入力 | claim, title, summary | 原文 (title, body) と要約 1 つ。腕の名は渡さない | title, feed, body |
| 出力の型 | `relation: same_event / downstream_victim / other`, `reason: str` | `states_claim_as_fact: bool`, `missing_points: bool`, `reason: str` | `importance, category, reason, boundary` (現行と同じ) |
| 回数 | 2 | 1 記事 × 2 腕 × 2 回 (30 件で 120) | 2 |
| Opus の上限 (`OpusBudget`) | 300 | 150 | 140 |
| `labels.json` | `{claim_id|aid: [判定1, 判定2]}` | `{article_id|arm: [判定1, 判定2]}` | 現行と同じ |
| `score` の印字 (JSON 1 行) | n, split (割れた件数), kept_other, kept_n, kept_other_wilson_upper, removed_same, same_total, removed_same_share, downstream_victim, pass | n, fact_on, fact_off, missing_on, missing_off, pass | n, decided, p, wilson_low, p_excl_boundary, pass |
| pass の式 | `kept_other_wilson_upper <= 0.25 and removed_same_share <= 0.05`。`kept_n < 50` なら pass を出さず `insufficient` | `fact_on <= fact_off / 2 and missing_on <= missing_off`。`fact_off == 0` なら `no_signal` | 2 回の importance が一致した全件で `p >= 0.85 and wilson_low >= 0.70`、かつ境界の印が 2 回とも無い件で `p_excl_boundary >= 0.80` (p は low 以外の割合) |

- 比率の Wilson は `run.py:53-55` の `wl` (z=1.96) を下限に使う。上限は `1 - wl(n - x, n)`。
- `judge_hostile_framing.py` だけは `label` の前に `generate` を持つ (引数は `freeze|generate|label|score`)。`generate` は使い捨て container を `scripts/gpu_eval_lock.sh` の下で 1 回起動し、各記事について `HOSTILE_PROMPT_FRAMING` を `0` と `1` にして `pipeline/briefing.py` の要約の組み立て (`_frame_untrusted_body` → `template.render`、l.246-247) と `summary_schema_for(model)` の 1 回生成を行う。template は `prompts/rubric_store.py` の `build_summarizer_template()`。結果を `outputs.jsonl` (`article_id, arm, title_ja, summary`) に書く。DB には書かない。

### 判定の材料が保存されているか (12-27、直近 30 日。影の記録の保存は 11-27 に始まった)

| 旗 | 材料 | 件数 | 判定できるか |
|---|---|---|---|
| ARTICLE_SCOPE_GATE | `semantic_gate_shadow` (article_scope) | 10,298 | できる (削除を推奨) |
| CLAIM_DIRECTION_PROBE | `semantic_gate_shadow` (claim_direction) | 229 | できる (削除を推奨) |
| SUBJECT_HARM_GATE | `subject_harm_gate_shadow` | 6 (12-25 から) | まだ足りない |
| AXES_LOW_JP_BREACH | `run_logs` の行だけ | 153 行 | 件数は足りる。保持期限で消える |
| LEDGER_SEED_CLUSTER_FILTER | `ledger_seed_cluster_filter_shadow` | 365 | できる (削除を推奨) |
| LEDGER_SEED_PROBE / E2 | `ledger_seed_probe_shadow` | 450。s27 は claim のある残し 47、外し 72 | 残しが 50 に届くまで待つ |
| SPOTLIGHT_TAIL_V2 | `spotlight_tail_v2_shadow` | 456 | できる |
| EVENTNEWS_SPLIT_DISCREPANCY | `llm_usage` の discrepancy_check と版 | 呼び出し 24、v9-slim の版 27 (12-26 から) | 期日 01-16 まで蓄積 |
| EVENTNEWS_ENTITY_GATE | なし (`run_logs` にも記録が無い（12-27 再計算）) | 0 | できない (旗が効かない、FL-07) |
| EVENTNEWS_MERGE_CLOSURE_RECHECK | `eventnews_merge_closure_recheck` | 78 | 8-6 の 30 組に足りる |
| EVENTNEWS_ORG_IDENTITY | `org_identity_pairs` | 25,215 行 | できる |
| EVENTNEWS_STALE_REGEN | `eventnews_stale_regen_shadow` (12-25 まで) | 543 | 新旧の版の比較の記録は無い。11-28 に 38 件を手で作り直した記録だけがある |
| HOSTILE_PROMPT_FRAMING | `hostile_prompt_framing` (mode と url) | 912 (12-13 以降の url 382) | できる |
| EVENT_DATE_SOURCE_RULE_ONLY | `run_logs` の行だけ。全部 shadow 時代 | 71 (最後は 12-23)、切替後 0 | 切替後の発火は確認できない |
| RECAP_EVENT_DATE_NULL | `run_logs` の行だけ | 52 (切替後の適用 13) | 適用は確認できる。品質の比較は無い |
| IOC_CONTEXT_DEFANG | なし (どの記録も defang の一致を残さない) | — | できない |
| GEO_RESCUE_DEFER | `geo_rescue_defer_shadow` | 1,040 | できる (削除を推奨) |
| HOST_WAIT | `host_wait` (12-26 に保存対象へ) | 0 | まだ 1 日。期日 01-05 |
| JOB_RECOVERY_TIMEOUT_RETRY | `job_recovery_timeout_retry_shadow` | 0 | 0 件のままなら判定できない |
| PIPELINE_TIMEOUT_SLEEP_AWARE | `pipeline_timeout_with_clock_jump` | 0 (`pipeline_clock_jump` は 12) | 同上 |
| PIR_FOCUS_CLAIM_GATE | `daily_focus_claim_gate_shadow` | 337 | できる |
| JP_VICTIM_IMPORTANCE_FLOOR | `jp_victim_importance_floor` | 99 (行のある記事 63) | できる |
| TRANSLATE_IDENTIFIER_SLOTS | 評価の file | 裁定済み | できる (削除を推奨) |
| TRANSLATE_QUANTITY_SLOTS | 生成した 30 件 | 未裁定 | 裁定しないと判定できない |
| TRANSLATE_RETAIN_LINES_V2 | `translate_retain_lines_v2` | 345 | できる |

- 「できない」の 2 つは次のようにする。IOC_CONTEXT_DEFANG は final にする (判定の材料を作るには `_find_context` に一致の形を残す log が要る。作らない)。JOB_RECOVERY と SLEEP_AWARE は期日 01-15 に 0 件なら旗と分岐を削除する。**1 件以上なら消さず、有効にもしない** (shadow のまま)。全件を読み、スリープからの復帰による誤った timeout か、本当の暴走かを分け、件数と読みを利用者に報告する。1 にするか、消すか、新しい期日を置くかは利用者が決める。
- **HOST_WAIT の読み方** (期日 01-05。束の行は無く、日付で行う)。記録は 12-26 に始まった。01-05 に次を数える。
  ```sql
  SET statement_timeout='20s';
  SELECT payload_json::jsonb->>'decision' AS decision, payload_json::jsonb->>'outcome' AS outcome, count(*), count(DISTINCT payload_json::jsonb->>'host') AS hosts
  FROM shadow_events WHERE event='host_wait' GROUP BY 1, 2 ORDER BY 3 DESC;
  ```
  見る数は `decision=skip` のうち `outcome=success` の割合 (待っていたら取り逃した記事)。有効・削除・期日の延長は**利用者が決める**。数と、取り逃したサイトの一覧を示して聞く。それまでは shadow のままにする。`decision=skip` が 30 件に届かなければ、件数を示して新しい期日を聞く。
- `run_logs` だけに残る旗 (AXES、SOURCE_RULE、RECAP) は、続けるなら allowlist に入れる (FL-10)。

## FL-09 本番の値が `.env` にだけある
- 重大度・規模: MEDIUM・S (M1 の 6 に含む)　依存: FL-08 の後
- 現状: compose の既定と本番が違うのは 28 個 (12-27)。新しい host では状況台帳と根拠づけの synthesis が off になる。
- 原因: 切り替えは `.env` で行い、既定に戻す作業が定義されていなかった。
- 変更: M1 の「既定値を揃える」の表。移した後、利用者が `.env` から同じ値の行を消す。消す行は次で出す (値は出さず名前だけ): `check_flags.py --json` の結果で、`.env` の値が `code_default` と同じ旗。実装では `--list-redundant` を足し、`.env` の行の名前と値を読み、registry の旗の行だけを比べて名前を出す。
- データの移行: なし
- テスト: `test_code_default_equals_prod_expected`
- 確認: `.env` の旗の行を消した状態を `docker compose config` で作っても、`check_flags.py --strict` の drift が 0 件。
- 戻し方: `.env` の値が優先されるので、戻し方は今と変わらない。
- 完了の条件: `.env` が無くても旗は本番の値になる (秘密と host 固有の値を除く)。
- 利用者の判断: `.env` の行の削除は利用者が行う。残しても動作は同じである。
- コミット: M1 の 6

## FL-10 shadow の記録が残らない
- 重大度・規模: MEDIUM・S　依存: M1、FL-08
- 現状: allowlist に無いまま emit する名前は axes_low_jp_breach_shadow、ci_posture_signal_v2_shadow、eventnews_entity_gate_shadow、geo_rescue_learned_shadow、geo_rescue_shadow_judged、late_body_promote_shadow、synthesis_grounded_shadow、triage_shadow_*、vuln_subject_scope_v2_shadow。emit されない名前は geo_rescue_reuse_shadow、synthesis_length_gate_shadow。
- 原因: allowlist が registry とも log の呼び出しとも結ばれていない。
- 変更:
  1. `ops/shadow_event_sink.py`: 上の 2 つの stale な名前を削除する。
  2. 同じ module に `NOT_PERSISTED: Final[Mapping[str, str]]` (名前 → 理由) を足し、上の emit する名前を理由つきで載せる。理由は「旗が本番で shadow でない」(ci_posture、late_body、synthesis_grounded、vuln_subject_scope)、「旗が効かない (FL-07)」(entity_gate)、「off にした (FL-08 8-5)」(axes)、「DA-02 (束 2-2) で撤去する」(geo_rescue_learned、shadow_judged)、「記録を止めた」(triage_shadow)。
  3. 8-5 で AXES を続ける場合は、axes を allowlist に移す。
- データの移行: なし
- テスト: `tests/unit/test_shadow_event_sink.py::test_every_shadow_event_is_persisted_or_explicitly_not` (src の `_log.info("..._shadow…"` の literal と `SHADOW_EVENT = "…"` の定数を AST で集める)、`::test_allowlist_names_are_emitted`。M1 の `test_pending_flags_declare_evidence_and_judge` が `shadow_event:` の名前を allowlist に縛る。
- 確認: 2 テスト。
- 戻し方: revert
- 完了の条件: pending の旗の記録先がすべて残る場所である。
- 利用者の判断: なし
- コミット: `test(ops): tie the shadow allowlist to emitters`

## FL-11 撤去した shadow の残り (旗の側)
- 重大度・規模: LOW・S　依存: 表と metric は DA-04/05
- 現状: `ui/services/severity_c_shadow_job.py` は import されない。`synthesis/grounded/render.py:245 cot_notes_enabled()` と l.391 `sir_reference_mode()` は常に True。src の未参照 module は assessment/single_org_open、cti/state_lexicon、cti/translate_slot_verify、eventnews/anchored_completion。
- 原因: 焼き込みが関門だけを消した。
- 変更:
  1. 本項で registry の `SEVERITY_C_SHADOW_BUDGET_S` と、この旗を読む `ui/services/severity_c_shadow_job.py` (src から import されない) を同じコミットで消す。`tests/unit/test_severity_c.py` の job のテストも消す。片方だけを消すと登録簿のテストが落ちる。API (`ui/api/pages.py`)、`cti/severity_c_summary.py`、repo、表、maintenance の保持は data DA-05 の手順 3 (束 2-2) が消す。その前に frontend の呼び出しが無いことを `grep -rn "severity-c\|severity_c" frontend/src` で確かめる。
  2. `render.py`: `cot_notes_enabled` を消し、呼び出し側は True の枝だけにする (models LM-06 が先に入っていれば消えているので何もしない)。`sir_reference_mode` は呼び出しが無いので削除する。
  3. 消すのは次のとおり (import の有無は 12-27 に src、scripts、tests、`data/mlx`、`data/eval` を全走査した)。

     | file | 一緒に消すもの | git 外の利用 | 扱い |
     |---|---|---|---|
     | `assessment/single_org_open.py` | `tests/unit/test_single_org_open.py` | なし | 消す |
     | `cti/state_lexicon.py` | なし | なし | 消す |
     | `cti/translate_slot_verify.py` | `tests/unit/test_translate_slots.py` の `verify_restored` のテスト | `data/eval/translate_prod_1212/judge_slots.py:108` | 8-4 で消す。評価は凍結物 |
     | `eventnews/anchored_completion.py` | `test_eventnews_fact_anchor.py` と `test_sft_gate_n20_schemas.py` の該当テスト | `data/mlx/n20_teacher/n20_seams.py` (教師の組み立て) | **消さない**。次の教師で使う |
     | `ui/services/severity_c_shadow_job.py` | `tests/unit/test_severity_c.py` の job のテスト | `data/mlx/sevc_v5_{build,report}.py`、`sevc_replay.py` が `_materials` を import | 消す前に `_materials` を script 側へ写すか、この 3 本を凍結と明記する |
     | `storage/repo_severity_c_shadow.py` | `storage/run_history.py:73,130` の mixin、`ui/services/maintenance.py:129-131,167` | `scripts/s26_ml_gold/db.py:99` が表を SELECT | 本項では消さない。DA-05 が消す |
     | `cti/severity_c_summary.py` | `ui/api/pages.py:785-802` | なし (frontend の呼び出し 0 件) | 本項では消さない。DA-05 が route と一緒に消す |

     `cti/severity_c.py` は `scripts/s_switch_retrain.py` と `scripts/train_severity_s3_model.py` が使うので残す。
  4. 表と fill-rate の metric (triage_shadow、geo_rescue_learned_shadow、pair_judge_v2_shadow) は DA-04/05 が持つ。`event_pair_shadow` と `kev_rederive_shadow` は data の台帳で残す (purpose: eval)。
- データの移行: なし
- テスト: M11 の orphan module のテスト。
- 確認: `grep -rn "severity_c_shadow_job\|cot_notes_enabled\|sir_reference_mode" src tests` が 0 件。
- 戻し方: revert
- 完了の条件: 上の grep。
- 利用者の判断: なし
- コミット: `refactor: delete retired shadow leftovers`

## FL-12 DB を失うと撤去済みの設定が入る
- 重大度・規模: MEDIUM・M　依存: なし (復元の練習は M5)
- 現状: 台帳の表のとおり。routing は DB 7 規則・seed 13 規則で重なり 0。feeds は DB だけの URL が 43。summarizer_rubric は 24 節のうち 8 節が違う。`storage/config_store.py:138 seed_config_if_absent` は key が無ければ黙って入れる。読み側も行が無ければ yaml に戻る。
- 確認 (12-27、scratch の sqlite): 空の DB で起動時の seed は全 key が成功し、routing は旧 `R*` 規則になる。yaml の 13 規則は `validate_routing_rules` を通る (エラー 0、channel はすべて現行にある)。`analysis_window` の key は読むコードが無い残り (2026-07-07 に機能を廃止) で、seed の対象にしない。`llm_endpoints` は接続先 0 件、`source_reliability_overrides` の 2 件は local の file と一致する。
- 原因: seed は 1 回だけ書き、DB の編集は戻らない。
- 変更:
  1. 新規 `scripts/export_config_seeds.py [--check] [--only KEY]`。
     - 対象: feeds、watchers、scrapers、routing_rules、pir、rubric 15 key。
     - 読み: `config_store.get_config(key)`。DB は読むだけ。
     - 書き: feeds/watchers/scrapers は `{<key>: list}`、routing_rules は `{version: 2, rules: list}`、pir と rubric は DB の dict をそのまま。`yaml.safe_dump(allow_unicode=True, sort_keys=False, width=120)`。先頭に「export_config_seeds.py が DB の版 N から生成 (日付)」の comment を置く。既存の comment は消える (routing の説明 41 行は `docs/` へ移してから上書きする)。
     - 出力先は今の seed の path。PIR は利用者の判断に従う。
     - `--check` は書かずに、key ごとの違う件数を出し、差があれば exit 1。
     - 書く前に各 loader の検証を通す: `validate_routing_rules`、PIR の model、`load_seed_rubric`。失敗した key は書かない。
  2. DB 消失の番人。新規 `src/storage/seed_guard.py`。
     ```python
     MARKER = "data/config_initialized.json"   # bind mount。PG の volume を失っても残る
     def config_was_lost(project_root: Path, *, db_path: Path | None = None) -> bool:
         """marker があり、app_config_versions が 0 行なら True。"""
     def write_marker(project_root: Path) -> None:
         """config があるとき marker を atomic に書く (中身は作成日だけ)。"""
     ```
     `ui/app.py` の seed の節 (l.508-560) の前で呼ぶ。True のときは seed を全部飛ばし、scheduler を start しない (l.641)。`config_lost_scheduler_stopped` を error で出し、ops に 1 回通知する。UI は動かす (復元の確認のため)。False のときは今のとおり seed し、後で `write_marker`。
     `CONFIG_SEED_ALLOW_EMPTY=1` (registry に final、既定 0) で番人を飛ばす。新しく作り直す場合に使う。
     CLI の pipeline 実行 (`src/main.py`) も最初に同じ判定をし、True なら exit 2。
  3. `prompts/registry.py:66` の summarizer の seed は `config/prompts/summarizer_rubric.yaml` のまま、export で中身を現行にする。`summarizer_rubric_v8r4.yaml`、`v8r5`、`v8r8` と `SUMMARIZER_RUBRIC_V8R4` (rubric_store.py:53 の分岐、registry、compose) を削除する。先に `grep -rn "v8r4\|v8r5\|v8r8" src tests scripts` を出し、評価 script が読むものは `data/eval/` へ写してから消す。
  4. M3 の finding `config.seed_stale` (severity info、条件: seed と DB の版に差がある、detail: key と件数)。比較の関数は新規 `src/storage/seed_export.py` に置き、script の `--check` と monitor の両方が呼ぶ。monitor は新規 `src/ops/monitors/config_seeds.py` に書き、M3 の `MONITORS` に登録する。判定は M3 の実行のたびに行う (週次に限らない。None を返すと `jobs.monitor_failed` になるため)。
- データの移行: DB への書き込みなし。seed の上書きの前に git で差分を読む。
- テスト: `tests/unit/test_export_config_seeds.py::test_roundtrip_loads_back_equal` (sqlite の config を export し、loader で読んで一致)、`::test_invalid_value_is_not_written`。`tests/unit/test_seed_guard.py::test_lost_when_marker_and_no_rows`、`::test_fresh_install_without_marker_seeds`、`::test_allow_empty_overrides`。
- 確認: `uv run python scripts/export_config_seeds.py --check` が export の直後に exit 0。deploy 後に `data/config_initialized.json` がある。
- 戻し方: seed は git で戻す。番人は `CONFIG_SEED_ALLOW_EMPTY=1`。
- 完了の条件: DB が空の状態で起動しても古い規則で配信しないことがテストにある。
- 利用者の判断: どの設定を公開リポに export するか。推奨は feeds、scrapers、watchers、routing、rubric を公開し、PIR は内容を読んでから決める。PIR を公開しない場合は出力先を `config/local/pir.yaml` (git 管理外) にし、`pir/loader.py` は local があればそれを seed に使う。rubric と PIR に運用固有の語がないかは、コミットの前に `scripts/check_unpushed_private_terms.sh` で確かめる。
- コミット: `feat(config): export DB config back to seeds` → `feat(config): refuse to run on a lost config database` → `chore(config): refresh seeds and drop old summarizer rubrics`

## FL-13 コードの既定が出荷の挙動と違う
- 重大度・規模: LOW・M (M1 の 6 に含む)　依存: M1、FL-08
- 現状: テストと host の script は本番と違う経路を通る。
- 原因: 既定がコードと compose の 2 層にあった。
- 変更: M1 の「既定値を揃える」。compose の既定はなくなる。
- データの移行: なし
- テスト: `test_code_default_equals_prod_expected`、`test_code_default_matches_runtime`
- 確認: env を空にした `uv run pytest tests/unit` が通る (直すテストは M1 の「既定の変更で落ちるテスト」)。
- 戻し方: revert (compose の生成と一緒に)
- 完了の条件: `host_override` を持つ旗以外は一致する。
- 利用者の判断: なし
- コミット: M1 の 6

## FL-14 読まれるが何も変えない旗が 2 つある
- 重大度・規模: LOW・S　依存: M1 の 6 より前
- 現状: `EVENTNEWS_MERGE_EMBED_FILL_CAP` を読む `embed_fill_cap()` (`ui/services/eventnews_merge_flags.py:103`) と、`EVENTNEWS_ONE_PATH_SCOPE` を読む `one_path_live.scope()` (l.72) は、どこからも呼ばれない。要約埋込を補う `fill_summary_embeddings` (`eventnews_merge_job.py:375`) はテストからしか呼ばれず、毎時の結果の `summary_embeddings_filled` は常に 0 である。
- 原因: c68fface (12-19) が停止中の旗 `EVENTNEWS_MERGE_REAL_KIND` を削除したとき、その旗が ON の場合だけ動いていた埋込の補充の呼び出しを消し、関数と旗を残した。SCOPE は段 2 が未実装のままである。
- 関連する事実 (群化の担当への引き継ぎ): 直近 2 週の事象の構成記事で要約埋込があるのは 43〜47% である (12-13〜19 は 3,135 件中 1,353、12-20〜27 は 2,454 件中 1,161)。無い記事は pair の特徴 `cos_summary` が本文の値で代わる (`eventnews/pair_features.py:106-108`)。補充は旗が off の間は元から動いていないので、この削除で挙動は変わっていない。
- 変更: `embed_fill_cap`、`fill_summary_embeddings`、`_prepare_inputs` (常に `(None, 0)`)、結果の `summary_embeddings_filled`、`one_path_live.scope()` と定数、2 旗の registry と compose の行を削除する。`tests/unit/test_eventnews_merge_job_inputs.py` の `fill_summary_embeddings` のテスト 4 件を削除する。
- データの移行: なし
- テスト: 既存の merge と one_path のテストが通る。
- 確認: `grep -rn "EMBED_FILL_CAP\|ONE_PATH_SCOPE\|fill_summary_embeddings" src tests config docker-compose.yml` が 0 件。
- 戻し方: revert
- 完了の条件: 上の grep。
- 利用者の判断: 要約埋込の補充を戻すか。戻すのは旗の話ではなく群化の入力の変更なので、群化の測定の後に決める。推奨は削除を先に行う。
- コミット: `refactor(eventnews): remove flags that control nothing`

## FL-15 readonly で実行される翻訳が本番と違う旗で動く
- 重大度・規模: MEDIUM・S　依存: なし (M1 の 6 で恒久に直る)
- 現状: `POST /api/v1/articles/{id}/translate` と `/api/v1/assistant/chat` は full へ転送されず、readonly の中で実行される (`ui/read_only_policy.py:207-213`、`ui/api/article_ops.py:45-90`)。readonly の container の env で挙動の旗は `OLLAMA_KEEP_ALIVE` だけである。そのため `TRANSLATE_FIDELITY_GATE` はコードの既定の shadow になる (本番は ident)。識別子の化けた訳は検出を log に出すだけで `body_ja` に保存され (`cti/body_translator.py:594-628`、呼び出しは l.458 と l.545)、full の画面にも出る。`TRANSLATE_RETAIN_LINES_V2` も 0 になるが、本番は shadow なので出力は同じである。
- 規模: 遠隔の翻訳の回数は分からない。`access_audit` は許可した POST を記録せず、readonly の log は 12-27 16:22 の再作成より前が無い (以後 0 件)。
- 原因: compose が挙動の旗を full の service にだけ渡している。`_proxy_write` を通らない POST があることが数えられていない。
- 変更:
  1. 先に入れる: `docker-compose.yml` の readonly の `environment` に `TRANSLATE_FIDELITY_GATE` を full の行と同じ形で足す。
  2. M1 の 6 で既定が本番の値になり、生成した行は両 service に入る。1 の手書きの行は生成の区間へ移る。
  3. `scripts/check_flags.py` の drift は `kuebiko` と `readonly` の両方を比べる。
- データの移行: なし。過去の訳は直さない。
- テスト: `tests/unit/test_compose_flags.py::test_readonly_receives_behaviour_flags` (compose を読み、full の旗の行が `passthrough` に従って readonly にもある)。
- 確認: `docker exec readonly printenv TRANSLATE_FIDELITY_GATE` が `ident`。
- 戻し方: compose の行を消して再作成する。
- 完了の条件: 上の確認とテスト。
- 利用者の判断: なし
- コミット: `fix(compose): give readonly the flags its translate path reads`

## 作業の順

| 順 | 項目 | 理由 | 本番への操作 |
|---|---|---|---|
| 1 | FL-01 の修正 | 切れている停止の手段を戻す | deploy |
| 2 | FL-02 の文書 | 事故のときに読む手順を直す | なし |
| 3 | FL-03 の 2 行 | 文書の戻し方を効かせる | deploy (compose) |
| 3a | FL-15 の 1 | readonly の翻訳を本番と同じ関門にする | deploy (compose) |
| 4 | FL-05 | 以後の警告を信用できるようにする | deploy |
| 5 | FL-06 の比較、FL-08 の測定 | 削除を先に済ませると M1 の対象が減る | `.env`、Opus、GPU |
| 6 | FL-08 の削除と FL-11、FL-14、FL-07 | 移行する読み出しを減らす | deploy |
| 7 | M1 の 1-5 (FL-04) | 読み口の一本化 | deploy (挙動は同じ) |
| 8 | M1 の 6-7 (FL-09、FL-13、FL-03) | 既定を揃えてから compose を生成する | deploy (compose)。値は変わらないことを `check_flags.py` の pending 0 件で確かめる |
| 9 | M1 の 8 と M4 の組み込み | 超過を deploy で止める | host (deploy script) |
| 10 | FL-10 | 名簿ができてから縛る | deploy |
| 11 | FL-12 | 他と独立。DB への書き込みはない | deploy、`data/` に marker |
| 12 | FL-01 の測定 | 開設の記録を待つ。期日 01-15 | Opus |

deploy は `docker compose up -d --build kuebiko readonly` を安全な時間帯に行う。M4 の `deploy_app.sh` ができた後はそれを使う。

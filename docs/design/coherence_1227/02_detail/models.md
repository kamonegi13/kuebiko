# LLM 層 詳細設計 (models)

> [全体の整合の立て直し](../README.md) の詳細設計 — モデル・step・プロンプト。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約 (10 行)
1. 項目は 14 件。LM-01、LM-01b (再試行の決まり)、LM-02〜LM-13。
2. 全部を書く仕組みは M8 (呼び出しの来歴・要約の関門) と、M10 のモデル成果物の部分。
3. 確認の基準は main e04164b4。2026-12-27 に本番のコードと DB を読んだ。LLM の呼び出しはしていない。
4. 直した点 1: LM-02 は HIGH ではなく MEDIUM。切れた要約文は `clamp_denied_summary` が本文で置き換えるので公開されない。失うのは後ろの分類欄だけ。
5. 直した点 2: LM-01 の対策に文字列の maxLength は使わない。09-26 に暴走の原因になった。
6. 直した点 3: LM-09 の pair_judge_v3 の種別は「s26r」ではなく複数モデルの混在。印の "s26r" は学習スクリプトの固定値。
7. 利用者の判断: S 枠の維持 (LM-01)、古い render の削除 (LM-06)、救済の再判定の省略 (LM-08)、pair_judge_v3 の学び直し (LM-09)、判断分類器の文面 (LM-10)、モデルの削除 (LM-12)。
8. DB への追加は llm_usage の 2 列だけ (追加のみ、NULL 可)。
9. 前提: M4 の `scripts/prod_pause.sh` は host の設計 (HO-03) が定める: `prod_pause.sh [--max-minutes N] [--reason TEXT] [--allow-skip JOB_ID]... [--dry-run] -- CMD`。
10. 実装の順は末尾。本番への反映はすべて利用者の承認の後。各項目の「利用者の判断」は推奨を 2026-12-27 に採用した ([04_decisions.md](../04_decisions.md) §1)。聞き直さない。

---

## M8 呼び出しの来歴と要約の関門 の仕様

誘発の除去との関係: 誘発の除去 (IS-06) が、切れた構造化出力の救済を step ごとの明示 (`StepSpec.salvage`) にする。`ProvenanceClient` の手順に IS-06 の 2〜4 を足す。本節の残りは変えない。

### 目的
- すべての生成呼び出しについて、送った prompt の sha256 と出どころを 1 か所で残す。
- 記事ごとの要約は、通常・取得拒否・再試行のどれも同じ関門を通る。
- 出力の形を数値だけで残し、上限をモデルごとに決める。

### 構成
| 部品 | 場所 | 役割 |
|---|---|---|
| 来歴の文脈 | 新 `src/tools/provenance.py` | `prompt_scope`・`capture_sent`・`current_call` |
| 包み | 新 `src/tools/provenance_client.py` の `ProvenanceClient` | sha を作り、文脈に置く |
| 組み込み | `src/tools/model_tiers.py` `build_llm_for` (:563) と `build_llm_for_ref` (:616) | 常に包む |
| 列 | `llm_usage.prompt_sha`, `llm_usage.prompt_ref` | 追跡 |
| 要約の関門 | 新 `src/pipeline/summarize.py` `summarize_article` | 唯一の入口 |
| 上限の表 | `src/tools/model_registry.py` `SUMMARY_CAPS` | モデル別の上限 |

### インターフェース

`src/tools/provenance.py`
```python
@dataclass(frozen=True)
class CallProvenance:
    prompt_sha: str            # sha256(system + "\n\x00\n" + prompt)。system 無しは prompt だけ
    prompt_ref: str | None     # 例 "briefing/summarizer.j2|summarizer_rubric:v8"
    step: str

@dataclass(frozen=True)
class SentPrompt:
    prompt: str
    system: str | None
    model: str
    provenance: CallProvenance

@contextmanager
def prompt_scope(template: str, rubric_key: str | None = None) -> Iterator[None]: ...
@contextmanager
def capture_sent() -> Iterator[list[SentPrompt]]: ...   # 中の呼び出しを順に追記
def current_call() -> CallProvenance | None: ...
```
- ContextVar は 3 つ: ref、current、capture。capture の中身は可変の list にする。`gather` / `wait_for` で文脈が写されても同じ list に届く。
- `prompt_scope` は rubric_key があれば版を引く。`config_store.list_history(rubric_key, limit=1)`。60 秒キャッシュ。失敗は `:v?`。
- ref の上限は 160 字。

`src/tools/provenance_client.py`
```python
class ProvenanceClient(LLMClient):
    def __init__(self, inner: LLMClient, step: Step) -> None
    # model は inner.model
    async def generate(self, prompt, system=None, temperature=..., max_tokens=..., think=None)
    async def generate_structured(self, prompt, schema, system=None, temperature=..., max_tokens=..., think=None, max_attempts=...)
```
- 引数は `TaskPrefixClient` と同じ。そのまま渡す。
- 渡す前に current をセットし、capture があれば `SentPrompt` を追記する。`finally` で current を戻す。
- 置く位置: `_build_client_for_ref` の戻り値を**最初に**包む。`ThinkOnClient` と `TaskPrefixClient` はその外側。これで印を含む prompt の sha になる。
- `LLMClient` の署名は変えない (テストの代役を壊さない)。

使う側 (引数の追加なし):
- `src/tools/llm_client.py` `OllamaClient._emit_usage` (:438): `current_call()` があれば `dataclasses.replace(record, prompt_sha=..., prompt_ref=...)`。
- `src/tools/local_usage.py` `LocalUsageRecord`: `prompt_sha: str | None = None`、`prompt_ref: str | None = None` を追加。
- `src/tools/model_tiers.py` `_usage_recorder._record` (:657): `current_call()` を読み、`record_llm_usage` に `step`・`prompt_sha`・`prompt_ref` を渡す。
- `src/storage/repo_llm_usage.py`: `record_llm_usage` (:49) に任意引数 3 つ。`record_local_llm_usage_batch` (:76) の INSERT に 2 列。

DDL (追加のみ)
```sql
-- src/storage/pg_schema.py の llm_usage の ALTER 群 (:720-734) の後
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS prompt_sha TEXT;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS prompt_ref TEXT;
```
SQLite: `src/storage/repo_base.py` の `_LLM_USAGE_LOCAL_COLUMNS` (:21) に `("prompt_sha","TEXT")`, `("prompt_ref","TEXT")` を追加。索引は作らない。

対象外: `decision_probe` の logprob の問いは `LLMClient` を通らない。`record_probe_usage` が `llm_usage` に行を書く (`provider='ollama-probe'`) が、`prompt_sha` と `prompt_ref` は付けない。この設計では変えない。

### 呼び出し元ごとの prompt_ref
各呼び出しを `with prompt_scope(...)` で囲む。行番号は目安。行の中の実際の template 名が下と違うときは、コードが `_render` / `get_template` に渡す名前を使う (名前の規則は同じ)。

| 呼び出し元 | template 引数 | rubric_key |
|---|---|---|
| assistant/orchestrator.py:128,152 | inline:assistant | - |
| ui/api/prompt_rubric.py:298 | preview:{spec.prompt_id} | spec.config_key |
| ui/api/_source_html_preview.py:170 | inline:selector_proposal | - |
| pipeline/title_translation.py:199 | inline:title_translation | - |
| pipeline/dedup_judge.py:55 | inline:dedup_judge | - |
| pipeline/summarize.py (下。briefing.py:256,918,923,947 の移設先) | briefing/summarizer.j2 | summarizer_rubric |
| pir/compiler.py:403 | inline:pir_compile | - |
| pir/llm_judge.py:284 | inline:pir_llm_judge | - |
| tools/decision_probe.py:237 | inline:decision_probe_generate | - |
| tools/article_triage.py:94,123 | inline:article_triage | 本番の triage は平たい rubric (コード所有、`triage_flat_rubric`) なので `-`。`force_pir` の救済の経路だけ triage_rubric |
| spotlight/generator.py:493,518,571 | spotlight/pir_spotlight.j2 | pir_spotlight_rubric |
| spotlight/staged.py:271 | spotlight/pir_spotlight_staged_v7.j2 | - |
| cti/editorial_stance_classifier.py:52 | inline:editorial_stance | - |
| cti/ioc_extractor.py:736 | inline:ioc_extractor | - |
| cti/body_translator.py:363 | inline:body_translator | - |
| cti/severity_axes.py:386 | inline:severity_axes | - |
| cti/relevance_ml.py:197 | (LM-07 で削除。囲まない) | - |
| cti/ioc_llm_verifier.py:156 | inline:ioc_llm_verifier | ioc_llm_verifier_rubric |
| cti/analysis_axes_classifier.py:167 | inline:analysis_axes | - |
| cti/judgment_classifier.py:394 | inline:judgment_classifier | judgment_rubric |
| cti/mitre_sync.py:620 | inline:mitre_translate | - |
| digest/pir_daily_focus.py:453 | digest/pir_daily_focus.j2 | pir_daily_focus_rubric |
| digest/llm_digest.py:346,364,394 | 変数 template_name の値 | weekly_recap_rubric |
| digest/deep_dive_selector.py:326 | digest/deep_dive_rubric.j2 | deep_dive_rubric |
| assessment/detect_decompose.py:477 | synthesis/detect_cluster_claim.j2 | - |
| assessment/claim_guard.py:241 | synthesis/claim_rewrite.j2 | - |
| assessment/claim_guard.py:317 | synthesis/claim_direction_rewrite.j2 | - |
| synthesis/grounded/pattern_render.py:155 | synthesis/render_patterns.j2 | - |
| synthesis/generator.py:708,774 | synthesis/status_synthesis.j2 | status_synthesis_rubric |
| synthesis/grounded/overall_render.py:125 | synthesis/overall_assessment.j2 | - |
| synthesis/grounded/render.py:704 | (LM-06 で削除) | - |
| synthesis/grounded/passes.py:157 | synthesis/nominate.j2 | nominate_rubric |
| synthesis/grounded/passes.py:396 | 関数が render する名前 (ground_ach / ground_incremental / detect_new) | 対応する *_rubric |
| synthesis/grounded/adversary.py:58 | synthesis/adversarial.j2 | adversarial_rubric |
| synthesis/grounded/incremental.py:194 | synthesis/ground_incremental.j2 | ground_incremental_rubric |
| synthesis/grounded/incremental.py:361 | 変数 template の値 | detect_new_rubric |
| synthesis/grounded/slot_render.py:399 | synthesis/render_v9.j2 | - |
| search/planner.py:52 | inline:search_planner | - |
| search/reranker.py:50 | inline:search_reranker | - |
| eval/triage_drift.py:54 | inline:triage_drift | triage_rubric |
| eventnews/event_kind.py:153 | inline:event_kind | - |
| eventnews/anchored_generator.py:61,161,173,216,228 | generator の `_template_name()` の値 (refine_v8 固定の経路はその名) | - |
| eventnews/pair_judge.py:83 | inline:pair_judge | - |
| eventnews/discrepancy_check.py:255 | eventnews/discrepancy_check.j2 | - |

`llm_fallback.py` の包み (97/111/233/262/283/312) は内側へ渡すだけなので囲まない。

LM-06・LM-07 で消す呼び出しがコミットの時点で残っている場合は、`test_prompt_scope_coverage` の許可リストに入れ、削除のコミットで外す。

### generation_inputs は送ったものを残す
- 各 recorder は呼び出しを `with capture_sent() as sent:` で囲む。
- 呼び出しの後、`sent` の**最後**を使う (再試行があれば採用した出力の prompt)。
- `src/ops/generation_inputs.py` に追加:
```python
def record_sent(*, sent: Sequence[SentPrompt], product_kind: str, product_id: str,
                step: str | None = None, repo: Any | None = None, input_data=None) -> None
```
  `sent` が空なら何もしない。`prompt_text` は `system + "\n\n" + prompt` (system 無しは prompt)。
- 置き換える 10 か所: spotlight/generator.py:427、pir_daily_focus.py:439、llm_digest.py:199,236、pattern_render.py:141、overall_render.py:116、render.py:801 (LM-06 で移動)、synthesis/generator.py:693,765、eventnews/runner.py:538。
- 呼び出しが失敗したときも残す (`finally` で呼ぶ)。
- 印が入るようになるので、sha はこれまでの行と一致しない。切替日を changelog に書く。

### 要約の関門 (1 本)

新 `src/pipeline/summarize.py`
```python
@dataclass(frozen=True)
class SummarizeResult:
    summary: SummaryOutput
    cap_hit: bool          # 採用した出力の時点で上限に当たったか
    attempts: int          # 生成した回数 (1〜3)

async def summarize_article(
    llm: LLMClient, prompt: str, *, denied: bool, think: bool,
    article_id: str | None, url: str,
) -> SummarizeResult
```
順序 (固定):
1. schema と上限を決める。`denied` は `SummaryOutput` と `caps.denied`。それ以外は `summary_schema_for(llm.model)` と `caps.normal`。
2. 生成。`with watch_truncation() as probe` (`src/tools/llm_truncation.py`、render.py:703 と同じ使い方) と `prompt_scope("briefing/summarizer.j2","summarizer_rubric")` で囲む。
3. 暴走の検査 `runaway_reasons`。理由があるか `probe.truncated` なら 1 回だけ作り直す。temperature は `DEFAULT_TEMPERATURE + RETRY_TEMPERATURE_DELTA`。max_tokens は同じ。
4. 作り直しても理由があれば `repair`。
5. `guard_summary_repetition` (作り直しは同じ schema と max_tokens。temperature は関門が渡す値)。
6. `strip_meta_sentences` (今の `_guard_meta_sentences` を移す)。
7. `summary_output_shape` をログに出す。

上限に当たったときの決まり:
- 1 回目が当たった: 作り直す (理由 `cap_hit`)。
- 2 回目も当たった: `repair` を掛けて使う。`cap_hit=True`。`_log.warning("summary_cap_hit_used", article_id=..., denied=..., max_tokens=...)`。
- 2 回目が例外 (`LLMStructuredOutputError`): 1 回目を `repair` して使う。
- `denied` でも同じ。自由文は後段の `clamp_denied_summary` が本文で置き換える。
- 記事あたりの生成は最大 3 回 (初回、暴走/上限の作り直し、繰り返し関門の作り直し)。`guard_summary_repetition` の作り直しは、手順 3 で作り直していたら行わない (引数 `regenerate=None` を許し、そのときは切り詰めだけ)。

`src/pipeline/briefing.py` の変更:
- :248-280 の if/else を `result = await summarize_article(llm, prompt, denied=_is_denied, ...)` に置き換える。
- `record_summary_identifier_shadow` は `not _is_denied` のときだけ呼ぶ (今と同じ)。
- `_summarize_without_runaway` (:905)、`_guard_repetition` (:936)、`_guard_meta_sentences` (:961) を削除。grep で呼び手が briefing.py とテストだけであることを確認して、テストの import を `summarize` に替える。

### 上限の値と置き場所
`src/tools/model_registry.py`
```python
@dataclass(frozen=True)
class SummaryCaps:
    normal: int
    denied: int
SUMMARY_CAPS_DEFAULT: Final = SummaryCaps(normal=4096, denied=2048)
#: 前方一致。測って違う値が要るモデルだけ足す
SUMMARY_CAPS: Final[dict[str, SummaryCaps]] = {
    "kuebiko-sft:s27": SummaryCaps(normal=4096, denied=2048),
}
def summary_caps_for(model: str) -> SummaryCaps
```
- DENIED の新しい値は **2048**。根拠: 切替後の denied は p50 370、p75 543、最大 800 (=上限)。通常の p75 は 1195。
- `denied_body_grounding.py:29` の `DENIED_SUMMARY_MAX_TOKENS` と `__all__` の項を削除。`tests/unit/test_denied_body_grounding.py:286,328` は `summary_caps_for(model).denied` に替える。
- 上限の決め方 (切替の手順に書く): 同じ 100 入力で出力 token の p99 を測る。`denied ≥ max(2048, p99 の 1.5 倍)`。normal は 4096 のまま。上限到達率が現行より悪いモデルは採らない。

### summary_output_shape のログ欄 (数値と列挙だけ。本文は出さない)
`article_id, model, denied, attempts, cap_hit, max_tokens, raw_chars, ws_ratio,`
`len_title_ja, len_bluf, len_summary, len_analyst_note, len_remediation, len_technical_total,`
`n_iocs, n_mitre, n_malware, n_tools, n_victim_orgs, n_countries, n_pmesii, n_mitre_evidence, len_mitre_evidence, len_routing_flags, len_diamond`
- `len_routing_flags` / `len_diamond` は `len(json.dumps(x, ensure_ascii=False))`。
- `len_mitre_evidence` は要素の JSON 化の合計字数。欄が無ければ 0。
- `raw_chars` と `ws_ratio` は応答の生の文字列が要る。`provenance.py` に `last_response_stats()` を置き、`ProvenanceClient` では取れないので、`OllamaClient._chat_once` (:487) が `output_chars` と空白数を同じ文脈の ContextVar に置く。
- `len_technical_total` は 0 固定にせず欄ごと出さない (SummaryOutput に該当欄は無い)。

### 移行の順 (1 コミットずつ)
束 3-1 では 1 → 5 → 2 → 3 → 4 の順に入れる (5 は 1 の `prompt_scope` を使う)。6 は束 0-8 で先に入れる。
1. `feat(llm): add call provenance context and wrapper` — provenance.py、ProvenanceClient、build_llm_for / build_llm_for_ref。テストの `_inner` 外し 3 か所 (test_model_tiers.py:44、test_model_tiers_step_override.py:41、test_llm_endpoints.py:33) を 2 段外すように直す。`scripts/replay_detect_prefilter.py:203` は `_inner` が ProvenanceClient になるだけで動く。
2. `feat(storage): add prompt_sha and prompt_ref to llm_usage`
3. `refactor(llm): label every generation call with prompt_scope`
4. `fix(provenance): record the prompt actually sent` (LM-05、LM-06 と一緒)
5. `refactor(briefing): route every article summary through one guard chain` (LM-02、LM-01b)
6. `feat(briefing): log numbers-only summary output shape` (LM-01 の測定。**5 より先に出してもよい**)

### テスト
- `tests/unit/test_provenance.py::test_sha_includes_task_marker` — sha は印を付けた後の prompt の値。
- `tests/unit/test_provenance.py::test_capture_sent_collects_calls_across_gather`
- `tests/unit/test_provenance.py::test_usage_record_carries_sha_and_ref` — Ollama と外部の両方。
- `tests/unit/test_prompt_scope_coverage.py::test_every_generation_call_is_scoped` — src を AST で走査。`.generate(` / `.generate_structured(` の呼び出しが `with prompt_scope` の中にある。許可リストは client 実装と包みのファイルだけ。
- `tests/unit/test_summarize_article.py::test_denied_summary_runs_runaway_guard`
- `…::test_cap_hit_without_repetition_triggers_retry`
- `…::test_second_cap_hit_is_repaired_and_flagged`
- `…::test_at_most_three_generations`
- `…::test_output_shape_log_has_no_text`
- `…::test_no_other_module_requests_summary_output` — src を grep し、`SummaryOutput` を schema に渡すのは summarize.py と rubric preview だけ。

### 確認
`uv run ruff check src tests && uv run mypy src/ tests/ && uv run pytest tests/unit` が全部通る。デプロイ後:
```sql
SET statement_timeout='20s';
SELECT step, count(*) n, count(prompt_sha) sha, count(prompt_ref) ref
FROM llm_usage WHERE ts >= '<デプロイ時刻 ISO>' AND provider <> 'ollama-probe' GROUP BY step ORDER BY 1 LIMIT 100;
```
完了: すべての step で n = sha = ref。

### 戻し方
コミットを revert して再デプロイ。2 列は残してよい (NULL 可)。

### この仕組みで構造的に解決する項目
LM-01 (測れる)、LM-01b、LM-02、LM-05、LM-06、LM-13。

---

## M10 (モデル成果物の部分) の仕様

### 目的
判定モデルのファイルが「どの LLM の出力で作ったか」と、いまの割当が合うかを機械で見る。

### 構成
- 新 `src/tools/artifact_models.py` (読み取りのみ、LLM は呼ばない)。
- health-status の欄と M3 の finding。
- CI テスト。
- data 台帳の `config/data_registry.yaml` には載せない。成果物の一覧はこのモジュールが持つ (ファイルに印があるものを二重に書かない)。

### 読むファイルと現在値 (2026-12-27)
| ファイル | キー → 値 | 照合する step | 状態 |
|---|---|---|---|
| detect_model.json | axes_model=s27det28c, kinds_model=s27det28c | severity_axes, event_kind | 一致 |
| relation_model.json | kinds_model=s27det28c | event_kind | 一致 |
| severity_s3_model.json | kinds_model, probe_model=s27det28c | event_kind, (停止中の経路) | 一致 |
| pair_model.json | trained_llm_models=[s27det28c], kinds_model=s27det28c | pair_judge, event_kind | 一致 |
| pair_judge_v3.json | probe_model=s27det28c, kinds_model=**s26r** | pair_judge, event_kind | **不一致** |
| pair_judge_v2.json | probe_model, kinds_model=**s26r** | 同上 (影は停止) | 不一致・許可 |
| geo_rescue_model_gemma4.json | probe_model=s27det28c, probe_format=gemma4_turns_bos | geo_rescue_judge | 一致 |
| geo_rescue_model.json | probe_model=**s26r**, embedding_model=snowflake-arctic-embed2 | geo_rescue_judge, embed | 不一致・許可 (戻し先) |
| relevance_jp_model.json | embedding_model=snowflake-arctic-embed2 | embed | 一致 (LM-07 で削除) |
| deep_dive_model.json | kinds_model=null | - | 対象外 |
| assign_model.json | 印なし | - | 対象外 (LLM 特徴なし) |
| assign_model_probe.json | 印なし (**probe_model を足す**) | assign_evidence_judge | 要追記 |
| probe_thresholds.json | 鍵がモデル名 (gemma4:26b, s23i, s24ci65, s26r, s26r@gemma4, s27det28c@gemma4) | 各 probe の step | 下の規則 |
| pair_model.v1.bak.json | - | - | 削除する |
(モデル名の `kuebiko-sft:` は省略)

### インターフェース
```python
@dataclass(frozen=True)
class ArtifactSpec:
    file: str                      # "pair_judge_v3.json"
    key: str                       # "kinds_model"
    step: Step

@dataclass(frozen=True)
class ArtifactMismatch:
    file: str
    key: str
    built_for: str                 # 無いときは ""
    assigned: str
    allowed_until: date | None

ARTIFACT_SPECS: Final[tuple[ArtifactSpec, ...]]   # 上の表の「照合する step」どおり
ALLOWED: Final[dict[tuple[str, str], date]] = {
    ("pair_judge_v2.json", "probe_model"): date(2027, 2, 28),
    ("pair_judge_v2.json", "kinds_model"): date(2027, 2, 28),
    ("geo_rescue_model.json", "probe_model"): date(2027, 2, 28),
}
def find_artifact_mismatches(resolve: Callable[[Step], str], *, models_dir: Path = Path("config/models"),
                             today: date | None = None) -> list[ArtifactMismatch]
```
- 比較: `embedding_model` は `resolve_embedding_model`、それ以外は `resolve_step_model(step)`。文字列の完全一致。`trained_llm_models` は配列に含まれるか。
- ファイルが無い: 不一致にしない。キーが無い: `built_for=""` で不一致。
- severity_s3 は停止中の経路なので ARTIFACT_SPECS に kinds_model だけ入れる。
- probe_thresholds: `ARTIFACT_SPECS` とは別に、`config/models/probe_thresholds.json` の「適用中の step」(shadow でない適用) に、現モデル (gemma4 形式の step は `<model>@gemma4`) の項があるかを見る。無ければ `built_for=""`。step と問い名の一覧は新しく作らない。`src/tools/probe_thresholds.py` の `PROBE_STEP_QUESTIONS` と `missing_entries` (今は呼び手が無い) を使い、意味の関門は `src/semantic_gates/registry.py` の `missing_thresholds` を併せて呼ぶ。適用中は旗が `1` のものだけ (2026-12-27 は thin_body_judge のみ。PIR の裏付け関門・org_identity は shadow)。`PIR_FOCUS_CLAIM_FORM=nli3` の問い名 `nli3_a` はこの一覧にも表にも無いので、`PIR_FOCUS_CLAIM_GATE=1` にすると黙って全文を通す。`PROBE_STEP_QUESTIONS` に形ごとの問い名を足し、gate=1 で項が無いときは finding を出す。

### health-status と finding
- `src/ui/api/pages.py` `_model_end_state()` (:391) の隣に `_artifact_models()`。応答に `"model_artifacts": {"mismatches": [{file,key,built_for,assigned,allowed_until}], "error": str|null}`。60 秒キャッシュは既存のものに乗る。
- finding (M3): key `models.artifact_mismatch`、severity `warn`、条件 = 許可期限内でない不一致が 1 件以上。detail はファイル名とキーとモデル名だけ。0 件で resolved。M3 が未実装の間はログ `model_artifact_mismatch` だけ出す。

### 起動時
app の lifespan で 1 回呼び、不一致を warning で出す。**起動は止めない**。例外は握って `error` に入れる。

### CI テスト
- `tests/unit/test_artifact_models.py::test_shipped_models_match_resident_slots` — `resolve` は step のスロット (S/N) を `RESIDENT_SLOTS` で引く。許可の無い不一致が 0。
- `…::test_allowed_mismatch_expires`
- `…::test_every_model_file_is_listed_or_excluded` — `config/models/*.json` は ARTIFACT_SPECS か `EXCLUDED = {"assign_model.json","deep_dive_model.json","probe_thresholds.json"}` のどちらかに入る。
- このテストは LM-09 の直し (下) を入れるまで落ちる。同じ PR に入れる。

### 学び直し / 印付けの手順
下の LM-09 に書く。

### 移行の順
1. `chore(models): stamp assign probe model and require it`
2. `fix(eventnews): retrain pair judge v3 with current event kinds` (成果物の差し替え)
3. `feat(models): check artefact provenance against assignment` (テストと health)

### 戻し方
検査は読むだけ。revert で消える。成果物は git で戻す。

### 解決する項目
LM-09、LM-12 の期限の一部。

---

## LM-01 S 枠の切替後、記事の要約が長く・遅く・上限に当たりやすい
- 誘発の除去との関係: 誘発の除去 (IS-01) が元を直す。本節は backstop として残す。IS-01 で ATT&CK の欄が短くなるので、IS-01 の再生で長さも見る。
- 重大度・規模: HIGH・S (測定)、M (対策)　依存: M8
- 現状: `llm_usage` で article_summary の平均 11.9s → 21.8s、出力 p90 967 → 2001 token、4096 上限到達 0.96% → 2.6% (2026-12-27)。prompt と教師の長さは原因ではない。保存される欄は伸びていない。
- 原因: 伸びたのは保存しない部分。切替の前後で、呼び出しの出力は平均 約 1,390 → 約 2,100 字 (p90 1,990 → 5,019)（12-27 再計算）、保存された要約は 645 → 524、注記 80 → 51、対処 39 → 18 字、技術の実体は 0.82 → 0.72 件 (article_id ごと、前 2,015・後 314 件)。保存されない欄は `mitre_evidence` (引用。関門に使った後に捨てる、`briefing.py` :436-440) と、関門で落ちる項目。どちらが伸びたかは保存が無いので分からない (下の変更 1 のログで決まる)。
- 変更:
  1. M8 の `summary_output_shape` を出す。M8 の関門より先に出すときは、`src/pipeline/briefing.py` :259-261 の直後に同じ欄のログを置き、後で summarize.py に移す。
  2. 2 日後に集計する。ログは DB に無いことがあるので、`docker logs --since 48h kuebiko 2>&1 | grep summary_output_shape > <scratch>/shape.jsonl` を読み、次を出す:
     ```bash
     python3 - <scratch>/shape.jsonl <<'PY'
     import json,sys,statistics as st
     rows=[json.loads(l[l.index('{'):]) for l in open(sys.argv[1]) if '{' in l]
     rows.sort(key=lambda r:r['raw_chars'],reverse=True)
     top=rows[:max(1,len(rows)//10)]; rest=rows[len(top):]
     for k in sorted(rows[0]):
         if k.startswith(('len_','n_')) or k=='ws_ratio':
             print(k, st.mean(r[k] for r in top), st.mean(r[k] for r in rest))
     print('cap_hit',sum(r['cap_hit'] for r in rows),len(rows))
     PY
     ```
  3. 判定表。「支配する欄」= 上位 10% と残りの差 (字数) が最大の欄。
     | 支配する欄 | 次の変更 (`src/pipeline/summary.py`) |
     |---|---|
     | len_mitre_evidence | `mitre_evidence` の maxItems 30 → 12 |
     | n_iocs | `_LIST_MAX_ITEMS["iocs"]` 200 → 100 |
     | n_victim_orgs | `victim_orgs` 60 → 25 |
     | n_mitre / n_malware / n_tools | 30 → 15 |
     | len_routing_flags / len_diamond | dict を型つきのモデルにし、知っている鍵だけ許す (別の設計。出力形が変わるので評価してから) |
     | ws_ratio が 0.25 超 | 空白の抑制。Ollama の `format` 指定のまま直せないので、モデル側の課題として次の教師に送る |
     | len_summary / len_bluf / len_analyst_note / len_remediation | schema では直さない (**文字列の maxLength は使わない**。09-26 に暴走の原因)。次の教師に送る |
  4. 切替の手順 (`docs/s_switch_retrain.md` §4) に関門を足す: 「同じ 100 入力で step ごとの出力 p90 と上限到達率が現行より悪くない」。
- データの移行: なし
- テスト: `tests/unit/test_summarize_article.py::test_output_shape_log_has_no_text`。上限を変えたら `tests/unit/test_summary_schema.py::test_list_fields_have_max_items` — 各 list 欄の maxItems が表の値。
- 確認: 集計が 300 件以上の行を出す。対策の 2 日後、p90 token が 1200 以下で到達率が 1% 以下。
- 戻し方: コミットを revert。モデルごと戻すなら model_tiers の版戻し (s27 と一緒に動いた旗も戻す)。
- 完了の条件: 支配する欄が特定され、表のどれかが実施されたか、「次の教師へ」と記録された。
- 利用者の判断: 測定の間 S 枠を s27 のままにするか。推奨 = そのまま (品質の劣化は示されていない)。戻す場合は版戻しの作業が増え、測定はできなくなる。
- コミット: `feat(briefing): log numbers-only summary output shape` → `fix(summary): tighten list limits for the dominant field`

## LM-01b 再試行の決まり (c0060e5c は不足)
- 重大度・規模: MEDIUM・S　依存: M8
- 現状: c0060e5c は暴走を検出した後の temperature を上げただけ。上限到達で繰り返しが無い出力と、取得拒否の経路は素通り (briefing.py:905-933)。
- 原因: 再試行の条件が繰り返しの検出だけ。
- 変更: M8 の `summarize_article` の手順 3 (`probe.truncated` でも作り直す) と「上限に当たったときの決まり」。
- データの移行: なし
- テスト: `tests/unit/test_summarize_article.py::test_cap_hit_without_repetition_triggers_retry`
- 確認: デプロイ後 `docker logs --since 24h kuebiko | grep -c summary_runaway_retry` のうち `cap_hit` の理由が出る。
- 戻し方: revert。
- 完了の条件: 上限到達の記事が必ず 1 回作り直される。
- 利用者の判断: なし。GPU は増える (到達 2.6% × 1 回)。
- コミット: LM-02 と同じコミット。

## LM-02 取得拒否の記事の要約が 800 token で切れ、関門を通らない
- 誘発の除去との関係: 変更なし。IS-06 は `article_summary` に救済を許す。
- 重大度・規模: **MEDIUM** (2 巡目の調査 の HIGH を訂正)・S　依存: M8
- 現状: 切替後の 27 呼び出し中 6 件が上限 (2026-12-27)。`denied_body_grounding.py:29` = 800。briefing.py:248-258 は暴走・繰り返し・メタ文の関門を通らない。
  訂正: 後段の `clamp_denied_summary` (denied_body_grounding.py:112-183、briefing.py:357-367) が summary を本文で置き換え、bluf・analyst_note・remediation を消し、実体を本文で絞る。切れた文は公開されない。失うのは schema の後ろの分類欄 (victim_*、involved_countries、日付)。
- 原因: s26r の実測で決めた上限を、出力の長いモデルへの切替と同じ日に入れた。別の分岐なので関門を継がなかった。
- 変更: M8 の「要約の関門」と `SummaryCaps.denied=2048`。`clamp_denied_summary` は変えない。
- データの移行: なし (任意の作り直し)。対象を数えるだけ:
  ```sql
  SET statement_timeout='20s';
  SELECT count(*) FROM llm_usage WHERE step='article_summary' AND max_tokens=800
    AND hit_token_cap=1 AND ts >= '2026-12-25T04:14:00' LIMIT 1;
  ```
  `llm_usage` に記事 id が無いので記事は特定できない。作り直しはしない。
- テスト: `test_denied_summary_runs_runaway_guard`、`tests/unit/test_model_registry.py::test_denied_cap_is_at_least_2048`
- 確認: デプロイの 2 日後、`max_tokens=2048` の行の上限到達が 1% 未満。
- 戻し方: revert。
- 完了の条件: 800 の行が出なくなる。
- 利用者の判断: なし
- コミット: `fix(briefing): route denied summaries through the shared guard chain`

## LM-03 他の feed の SIR タグ率の低下は構成の違いで説明できる
- 重大度・規模: LOW・S　依存: なし
- 現状: 同じ feed・週末どうしで 61.3% → 57.6%。大きな低下は無い。5 巡目で全 feed を見た (切替後 53 時間と、前 4 週の同じ曜日・時刻。切替後 5 件以上・前 20 件以上の 11 feed、242 件対 960 件): category の incident 4.8% → 9.1% (z=+2.8)、vulnerability 6.1% → 2.9%、importance high 5.3% → 8.7% (z=+2.1)、業種の空 44% → 51%、国の空 45% → 53%。前の週どうしでも業種の空は ±15〜24 ポイント動くので空の割合は雑音の内。incident と high の増加は前の週には無いが、年末の連休と重なる。ラベルの付け方の変化かどうかは、同じ入力を両モデルで推論しないと決まらない。
- 原因: 短い週末の窓を平日中心の基準と比べた。
- 変更:
  1. `src/ui/services/output_drift_watch.py` の `_ARTICLES_SQL` (:41) に `category, created_at, article_id` を足す。`Row` に `category: str, weekend: bool` を足す。weekend は `created_at` を JST にして 5 時間引いた曜日が土日。
  2. 新しい純粋関数 `same_mix_stats(before, after) -> tuple[WindowStats, WindowStats] | None`: 両方の窓に出る feed だけ、かつ同じ weekend 値の行だけを使う。weekend ごとに前の窓の件数で重み付け。どちらかが 30 件未満なら None。
  3. `compare_event` の文に「同じ feed・曜日型: vulnerability a%→b%・advisory c%→d%」を足す。None なら「曜日型をそろえられない」。
  4. 被害業種・国の充足率は別の表 (article_entities) が要るので入れない。
- データの移行: なし
- テスト: `tests/unit/test_output_drift_watch.py::test_drift_compares_same_feed_and_daytype`
- 確認: テストが通る。次の切替の後のハートビートに行が出る。
- 戻し方: revert。
- 完了の条件: 上の行が出る。
- 利用者の判断: なし
- コミット: `feat(ops): compare output drift on the same feeds and day type`

## LM-04 pir_daily_focus が短くなった (意図どおり)
- 重大度・規模: LOW・-　依存: なし
- 状態: 欠けは無い。v6.3 の短い答えの指示どおり。コードの変更なし。利用者が短い形でよいかを確認する (推奨 = このまま。長くするには指示文と教師の作り直しが要る)。

## LM-05 事象ニュースの prompt_version の記録が常に v6
- 重大度・規模: MEDIUM・S　依存: なし (M8 より先に出せる)
- 現状: `src/eventnews/runner.py:66` `_PROMPT_VERSION="eventnews-v6"` を :349 が使う。:524 は `_prompt_version()` を使う。切替後の generation_inputs 79 行がすべて v6 (2026-12-27)。
- 原因: 版を旗で選ぶようにしたときに定数が残った。
- 変更:
  1. `runner.py` `_generation_input_data(item, selected, version)` (:340) の `version` は事象の版番号 (int)。引数 `prompt_version: str` を足し、:349 の値を `prompt_version` にする。:517 の `with repo.atomic()` の前で `pv = _prompt_version()` とし、:524 の `prompt_version=pv` と :538 の lambda の両方で使う。
  2. `_PROMPT_VERSION` と :62-65 のコメントを削除。参照は `tests/unit/test_eventnews_sections.py:72-79` だけ (grep 済み)。
  3. そのテスト (refine.j2 の hash と v6 の固定) を LM-07 に合わせて、本番の 3 template の hash と版の対にする:
     `{"eventnews/refine_v7.j2": ("eventnews-v7", <sha>), "eventnews/refine_v8.j2": (...), "eventnews/refine_v9_slim.j2": (...)}`。版の文字列は `runner.py` の `PROMPT_VERSION_V7/V8/V9_SLIM` を import する。
- データの移行: data 台帳 DA-12 が SQL を書く。ここでは書かない。
- テスト: `tests/unit/test_eventnews_hourly.py::test_generation_input_prompt_version_equals_saved_version` (v7 / v8 / v9-slim の 3 通り)
- 確認: デプロイ後
  ```sql
  SET statement_timeout='20s';
  SELECT input_json::json->>'prompt_version' v, count(*) FROM generation_inputs
  WHERE step='eventnews' AND recorded_at::timestamptz >= '<デプロイ時刻>' GROUP BY 1 LIMIT 10;
  ```
  v6 が 0 件。
- 戻し方: revert。
- 完了の条件: 記録の版 = 保存した版。
- 利用者の判断: なし
- コミット: `fix(eventnews): record the prompt version actually used`

## LM-06 synthesis_render の来歴が「送っていない prompt」。編集できる rubric が効かない
- 重大度・規模: MEDIUM・M　依存: M8
- 現状: `render.py:801` が `plan.prompt` (render.j2) を記録する。`slot_render.py:453-462` は `del legacy` して render_v9.j2 を送る。DB の `synthesis_render_rubric` と `SYNTHESIS_RENDER_COMPOSER` は効かない (2026-12-27)。
- 原因: 01a00bb6 で slot render を常時にしたとき、古い組み立てと記録が残った。
- 変更 (この順):
  1. `slot_render.py`: `generate_clauses` の呼び出し (:399) を `capture_sent()` で囲み、`record_sent(product_kind="synthesis_grounded_render", product_id=f"{est.period_type}:{period_label}:render", step="synthesis_render", input_data=…)` を呼ぶ。input_data は render.py の今の辞書をそのまま移す。
  2. `choose_sections` から `legacy` 引数を削除。
  3. `render.py`: `record_generation_input` (:801-819)、`legacy = lambda` (:820)、`_llm_sections` (:695-720)、`_degraded_if_on` (:723-733)、`_WireSectionsCoT`、`cot_notes_enabled` (:245) と `_render_prompt` (:612) を削除する。`build_render_plan` は残し、`prompt=""`・`template` 引数・`cot_notes` 引数を消して `RenderPlan.prompt` 欄も削除する。削除の前に各名前を grep し、残る呼び手があれば消さない:
     `grep -rn "_llm_sections\|_degraded_if_on\|_WireSectionsCoT\|cot_notes\|_render_prompt\|plan\.prompt\|SYNTHESIS_COT_NOTES" src tests scripts config docker-compose.yml`
     (`_render_prompt` は他のモジュールに同名がある。render.py のものだけ。)
     `SYNTHESIS_COT_NOTES` は登録簿と compose に無い (`.env.example` の行は flags FL-02 が消す)。`cot_notes_enabled` は flags FL-11 (束 1-6) が先に消していれば対象外。
  4. `src/prompts/registry.py:184-200` の `synthesis_render` の spec、`src/prompts/sample_context.py:299-316,370` の `_SYNTHESIS_RENDER`、`src/ui/services/file_catalog.py:212-228,531-540` の 3 項、`src/synthesis/grounded/passes.py:45` の対応表の行を削除。
  5. `prompts/synthesis/render.j2`、`prompts/synthesis/render_skeleton.j2`、`config/prompts/synthesis_render_rubric.yaml` を削除。
  6. `env_flag="SYNTHESIS_RENDER_COMPOSER"` が registry 以外に無いことを grep で確認し、あれば消す。M1 (flags) が先に入っていれば、`config/runtime_flags.yaml` の `SYNTHESIS_RENDER_COMPOSER` の項も消し、`scripts/gen_compose_env.py` を実行し直す。
  7. `render_v9.j2` の冒頭コメント「SLOT_RENDER が on のとき」を「常時」に直す。
- データの移行: なし。`app_config_versions` の `synthesis_render_rubric` の行は残す。
- テスト: `tests/unit/test_slot_render_provenance.py::test_recorded_render_prompt_equals_prompt_sent`、`tests/unit/test_prompt_inventory.py::test_every_registry_spec_reaches_a_call_site`。`test_synthesis_pattern_render.py` は `render_sections` の署名が変わらなければそのまま。`tests/unit/test_synthesis_cot_notes.py` の `_WireSectionsCoT` と `cot_notes` を使うテストは削除する (他のテストは残す)。
- 確認: `uv run pytest tests/unit`、`cd frontend && npx tsc --noEmit && npx vitest run`。次の総括の後、記録の `prompt_text` の長さと sha が `llm_usage.prompt_sha` に一致する:
  ```sql
  SET statement_timeout='20s';
  SELECT g.recorded_at, u.prompt_sha IS NOT NULL AS matched FROM generation_inputs g
  LEFT JOIN llm_usage u ON u.prompt_sha=g.prompt_sha256
  WHERE g.step='synthesis_render' ORDER BY g.id DESC LIMIT 10;
  ```
- 戻し方: revert。
- 完了の条件: プロンプトの画面に synthesis_render が無く、記録が一致する。
- 利用者の判断: 古い render を削除するか。推奨 = 削除。残す場合は手順 1-2 だけ行い、画面の説明に「使われていない」と書く (手順 3-6 はしない)。
- コミット: `fix(synthesis): record the slot render prompt` → `refactor(synthesis): remove the unreachable legacy render path`

## LM-07 本番が通らない版の分岐の残り
- 誘発の除去との関係: 誘発の除去 (IS-08) の削除 (呼び手の無い IOC の補完) を本節の削除の列に足す。
- 重大度・規模: LOW・M　依存: LM-05、LM-06
- 現状と削除の一覧 (2026-12-27 に grep)。安全な順:
  1. **refine.j2 (v6)**: `src/eventnews/generator.py:30` `_PROMPT_TEMPLATE` (他の参照が無いことを `grep -rn "_PROMPT_TEMPLATE\b" src scripts tests` で確認)、`build_prompt` の docstring、`file_catalog.py:299` の項、`prompts/eventnews/refine.j2`。
     テスト: `test_eventnews_sections.py:33,39,74,94,100` と `test_eventnews_caveats.py:42,49,54` は refine.j2 を読む。**消すのではなく** `refine_v7.j2` と `refine_v9_slim.j2` を読むように直す。新しい template に同じ指示が無くて落ちるテストは、その指示が本番で効いていないという発見なので、削らずに報告する。
     確認: `grep -rn "eventnews/refine\.j2\|refine\.j2" src tests scripts config` が 0 件 (refine_v7.j2 の中のコメントは除く)。
  2. **detect_new_v2.j2**: `file_catalog.py:130` と `scripts/replay_detect_prefilter.py:250` だけが参照。script の `--mode prompt` の v2 の腕を消し、template と catalog の項を消す。
  3. **relevance_jp_cascade**: `dispatch.py:161,210`、`orchestrator.py:486,715,1648`、`filters.py:182,212,372` の引数 `relevance_cascade_llm`、`src/tools/triage_shadow.py` の `_relevance_jp_cascade` (:69) と関連の引数、`triage_shadow_deferred.py:53,83`、`src/cti/relevance_ml.py` のうち cascade の LLM の部分、`model_tiers.py:163-166,281,283` の step、`task_prefix.py` の該当行、`ml_s_dependency.py:61,333`、`tests/fixtures/model_tiers_current.json:15`、`model_registry_golden.json` の行、`test_relevance_ml.py` / `test_triage_shadow*.py` / `test_dispatch_triage_tier.py` の該当。
     先に確認: `grep -rn "run_triage_shadow\|predict_jp\|load_relevance_jp_model" src scripts` で ML (LLM なし) の部分に生きた呼び手があるか。あれば ML は残し、LLM の段だけ消す。12-27 の呼び手は `tools/triage_shadow.py` だけなので、DA-05 の後は呼び手が無い。その場合は `config/models/relevance_jp_model.json`、`ml_s_dependency.py` の項、M10 の `ARTIFACT_SPECS` の行も消す。`triage_shadow.py`・`triage_shadow_deferred.py` は data DA-05 がファイルごと消し、表 `triage_shadow` も DA-05 が DROP する。DA-05 が先なら上の 2 ファイルは対象外。本節だけ先に入れる場合は表を残す。
     DB の `model_tiers` に `step:relevance_jp_cascade` が残っていると読み込みで警告が出る。`GET /api/v1/model-tiers` で確認し、あれば利用者の承認の上で §2 の手順で外す (残す step: は全部送る)。
  4. **VICTIM_RECORD step**: 本番の呼び手は無い。`src/cti/victim_record.py` と `scripts/build_sft_teacher_victim_record*.py` は教師作りが使う。**step とモジュールは残し**、`STEP_REGISTRY` の行に「本番の呼び手なし (教師用)」のコメントと、テストの許可リストに入れるだけ。
- 原因: 旗を焼き込んだとき分岐を残した。参照の有無を見るテストが無い。
- データの移行: なし
- テスト: repo M11 (`tests/unit/gates/`) の `test_prompts_referenced.py` と `test_step_call_sites.py` (定義はそちら)。本項目で例外の行 `detect_new_v2.j2` と `RELEVANCE_JP_CASCADE` を消す。`VICTIM_RECORD` は例外に残る。
- 確認: `uv run pytest tests/unit`、`uv run mypy src/ tests/`。
- 戻し方: コミットごとの revert。
- 完了の条件: 2 つのテストが通る。
- 利用者の判断: なし
- コミット: `refactor(eventnews): drop the v6 template` / `refactor(synthesis): drop detect_new_v2` / `refactor(triage): remove the unused relevance cascade step`

## LM-08 平たい地政学の再判定がほとんど何も救わない
- 重大度・規模: MEDIUM・S　依存: data DA-02 (影の記録の削除)、jobs JB-14 (段の削除)
- 現状: 影の flat の medium 以上は 12-07〜27 で 2/3108。`triage_geo_rescue` は 14 日で 3465 回・平均 5.0s。`filters.py:440` が同じ平たい prompt・同じ S モデルでもう一度呼ぶ (2026-12-27)。
- 原因: 別のモデルで動かすために分けた step が、切替で同じモデルになった。
- 変更:
  1. `src/pipeline/filters.py` に引数 `triage_model: str = ""` を `_rescue_geopolitical` (:409) に足し、呼び手 (:283) は `str(getattr(llm, "model", ""))` を渡す。
  2. 省略の条件 (すべて真):
     `v2_config is not None` かつ `prompt_mode == "flat"` かつ `triage.prompt_path == "flat"` かつ `triage_model != ""` かつ `rescue_llm.model == triage_model`。
     最初の判定も flat であることを確かめるため、`ArticleTriage(llm).prompt_path == "flat"` を `_filter_by_triage` で作った `triage` から渡してよい (引数 `first_prompt_path`)。
  3. 省略するとき `_one` は `d = TriageDecision(importance=<最初の判定の "low">, reason=<最初の reason>)` を作り (`decisions[i]` の値)、LLM を呼ばず `decide_v2` へ進む。`_log.info("geo_rescue_flat_skipped", article_id=…)`。data DA-02 が `shadow_out` 引数を消すので、DA-02 の後に入れる場合は追記しない (DA-02 より先に入れる場合だけ今と同じく `flat="low"` で追記し、DA-02 が一緒に消す)。
  4. キャッシュの鍵 (`rescue_decision_key`) は変えない (同じ入力で同じ結果)。
  5. `model_tiers.py:130-135` のコメントを「別モデルを割り当てると再判定が走る。同じモデルなら省く」に直す。
- データの移行: なし
- テスト: `tests/unit/test_geo_rescue_v2.py::test_flat_rescue_skipped_when_same_model_and_prompt` (再判定の呼び出し 0)、`…::test_v2_stages_still_run_after_skip`、`…::test_flat_rescue_runs_when_models_differ`、`…::test_flat_rescue_runs_in_pir_mode`
- 確認: デプロイの 2 日後、ログ `triage_geo_rescue` の rescued の 1 日平均が前週の 8 割以上、`geo_rescue_v2_fallback reason=low_budget` が減る。
- 戻し方: revert。旗は足さない (割当を分けるか `GEO_RESCUE_PROMPT=pir` でも元の呼び出しに戻る)。
- 完了の条件: `llm_usage` の `triage_geo_rescue` が減り、救済件数が保たれる。
- 利用者の判断: 省くか、`pir` の prompt に戻すか。推奨 = 省く。`pir` を選ぶ場合はコードを変えず旗の値だけ (registry の `prod_expected` も直す)。GPU は減らない。
- コミット: `perf(triage): skip the flat geo re-triage when it repeats the first call`

## LM-09 判定モデルのファイルが、いま特徴を出すモデルと違うモデル向け
- 重大度・規模: MEDIUM・M　依存: M10、host の `scripts/prod_pause.sh`
- 現状: M10 の表。加えて seed probe のしきい値は s26r だけ (`seed_probe.py:45`)、`assign_model_probe.json` に `probe_model` が無く `REQUIRE_PROBE_MODEL_KEY=False` (`assign_model.py:28`)。
  訂正: pair_judge_v3 の特徴の元 (`data/eval/pair_judge_v2/features.jsonl`) は DB の `article_kinds` をそのまま読んでいて、種別は複数モデルの混在。`train_pair_judge_v3.py` の `--kinds-model` の既定 `"kuebiko-sft:s26r"` は固定値。
- 原因: 学び直しの一覧がファイル単位で、欄ごとの出どころを見ていない。印が固定値。
- 変更:
  **A. pair_judge_v3 の学び直し (ホストで実行。本番コンテナは使わない)**。GPU は種別の分類 1,471 記事 × 約 0.22 秒 = **約 6 分**。問いの確率 (`pair_v3_857_s27.jsonl`) は s27 で取得済みなので呼ばない。
  1. 新 `scripts/restamp_pair_features.py`:
     `ids --base <features.jsonl> --out <ids.json>` / `apply --base … --kinds <kinds.jsonl> --out <features_new.jsonl>`。
     `apply` は各行の `key.split("|")` の 2 記事の種別を読み、`kind_pair_features(a,b)` の 4 値で `x` の該当列を置き換える。列の位置は `FEATURE_NAMES` の中の kind の 4 名 (`pair_features.py:59-62`) の index。種別が欠ける記事があれば件数を出して失敗する。`model` が `--kinds-model` と違う行があれば失敗する。
  2. `s_switch_retrain.py` の `_relabel_kinds` を使う副命令 `kinds --ids <ids.json> --model <S> --out <jsonl>` を同じ script に足す (再開可)。
  3. 実行:
     ```bash
     export TZ=Asia/Tokyo
     # DATABASE_URL は実行者が環境に入れる。host からは 127.0.0.1:5433 の kuebiko。
     # 末尾に ?options=-c%20statement_timeout%3D60s を付ける。パスワードは文書とログに書かない。
     E=data/eval/pair_judge_v2
     uv run python scripts/restamp_pair_features.py ids --base $E/features.jsonl --out $E/ids.json
     scripts/prod_pause.sh --max-minutes 30 -- env DATABASE_URL="$DATABASE_URL" OLLAMA_BASE_URL=http://127.0.0.1:11434 PYTHONPATH=. \
       uv run python scripts/restamp_pair_features.py kinds --ids $E/ids.json \
       --model kuebiko-sft:s27det28c --out $E/kinds_s27det28c.jsonl
     uv run python scripts/restamp_pair_features.py apply --base $E/features.jsonl \
       --kinds $E/kinds_s27det28c.jsonl --kinds-model kuebiko-sft:s27det28c --out $E/features_s27.jsonl
     uv run --with scikit-learn python scripts/train_pair_judge_v3.py --base $E/features_s27.jsonl \
       --probes data/eval/s27_probes_1225/pair_v3_857_s27.jsonl \
       --kinds-model kuebiko-sft:s27det28c --out config/models/pair_judge_v3.json.staging
     ```
     - `pair_v3_857_s27.jsonl` は `features.jsonl` の鍵を全部持つ (固有の鍵 857/857、行は 884。2026-12-27 に確認)。
     - `prod_pause.sh` の引数は host の設計 (HO-03) の定義どおり (`--max-minutes` の既定 120・上限 240。停止窓に定時パイプラインがあると終了 6)。実装前の間は `verification.md` 3.2 の `pstop.py` の手順か、止めずに `scripts/gpu_eval_lock.sh` (毎時 :00-:20 を避ける。使う前に LOCK の仮の置き場を直す) で代える。**本番コンテナの中で回さない。止めない (`docker stop` 禁止)**。
  4. 合格の線: `cv_precision_at_tau ≥ 0.90` かつ `cv_recall_at_tau ≥ 0.85` (現行 0.905 / 0.870)。合格なら現行を `data/model_backups/pair_judge_v3.json.bak_<S>_<日付>` に写し、staging を本番のファイル名へ。不合格なら差し替えず利用者に報告。
  5. `train_pair_judge_v3.py` の `--kinds-model` を必須引数にする (既定を消す)。`train_pair_judge_v2.py:139-140` の固定値も引数 `--probe-model` / `--kinds-model` (必須) にする。
  **B. assign_model_probe**: JSON に `"probe_model": "gemma4:26b"` を足す (根拠: `ml_s_dependency.py:60` 「logprob は gemma4:26b 固定」)。次のコミットで `REQUIRE_PROBE_MODEL_KEY = True`。assign の割当を変えたら検査が不一致を出す。
  **C. seed probe**: しきい値を s27 に足さない。旗は flags 台帳 FL-01 が扱う (`LEDGER_SEED_PROBE` を削除し `LEDGER_SEED_E2`、既定 1、判定期日 2027-01-15)。問いの記録は常に行い、判定は FL-01 の手順に従う。本節では何も変えない。`SEED_PROBE_THRESHOLDS` (s26r だけ) は「外すはず」の記録用で、E2 の除外 (`e2_split`) には使わない。
  **D.** `config/models/pair_model.v1.bak.json` を削除 (`grep -rn "pair_model.v1" src scripts` が 0 件であること)。
  **E.** `docs/s_switch_retrain.md` §5 に「差し替えの後 `uv run pytest tests/unit/test_artifact_models.py`」を足す。
- データの移行: なし。DB は読むが、種別の分類は `llm_usage` に利用量の行を書く (承認の対象)
- テスト: `tests/unit/test_restamp_pair_features.py::test_replaces_only_kind_columns`、`…::test_fails_on_missing_kind`、M10 のテスト 3 本。
- 確認: M10 の CI テストが通る。health-status の `model_artifacts.mismatches` が許可分だけ。
- 戻し方: backup を戻してコミット。
- 完了の条件: 許可の無い不一致が 0。
- 利用者の判断: pair_judge_v3 を今学び直すか。推奨 = 今 (本番の統合判定が使う)。次の切替まで待つ場合は ALLOWED に `("pair_judge_v3.json","kinds_model"): date(2027,1,31)` を足すだけ。
- コミット: `chore(models): stamp the assign probe model` / `chore(models): require the probe model key` / `fix(models): retrain pair judge v3 with s27 event kinds`

## LM-10 本番の prompt と教師の入力の一致を見る仕組みが無い
- 誘発の除去との関係: 誘発の除去 (IS-07・IS-09) が足すもの: system 文の一致と、印の位置 (system / user) の確認。版 4 は V13 で測る (IS-09 の指示の文の変更は採らない)。
- 重大度・規模: LOW・S　依存: なし
- 現状: summary 229/229 行など大部分は一致。judgment_rubric v3 の 7 行が教師に無く、教師は article_type の長い定義と「recap は event_date=null」を持つ。seed yaml は v3 と同じ。DB の版は 1 (08-21)、2 (10-26)、3 (12-25)。版 2 の article_type の節は教師に全部ある。版 2 の time_axes は版 3 と同じで、教師には「例外 3 種」の 3 行が無い (2026-12-27)。
- 原因: 教師の行は `s27_transforms.py` で直し、DB の v3 は別の元から保存した。
- 変更: 新 `scripts/check_prompt_parity.py`
  - 引数: `--train <train.jsonl> [--train …] --min-ratio 0.90 [--api http://127.0.0.1:8001]`
  - rubric の本文は `GET /api/v1/prompts/<prompt_id>/blocks` (`src/ui/api/prompt_blocks.py:105`。prompt_id は summarizer / judgment_classifier / article_triage / ground_ach / ground_incremental / ioc_llm_verifier)。取れなければ `--rubric-json <key>=<file>`。
  - 対象と課題の印: summarizer_rubric→[task: summary]、judgment_rubric→[task: judgment]、triage_rubric→[task: triage]、ground_ach_rubric / ground_incremental_rubric→[task: ach]、ioc_llm_verifier_rubric→[task: ioc_verify]。
  - 静的な行 = 本文を改行で分け、strip して 18 字以上、`{`・`{#`・`{%` を含まない行。
  - 一致 = その印を持つ行の user 文のうち `--min-ratio` 以上に含まれる。triage は条件つきの節があるので `--min-ratio` を section 単位で 0.05 にする (引数 `--task-ratio triage=0.05`)。
  - 出力: 課題ごとに「一致/全体」と欠けた行の先頭 40 字。欠けがあるか、対象の行が 0 件なら終了コード 1。
  - `docs/s_switch_retrain.md` §4 の関門に足す。
- judgment の文面: 版 4 を作り、**V13 の腕 B4 が線を満たしたとき (束 4-12) だけ**保存する。article_type の節を教師の文 (長い定義 + 「recap にしないもの」) にし、time_axes に「recap は null」の 1 行、subject_actor は版 3 のまま (教師と一致)。time_axes の「例外 3 種」は教師に無いが、`EVENT_DATE_SOURCE_RULE_ONLY=1` でコードが出所を決めるので**消さない**。これは利用者の承認の後、`PUT /api/v1/prompts/judgment_classifier/blocks` (`prompt_blocks.py:136`、または画面) で保存する。`config/prompts/judgment_rubric.yaml` も同じ文にする。
- データの移行: なし (設定の版が 1 つ増える)
- テスト: `tests/unit/test_prompt_parity_gate.py::test_prompt_parity_gate_fails_on_missing_line` (小さな jsonl と rubric の代役)
- 確認: `uv run python scripts/check_prompt_parity.py --train data/mlx/dataset_s27_rb8_det28c/train.jsonl` が、版 3 では教師に無い 7 行を、版 4 を保存した後は「例外」の 3 行だけを欠けとして出す。どちらの行も許可リストに理由つきで載せる。
- 戻し方: `POST /api/v1/config-history/judgment_rubric/revert` `{"version":3}`。
- 完了の条件: script が切替の手順に入り、文面の判断が記録された。
- 利用者の判断: judgment の版 4 を保存するか。決定: V13 の腕 B4 の結果で決める (合格なら承認を取って保存)。保存しない場合は script の許可リストに理由つきで載せる。
- コミット: `test(prompts): add prompt and teacher parity gate` / `fix(judgment): align the article type definition with the trained text`

## LM-11 S 枠が学習していない step を受け持つ
- 重大度・規模: LOW・S　依存: なし
- 現状: synthesis_detect (意図して印なし)、thin_body_judge、assign_evidence_judge、claim_direction_judge、subject_harm_judge、triage_geo_rescue。本番で効くのは synthesis_detect と thin_body_judge (assign は gemma4 の上書き)。
- 原因: 教師を固めた後に step が増えた。
- 変更:
  1. `src/tools/model_registry.py` に `KNOWN_UNTRAINED: Final[dict[str, str]]` = step 値 → 理由 (上の 6 つ。理由は 1 行)。
  2. 次の教師の台帳に 6 つを載せる (文書のみ)。
- データの移行: なし
- テスト: `tests/unit/test_model_registry.py::test_live_untrained_steps_are_listed_with_reason` — S 枠を使う step のうち、`prefix_for(step, S)` が空のものは `KNOWN_UNTRAINED` にある。テストが別の step を挙げたら、理由を書いて足すか報告する。
- 確認: テストが通る。
- 戻し方: revert。
- 完了の条件: 一覧とテスト。
- 利用者の判断: なし
- コミット: `test(models): list steps served without training`

## LM-12 例外の期限が効かない・文書とディスクが古い・上書きが印を通らない
- 重大度・規模: LOW・S　依存: M8 (spotlight の行は M8 の後が楽)
- 現状: 期限は 2026-12-30 (あと 3 日)、2027-02-15、2027-02-28。日付を比べる CI は無い。AGENTS.md :187-189 は s24ci65 / n19 のまま (`RESIDENT_SLOTS` は s27det28c / n21b_sft)。`~/.ollama/models` 368G。`src/ui/api/spotlight.py:171` は `OllamaClient` を直に作り印を通らない。
- 変更:
  束: 1 は 0-3、2 は 1-8 (RP-10 と同じ直し。`test_docs_facts` が前提にする)、3〜5 は 5-2 (3・4 はコードなので、配備は 5-4 に載せる)。
  1. `tests/unit/test_model_registry.py::test_no_expired_model_exception` — `RESIDENT_EXCEPTIONS` と `RESIDENT_STEP_EXCEPTIONS` の日付 ≥ `date.today()`。
     **注意**: 12-31 から落ちる。先に s23i・gemma4 の上書きの状態を確認し、まだ使うなら期限の延長を利用者が決める。
  2. AGENTS.md :187-189 を「fast/reasoning=`RESIDENT_SLOTS["S"]`、narrative=`RESIDENT_SLOTS["N"]` (値は `src/tools/model_registry.py`)」に直す。モデル名を書かない。`:186` の「コード既定は s24ci65 / n19」も同じ直しに含める (flags FL-03 はここを参照する)。
  3. `spotlight.py:171` の分岐を `build_llm_for_ref(model, Step.PIR_SPOTLIGHT, config)` にする。`build_llm_for_ref` は未登録モデルを拒む。拒否は 400 で返す (今の例外の扱いを確認し、`LLMForbiddenModelError` を捕まえて `HTTPException(400)`)。timeout は step の既定になる。
  4. `file_catalog.py` の `status_synthesis.j2` の説明に「戻し先の写し」を足す (実際に `SYNTHESIS_*` の経路で使われていないことを grep で確認してから)。
  5. モデルの削除は利用者の作業。残すもの: s27det28c、n21b_sft、各枠の戻し先 1 つ (s26r、n20rd)、gemma4:26b、sft:26b、embedding、他の用途 (別テナント) のモデル。`ollama list` を見て 1 つずつ。
- データの移行: なし
- テスト: 上の 1 と `tests/unit/test_spotlight_api.py::test_spotlight_override_applies_task_prefix`
- 確認: `uv run pytest tests/unit`、`du -sh ~/.ollama/models`。
- 戻し方: revert。削除したモデルは作り直しが要る (GGUF の元があるものだけ)。
- 完了の条件: テストと文書の一致。
- 利用者の判断 (決定済み、04 の #3 と #34): 12-30 の上書きは、外せるものは外し (`GET /api/v1/model-tiers` で現値を見て、§2 の切替手順で API から。承認が要る)、外せないものだけ `src/tools/model_registry.py` の日付を 2027-02-15 にする。消すモデルは上の手順 5 のとおり。
- コミット: `test(models): fail on expired model exceptions` / `docs: stop hardcoding builtin model names` / `fix(spotlight): apply task prefix to model override`

## LM-13 来歴を残す 1 か所が無い
- 重大度・規模: MEDIUM・M　依存: なし
- 現状: 記事の要約・判定に版もモデルも残らない。generation_inputs は版の欄が誤り (LM-05) か送っていない文 (LM-06)。
- 原因: 機能ごとに呼び出しの横で記録している。
- 変更: M8 の仕様どおり (包み、2 列、prompt_scope、record_sent)。記事の行への列追加はしない (`llm_usage` の sha と `generation_inputs` で追う。記事 id との結びつきは要るときに別の設計)。
- データの移行: DDL 2 列のみ。backfill なし。
- テスト・確認・戻し方: M8 のとおり。
- 完了の条件: 全 step の行に sha と ref。
- 利用者の判断: なし
- コミット: M8 の 1〜4。

---

## 作業の順
印は [03_procedure.md](../03_procedure.md) §1.4 と同じ: [D] 本番デプロイ、[W] DB 書き込み、[F] 旗・設定・モデル割当の変更、[H] ホストの作業、[G] GPU を使う作業。どれも利用者の承認の後。デプロイは app service 限定・安全な時間帯。束をまたぐ順は [05_worklist.md](../05_worklist.md) (03_procedure §2 と一致) が正。下はこの文書の中の依存の順である。

1. LM-12 の 1 と期限の処理 (期限が 12-30) [F][D]
2. LM-05 [D] — 小さく独立。早いほど誤った記録が減る。
3. LM-01 の測定ログ [D] — 2 日の記録が要るので先に。
4. M8 の移行 1 (来歴の文脈と包み。LM-13) → LM-02 + LM-01b (M8 の 5。`prompt_scope` を使うので 1 の後) [D]
5. M8 の移行 2〜4 (列・prompt_scope・記録。LM-13) [D][W: DDL は起動時] — 起動前に長い取引が無いことを確認。
6. LM-06 [D] — record_sent を使う。
7. LM-01 の判定表の対策 [D][G] — 3 の 2 日後。V18 の表の LM-01 の行を束 3-1 の中で確かめてから入れる。
8. LM-09 の学び直し → M10 の検査とテスト [G: 約 6 分][D]
9. LM-08 [D] — data DA-02 / jobs JB-14 と同じ週に。順はこちらが後でもよい。
10. LM-07 [D] — 5 と 6 の後 (束 3-1)。
11. LM-10 [F: judgment の版 4][W: 版の保存]
12. LM-11、LM-03 [D]、LM-12 の 3〜5 [D][H: モデル削除] (2 は束 1-8 で RP-10 と一緒に)
13. LM-04 は確認だけ。

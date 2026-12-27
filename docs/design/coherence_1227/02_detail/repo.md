# 詳細設計: 文書・規則・テスト・リポジトリ衛生 (repo)

> [全体の整合の立て直し](../README.md) の詳細設計 — 文書・テスト・リポジトリ。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約 (10 行)
- 対象: RP-01〜RP-25 (25 件。23〜25 は 5 巡目で追加。付録 A〜E は全数調査の表)。行番号は main e04164b4 (2026-12-27 確認)。
- 仕組み: M11 (置き換えの完了の定義) と M12 (緑の基準線) を全部書いた。
- main の単体テストは 45 件が本当に失敗し、6 件が環境依存で失敗する。全件の直し方を下の表に書いた。
- 多くは 12-25 の「旗の焼き込み」でテストと script を直さなかったもの。
- 本番の不具合の芽が 2 件 (RP-02 shadow が止める、RP-03 指示文が本番に届かない)。
- 自動の関門は pre-commit・pre-push・CI の 3 段。
- AGENTS.md は節番号 (§1〜§14) を変えずに短くする。
- ブランチの掃除は bundle を作ってから行う (戻せる)。
- ファイルの分割は計画しない。大きさが増えないことだけをテストする。
- 利用者の判断: 7 件 (末尾の一覧)。12-27 にすべて推奨を採用で決定。充足率の監視 2 本が 12-23 から止まっている (RP-23)。
- 束は [03_procedure.md](../03_procedure.md)、順番は [05_worklist.md](../05_worklist.md) に従う (両者は一致させてある)。末尾の「作業の順」は依存の説明。

## M11 置き換えの完了の定義 の仕様
### 目的
置き換えや旗の固定のあとに、古いコード・テスト・文書が残らないようにする。
### 構成
(1) AGENTS.md §7 の確認項目。(2) `tests/unit/gates/` の検査テスト。(3) frontend の 2 検査 (surfaces SF-08・SF-09 が持つ。ここでは作らない)。
### インターフェース
AGENTS.md §7 に次の文をそのまま入れる:

> **置き換えの完了の定義**: 何かを置き換えた・旗を固定した場合、同じ変更 (同じ PR) で次を消す。
> 1. 古い生成側  2. 読み手  3. route  4. client の method  5. prompt ファイル  6. step  7. 文書と運用手順の該当文
> 8. 監視項目  9. `config/runtime_flags.yaml` の行と `docker-compose.yml`・`.env.example` の行
> 10. その記号を使う test と `scripts/`
> 消した名前を `grep -rn "<名前>" src tests scripts config frontend/src docs AGENTS.md` で確かめ、残りが履歴の文書だけであること。
> 残す場合は理由と消す期日を `tests/unit/gates/allow/` に書く。

検査テスト (各テストの例外は `tests/unit/gates/allow/<名前>.txt`。1 行 = `値  # 理由`。使われていない例外の行があれば失敗):

| テスト | 固定する内容 | 今の例外 |
|---|---|---|
| `test_prompts_referenced.py::test_every_prompt_file_is_referenced` | `prompts/**/*.j2` の全ファイル名が `src/`・`config/` の `.py/.yaml`、または別の `.j2` に出る。`src/ui/services/file_catalog.py` の記載は参照に数えない (models LM-07 の条件)。`_persona_local.j2` は除く | `detect_new_v2.j2` (models LM-07 で消すまで) |
| `test_step_call_sites.py::test_every_step_has_a_call_site` | `src/tools/model_tiers.py` の `class Step` の全員について、`model_tiers.py`・`task_prefix.py` 以外の `src/` に `Step.<名前>` がある (ast。docstring は数えない) | `RELEVANCE_JP_CASCADE` (LM-07 で消すまで)、`EMBED`、`VICTIM_RECORD` (教師用) |
| `test_script_imports.py::test_scripts_import_only_existing_names` | `scripts/**/*.py` を ast で読み、`from src.x import y` の module と名前が実在する (import は実行しない) | RP-14 の移動前の壊れた script |
| `test_md_links.py::test_relative_links_resolve` | `git ls-files '*.md'` の相対リンクの先が存在する。`file://` は失敗。`http(s):`・`mailto:`・`#` は対象外 | 0 (直してから有効化) |
| `test_env_names_in_docs.py::test_documented_env_names_are_registered` | AGENTS.md・README.md・docs/deployment.md・docs/mobile-access.md・docs/pir_system.md・`.env.example` の backtick 内または `NAME=` 形の大文字名 (`_` を含む) が、`config/runtime_flags.yaml` の name (`FLAG_NAMES`)・`AppConfig` の field 名・compose の key・host/テスト専用の一覧 (理由つき。`KUEBIKO_PG_TESTS` を含む)・例外のどれかにある | 実装時の初回出力のうち、旗でない定数名 (例 `PUBLIC_GET_ALLOWLIST`)。消えた旗名は例外にせず文書から消す |
| `test_docs_facts.py::test_agents_md_has_no_model_names_or_missing_symbols` (RP-10) | AGENTS.md に `kuebiko-sft:` が無い。backtick 内の `_ALLOWLIST`/`_PATHS`/`_DENYLIST` で終わる大文字名が `src/` に実在する (surfaces SF-23 の確認を含む) | 0 |

対象外の文書: `docs/changelog_flags.md`・`docs/handoff/`・`docs/research/`・`docs/replay_prereg/`・`docs/design/` (履歴)。

今回の削除の一覧 (本台帳の分):
- `src/eventnews/tail_gate.py` の `MAX_RESAMPLES` (根拠: `grep -rn "MAX_RESAMPLES" src` は spotlight 側の別定数と定義だけ)。
- 参照: flags FL-02 の項目 10 (消えた旗名を設定する script)、flags の orphan module の節、surfaces SF-09、jobs JB-13、data DA-02。削除の手順は各台帳が持つ。
### 既存からの移行の順
3 と 4 と `test_docs_facts` は束 1-8 (RP-10・RP-15・RP-24 の確認が使う)、残りは束 2-7。
1. `test: add gate for script imports` (RP-01 の script 2 件を直したあと)
2. `test: add prompt and step reference gates`
3. `docs: fix broken relative links` → `test: add markdown link gate`
4. `docs: drop removed flag names` (flags 台帳の後) → `test: add env name gate`
5. `docs: add definition of done for replacements`
### テスト
上の表。実行は合計 10 秒以内を目標 (ファイル読みと ast だけ)。
### 戻し方
各コミットを revert。
### この仕組みで構造的に解決する項目
RP-01 (再発)、RP-10 (旗名)、RP-12、RP-15 (リンク)。

## M12 緑の基準線と規律 の仕様
### 目的
main を常に緑にし、赤いまま気づかない状態をなくす。
### 構成
テストの隔離、失敗の修正、mypy/ruff、hook、CI、AGENTS.md の再構成、掃除、ratchet。

### インターフェース 1: テストの隔離 (`tests/conftest.py` に autouse fixture を 3 つ足す)
1. `_block_network`: `socket.getaddrinfo` を置き換える。host が `localhost`/`127.0.0.1`/`::1` なら元を呼び、それ以外は `[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 0))]` を返す (`url_guard` の検査は通る)。`socket.socket.connect`/`connect_ex` を置き換え、AF_INET/AF_INET6 で loopback 以外、または port が 11434・5432・5433・8001・8002・8010 なら `ConnectionRefusedError("network blocked in unit tests")`。AF_UNIX は元を呼ぶ。marker `pg` の付いた test では何もしない。`tests/unit/test_url_guard.py` は自分で `getaddrinfo` を patch するので影響しない。
2. `_isolate_dotenv`: `monkeypatch.setitem(AppConfig.model_config, "env_file", None)` と `monkeypatch.delenv("DATABASE_URL", raising=False)`。例外: `tests/unit/test_ui_app.py` の `client` fixture は `monkeypatch.chdir(project)` の直後に `monkeypatch.setitem(AppConfig.model_config, "env_file", ".env")` を足す (一時 project の .env を読み直す test があるため。試行 73 passed)。
3. `_isolate_data_dir`: `monkeypatch.setattr(RunHistoryRepository.__init__, "__defaults__", (tmp_path / "run_history.db",))`。`src/ui/services/{jp_ci_board,situation}.py` の `DEFAULT_DB_PATH` と `src/storage/records.py` の `DEFAULT_DB_PATH` も同じ値に置き換える。`tests/unit/test_eval_assets.py` は出力先に `tmp_path` を渡す。
`pyproject.toml` `[tool.pytest.ini_options]` に `markers = ["pg: needs a docker postgres"]` を足す。`tests/unit/test_fill_rate_audit_sql_pg.py` に `pytestmark = [pytest.mark.pg, pytest.mark.skipif(os.environ.get("KUEBIKO_PG_TESTS") != "1", reason="set KUEBIKO_PG_TESTS=1")]`。
遮断のもとで関係する test file を 1 本ずつ流し、全部通った (2026-12-27、scratch。test_ui_app は上の 1 行が要る)。fixture は型注釈を付けて書く (`def _block_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None` の形)。fixture が使う import は `tests/conftest.py` の先頭に置く (途中に置くと ruff E402/I001)。
注意: `test_ollama`・`test_llm` 系が loopback 11434 に頼っていた場合も遮断で表に出る。出たら fake client に替える。

同じ `tests/conftest.py` に flags M1 も autouse fixture (`SHADOW_EVENT_SINK=0`) を足す。本節が先。

### インターフェース 2: 失敗 51 件 (1 件 1 行)
原因の型: B=旗の焼き込みでテストを直していない / S=同じく script / C=コードの不具合 / P=指示文の不整合 / E=git 管理外の data に依存。

| test (tests/unit/) | 原因 | 直し方 |
|---|---|---|
| `test_attack_techniques.py::test_limit_techniques_keeps_ics_and_mobile_ids_with_merged_catalog` | B 6a2245fa | 153-155 行の呼び出しから `mode="on", ` を消す |
| `test_body_translate_backlog.py::test_backlog_partial_saves_progress_and_next_cycle_resumes` | B 392fa4ae | `long_body` の `"b" * 4000` を `"bravo port. " * 333` にする (試行で 12 件成功) |
| `test_build_sft_teacher_victim_record.py::test_adopt_builds_row_with_marker_and_exact_prompt` | E | module の先頭で `data/eval/per_org_gold_1212/instruction_v5.txt` が無ければ、この 5 件に `skipif(reason="needs local data/eval")` |
| `test_build_sft_teacher_victim_record.py::test_completion_is_deterministic_json` | E | module の先頭で `data/eval/per_org_gold_1212/instruction_v5.txt` が無ければ、この 5 件に `skipif(reason="needs local data/eval")` |
| `test_build_sft_teacher_victim_record.py::test_empty_subject_record_is_adopted` | E | module の先頭で `data/eval/per_org_gold_1212/instruction_v5.txt` が無ければ、この 5 件に `skipif(reason="needs local data/eval")` |
| `test_build_sft_teacher_victim_record.py::test_non_subject_name_missing_drops_row_only` | E | module の先頭で `data/eval/per_org_gold_1212/instruction_v5.txt` が無ければ、この 5 件に `skipif(reason="needs local data/eval")` |
| `test_build_sft_teacher_victim_record.py::test_unverbatim_count_is_nulled_not_excluded` | E | module の先頭で `data/eval/per_org_gold_1212/instruction_v5.txt` が無ければ、この 5 件に `skipif(reason="needs local data/eval")` |
| `test_db_atomic.py::TestGroupFailureIsolation::test_one_failing_group_does_not_stop_others_or_regeneration` | B 3548b351 | `monkeypatch.setattr("src.ui.services.one_path_live.plan_or_legacy", _keep)` (`async def _keep(repo, plan): return plan`) (試行成功) |
| `test_dedup_judge.py::test_cluster_skip_flag_off_keeps_hard_and_passes_cluster_and_intra_cluster` | B 90a8d2b8 | test 内の `class _Repo` に `def get_seen_url(self, url_hash): return None` (試行成功) |
| `test_detect_decompose.py::TestWiring::test_a_failing_claim_id_does_not_break_the_run` | B 0bd6ead7 | `class TestWiring` の `store.load_situations()` の結果から `r.kind != "standing"` だけを使う (42 件成功) |
| `test_detect_decompose.py::TestWiring::test_a_failing_record_does_not_break_the_run` | B 0bd6ead7 | `class TestWiring` の `store.load_situations()` の結果から `r.kind != "standing"` だけを使う (42 件成功) |
| `test_detect_decompose.py::TestWiring::test_on_falls_back_to_the_llm_detect_when_the_decompose_fails` | B 0bd6ead7 | `class TestWiring` の `store.load_situations()` の結果から `r.kind != "standing"` だけを使う (42 件成功) |
| `test_detect_decompose.py::TestWiring::test_on_opens_the_decomposed_claim_and_skips_the_llm_detect` | B 0bd6ead7 | `class TestWiring` の `store.load_situations()` の結果から `r.kind != "standing"` だけを使う (42 件成功) |
| `test_detect_decompose.py::TestWiring::test_on_without_ml_scores_falls_back_to_the_llm_detect` | B 0bd6ead7 | `class TestWiring` の `store.load_situations()` の結果から `r.kind != "standing"` だけを使う (42 件成功) |
| `test_discord_brief.py::test_flag[-True]` | B 20b577be | この test 関数を消す (旗は無い) |
| `test_discord_brief.py::test_flag[0-False]` | B 20b577be | この test 関数を消す (旗は無い) |
| `test_discord_brief.py::test_flag[1-True]` | B 20b577be | この test 関数を消す (旗は無い) |
| `test_discord_brief.py::test_runner_evening_short_line_uses_prior_morning_headline` | B 20b577be | `monkeypatch.delenv(db.ENV_FLAG, ...)` の行を消す |
| `test_discord_brief.py::test_runner_uses_legacy_when_flag_off` | B 20b577be | この test 関数を消す (旗は無い) |
| `test_event_date_precision.py::test_precision_from_raw_string[2026-03-01-occurred-unknown]` | B 90a8d2b8 | 21 行の期待値 `"unknown"` を `"day"` (試行成功) |
| `test_eventnews_generator.py::TestGenerateDraft::test_generate_draft_returns_llm_structured_output` | B 01a00bb6 | `monkeypatch.setattr("src.eventnews.anchored_generator.generate_anchored_draft", fake)`。fake は draft を返す async 関数。`schema is EventNewsDraft` の確認と `result is draft` を「`result.headline == "h"` と fake が 1 回呼ばれた」にする (未試行) 同じ test の古い行 `assert "[1]" in fake.calls[0]` も消す。 (試行成功) |
| `test_eventnews_hourly.py::test_frequency_cap_denominator_covers_the_window` | B 286253bc | `normalized = join_entity_key("victim_org", "Common Corp.")[1]` (`from src.eventnews.grouping import join_entity_key`) (試行成功) |
| `test_eventnews_list_dedup.py::TestGenerateDraftWiring::test_clean_draft_passes_through_unchanged` | B 01a00bb6 | `TestGenerateDraftWiring` を消し、同じ 2 挙動を `dedup_draft(draft)` の直接呼び出しの test にする (未試行) |
| `test_eventnews_list_dedup.py::TestGenerateDraftWiring::test_looped_unknowns_are_collapsed` | B 01a00bb6 | `TestGenerateDraftWiring` を消し、同じ 2 挙動を `dedup_draft(draft)` の直接呼び出しの test にする (未試行) 使わなくなる import (asyncio, cast, generate_draft, LLMClient) も消す。新しい class 名は `TestDedupDraftContract`、呼び方は `dedup_draft(draft) -> (result, removed)`。 (試行成功) |
| `test_eventnews_tail_gate.py::test_all_empty_tail_is_resampled_and_best_taken` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_eventnews_tail_gate.py::test_limit_reached_keeps_draft_and_passes_through` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_eventnews_tail_gate.py::test_non_empty_tail_is_not_resampled` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_eventnews_tail_gate.py::test_truncated_draft_skips_resampling` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_gate_branch_provenance_allowed_multi.py` | E | `data/mlx/s27_teacher/gate_branch/sft_quality_gate.py` が無ければ `pytest.skip(..., allow_module_level=True)` |
| `test_gpu_b_detect_runtime.py::test_raising_arm_is_recorded_as_failure_not_empty_success` | S a35049da | `scripts/gpu_window/detect_arms.py`: 233 行の import を `decide_detect` だけにし、254-256 行の `if arm.name == "current":` の塊を消す (試行成功) |
| `test_gpu_b_detect_runtime.py::test_timeout_is_recorded_as_failure` | S a35049da | `scripts/gpu_window/detect_arms.py`: 233 行の import を `decide_detect` だけにし、254-256 行の `if arm.name == "current":` の塊を消す (試行成功) |
| `test_graph_edge_records.py::test_daily_job_is_noop_when_flag_off` | B 3d68c2db | `test_daily_job_is_noop_when_flag_off` を消し、もう 1 件の `setenv(graph_edges_daily.FLAG, "1")` を消す (試行成功) |
| `test_graph_edge_records.py::test_daily_job_writes_and_rerun_replaces` | B 3d68c2db | `test_daily_job_is_noop_when_flag_off` を消し、もう 1 件の `setenv(graph_edges_daily.FLAG, "1")` を消す (試行成功) |
| `test_grok_link_arms.py::test_run_step_disables_local_usage_before_anything_else` | S 3d68c2db | `scripts/gpu_window/grok_link_arms.py`: 515 行の import を消し、580 行の値を `"on"` にする (試行成功)。448-449 行の import 名も M11 の script 検査で確かめる |
| `test_grounded_blocks.py::TestGolden::test_seed_composition_is_byte_identical_to_legacy[ground_incremental]` | P 5952400d | RP-03 の変更 (.j2 の hunk を戻す) |
| `test_identity_dedup.py::TestCheckVictimOrgDuplicate::test_different_org_is_not_skipped` | B 07f1ae72 | 2 件目の組織名を `"Globex"` にする (法人格の違いは同じ組織に畳むのが今の規則) (未試行) |
| `test_identity_dedup.py::TestCheckVictimOrgDuplicate::test_match_within_24h_is_skipped[breach]` | B 07f1ae72 | `assert "Acme Corp" in ...` を `assert "org=acme" in ...` にする (未試行) |
| `test_identity_dedup.py::TestCheckVictimOrgDuplicate::test_match_within_24h_is_skipped[incident]` | B 07f1ae72 | `assert "Acme Corp" in ...` を `assert "org=acme" in ...` にする (未試行) |
| `test_identity_dedup.py::TestCheckVictimOrgDuplicate::test_prior_that_is_itself_a_duplicate_points_to_root` | B 07f1ae72 | 配信されていない先行記事は抑止しない規則に合わせ、`assert result is None` にする。配信済みの根記事がある場合の test を 1 件足す (未試行) |
| `test_llm_digest.py::TestGenerateDigestCoverage::test_falls_back_to_a_list_when_no_section_survives` | B 01a00bb6 | patch 先を `_generate_point_sections` にし、fake の署名の末尾に `**_: Any` (9 件成功) |
| `test_llm_digest.py::TestGenerateDigestCoverage::test_full_coverage_does_not_rewrite` | B 01a00bb6 | patch 先を `_generate_point_sections` にし、fake の署名の末尾に `**_: Any` (9 件成功) |
| `test_llm_digest.py::TestGenerateDigestCoverage::test_keeps_the_first_output_when_the_rewrite_regresses` | B 01a00bb6 | patch 先を `_generate_point_sections` にし、fake の署名の末尾に `**_: Any` (9 件成功) |
| `test_llm_digest.py::TestGenerateDigestCoverage::test_missing_article_triggers_one_rewrite_naming_it` | B 01a00bb6 | patch 先を `_generate_point_sections` にし、fake の署名の末尾に `**_: Any` (9 件成功) |
| `test_llm_digest.py::TestGenerateDigestCoverage::test_rewrite_prompt_shows_the_previous_output` | B 01a00bb6 | patch 先を `_generate_point_sections` にし、fake の署名の末尾に `**_: Any` (9 件成功) |
| `test_main.py::TestGeoRescueAnalysisOnly::test_rescued_article_is_not_posted_in_analysis_mode[analysis]` | B 7aad3009 | `monkeypatch.setattr("src.pipeline.geo_rescue_v2.geo_cue_reasons", lambda *a, **k: ("theater:test",))` (試行成功。v2 の関門は常時 ON で、fixture の記事に地理の手掛かりが無い) |
| `test_main.py::TestGeoRescueAnalysisOnly::test_rescued_article_is_not_posted_in_analysis_mode[deliver]` | B 7aad3009 | `monkeypatch.setattr("src.pipeline.geo_rescue_v2.geo_cue_reasons", lambda *a, **k: ("theater:test",))` (試行成功。v2 の関門は常時 ON で、fixture の記事に地理の手掛かりが無い) |
| `test_s27_structural_gates.py::TestDetectNonclaimGate::test_skips_only_when_all_members_none_and_mode_one` | C a35049da | RP-02 のコード修正。テストは変えない |
| `test_stix_from_briefing.py::TestPipelineAttachesStix::test_publish_loop_passes_attachments_when_iocs_present` | B 24c00757 | 2 つの `class _Cfg` に `ollama_base_url = "http://127.0.0.1:9"` (23 件成功) |
| `test_stix_from_briefing.py::TestPipelineAttachesStix::test_publish_loop_skips_attachments_when_no_iocs` | B 24c00757 | 2 つの `class _Cfg` に `ollama_base_url = "http://127.0.0.1:9"` (23 件成功) |
| `test_synthesis_cot_notes.py::TestRenderSections::test_uses_cot_schema_always` | B 01a00bb6 | `render_sections` の代わりに `render._llm_sections(llm, plan, est, cot=True)` を呼ぶ (`plan = build_render_plan(..., cot_notes=True)`) (試行成功) |
| `test_synthesis_render.py::test_render_record_builds_valid_record` | B 01a00bb6 | `_FakeLLM.generate_structured` が `slot_render.WireJudgmentClauses(headline_clause=...)` を返す。`"偽造USB" in rec.headline` を `"USB" in rec.headline` にする (最後の assert は未再実行) |

skip 33 件は理由つきの skip として残す (sklearn/scipy/torch が無い、`data/mlx`・STIX schema が無い)。
順は本表 (RP-01) が先で、下の項目は緑になった後に同じテストをもう一度変える: models LM-05 (`test_eventnews_hourly`)、data DA-05 (`test_main.py::TestTriageShadowDeferred` を削除、`detect_arms.py` の patch を削除)、analysis AN-01 (`test_identity_dedup`)・AN-09 (`test_synthesis_render`)、surfaces SF-24/25 (`test_stix_*`・`test_discord_brief`)、flags FL-08 の削除と M1 (旗を読むテスト全般)。FL-13 (M1 の 6) はコードの既定を変えるので落ちるテストが増える。どれかは未実行で未確定 (flags M1 の手順で直す)。

frontend: `ThreatSituationPage.test.tsx` は負荷時だけ 5000ms を超える。`frontend/vite.config.ts` の `test` に `testTimeout: 15000`。

### インターフェース 3: mypy と ruff (直す順)
次の順で直すと `mypy src/ tests/` が `Success` (1477 files) になる (2026-12-27 に scratch で確認)。
1. 失敗テストの修正で消える分 (`mode`・`FLAG`・`ENV_FLAG`)。
2. 定義元から import: `test_merge_cannot_link` の `one_path_live` は `src.ui.services`、`test_ua_health` の `format_firefox_ua` は `src.tools.user_agent`、`test_eventnews_version_monotonic` の `GateResult` は `src.eventnews.models`。
3. 型: `test_dedup_judge` の `_art` の `source_type=` を消す。`test_data_processing_guards` は `BriefingMessage(...)` の 2 呼び出しの `url=` だけを消す (`Article(...)` の `url=` は残す)。`test_stateful_ledger` の `ClusterClaimWire` の `article_ids=["a-new"]` 4 つを消す。`test_vuln_actor_links` は `adversaries=dict(adv)`。`test_actor_threat` の fake_compute は `db_path: Path = DEFAULT_DB_PATH` (`src.storage.records`)・戻り値 `-> object`・`monkeypatch: pytest.MonkeyPatch`・`import pytest`。`test_pir_api_options` は注釈と `import pytest`。`test_content_extractor` は `_body(*posts: dict[str, object])`。`test_wp_json_feed` は `assert list(results) == [True, True, True]`。
4. src: `app.py` の warmup は `warmups: tuple[tuple[str, Callable[[], object]], ...] = (...)` にしてから `for label, fn in warmups:`。`content_extractor.py:634` と `test_denied_body_grounding.py:139` の不要な ignore を消す。`fill_rate_audit.py:168,310` は **RP-23 の形で直す** (tuple を渡さない)。
5. `pyproject.toml` の override: `torch`・`torch.*`・`train_dpo`・`sft_gate_guard` を足し、adjudication_cache, b5_opus_confirm, detect_attest, detect_closure, detect_judge, detect_r18 を消す。
ruff: `uv run ruff format src tests`、`uv run ruff check --fix src tests` の後、残る E501 2 行 (`nvd_client.py:321`、`public_news.py:115`) を手で折る。`scripts/` は関門の対象外 (RP-14 の移動後に見直す)。
使っていない依存を消す: `plotly.js-basic-dist-min`, `react-plotly.js`, `@types/react-plotly.js` (npm)、`pyvis`, `plotly` (`uv remove`)。src・scripts・tests・frontend に参照なし。npm 3 つを外して tsc と vite build が通ることを確認した。vitest は `test: { testTimeout: 15000 }` を足して 393 passed。

### インターフェース 4: hook と CI
`scripts/githooks/pre-commit` (実行権限つき。内容):
1. `#!/bin/sh`、`set -eu`、リポジトリの root へ cd。
2. `files=$(git diff --cached --name-only --diff-filter=ACMR -- 'src/*.py' 'tests/*.py')`。空でなければ `uv run ruff check $files` と `uv run ruff format --check $files`。
3. `uv run pytest tests/unit/gates -q -p no:cacheprovider` (目標 30 秒以内)。
`scripts/githooks/pre-push`:
1. 標準入力の各行の remote ref が `refs/heads/backup/*` なら「backup は push しない」と出して exit 1。
2. `bash scripts/check_unpushed_private_terms.sh` と `bash scripts/check_unpushed_private_terms.sh --tree` (RP-16)。
3. `uv run ruff check src tests`、`uv run ruff format --check src tests`、`uv run mypy src/ tests/`、`uv run pytest tests/unit -q` (今は約 13 分)。
4. `git diff --name-only origin/main...HEAD` に `frontend/` があれば `cd frontend && npx tsc --noEmit && npx vitest run && npm run --if-present test:dead` (`test:dead` は surfaces SF-09 が足す。それより前は飛ばす)。
有効化 (ホストの変更・利用者の承認): `git config core.hooksPath scripts/githooks`。worktree で共有される。このフォルダの無い古いブランチでは hook は動かない。
`.github/workflows/ci.yml`:
- `on: push (branches: [main]), pull_request`。`permissions: contents: read`。secret は使わない。
- job `python` (ubuntu-latest, timeout 30 分): checkout → `astral-sh/setup-uv` (python 3.12) → `uv sync --frozen` → ruff check → ruff format --check → `mypy src/ tests/` → `pytest tests/unit -q`。`data/` は無いので E の test は skip になる。
- job `frontend`: checkout → setup-node 22 → `npm ci` → `npx tsc --noEmit` → `npx vitest run` → `npm run --if-present test:dead`。
- action は commit SHA で固定する。
カバレッジの下限は今回は入れない (現値を測っていないため)。

### インターフェース 5: AGENTS.md の再構成
**節番号 §1〜§14 は変えない** (コードのコメントが「§N」で参照する)。目標 350 行以下。移す先は `docs/history/agents_md_1227.md` (消さない)。

| 節 | 残すもの | 移すもの |
|---|---|---|
| §1 | 目的・利用者・稼働環境・公開範囲・情報源 3 つ | - |
| §2 | 今の構成 (compose の 6 service、React、PostgreSQL)、パッケージ表 (1 行ずつ)、モデル割当の SSoT と切替手順 | 古い図・tree・Phase 5B・設計時の割当 |
| §3 | 全部 + M12 の hook と gates | e2e の階層の記述 (無い) |
| §4 | 全部 | 改訂前の旧原則の引用 |
| §5 | README の構成図への参照だけ | tree |
| §6 | 「現在は統合再設計の段階」1 行 | 表と完了条件 |
| §7 | 規則 (テスト同梱・3 点セット・事象時刻・安全なデプロイ帯・旗の registry・置き換えの完了の定義・新しい規則) | 経緯の説明 |
| §8 | 使っているものだけ | - |
| §9 | 全部 (訂正して) | - |
| §10 | 結論 1 行ずつ | 理由の長文 |
| §11 | 「読む面と書く面を分ける」・`nav.ts` が SSoT | 画面の一覧と旧 HTMX |
| §12 | 規則全部 (訂正して) | 事故の経緯 |
| §13 | 設計原則 5 行と docs/pir_system.md への参照、FL-02 の置き換え後の rollback の文 | 件数・一覧 |
| §14 | 全部 | - |

誤りの行ごとの訂正:
| 行 | 訂正後の文 |
|---|---|
| 14,34,543 | 「収集と速報は毎時。定時のまとめは朝夕 (時刻の SSoT は DB の job 定義)」 |
| 55-57 | 一覧に `src/ops/`・`src/semantic_gates/`・`src/local_overlay.py` を足す |
| 187-193 | 「コード既定は `src/tools/model_registry.py` の `RESIDENT_SLOTS` (S 枠・N 枠) から導く。モデル名はここに書かない。現値は `GET /api/v1/model-tiers`」(models LM-12 と同じ直し。§2 冒頭の「現在の割当」の要約のモデル名も消す) |
| 229,232-233,326-329（12-27 再計算） | 「`tests/unit/` のみ。pg の test は `KUEBIKO_PG_TESTS=1`」 |
| 343,379,593 | 「編集は DB の版保存か atomic write + `.bak`。git commit はしない」 |
| 487 | `.env.example` の名前 (ALERT/BRIEF/WATCH/OPS/JAPAN_WATCH) に合わせる |
| 537 | 「アプリはローカル常駐。公開サイトの静的配信だけ Cloudflare Pages」 |
| 540-542 | LaunchAgent の例外 = bridge・mirror・公開サイト・週次裁定・watchdog (`scripts/install_*launchagent.sh`) |
| 560,624 | 「UI は React SPA (`frontend/`)」 |
| 594-598 | 削除 (画面の構成は `nav.ts`・`ConfigPage.tsx` が SSoT) |
| 633 | 「run_logs の保持は `RUN_LOGS_RETENTION_DAYS` (既定 30 日)。日次の衛生バッチで purge」(data DA-13 と同じ直し) |
| 691 と denylist の 6 行 (180,257,261,573,694,731 のうち read 公開の文) | 「匿名の GET は `PUBLIC_GET_ALLOWLIST` にある path だけ (default-deny、`src/ui/read_only_policy.py`)。匿名に出すものだけ allowlist に足す。足さなければ認証が要る」(surfaces SF-23 と同じ直し。旧い名前は本文に書かない — M11 のテストが落ちる) (モデル禁止の denylist の行は変えない)。同じ誤りが `read_only_policy.py:6`・`app.py:893`・`api/{prompt_rubric,grok_tasks,prompt_blocks,pages,db_pool}.py` のコメントにあるので同じコミットで直す |
| 743 | 「日次の死活通知は ops チャンネル」 |
| 765,819-824,832 | 件数と PIR id の一覧を消し「`GET /api/v1/pir` で確認」 |
| 799-804 | flags FL-02 の置き換え文を使う (ここでは書かない) |

新しく入れる規則 (§7):
- jobs JB-01 の段落 (「本番コンテナ (kuebiko) を `docker stop` / `docker compose stop` しない。…」) をそのまま入れる。host の同じ規則もこの 1 か所。§14 には「停止とデプロイの規則は §7」の 1 行だけ。※ `prod_pause.sh` と `deploy_app.sh` ができるまでは入れない (JB-01 が先に入れる場合は script の名前を除く)。
- 置き換えの完了の定義 (M11)。
- 「main に入れる前に pre-push の検査を通す。失敗するテストを残して commit しない。」

#### 他の文書が求める文言

再構成 (RP-10・RP-11) の前に入った変更は残す。再構成の後に入る項目は、行番号ではなく同じ節番号 (§N) に書く。

| 求める項目 | 節 | 文言 (正の場所) |
|---|---|---|
| flags FL-02 | §13 | 統合の表の triage の fallback の欄と「緊急 rollback」の節を FL-02 の文に置き換える。新しい rollback の文は §13 に残す (下の表の「旧 rollback」は移さない) |
| flags FL-03 / models LM-12 | §2 | モデル割当の段落: 上の訂正表 187-193 の文。`MODEL_TIERS_CONFIG_DB=0` の記述は残る (FL-03 が container に渡す) |
| models LM-12 | §2 | 同上 (モデル名を書かない) |
| data DA-24 | §7 | 「事象のメンバー行と `merged_into` を書き換える操作は `ui/services/eventnews_merge_undo.py` と `scripts/retro_split_events.py` だけを通す」 |
| data DA-13 | §11 | 上の訂正表 633 の文。§11 の「画面の一覧」を移すときもこの 1 文は残す |
| jobs M3 | §7 | 「新しい見張りは heartbeat の文字列を足さない。`src/ops/findings.py` の Monitor として key・重要度・条件・直し方を書いて登録する。」 |
| jobs JB-01 / host M4 | §7・§14 | JB-01 の段落 (§7)。§14 は 1 行の参照 |
| host HO-01 (M5) | §7 | 控えの説明に「外部の写しは `scripts/offsite_backup.sh`」を足す |
| host HO-02 | §2 切替手順 9 | 「戻し先より古いモデルは `ollama rm` する (必須)」 |
| host HO-14 | §7 | 「安全なデプロイ帯」の手順を `scripts/deploy_app.sh` に置き換える |
| surfaces SF-03 | §2・§12 | 「緊急の戻しは遠隔からも使える」と「遠隔 write」の項を「遠隔から書けるのはジョブの即時実行・分析チャット・翻訳の 3 つ」に置き換える |
| surfaces SF-23 | §12 | 上の訂正表 691 の文 |
| repo M11 | §7 | 置き換えの完了の定義 |
| repo M12 | §3・§7・§14 | hook と gates、「main に入れる前に pre-push の検査を通す」。§14 の検証コマンドは `ruff check src tests`・`mypy src/ tests/`・`pytest tests/unit` |
| repo RP-18 / RP-22 | §14 | 使い捨ての script は `data/scratch/`。引き継ぎに `docs/open_decisions.md` を足す |

data の「引用や理由を画面に出す」場合は §7 の 3 点の規約に従うだけで、文の追加は無い。

### インターフェース 6: ratchet
`tests/unit/gates/baseline.json`: `{"files_over_800": {"src/…": 行数}, "getsource_uses": 62, "agents_md_lines": 857}`。
`test_size_ratchet.py::test_no_new_or_grown_oversize_files` — `src/**/*.py`・`frontend/src/**/*.{ts,tsx}` (test 除く) で 800 行超のファイルは baseline にあり、行数が baseline 以下。
`test_size_ratchet.py::test_getsource_uses_do_not_grow` — `tests/` の `inspect.getsource` の数が baseline 以下。
`test_size_ratchet.py::test_agents_md_line_limit` — 再構成後は 350。
`test_tracked_hygiene.py::test_no_home_directory_paths` — 追跡ファイルに `"/" + "Users/" + <名前>` の形が無い (正規表現 `/Users/[a-z][\w.-]*/`。test 自身の fixture は例外に書く)。
分割の計画は立てない。

### 既存からの移行の順
1. `test: isolate unit tests from network, dotenv and data`
2. `test: skip tests that need local data`
3. `test: align tests with baked flag paths` / `fix(scripts): drop removed symbols from gpu window scripts`
4. `fix(detect): keep non-claim marks record-only in shadow` / `fix(prompts): restore ground_incremental seed parity`
5. `chore: fix mypy errors` / `style: apply ruff format` / `chore: remove unused dependencies`
6. `ci: add git hooks and workflow`
7. `test: add ratchet and hygiene gates` (AGENTS.md の行数の上限だけは束 1-8 の RP-11 で足す。残りは束 5-4 の RP-19)
8. `docs: restructure AGENTS.md`
9. ブランチ掃除 (commit なし)
### テスト
`uv run pytest tests/unit` が失敗 0・error 0。clean clone (data/ と .env なし) でも同じ。
### 戻し方
各コミットを revert。hook は `git config --unset core.hooksPath`。
### この仕組みで構造的に解決する項目
RP-01, 04, 05, 06, 07, 08, 09, 10, 11, 19, 20, 21。

## RP-01 main のテストが赤い
- 重大度・規模: HIGH・M　依存: M12 の隔離
- 現状: 45 件が失敗 (12-27、e04164b4)。
- 原因: 12-25 の旗の焼き込みで、テストを流さなかった。
- 変更: M12 の表のとおり直す。
- データの移行: なし
- テスト: 上の表の test
- 確認: `uv run pytest tests/unit` → `0 failed`
- 戻し方: revert
- 完了の条件: 失敗 0
- 利用者の判断: なし
- コミット: `test: align tests with baked flag paths`, `fix(scripts): drop removed symbols from gpu window scripts`

## RP-02 DETECT_NONCLAIM_GATE=shadow が塊を飛ばす
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `src/assessment/detect_decompose.py` `decompose_candidates` (~265-283 行) が非主張の印を `preflags` に入れ、`_write_one` が印のある塊を飛ばす。本番は旗が未設定で影響なし (12-27)。
- 原因: a35049da で writer の関門が常時 ON になり、記録用の印も理由に数えるようになった。
- 変更: 1. `_write_one` の skip 判定と `violations`・`salvaged` の判定には `fidelity` から `_NONCLAIM_REASON` を除いた組を使う。2. `ClusterOutcome.fidelity` には今までどおり全部を残す (skip する場合の reason にも印を入れない)。mode `1` の早い skip は変えない。
- データの移行: なし
- テスト: `tests/unit/test_s27_structural_gates.py::TestDetectNonclaimGate::test_skips_only_when_all_members_none_and_mode_one` — shadow は open で印が残る
- 確認: 同 test が成功
- 戻し方: revert
- 完了の条件: 成功
- 利用者の判断: なし
- コミット: `fix(detect): keep non-claim marks record-only in shadow`

## RP-03 常設の問いの指示が本番の prompt に届かない
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: 本番は `ground_incremental_skeleton.j2` + DB の rubric v7 を合成する (`passes.py::_render`)。5952400d は旧 `.j2` だけを直した (12-27)。
- 原因: 合成の経路と旧 `.j2` が 2 つある。
- 変更: 1. `prompts/synthesis/ground_incremental.j2` の `4) 拡大判定` を `{% if question … %}` の無い元の 2 行に戻す (`git show 5952400d -- <file>` の逆)。挙動は変わらない: `stateful.py` (~859 行) は常設の問いで `scope_expanded` を使わない。
- データの移行: なし
- テスト: `tests/unit/test_grounded_blocks.py::TestGolden::…[ground_incremental]`
- 確認: 同 test が成功
- 戻し方: revert
- 完了の条件: 成功
- 利用者の判断: hunk を戻す (12-27 に推奨を採用)。DB の版は作らない
- コミット: `fix(prompts): restore ground_incremental seed parity`

## RP-04 自動の関門が無い
- 重大度・規模: HIGH・M　依存: RP-01, 05-08
- 現状: `.github/`・git hook が無い。
- 原因: 手で流す決まりだけだった。
- 変更: M12 のインターフェース 4。
- データの移行: なし
- テスト: `tests/unit/gates/`
- 確認: わざと失敗する test を stage して commit が止まる
- 戻し方: `git config --unset core.hooksPath`、workflow を削除
- 完了の条件: hook 有効・CI 成功
- 利用者の判断: CI を有効にする (12-27 に推奨を採用)。hook の有効化と push は実行の時に承認を取る
- コミット: `ci: add git hooks and workflow`

## RP-05 テストが外部と通信する
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: 非 loopback を遮断すると 42 件が追加で失敗 (DNS)。discord.com への GET、Anthropic と bridge の名前解決あり。
- 原因: 遮断が無い。
- 変更: M12 インターフェース 1 の `_block_network`。
- データの移行: なし
- テスト: `tests/unit/gates/test_network_block.py::test_external_connect_is_refused` — 93.184.216.34:443 への connect が `ConnectionRefusedError`
- 確認: 遮断のもとで全件成功
- 戻し方: revert
- 完了の条件: 外への接続 0
- 利用者の判断: なし
- コミット: `test: isolate unit tests from network, dotenv and data`

## RP-06 テストが git 管理外の data に依存
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: 5 件失敗 + 収集 error 1。
- 原因: fixture を data/ に置いた。
- 変更: M12 の表の E の 6 行 (2 ファイル)（12-27 再計算）。
- データの移行: なし
- テスト: 同左
- 確認: clean clone で error 0
- 戻し方: revert
- 完了の条件: error 0
- 利用者の判断: なし (fixture を追跡する案は、教師の文面が公開されるので採らない)
- コミット: `test: skip tests that need local data`

## RP-07 mypy 33 件
- 重大度・規模: MEDIUM・S　依存: RP-01
- 現状: 20 ファイル。
- 原因: 型検査を流していない。
- 変更: M12 インターフェース 3。
- データの移行: なし
- テスト: —
- 確認: `uv run mypy src/ tests/` → `Success`
- 戻し方: revert
- 完了の条件: 0 件
- 利用者の判断: なし
- コミット: `chore: fix mypy errors`

## RP-08 ruff と format の残り
- 重大度・規模: LOW・S　依存: なし
- 現状: E501 7、未整形 17。
- 原因: 同上。
- 変更: M12 インターフェース 3。
- データの移行: なし
- テスト: —
- 確認: `uv run ruff check src tests && uv run ruff format --check src tests` が成功
- 戻し方: revert
- 完了の条件: 0 件
- 利用者の判断: なし
- コミット: `style: apply ruff format`

## RP-09 frontend の不安定な test と未使用の依存
- 重大度・規模: LOW・S　依存: なし
- 現状: 393 中 1 件が負荷時に timeout。依存 5 つが未使用（12-27 再計算）。
- 原因: timeout が短い。画面の置き換えで依存が残った。
- 変更: M12 (testTimeout と依存の削除)。
- データの移行: なし
- テスト: —
- 確認: `npx vitest run && npm run build`、`uv run pytest tests/unit`
- 戻し方: revert
- 完了の条件: 全部成功
- 利用者の判断: なし
- コミット: `chore: remove unused dependencies`

## RP-10 AGENTS.md に誤りがある
- 重大度・規模: HIGH・M　依存: FL-02, host M4
- 現状: ledger T4。とくに §12 の「denylist に足す」は逆 (実際は allowlist の default-deny)。
- 原因: 変わる値を定数のように書き、確かめる仕組みが無い。
- 変更: M12 インターフェース 5 の行ごとの訂正と、付録 A の全行 (AGENTS.md の全記述を照合した結果)。同じ行で食い違うときは M12 の表を使う。
- データの移行: なし
- テスト: `tests/unit/gates/test_docs_facts.py::test_agents_md_has_no_model_names_or_missing_symbols` — `kuebiko-sft:` が無い。backtick 内の `UPPER_SNAKE` で `_ALLOWLIST`/`_PATHS`/`_DENYLIST` で終わる名前が `src/` に実在 (定義は M11 の表。surfaces SF-23 の確認を兼ねる)
- 確認: test 成功
- 戻し方: revert
- 完了の条件: 表の全行が直った
- 利用者の判断: なし
- コミット: `docs: correct AGENTS.md facts`

## RP-11 AGENTS.md が長い
- 重大度・規模: MEDIUM・M　依存: RP-10
- 現状: 857 行 (12-27)。
- 原因: 履歴を同じ文書に足した。
- 変更: M12 インターフェース 5 の表。節番号は変えない。
- データの移行: なし
- テスト: `test_agents_md_line_limit` と、`grep -rhoE "(AGENTS|CLAUDE)\.md §[0-9]+" src docs` の番号がすべて残る test
- 確認: `wc -l AGENTS.md` ≤ 350
- 戻し方: revert
- 完了の条件: 同左
- 利用者の判断: 上限 350 行 (12-27 に推奨を採用)
- コミット: `docs: restructure AGENTS.md`

## RP-12 置き換えた物が残る
- 重大度・規模: MEDIUM・M　依存: 各台帳
- 現状: RP-01 の script、`MAX_RESAMPLES`、呼び出しの無い step など。
- 原因: 完了の定義が無い。
- 変更: M11。
- データの移行: なし
- テスト: M11 の表
- 確認: gates が成功
- 戻し方: revert
- 完了の条件: gates が緑
- 利用者の判断: なし
- コミット: M11 の移行の順

## RP-13 ブランチ 86・worktree 64
- 確認済み (2026-12-27): main 以外の枝を全部、祖先関係と patch-id と (作者日時, 題) で照合した。`backup/pre-sanitize-*` の commit は全部 main に同じ (作者日時, 題) がある。main に一致しない commit を持つ枝は 13 本 (この作業の design 枝を除く)。worktree の未追跡の `data/` は run_history.db・backups/*.gz・kev_cache.json・eval の 1 ファイル。`.env` を持つ worktree は無い。`auto-post-wt-gaten21` の data は symlink、`agent-ad4b7db15f141912c` は frontend/node_modules だけ。`design/coherence-review-1227` は残す。枝ごとの表は付録 E。
- 重大度・規模: MEDIUM・S　依存: RP-04 の後
- 現状: .claude/worktrees は 9.8GB。12-27 の履歴の書き換えで `--merged` は使えない。
- 原因: 終わった作業を消す手順が無い。
- 変更: 順番に行う (ホストの変更・利用者の承認):
  1. `git bundle create <リポ外の場所>/kuebiko-refs-1227.bundle --all` と `git bundle verify`。stash は `git branch archive/stash-geo-v2 stash@{0}` を作ってから bundle する。
  2. 各 worktree で `git -C <path> status --porcelain` が空であることを確かめる。`data/`・`.env` があれば中身を確かめる (ignore されるので status に出ない)。
  3. `git worktree unlock` (locked のみ) → `git worktree remove <path>` (`--force` は使わない) → `git worktree prune`。
  4. 付録 E の「判定」ごと:「superseded」と「bundle の後に削除」→ `git branch -D <name>`。「research archive」→ `git tag archive/<name> <name>` の後に `git branch -D <name>`。「keep」は残す。付録 E は 12-27 の値なので、実行の前に枝の一覧と ahead を数え直す。表に無い枝は消さない。
  5. `backup/pre-sanitize-*` は bundle の確認後、30 日たったら消す。push しない。archive タグも push しない。
- データの移行: なし
- テスト: —
- 確認: `git branch | wc -l` が 5 前後、`git worktree list` が 1-2 行
- 戻し方: `git fetch <bundle> <ref>:<ref>`
- 完了の条件: 同左
- 利用者の判断: 掃除する (12-27 に推奨を採用)。実行の時に承認を取る
- コミット: commit なし

## RP-14 使われていない script
- 重大度・規模: LOW・M　依存: RP-01, M11 の script 検査
- 現状: top-level 287 本。全部を判定した (付録 D)。残す 78・training へ 32・archive へ 88・archive/research へ 89。
- 原因: 一度きりの script を置き場を分けずに足した。
- 変更: 1. 付録 D の行き先どおりに `git mv` する (`keep` は動かさない)。src が subprocess で呼ぶ `audit_prompt_prohibitions.py`・`verify_prompt_cutover.py` (`prompt_governance.py`)、`eval_goldset.py` (`goldset_cron.py`)、`ml_s_dependency.py` が path を持つ学習 script は keep に入っている。
  1b. 移した script が別の場所の script を import する 6 組は、移した側の `sys.path` に元の場所を足す: detach_roundups→retro_split_events、eval_synthesis_judge_set と graphrag_synthesis_compare→build_sft_teacher_synthesis、pair_same_input_control→readonly_conn、purge_ai_platform_tools→audit_prompt_prohibitions、s_switch_measure→train_*。
  2. 移す前に 1 本ずつ `grep -rn "<stem>" src tests config scripts docs AGENTS.md` を行う。test が import していれば import path も直す。src の docstring の言及は path を直す。
  3. shell・compose・LaunchAgent が呼ぶ path は動かさない。
  4. `pyproject.toml` の ruff と script 検査の対象から `scripts/archive/` を外す。
  5. 束 0〜4 の項目が使う script (`retro_victim_country_fill.py`、`backfill_weekly_synthesis.py`、`replay_seed_cluster_filter.py` ほか設計書に出る名前) は、使い終わるまで動かさない。移したら設計書と `docs/` の path も直す。
- データの移行: なし
- テスト: M11 の script 検査
- 確認: `uv run pytest tests/unit`、`bash -n scripts/*.sh`
- 戻し方: revert
- 完了の条件: top-level は運用と test 対象だけ
- 利用者の判断: 移す。消さない (12-27 に推奨を採用)
- コミット: `chore(scripts): archive one-off scripts`

## RP-15 文書の状態が実装と違う・リンク切れ
- 重大度・規模: LOW・S　依存: なし
- 現状: docs を全部 (291 行) 調べた。状態の行が実装と違う文書は当初の 5 本より多い。壊れたリンクは 14 ファイル・89 本 (changelog_flags 25、`file://` の見本の形が大半)。対象の一覧は付録 C。
- 原因: 状態の行を直す決まりが無い。
- 変更: 1. 付録 C の行ごとに行う。「fix status」は冒頭の状態の行を根拠の列の事実に合わせる。「history」は冒頭に「状態: 記録 (現行の仕様ではない)」を足す (移動はしない。参照切れを作らないため)。「add result line」は末尾に結果の 1 行 (結果が見つからなければ「結果: 記録なし」)。「pending decision」は RP-22 の一覧に載せる。
  2. `docs/changelog_flags.md` のリンクの先頭 `docs/` を消す。3. `file:///…/` をリポジトリ相対に置き換える。4. `pir_signal_first_matching_design.md` の memory へのリンクは文字にする。
- データの移行: なし
- テスト: `test_md_links`
- 確認: test 成功
- 戻し方: revert
- 完了の条件: 0 件
- 利用者の判断: なし
- コミット: `docs: fix links and stale status lines`

## RP-16 push 前の検査の対象語が公開済みの 2 ファイルにある
- 重大度・規模: HIGH・S　依存: なし
- 現状: `docs/accuracy_targets.md:43`、`src/cti/routing_v2.py:23`。origin/main にもある (語はここに書かない)。
- 原因: push の前の検査を手で流す決まりだった。
- 変更: 1. 両方の該当の語句を「重要分野の日本の組織」にする。2. `bash scripts/check_unpushed_private_terms.sh` の型で、追跡ファイル全体を見る `--tree` option を足す (`git grep -ciF -f "$PATFILE"` の件数だけを出す)。pre-push で呼ぶ。
- データの移行: なし
- テスト: shell の option なので `tests/unit/test_push_guard_tree.py::test_tree_mode_counts_without_printing` (一時 repo と偽の語)
- 確認: `--tree` の件数が 0
- 戻し方: revert
- 完了の条件: 0 件
- 利用者の判断: 公開履歴は書き換えない。今後だけ直す (12-27 に推奨を採用)
- コミット: `fix(docs): use neutral wording`

## RP-17 home の path が 2 行
- 重大度・規模: LOW・S　依存: なし
- 現状: `scripts/ledger_assign_fixes_replay.py:9`、`scripts/replay/pair_llm_off_run.py:43`。
- 原因: 絶対 path の直書き。
- 変更: 1. 9 行目を `cd <repo>` にする。2. 43 行目を `MAIN = Path(__file__).resolve().parents[2]` にする。
- データの移行: なし
- テスト: `test_no_home_directory_paths` (RP-19、束 5-4 で入る)
- 確認: 束 0-0 では、追跡ファイルを `git grep` してホームの絶対パスが 0 件。5-4 の後は test 成功
- 戻し方: revert
- 完了の条件: 0 件
- 利用者の判断: なし
- コミット: `chore(scripts): remove home directory paths`

## RP-18 本体 checkout の未追跡ファイル
- 重大度・規模: LOW・S　依存: なし
- 現状: script 16 本と `*.bak`・`.env.bak.*` (12-27)。
- 原因: 作業場所が決まっていない。
- 変更: 1. 利用者の確認後、script を `data/scratch/1227/` へ移す。2. `*.bak` は利用者の確認後に消す。`.env.bak.*` は秘密を含むので開かない (中身を出力しない)。利用者が消す。`prompts/_persona_local.j2` は残す。3. §14 に「使い捨ての script は `data/scratch/` に置く」を足す。
- データの移行: なし
- テスト: —
- 確認: `git status --porcelain` が意図したものだけ
- 戻し方: 移したファイルを戻す (消した .bak は戻らないので先に bundle か copy)
- 完了の条件: 同左
- 利用者の判断: 16 本は全部 `data/scratch/` へ移す (12-27 に推奨を採用)
- コミット: commit は AGENTS.md の 1 行のみ: `docs: add scratch script rule`

## RP-19 大きいファイル
- 重大度・規模: LOW・S　依存: M11 gates
- 現状: src 30 ファイルが 800 行超。
- 原因: —
- 変更: 分割は計画しない。M12 インターフェース 6。
- データの移行: なし
- テスト: `test_no_new_or_grown_oversize_files`
- 確認: test 成功
- 戻し方: revert
- 完了の条件: baseline 固定
- 利用者の判断: なし
- コミット: `test: add ratchet and hygiene gates`

## RP-20 source の文字列を調べる test
- 重大度・規模: MEDIUM・S　依存: M11 gates
- 現状: `inspect.getsource` 62 箇所・19 ファイル。
- 原因: 挙動の test が作りにくい場所で代用した。
- 変更: 一括では直さない。数の ratchet を入れる。そのファイルを直すときに、戻り値か fake repo の呼び出しを調べる test に替える。import 境界は ast で調べる。
- データの移行: なし
- テスト: `test_getsource_uses_do_not_grow`
- 確認: test 成功
- 戻し方: revert
- 完了の条件: 増えない
- 利用者の判断: なし
- コミット: `test: add ratchet and hygiene gates`

## RP-21 テストが docker を動かし data/ に書く
- 重大度・規模: LOW・S　依存: なし
- 現状: `test_fill_rate_audit_sql_pg.py` が container を起動。run_history.db と backup の tar を書く。
- 原因: opt-in でない。
- 変更: M12 インターフェース 1 の marker `pg` と `_isolate_data_dir`。
- データの移行: なし
- テスト: 既存 test
- 確認: test の前後で `docker ps -a` が同じ、`git status --ignored data` が増えない
- 戻し方: revert
- 完了の条件: 同左
- 利用者の判断: なし
- コミット: `test: isolate unit tests from network, dotenv and data`

## RP-22 利用者の判断待ちが散らばる
- 重大度・規模: LOW・S　依存: 全台帳
- 現状: 判断待ちが次の文書に散らばる (12-27): ledger_semantic_grounding_design (11-18、未実装)、ledger_upstream_fixes §11 の掃除の承認、sir_pir_s26_decisions (11-10)、event_identity_reading_v3_proposal (11-28)、accuracy_targets §7、design/structure_redesign_1212、design/feature_consolidation_1218 (配備の承認)、intelligence_requirements_layering §5、dashboard_redesign の残り、pir_brief_design §7、handoff/antigravity_migration_1219 §5、design/coherence_1227、s27_teacher_plan、pir_concept_llm_judge D、overdue_shadow_flags_1212、replay_prereg の各線。付録 C の「pending decision」の行も同じ。
- 原因: 一覧が無い。
- 変更: 1. `docs/open_decisions.md` を作る。列 = 日付・問い・推奨・元の文書。2. 決まったら行を消し、元の文書に結果を書く。3. §14 の引き継ぎの項にこの file を足す。
- データの移行: なし
- テスト: `test_md_links`
- 確認: file がある
- 戻し方: revert
- 完了の条件: 上の一覧の全項目が、載るか、決定済みとして元の文書に結果がある。本設計で決めたもの ([04_decisions.md](../04_decisions.md)、flags FL-01・FL-08) は載せない
- 利用者の判断: なし
- コミット: `docs: add open decisions list`

## RP-23 充足率の監視 2 本が 12-23 から母集団 0 で止まっている
- 重大度・規模: HIGH・S　依存: なし
- 現状: `src/ui/services/fill_rate_audit.py` の `severity_axes` と `editorial_stance` は、母集団の SQL 文字列を `FillMetric` の 4 番目の引数 `categories` に渡している (commit 1749ff38)。`fetch_daily_rows` が 1 文字を 1 つの category として `IN (...)` に入れるので母集団は常に 0。監視は異常を出せない。監査の意図する母集団 (status=posted、created_at が 2026-12-20 以降) は、`severity_axes` の条件 (high/medium・analysis_only なし・duplicate_of なし) で 765 件、`editorial_stance` の条件 (analysis_only なし・duplicate_of なし) で 1,348 件ある (DB の読み取りで確認)（12-27 再計算）。
- 原因: `FillMetric` の位置引数の取り違え。mypy は報告していたが、関門が無いので main に残った (RP-04, 07)。
- 別の原因との区別: JB-23 (書き手を消した表 `rss_carryover` の指標) とは別。同じファイルなので本項を先にする。
- 変更: 2 箇所とも 4 番目の引数を `None` にし、SQL は `population=` の keyword で渡す。`FillMetric.__post_init__` は足さない (test で固定する)。
- データの移行: なし (週次の監査は DB の実データから毎回数え直す)
- テスト: `tests/unit/test_fill_rate_audit.py::test_categories_is_none_or_tuple` — `METRICS` の全要素で `categories is None or isinstance(categories, tuple)`。`test_severity_axes_and_stance_count_rows` — sqlite の fixture に対象 1 件を入れ、2 つの指標の母集団が 1 以上。
- 確認: test が直す前は失敗、直した後は成功。次の週次監査で 2 指標の母集団が 0 でない。
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし (束 0-0 はリポの中だけで終わる。本番への反映は束 0-5 の配備。承認。「次の週次監査」の確認もその後)
- コミット: `fix(audit): pass fill-rate population as keyword`

## RP-24 運用の文書の記述が実装と違う
- 重大度・規模: MEDIUM・M　依存: FL-01, FL-02, RP-10
- 現状: README・deployment・mobile-access・pir_system・model_tier_architecture に、実装と違う/古い記述がある (付録 B)。とくに mobile-access は匿名で読める範囲と遠隔 write の扱いが実装と違い、公開の判断を誤らせる。pir_system の `PIR_DRIVEN_*=0` の戻し方は効かない。
- 原因: 同じ事実を複数の文書に書き、確かめる仕組みが無い。
- 変更: 付録 B の行ごとに直す。順は mobile-access → pir_system → deployment → README → model_tier_architecture。`docs/changelog_flags.md` は履歴なので行は直さず、冒頭に「現在値は config/runtime_flags.yaml。戻し方の列の旗は消えていることがある」を足し、壊れたリンク (先頭の `docs/`) を直す。
- データの移行: なし
- テスト: M11 の `test_env_names_in_docs`・`test_md_links`
- 確認: 上の test が成功。付録 B の全行が直っている
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `docs: correct operations docs`

## RP-25 公開リポの commit に個人のメールアドレスが入っている
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: main の全 commit の作者と committer が gmail.com のアドレス (値はここに書かない)。origin/main にも出ている。
- 原因: git の `user.email` が個人のアドレスのまま公開に切り替えた。
- 変更: 1. このリポの `git config user.email` を GitHub の noreply アドレスにする (ホストの設定・利用者が行う)。これは 2 の検査を有効にする前に行う。設定の前に作った未 push の commit があると 2 が止めるので、先に push する (承認) か作者を直す。2. pre-push の検査 (RP-04) に、push する commit の author/committer が `@users.noreply.github.com` でなければ止める行を足す。3. GitHub の設定「Block command line pushes that expose my email」を入れる (利用者)。
- データの移行: なし
- テスト: `tests/unit/test_push_guard_tree.py::test_rejects_non_noreply_author` (一時 repo)
- 確認: `git log -1 --format=%ae` が noreply
- 戻し方: config を戻す
- 完了の条件: 以後の commit が noreply
- 利用者の判断: 過去の履歴はそのまま (12-27 に推奨を採用)
- コミット: `chore: require noreply author on push`

## 作業の順
| 順 | 内容 | 理由 | 本番/DB/旗/ホスト |
|---|---|---|---|
| 1 | RP-05, 21 (隔離)、RP-06 | 以後の確認が安全になる | なし |
| 2 | RP-01, 02, 03, 17, 23 | main を緑にする | RP-02/03 は次の deploy で反映 (承認) |
| 3 | RP-07, 08, 09 | 関門の前提 | RP-09 は次の image build (承認) |
| 4 | RP-16, 25 | 公開中 | push は承認 |
| 5 | RP-04, 19, 20 と M11 の gates | 緑になってから固定 | hook の有効化はホスト (承認)、CI は push (承認) |
| 6 | RP-10, 15, 22, 24 | 誤った指示を消す | 規則の追加は M4 の script の後 |
| 7 | 他の台帳の削除 (M11) → RP-12, 14, 11 | 消してから文書を縮める | なし |
| 8 | RP-13, 18 | 全部 main に入った後 | ホスト (承認) |

## 利用者の判断 (7 件、12-27 にすべて推奨を採用で決定)
0. commit のメールアドレス (RP-25): 今後だけ noreply にする。
1. CI を有効にする (RP-04)。
2. AGENTS.md の上限 (RP-11): 350 行。
3. ブランチ掃除 (RP-13): bundle の後に実施。
4. script の移動と未追跡 16 本 (RP-14, 18): 移す。消さない。
5. 公開済みの語句の履歴書き換え (RP-16): しない。
6. ground_incremental (RP-03): hunk を戻す。

利用者が自分で行う操作: `git config user.email` を noreply にする、GitHub の「Block command line pushes that expose my email」を入れる (RP-25)。hook の有効化・push・枝と worktree の削除は、実行の時に承認を取る。

## 2 巡目の調査からの訂正
- AGENTS.md §12 の read の関門名 `READ_ONLY_GET_DENYLIST` は存在しない (実際は allowlist)。2 巡目の調査の後に確認し、ledger T4 に追記した。
- RP-12: `tail_gate.MAX_RESAMPLES` は eventnews 側だけ未使用。spotlight の同名の定数は使用中で残す。

## 付録 A: AGENTS.md の誤り・古い記述 (行番号は main e04164b4)
| 行 | 記述 | 判定 | 直し方 |
|---|---|---|---|
| 25 | 100+ feeds declared in config/sources/feeds.yaml, parallel httpx fetch | outdated | feeds.yaml is first-boot seed only; runtime list is DB (config_store key=feeds) |
| 26 | watchers.yaml sitemap watchers for ENISA/IPA/ISW etc. | outdated | Drop IPA; runtime SSoT is DB |
| 34 | APScheduler runs that pipeline at 06:30; manual run from UI | outdated | Collection runs in hourly-collect; 06:30 is morning-brief (synthesis/digest) |
| 42 | All routers are SPA redirect stubs; templates only base.html | false | runs.py (log/status/SSE) and auth.py are real endpoints; base.html part true |
| 55 | List of packages missing from §5 (checked 10-10) | outdated | Add src/ops/ and src/semantic_gates/ |
| 68 | kuebiko is the only app container | false | readonly is a second app container; list all services |
| 73 | Web UI is HTMX+Jinja2 | false | React SPA |
| 76 | APScheduler Asia/Tokyo; cron 06:30 -> run_pipeline() | outdated | Many jobs and chains; 06:30 is morning-brief |
| 78 | data volume: SQLite jobstore + run_history + future Chroma | false | PostgreSQL holds history and vectors; no Chroma |
| 90 | main.py is entry point and orchestrator | outdated | Thin CLI; orchestration is src/pipeline/ |
| 115 | storage is SQLite (run_history + jobstore) | outdated | PostgreSQL in production |
| 117 | ui/ is FastAPI+HTMX+Jinja2 | outdated | JSON API + React SPA |
| 119 | config/ holds pipelines, agents, actor_aliases | false | Remove agents (contradicts line 126) |
| 120 | data/ holds SQLite and Playwright state | outdated | DB is a PG named volume; data/ holds backups, state, dists |
| 129 | Process finishes within 7 minutes | false | Morning brief measured 10-13 min; Spotlight budget 100 min, measured max 43 min since 11-01（12-27 再計算） |
| 146 | Fast tier does per-article summary/translation/triage; design assumed gemma4 26B | outdated | Article translation is narrative tier; fast model is s27det28c |
| 147 | daily-briefing calls LLM per article; 26B 5-15 s, 31B 40-100 s; 30 min timeout | outdated | Rename or drop; timings not checkable |
| 150 | One call per run, ~21k chars, Dense 31B; local fallback for external | outdated | Now n21b_sft with many calls; fallback part true |
| 154 | Sub models Gemma 4 E4B / Llama 3.1 8B | outdated | Delete line |
| 159 | Named volume postgres_data | false | Volume is kuebiko_pgdata |
| 180 | All five base tiers required; missing ones rejected | false | Missing narrative is accepted and silently uses BUILTIN; only the other four are rejected |
| 185 | Revert also usable remotely via Access | outdated | Only with READ_ONLY_ALLOW_REMOTE_WRITE=1 (default 0, registry state off) |
| 186 | BUILTIN since 10-29: fast/reasoning=s24ci65, narrative=n19 | false | BUILTIN is now s27det28c / n21b_sft |
| 197 | Dry-run one item from Web UI; >40 s times out daily-briefing | outdated | No dry-run button; use python -m src.main --dry-run |
| 232 | Integration tests reach Ollama/RSS/Discord/IMAP through mocks | false | Marker means live connections; current tests are mostly DB/recovery |
| 233 | e2e smoke fetch->post in dry-run | false | No e2e tests exist |
| 239 | History in SQLite run_history | outdated | PostgreSQL |
| 259 | User assigns tier->model in UI only | outdated | Assignment via local API; model_tier_architecture.md also stale (3 tiers, UI edit) |
| 315 | storage/run_history.py is SQLite | outdated | PostgreSQL |
| 322 | Routers include /health and /oauth | false | /auth, /logout instead of /oauth |
| 323 | templates Jinja2+HTMX | outdated | src/ui/templates/base.html only |
| 324 | static has htmx.min.js, style.css | false | No htmx.min.js |
| 325 | services: file edit with git auto-commit | false | No git auto-commit |
| 332 | data/ default-deny; SQLite and ChromaDB; created by compose | outdated | No ChromaDB; PG named volume |
| 337 | .github/ exists | false | Remove; frontend/, cloudflared/ missing from tree |
| 342 | config/ edited from Web UI, atomic write | outdated | Operational config versioned in DB; yaml is seed |
| 343 | prompts: UI edit + dry-run before save + git auto-commit | false | Direct save with .bak; no forced dry-run, no git |
| 347 | storage is SQLite wrapper | outdated | PG with SQLite fallback |
| 349 | ui is FastAPI+HTMX+Jinja2 | outdated | React SPA |
| 365 | URL SHA-256 dedup in dedup_seen_urls (SQLite) | outdated | Table is in PG |
| 366 | Embedding SQLite blob; awaits embedding tier | outdated | PG BYTEA; already assigned |
| 370 | Translation done in the summary prompt | outdated | Body/title translation are separate steps |
| 379 | UI edit -> dry-run -> save with git auto-commit | outdated | Historical criterion; no auto-commit now |
| 392 | Duplicate threshold default 0.88 | outdated | 0.92 hard; cluster 0.79/0.82 |
| 393 | Embeddings in SQLite BLOB, numpy cosine | outdated | PG BYTEA |
| 414 | Volume postgres_data | false | kuebiko_pgdata |
| 427 | Schedule SSoT DB; UI "実行管理"; GET /api/v1/jobs | outdated | Screen is ジョブ管理 (/app/schedule) |
| 432 | Safe deploy band :16-:29 / :35-:57 | outdated | hourly-collect starts :00 (up to 58 min), upkeep :30 (up to 32 min); check running jobs |
| 435 | synthesis max 30 min (PIPELINE_TIMEOUT_SECONDS) | outdated | Default 1800 s; overrides synthesis 2400, recap 2700, spotlight 6000 |
| 448 | Importance backbone PIR -> importance -> channel | outdated | Main triage uses the flat rubric; PIR prompt only with force_pir |
| 456 | Anchor SSoT is repo_synthesis.py _EVENT_TS_EXPR/_DEDUP_ARTICLES | outdated | SSoT is src/storage/event_time.py (EVENT_TS_EXPR, DEDUP_ARTICLES) |
| 465 | Named tunnel: set CLOUDFLARE_TUNNEL_TOKEN/HOSTNAME in .env | false | Set token in UI (data/mobile_tunnel files), not .env |
| 478 | "Table below" is the change log | false | Refer to the table in docs/changelog_flags.md |
| 484 | Update .env.example on model change | outdated | Models live in DB |
| 485 | gemma3:27b fallback while Gemma 4 31B unpublished | outdated | Delete |
| 487 | Four webhooks PRIORITY/DAILY/RESEARCH/SYSTEM, Literal dict | false | Five: ALERT/BRIEF/WATCH/OPS/JAPAN_WATCH; dict[str,str] |
| 530 | Advanced omits notes, sources, delivery channels, runtime flags, Grok; keeps PIR/SIR/forecasts | outdated | Channel public names and order are exported |
| 538 | 8001 localhost; readonly 8002 write fixed 403; only readonly tunnelled | outdated | Ports true; some POSTs allowed on readonly |
| 539 | No Web UI authentication | outdated | Access JWT verification on readonly |
| 540 | launchd only for claude-bridge | outdated | LaunchAgents also deploy site/mirror, watchdog, weekly adjudication; bridge also has a compose service |
| 543 | One 06:30 batch per day | outdated | Hourly chains, alerts, evening brief |
| 552 | Docker adopted: host Ollama + single container | outdated | Several services now |
| 560 | FastAPI+HTMX+Jinja2; SPA rejected | outdated | SPA adopted |
| 578 | Re-evaluate on higher frequency or publication | outdated | Both triggers have happened |
| 582 | By Phase 5, robotparser with kuebiko-bot | outdated | Phase passed; neutral UA flag exists |
| 589 | Success, post trend, LLM latency, extraction failure, PIR coverage | outdated | /app; no LLM latency widget |
| 590 | Paged history, importance/category filter, run links | outdated | /app/history; importance and status filters, no category |
| 591 | /runs page with dry-run preview and live post | outdated | Redirects to job console; dry-run only via API/CLI |
| 593 | Forced dry-run, *.j2.bak, git auto-commit | false | .bak true; no forced dry-run, no git; page is /app/config#prompts |
| 594 | Three groups 設定/記録/上級 | outdated | 定義 (model, prompt, SIR, actor dictionary, operator list) / 接続・システム / 記録 / 上級 |
| 618 | /pir CRUD + KPI + LLM structuring | outdated | /app/pir is view; CRUD in config SIR tab |
| 619 | Next run, pause/resume, cron edit | outdated | /app/schedule; edits time fields, not a cron string |
| 623 | Stack HTMX+Jinja2+SQLite | outdated | React + PostgreSQL |
| 624 | Single container, no SPA | outdated | Multiple services, SPA |
| 625 | No authentication | outdated | Access JWT on readonly |
| 633 | run_logs older than 180 days purged at startup | outdated | Daily maintenance purges at 30 days by default |
| 636 | RunRegistry is a Protocol | false | Concrete class; no Protocol implemented |
| 643 | All POST/PUT/PATCH/DELETE are 403 | false | Exceptions: assistant chat, article translate, job-run proxy, remote writes when flag on |
| 643 | Tunnel exposes only 127.0.0.1:8002, read-only API only | outdated | Target is http://readonly:8000; some POSTs allowed |
| 643 | 80 write handlers behind the gate | outdated | Drop the number |
| 674 | Tunnel is a route to Tier2 from outside | outdated | Compose tunnel reaches readonly, not the full instance |
| 677 | Switch /news <-> /app/eventnews; lands on other top | outdated | Advanced target is /app |
| 690 | Tier0 = all read APIs; Tier1 = READ_ONLY_GET_DENYLIST | false | Default-deny: anonymous only PUBLIC_GET_ALLOWLIST (health, runtime-flags, vocabularies, public news, static/app) |
| 694 | New ops APIs must be added to the denylist or they are exposed | false | New GETs are closed by default; fullOnly-is-cosmetic part true |
| 695 | Only Tier1 write is job run, proxied; readonly has no scheduler | outdated | Also assistant/translate POSTs; remote writes if flag on |
| 736 | Settings save and live post require confirm dialog | false | Prompt/raw-YAML/system saves in ConfigPage.tsx have no confirm (other screens do) |
| 743 | Daily status to Discord #system | outdated | ops channel |
| 764 | PIR priority reaches delivery through triage importance | outdated | Default triage is flat, not PIR-driven |
| 776 | Triage injects PIR title+description as criteria | false | Main triage always uses the flat rubric; PIR prompt only with force_pir (geo rescue) |
| 776 | Fallback to legacy prompt via env PIR_DRIVEN_TRIAGE=0 | false | No such switch |
| 787 | Migration inserts 13 high + 4 medium criteria | outdated | One-off script; seed has 21 PIRs |
| 799 | PIR_DRIVEN_TRIAGE=0 rolls back immediately | false | Env var is not read |
| 806 | Daily 7-day narrative per PIR, in Intel Graph Synthesis tab Spotlight sub-tab | outdated | Shown on threat situation page and SIR detail |
| 809 | pir.yaml spotlight.enabled PIRs are generated | outdated | Runtime config is DB; yaml is seed |
| 832 | All enabled PIRs (currently 21), 24h match >= medium | outdated | 24 (seed 21); filter part true |

## 付録 B: 運用の文書の誤り・古い記述 (RP-24)
| 文書 | 行 | 記述 | 判定 | 直し方・根拠 |
|---|---|---|---|---|
| README.md | 19 | 解析は既定ローカル。外部(Anthropic)は明示割当時のみ、embeddingは常にローカル | outdated | 外部は anthropic:/claudecode:/登録接続先。割当は API (POST /api/v1/model-tiers) |
| README.md | 37 | fast=要約/triage/抽出、reasoning=総括ナラティブやACH、embedding | outdated | ティアは5つ (reasoning/narrative/fast/dialog/embedding)。ナラティブはnarrative |
| README.md | 52 | synthesisは日次/週次/月次 | outdated | 日次/週次。月次は2026-09-29廃止 |
| README.md | 54 | Intel Graph (総括・地図・タイムライン・アクターグラフ) | outdated | Intel Graphのタブは撤去。脅威状況・脅威マップ・アクター等の独立項目 |
| README.md | 61 | 閲覧専用(write 403)。3層: 匿名=閲覧/認証=運用read+即時実行/他write=ローカルのみ | outdated | 匿名GETは4系統のallowlistのみ。READ_ONLY_ALLOW_REMOTE_WRITE=1でDB系writeを認証済みに開放 (既定0) |
| README.md | 71 | Ollama :11434, kuebiko 8001→8000, readonly 8002→8000, postgres16, backup, tunnel | outdated | claude-bridge sidecar が図に欠落 |
| README.md | 89 | 詳細はCLAUDE.mdとdocs/ | outdated | AGENTS.md を指す |
| README.md | 135 | 週次/月次総括 | outdated | 週次総括 |
| README.md | 173 | src/cti 約40モジュール | false | 約100モジュール |
| README.md | 178 | spotlight=PIR縦断narrative(週次) | outdated | 毎日・直近7日窓 |
| README.md | 180 | ダッシュボード/News/Intel Graph/台帳…、WebSocket | outdated | Intel Graph表記は旧 |
| README.md | 182 | JobDef registry (pipeline/bespoke/reactive) | outdated | chain (hourly-collect / hourly-upkeep) を追記 |
| README.md | 190 | 意味dedup hard 0.92/168h → cluster 0.82/48h → batch内 | outdated | clusterは0.79か0.82 (pipeline別)。本番は入口のcluster skipをしない |
| README.md | 192 | TTPは本文で裏付くもののみ(TTP_EVIDENCE_GATE) | outdated | 旗名を削除 (常時適用) |
| README.md | 256 | 背景ジョブ表 (既定サイクル) | outdated | 毎時系は chain hourly-collect/upkeep の段 (単独発火OFF)。eventnews-hourly/merge, severity-axes, ledger-reassess, kev-refresh, embedding-backfill, graph-edges-daily, weekly-goldset-eval ほかが欠落 |
| README.md | 263 | grok-briefing 朝 | outdated | 毎時の段 |
| README.md | 269 | ledger-deep-review 日次 | false | 行を削除 (2026-09-10廃止) |
| README.md | 270 | actor-history-distill 日次 | false | 週次(月) |
| README.md | 275 | monthly-status-synthesis 月次 | false | 行を削除 |
| README.md | 276 | pir-spotlight 週次 | false | 毎日 |
| README.md | 312 | 外部公開はwrite不能readonlyのみ、LLMは全てローカル | false | LLMは既定ローカル・明示割当で外部。readonlyはwriteをfullへ転送し得る |
| README.md | 316 | LLMは30分timeout直列 | outdated | 既定1800s、pipeline別override (recap 2700s, spotlight 6000s) |
| README.md | 338 | reasoning=gemma4:31b (narrative/ACH/spotlight) | outdated | BUILTIN: reasoning/fast=kuebiko-sft:s27det28c, narrative=kuebiko-sft:n21b_sft, dialog=gemma4:26b |
| README.md | 339 | fast=gemma4:26b (対話系含む) | outdated | 同上。対話系はdialogティア |
| README.md | 342 | 中国系は3層whitelistで除外 (CLAUDE.md §4) | outdated | 動作は正。参照先は AGENTS.md §4 |
| README.md | 355 | ollama pull gemma4:31b/26b/arctic で足りる | outdated | 既定ティアは kuebiko-sft:* (公開pull不可の自製)。初回導入手順の説明が必要 |
| README.md | 378 | モデル変更はWeb UI「設定→モデル」タブ | false | 画面は表示専用。POST /api/v1/model-tiers (ローカル) |
| README.md | 394 | Intel Graph | outdated | 独立項目 (脅威状況/アクター/脅威マップ) |
| README.md | 395 | PIR管理 CRUD+KPI+compile | outdated | 画面呼称はSIR。編集は /app/config/sir/edit、閲覧は脅威状況 |
| README.md | 398 | 実行管理 (ジョブコンソール) | outdated | 表示名「ジョブ管理」(/app/schedule) |
| README.md | 399 | 設定: 接続タブ既定、モデルティア/接続先 | outdated | モデルは表示のみ、接続先は編集可 |
| README.md | 418 | UIでティア→実モデル割当、per-stepはUIに出さない | false | 割当はAPI。step上書きが存在しGET/画面に解決値を表示 |
| README.md | 448 | 規約はCLAUDE.md参照 | outdated | AGENTS.md |
| README.md | 455 | 認証は実装しない (CLAUDE.md §12) | false | 公開readonlyはCloudflare Access JWT検証あり。参照は AGENTS.md §12 |
| README.md | 456 | readonlyのwrite APIは403で構造的にblock | outdated | 例外: 分析チャット/翻訳/即時実行proxy、旗ONでDB系writeをfullへ転送 |
| deployment.md | 17 | ollama listでgemma4:31b(または暫定gemma3:27b) | outdated | kuebiko-sft:s27det28c / n21b_sft / gemma4:26b / arctic-embed2 |
| deployment.md | 22 | ホストにgit (UI auto-commit用) | false | auto-commit廃止。行を削除 |
| deployment.md | 117 | /runs で dry-run実行しライブログ | outdated | /app/schedule (ジョブ管理) |
| deployment.md | 144 | 履歴はSQLite(data/run_history.db)、/historyタブ | false | PostgreSQL。/app/history |
| deployment.md | 170 | /config (yamlタブ)でyaml編集 | outdated | パスは/app/config。運用configはDB SSoT、yamlはseed |
| deployment.md | 179 | config/*.yamlは次回run_pipelineで再ロード | outdated | yaml直編集は初回seed後は反映されない (対象キー) |
| deployment.md | 181 | スケジュールは/scheduleから即時反映 | outdated | /app/schedule |
| deployment.md | 194 | 05:00実行、pmset 04:55 | outdated | 06:30 (例: wake 06:25)。毎時収集もある |
| deployment.md | 214 | Phase 5再構成まで互換の想定 | outdated | 削除 |
| deployment.md | 243 | /configで.env更新 (webhook) | outdated | 情報フロー/接続タブ |
| deployment.md | 245 | 10.5 git auto-commit失敗の対処 (.gitマウント) | false | 節を削除 |
| deployment.md | 379 | docker rmi kuebiko:latest | outdated | kuebiko-claude-bridge / kuebiko-tunnel も |
| deployment.md | 390 | 自動リトライしない・失敗は次cron | outdated | 周期ジョブは自動再実行あり |
| deployment.md | 422 | 安全弁を4つ持つ | false | 6つ |
| mobile-access.md | 14 | 全POST/PUT/PATCH/DELETEを403 | false | 例外: assistant/chat・記事翻訳・jobs/{id}/run(認証)・旗ON時のDB系write proxy |
| mobile-access.md | 17 | flag file data/.mobile_tunnel_enabled を2秒監視 | outdated | data/mobile_tunnel/.mobile_tunnel_enabled |
| mobile-access.md | 18 | URLを data/.mobile_tunnel_url に出力しops通知 | outdated | data/mobile_tunnel/.mobile_tunnel_url |
| mobile-access.md | 28 | 認証突破でもwrite不可、物理的に403固定 | false | 旗ON時はAccess設定が防御。DB/volumeは共有 |
| mobile-access.md | 39 | Tier0匿名=閲覧系API+SPA (ブリーフ/ニュース/アクター/PIR/地図/履歴) | false | 匿名APIは /api/health, runtime-flags, vocabularies, public/news のみ |
| mobile-access.md | 40 | Tier1=運用read+即時実行+分析チャット・翻訳 | outdated | Tier1は全GET。旗ONでREMOTE_WRITE_ALLOWLISTのwriteも |
| mobile-access.md | 41 | Tier2=設定保存/APIキー/プロンプト/モデルティア/ソース/tunnel/承認 | outdated | 資格情報・モデル割当・ファイル系はローカル専用。ソース/PIR等DB系は旗ONで遠隔可 |
| mobile-access.md | 42 | 境界はREAD_ONLY_GET_DENYLIST (path-prefix) | false | PUBLIC_GET_ALLOWLIST (default-deny) |
| mobile-access.md | 44 | Tier1のwriteはジョブ即時実行1つだけ | false | READ_ONLY_ALLOW_REMOTE_WRITE=1で拡張 (既定0) |
| mobile-access.md | 62 | rejectedは検証失敗 | outdated | 資格情報write・名簿外writeの拒否も記録 |
| mobile-access.md | 63 | tier1_writeは即時実行 | outdated | 遠隔writeも記録 |
| mobile-access.md | 75 | access-auditはREAD_ONLY_GET_DENYLISTに登録済 | false | 「allowlist外なので匿名403」 |
| mobile-access.md | 115（12-27 再計算） | runtime-flagsの応答が3キー | outdated | remote_write, public_site_origin も返る |
| mobile-access.md | 137 | 通知文例「CTI mobile read-only URL ready」 | outdated | 「🌐 Kuebiko 閲覧専用 URL ready」 |
| mobile-access.md | 141 | flag file data/.mobile_tunnel_enabledで永続 | outdated | data/mobile_tunnel/配下 |
| mobile-access.md | 178 | .envのCLOUDFLARE_TUNNEL_TOKEN方式は廃止(envに置いても不発) | false | envは移行用フォールバックとして今も効く (composeが渡す場合) |
| mobile-access.md | 206 | POST /api/v1/schedule/daily-briefing/pause が403 | outdated | POST /api/v1/jobs/morning-brief/toggle 等を例示 |
| mobile-access.md | 279 | 「実行管理」table、操作buttonなし | outdated | 匿名には非表示 |
| mobile-access.md | 280 | Intel Graph→Threats tab | outdated | /app/threats 相当の「アクター」項目 |
| mobile-access.md | 326（12-27 再計算） | Write全403をschedule pauseで確認 | outdated | route例を更新 |
| mobile-access.md | 363 | write APIは構造的に403、閲覧のみ | false | 旗/Access次第でwriteあり |
| mobile-access.md | 364 | CFアカウント奪取でも閲覧のみ・config改竄不可 | false | 旗の状態を前提として書く |
| pir_system.md | 9 | config/pir.yamlがSSoTでtriage/routing/synthesis/Spotlightを駆動 | false | SSoTはDB config_store(key=pir)。routingへの直接注入なし |
| pir_system.md | 17 | migration直後はtarget_channel:auto…userがchannel指定で活性化 | false | target_channelは2026-06-13撤去 |
| pir_system.md | 21 | Shadow: 期間/tag/weak/exclude はUI入力可・未注入 | false | 削除。自動提案のみ据置 |
| pir_system.md | 27 | config/pir.yaml (yaml SSoT) | outdated | DB SSoT・yamlはseed |
| pir_system.md | 29 | loader/models/compiler/evaluator/integration | outdated | 4ファイル追記 |
| pir_system.md | 37 | cti/router.pyにR0(PIR override) | false | 行を削除 |
| pir_system.md | 46 | yaml schema (Level2+Shadow): valid_from/tags/weak/exclude/target_channel | false | target_channel/valid_*/tags/weak_signals/exclude_signalsを削除、match と llm_judge を追加 |
| pir_system.md | 95 | /app/pir/edit で作成 | outdated | /app/config/sir/edit (旧URLは転送) |
| pir_system.md | 98 | compileはgemma4:26b | outdated | dialogティア (既定gemma4:26b、本番はclaudecode:haiku) |
| pir_system.md | 104（12-27 再計算） | preview過去7d、Save後 /app/pir/{id} | outdated | 遷移先を更新 |
| pir_system.md | 108 | migrate_existing_pir.py preview/--apply (config/pir.yamlへ) | outdated | 現在はDB SSoTのため役目終了 |
| pir_system.md | 115 | 13+4=17 PIRがdraft投入、全てtarget_channel auto | outdated | 歴史記述と明記 |
| pir_system.md | 138 | PIR_DRIVEN_TRIAGE=0 でlegacyにfallback | false | この旗は効かない。legacyはenabled PIRが空/high基準が空のときのみ |
| pir_system.md | 139 | PIR_DRIVEN_ROUTING=0 | false | 削除 |
| pir_system.md | 142 | up -d 再起動で完全fallback | false | rollbackはDB版(config-history pir)/コードrevert |
| pir_system.md | 169 | CLAUDE.md §13 | outdated | AGENTS.md §13 |
| model_tier_architecture.md | 16 | ティア→実モデルはDB SSoT、UIで編集可 | false | DB SSoT、編集はAPI |
| model_tier_architecture.md | 17 | per-step割当は存在しないかのように記述 (UIに出さない) | outdated | step上書きあり |
| model_tier_architecture.md | 19 | ティアは3つ | false | 5つ (reasoning, narrative, fast, dialog, embedding) |
| model_tier_architecture.md | 23 | reasoning=Dense31B: narrative/ACH/spotlight | outdated | reasoning=ACHのみ、モデルはs27det28c |
| model_tier_architecture.md | 24 | fast=26B: 要約…PIR focus/compile…対話系 | outdated | 対話はdialog |
| model_tier_architecture.md | 33 | 4ティア不採用→3が正 | outdated | 歴史節と明記 |
| model_tier_architecture.md | 80 | BUILTIN reasoning=gemma4:31b/fast=26b/embedding | false | S=kuebiko-sft:s27det28c (fast/reasoning)、N=n21b_sft (narrative)、dialog=gemma4:26b |
| model_tier_architecture.md | 103 | モデル変更はWeb UIタブのみ | false | API (POST /api/v1/model-tiers) と config-history revert |
| model_tier_architecture.md | 122 | 4ティア目手順: derive_tiers_from_legacy / TIER_ORDER | outdated | 該当手順を削除 (ティアは既に5) |
| model_tier_architecture.md | 127 | per-stepをUIに出さない (再提案不可) | outdated | 編集不可・表示は有り |
| model_tier_architecture.md | 134 | CLAUDE.md §4改訂で anthropic: 指定 | outdated | AGENTS.md §4。claudecode:/登録接続先も |
| model_tier_architecture.md | 138 | 既定はローカル、キー設定+UIで明示割当のみ | outdated | UI→API |
| model_tier_architecture.md | 148 | ANTHROPIC_MODEL_CHOICESがSSoT、キー無しは非表示 | outdated | Models APIで動的取得、定数は失敗時fallback |
| model_tier_architecture.md | 168 | dialog新設4ティア化、dialog step 4つ | outdated | 5ティア |
| model_tier_architecture.md | 181 | bridge 127.0.0.1:8010、host.docker.internal | outdated | sidecarが既定、ホストはrollback |
| model_tier_architecture.md | 186 | ホストCLI+bridge起動が前提 | outdated | 旧方式 |
| model_tier_architecture.md | 198 | UIのClaude Codeカードに表示 | outdated | 表示元はDB llm_usage |
| model_tier_architecture.md | 199 | LaunchAgentで常駐化、ログパス | outdated | rollback手順と明記 |
| model_tier_architecture.md | 204 | 外部refはFallbackLLMClientでローカル既定へ | outdated | 受け皿は fallback:<tier> 上書き→BUILTIN |
| model_tier_architecture.md | 212 | cooldown 10分、モデル別 | outdated | 到達不能は即、個別失敗は1回再試行し3回連続でcooldown |
| model_tier_architecture.md | 214 | model名 "claudecode:sonnet→gemma4:31b"、WARNING | outdated | fallbackした呼出のみ→表記。受け皿はgemma4:31bではない |
| model_tier_architecture.md | 220 | 命名 s<世代><種別> / s21,n19 | outdated | s27det28c, n20rd, n21b_sft 等は規則外。追記 |
| model_tier_architecture.md | 227 | s23iが現行のfast/ACH/detect本番 | false | 本番Sはs27det28c (s23iは例外期限2026-12-30) |
| model_tier_architecture.md | 228 | s24i(将来) | outdated | 削除か歴史と明記 |
| model_tier_architecture.md | 236 | PREFIX_TRAINED_MODELS / EVIDENCE_TRAINED_MODELSに追加 | outdated | 追加先は model_registry |

## 付録 C: 状態を直す文書 (RP-15)
「pending decision」の行のうち、本設計で処置が決まった旗 (flags FL-01・FL-08。例: `LEDGER_SEED_CLUSTER_FILTER` は削除) は、判断待ちにせず結果の行を足す。

| 行うこと | 文書 | 根拠 |
|---|---|---|
| add result line | assign_noprobe.md | ASSIGN_PROBE_FEATURE removed 12-19 (was prod 0) |
| add result line | deep_dive_select.md | DEEPDIVE_ML_PREFILTER final, prod unset |
| add result line | eventnews_random_recall_1203.md | no flag; commentary boundary decided (C) 12-03 in event_identity_definition |
| add result line | geo_rescue_measure.md | GEO_RESCUE_PROMPT prod flat final |
| add result line | graph_consistency_e6.md | no flag |
| add result line | graph_neighborhood_e3.md | no flag |
| add result line | graphrag_e1_rescore.md | no flag |
| add result line | graphrag_e2_edge_precision.md | no flag |
| add result line | ledger_assign_polarity_1128.md | SOURCE_BASIS_COUNTED baked ON 12-25 (was shadow, judging) |
| add result line | ledger_flip.md | no flag |
| add result line | merge_precision_v2.md | no flag |
| add result line | org_alias_d.md | EVENTNEWS_ORG_ALIAS_SOURCE prod pairs final |
| add result line | org_alias_d2.md | same |
| add result line | org_alias_d3.md | same (pairs) |
| add result line | pair_llm_off.md | EVENTNEWS_PAIR_LLM baked (was 1) |
| add result line | pir_focus_v63_switch_eval.md | model switched to s27det28c |
| add result line | s26_eval_syn.md | s26 superseded |
| add result line | s26_linked_teacher_v2.md | teacher data only |
| add result line | s26_ml_gold.md | S26-J-ML not run (planned) |
| add result line | s27_det17_ach.md | superseded by det28c |
| add result line | s27_det17_ach_k6_miss.md | same |
| add result line | s27_det17_ioc_verify.md | same |
| add result line | s27_det19_relabel.md | superseded |
| add result line | s27_teacher_definitions_v2.md | det28c frozen and shipped |
| add result line | seed_filter_combo_1204.md | LEDGER_SEED_E2 baked (was 1, judging) |
| add result line | synthesis_overall_assessment.md | SYNTHESIS_OVERALL_ASSESSMENT prod 1 final |
| add result line | victim_role_probe.md | VICTIM_ROLE_PROBE never registered |
| add result line (abandoned) | pair_judge_v2_union_grouping.md | PAIR_JUDGE_V2_UNION absent; PAIR_JUDGE_V2 removed 12-19 |
| add result line (adopted by user despite volume line failing) | alert_japan_urgent_d1.md | ALERT_JP_URGENT baked 12-25, was prod 1 (registry history; changelog_flags: user decision 12-11) |
| add result line (dropped) | kind_emb.md | no flag; switch cancelled |
| add result line (dropped) | merge_lineage_gate.md | EVENTNEWS_MERGE_LINEAGE_GATE: no registry entry |
| add result line (fail) | detect_decompose_rejudge.md | DETECT_DECOMPOSE / DETECT_WRITER_GATES baked (1) |
| add result line (fail) | geo_rescue_judged.md | superseded by v2; GEO_RESCUE_PROMPT flat, MODE analysis |
| add result line (link to result doc) | claim_support_probe_v2.md | PIR_FOCUS_CLAIM_GATE shadow, 2027-01-15 |
| add result line (never judged, flag removed) | axes_recoverability_fix.md | AXES_RECOVERABILITY_FIX removed 12-25 (was off) |
| add result line (not run, superseded) | org_identity_s26_eval.md | EVENTNEWS_ORG_IDENTITY shadow 2027-01-31 |
| add result line (not run, superseded) | s26_capability_check.md | no flag; s26 superseded |
| add result line (official fail; 11-04 pass is reference) | detect_decompose.md | DETECT_DECOMPOSE baked 12-25 (was 1, after later rejudge) |
| add result line (pass, shipped) | detect_rejudge_v2.md | shipped 11-13, baked 12-25 (1) |
| add result line (superseded, removed) | grok_summary_grounding.md | GROK_SUMMARY_GROUNDING removed 11-28 |
| add result line (undecidable, shipped) | merge_hub_split.md | EVENTNEWS_MERGE_HUB_SPLIT baked (was 1) |
| fix status | docs/actor_identity_cue_design.md | Implemented: src/cti/actor_normalizer.py:has_identity_evidence, resolve_ambiguous_cues; tests/unit/test_actor_identity_cues.py. Proposed genre_words.py was not created (different form) |
| fix status | docs/body_source_state_machine_design.md | B1 shipped (records.py:refetch_attempts), backlog reset in ui/services/body_refetch_backlog.py; paywalled/native_short states (B2) not found in src |
| fix status | docs/event_identity_definition.md | In force. Gap table still names src/cti/alert_dedup_gate.py, deleted b7701a1c (12-19) |
| fix status | docs/eventnews_error_reduction.md | Follow-ups built: src/eventnews/draft_fixes.py cites it; v8_rows/v8_gate and subject schema on |
| fix status | docs/eventnews_focus_redesign.md | F0-F2 built: ui/services/eventnews_focus_job.py, tables in storage/schema_sql.py (grouping_plan_v2 says F0-F2 done); F3+ superseded by grouping_redesign |
| fix status | docs/eventnews_grouping_redesign.md | Stages partly built since: eventnews/identity_decide.py, pair_probe_v3.py, ui/services/one_path_shadow.py (shadow) |
| fix status | docs/eventnews_n21_v8_schema.md | Merged/built: eventnews/v8_rows.py, subject_gate.py, refine_v8.j2; EVENTNEWS_SUBJECT_SCHEMA registry prod 1 |
| fix status | docs/importance_relevance_redesign.md | Much built: cti/importance_v2.py, storage/repo_importance_v2.py (article_importance_v2), routing_v2.py, triage safety net; names absent pipeline/policy_rescue.py |
| fix status | docs/ledger_upstream_fixes_2026_11_17.md | Flags gone: STRICT/ASSIGN_STRONG/IMPL_GROUNDING etc baked ON (a4e57bde 12-25); DUP_RESCUE deleted (91b527f2); cleanup script added 650522a1 |
| fix status | docs/news_filter_ux.md | Implemented: frontend/src/components/news/views.ts, useNewsViews.ts, FilterBar; ui/api/news_views.py |
| fix status | docs/prepositioning_posture_ledger_design.md | assessment/standing.py:ensure_standing_situations runs; flag removed, always ON (0bd6ead7) |
| fix status | docs/settings_consolidation_plan.md | S1-S4, S6 built: frontend/src/pages/ConfigPage.tsx (SirDefinitionsView; S3/S4 comments) |
| fix status | docs/sir_pir_s26_decisions_2026_11_10.md | Decided: appended section "decision 11-28: 1-A at s27"; items 3 already decided 10-04/12; PIR_JUDGE_SIR_WORDING added then baked (71c31f27) |
| fix status | docs/synthesis_length_gate.md | Gate is always ON (grounded/length_gate.py header; d0149014); CLAUSE_CHUNK removed (e4401881) |
| fix status | docs/synthesis_pattern_redesign.md | Built and baked ON: grounded/patterns.py, pattern_render.py, pattern_gates.py (d0149014 12-25) |
| fix status | docs/synthesis_situation_ledger_design.md | Far past B: assessment/stateful.py, forecast.py, standing.py, delta render; SYNTHESIS_STATE final |
| fix status | docs/synthesis_weekly_width_design.md | Implemented: grounded/render.py:_MOVED_SECTION_MAX/_PIR_GUARANTEE_MAX; tests/unit/test_synthesis_weekly_width.py |
| fix status | docs/vocabulary_label_architecture.md | Implemented: src/vocab/registry.py, ui/api/vocabularies.py, frontend VocabGate |
| fix status | docs/design/discrepancy_check_redesign_1226.md | conflict-row gate shipped (8c142a86; EVENTNEWS_CONFLICT_ROWS off=0); split step live (EVENTNEWS_SPLIT_DISCREPANCY judging, prod 1) |
| fix status | docs/design/eventnews_v8_reintegration_1212.md | merged 3396ba21 (12-20); refine_v8.j2, subject_gate.py in tree; EVENTNEWS_SUBJECT_SCHEMA prod 1 |
| fix status | docs/design/feature_consolidation_1218.md | nav grouped, 17 off flags removed (27a0649b), threat-situation page exists; scripts/archive and docs split not done |
| fix status | docs/design/flag_ledger_1218.md | many retired/unified 12-25 (07f1ae72, d656aea8, 2038aee7, 25304d45); 16 named flags gone from registry（12-27 再計算）, 15 shadow + 2 judging remain, several past date |
| fix status | docs/design/kuebiko_holistic_pipeline_redesign_1225.md | implemented: 86696cd8 (entry dedup, title translate), 83bb5df4 (v9-slim + discrepancy step), 803b4351 (n21b_sft). No DPO-named N model registered |
| fix status | docs/design/per_org_record.md | partly: src/cti/victim_record.py, Step.VICTIM_RECORD, SUBJECT_HARM_GATE (flag off, decide_by 12-25); no VICTIM_RECORD* flags or consumers |
| fix status | docs/design/pir_focus_short_answer_teacher.md | v6.3 rubric yaml + focus_v63 on s27 entry in model_registry; teacher used |
| fix status | docs/design/s27_structural_gates_design_1225.md | Phase 0 implemented default-off (3279e59e): 4 flags, state off |
| fix status | docs/design/structure_redesign_1212.md | partly: per-org v5 approved (section 12), one-path merge live, v8 merged, VICTIM_RECORD step; remainder not |
| fix status | docs/handoff/antigravity_migration_1219.md | sections 3-5 stale: s27 switched, off flags deleted, threat page built, ADVERSARY flags gone; setup/bridge sections current (linked from AGENTS.md) |
| fix status | docs/research/llm_training/README.md | listed files exist; omits SYNTHESIS and 5 notes; s24/n20/two-family listed as designs though executed |
| fix status | docs/research/llm_training/SYNTHESIS.md | sections run to 65 (09-21); models described are long superseded |
| history | docs/design/n21_quality_targets_1220.md | N slot now n21b_sft; memo is past its switch |
| history | docs/design/overdue_shadow_flags_1212.md | superseded by flag_ledger_1218 and 12-25 retirements; 20 of its 38 flags no longer in registry（12-27 再計算） |
| history | docs/design/s27_upstream_first_plan_1217.md | s27det28c trained and in RESIDENT_SLOTS (bdc87b8c); IOC defang flag prod 1 |
| history | docs/handoff/n21_stage1_findings_1224.md | teacher built, n21b trained; N switched (803b4351) |
| history | docs/handoff/n21_stage2_1224.md | n21a11 then n21b trained; n21b_sft in prod registry |
| history | docs/handoff/n21_upstream_fixes_1224.md | N switched; but SPOTLIGHT_TAIL_V2 still shadow (list says set 1) |
| history | docs/handoff/n21a11_ab_eval_1224.md | superseded by n21b_sft switch |
| history | docs/handoff/n21b_upstream_plan_1225.md | superseded by holistic design; n21b_sft registered 803b4351; FACTS 25 / 8192 in v8_rows |
| history | docs/handoff/release_checklist_n21_s27_1224.md | S switched (bdc87b8c), N switched (803b4351) |
| history | docs/handoff/s27_blind_retry_1224.md | superseded same day by s27_blind_run_1224 and later det27/28c |
| history | docs/handoff/s27_blind_run_1224.md | run complete (sec 6); decisions overtaken by det22-det28c |
| history | docs/handoff/s27_det22_1224.md | s27det28c trained and resident |
| history | docs/handoff/s27_det23_1224.md | same |
| history | docs/handoff/s27_det24_1224.md | same (det28c used) |
| history | docs/handoff/s27_det25_1224.md | same |
| history | docs/handoff/s27_det26_1224.md | same |
| history | docs/handoff/s27_det27_1224.md | same; claim_guard fix in main (0a499af5) |
| history | docs/handoff/s27_det28c_1224.md | kuebiko-sft:s27det28c in RESIDENT_SLOTS |
| history | docs/handoff/s27_freeze1227_1224.md | later det28c trained |
| history | docs/handoff/s27_n21_fix_plan_1224.md | executed: det22-det28c and n21 a11/n21b |
| history | docs/handoff/s27_n21_handoff_1220.md | tasks done; both slots switched |
| history | docs/handoff/s27det28c_ab_eval_1225.md | switched same day (bdc87b8c) |
| history | docs/handoff/s27det28c_cutover_and_weakness_plan_1225.md | matches registry (S=s27det28c) and flags; N later moved to n21b |
| history | docs/handoff/s27det28c_switch_readiness_1225.md | applied same day (bdc87b8c) |
| history | docs/research/llm_training/base_model_selection.md | no implementation claim; base stayed Gemma |
| history | docs/research/llm_training/n20_plan.md | n20r/n20rd registered and deployed, since replaced by n21b_sft |
| history | docs/research/llm_training/n_series_plan_v3.md | n19 to n21b history; plan overtaken |
| history | docs/research/llm_training/narrative_base_candidates.md | N slot is a Gemma 4 SFT; study overtaken |
| history | docs/research/llm_training/next_models_s22_n20.md | later generations shipped; says GraphRAG Spotlight flag off but SPOTLIGHT_GRAPH_CONTEXT removed 12-19 |
| history | docs/research/llm_training/s24_plan.md | s24b/s24c onward registered; S now s27det28c |
| history | docs/research/llm_training/sft_transfer_failure_diagnosis.md | n16 era; later training on cloud recipe |
| history | docs/research/llm_training/training_recipe_v2.md | recipe used by later runs; runaway guard shipped (ff5ea29a, per doc) |
| history | docs/research/llm_training/two_family_plan.md | two resident slots in model_registry.RESIDENT_SLOTS |
| move to history | docs/dashboard_redesign_intelligence_overview.md | Premise superseded: /app is dashboard and /app/intel redirects to /app/threat-situation (frontend/src/App.tsx:~70); forecast lifecycle exists (assessment/forecast.py) |
| move to history | docs/entity_pipeline_inventory.md | 07-29 snapshot: gaps 8-10 later handled by body_source work; actor yaml moved to config/cti/; judgment classifier and many flag bake-ins since |
| move to history | docs/eventnews_grouping_plan_v2.md | Successor is eventnews_grouping_redesign.md; still cited by fill_rate_audit.py, tools/ml_s_dependency.py |
| move to history | docs/feed_probe_2026_05_23.md | One-off 19-site probe; no code consumer |
| move to history | docs/grok_prompts/README.md | Banner matches; names absent src/grok/task_def.py |
| move to history | docs/grok_prompts/slot1_x_native_signal_v3.1.md | 2-slot prompts superseded per grok_prompts/README banner (9 DB tasks); refers to retired feed reader |
| move to history | docs/grok_prompts/slot2_jp_asia_signal_v2.md | 2-slot prompts superseded per grok_prompts/README banner (9 DB tasks); refers to retired feed reader |
| move to history | docs/ml_and_self_improvement_assessment.md | Companion to failed self-tuning record |
| move to history | docs/notification_push_pull_redesign.md | Implemented since (morning/evening brief in pipelines.yaml); WEB_ONLY_DISPOSITION gone; routing now V2; config/routing_rules.yaml absent |
| move to history | docs/ops/job_schedule_review_2026_09_15.md | render.py:_MOVED_SECTION_MAX / _PIR_GUARANTEE_MAX exist; monthly since retired |
| move to history | docs/org_identity_s26_switch.md | Flags removed and baked ON (af8df9b7 12-25); neither name in src |
| move to history | docs/organic_integration_audit_2026_07_12.md | Point-in-time audit; several items done (fill_rate_audit.py, .git mount gone, CrewAI removed) |
| move to history | docs/overdue_flags_1210.md | Superseded by 12-19/25 removals and bake-ins (e.g. LEDGER_* rows); registry is SSoT |
| move to history | docs/self_evolving_tuning_design.md | src/tuning/ and train_head.py absent, consistent with withdrawal |
| move to history | docs/self_improvement_literature_survey.md | Consistent with withdrawal |
| move to history | docs/source_wizard_visual_picker_plan.md | Implemented: GET /api/v1/sources/proxy_page (ui/api/sources.py), VisualSelectorPicker.tsx in AddSourceWizardV2; test is tests/unit/test_source_proxy.py |
| move to history | docs/surfaces_remediation_design_2026_07_16.md | Implemented in part/whole (T axis dropped from prompts; scripts/backfill_pmesii_i_infra.py cites it); pmesii_t still passed by ui/api/eventnews.py:224. Not all 7 items verified |
| move to history | docs/synthesis_assessment_architecture.md | assessment/context.py exists; monthly retirement noted; weekly_recap.j2 gone. Superseded by situation ledger |
| move to history | docs/synthesis_reliability_redesign.md | Implemented: grounded pipeline; SYNTHESIS_GROUNDED final. Old generator.py still present |
| move to history | docs/tagging_landscape_survey_2026_07.md | Dated survey; tag_registry.yaml now config/cti/; P4 not re-verified |
| move to history | docs/value_improvement_roadmap.md | Stale: R0 routing idea since removed; items marked pending partly exist (spotlight delivery, forecasts, STIX redesign) |
| pending decision (=1 adoption check left open) | summary_embed_fill_replay.md | SUMMARY_EMBED_FILL absent from code env reads |
| pending decision (AXES_LOW_JP_BREACH; coherence flags.md says line 3 failed, set off) | delivery_audit_fixes_1128.md | DEDUP_VICTIM_PRIMARY/ROOT_DELIVERED unified always-on 12-25; AXES_LOW_JP_BREACH shadow, 12-05 passed |
| pending decision (I-4 reconfirm with committed line) | dedup_rule_i2_i4.md | DEDUP_RULE_SHADOW baked (was prod 1); I-4 not applied |
| pending decision (P1 14-day judgement due 12-27) | vuln_notability_1213.md | no flag; live in src/cti/vuln_notability.py |
| pending decision (adopt v5 as teacher/record; doc asks user) | per_org_record_v5_pilot.md | not productionised |
| pending decision (both overdue) | semantic_gates_v1.md | ARTICLE_SCOPE_GATE, CLAIM_DIRECTION_PROBE shadow, 12-12 passed |
| pending decision (first round 12-01 passed, not run) | geo_leadlag_monthly.md | HOSTILE_FETCH_POLICY prod 1; only a dry run 11-06 in data/eval |
| pending decision (gate flag overdue) | article_scope_v2.md | ARTICLE_SCOPE_GATE shadow, decide_by 12-12, prod unset |
| pending decision (judge date passed) | pir_focus_claim.md | PIR_FOCUS_CLAIM_GATE shadow 2027-01-15; P0-11-JUDGE planned 12-08 |
| pending decision (next volume-threshold prereg proposed, none found) | eventnews_field_embed_candidates.md | not adopted |
| pending decision (overdue flags) | shadow_flags_review_1128.md | several overdue: CLOSURE_RECHECK, HOSTILE_PROMPT_FRAMING (12-04), GEO_RESCUE_DEFER (12-05), JP floor (12-12); PIPELINE/JOB/CLAIM_GATE/RETAIN_LINES 2027-01-15 |
| pending decision (overdue) | ledger_seed_cluster_filter.md | LEDGER_SEED_CLUSTER_FILTER shadow 12-12 passed |
| pending decision (overdue) | seed_probe_confirm_1203.md | LEDGER_SEED_PROBE shadow 12-12 passed |
| pending decision (overdue) | semantic_gates_v2.md | ARTICLE_SCOPE_GATE shadow 12-12 passed |
| pending decision (overdue) | translate_slots_1212.md | TRANSLATE_IDENTIFIER_SLOTS / QUANTITY_SLOTS prod 0 shadow, 12-19 passed |
| pending decision (replay due 12-28) | o3_alerts.md | no flag; O3-ALERT-REPLAY planned, due 12-28 |
| pending decision (round-2 judging overdue) | jp_victim_importance_floor.md | JP_VICTIM_IMPORTANCE_FLOOR shadow, judging, 12-12 passed |
| pending decision (run or drop; date passed) | cnru_translate.md | TRANSLATE_FIDELITY_GATE ident final; no run found (plan ledger planned, due 12-11) |
| pending decision (run or mark superseded) | thin_body_s.md | SW to s26/s27 done |
| pending decision (seed flags overdue) | evidence_link_probe.md | LEDGER_SEED_PROBE shadow 12-12 passed; CLUSTER_FILTER shadow 12-12 passed |
| pending decision (user choice listed in §3) | triage_value_probe.md | no change |

## 付録 D: top-level の script の行き先 (RP-14)

### keep (78)
ask_claude.py, audit_prompt_prohibitions.py, audit_triage_calibration.py, backfill_body_ja.py, backup_local_files.sh, backup_loop.sh, build_mirror.sh, build_org_alias_dict.py, build_public_downloads.py, build_public_site.sh, check_model_end_state.py, check_s_switch_ml.py, check_unpushed_private_terms.sh, claude_bridge_entrypoint.sh, claude_code_bridge.py, cleanup_self_duplicate_rows.py, cleanup_stale_actor_entities.py, deploy_mirror.sh, deploy_mirror_redirect.sh, deploy_public_site.sh, deploy_site.sh, eval_goldset.py, eventnews_stale_regen.py, export_mirror.py, export_public_site.py, fetch_stix_schemas.sh, gen_ne_basemap.py, generate_pwa_icons.py, generation_length_report.py, gpu_eval_lock.sh, grok_extract_cookies.py, grok_login.py, ingest_geonames_admin1.py, ingest_geonames_cities.py, ingest_ransomware_live.py, ingest_wikidata_orgs.py, install_claude_bridge_launchagent.sh, install_mirror_launchagent.sh, install_orbstack_watchdog_launchagent.sh, install_public_site_launchagent.sh, install_weekly_adjudicate_launchagent.sh, merge_actor_id.py, merge_duplicate_situations.py, orbstack_watchdog.sh, pair_shift_report.py, post_switch_check.py, preview_mirror.sh, promote_standing_questions.py, push_guard_terms.example.txt, readonly_conn.py, refetch_stumps.py, renormalize_malware.py, renormalize_victim_countries.py, renormalize_victim_sectors.py, restore_db.sh, retro_merge_events.py, retro_split_events.py, revalidate_actor_mentions.py, run_weekly_adjudicate.sh, sample_focus_vetoes.py, setup.sh, show_pair_shadow.py, standing_proximity_report.py, sync_agent_config.sh, train_deep_dive_ml.py, train_detect_ml.py, train_geo_rescue_model.py, train_pair_judge_v2.py, train_pair_judge_v3.py, train_pair_model.py, train_relation_model.py, train_severity_s3_model.py, triage_drift_check.py, undo_event_merge.py, verify_prompt_cutover.py, weekly_adjudicate.py, weekly_flow_review.py, weekly_routing_check.py

### training (32)
assemble_dpo_pairs.py, assemble_sft_dataset.py, audit_teacher_datasets.py, build_ach_teacher_from_db.py, build_dpo_student_outputs.py, build_sft_teacher_ach.py, build_sft_teacher_axes.py, build_sft_teacher_deep_dive.py, build_sft_teacher_detect.py, build_sft_teacher_pir_focus.py, build_sft_teacher_s2.py, build_sft_teacher_spotlight.py, build_sft_teacher_summaries.py, build_sft_teacher_synthesis.py, build_sft_teacher_triage.py, build_sft_teacher_victim_record_v5.py, build_sft_teacher_victim_record_v51.py, filter_spotlight_teacher.py, harvest_deep_dive_labels.py, mlx_fused_to_hf.py, replay_detect_prefilter.py, rerender_sft_teacher_prompts.py, s_switch_measure.py, s_switch_retrain.py, sft_gate_guard.py, sft_gate_n20_schemas.py, sft_gate_schemas.py, sft_quality_gate.py, show_draft_pairs.py, thin_gold.py, train_assign_model.py, train_orpo_masked.py

### archive (88)
apply_m3b_routing_rules.py, apply_pir_signal_first_poc.py, apply_triage_boundary_rules.py, backfill_ach_coherence.py, backfill_actor_canonical.py, backfill_article_bodies.py, backfill_article_embeddings.py, backfill_article_entities.py, backfill_article_feed_url.py, backfill_axes.py, backfill_derived_tags.py, backfill_editorial_stance.py, backfill_event_date.py, backfill_event_date_precision.py, backfill_eventnews_sonnet.py, backfill_evidence_assessments.py, backfill_forecast_presented.py, backfill_forecast_unevaluated.py, backfill_geopolitical_intent.py, backfill_grok_source_identity.py, backfill_grok_titles.py, backfill_intent.py, backfill_involved_country.py, backfill_mention_tags.py, backfill_original_title.py, backfill_pmesii_i_infra.py, backfill_publication_event_basis.py, backfill_ransomware_relative_urls.py, backfill_sanitize_remediation.py, backfill_sitemap_published.py, backfill_situation_track.py, backfill_subject_actors.py, backfill_subject_llm.py, backfill_summary_embeddings.py, backfill_uat_apt_provisional.py, backfill_victim_city.py, backfill_victim_country.py, backfill_weekly_synthesis.py, build_sft_teacher_victim_record.py, cleanup_ambiguous_actor_entities.py, cleanup_article_entities.py, detach_roundups.py, enable_all_pir_spotlight.py, enrich_actors_from_mitre.py, eventnews_backfill.py, eventnews_regroup.py, expand_countries_from_cldr.py, expansion_batch_1_observation.sql, expansion_batch_2_observation.sql, extract_prompt_blocks.py, focus_replay.py, import_severity_axes_jsonl.py, ledger_assign_fixes_replay.py, ledger_cleanup_1118.py, ledger_revision_grounding_replay.py, m3b_routing_replay.py, mark_thin_reprocessed_rows.py, mark_weak_evidence.py, migrate_event_to_standing.py, migrate_existing_pir.py, migrate_sqlite_to_pg.py, phase5l_replay.py, purge_actor_names_as_malware.py, purge_ai_platform_tools.py, purge_geopolitical_provisional.py, purge_llm_ioc_noise.py, purge_non_actor_provisional.py, purge_non_adversary_campaigns.py, purge_replay_revisions.py, purge_source_reference_iocs.py, purge_unsupported_ttps.py, purge_vendor_victim_org.py, rebuild_pir_entities.py, reclassify_pmesii.py, recover_db.py, recover_thin_body_articles.py, redetect_actor_entities.py, render_pir_answer_prototype.py, repair_json_tail_remediation.py, repair_source_attribution.py, requeue_dns_unsafe_url.py, requeue_mojibake_bodies.py, restore_dedup_urls.py, restore_standing_questions.py, retitle_mismatched_articles.py, retro_victim_country_fill.py, retro_victim_country_gate.py, translate_actor_summaries.py

### archive/research (89)
ab_consolidated_judgment.py, analyze_detect_goldset.py, audit_llm_axes.py, build_deep_dive_frozen.py, build_deep_dive_goldset.py, build_detect_goldset.py, build_eval_1224_v2.py, build_keyfact_sheets.py, build_synthesis_judge_set.py, calibrate_fidelity.py, calibrate_probes.py, characterize_arm_difference.py, check_judge_negative_control.py, check_pair_ml_cutover.py, compare_embedding_models.py, compare_spotlight_models.py, dc_candidate_reach.py, dc_embed_reach.py, dc_external_eval.py, dc_pair_embed_lr.py, dc_proposer_eval.py, dc_verifier_probe.py, diag_llm_primary_actor.py, dry_run_deep_dive.py, dump_consolidated_sample.py, dump_judgment_groundtruth.py, eval_base_candidate_triage.py, eval_ctibench.py, eval_dedup_real.py, eval_deep_dive_frozen.py, eval_detect_ml_gold.py, eval_detect_ml_timesplit.py, eval_entity_norm_replay.py, eval_eventnews_entity_gate.py, eval_i58_pir_judge_gold.py, eval_i58_severity_axes.py, eval_judgment_subject_recall.py, eval_n21_ab.py, eval_org_identity_replay.py, eval_s27_ab.py, eval_sft_ollama.py, eval_spotlight_frozen.py, eval_synthesis_judge_set.py, eval_translate_fidelity_replay.py, eval_translate_passthrough_replay.py, evaluate_pmesii.py, eventnews_replay.py, graphrag_ach_compare.py, graphrag_crossdomain_probe.py, graphrag_eventnews_compare.py, graphrag_null_probe.py, graphrag_spotlight_compare.py, graphrag_spotlight_local.py, graphrag_synthesis_compare.py, grok_backfill.py, judge_ab_opus.py, judge_eventnews_pairwise.py, judge_eventnews_pbp.py, judge_keyfact_coverage.py, judge_synthesis_pairwise.py, keyfact_lib.py, measure_geo_rescue_prompt.py, measure_grounding_verifier.py, measure_judgment_model.py, merge_input_replay.py, pair_same_input_control.py, probe_feed_availability.py, probe_jp_source_candidates.py, replay_geo_hint.py, replay_seed_cluster_filter.py, replay_vuln_notability.py, report_detect_ml_backtest.py, review_keyfact_judgments.py, run_pir_llm_judge.py, sample_pmesii_for_label.py, shadow_subject_gate.py, summarizer_diff_contract.py, synthesis_overall_replay.py, synthesis_patterns_replay.py, test_triage.py, triage_boundary_ab.py, triage_boundary_ab_score.py, verify_add_source_against_existing.py, verify_add_source_v2.py, verify_duplicate_rewrite.py, verify_feed_urls.py, verify_pir_migration.py, verify_pir_signal_first.py, verify_summarizer_rubric.py

## 付録 E: ブランチ (RP-13)
ahead/behind は main との差。一致は patch-id か (作者日時, 題)。backup に含まれる commit は数えない。
| 枝 | 最終 commit | ahead | behind | 祖先 | 書換前 main に無い commit で一致 | 一致なし | worktree | 判定 |
|---|---|---|---|---|---|---|---|---|
| backup/pre-sanitize-1205 | 2026-12-05 | 386 | 745 | no | 39 | 0 | - | bundle の確認後 30 日で削除 |
| backup/pre-sanitize-1227 | 2026-12-27 | 730 | 737 | no | 378 | 0 | - | bundle の確認後 30 日で削除 |
| chore/shadow-cleanup-1128 | 2026-11-28 | 183 | 745 | no | 0 | 0 | auto-post-shadowclean | bundle の後に削除 (main に入っている) |
| deferred/alert-p1-p2 | 2026-10-12 | 1 | 1411 | no | 0 | 1 | - | keep (owner deferred) |
| design/coherence-review-1227 | 2026-12-27 | 4 | 0 | no | 0 | 4 | dc-doc-1227 | keep (この作業) |
| docs/s27-sweep-handoff-1224 | 2026-12-24 | 599 | 737 | no | 0 | 0 | s27-sweep-handoff-1224 | bundle の後に削除 (main に入っている) |
| feat/alert-decisions-1129 | 2026-11-29 | 342 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| feat/article-time-contract | 2026-11-16 | 0 | 926 | yes | 0 | 0 | auto-post-wt-time | bundle の後に削除 (main に入っている) |
| feat/article-time-contract-1128 | 2026-11-28 | 124 | 745 | no | 0 | 0 | auto-post-atc1128 | bundle の後に削除 (main に入っている) |
| feat/claim-direction-gate | 2026-11-10 | 6 | 1000 | no | 6 | 0 | auto-post-cdg | bundle の後に削除 (main に入っている) |
| feat/claim-direction-gate-1128 | 2026-11-28 | 168 | 764 | no | 0 | 0 | auto-post-cdg1128 | bundle の後に削除 (main に入っている) |
| feat/claim-probe-v2 | 2026-11-28 | 290 | 745 | no | 0 | 1 | auto-post-wt-claimprobe | research archive (tag archive/<name>) |
| feat/claude-via-bridge | 2026-12-24 | 597 | 737 | no | 0 | 0 | claude-via-bridge | bundle の後に削除 (main に入っている) |
| feat/cve-not-ioc | 2026-11-15 | 2 | 958 | no | 0 | 2 | auto-post-wt-cve | research archive (tag archive/<name>) |
| feat/detect-claim-task-marker | 2026-11-11 | 1 | 990 | no | 0 | 1 | auto-post-wt-dcmarker | research archive (tag archive/<name>) |
| feat/detect-priority-seed-probe | 2026-12-04 | 383 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| feat/eventnews-attribution-gate | 2026-11-15 | 0 | 949 | yes | 0 | 0 | auto-post-wt-enattr | bundle の後に削除 (main に入っている) |
| feat/eventnews-v8-subject | 2026-11-16 | 0 | 947 | yes | 0 | 0 | auto-post-wt-env8 | bundle の後に削除 (main に入っている) |
| feat/grouping-one-path | 2026-11-28 | 314 | 745 | no | 0 | 0 | auto-post-onepath | bundle の後に削除 (main に入っている) |
| feat/ledger-counted-split | 2026-11-28 | 120 | 764 | no | 0 | 0 | auto-post-ledger-split | bundle の後に削除 (main に入っている) |
| feat/ledger-seed-probe | 2026-11-29 | 339 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| feat/merge-cannot-link-undone | 2026-12-12 | 467 | 745 | no | 0 | 0 | agent-ae890144182f700ef | bundle の後に削除 (main に入っている) |
| feat/mirror-sharded-details | 2026-11-28 | 239 | 745 | no | 0 | 0 | auto-post-shard | bundle の後に削除 (main に入っている) |
| feat/n21-v8-gate | 2026-11-28 | 0 | 943 | yes | 0 | 0 | auto-post-wt-n21gate | bundle の後に削除 (main に入っている) |
| feat/one-path-live | 2026-12-12 | 458 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| feat/org-alias-asof | 2026-11-10 | 7 | 996 | no | 0 | 5 | auto-post-wt-orgasof | research archive (tag archive/<name>) |
| feat/pir-judge-sir-wording | 2026-11-28 | 121 | 764 | no | 0 | 0 | auto-post-wt-sirword | bundle の後に削除 (main に入っている) |
| feat/plan-step9-1128 | 2026-11-28 | 128 | 764 | no | 0 | 0 | auto-post-step9 | bundle の後に削除 (main に入っている) |
| feat/probe-gemma4-format | 2026-11-28 | 284 | 745 | no | 0 | 0 | auto-post-wt-probefmt | bundle の後に削除 (main に入っている) |
| feat/runtime-flag-registry | 2026-11-27 | 2 | 799 | no | 2 | 0 | agent-a3057f85d731076ee | bundle の後に削除 (main に入っている) |
| feat/semantic-gates | 2026-11-28 | 322 | 745 | no | 0 | 0 | auto-post-semgates | bundle の後に削除 (main に入っている) |
| feat/sft-gate-defects-1128 | 2026-11-28 | 162 | 764 | no | 0 | 1 | auto-post-wt-gatedef1128 | research archive (tag archive/<name>) |
| feat/shadow-event-sink | 2026-11-27 | 1 | 799 | no | 1 | 0 | agent-a4936f7b49bd94f2c | bundle の後に削除 (main に入っている) |
| feat/source-basis-counted-shadow | 2026-11-28 | 121 | 764 | no | 0 | 0 | auto-post-sbc | bundle の後に削除 (main に入っている) |
| feat/standing-type-capability | 2026-11-10 | 2 | 1000 | no | 0 | 2 | auto-post-wt-capability | research archive (tag archive/<name>) |
| feat/summary-embed-fill | 2026-11-28 | 305 | 745 | no | 0 | 4 | auto-post-embfill | research archive (tag archive/<name>) |
| feat/synthesis-overall-assessment | 2026-11-28 | 283 | 745 | no | 0 | 0 | auto-post-overall | bundle の後に削除 (main に入っている) |
| feat/time-consumers | 2026-11-16 | 0 | 939 | yes | 0 | 0 | auto-post-wt-time-consumers | bundle の後に削除 (main に入っている) |
| feat/time-ingest | 2026-11-16 | 0 | 941 | yes | 0 | 0 | auto-post-wt-time-ingest | bundle の後に削除 (main に入っている) |
| feat/time-llm | 2026-11-16 | 0 | 941 | yes | 0 | 0 | auto-post-wt-time-llm | bundle の後に削除 (main に入っている) |
| feat/translate-identifier-slots | 2026-12-12 | 501 | 745 | no | 0 | 0 | agent-a8ce247cb88792b63 | bundle の後に削除 (main に入っている) |
| feat/translate-range-scale | 2026-11-15 | 3 | 961 | no | 0 | 3 | auto-post-wt-rangescale | research archive (tag archive/<name>) |
| feat/victim-record-task | 2026-12-12 | 470 | 745 | no | 0 | 0 | agent-ac6366b9318b798be | bundle の後に削除 (main に入っている) |
| fix/atomic-m3 | 2026-11-04 | 8 | 1056 | no | 1 | 7 | - | superseded -> delete |
| fix/atomic-m3-1128 | 2026-11-28 | 121 | 764 | no | 0 | 0 | auto-post-m3 | bundle の後に削除 (main に入っている) |
| fix/axes-replace-atomic-pg | 2026-11-28 | 128 | 764 | no | 0 | 0 | auto-post-axes | bundle の後に削除 (main に入っている) |
| fix/delivery-1203 | 2026-12-03 | 372 | 745 | no | 0 | 0 | auto-post-wt-delivery | bundle の後に削除 (main に入っている) |
| fix/eventnews-output-1128 | 2026-11-28 | 203 | 745 | no | 0 | 0 | auto-post-en1128 | bundle の後に削除 (main に入っている) |
| fix/eventnews-output-1128-dup | 2026-11-28 | 203 | 745 | no | 0 | 0 | auto-post-en1128dup | bundle の後に削除 (main に入っている) |
| fix/fillrate-geo | 2026-11-05 | 1 | 1033 | no | 0 | 1 | agent-a1016422aa3a08cac | superseded by data ledger DA-02 |
| fix/grok-fetch-1203 | 2026-12-03 | 349 | 745 | no | 0 | 0 | auto-post-grok-1203 | bundle の後に削除 (main に入っている) |
| fix/ledger-evidence-counted-rows | 2026-11-28 | 114 | 764 | no | 1 | 0 | auto-post-counted | bundle の後に削除 (main に入っている) |
| fix/output-audit-data-1128 | 2026-11-28 | 208 | 745 | no | 0 | 0 | auto-post-oad1128 | bundle の後に削除 (main に入っている) |
| fix/output-audit-delivery-1128 | 2026-11-28 | 205 | 745 | no | 2 | 1 | auto-post-oadeliv1128 | superseded -> delete |
| fix/output-audit-delivery-1128-r | 2026-11-28 | 246 | 745 | no | 0 | 0 | auto-post-oadeliv1128r | bundle の後に削除 (main に入っている) |
| fix/prod-defects-1128 | 2026-11-28 | 190 | 745 | no | 0 | 0 | auto-post-wt1128 | bundle の後に削除 (main に入っている) |
| fix/sft-gate-n21-1204 | 2026-12-04 | 380 | 745 | no | 0 | 0 | auto-post-wt-gaten21 | bundle の後に削除 (main に入っている) |
| fix/shadow-log-gaps-1128 | 2026-11-28 | 105 | 764 | no | 2 | 0 | auto-post-wt-1128 | bundle の後に削除 (main に入っている) |
| fix/synthesis-audit-1128 | 2026-11-28 | 274 | 745 | no | 0 | 0 | auto-post-synth1128 | bundle の後に削除 (main に入っている) |
| fix/truncated-weekly-and-thin-rows | 2026-11-28 | 120 | 764 | no | 0 | 0 | auto-post-wt-trunc | bundle の後に削除 (main に入っている) |
| fix/victim-country-fill-v2 | 2026-11-28 | 180 | 745 | no | 0 | 0 | auto-post-wt-vcf2 | bundle の後に削除 (main に入っている) |
| integ/1128c | 2026-11-28 | 152 | 764 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1128d | 2026-11-28 | 167 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1128e | 2026-11-28 | 218 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1128f | 2026-11-28 | 233 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1128g | 2026-11-28 | 241 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1128h | 2026-11-28 | 250 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1128i | 2026-11-28 | 279 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1128j | 2026-11-28 | 295 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1129a | 2026-11-28 | 331 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1129b | 2026-11-29 | 339 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1129c | 2026-11-29 | 346 | 745 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| integ/1203a | 2026-12-03 | 354 | 745 | no | 0 | 0 | auto-post-integ | bundle の後に削除 (main に入っている) |
| worktree-agent-a0c69cf7da25cd028 | 2026-12-17 | 517 | 745 | no | 0 | 0 | agent-a0c69cf7da25cd028 | bundle の後に削除 (main に入っている) |
| worktree-agent-a5b189758c1d40d22 | 2026-12-17 | 517 | 745 | no | 0 | 0 | agent-a5b189758c1d40d22 | bundle の後に削除 (main に入っている) |
| worktree-agent-a5bcbe5aec0203459 | 2026-12-17 | 522 | 745 | no | 0 | 0 | agent-a5bcbe5aec0203459 | bundle の後に削除 (main に入っている) |
| worktree-agent-a8ce247cb88792b63 | 2026-11-22 | 0 | 799 | yes | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| worktree-agent-ac6366b9318b798be | 2026-11-22 | 0 | 799 | yes | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| worktree-agent-acd7beab7d258f749 | 2026-12-17 | 517 | 745 | no | 0 | 0 | agent-acd7beab7d258f749 | bundle の後に削除 (main に入っている) |
| worktree-agent-ad4b7db15f141912c | 2026-12-17 | 517 | 745 | no | 0 | 0 | agent-ad4b7db15f141912c | bundle の後に削除 (main に入っている) |
| worktree-agent-ae890144182f700ef | 2026-11-22 | 0 | 799 | yes | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| worktree-agent-af6010d5c03d9fb62 | 2026-11-04 | 10 | 1056 | no | 1 | 9 | agent-af6010d5c03d9fb62 | superseded -> delete |
| worktree-blocked-feed-summary-fallback | 2026-12-25 | 681 | 737 | no | 0 | 0 | blocked-feed-summary-fallback | bundle の後に削除 (main に入っている) |
| worktree-dc-doc-1227 | 2026-12-27 | 729 | 737 | no | 0 | 0 | - | bundle の後に削除 (main に入っている) |
| worktree-dc-redesign-1226 | 2026-12-27 | 707 | 737 | no | 0 | 0 | dc-redesign-1226 | bundle の後に削除 (main に入っている) |
| worktree-ua-auto-update | 2026-12-26 | 702 | 737 | no | 0 | 0 | ua-auto-update | bundle の後に削除 (main に入っている) |

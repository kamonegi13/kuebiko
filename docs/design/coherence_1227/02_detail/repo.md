# 詳細設計: 文書・規則・テスト・リポジトリ衛生 (repo)

> [全体の整合の立て直し](../README.md) の詳細設計 — 文書・テスト・リポジトリ。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案（未承認）。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約 (10 行)
- 対象: ledger の RP-01〜RP-22 (22 件)。行番号は main e04164b4 (2026-12-27 確認)。
- 仕組み: M11 (置き換えの完了の定義) と M12 (緑の基準線) を全部書いた。
- main の単体テストは 45 件が本当に失敗し、6 件が環境依存で失敗する。全件の直し方を下の表に書いた。
- 多くは 12-25 の「旗の焼き込み」でテストと script を直さなかったもの。
- 本番の不具合の芽が 2 件 (RP-02 shadow が止める、RP-03 指示文が本番に届かない)。
- 自動の関門は pre-commit・pre-push・CI の 3 段。
- AGENTS.md は節番号 (§1〜§14) を変えずに短くする。
- ブランチの掃除は bundle を作ってから行う (戻せる)。
- ファイルの分割は計画しない。大きさが増えないことだけをテストする。
- 利用者の判断: 6 件 (末尾の一覧)。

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
2. `_isolate_dotenv`: `monkeypatch.setitem(AppConfig.model_config, "env_file", None)` と `monkeypatch.delenv("DATABASE_URL", raising=False)`。
3. `_isolate_data_dir`: `monkeypatch.setattr(RunHistoryRepository.__init__, "__defaults__", (tmp_path / "run_history.db",))`。`src/ui/services/{jp_ci_board,situation}.py` の `DEFAULT_DB_PATH` と `src/storage/records.py` の `DEFAULT_DB_PATH` も同じ値に置き換える。`tests/unit/test_eval_assets.py` は出力先に `tmp_path` を渡す。
`pyproject.toml` `[tool.pytest.ini_options]` に `markers = ["pg: needs a docker postgres"]` を足す。`tests/unit/test_fill_rate_audit_sql_pg.py` に `pytestmark = [pytest.mark.pg, pytest.mark.skipif(os.environ.get("KUEBIKO_PG_TESTS") != "1", reason="set KUEBIKO_PG_TESTS=1")]`。
`test_ui_app.py` の health-status 2 件と Anthropic/bridge を呼ぶ 5 件は、遮断のもとで通ることを確かめる。通らなければ該当 client の method を monkeypatch する。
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
| `test_eventnews_generator.py::TestGenerateDraft::test_generate_draft_returns_llm_structured_output` | B 01a00bb6 | `monkeypatch.setattr("src.eventnews.anchored_generator.generate_anchored_draft", fake)`。fake は draft を返す async 関数。`schema is EventNewsDraft` の確認と `result is draft` を「`result.headline == "h"` と fake が 1 回呼ばれた」にする (未試行) |
| `test_eventnews_hourly.py::test_frequency_cap_denominator_covers_the_window` | B 286253bc | `normalized = join_entity_key("victim_org", "Common Corp.")[1]` (`from src.eventnews.grouping import join_entity_key`) (試行成功) |
| `test_eventnews_list_dedup.py::TestGenerateDraftWiring::test_clean_draft_passes_through_unchanged` | B 01a00bb6 | `TestGenerateDraftWiring` を消し、同じ 2 挙動を `dedup_draft(draft)` の直接呼び出しの test にする (未試行) |
| `test_eventnews_list_dedup.py::TestGenerateDraftWiring::test_looped_unknowns_are_collapsed` | B 01a00bb6 | `TestGenerateDraftWiring` を消し、同じ 2 挙動を `dedup_draft(draft)` の直接呼び出しの test にする (未試行) |
| `test_eventnews_tail_gate.py::test_all_empty_tail_is_resampled_and_best_taken` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_eventnews_tail_gate.py::test_limit_reached_keeps_draft_and_passes_through` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_eventnews_tail_gate.py::test_non_empty_tail_is_not_resampled` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_eventnews_tail_gate.py::test_truncated_draft_skips_resampling` | B 01a00bb6 | generate_draft を呼ぶ 4 test と `_FakeLLM`・`_member`・`_run` を消す。`TestTailAllEmpty` は残す。`MAX_RESAMPLES` も消す |
| `test_gate_branch_provenance_allowed_multi.py` | E | `data/mlx/s27_teacher/gate_branch/sft_quality_gate.py` が無ければ `pytest.skip(..., allow_module_level=True)` |
| `test_gpu_b_detect_runtime.py::test_raising_arm_is_recorded_as_failure_not_empty_success` | S a35049da | `scripts/gpu_window/detect_arms.py`: 233 行の import を `decide_detect` だけにし、255-257 行の `if arm.name == "current":` の塊を消す (試行成功) |
| `test_gpu_b_detect_runtime.py::test_timeout_is_recorded_as_failure` | S a35049da | `scripts/gpu_window/detect_arms.py`: 233 行の import を `decide_detect` だけにし、255-257 行の `if arm.name == "current":` の塊を消す (試行成功) |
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
mypy は 33 件・20 ファイル (一覧は ledger T2)。順:
1. 失敗テストの修正で消える分 (`mode`・`FLAG`・`ENV_FLAG`)。
2. 名前の移動: `test_merge_cannot_link:169` `test_ua_health:286,287,326` `test_eventnews_version_monotonic:153` は定義元の module から import。
3. 型の不整合: `test_dedup_judge:132` (`source_type` を消す)、`test_data_processing_guards:112,136` (`url` を消す)、`test_stateful_ledger:364,558` (`ClusterClaimWire` の欄を今の定義に合わせる)、`test_vuln_actor_links:50`、`test_actor_threat:328,345`、`test_pir_api_options:54`、`test_content_extractor:434`、`test_wp_json_feed:22`。
4. src: `fill_rate_audit.py:168,310` (tuple を渡す)、`app.py:727` (呼び先に戻り値の型)、`content_extractor.py:634` と `test_denied_body_grounding:139` の不要な ignore を消す。
5. `pyproject.toml`: `torch`・`train_dpo`・`sft_gate_guard` に `ignore_missing_imports`。使われていない override (adjudication_cache, b5_opus_confirm, detect_attest, detect_closure, detect_judge, detect_r18, transformers) を消す。
ruff: E501 7 行を折り返し、`uv run ruff format` を ledger T3 の 17 ファイルにかける。`scripts/` は関門の対象外 (RP-14 の移動後に見直す)。
使っていない依存を消す: `plotly.js-basic-dist-min`, `react-plotly.js` (npm)、`pyvis`, `plotly` (`uv remove`)。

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
| 232-233,317 | 「`tests/unit/` のみ。pg の test は `KUEBIKO_PG_TESTS=1`」 |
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
7. `test: add ratchet and hygiene gates`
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
- 利用者の判断: (a) hunk を戻す (推奨) / (b) skeleton・seed rubric に条件つきの文を足し、DB に新しい版を作る (DB write の承認が要る)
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
- 利用者の判断: CI を有効にするか (推奨: はい。公開リポなので無料) / hook だけ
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
- 変更: M12 の表の E の 2 行。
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
- 現状: 393 中 1 件が負荷時に timeout。依存 4 つが未使用。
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
- 変更: M12 インターフェース 5 の行ごとの訂正。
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
- 利用者の判断: 上限 350 行 (推奨) / 500 行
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
- 重大度・規模: MEDIUM・S　依存: RP-04 の後
- 現状: .claude/worktrees は 9.8GB。12-27 の履歴の書き換えで `--merged` は使えない。
- 原因: 終わった作業を消す手順が無い。
- 変更: 順番に行う (ホストの変更・利用者の承認):
  1. `git bundle create <リポ外の場所>/kuebiko-refs-1227.bundle --all` と `git bundle verify`。stash は `git branch archive/stash-geo-v2 stash@{0}` を作ってから bundle する。
  2. 各 worktree で `git -C <path> status --porcelain` が空であることを確かめる。`data/`・`.env` があれば中身を確かめる (ignore されるので status に出ない)。
  3. `git worktree unlock` (locked のみ) → `git worktree remove <path>` (`--force` は使わない) → `git worktree prune`。
  4. ledger T7 の verdict ごと:「superseded」「merged before history rewrite」→ `git branch -D <name>`。「research archive」→ `git tag archive/<name> <name>` の後に `git branch -D <name>`。「keep」は残す。
  5. `backup/pre-sanitize-*` は bundle の確認後、30 日たったら消す。push しない。archive タグも push しない。
- データの移行: なし
- テスト: —
- 確認: `git branch | wc -l` が 5 前後、`git worktree list` が 1-2 行
- 戻し方: `git fetch <bundle> <ref>:<ref>`
- 完了の条件: 同左
- 利用者の判断: 掃除するか (推奨: 上の手順で実施)
- コミット: commit なし

## RP-14 使われていない script
- 重大度・規模: LOW・M　依存: RP-01, M11 の script 検査
- 現状: top-level 287 本。判定は ledger T8 (手の訂正を含む)。
- 原因: 一度きりの script を置き場を分けずに足した。
- 変更: 1. T8 の「one-off data fix→scripts/archive」「research/eval→archive」「orphan」「broken import」を `git mv` で `scripts/archive/` へ、「model-building」を `scripts/training/` へ移す。冒頭の訂正の 8 本は残す。
  2. 移す前に 1 本ずつ `grep -rn "<stem>" src tests config scripts docs AGENTS.md` を行う。test が import していれば import path も直す。src の docstring の言及は path を直す。
  3. shell・compose・LaunchAgent が呼ぶ path は動かさない。
  4. `pyproject.toml` の ruff と script 検査の対象から `scripts/archive/` を外す。
- データの移行: なし
- テスト: M11 の script 検査
- 確認: `uv run pytest tests/unit`、`bash -n scripts/*.sh`
- 戻し方: revert
- 完了の条件: top-level は運用と test 対象だけ
- 利用者の判断: 移すか (推奨: はい。消さずに移す)
- コミット: `chore(scripts): archive one-off scripts`

## RP-15 文書の状態が実装と違う・リンク切れ
- 重大度・規模: LOW・S　依存: なし
- 現状: 5 文書の「未実装」と 12-24/25 の「承認待ち」が古い。壊れた相対リンク 21、`file:///` 約 65。
- 原因: 状態の行を直す決まりが無い。
- 変更: 1. 該当文書の冒頭を「状態: 実装済 (2026-12-27 確認)」にする (RP-15 の一覧)。2. `docs/changelog_flags.md` のリンクの先頭 `docs/` を消す。3. `file:///…/` をリポジトリ相対に置き換える。4. `pir_signal_first_matching_design.md` の memory へのリンクは文字にする。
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
- 利用者の判断: 公開履歴の書き換え: (a) しない。今後だけ直す (推奨。語句だけでは弱い) / (b) 書き換えて force push
- コミット: `fix(docs): use neutral wording`

## RP-17 home の path が 2 行
- 重大度・規模: LOW・S　依存: なし
- 現状: `scripts/ledger_assign_fixes_replay.py:9`、`scripts/replay/pair_llm_off_run.py:43`。
- 原因: 絶対 path の直書き。
- 変更: 1. 9 行目を `cd <repo>` にする。2. 43 行目を `MAIN = Path(__file__).resolve().parents[2]` にする。
- データの移行: なし
- テスト: `test_no_home_directory_paths`
- 確認: test 成功
- 戻し方: revert
- 完了の条件: 0 件
- 利用者の判断: なし
- コミット: `chore(scripts): remove home directory paths`

## RP-18 本体 checkout の未追跡ファイル
- 重大度・規模: LOW・S　依存: なし
- 現状: script 16 本と `*.bak`・`.env.bak.*` (12-27)。
- 原因: 作業場所が決まっていない。
- 変更: 1. 利用者の確認後、script を `data/scratch/1227/` へ移す。2. `*.bak` は中身を確認して消す。`prompts/_persona_local.j2` は残す。3. §14 に「使い捨ての script は `data/scratch/` に置く」を足す。
- データの移行: なし
- テスト: —
- 確認: `git status --porcelain` が意図したものだけ
- 戻し方: 移したファイルを戻す (消した .bak は戻らないので先に bundle か copy)
- 完了の条件: 同左
- 利用者の判断: 16 本を残すか (推奨: 全部 data/scratch/ へ)
- コミット: commit は AGENTS.md の 1 行のみ: `docs: add scratch script rule`

## RP-19 大きいファイル
- 重大度・規模: LOW・S　依存: M11 gates
- 現状: src 29 ファイルが 800 行超。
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
- 現状: ledger T9b。
- 原因: 一覧が無い。
- 変更: 1. `docs/open_decisions.md` を作る。列 = 日付・問い・推奨・元の文書。2. 決まったら行を消し、元の文書に結果を書く。3. §14 の引き継ぎの項にこの file を足す。
- データの移行: なし
- テスト: `test_md_links`
- 確認: file がある
- 戻し方: revert
- 完了の条件: T9b の全項目が載る
- 利用者の判断: なし
- コミット: `docs: add open decisions list`

## 作業の順
| 順 | 内容 | 理由 | 本番/DB/旗/ホスト |
|---|---|---|---|
| 1 | RP-05, 21 (隔離)、RP-06 | 以後の確認が安全になる | なし |
| 2 | RP-01, 02, 03, 17 | main を緑にする | RP-02/03 は次の deploy で反映 (承認) |
| 3 | RP-07, 08, 09 | 関門の前提 | RP-09 は次の image build (承認) |
| 4 | RP-16 | 公開中 | push は承認 |
| 5 | RP-04, 19, 20 と M11 の gates | 緑になってから固定 | hook の有効化はホスト (承認)、CI は push (承認) |
| 6 | RP-10, 15, 22 | 誤った指示を消す | 規則の追加は M4 の script の後 |
| 7 | 他の台帳の削除 (M11) → RP-12, 14, 11 | 消してから文書を縮める | なし |
| 8 | RP-13, 18 | 全部 main に入った後 | ホスト (承認) |

## 利用者の判断 (6 件)
1. CI を有効にする (RP-04)。推奨: はい。
2. AGENTS.md の上限 (RP-11)。推奨: 350 行。
3. ブランチ掃除 (RP-13)。推奨: bundle の後に実施。
4. script の移動と未追跡 16 本 (RP-14, 18)。推奨: 移す。消さない。
5. 公開済みの語句の履歴書き換え (RP-16)。推奨: しない。
6. ground_incremental (RP-03)。推奨: hunk を戻す。

## 2 巡目の調査 からの訂正
- AGENTS.md §12 の read の関門名 `READ_ONLY_GET_DENYLIST` は存在しない (実際は allowlist)。2 巡目の調査 の後に確認し、ledger T4 に追記した。
- RP-12: `tail_gate.MAX_RESAMPLES` は eventnews 側だけ未使用。spotlight の同名の定数は使用中で残す。

# `n21` / `s27` 切替チェックリスト (2026-12-24 全面監査反映版)

> [!IMPORTANT]
> 2026-12-24 の全面監査により、旧チェックリスト（`b4100c3b`）の誤記・漏れをすべて訂正済み。
> - **原則（`switch_checklist.md` §0）**: **`s27` と `n21` は同じ週に切り替えない**（問題発生時の切り分けを保つため、別窓・1 週間隔で切り替える）。
> - **既に `main` に反映・コミット済みの前提修正**:
>   - `0e56cfc2`: `kuebiko-sft:n21a11` を [model_registry.py](file:///path/to/kuebiko/src/tools/model_registry.py) / [task_prefix.py](file:///path/to/kuebiko/src/tools/task_prefix.py) に完全一致登録（7 課題すべての `[task: ...]` 接頭辞が学習データと 100% 一致）＋ **未配線だった `EventNewsDraftV8` + `v8_gate.apply_v8_gate` を [anchored_generator.py](file:///path/to/kuebiko/src/eventnews/anchored_generator.py) へ配線**。
>   - `kuebiko-sft:s27` の登録・19 接頭辞（`pair_probe` / `geo_judge` 含む）・`focus_v63=True`・`IOC_CONTEXT_DEFANG` 実装は既に `main` 反映済み（全 19 印一致確認済み）。
> - push・デプロイ・旗・DB 更新・モデル割当変更・ML swap はすべて**別途のユーザー承認後**に行う。

---

## 1. ローカル回収・取り込み・完全性確認

- **`n21a11`（N 枠・`rank 64`・`dataset_n21_a11d_mix`）**:
  - `data/cloud-venv/bin/python scripts/cloud_train/runpod_ctl.py pods` で `pods=[]` を確認
  - [import_n21a11.sh](file:///path/to/kuebiko/data/cloud-runs/import_n21a11.sh) を実行（`DONE.json`・`size >= 6.5GB`・全 tensor `isfinite`・`merge_adapter.py --check valid.jsonl`・`ollama create kuebiko-sft:n21a11 --quantize int8`・孤児 blob dry-run）
- **`s27det28c`（S 枠・`rank 32`・`dataset_s27_rb8_det28c`）**:
  - [import_s27.sh](file:///path/to/kuebiko/data/cloud-runs/import_s27.sh) を実行（`DONE.json`・`size >= 3.0GB`・全 tensor `isfinite`・`merge_adapter.py --check valid.jsonl`・`ollama create kuebiko-sft:s27det28c --quantize int8`・孤児 blob dry-run）

---

## 2. 切替前ローカル評価ゲート（本番忠実経路: `OllamaClient` + `TaskPrefixClient` + `format=<schema>`）

- **`n21a11` vs `n20rd`**:
  ```bash
  uv run python scripts/eval_n21_ab.py --models kuebiko-sft:n20rd kuebiko-sft:n21a11
  ```
  - 評価セット: `data/eval/n21_eval_1224_v2/`（114 件）
    - `fresh_1220_24`（83 件・完全未学習）: `eventnews` 30（同一事案で `n20rd=v7` vs `n21a11=v8`）、`synthesis_overall` 9、`synthesis_pattern` 9、`spotlight` 15（staged 3 段通し）、`translate` 20（平文 10 + passthrough 10）
    - `valid_heldout`（31 件・別集計）: `deep_dive` 5、`deep_dive_select` 20、`actor_sync` 6
  - 合格基準（[n21_quality_targets_1220.md](file:///path/to/kuebiko/docs/design/n21_quality_targets_1220.md) §3）: `event_news` verbatim 却下率 < 10%（`n20rd` 41.1%）、`substituted_id_rows` / `unknown_refs` 大幅低下、`dropped_lines > 0` < 10%（23.3%）、`overall_assessment` 差し替え率 < 10%（70.7%）、`hit_cap`・反復切断 0 件、`translate` `lost_tokens` 0 件
- **`s27det28c` vs `s26r`**:
  ```bash
  uv run python scripts/eval_s27_ab.py --models kuebiko-sft:s26r kuebiko-sft:s27det28c
  ```
  - 評価セット: `data/eval/s27_eval_1224/`（166 件）
    - `fresh_1220_24`（70 件・完全未学習）: `summary` 30（中国語 6 件含む、`s26r=v8r4` vs `s27=v8r8 rev3`）、`pir_focus` 20（`v6.2` vs `v6.3`）、`triage` 20
    - `valid_heldout`（96 件・別集計）: `ach` 9・`ach_aux` 9・`article_scope` 8・`axes` 12・`claim_support` 12・`ioc_verify` 10・`judgment` 12・`org_identity` 12・`victim_record` 12
  - 追加確認: `scripts/calibrate_probes.py` で `kuebiko-sft:s27det28c` および `kuebiko-sft:s27det28c@gemma4` の較正（`DECISION_PROBE_GEMMA4_FORMAT=1` が本番稼働中）、`article_summary` 応答時間（`< 40s`）

---

## 3. `n21a11` 本番切替手順（N 枠のみ・別承認）

1. **切替前コード確認**:
   - `RESIDENT_SLOTS["N"]` を `"kuebiko-sft:n21a11"` に更新し、ロールバック用に `kuebiko-sft:n20rd` へ期限付き `exception_until` を付ける（`MODEL_RESIDENT_ENFORCE=1` 下で revert が拒否されるのを防ぐ。`s26r` と同じ方式）
   - `0e56cfc2`・`291cd77d`（中国語題名）・`n21` 未デプロイ変更を含めデプロイ（`docker compose up -d --build kuebiko readonly`）
2. **DB `config_store` rubric 更新**:
   - `deep_dive_rubric` ← `config/prompts/deep_dive_rubric.yaml`
3. **`.env` 旗変更**（本番の既知現状を `docker exec kuebiko printenv` で確認済み）:
   - 変更対象: `EVENTNEWS_SUBJECT_SCHEMA=1`（旧 `0`）、`SPOTLIGHT_TAIL_V2=1`（旧 `shadow`）、`SYNTHESIS_OVERALL_ASSESSMENT=1`（旧 `shadow`）
   - 既に `1` のため変更不要: `FACT_ANCHOR=1`、`SPOTLIGHT_STAGED=1`、`DEEP_DIVE_SLOT_RENDER=1`、`SYNTHESIS_PATTERNS=1`、`TRANSLATE_RETAIN_PASSTHROUGH=1`、`SPOTLIGHT_REPETITION_GUARD=1`、`SYNTHESIS_LENGTH_GATE=1`
   - 要確認: 本番コンテナは `SPOTLIGHT_STAGED_TIMEOUT_SECONDS=300`（コード既定は `3000`）。多段 3 回呼出で足りるか切替前に確認
4. **モデル割当切替**（基本 5 ティア全キー送信・`step:`/`fallback:` 省略で現値保持）:
   - `narrative` = `kuebiko-sft:n21a11`（`fast`/`reasoning`/`dialog`/`embedding` は維持）
5. **検証**: `uv run pytest tests/unit/test_llm_client.py`、`uv run python scripts/check_model_end_state.py`、1 件 dry-run、48h 観察

---

## 4. `s27det28c` 本番切替手順（S 枠のみ・`n21` と別週・別承認）

> 詳細は `data/eval/auto_plan_1216/s27_prep/switch_checklist.md` と `src/tools/ml_s_dependency.py`。

1. **切替前コード変更（**`s26r` 稼働中に単独で先に入れないこと**）**:
   - `src/cti/severity_axes.py`: `recent_action`（行 87, 96, 113, 186, 281）と公開日入力を除去（`s27det28c` `axes` は `recent_action` 0/304。`s26r` は `recent_action` ありのため同窓で切替）
   - `RESIDENT_SLOTS["S"]` を `"kuebiko-sft:s27det28c"` に更新（`s26r` の期限付き例外 `2027-02-28` は既に設定済み）
   - `0742ac8f`（`claim_guard.py` 修正）を含めデプロイ
2. **DB `config_store` rubric 更新**:
   - `summarizer_rubric` ← `config/prompts/summarizer_rubric_v8r8.yaml`（`s27det28c` `summary` 884/884 行が v8r8 rev3 一致を確認済み）
   - `judgment_rubric` ← 版 3（例外 3 種除去＋recap 行、`s27det28c` 352/352 一致要確認）
   - `ground_ach_rubric` ← `config/prompts/ground_ach_rubric.yaml`
   - `ground_incremental_rubric` ← `config/prompts/ground_incremental_rubric.yaml`
3. **`.env` 旗変更**（本番の既知現状を `printenv` で確認済み）:
   - `SUMMARIZER_RUBRIC_V8R4=0`（旧 `1`、v8r8 DB 保存の直後）
   - `EVENT_KIND_SYSTEM_V2=1`（旧 `0`）
   - `PIR_FOCUS_CLAIM_FORM=nli3`（旧 `yesno`）
   - `IOC_CONTEXT_DEFANG=1`（旧 `0`）
   - `LLM_REPORT_DATE_TZ=jst`（旧 `utc`）
   - `RECAP_EVENT_DATE_NULL=1`（旧 `shadow`）
   - `EVENT_DATE_SOURCE_RULE_ONLY=1`（旧 `shadow`）
   - `ORG_IDENTITY_CONTEXT_WINDOW=1`（旧 `0`）
   - 既に揃っているため変更不要: `AXES_RECOVERABILITY_FIX=0`、`PIR_JUDGE_SIR_WORDING=1`、`DECISION_PROBE_GEMMA4_FORMAT=1`、`ACH_EVIDENCE_CAP=1`、`AXES_FROM_BODY=1`、`EVENT_DATE_MONTH_FORM=1`、`ORG_IDENTITY_ORG_QUESTION_V2=1`、`ORG_IDENTITY_SFT_JUDGE=1`、`PIR_JUDGE_REASON_V2=1`
4. **較正値・ML 9 本**:
   - `config/models/probe_thresholds.json`: `kuebiko-sft:s27det28c` / `kuebiko-sft:s27det28c@gemma4` を追加
   - `GEO_JUDGE_THRESHOLD_BY_MODEL(_GEMMA4)`・`SEED_PROBE_THRESHOLDS` の s27 値確認
   - `src/tools/ml_s_dependency.py` `RETRAIN_TARGETS` の 9 本を `scripts/s_switch_retrain.py` で再学習・gate・swap
5. **モデル割当切替**（基本 5 ティア全キー送信）:
   - `fast`/`reasoning` = `kuebiko-sft:s27det28c`
6. **検証**: `check_model_end_state.py`、`probe_threshold_missing` 0 件、中国語記事題名・`ach` 出力・応答時間 `<40s` を 1 件 dry-run、48h 観察、`git push` は別承認

---

## 5. 緊急ロールバック

- モデル割当: `POST /api/v1/config-history/model_tiers/revert` に `{"version": <切替前の版>}`
- 旗・DB rubric・ML: 切替前の `.env` / DB 版 / `s_switch_retrain.py revert` へ戻しコンテナ再作成
- 旧モデル（`kuebiko-sft:n20rd`・`kuebiko-sft:s26r`）は安定確認まで削除しない

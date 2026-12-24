# `n21` / `s27` 切替チェックリスト (2026-12-24 準備版)

> 学習完了後のローカル評価ゲートを通過してから、**各項目をユーザー承認のもと順番に実施** する（push・デプロイ・旗・DB 更新・モデル割当変更は別承認）。

## 1. ローカル回収・取り込み・完全性確認

- **`n21a11`（N 枠・`rank 64`・`dataset_n21_a11d_mix`）**:
  - `data/cloud-venv/bin/python scripts/cloud_train/runpod_ctl.py pods` で `pods=[]` を確認
  - [import_n21a11.sh](file:///path/to/kuebiko/data/cloud-runs/import_n21a11.sh) を実行（`DONE.json`・`size >= 6.5GB`・全 tensor `isfinite`・`merge_adapter.py --check valid.jsonl`・`ollama create kuebiko-sft:n21a11 --quantize int8`・孤児 blob dry-run）
- **`s27det28c`（S 枠・`rank 32`・`dataset_s27_rb8_det28c`）**:
  - [import_s27.sh](file:///path/to/kuebiko/data/cloud-runs/import_s27.sh) を実行（`DONE.json`・`size >= 3.0GB`・全 tensor `isfinite`・`merge_adapter.py --check valid.jsonl`・`ollama create kuebiko-sft:s27det28c --quantize int8`・孤児 blob dry-run）

## 2. 切替前ローカル評価ゲート（本番未学習データ）

- **`n21a11` vs `n20rd`**:
  ```bash
  uv run python scripts/eval_n21_ab.py --models kuebiko-sft:n20rd kuebiko-sft:n21a11
  ```
  - 評価セット: `data/eval/n21_eval_1224/`（`2026-12-20〜24` 完全未学習 85 件: `eventnews` 30, `synthesis_overall_assessment` 9, `synthesis_pattern_render` 9, `pir_spotlight` 15, `digest_deep_dive` 2, `article_translate` 20）
  - 合格基準（[n21_quality_targets_1220.md](file:///path/to/kuebiko/docs/design/n21_quality_targets_1220.md) §3）: `event_news` verbatim 却下率 < 10%（`n20rd` 41.1%）、`repaired_ids > 0` < 15%（41.9%）、`dropped_lines > 0` < 10%（23.3%）、`overall_assessment` 差し替え率大幅低下（70.7% → 目標 < 10%）、`hit_token_cap`・反復ループ 0 件
- **`s27det28c` vs `s26r`**:
  - `article_summary`（中国語記事タイトルの日本語化率・`cap` 到達率）、`pir_daily_focus`・`ledger_ach_aux` の `cap` 到達率、`ach` の `contradicts` / `lead_flip` 挙動、logprob プローブ較正 (`probe_thresholds.json`)、1 件あたり応答時間（40s 未満）を確認

## 3. 本番反映（すべて承認後・同時切替推奨）

1. **ローカル `main` の未デプロイ変更をデプロイ**（ユニットテスト 12 本 `343 passed` 確認済み）:
   - `n21`: `pir_spotlight_staged_v7.j2`・`weekly_recap_v3.j2`・`render_patterns.j2`・`refine_v8.j2`・`deep_dive_rubric.j2`、`src/cti/{body_translator,mitre_sync,translate_passthrough}.py`、`src/tools/{script_leak,boilerplate_trim,content_extractor}.py`、`src/assessment/{claim_grounding,name_relevance}.py`、`src/synthesis/grounded/overall_gates.py`、`src/eventnews/{subject_gate,date_gate,v8_gate}.py`
   - 中国語見出し修正 (`291cd77d`): `src/tools/chinese_text.py`・`src/pipeline/{title_translation,briefing}.py`
   - `s27` (`497e47b5` / `6ab744e7` / `0742ac8f`): `prompts/synthesis/{ground_incremental,ground_ach,claim_rewrite,claim_direction_rewrite}.j2`、`src/assessment/claim_guard.py`
2. **`.env` 旗変更**:
   - `SPOTLIGHT_TAIL_V2=1`
   - `EVENTNEWS_SUBJECT_SCHEMA=1`
   - `SYNTHESIS_OVERALL_ASSESSMENT=1`
3. **本番 DB `config_store` rubric 3 本の更新**:
   - `deep_dive_rubric` ← `config/prompts/deep_dive_rubric.yaml`
   - `ground_incremental_rubric` ← `config/prompts/ground_incremental_rubric.yaml`
   - `ground_ach_rubric` ← `config/prompts/ground_ach_rubric.yaml`
4. **モデル割当切替**（`AGENTS.md` §2 手順どおり **基本 5 ティア全キー送信**、現値を先に取得）:
   - `GET http://127.0.0.1:8001/api/v1/model-tiers`
   - `POST http://127.0.0.1:8001/api/v1/model-tiers` で `fast`/`reasoning` = `kuebiko-sft:s27det28c`、`narrative` = `kuebiko-sft:n21a11`（`dialog` / `embedding` は維持、`step:` / `fallback:` は省略で現値保持）
5. **切替直後スモーク**:
   - `uv run pytest tests/unit/test_llm_client.py`
   - Web UI 即時実行で 1 件 dry-run、処理時間・中国語題名・`ach` 出力を目視確認
6. **`git push`**: 別承認後に実施

## 4. 緊急ロールバック

- モデル割当: `POST /api/v1/config-history/model_tiers/revert` に `{"version": <切替前の版>}`
- 旗: 上記 3 旗を `0`（または `shadow`）へ戻し再起動
- 旧モデル（`kuebiko-sft:n20rd`・`kuebiko-sft:s26r`）は `s27`/`n21` の本番安定確認まで削除しない

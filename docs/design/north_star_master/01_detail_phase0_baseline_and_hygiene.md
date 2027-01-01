# Phase 0 詳細設計：定義固定・遡及基準値測定・無リスク衛生一掃（`$0`・GPU 0）

> **[クローズ / 統合済 — 2027-01-01]**: Phase 0 の実施は完了（`P0-13a` の `EVENTNEWS_CONFLICT_ROWS` 残件は `P4-05` へ移管）。本書は設計記録として保持し、以後の現役タスク・期日管理は唯一の統合マスター計画 [04_master_worklist_by_phase.md](04_master_worklist_by_phase.md) を参照する。
> **上位文書**: [00_overview.md](00_overview.md)（v4・Opus Go 確定）
> **目的**: 一切の本番挙動変更（翻訳停止・`event_news` 変更・モデル切替）に入る前に、① レーン/戦域/KPI 判定規則の定義固定、② 過去 30 日一括遡及による O1〜O5 ベースライン確定、③ 副作用ゼロの運用負債一掃（`job_schedules`・孤立 PG backup 30 表・Ollama/Disk・期限超過旗・陳腐化 `open_decisions`）を完了する。
> **不変制約**: RunPod 課金 `$0`、本番 `kuebiko` 無停止、破壊操作はすべて dry-run 提示 → 利用者明示承認後に実行。

---

## 1. P0-0：定義固定・オフライン付与・`run_logs` スナップショット保全（最優先）

### 1.1 `run_logs` 30 日スナップショット保全（測定中の消失防止）
- `run_logs` の保持は 30 日（`RUN_LOGS_RETENTION_DAYS=30`）であり、Phase 0 の遡及期間（30 日）と一致するため、測定中に古いログが日次 purge で消えるのを防ぐ。
- **仕様**: `scripts/snapshot_phase0_baseline_inputs.py`（**依存なし・最優先で即時実行**し、日次 purge による先頭日欠損を防止）
  - 対象期間 `T_END = 2026-12-31T00:00:00Z`、`T_START = T_END - 30 days` の固定窓。
  - 出力先: `data/eval/phase0_baseline/snapshot_20261231/`（`manifest.json` に期間・**実残存最古時刻 `actual_min_ts`**・件数・SHA-256 を記録）。
  - 抽出対象: (a) 期間内 `runs`・`job_run_log`・`run_logs` 要約メタ（取得〜投稿遅延計算用、機密マスク維持・記事生本文なし）、(b) 期間内 `articles` メタ・`triage_rejections`・`event_items`/`event_item_versions`/`event_item_members`・`pir_llm_judgments`・`llm_usage` 集計。

### 1.2 レーン A1〜A4 / B 判定仕様書 & 戦域語彙の固定（`config/cti/lanes_and_theatres.yaml` 新設）

| レーン | 決定論/L1 判定条件（SSoT） | 所有ステップ / データ源 | 日次表示上限（UI） | 即時 Push 条件 |
|---|---|---|---|---|
| **A1: 国内実害・重要インフラ・波及** | (a) 日本当事者被害（`victim_country_iso == "JP"` または `kb_entities.hq_country == "JP"` または `japan_relevance` 当事者）かつ実害あり、`OR` (b) `ransomware.live` の JP 被害公表、`OR` (c) 委託先/SaaS 経由の日本波及 | `victim_record`（導入前は `importance_v2`＋`local_kb`＋`ransomware-live-ingest`） | 上位 **15 件/日**（超過分折りたたみ＋総件数表示） | `confirmed` → `#alert` / `#japan-watch`<br>**`claimed_only` → `#japan-watch` のみ（「攻撃者主張・未確認」明記、`#alert` 禁止）** |
| **A2: 悪用中・緊急脆弱性** | (a) CISA KEV 新規追加（単独事象化可）、`OR` (b) `kev-rederive` 昇格、`OR` (c) JPCERT/CC 注意喚起、`OR` (d) 悪用確認済 (`exploitation == "in_the_wild"`) かつ `CVSS >= 7.0` または国内普及製品 | `kev-refresh-hourly` / `nvd-cvss-refresh` / `severity_axes` / `vuln_notability` | 上位 **10 件/日** | 新規 KEV・悪用確認済重大 CVE → `#alert` |
| **A3: 海外軍事・安全保障 & サイバー地政学連関** | `geo_rescue_judge` の `QW`（CN/KP/RU/IR・代理勢力の軍事行動/配備/演習/兵器移転/威嚇）・`QC`（日本/同盟国/台湾の抑止対応）・`QD`（国家サイバー戦略・ハイブリッド/破壊工作・影響工作）通過記事 | `triage_geo_rescue` / `geo_rescue_judge` / `judgment_classify` | 上位 **10 件/日**（ISW 日次報等での溢れ防止） | 日本周辺での直接影響ある重大軍事事態・ハイブリッド攻撃 → 即時 Push 例外 |
| **A4: 海外大規模事案・新規 TTP** | 重要度 `critical` / S3 相当、または進行中の広域サプライチェーン侵害・新規注目 TTP | `importance_v2` / `severity_axes` / `article_summary` | 上位 **10 件/日** | 進行中の広域サプライチェーン侵害 → 即時 Push 例外 |
| **B: 組織固有 PIR/SIR** | 有効 PIR（現在 24 本）のいずれかに一致（決定論＋`pir_llm_judge`） | `pir-judge-hourly` / `pir-entity-rebuild` | PIR 合計上位 **15 件/日** | PIR の `target_importance == "critical"` のみ即時、他は朝夕ブリーフ |

- **戦域語彙（10 戦域・固定 enum `config/cti/lanes_and_theatres.yaml`）**:
  1. `taiwan_strait`（台湾海峡） 2. `east_china_sea`（東シナ海・日本周辺） 3. `south_china_sea`（南シナ海） 4. `korean_peninsula`（朝鮮半島） 5. `indo_pacific_other`（その他インド太平洋） 6. `black_sea_ukraine`（黒海・ウクライナ） 7. `baltic_europe`（バルト海・欧州東翼） 8. `red_sea_middle_east`（紅海・湾岸・中東） 9. `global_transregional`（広域・多戦域） 10. `none`（特定戦域なし）

### 1.3 KPI 合否判定規則の事前固定（`docs/replay_prereg/north_star_kpi_rules.md` 新設）
全 KPI について「点推定か 95% 片側 Wilson 上限か」と「許容誤り件数」を測定前に固定する：

| KPI | 標本数 `n` | 判定方式 | 合格条件（最大許容誤り件数） | Phase 0 扱い |
|---|---:|---|---|---|
| **O1 ① 脆弱性外部捕捉率** | 対象月全件 | 比率（収集段・判定段分離） | 判定段捕捉 **`>= 95%`** | 遡及測定 |
| **O1 ② 国内侵害捕捉率** | 対象月外部一覧全件 | 比率（収集段・判定段分離） | 判定段捕捉 **`>= 90%`** | 遡及測定 |
| **O1 ③ 棄却見逃し率（一般層）** | **`n >= 150`** | 点推定 **`<= 2.0%`** かつ 95% 上限 `<= 5.0%` | 許容見逃し **`<= 3 / 150`**（0〜1 件理想） | 遡及測定 |
| **O1 ③ 棄却見逃し率（`geo_cue` 層）** | **`n >= 150`**（ライブ 30 日母数 `1,196` 件確認済） | 同上（独立層別判定、`triage_rejections.ts` 基準） | 許容見逃し **`<= 3 / 150`** | 遡及測定 |
| **O1 ③ 低貢献候補フィード確認層** | **`n >= 60`** | P0-04 オフライン判定で **全レーン A/B・地図/`japan_watch` 貢献 0 件** の真のゼロ貢献フィードのみ対象（`ransomware.live`・`Defense News`・`NK News` 等の中核 A1/A3 ソースは除外） | 重大見逃し **`0 / 60`**（無効化許可条件） | 遡及測定 |
| **O1 ④ 通知誤報率** | **`n >= 110`** | 点推定 **`<= 3.0%`** かつ 95% 片側 Wilson 上限 **`<= 7.0%`** | 許容誤報 **`<= 3 / 110`**（上限 6.6% <= 7.0% で整合、または `n=100` なら **`<= 2 / 100`**［上限 5.9%］。日本緊急 `0`） | 遡及測定 |
| **O1 ⑤ 重複通知率 / ⑥ 遅延 P95** | 対象月全件 | 全数実測 | 重複 `<= 2%` / 取得〜投稿 P95 `<= 15 分`（公開〜取得併記） | 遡及測定 |
| **O2 ① カバー率 / ② 重大事実誤り** | `n >= 60` | 全数/盲検 | カバー `>= 95%` / 重大誤り **`0 / 60`** | 遡及測定 |
| **O3 ① 誤統合率 / 過剰分裂率** | 各 **`n = 60`** | 層化盲検（分裂＝別クラスタ/単独の埋込近傍ペア） | 誤統合 **`<= 3 / 60` (`<= 5%`)** / 過剰分裂 **`<= 6 / 60` (`<= 10%`)** | 遡及測定 |
| **O4 ① 根拠外断定 / ② 戦域・PIR 反映** | 全数 / 盲検 | ログ＋盲検 | 創作/無根拠因果 `0%` / PIR 反映 `>= 95%`（※戦域反映は **Phase 0 = `N/A`、Phase 1 Canary 確定**） | 一部 `N/A` |
| **O5 ①②③④** | API ログ / `n >= 50` | 実測・固定セット | 対話 P95 `<= 20s`・IOC 誤抽出 **`<= 1 / 50` (`<= 3%`)**（※オンデマンド翻訳 P95・戦域再現は **Phase 0 = `N/A`、Phase 1 Canary 確定**） | 一部 `N/A` |

### 1.4 過去 30 日オフライン付与（`scripts/offline_lane_theatre_tag.py`）
- 本番 DB へ一切書込せず、`data/eval/phase0_baseline/lane_theatre_30d.jsonl` へ全 11,663 件の 30 日記事にオフラインでレーン A1〜A4 / B と戦域を付与し、① レーン別日次件数（中央値・P95・最大）、② レーン A+B 合計の記事比率（＝先行翻訳対象比率の実測値）、③ 日次上限超過頻度を出力する。

---

## 2. P0-1：過去 30 日一括遡及ベースライン測定

- **スクリプト**: `scripts/measure_phase0_baseline.py`（Claude Bridge 盲検呼出は `CLAUDECODE_USAGE_TAG=phase0_baseline_audit`＋費用上限明示＋利用者承認後実行）。
- **出力物**: `data/eval/phase0_baseline/baseline_report.md` および `baseline_metrics.json`（全 O1〜O5 指標の現在値、未実装 3 指標は明示的に `"N/A"`）。
- **重要ポイント**:
  - O1 ③の低 S/N 32 フィード層（`n>=60`）をこの測定に含めることで、P0-5 のフィード間引き判断の科学的根拠を同時に取得する。
  - O3 ①の過剰分裂率（`n=60`）は、複数記事クラスタ内ではなく **異なるクラスタ間・単独記事の `summary_embeddings` コサイン類似度上位ペア（`0.70..0.95`）** から層化抽出する。

---

## 3. P0-2：`job_schedules` 1,656 版肥大化根治 ＋ DB `channels` `'vuln'` 棚卸し

### 3.1 コード実装仕様
1. **`src/scheduler/job_registry.py`**:
   - 新関数 `batch_set_jobs_enabled(updates: Mapping[str, bool], *, note: str, db_path: Path | None = None) -> dict[str, bool]` を追加。
   - 現行 `job_schedules` を 1 回読み取り、`updates` に含まれる全 `job_id` の `enabled` を一括変更して **`save_config("job_schedules", ..., note=note)` を 1 回だけ呼ぶ**（40 版/回 → 2 版/回へ -95%）。
2. **`src/ui/api/jobs.py` + `src/ui/write_policy.py`**:
   - 新エンドポイント `POST /api/v1/jobs/batch-toggle`（`write_policy.py` に `local_only` 登録、Pydantic モデル `BatchToggleRequest(jobs: dict[str, bool], note: str = "")`）。
   - APScheduler インスタンスへ一括 pause/resume を反映。
3. **`scripts/gpu_window/pause_jobs.py`**:
   - `_stop_all`・`restore_all` を `POST /api/v1/jobs/batch-toggle` 優先に切替（HTTP 404/405 時のみ既存個別 `PUT /api/v1/jobs/{id}` へ自動フォールバックし過渡期互換を維持）。
4. **`src/storage/config_store.py` + `src/ui/services/maintenance.py`**:
   - `compact_config_versions(config_key: str, *, keep_latest: int = 50, db_path: Path | None = None) -> int` を追加。
   - 各 `(config_key, schema_version)` で最古 v1・`note` に `seed`/`revert`/`milestone` を含む行・最新 `keep_latest` 行を保持し、中間の自動 pause 版のみ削除。日次 `daily-maintenance` から `job_schedules` に対して自動実行。
5. **一回限りの圧縮スクリプト `scripts/compact_job_schedules_versions.py`**:
   - `--dry-run` で削除対象件数（~1,600 行）と残存 **最新 50 版＋保護行（v1・`seed`/`revert`/`milestone`）** を表示 → 利用者承認後 `--apply` → `VACUUM (ANALYZE) app_config_versions;`。
6. **DB `channels` `'vuln'` 棚卸し**:
   - `src/` と `config/` で `posted_channel='vuln'`・`DISCORD_WEBHOOK_VULN` の実参照を全確認し、未使用なら DB `channels`・`.env`・`.env.example` から整理（参照が残る shadow 統計は `subscription_analytics.py` コメント確認の上整合）。

---

## 4. P0-3：復元試験済 `pg_dump` 取得 → 孤立 PG backup 30 表削除

### 4.1 必須の事前復元試験（既存 `scripts/restore_rehearsal.sh` を再利用）
1. 既存の月次復元訓練スクリプト **`scripts/restore_rehearsal.sh`（LaunchAgent `io.kuebiko.restore-rehearsal` 稼働中）** を利用し、車輪の再発明を行わない。
2. 削除直前に `pg_export_snapshot()` で取得したスナップショット ID を `pg_dump --snapshot` へ渡して `data/backups/pre_phase0_drop30_$(date +%Y%m%d_%H%M).dump` と同一スナップショット時点の主要テーブル行数マニフェストを取得し、`scripts/restore_rehearsal.sh` で使い捨てコンテナ復元・行数 100% 一致を実証する。

### 4.2 削除対象 30 表（`data_registry.yaml` 未登録・実測確定全量）
`_backup_actor_fp_entities_20261219`, `_backup_article_entities_ct05`, `_backup_articles_ct05`, `_backup_articles_ct12`, `_backup_body_ja_ct15`, `_backup_decision_mismatch_20261227`, `_backup_decisions_repair_20261225`, `_backup_digest_kind_20261122`, `_backup_empty_events_20261227`, `_backup_entity_norm_20261219`, `_backup_event_importance_20261227`, `_backup_gi_prompt_version_20261227`, `_backup_ithome_published_20261120`, `_backup_qilin_agenda_rw_20261219`, `_backup_rl_relative_url_20261128`, `_backup_sector_display_20261119`, `_backup_self_duplicate_20261128`, `_backup_stale_versions_20261227`, `_backup_status_synthesis_ct01`, `_backup_subject_actor_fp_20261219`, `_backup_thin_entities_20261120`, `_backup_thin_reprocess_20261127_233830`, `_backup_unsafe_url_requeue_20261120`, `_backup_victim_country_fill_20261228_060430`, `_backup_victim_org_non_incident_20261220`, `_bak_actor_proposals_1119`, `_bak_leakeddata_1119`, `_bak_leakeddata_ent_1119`, `article_importance_v2_bak_d1`, `article_severity_axes_bak_d1`（計 **30 表**）。
- `scripts/drop_unregistered_backup_tables.py --dry-run` で全 30 表が `src/`・`config/data_registry.yaml` から 0 参照であることを機械検証 → 利用者承認後 `--apply` → PG 表数 `111 → 81` 達成。

---

## 5. P0-4：評価資産保護リスト化 → Ollama & ローカルディスク回収

### 5.1 絶対保護リスト（削除スクリプト内でハードコード除外）
- **Ollama 保持 6 モデル（~100 GB）**: `kuebiko-sft:s27det28c`（現行 S）, `kuebiko-sft:n21b_sft`（現行 N）, `kuebiko-sft:s26r`（S ロールバック）, `kuebiko-sft:n20rd`（N ロールバック）, `gemma4:26b`（Phase 2 非 SFT 比較基準＆dialog fallback）, `snowflake-arctic-embed2:latest`（埋込）。
- **ディスク絶対保護**: `data/cloud-base-hf/`（Gemma 4 26B ベース重み ~50GB）, `data/mlx/dataset_s27_rb8_det28c/`, `data/mlx/dataset_n21b_sft/`, `data/mlx/detect_goldset.jsonl`, `data/mlx/detect_gold_kinds.jsonl`, `data/mlx/detect_heldout_kinds.jsonl`, `data/cloud-runs/` の現行＋1 世代前（`s27*`/`s26r*`/`n21b_sft`/`n20rd*`）, `data/eval/` 全評価資産・正解データ, `data/kb/`, `data/backups/`。

### 5.2 削除対象（dry-run 一覧＋容量提示 → 利用者承認後実行）
- **Ollama 16 モデル（~265–270 GB 回収）**: `kuebiko-sft:s28_mini`, `kuebiko-sft:n21a11`, `kuebiko-sft:n20r`, `kuebiko-sft:n20`, `kuebiko-sft:s24ci65`, `kuebiko-sft:s23i`, `kuebiko-sft:i58`, `kuebiko-sft:n19`, `gpt-oss:120b`, `gpt-oss:20b`, `hf.co/neody/Llama-3.1-Swallow-8B-Instruct-v0.5-gguf:bf16`, `granite-embedding:278m`, `embeddinggemma:latest`, `nomic-embed-text-v2-moe:latest`, `kuebiko-sft:n21b_v2`, `kuebiko-sft:26b`（全 16 本について `GET /api/v1/model-tiers` 割当ゼロを確認、`26b` は `model_registry.py` 例外整理 commit と同時）。実行後 `ollama list` = 保持 6 本のみであることを確認し `docs/llm_stack_history.md` 追記。
- **`data/mlx`・`data/cloud-runs` 旧世代（~180–210 GB 回収）**: `s1..s25`/`n19..n21a11`/`dataset_v2*`/`dataset_s27_rb8_det3..det28b` 等の旧中間物・ログ。

---

## 6. P0-5：旗・`open_decisions`・`.env`・LaunchAgent・パラメータ一覧・低 S/N フィード初回監査

- **バケット A 11 旗の扱い（P0-05 ベースライン確定後に適用）**:
   - `HEALTH_FINDINGS`（3 日 `#ops` 確認済→`final=1`＋旧 heartbeat 文字列と旗の 10 項目削除）
   - `EVENTNEWS_STALE_REGEN`（期限 12-05 超過、543 行蓄積→内容確認で昇格/削除即決）
   - `TITLE_SYSTEM` / `SUMMARY_TTP_AXIS_FILTER` / `TRANSLATE_RETAIN_LINES_V2` (705 行) / `PIR_FOCUS_CLAIM_GATE` (396 行) / `LEDGER_REFRESH_GATE` (187 行) / `EVENTNEWS_MERGE_CLOSURE_RECHECK` (134 行・Opus 2 回裁定)
   - **`SUBJECT_HARM_GATE`（削除・昇格の対象外：32 行確認の上で残置維持し `decide_by` を Phase 4 `article_victims` 単独実証完了へ更新）**
   - `AXES_LOW_JP_BREACH`（11-28 線 3 不合格→10 項目削除）・`ACH_COUNT_INVARIANT`（不要なら旗分岐削除、純関数維持）
   - `EVENTNEWS_CONFLICT_ROWS` へ `decide_by: '2027-02-28'` 付与（宙吊りゼロ化）。
2. **`docs/open_decisions.md` 陳腐化 10+ 件クローズ & `data/eval/plan_ledger/plan.yaml` アーカイブ**:
   - 付録 C の #7,#8,#9,#10,#14,#17,#18,#19,#20（9 件）＋ #4（本書 KPI 置換）＋ #15（`PIR_FOCUS_CLAIM_GATE`）を元文書記録の上クローズ。#2（既存台帳掃除）は dry-run 実施して結果次第でクローズ/承認適用。
   - `plan.yaml`（11-16 停止）を `data/eval/plan_ledger/archive/plan_2026_11_16.yaml` へ移動。
3. **`.env`・`gates/allow/`・旧 mirror リダイレクト整理**:
   - **`com.cti.kuebiko-mirror` LaunchAgent は現役の Tier0 `/app` 配信（`deploy_site.sh mirror`）のため絶対に停止・削除しない**。
   - 撤去対象は死滅済の `scripts/deploy_mirror_redirect.sh`・`scripts/deploy_mirror.sh` 内旧 `CLOUDFLARE_MIRROR_PAGES_PROJECT` 参照・`.env` 死滅キー（`CLOUDFLARE_MIRROR_PAGES_PROJECT`, `MIRROR_ORIGIN`, `VITE_MIRROR_ORIGIN`, `SUMMARIZER_RUBRIC_V8R4` 等 0 caller 確認分）のみ。`tests/unit/gates/allow/` を 33 → `<=15` 行へ削減。
4. **`final` パラメータ 63 本の削減対象一覧作成**:
   - `scripts/audit_final_param_flags.py` で 63 本すべてを「常設必須（URL/timeout/concurrency/retention/UA）」vs「削除候補（旧 rubric/model 固定値・冗長パラメータ ~20–25 本）」へ分類確定。
5. **真の低 S/N フィード初回棚卸しレポート**:
   - **重要制約（ライブ実測で判明）**: `importance='high'` 率のみで判定すると `ransomware.live`・`Defense News`・`NK News`・`The Diplomat`・`FDD` 等のレーン A1/A3 中核ソースを誤除外してしまう。
   - 無効化条件を厳格二重化：① 過去 30 日全記事で **レーン A1〜A4 到達 0 件・レーン B (PIR) 到達 0 件・地図/`japan_watch`/`alert`/`brief` 貢献 0 件**（P0-04 結果）**AND** ② P0-05b の低貢献候補フィード盲検（`n>=60`）で見逃し 0 件。両条件を満たすフィードのみ無効化候補として提示→承認分のみ無効化。
6. **`scripts/`・`docs/` アーカイブ（Phase 0 分）**:
   - ゼロ参照確認済の旧実験スクリプト（`s1..s25`, `n1..n20` 等）を `scripts/archive/` へ、完了済旧文書を `docs/history/` へ移動し、`test_script_imports.py`・`test_md_links.py` 緑を確認。

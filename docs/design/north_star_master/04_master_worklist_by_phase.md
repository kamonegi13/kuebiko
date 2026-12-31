# kuebiko 全体統合 マスター作業手順書（Phase 0〜4・1 行 1 タスク DAG）

> **上位文書**: [00_overview.md](00_overview.md) / [01_detail_phase0_baseline_and_hygiene.md](01_detail_phase0_baseline_and_hygiene.md) / [02_detail_phase1_safety_and_core.md](02_detail_phase1_safety_and_core.md) / [03_detail_phase2_3_4_models_and_convergence.md](03_detail_phase2_3_4_models_and_convergence.md)
> **原則**: **1 行 ＝ 1 実行可能タスク（1 commit または 1 承認操作）**。依存（DAG）と配備境界を厳守し、`[要承認]` マーク操作は dry-run・費用・対象一覧を提示して利用者承認後に実行する。
> **絶対禁止**: `config/cti/actor_aliases.yaml` には触れない・`git add` しない。`kuebiko` を `docker stop` しない。

---

## Phase 0：定義固定・遡及基準値測定・無リスク衛生一掃（`$0`・GPU 0）

| ID | 1 タスク内容（1 commit / 1 操作） | 依存 | 種別 | 検証コマンド / 完了条件 |
|---|---|---|---|---|
| **P0-01** | `scripts/snapshot_phase0_baseline_inputs.py` 作成＆**即時実行**（`run_logs` 30 日スナップショット＋固定窓メタを `data/eval/phase0_baseline/` へ保全、日次 purge 消失防止） | — | 調査 | `manifest.json` 生成・`actual_min_ts` 記録・欠損なし |
| **P0-02** | 本設計書セット（`docs/design/north_star_master/00..04.md`＋`06`/`07`/`wave3_master_scope_audit.md`）をコミット・push | — | `[要承認]` | `uv run pytest tests/unit/gates/test_md_links.py` 0 errors |
| **P0-03** | `config/cti/lanes_and_theatres.yaml`（レーン A1〜A4/B 基準・10 戦域語彙・日次上限）と `docs/replay_prereg/north_star_kpi_rules.md`（KPI 判定規則・`O1④ <=3/110` 許容件数）を作成 | P0-02 | コード | YAML 検証＋`test_md_links.py` 緑 |
| **P0-04** | `scripts/offline_lane_theatre_tag.py` 作成＆実行（過去 30 日 11,663 件へオフラインでレーン A1〜A4/B・戦域を付与し日次件数・先行翻訳比率を実測） | P0-01, P0-03 | 調査 | レーン別日次中央値/P95・先行翻訳対象比率レポート出力 |
| **P0-05a** | `scripts/measure_phase0_baseline_quant.py` 作成＆実行（定量分：KEV/JPCERT 捕捉・国内侵害突合・取得〜投稿/公開〜取得 P95・重複通知率） | P0-04 | 調査 | 定量ベースライン JSON 出力 |
| **P0-05b** | `scripts/measure_phase0_baseline_blind.py` 作成＆実行（Opus 盲検分：一般棄却 `n>=150`・`geo_cue` 棄却 `n>=150`［母数 `1,196` 確認済］・真のゼロ貢献候補フィード `n>=60`・通知誤報 `n>=110`［母数 `1,193` 確認済］・誤統合/近傍分裂 各 `n=60`［母数 `1,020` 確認済］・IOC `n>=50`） | P0-05a | `[要承認]`<br>*(Bridge 費用承認)* | `baseline_metrics.json` 確定（未実装 3 指標 `N/A` 明示） |
| **P0-06** | `batch_set_jobs_enabled`＋`POST /api/v1/jobs/batch-toggle` (`local_only`)＋`pause_jobs.py` batch 対応＋`compact_config_versions` 実装（日次 hygiene 組込） | P0-02 | コード | `uv run pytest tests/unit/test_pause_jobs.py tests/unit/test_config_store.py tests/unit/test_write_policy.py`＋`mypy --strict` 緑 |
| **P0-07** | `scripts/compact_job_schedules_versions.py --dry-run` → 承認後 `--apply`＋`VACUUM ANALYZE`＋DB `channels` `'vuln'` 棚卸し整理 | P0-06 | `[要承認]` | `job_schedules` = 最新 50 版＋保護行、`kuebiko` 正常 |
| **P0-08** | 既存 `scripts/restore_rehearsal.sh`＋`pg_export_snapshot()` / `pg_dump --snapshot` による事前ダンプ＆同一スナップショット行数 100% 一致復元試験を実行 | P0-02 | `[要承認]` | `restore_rehearsal.sh` 終了コード 0・ダンプ保全確認 |
| **P0-09** | `scripts/drop_unregistered_backup_tables.py --dry-run`（未登録 backup 30 表の 0 参照検証）→ 承認後 `--apply` | P0-08 | `[要承認]` | PG テーブル数 `111 → 81`、`kuebiko` 稼働正常 |
| **P0-10** | 全 16 不要モデル割当ゼロ確認の上、`ollama rm` 16 本削除＋`docs/llm_stack_history.md` 追記＋`model_registry.py` `26b` 例外整理 | P0-05b | `[要承認]` | `ollama list` = 保持 6 モデルのみ、`test_llm_client.py` 緑 |
| **P0-11** | 保護リスト除外確認の上、`data/mlx`・`data/cloud-runs` 旧世代 `du -sh` 提示 → 承認後削除 | P0-05b | `[要承認]` | `data/cloud-base-hf`/`data/eval`/現行・1世代前無傷 |
| **P0-12** | `scripts/flag_decision_report.py`・`scripts/audit_final_param_flags.py` 作成＆バケット A 11 旗標本監査＋`final` パラメータ 63 本削減一覧作成 | P0-02 | 調査 | 11 旗監査レポート＋パラメータ削減一覧出力 |
| **P0-13a** | バケット A 10 旗の昇格/10 項目削除（**`SUBJECT_HARM_GATE` は残置し `decide_by` を Phase 4 実証後へ更新**）＋`EVENTNEWS_CONFLICT_ROWS` 期限付与 | P0-05b, P0-12 | `[要承認]` | 期限超過旗 **0 本**、`changelog_flags.md` 更新、`pytest tests/unit/gates/` 緑 |
| **P0-13b** | `open_decisions.md` 陳腐化 11 件クローズ（#2 台帳掃除 dry-run 含む）＋`data/eval/plan_ledger/plan.yaml` アーカイブ | P0-13a | `[要承認]` | `test_md_links.py` 緑 |
| **P0-14** | `deploy_mirror_redirect.sh` 撤去・`deploy_mirror.sh` 旧変数削除・`.env` 死滅キー承認削除・`tests/unit/gates/allow/` 削減（33→<=15 行）（**※現役の `com.cti.kuebiko-mirror` LaunchAgent は絶対保持**） | P0-02 | `[要承認]` | `uv run python -m src.main --dry-run`＋`pytest tests/unit/gates/` 緑 |
| **P0-15** | 真のゼロ貢献フィード棚卸し（30 日全記事で全レーン A/B・地図/`japan_watch`/`alert`/`brief` 貢献 0 **かつ** P0-05b 盲検見逃し 0 のみ承認無効化。`ransomware.live`・`Defense News`・`NK News` 等は保護）＋ゼロ参照旧 `scripts/`・`docs/` アーカイブ | P0-05b, P0-13b | `[要承認]` | `test_script_imports.py`・`test_md_links.py` 緑 |
| **P0-DEPLOY** | Phase 0 コード変更を `scripts/deploy_app.sh` で配備（`kuebiko`＋`readonly` のみ） | P0-06..P0-15 | `[要承認]` | 全テスト緑＋`/api/v1/health-status` 全緑 |

---

## Phase 1：安全契約・L0/L1/L2 基盤・レーン A/B・需要駆動転換（`$0`）

| ID | 1 タスク内容（1 commit / 1 操作） | 依存 | 種別 | 検証コマンド / 完了条件 |
|---|---|---|---|---|
| **P1-04** | `src/export/public_safety_filter.py`（全自由文・派生物 fail-closed＋被害未解決エントリ非公開＋Grok 単独根拠遮断）＋`public_suppressed` 列 DDL＋`scripts/purge_public_entity.sh`（静的/索引/CDN 即時パージ）実装 | P0-DEPLOY | コード | `uv run pytest tests/unit/test_public_safety_filter.py tests/unit/test_public_export.py` 緑 |
| **P1-05** | `claimed_only`（`ransomware.live` 等）の `#alert` 送信禁止＆`#japan-watch` `[攻撃者主張・未確認]` 明記実装＋単体テスト固定 | P0-DEPLOY | コード | `uv run pytest tests/unit/test_jp_urgent_alert.py` 緑 |
| **P1-06a** | `src/eventnews/correction_propagation.py`（分割/取消/L1 訂正 → 既存列 `event_item_versions.invalidated_at` 設定 & `situation_evidence.assessed_at=NULL` リセット）実装 | P0-DEPLOY | コード | `uv run pytest tests/unit/test_correction_propagation.py` 緑 |
| **P1-06b** | PIR 変更時 7 日再評価トリガ＋新規 KEV 単独事象化（KEV 登録日錨・既存列 `event_items.origin='kev_standalone'` で空事象掃除除外・全過去記事再導出）実装 | P0-DEPLOY | コード | `uv run pytest tests/unit/test_kev_rederive.py tests/unit/test_pir_reeval_trigger.py` 緑 |
| **P1-08** | `src/scheduler/overload_guard.py`（発動/復帰数値閾値固定・速報経路全体保護・関門不能時 `#japan-watch` 未確認＋`overload_recheck_pending=1` 記録）＋`tests/unit/test_prompt_injection_resilience.py` 実装 | P1-05 | コード | `uv run pytest tests/unit/test_overload_guard.py tests/unit/test_prompt_injection_resilience.py` 緑 |
| **P1-DEPLOY-A** | **【先行配備】安全契約群を配備＋Tier0 公開面を全件再ビルド（全件 fail-closed 先行有効化）** | P1-04, P1-05, P1-06a, P1-06b, P1-08 | `[要承認]` | 公開面テスト・`/api/v1/health-status` 全緑 |
| **P1-01** | `scripts/diagnose_pair_v3_mismatch.py` 実行（`pair_judge_v3.json` `s26r` 不一致影響計測 → 必要時 `s27det28c` で再学習） | P0-DEPLOY | 調査/コード | `pair_judge_v3.json` メタ整合＋AUC 非劣性確認 |
| **P1-02** | `org_identity_cache`・`event_pair_cache` 2 表 DDL 追加（`input_sha` に `event_kind` 値＋モデル版含む、下流は `p_same` 共有・KB 失効キー・CVE 候補限定）実装 | P1-01 | コード | `uv run pytest tests/unit/test_identity_cache.py` 緑 |
| **P1-07** | `src/ops/monitors/` へ 4 新規 Monitor 追加（`recall_audit.py`・`pir_lifecycle.py`・`source_sn.py`・`storage_growth.py`）＋`findings.py` 登録 | P0-DEPLOY | コード | `uv run pytest tests/unit/test_ops_monitors.py` 緑 |
| **P1-09** | `W3-D1`/`W3-D2`: `src/prompts/v2_compiler.py`（15 DB rubric＋33 spec・`ioc_llm_verifier_rubric` 統一・48-spec `{{}}` 0 漏れ・**本番未接続で現行出力一致保証**）＋Compact Slot 4＋`scripts/eval_wave3_sft.py` 実装 | P0-DEPLOY | コード | `uv run pytest tests/unit/test_v2_compiler.py` 緑（48/48 spec `{{}}`=0） |
| **P1-10** | `scripts/eval_s27_structural_gates.py` 実行（4 旗反転差分＋Opus 盲検＋`vuln_notability` P1 18 日集計）→ 承認後 採用分 `code_default=1`/却下分 10 項目削除 | P0-DEPLOY | `[要承認]` | `report.md` 確定・単体テスト全緑 |
| **P1-11** | `scripts/audit_geo_rescue_qc_qd.py` 実行（429 行＋12 月診断）→ Type A/B 質問文修正 commit ＋ `geo_rescue_model.json` 非使用確認後退役 | P0-DEPLOY | `[要承認]` | `qc`/`qd` 改善確認・`test_geo_rescue_judge.py` 緑 |
| **P1-12a** | `article_victims` テーブル DDL（`03 §3.1`・`data_registry.yaml`/`fill_rate_audit.py` 同時登録）＋`Step.VICTIM_RECORD` shadow 書込を前倒し実装 | P1-DEPLOY-A | コード | `uv run pytest tests/unit/test_article_victims_store.py` 緑 |
| **P1-12b** | `scripts/audit_victim_record_v5_fusion.py` 実行（12 月 60 記事 C1〜C12 監査）→ 合格時は公開面 `article_victims.confirmation` 接続で `confirmed` のみ解除＆過去被害記事の非表示/遡及方針確定（**不合格時は fail-closed 維持のままレーン A1 は現行 `importance_v2`＋`local_kb` で続行**） | P1-12a | `[要承認]` | 監査レポート確定・公開面テスト緑 |
| **P1-13** | `articles` へ `subject_country_iso`/`theatre`/`lanes_json` 列 DDL 追加・L1 格納実装＋`scripts/backfill_theatre_90d.py` 実行（**過去 90 日 `29,689` 件を 100% 決定論・LLM 0 呼出 `<30 秒` で遡及**） | P0-DEPLOY | `[要承認]` | 90 日以上遡及完了・E3 混入率 `<10%` 確認 |
| **P1-14a** | `src/cti/lane_classifier.py`（レーン A1〜A4/B 判定→`articles.lanes_json` 保存・理由タグ・日次上限/折りたたみ・A3/A4 即時例外）実装＋既存未訳記事への `lanes_json` 遡及付与 | P1-12b, P1-13 | コード | `uv run pytest tests/unit/test_lane_classifier.py` 緑 |
| **P1-14b** | ダッシュボード Morning Triage View（`DashboardPage.tsx`/`overview.py`：レーン A1〜A4・PIR・軍事×CTI 注目）実装 | P1-14a | コード | `cd frontend && npx tsc --noEmit && npx vitest run` 緑 |
| **P1-15a** | `body_translate_backlog.py` レーン A/B 優先化（`articles.lanes_json` 参照・切戻し旗 `BODY_TRANSLATE_LANE_ONLY` 付）実装 | P1-14a | `[要承認]` | `uv run pytest tests/unit/test_body_translate_backlog.py` 緑 |
| **P1-15b** | `hourly-upkeep` 順序変更（`job_registry.py:849` で `body-translate-backlog` を末尾オフピークへ移動） | P1-15a | コード | `uv run pytest tests/unit/test_job_registry.py` 緑 |
| **P1-15c** | `pir-spotlight` 差分トリガ化（`spotlight/runner.py`：無変化 PIR スキップ・週次強制リフレッシュ維持・切戻し旗付）実装 | P1-14a | `[要承認]` | `uv run pytest tests/unit/test_spotlight_runner.py` 緑 |
| **P1-16** | `EVENTNEWS_REWRITE_MODE` (`always` vs `drop_first`, `n=40`) 盲検評価 → 合格・承認後、`event_news` レーン A/B＋複数報道優先＆5 条件差分更新化（切戻し旗付）実装 | P1-DEPLOY-A, P1-14a | `[要承認]` | 盲検非劣性合格・`test_eventnews_runner.py` 緑 |
| **P1-17** | `src/assistant/tools.py` へ `actor_graph_neighborhood`（`lineage` 恒久除外）＋`theatre_cyber_timeline`（`EVENT_TS_EXPR` 錨・±14 日並列・90 日週平均＆`baseline_coverage_days` 併記・因果断定禁止）実装 | P1-13 | コード | `uv run pytest tests/unit/test_assistant_graph_tool.py` 緑 |
| **P1-DEPLOY-B** | **【本配備＋48–72h 観測】Phase 1 機能群を配備し、未実装だった O5①・O5③・O4② 基準値＆オンデマンド翻訳 P95 を Canary 確定** | P1-DEPLOY-A, P1-01, P1-02, P1-07, P1-09..P1-17 | `[要承認]` | 48–72h で O1〜O5 退行ゼロ・ピーク遅延＆GPU 改善確認 |
| **P1-03** | `pair_judge_v2.json`・`assign_model_probe.json`・`Step.DEDUP_CLUSTER_JUDGE`・`Step.EMBED` の呼出元ゼロ化＆10 項目削除 | P1-DEPLOY-B | コード | `grep` 残存ゼロ・`pytest tests/unit` 緑 |
| **P1-18** | 主要 `final` 二値死分岐 ~35 本の 10 項目削除＋ラチェット型 `test_flag_governance.py`（残存 ~41 本＋安全スイッチ 5 本を `final_binary_toggles.txt` に固定し増加禁止・新設旗 `decide_by` 必須）実装 | P1-DEPLOY-B | コード | `ruff`/`mypy --strict`/`pytest tests/unit` 全緑 |
| **P1-DEPLOY-C** | **【削除系配備】P1-03・P1-18 を配備（Phase 2 の前提完了）** | P1-03, P1-18 | `[要承認]` | 全テスト緑＋`/api/v1/health-status` 全緑 |

---

## Phase 2：ML 疎結合化 & ステップ別 SFT 公平判定（`$0`）

| ID | 1 タスク内容（1 commit / 1 操作） | 依存 | 種別 | 検証コマンド / 完了条件 |
|---|---|---|---|---|
| **P2-01** | `scripts/profile_75h_regen_breakdown.py` 作成＆実行（75h 再生成の工程別 GPU 時間内訳実測） | P1-DEPLOY-C | 調査 | `75h_breakdown.json` 出力 |
| **P2-02** | `scripts/ablate_ml_s_features.py` 作成＆実行（中核 7 ML の Arm 0 現行 / Arm 1 S 特徴量抜き / Arm 2 固定モデル比較） | P2-01 | 調査 | 各 ML の AUC/F1 差表＆削除可能特徴量リスト確定 |
| **P2-03** | 合格した ML の S 特徴量削除・疎結合モデル反映（不要判定モデルがあれば退役、ML `5〜7 本` 化） | P2-02 | `[要承認]` | 対象 ML 全テスト・CV 合格 |
| **P2-04** | `scripts/eval_base_vs_sft_matrix.py` 実行（同条件 `five_slot+KB`＋現行 SFT 本番プロンプト参考腕・Split 1〜2・事前固定非劣性幅・VRAM 入替 `load_ms` ベンチ込み＋Opus 盲検） | P1-DEPLOY-C | `[要承認]`<br>*(GPU 空き枠＋Bridge 費用承認)* | `decision_sheet.md` 確定（全ステップの P3-A / P3-B / 現行維持判定） |
| **P2-GATE** | `decision_sheet.md` に基づき、Phase 3 の RunPod 課金対象枠と非 SFT 切替枠を利用者承認 | P2-03, P2-04 | `[要承認]` | Phase 3 スコープ・RunPod 費用上限ロック |

---

## Phase 3：ステップ別モデル更新 & 対称 Canary（P2-GATE 承認枠のみ実行）

| ID | 1 タスク内容（1 commit / 1 操作） | 依存 | 種別 | 検証コマンド / 完了条件 |
|---|---|---|---|---|
| **P3-01** | `src/graph/same_actor_context.py`（`VerifiedGraphEdge`: `EDGE_SAME_ACTOR` のみ）＋`pattern_gates.py`/`overall_gates.py` 二値区別＋旗 `SYNTHESIS_GRAPH_SAME_ACTOR` (`off`, `decide_by` 付) 実装 | P2-GATE | コード | `test_pattern_gates.py`・`test_overall_gates.py`・`test_same_actor_context.py` 緑 |
| **P3-02** | `scripts/check_model_canary.py`（P3-A/P3-B 共通 5 KPI＋黄信号延長判定）＋（必要時）`scripts/regen_wave3_features.py`（複合 PK 冪等・3 時間チャンク・DLQ 分離）実装 | P2-GATE | コード | 単体テスト＋`--dry-run` 緑 |
| **P3-DEPLOY** | **【事前配備】P2-03（ML 疎結合）・P3-01・P3-02 を配備** | P2-03, P3-01, P3-02 | `[要承認]` | 全テスト緑＋`/api/v1/health-status` 全緑 |
| **P3-03** | *(P2-GATE で S 枠 SFT 承認時のみ)* `s28_mini_r2`（~$3）→ `s28` フル学習（`title_ja` 撤去・`int8`、~$25–30）→ Split 2 評価＋Opus 盲検 | P3-DEPLOY | `[要承認]` | `judgment` 過学習なし・反例耐性 `>=95%`・全 S 課題合格 |
| **P3-04** | *(P2-GATE で N 枠 SFT 承認時のみ)* `n22` フル学習（`five_slot`+KB+`same_actor` 負例 20%、~$20–25）→ 拡充 DPO（~$10–15、`int8`）→ Split 3/4 評価＋Opus 盲検 | P3-DEPLOY | `[要承認]` | DPO 純勝・`pattern_gates` 置換率悪化なし |
| **P3-05** | `model_tiers` へ承認済モデル切替（P3-B 非 SFT `gemma4:26b` および/または P3-03/04 合格 SFT；**Canary 中は残存 ML 特徴量ステップのみ `step:` 上書きで旧モデル供給を維持**）＋`release_manifest.json` (`schema_version=2`) 原子切替 *(※全ステップ現行維持なら P3-05〜07 を N/A 完了)* | P3-DEPLOY＋承認済 P3-03/04 | `[要承認]` | `GET /api/v1/model-tiers` 正常・`dry-run` 緑 |
| **P3-06** | **P3-A / P3-B 共通 48–72h Canary 監視**（`check_model_canary.py`：黄信号は +48h 延長調査、赤なら即 `model_tiers/revert`） | P3-05 | 監視 | 5 KPI 全緑確定 |
| **P3-07** | *(SFT・非 SFT 問わず「残存 ML が依存する S 由来特徴量の供給元モデルが変わった場合すべて」)* 冪等チャンク特徴量再生成＋残存 ML 再学習 → 再学習済み ML と特徴量供給モデルを原子切替 → `llm_stack_history.md` 更新＋2 世代前 Ollama モデル削除 | P3-06 | `[要承認]` | 全 ML 非劣性合格・`ollama list` クリーン維持 |

---

## Phase 4：骨格収束（L1・L2・死分岐完全焼却・二重ストア吸収・UI 完遂）

| ID | 1 タスク内容（1 commit / 1 操作） | 依存 | 種別 | 検証コマンド / 完了条件 |
|---|---|---|---|---|
| **P4-00** | **【期日独立】`2027-01-31` 満了旗 19 本（M13 content gates 等）の一括判定＆適用**（Phase 3 進捗を待たず期日到来時に独立実行） | P0-DEPLOY | `[要承認]` | `scripts/flag_decision_report.py --due 2027-01-31` 判定・`changelog_flags.md` 更新 |
| **P4-02a** | C1〜C7（速報・重要度・国・件数・重要インフラ盤）の `article_victims` shadow 切替を実装・**配備** | P3-06 | `[要承認]` | shadow 比較ログ稼働確認 |
| **P4-02b** | 30 日 shadow 実証（E1 誤報 `0 件`）後、C1〜C7 を `article_victims` へ昇格＆`SUBJECT_HARM_GATE` 10 項目削除卒業・配備 | P4-02a＋30 日 | `[要承認]` | E1〜E2 回帰テスト全緑・`fill_rate_audit` 正常 |
| **P4-03** | C8〜C12（dedup・alert_dedup・台帳強い錨・eventnews 結合・地図/STIX `role`＋TLP/有効期限）を `article_victims` へ切替・配備 | P4-02b | `[要承認]` | E4 回帰テスト＋STIX 2.1 スキーマ検証緑 |
| **P4-04** | L2 同一性単一エンジン統合（`dedup`/`eventnews/hourly`/`one_path_live` の `identity_decide`＋`event_pair_cache` 収束・`pair_model.json` 退役・必要時 `dedup I-4`/`reading_v3` 合流）＆配備 | P4-03 | `[要承認]` | O3 誤統合 `<=5%`・過剰分裂 `<=10%`・`pair_model.json` 0 参照 |
| **P4-05** | 残余 `final` 二値死分岐 ~41 本の 10 項目削除（`final_binary_toggles.txt` を安全スイッチ ~5 本へ縮減）＋不要パラメータ ~20–25 本削減 | P3-06, P4-00 | `[要承認]` | `runtime_flags.yaml` 合計 **`<= 58 本`**、`test_flag_governance.py` 緑 |
| **P4-06a** | `geo_orgs`/`geo_cities`/`geo_admin1` の全読取箇所を `local_kb` へ切替・**配備＋稼働確認** | P4-03 | `[要承認]` | 旧 3 表へのクエリ 0 件・全テスト緑 |
| **P4-06b** | `P4-06a` 稼働確認＋`pg_dump` 後、旧 `geo_*` 3 表＋廃止シャドウ/空表 10〜12 表を削除 | P4-06a | `[要承認]` | PG テーブル数 **`69〜72 表`** 達成、`kuebiko` 正常 |
| **P4-07** | UI 週次 15 分レポート導線（`週次総括` ⇄ `週次深掘り`）＋脅威マップ/脅威状況の **戦域別 ±14 日並列相関パネル（`EVENT_TS_EXPR` 錨・90 日週平均＆実カバー日数併記・因果断定禁止明記）** 実装・配備 | P3-06 | `[要承認]` | `cd frontend && npx tsc --noEmit && npx vitest run` 緑 |
| **P4-08** | `#1 ledger_semantic_grounding` の Phase 3 後 2 週 O4 盲検に基づく最終採否判定・`open_decisions.md` クローズ・最終確認 | P4-04..P4-07 | `[要承認]` | O1〜O5 全主指標＋全副指標（フラグ `<=58`・表 `69〜72`・ML `5〜7`・GPU `179〜197h`）達成確認 |

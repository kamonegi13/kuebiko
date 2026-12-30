# 05. 検証計画（`WF-P`・`WF-G`・`WF-V00`〜`WF-V08`）& 作業一覧（Worklist）

> 運用規約: **厳格 1 行 = 1 コミットまたは承認つき 1 操作**（全複合行を分割済・DAG 順上から下へ完全整合）。前提行が済んでいない行は始めない。
> 記号: `D` = 本番配備 (`scripts/deploy_app.sh`), `F` = 旗変更（**必須セット: `config/runtime_flags.yaml`＋`scripts/gen_compose_env.py`＋`docs/changelog_flags.md`**）, `G` = GPU 使用（使い捨て読取専用コンテナ＋`scripts/prod_pause.sh`）, `O` = Opus × Gemini 二重盲検＋10% 人手抜き取り確認（Opus 大量実行は `CLAUDECODE_USAGE_TAG`・費用上限・`--health`・利用者承認必須、AGENTS.md §14）, `W` = DB 書き込み/スキーマ移行・Web UI 変更。
> **時期制約（2026-12-30 更新）**: 利用者承認により `coherence_1227`（残件 `eventnews_stale_regen` は 48h+ 正常稼働・shadow 確認済）の 12/31 待ちを前倒しし、2026-12-30 より `WF-0a`/`WF-1`/`WF-0b`/`WF-2` を順次配備・評価へ移行する。

---

## 1. ホールドアウト期間割当 & 統計・バイアス統制規約

1. **ホールドアウト期間の事前固定（使い回し禁止）**:
   - **Wave 2 較正専用**: `2026-10-01〜10-29`（`WF-V01` の `cos` 閾値較正のみ。**`WF-V01` 評価での流用禁止**）。
   - **Wave 2 評価ホールドアウト**: `2026-10-30〜11-28`（`WF-V01`〜`WF-V05`）。
   - **Wave 3 未使用新規ホールドアウト 6 区分（互いに完全非重複）**: `s28`/`n22` 学習カットオフ以降に、**`WF-3-01b` 小規模試験 dev 部分集合**・**`WF-3-04` プローブ較正専用標本**・**B1/B2 dev 勝者選択窓**・**窓 A（`WF-V06`）**・**窓 B（`WF-V06b`）**・**窓 C（`WF-V07`）** を互いに非重複の日付窓／標本分割として事前登録書へ固定する（流用禁止）。
   - **非 SFT `WF-G`**: 学習期間と重なる過去記事も利用可（貴重ホールドアウトを消費しない）。
2. **盲検審査のバイアス統制**: X/Y 無作為入替、A/A 対照 10% 混入、長さ統制ルール明記、網羅性正解集合は全マッチ記事（DB 全量）から独立作成、不一致時再裁定＋10%（最低 5 件）人手抜き取り確認。

---

## 2. 事前登録・検証計画一覧

| ID | 対象 | 標本・腕構成 | 主指標・合格線（事前固定） | 守り・特記 |
|---|---|---|---|---|
| **WF-P01** | MLX キャッシュ保持方式 | `s27det28c` 10 記事 × 3 step（連続 vs 交互） | 交互時の `prompt_eval_ms` 増加率を実測 → `WF-3-08a2` バッチ順変更要否決定 | `s27` 自身で実測 |
| **WF-P03** | logprob A/A 揺れ基準 | `pir_focus_claim`・`geo_rescue` 各 50 件 | 反転率・logit 差 95% 上限固定 | `WF-V00` 基準 |
| **WF-V00** | Wave 0a / 0b 検証 | 0a: 7 日再生＋S 100 call / 0b: `dialog` 4 step (6 prompt) 各 30 問（`gemma4:26b` 本番直接） | 0a: プロンプト 100% 一致・揺れ `WF-P03` 以内・prefill 短縮。0b: JSON 破損 0・`pir_compile` 適合・`precise_search` nDCG 維持＆p95 遅延許容内 | Envelope 移行旗と機能修正旗を分離 |
| **WF-G (G0〜G4)** | 非 SFT `gemma4:26b` 設計検証 | G0 決定論被覆 / G1 5-Slot 60×2 / G2 KB 3 腕+反例 40+ / G3 Spotlight 24 窓 (**Opus 選抜+L1 天井含む**) / G4 `event_news` 30 事象 | 同一モデル内差分で設計不良を足切り・Wave 2 の 3 値判定材料化（**本番合格代替禁止**） | G3/G4 前に各 5 件速度実測・専用 GPU 枠確保 |
| **WF-V01** | `synthesis_detect` 絞込＋`DETECT_CLAIM_WRITE` | 較正 `10-01〜10-29`（流用禁止）→ 評価 **210+ クラスタ**・2×2 の 4 腕 | 過去統合再現率 `>= 98%`、重複開設の **対応のある差 95% CI 上限 `<= +2.0pt`**、盲検同等以上 | 印修正不合格時は W3 で再学習統合（2×2 `WF-G` 対象外） |
| **WF-V02** | `pir_spotlight` 事象集約＋決定論選抜＋有界 L1 | 層別 48 窓（`<=15`:12, `16-30`:12, `>30`:24） | **PIR 単位並べ替え検定 `p < 0.05`**（層別は許容幅つき参考）、全マッチ網羅率向上 | アンカー/識別子劣化なし・総 GPU `<= +10%` |
| **WF-V03** | 大型 `event_news` 選抜 & `discrepancy_check` 窓 | 9 記事超 **40 事象**（主張単位事実照合）＋`discrepancy_check` 30 件（**`EVENTNEWS_CONFLICT_ROWS=1` 明示**、不足時は過去多媒体ペア決定論補完） | `event_news` 独自事実向上＆捏造増 0、`discrepancy_check` 1,800 字外検出向上＆0〜1,800 字劣化 0 | `v8_gate` 劣化なし・実質 L0 混入 0 |
| **WF-V04** | `digest_deep_dive` `hit_cap` 0 化→予算拡張 & `synthesis_analysis`/`adversarial` | 過去 12 週決定論被覆＋4 週盲検＋30 情勢＋20 件超 `adversarial` | `deep_dive` `hit_cap=0`・被覆向上・`point_grounding` 維持・`adversarial` チャンク一致 `>= 95%` | `OUTPUT_CAP_STRICT_RETRY` はステップ別 csv allowlist |
| **WF-V05** | 単一記事長文優先段落抽出 (`judgment`/`severity_axes`) | 各 **80 件**（うち別事件混在層 20 件） | 純改善 `>= +6 件` (`p<0.05`)・混在層誤爆 0 | ML ドリフト `<= ±10%`（2×2 `WF-G` 対象外） |
| **WF-V06** | **Wave 3 `s28` 単体＋全 S 非劣性** | 窓 A（未使用新規）、変更 step 200 入力＋反例 40+ ＋ 未変更 S 非劣性（高頻度 `triage_geo_rescue`/`event_kind`/`ioc_llm_verify`/`pair_judge` は **`n >= 400`**、低頻度 `subject_harm_judge`/`claim_support_judge`/`victim_record`/`dedup_cluster_judge` は過去 90 日非重複決定論再生で `n >= 200` または全件、プローブ `geo_rescue_judge` 含む全 S プローブは ROC-AUC 標本） | 対象合計 prefill `-40%` 以上（正規化）、C は Holm 補正後 `p<0.05`＋反例 `>= 90%`＋幻覚純増 0。未変更 S 非劣性（B-7）：**高頻度 step は点推定低下 `<= 1.5pt` かつ対応のある McNemar 95% CI 下限 `>= -3.5pt`、低頻度 step は点推定低下 `<= 1.5pt` かつ正確 CI 下限 `>= -5.0pt`、S 枠 5 プローブ＋`geo_rescue_judge` は閾値非依存 ROC-AUC 低下 `<= 0.01` のみ**（閾値込み判定は `WF-V06b`） | `build_envelope` 再生バイト一致 golden 通過 |
| **WF-V06b** | **S 枠 5 プローブ（6 設問）再較正 & 9 ML 再学習関門** | 窓 B（未使用新規）、`s28` 特徴量再生成 (~75 GPU 時間・複合 PK `(article_id, model)` 併存) | 全 5 プローブ（6 設問）再較正後 AUC/F1 低下 `<= 0.01`、全 9 ML モデル（[01 §5](01_step_inventory_and_baseline.md)）F1/AUC 低下 `<= 0.01` | `n22` 進行の必須関門 |
| **WF-V07** | **Wave 3 `n22` 評価＋全 N 非劣性** | 窓 C（`s28` 実要約入力）、`event_news` 60 対＋`synthesis` 40 対＋`spotlight` 24 窓＋反例 40+ ＋ 未変更 N（`article_translate` 本文+見出し 100 対、`digest_deep_dive_select` 過去 4 週） | `spotlight` 3 段階 prefill `-50%` 以上、C 有意改善＋反例 `>= 90%`＋幻覚純増 0。未変更 N 非劣性（B-7）：**`article_translate` 盲検点推定低下 `<= 1.5pt`・`parse_fail`/`hit_cap` 純増 `<= 1`、`digest_deep_dive_select` 網羅率低下 `<= 2.0pt`** | `parse_fail`/`hit_cap` 純増 `< 2` |
| **WF-V08** | 結合・正規化 prefill 実測・7 日監視 | 切替後 7 日本番 `llm_usage`・`prompt_budget_log` | **呼出・1k 入力トークンあたり prefill `-40〜70%`**（`WF-P01` 不可＋バッチ順未実施時 `-10〜20%`）、総 GPU `-2.6〜5.3%` 参考、誤発火 0 | `release_manifest` 即時ロールバック確認済 |

---

## 3. 作業一覧（Worklist: 厳格 1 行 = 1 コミットまたは 1 操作・上から下へ完全 DAG 順）

### 束 WF-P — 前提計測（2027-01-01 以降またはジョブ非スキップ空き枠・GPU <10 分）
- [x] WF-P-01 〔MLX キャッシュ保持実測 (`WF-P01`)〕`s27det28c` 連続 vs 交互 3 step の `prompt_eval_ms` を計測し `data/eval/wf_p01/report.json` へ記録 ／ 印: G — 2026-12-30 実測済（連続中央値 `71.66ms` / 平均 `70.44ms` vs 交互中央値 `102.91ms` / 平均 `175.51ms`、比 `1.436x` / `2.49x` → **`WF-3-08a2` バッチ順変更要 (`true`)**）
- [x] WF-P-03 〔logprob A/A 揺れ基準 (`WF-P03`)〕`pir_focus_claim`・`geo_rescue` 各 50 件でキャッシュ有無 A/A 揺れ上限を記録 ／ 印: G — 2026-12-30 実測済（`geo_rescue`: 0/50 反転・diff `0.0`、`pir_focus_claim`: 1/50 境界反転 `2.0%`・`prob_diff_p95=0.02885`）

### 束 WF-0a — Wave 0a: ゼロリスク即効修正（コード実装は今すぐ可、配備は 2027-01-01 以降）
- [x] WF-0a-01 〔`pir_focus_claim_judge` ループ反転〕`src/digest/pir_daily_focus.py` の `_shadow_claim_gate`（本番既定）と `_score_claim_sentences` 双方を共通の反転バッチヘルパへ統合（skip なし・`_claim_max_score` 維持） ／ 確認: 単体テスト緑 ／ 印: — — `ef33dc76`
- [x] WF-0a-02 〔`pir_llm_judge` ローテーション付 PIR グループ化〕`src/pir/llm_judge.py` に純関数 `_group_and_rotate_by_pir(capped, *, now_jst=None)` を実装（`(yday + hour) % len(groups)`） ／ 確認: 単体テスト緑 ／ 印: — — `d4cdd619`
- [x] WF-0a-03 〔3 step `max_tokens` 明示＋`ProvenanceClient` 経由切断テスト〕`event_kind` (`64`＋範囲外 WARNING), `dedup_judge` (`256`), `judgment_classifier` (`1024`) へ `max_tokens` 設定＋`ProvenanceClient` ラップ経由の切断フォールバックテスト追加 ／ 確認: 単体テスト緑 ／ 印: — — `1c89c119`
- [x] WF-0a-04 〔未使用 `fetch_published` 呼出削除〕`src/ui/services/severity_axes_job.py:159` と `src/assessment/stateful.py:2673` の未使用呼出を削除（関数定義は `test_severity_axes.py`/`s_switch_retrain.py` 互換で維持。`SemanticGateScopeProvider` は現役 4 参照あり触らない） ／ 確認: 関連単体テスト緑 ／ 印: — — `9b569f0d`
- [x] WF-0a-05 〔`WF-V00` (0a) 確認 & 束 WF-0a 配備〕7 日再生＋S 100 call（`WF-V00` 0a）確認後、配備コミットを確定して `scripts/deploy_app.sh` 配備 ／ 確認: `health-status` 緑 ／ 印: G D ／ 前提: WF-P-03, WF-0a-01..04 — 2026-12-30 確認・配備済（`02671943`、`pir_focus_claim` prefill -97.7% `204.06ms->4.68ms`、`health-status` 12/12 緑）

### 束 WF-1 — Wave 1: To-Be 横断共通基盤 5 モジュール（今すぐ着手可・100% 既定挙動不変・GPU 0）
- [x] WF-1-01a 〔`text_budget.py` 切断基本処理＋`InputBudget`/`CallOutcome`〕既存 export を保ちつつ `cut_at_paragraph`, `excerpt_head_plus_windows`, `extract_priority_paragraphs`, `InputBudget`, `CallOutcome(call_id, step, ...)`（`step: str` 必須・`hit_output_cap`=`any_attempt`・`budget: InputBudget | None` 許容、R-1）を実装 ／ 確認: `tests/unit/test_text_budget.py` 緑 ／ 印: — — `216344ba`
- [x] WF-1-01b 〔`prompt_budget_log` DDL＋`call_id` 列移行＋`data_registry.yaml`＋M3 監視〕新規 `src/storage/prompt_budget_schema.py`（入力統計 6 列 NULL 許容＋PG/SQLite 双方の既存 2 表 `ALTER` を全集約、`pg_schema.py`/`schema_sql.py` 0 行変更）＋`src/storage/repo_prompt_budget.py`・`test_data_registry.py::_DDL_FILES` 追記・`config/data_registry.yaml`（writers/readers/30 日自動 purge）登録・`src/ops/monitors/prompt_budget.py`（独立 `MONITORED_BUDGET_STEPS` 周期表つき）実装＆`src/ops/finding_runner.py::MONITORS` 登録 ／ 確認: `test_data_registry.py`・`test_schema_parity.py`・`test_findings.py`・`test_size_ratchet.py` 緑 ／ 印: W ／ 前提: WF-1-01a — `4e74019a`
- [x] WF-1-01c 〔`budget_scope` ContextVar・`call_id` 6 箇所伝播・`ProvenanceClient.generate()` `watch_truncation()`〕`provenance.py`（`call_id`＋`budget_scope`）・`provenance_client.py`（`generate` にも `watch_truncation`、`TaskPrefixClient` 印付与後 `prompt_sha` 算出順・**`budget=None` でも `outcome.step` で 1 行記録される単体テスト固定、R-1**）・`local_usage.py`/`llm_client.py`/`repo_llm_usage.py`/`model_tiers.py`（933 行以内維持）/`generation_inputs.py`＋旗 `PROMPT_BUDGET_LOG`（`tests/conftest.py` で `0`）を実装 ／ 確認: ContextVar スレッド伝播・`budget=None` 記録・`test_db_connection_release.py`・`test_size_ratchet.py` 緑 ／ 印: F ／ 前提: WF-1-01b — `387610cd`
- [x] WF-1-02 〔`citation_contract.py` `DataBlock`・`EvidenceText`・無害化・`END_DATA_MARKER`〕`DataBlock`・`IndexedSource`・`EvidenceText`・制御トークン含む無害化・1-based 参照解決・攻撃文テスト・KB 限定 CVE 不通過テストを実装 ／ 確認: `tests/unit/test_citation_contract.py` 緑 ／ 印: — ／ 前提: WF-1-01a — `b41bbead`
- [x] WF-1-03 〔`article_views.py` L0 (`<ref: N>`) / 有界 L1・L2 (`[N]`)＋生スライス禁止 AST ゲート〕`DataBlock` を返す `render_l0_list`・`render_l1_citation_pool`（薄い記事事前除外＋再付番）・`render_l2_citation_pool` と既存箇所の理由付 allowlist を含む AST ゲートを実装 ／ 確認: `tests/unit/test_article_views.py`・`gates/` 緑 ／ 印: — ／ 前提: WF-1-02 — `267002d5`, `0066d32b`
- [x] WF-1-04 〔`src/prompts/envelope.py`（`prompt_id` 主キー・5-Slot + `verbatim_segments`）& `attach_fact_card` 統合〕純関数 `assemble_prompt()`（`verbatim` 時 0 切断 `InputBudget` 自動補完、`kb_placement="inline"` は最終 `variable_blocks` 末尾・`END_DATA_MARKER` 直前挿入）・`EnvelopeSpec` 登録簿・`attach_fact_card`（To-Be `prefix` 禁止、legacy 後方互換維持）・`check_prompt_parity.py --check-layout` を実装 ／ 確認: `tests/unit/test_prompt_envelope.py`・`test_prompt_parity_gate.py` 緑 ／ 印: — ／ 前提: WF-1-03 — `7301529a`
- [x] WF-1-05a 〔既存主要 10 step（非プローブ `ProvenanceClient` 経由）への `budget_scope` 計測接続（0 バイト不変）〕`triage`, `article_summary`, `article_translate`, `judgment_classify`, `ioc_llm_verify`, `event_news`, `pir_spotlight`, `digest_deep_dive`, `synthesis_analysis`, `pir_daily_focus` へ `budget_scope` を接続（`MONITORED_BUDGET_STEPS` と完全一致、B-1） ／ 確認: 全既存単体テスト 0 バイト不変緑 ／ 印: — ／ 前提: WF-1-01c, WF-1-04 — `4cb7a767`
- [x] WF-1-05b 〔束 WF-1 本番配備〕pre-push 緑確認後 `scripts/deploy_app.sh` で `prompt_budget_log` DDL と計測接続を配備 ／ 確認: 本番 `prompt_budget_log` 記録開始・`health-status` 緑 ／ 印: D ／ 前提: WF-1-05a — 2026-12-30 配備済（`02671943`、PG `prompt_budget_log` + `llm_usage.call_id` + `generation_inputs.call_id` 稼働、`health-status` 12/12 緑）

### 束 WF-0b — Wave 0b: 非 SFT (`dialog` 4 step / 6 prompt) の To-Be 先行完全移行（2027-01-01+）
- [x] WF-0b-01 〔`assistant_chat`（`plan`＋`answer`）Envelope 移行＋valid JSON クリップ〕旗 `CHAT_ENVELOPE_V2`・`CHAT_TOOL_JSON_CLIP`（全 6 ツール配列キー＋単一巨大要素縮約＋`SPEC_CHAT_ANSWER` 整合）実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-04 — `a8fc8f26`
- [x] WF-0b-02a 〔`pir_compile` Envelope 移行＋全 200 アクター提示〕旗 `PIR_COMPILE_ENVELOPE_V2`・`PIR_COMPILE_ALL_ACTORS`（Slot 1 DNF 規則 / Slot 2 全 200 アクター語彙＋見出し更新）実装 ／ 確認: `test_pir_compiler.py` 緑 ／ 印: F ／ 前提: WF-1-04 — `c7c48afa`
- [x] WF-0b-02b 〔`selector_proposal` Envelope 移行＋単体テスト新設〕旗 `SELECTOR_PROPOSAL_ENVELOPE_V2` を `src/ui/api/_source_html_preview.py` へ実装＋単体テスト追加 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-04 — `215b102e`
- [x] WF-0b-03 〔`precise_search`（`planner`＋`reranker`）Envelope 移行＋2 段分割 rerank〕旗 `SEARCH_ENVELOPE_V2`・`SEARCH_RERANK_CHUNKED`（20×3→上位 24 最終 rerank、1-based→0-based 変換で `service.py` 互換維持）実装 ／ 確認: `test_search.py` 緑 ／ 印: F ／ 前提: WF-1-04 — `1225d939`
- [x] WF-0b-04 〔`WF-V00` (0b) 事前登録 & `gemma4:26b` 本評価＋合格旗配備〕`docs/replay_prereg/wf_v00_dialog.md` コミット後、全 4 step を `gemma4:26b` で評価し合格旗を配備 ／ 確認: nDCG/遅延/JSON 破損 0 合格 ／ 印: F G D ／ 前提: WF-0b-01, WF-0b-02a, WF-0b-02b, WF-0b-03 — 2026-12-30 本評価 4/4 合格 (`165c7910`)・本番配備済 (`c7026213`, `health-status` 12/12 緑)

### 束 WF-2（実装）→ 束 WF-G（非 SFT 診断）→ 束 WF-2（本番 3 値評価・配備）（2027-01-01+）
- [x] WF-2-01 〔`discrepancy_check` 1,800 字維持＋最大 3 差異窓 (3,600 字)＋`shown_excerpt` 照合〕旗 `DISCREPANCY_WINDOW_EXCERPT`＋`build_discrepancy_prompt_with_texts()`（0 件時スキップ含む）実装 ／ 確認: `test_discrepancy_check.py` 緑 ／ 印: F ／ 前提: WF-1-05b — `9575388e`
- [x] WF-2-02a 〔`synthesis_detect` `cos` 閾値較正（`10-01〜10-29` 専用）& `DETECT_CLUSTER_ACTIVE_TITLES` 実装〕再現率 `>= 98%` の `cos` 閾値を較正し、`load_cluster_situation_vectors()`（既存 `score_merge_pairs` 2-tuple 互換維持）＋`SituationRow.updated_at` 上位 5 件安全枠＋旗 `DETECT_CLUSTER_ACTIVE_TITLES` を実装 ／ 確認: `test_detect_decompose.py` 緑 ／ 印: F ／ 前提: WF-1-05b — `37b2cf47`
- [x] WF-2-02b 〔`DETECT_CLAIM_STEP_FIX` 配線修正実装〕`src/assessment/detect_step.py:72` で旗 `DETECT_CLAIM_STEP_FIX=1` 時に `client_for_step(self.llm, Step.DETECT_CLAIM_WRITE)` を渡す実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-2-02a — `44d625cb`
- [x] WF-2-04 〔`pir_spotlight` 事象集約＋決定論的多様性選抜＋有界 L1 (16k) 実装〕新規 `src/spotlight/selection.py`（`PirMatch` 欠落列バッチ取得・事象集約・`<5` 件補完・必須 5 枠＋多様性 18 件）＋`generator.py`（`selected_matches` 統一）＋`pir_spotlight_staged_v7.j2:47` 旗連動 300 字解除＋旗 `SPOTLIGHT_EVENT_DIVERSE_L1` を実装（`prompt_candidates` 互換維持） ／ 確認: `test_spotlight*.py`・`test_size_ratchet.py` 緑 ／ 印: F ／ 前提: WF-1-05b — `92947127`
- [x] WF-2-06 〔大型 `event_news` 安全カバレッジ選抜実装〕新規 `src/eventnews/coverage_select.py`（`SelectionContext`・5 安全制約）＋`select_members(..., context=None)` 後方互換＋`build_prompt(..., preselected=True)` 二重呼出ズレ防止＋旗 `EVENTNEWS_COVERAGE_SELECT` を実装 ／ 確認: `test_eventnews*.py`・`test_size_ratchet.py` 緑 ／ 印: F ／ 前提: WF-1-05b — `e10c7679`
- [x] WF-2-11 〔単一記事長文優先段落抽出実装（`judgment_classify`・`severity_axes` 限定）〕旗 `SINGLE_ARTICLE_PRIORITY_BODY` を両モジュールへ実装（定型除去・見出し共起・中略マーカ切替） ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05b — `ff72d7df`
- [x] WF-G-00 〔`WF-G` 評価ハーネス構築（`G1`/`G2` 5-Slot 変換器＋`G3` gemma/Opus 選抜ハーネス）〕`data/eval/wf_g/` 用オフライン評価ハーネス（`CLAUDECODE_USAGE_TAG`・費用上限・resume つき）を整備 ／ 確認: dry-run 緑 ／ 印: — ／ 前提: WF-2-04, WF-2-06, WF-2-11 — `a509de7b`
- [x] WF-G-01 〔`WF-G` 事前登録 & `G0` 決定論的被覆計測 (GPU 0)〕`docs/replay_prereg/wf_g_non_sft_diagnostic.md` コミット後、`G0`（spotlight / event_news / 長文抽出の決定論的被覆）を計測 ／ 確認: 劣化案を事前棄却 ／ 印: — ／ 前提: WF-G-00 — `7f987a8a`・`5fd395c8`（Spotlight actor `58.6%→95.6%`・CVE `69.6%→92.6%`、`event_news` entity `51.0%→80.0%`、長文 8k CVE `514→532`、`trafilatura` 単一改行対応を事前修正）
- [x] WF-G-02 〔`G1` 5-Slot 配置 & `G2` 5-Slot 上 KB 配置評価 (`gemma4:26b`)〕各 5 件速度実測後、`severity_axes`/`judgment_classify` 各 60 件＋反例 40+ で 5-Slot と KB 3 腕を計測・盲検 ／ 確認: `s28` 小規模試験候補を絞り込み ／ 印: G O ／ 前提: WF-G-01 — 2026-12-30 実測・Opus 盲検済（Slot 4 1 行再指示で `target` `46.7%→88.3%`・中央値 `1.79s` [-27%] 達成、反例 40 件誤追従は `inline` **1/40 (2.5%)** vs `suffix` 7/40 (17.5%) → **`s28` 候補を `five_slot + Slot 4 再指示 + kb_placement="inline"` に確定**。`s27` vs 非 SFT `gemma4` 盲検は `severity_axes` 29-7 で SFT 優位）
- [ ] WF-G-03 〔`G3` Spotlight 4 腕（**Opus 選抜+L1 天井含む**）& `G4` `event_news` 選抜診断 (`gemma4:26b`)〕24 窓＋30 事象で設計の方向性と上限を実測（`pir_spotlight_select` 教師要否を決定） ／ 確認: `data/eval/wf_g/report.json` ／ 印: G O ／ 前提: WF-G-02
- [ ] WF-2-03 〔`WF-V01` 事前登録 & 210+ クラスタ 2×2 評価〕予備期間流用禁止で 4 腕評価（直接判定） ／ 確認: 対応のある差 CI `<= +2.0pt` ／ 印: G O ／ 前提: WF-2-02b
- [ ] WF-2-05 〔`WF-V02` 事前登録 & PIR 単位並べ替え検定 48 窓評価〕層別 48 窓で `WF-V02` 実施＋`WF-G3` 併用 3 値判定 ／ 確認: 並べ替え検定 `p < 0.05`・GPU `<= +10%` ／ 印: G O ／ 前提: WF-2-04, WF-G-03
- [ ] WF-2-07 〔`WF-V03` 事前登録 & 40 事象＋`discrepancy_check` 30 件評価〕**`EVENTNEWS_CONFLICT_ROWS=1` 明示**、主張単位事実照合＋`WF-G4` 併用 3 値判定 ／ 確認: 捏造増 0・1,800 字外検出向上 ／ 印: G O ／ 前提: WF-2-01, WF-2-06, WF-G-03
- [x] WF-2-08a 〔`digest_deep_dive` 12k `hit_cap` 原因解消（旗 `DIGEST_DEEP_DIVE_CAP_GUARD`）〕過去 2 件の `hit_cap` 実ログ原因を修正し、`RecapPointsOutput` の反復/過密抑制をロールアウト旗つきで実装・12 週再生確認（B-2） ／ 確認: 過去 12 週再生で `hit_cap=0`・単体テスト緑 ／ 印: F G ／ 前提: WF-1-05b — コード・旗・単体テスト実装済 (`ff973e24`)、2026-12-30 過去 12 週再生完了（`n21b_sft`: **12/12 `ok`・`hit_cap=0/12`**・`mean_uncited=5.0`、過去 `hit_cap` 週全解消。非 SFT `gemma4:26b` H2H は `mean_uncited=16.7`・Opus 盲検 6-0 で `n21b` 圧勝）
- [x] WF-2-08b 〔`OUTPUT_CAP_STRICT_RETRY` ステップ別 csv allowlist 実装〕`probe.hit_cap=True`（非 salvage 含む）時の再試行規約をステップ別 allowlist 旗で実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-2-08a — `6904f231`
- [x] WF-2-09a 〔`digest_deep_dive` 予算拡張実装〕旗 `DEEP_DIVE_BUDGET_V2`（プール 100・L1 予算 24k）実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-2-08b — `4d8a2caf`
- [x] WF-2-09b 〔`ACH_IMPLICATION_SENTENCE_CUT` 実装〕`passes.py:436` の文境界カット旗実装＋句点なしテスト固定 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05b — `ac509ae3`
- [x] WF-2-09c 〔`ADVERSARIAL_CHUNK_GUARD` 実装〕`salience(j)`＋`entities_by_sid`（optional 引数）で 20 件超バッチの安全チャンク化を実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05b — `d9bd6879`
- [ ] WF-2-10 〔`WF-V04` 事前登録 & 12 週被覆＋30 情勢＋`adversarial` 評価〕 ／ 確認: `hit_cap=0`・被覆向上・`adversarial` 一致 `>= 95%` ／ 印: G O ／ 前提: WF-2-09a, WF-2-09b, WF-2-09c
- [ ] WF-2-12 〔`WF-V05` 事前登録 & 各 80 件評価〕別事件混在層含む各 80 件で直接判定（`G0` 併用） ／ 確認: 純改善 `>= +6`・混在誤爆 0・ML ドリフト `<= ±10%` ／ 印: G O ／ 前提: WF-2-11, WF-G-01
- [ ] WF-2-13 〔束 WF-2 3 値確定・採用旗配備・棄却のみ削除〕採用旗を有効化、持越し旗は Wave 3 まで保持、棄却旗のみ 10 項目削除し `scripts/deploy_app.sh` 配備 ／ 確認: 配備後 7 日監視緑 ／ 印: F D ／ 前提: WF-2-03, WF-2-05, WF-2-07, WF-2-10, WF-2-12

### 束 WF-3 — Wave 3: 全 `prompt_id` 移行・`s28` 小規模試験→本学習→5 プローブ→9 ML→`n22`→原子切替→完全退役
- [x] WF-3-00c 〔`release_manifest` スキーマ・読取り/解決 API 先行実装（既定 v1）〕`config_store` key=`release_manifest`（常に `schema_version=1`、優先順位は manifest > `.env`/DB、`RELEASE_MANIFEST_FORCE_V1=1` のみ最上位例外）・ContextVar スナップショット固定・`config/models/releases/<id>/` 読分け API を実装（B-3・B-5・C-1） ／ 確認: 単体テスト緑 ／ 印: — ／ 前提: WF-1-05b — `24a73849`
- [x] WF-3-00a 〔維持・fallback プロンプト（非 DB 系）の `layout="verbatim"` 移管〕[02b §1.2](02b_scope_matrix_and_system_interfaces.md) の全非 DB 維持・fallback `prompt_id`（`event_news_refine_v7/v8`, `detect_ml_select`, `render_v9`, `claim_rewrite`, `claim_direction_rewrite` ほか）を `PromptEnvelope(layout="verbatim", verbatim_segments=...)` へバイト一致移管（B-6） ／ 確認: 全バイト一致テスト緑 ／ 印: — ／ 前提: WF-3-00c — 2026-12-30 実装済（全 20 非 DB verbatim `EnvelopeSpec` 登録＋`eventnews/generator.py`・`synthesis/grounded/passes.py` バイト一致移管）
- [x] WF-3-00b1 〔DB `app_config_versions.schema_version=1/2` 併存移行 & `config_store` 読み分け〕専用マイグレーションで `schema_version` 列追加、`get_config(key, schema_version=None)` の manifest 版解決を **`EnvelopeSpec` 登録プロンプトキーのみに厳格限定（`model_tiers`/`feeds`/`pir`/`release_manifest` 等は常に `1` 固定、v2 manifest 下での読取テスト固定、R-2）**、`triage_geo_rescue_rubric` キー分離、`config_history.py::_invalidate` 修正、保存時変数検査（`schema_version==2` かつ `five_slot` のみ適用・JSON `{...}` 許可）、単体 UI 形式跨ぎ `revert` 拒否を実装（B-3・R-2） ／ 確認: DB・API・v2 下非プロンプト読取・`test_write_policy.py` 緑 ／ 印: W ／ 前提: WF-3-00c — `2706ae48`
- [x] WF-3-00b2 〔DB 依存維持・fallback プロンプト（`triage_geo_rescue`/`ioc_llm_verify`/`deep_dive_select`/`pir_spotlight`/`detect_new`/`nominate`）の v2 読込対応＋UI・`weekly-prompt-governance`・`trained_policy_sha` 監視〕UI 編集画面（`SummarizerRubricEditor` 構造維持＋`PolicyDocumentV2`）・`prompt_governance.py`・M3 `prompt.policy_drift` 所見を実装（B-3・B-6） ／ 確認: フロント `tsc`/`vitest`＋単体テスト緑 ／ 印: W ／ 前提: WF-3-00a, WF-3-00b1 — 2026-12-30 実装済（全 15 DB `EnvelopeSpec`・`triage_geo_rescue` 自動 seed・`/policy-v2` API+`write_policy`+TS 型・M3 `policy_drift`・`prompt_governance.py` 連携）
- [x] WF-3-00b3 〔DB `schema_version=1/2` 移行コードの v1 manifest 先行配備（案 A、R-3）〕v1 manifest のまま `app_config_versions.schema_version` 列と v1/v2 読み分けコードを本番先行配備（後続 `WF-3-02c` の v2 DB 登録を安全に受入れ可能化） ／ 確認: `health-status` 緑・既存 v1 経路異常 0 ／ 印: D W ／ 前提: WF-3-00b2 — 2026-12-30 配備済 (`c9c602eb`, `health-status` 12/12 緑・`/api/v1/prompts/triage/policy-v2` 200 OK・v1 manifest 稼働維持)
- [ ] WF-3-01a 〔全 `prompt_id` `build_envelope()` 実装 & `generation_inputs` 再生バイト一致 golden test〕本番・`scripts/training/` 共用の `build_envelope(prompt_id, inputs, as_of, release_id)` と最終送信バイト一致 golden test を固定 ／ 確認: golden test 緑 ／ 印: — ／ 前提: WF-2-13, WF-3-00b3
- [ ] WF-3-01b 〔`s28` 3 ステップ小規模試験学習（`severity_axes`・`judgment_classify`・`pir_llm_judge`）〕`WF-G2` 候補で小規模 SFT し、窓 A〜C 非重複の事前 dev 部分集合で 5-Slot＋KB 効果・反例耐性を確定 ／ 確認: `data/eval/wf_s28_mini/report.json` ／ 印: G O ／ 前提: WF-3-01a, WF-G-02
- [ ] WF-3-01c 〔v1 編集凍結 & `s28` 本学習用教師データ生成（B1 / B2 rubric 圧縮・全 S タスク混合比率明記）〕v1 プロンプト編集を凍結（または直前同期）した上で `build_envelope()` から教師生成し `check_prompt_parity.py --steps --kb-manifest --check-layout` 0 違反確認（B-3） ／ 確認: 0 違反 ／ 印: — ／ 前提: WF-3-01b
- [ ] WF-3-02a 〔`s28` `(B1)`・`(B2 rubric 圧縮)` 学習 & dev 窓勝者選択〕B1/B2 を学習し dev 窓で勝者を決定 ／ 確認: 勝者確定・`importance` 分布ドリフト確認 ／ 印: G O ／ 前提: WF-3-01c
- [ ] WF-3-02c 〔S 側確定勝者ポリシーの DB `schema_version=2` 登録 & S 側 `trained_policy_shas` 算出〕B1/B2 勝者ポリシーを DB `schema_version=2` へ登録し、S 側 `trained_policy_shas` を確定（B-3・順序統一） ／ 確認: DB 登録・SHA 一致テスト緑 ／ 印: W ／ 前提: WF-3-02a
- [ ] WF-3-02b 〔`s28` `(C) 勝者 + KB` 学習〕確定勝者ポリシー（`WF-3-02c`）＋`WF-3-01b` 確定 KB 配置で `(C)` を学習 ／ 確認: artifact 検証緑 ／ 印: G ／ 前提: WF-3-02c
- [ ] WF-3-03 〔`WF-V06` 事前登録 & 未使用窓 A 評価（全 S 非劣性・プローブ AUC 評価含む）〕Holm 補正つき `WF-V06`（高頻度 `n>=400` / 低頻度過去 90 日再生 `n>=200`［`dedup_cluster_judge` 含む］/ S 枠 5 プローブ＋`geo_rescue_judge` は AUC のみ評価、B-7）で `s28` 最終採用モデル・KB 対象 step を確定 ／ 確認: prefill `-40%` 以上・全 S 非劣性・反例 `>= 90%`・幻覚純増 0 ／ 印: G O ／ 前提: WF-3-02b
- [ ] WF-3-04 〔`calibrate_probes.py` 復元 & S 枠 5 プローブ（6 設問）閾値再較正〕`scripts/archive/research/calibrate_probes.py` を復元整備し、窓 A〜C 非重複の較正標本で確定 `s28` 上の 5 プローブ（6 設問）を再較正して `config/models/releases/<id>/probe_thresholds.json` へ登録 ／ 確認: 較正レポート緑 ／ 印: G ／ 前提: WF-3-03
- [ ] WF-3-04b 〔S 由来特徴量表の複合 PK `(article_id, model)` 移行・`ON CONFLICT` 更新 & `feature_models_allowlist` 1 記事 1 行読取絞込〕専用マイグレーションで `article_kinds` / `article_severity_axes` / `article_importance_v2`（`model` 列追加含む）の PK を `(article_id, model)` へ移行し、書込側 `ON CONFLICT (article_id, model)` と読取側 `feature_models_allowlist` 優先順（`現行 S > 旧 S > ''` で 1 記事 1 行に限定、v2 は `[s28]` のみ）を実装（B-4・R-4） ／ 確認: **移行前後 v1 読取 100% 一致＋「旧行あり→`s27` 再処理→読取 1 行かつ新しい値」テスト**・PG/SQLite・`test_size_ratchet.py` 緑 ／ 印: W ／ 前提: WF-3-04
- [ ] WF-3-04c 〔特徴量複合 PK 移行コードの v1 manifest 先行配備（案 A、R-3）〕v1 manifest のまま `WF-3-04b` を本番先行配備し、旧コード `ON CONFLICT (article_id)` 破損と `s28` 混入を構造遮断 ／ 確認: `health-status` 緑・本番 v1 読取一致確認 ／ 印: D W ／ 前提: WF-3-04b
- [ ] WF-3-05 〔`s28` 特徴量併存再生成 (~75 GPU 時間) & 全 9 ML 再学習 → 窓 B `WF-V06b`〕本番 `s27` 特徴量を上書きせず `s28` 特徴量を再生成し、全 9 ML モデルを再学習して `config/models/releases/<id>/` へ配置、窓 B で S 枠 5 プローブ（閾値込み）＋全 9 ML（`geo_rescue_judge` 確率を使う `geo_rescue_model*.json` 2 本含む、AUC/F1 低下 `<= 0.01`）を検証（B-4・B-7・R-3） ／ 確認: 全 5 プローブ＋全 9 ML 合格 ／ 印: G O W ／ 前提: WF-3-04c
- [ ] WF-3-06 〔`s28` 実要約からの `n22` 教師生成・学習（全 N タスク混合＋`sft_gate_n20_schemas` 更新）〕`build_envelope()` から `n22`（カードなし / KB あり）を生成・学習 ／ 確認: `check_prompt_parity.py` 0 違反 ／ 印: G ／ 前提: WF-3-05
- [ ] WF-3-06b 〔N 側 DB 管理プロンプトの `schema_version=2` 登録 & N 側 `trained_policy_shas` 算出〕`n22` 学習対象となる DB 管理プロンプト（`pir_spotlight` / `ground_ach` / `ground_incremental` / `adversarial` 等）の v2 ポリシーを DB 登録し、N 側 `trained_policy_shas` を確定 ／ 確認: DB 登録・SHA 一致テスト緑 ／ 印: W ／ 前提: WF-3-06
- [ ] WF-3-07 〔`WF-V07` 事前登録 & 未使用窓 C 評価（未変更 N 標本数・許容幅つき非劣性含む）〕`event_news`/`synthesis`/`spotlight`＋`article_translate` (100 対)/`deep_dive_select` (4 週) 非劣性を評価（B-7） ／ 確認: `spotlight` prefill `-50%` 以上・全 N 非劣性・反例 `>= 90%` ／ 印: G O ／ 前提: WF-3-06b
- [ ] WF-3-08a1 〔`release_manifest` 切替・v1 一括ロールバック CLI/API 実装〕切替・v1 一括復旧 API（`write_policy.py` 同期）を実装 ／ 確認: 切替・ロールバック単体テスト緑 ／ 印: W ／ 前提: WF-3-07
- [ ] WF-3-08a2 〔（条件付き：`WF-P01` キャッシュ保持不可時のみ）`hourly-collect` ステップ連続バッチ順変更〕途中再開・速報遅延上限つきで `s28` 切替と同時適用可能にする ／ 確認: 単体テスト・ベンチ緑 ／ 印: F ／ 前提: WF-3-08a1, WF-P-01
- [ ] WF-3-08a3 〔Wave 3 最終切替コードの v1 manifest 配備 & v2→v1 復旧演習（案 A、B-5・R-3）〕切替 API（および必要時 `08a2`）を v1 manifest のまま配備し、24 時間観測＋v2→v1 復旧演習を確認 ／ 確認: v1 経路 24h 異常 0・復旧演習成功 ／ 印: D W ／ 前提: WF-3-08a1（および必要時 WF-3-08a2）
- [ ] WF-3-08b 〔S+N 結合・`release_manifest` のみ原子切替〕切替前ゲートで **`ENVELOPE_PROMPT_CONFIG_KEYS` 全キー（`detect_new`/`nominate`/`triage_geo_rescue_rubric` 等維持系含む）に有効な `schema_version=2` 行が存在する**ことを自動検証した上で、旧資源未削除のまま新 `release_manifest` へ原子切替（コード再配備なし、B-5） ／ 確認: 全キー v2 存在検証＋`health-status` 緑 ／ 印: F W ／ 前提: WF-3-08a3
- [ ] WF-3-09 〔`WF-V08` 切替後 7 日本番監視〕呼出/1k tok あたり prefill `-40〜70%`・誤発火 0・`prompt_budget_health` 異常 0 を確認 ／ 確認: `WF-V08` 全線合格 ／ 印: O ／ 前提: WF-3-08b
- [ ] WF-3-10a1 〔旧コンポーザ・14 本 `*_COMPOSER`・Wave 0b 旧旗/旧経路・`RELEASE_MANIFEST_FORCE_V1`・v1 復旧 API・旧 `.j2`（11 `legacy`＋10 `skeleton`＋13 生）10 項目削除〕7 日監視合格後にのみ AGENTS.md §7 手順で削除（[02b §1.2](02b_scope_matrix_and_system_interfaces.md) 全資産網羅・`gen_compose_env.py` 再生成・`write_policy.py` 同期・`test_prompts_referenced.py` 緑、B-5・B-6） ／ 確認: `git grep` 残骸 0 件・pre-push 緑 ／ 印: F D W ／ 前提: WF-3-09
- [ ] WF-3-10a2 〔旧正規表現逆パーサ削除 & `sft_gate_n20_schemas` 整理〕`parse_prompt_member_texts` / `prompt_candidates` 残骸削除 ／ 確認: `git grep` 0 件・pre-push 緑 ／ 印: — ／ 前提: WF-3-10a1
- [ ] WF-3-10b 〔不要旧モデルの `ollama rm`（戻し先 1 世代は旧イメージ＋DB v1 組として保持）〕AGENTS.md §2 手順 6 に従い不要旧モデルを削除し `docs/llm_stack_history.md` 更新 ／ 確認: `ollama list` 確認 ／ 印: — ／ 前提: WF-3-10a2

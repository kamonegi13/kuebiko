# 05. 検証計画（`WF-P`・`WF-G`・`WF-V00`〜`WF-V08`）& 作業一覧（Worklist）

> 運用規約: **厳格 1 行 = 1 コミットまたは承認つき 1 操作**（Low 反映で全複合行を分割済）。前提行が済んでいない行は始めない。
> 記号: `D` = 本番配備 (`scripts/deploy_app.sh`), `F` = 旗/設定変更, `G` = GPU 使用（使い捨て読取専用コンテナ＋`scripts/prod_pause.sh`）, `O` = Opus × Gemini 二重盲検＋10% 人手抜き取り確認。
> **時期制約**: `coherence_1227` 観測窓（〜2026-12-31）を守るため、本番配備（`WF-0a` 含む、Low 反映）と出力変更旗（`WF-0b`/`WF-2`）の有効化は **2027-01-01 以降** とする。`WF-0a` / `WF-1` のコード実装・単体テストは今すぐ着手可能。

---

## 1. ホールドアウト期間割当 & 統計・バイアス統制規約（M-1・M-2・M-3・M-12 反映）

1. **ホールドアウト期間の事前固定（使い回し禁止、M-2・M-12）**:
   - **Wave 2 較正専用**: `2026-10-01〜10-29`（`WF-V01` の `cos` 閾値較正のみ。**`WF-V01` 評価での予備期間流用を禁止**、M-2）。
   - **Wave 2 評価ホールドアウト**: `2026-10-30〜11-28`（`WF-V01`〜`WF-V05`）。
   - **Wave 3 未使用新規ホールドアウト 3 窓（M-12）**: `s28`/`n22` 学習カットオフ以降に、**dev 勝者選択窓**・**窓 A（`WF-V06`）**・**窓 B（`WF-V06b`）**・**窓 C（`WF-V07`）** を互いに非重複の日付窓として事前登録書へ固定する。
   - **非 SFT `WF-G`**: 学習期間と重なる過去記事も利用可（貴重ホールドアウトを消費しない）。
2. **盲検審査のバイアス統制**: X/Y 無作為入替、A/A 対照 10% 混入、長さ統制ルール明記、網羅性正解集合は全マッチ記事（DB 全量）から独立作成、不一致時再裁定＋10%（最低 5 件）人手抜き取り確認。

---

## 2. 事前登録・検証計画一覧

| ID | 対象 | 標本・腕構成 | 主指標・合格線（事前固定） | 守り・特記 |
|---|---|---|---|---|
| **WF-P01** | MLX キャッシュ保持方式 (M-1, H-11) | `s27det28c` 10 記事 × 3 step（連続 vs 交互） | 交互時の `prompt_eval_ms` 増加率を実測 → `WF-2-14` 要否決定 | `s27` 自身で実測 |
| **WF-P03** | logprob A/A 揺れ基準 (M-2) | `pir_focus_claim`・`geo_rescue` 各 50 件 | 反転率・logit 差 95% 上限固定 | `WF-V00` 基準 |
| **WF-G (G0〜G4)** | 非 SFT `gemma4:26b` 設計検証 (03 §0.2) | G0 決定論被覆 / G1 5-Slot 60×2 / G2 KB 3 腕+反例 40+ / G3 Spotlight 24 窓 (**Opus 選抜+L1 天井含む**) / G4 `event_news` 30 事象 | 同一モデル内差分で設計不良を足切り・Wave 2 の 3 値判定材料化（**本番合格代替禁止**） | G3/G4 前に各 5 件で速度実測・専用 GPU 枠確保 |
| **WF-V00** | Wave 0a / 0b 検証 (M-2, M-7, M-13) | 0a: 7 日再生＋S 100 call / 0b: `dialog` 4 step 各 30 問（`gemma4:26b` 本番直接） | 0a: プロンプト 100% 一致・揺れ `WF-P03` 以内・prefill 短縮。0b: JSON 破損 0・`pir_compile` 適合・`precise_search` nDCG 維持＆p95 遅延許容内 | Envelope 移行旗と機能修正旗を分離 (M-7) |
| **WF-V01** | `synthesis_detect` 絞込＋`DETECT_CLAIM_WRITE` (M-1, M-2, M-10) | 較正 `10-01〜10-29`（分離・流用禁止）→ 評価 **210 クラスタ以上**・2×2 の 4 腕 | 過去統合再現率 `>= 98%`、重複開設の **対応のある差の 95% CI 上限 `<= +2.0pt`**、盲検同等以上 | 印修正不合格時は W3 で再学習統合 (M-10) |
| **WF-V02** | `pir_spotlight` 事象集約＋決定論選抜＋有界 L1 (M-3) | 層別 48 窓（`<=15`:12, `16-30`:12, `>30`:24） | **PIR 単位の並べ替え検定 `p < 0.05`**（層別は許容幅つき参考指標）、全マッチ網羅率向上 | アンカー/識別子劣化なし・総 GPU `<= +10%` |
| **WF-V03** | 大型 `event_news` 選抜 & `discrepancy_check` 窓 (H-4, H-12) | 9 記事超 **40 事象**（主張単位事実照合）＋`discrepancy_check` 30 件（不足時は過去多媒体ペア決定論補完を事前登録） | `event_news` 独自事実向上＆捏造増 0、`discrepancy_check` 1,800 字外検出向上＆0〜1,800 字劣化 0 | `v8_gate` 劣化なし・実質 L0 混入 0 |
| **WF-V04** | `digest_deep_dive` `hit_cap` 0 化→予算拡張 & `synthesis_analysis`/`adversarial` (M-6, L-5) | 過去 12 週決定論被覆＋4 週盲検＋30 情勢＋20 件超 `adversarial` | `deep_dive` `hit_cap=0`・被覆向上・`point_grounding` 維持・`adversarial` チャンク一致 `>= 95%` | `OUTPUT_CAP_STRICT_RETRY` はステップ別 allowlist (M-6) |
| **WF-V05** | 単一記事長文優先段落抽出 (M-5) | `judgment`/`severity_axes` 各 80 件（うち別事件混在層 20 件） | 純改善 `>= +6 件` (`p<0.05`)・混在層誤爆 0 | ML ドリフト `<= ±10%` |
| **WF-V06** | **Wave 3 `s28` 単体＋全 S 非劣性** (H-6, H-9, M-12) | 窓 A（未使用新規期間）、変更 step 200 入力＋反例 40 件+ ＋ **未変更 S 全 step（`ioc_llm_verify`, `event_kind`, `triage_geo_rescue` 等）各 200 入力以上** | 対象合計 prefill `-40%` 以上（正規化）、C は Holm 補正後 `p<0.05`＋反例 `>= 90%`＋幻覚純増 0、**全未変更 S step 非劣性（点推定低下 `<= 1.5pt` かつ対応のある 95% CI 下限 `>= -3.0pt`）** | `build_envelope` 再生バイト一致 golden 通過 (H-3) |
| **WF-V06b** | **7 プローブ再較正 & 9 ML 再学習関門** (H-9, M-8, M-12) | 窓 B（未使用新規期間）、`s28` 特徴量再生成 (~75 GPU 時間) | 全 7 プローブ AUC/F1 低下 `<= 0.01`、全 9 ML モデル（[01 §5](01_step_inventory_and_baseline.md)）F1/AUC 低下 `<= 0.01`（数値許容線事前固定、M-8） | `n22` 進行の必須関門 |
| **WF-V07** | **Wave 3 `n22` 評価＋全 N 非劣性** (H-9, M-12) | 窓 C（`s28` 実要約入力）、`event_news` 60 対＋`synthesis` 40 対＋`spotlight` 24 窓＋反例 40 件+ ＋ **未変更 N（`article_translate`, `digest_deep_dive_select`）非劣性標本** | `spotlight` 3 段階 prefill `-50%` 以上、C 有意改善＋反例 `>= 90%`＋幻覚純増 0、**`article_translate`/`deep_dive_select` 非劣性（劣化 0）** | `parse_fail`/`hit_cap` 純増 `< 2` |
| **WF-V08** | 結合・正規化 prefill 実測・7 日監視 (M-9, H-10, H-11) | 切替後 7 日本番 `llm_usage`・`prompt_budget_log` | **呼出・1k 入力トークンあたり prefill `-40〜70%`**（`WF-P01` 保持可時、不可＋`WF-2-14` 未実施時は `-10〜20%`）、総 GPU `-2.6〜5.3%` 参考、誤発火 0 | `release_manifest` 即時ロールバック確認済 |

---

## 3. 作業一覧（Worklist: 厳格 1 行 = 1 コミットまたは 1 操作）

### 束 WF-P — 前提計測（2027-01-01 以降または空き枠・GPU <10 分）
- [ ] WF-P-01 〔MLX キャッシュ保持実測 (`WF-P01`, M-1, H-11)〕`s27det28c` 連続 vs 交互 3 step の `prompt_eval_ms` を計測し `data/eval/wf_p01/report.json` へ記録（`WF-2-14` 要否決定） ／ 印: G
- [ ] WF-P-03 〔logprob A/A 揺れ基準 (`WF-P03`, M-2)〕`pir_focus_claim`・`geo_rescue` 各 50 件でキャッシュ有無 A/A 揺れ上限を記録 ／ 印: G

### 束 WF-0a — Wave 0a: ゼロリスク即効修正（コード実装は今すぐ可、配備は 2027-01-01 以降）
- [ ] WF-0a-01 〔`pir_focus_claim_judge` ループ反転〕`src/digest/pir_daily_focus.py` ループ順反転（0 バイト変更） ／ 確認: 単体テスト緑 ／ 印: —
- [ ] WF-0a-02 〔`pir_llm_judge` ローテーション付 PIR グループ化 (M-3)〕`src/pir/llm_judge.py` で選出後 `pir_id` グループ化＋`(yday + hour) % len(groups)` ローテーション ／ 確認: 単体テスト緑 ／ 印: —
- [ ] WF-0a-03 〔3 step `max_tokens` 明示＋破損 JSON テスト〕`event_kind` (`64`), `dedup_judge` (`256`), `judgment_classifier` (`1024`) へ `max_tokens` 明示＋切断握りつぶし防止テスト ／ 確認: 単体テスト緑 ／ 印: —
- [ ] WF-0a-04 〔未使用クエリ＆退役 shim 掃除〕`severity_axes_job.py` 未使用 `fetch_published` 削除、`article_scope.py` 退役 shim 全参照確認＆削除 ／ 確認: `git grep` 0 件＋`gates/` 緑 ／ 印: —
- [ ] WF-0a-05 〔`WF-V00` (0a) 確認 & 束 WF-0a 配備（2027-01-01 以降）〕pre-push 緑確認後 `scripts/deploy_app.sh` 配備 ／ 確認: `health-status` 緑 ／ 印: D ／ 前提: WF-P-03, WF-0a-01..04

### 束 WF-1 — Wave 1: To-Be 横断共通基盤 5 モジュール（今すぐ着手可・100% 既定挙動不変・GPU 0）
- [ ] WF-1-01a 〔`text_budget.py` 切断基本処理＋`InputBudget`/`CallOutcome` (H-4, M-7)〕`cut_at_paragraph`, `excerpt_head_plus_windows`, `extract_priority_paragraphs`, `InputBudget`, `CallOutcome` を実装 ／ 確認: `tests/unit/test_text_budget.py` 緑 ／ 印: —
- [ ] WF-1-01b 〔`prompt_budget_log` DDL＋`call_id` 列＋M3 監視 (H-4, M-6, R-1)〕PG/SQLite DDL（`prompt_budget_log`＋`llm_usage`/`generation_inputs` の `call_id` 列）・`data_registry.yaml`（30 日自動 purge）・周期別 `Monitor(name="prompt_budget_health")`・クライアント層 `record_prompt_budget`（記録のみ・ContextVar スレッド伝播テスト含む）を実装 ／ 確認: `test_data_registry.py`・`test_findings.py` 緑 ／ 印: — ／ 前提: WF-1-01a
- [ ] WF-1-02 〔`citation_contract.py` `DataBlock`・`EvidenceText`・無害化・`END_DATA_MARKER` (H-2, H-12, M-11, M-14)〕`DataBlock`・`IndexedSource`・`EvidenceText`・制御トークン含む無害化・1-based 参照解決・攻撃文テスト・KB 限定 CVE 不通過テストを実装 ／ 確認: `tests/unit/test_citation_contract.py` 緑 ／ 印: — ／ 前提: WF-1-01a
- [ ] WF-1-03 〔`article_views.py` L0 (`<ref: N>`) / 有界 L1・L2 (`[N]`)＋生スライス禁止ゲート (H-7, M-4, R-2)〕`DataBlock` を返す `render_l0_list`・`render_l1_citation_pool`（薄い記事事前除外＋番号振り直し）・`render_l2_citation_pool` と AST ゲートを実装 ／ 確認: `tests/unit/test_article_views.py`・`gates/` 緑 ／ 印: — ／ 前提: WF-1-02
- [ ] WF-1-04 〔`src/prompts/envelope.py`（5-Slot + `verbatim` + `EnvelopeSpec`）& `attach_fact_card` 統合 (H-1, H-2, H-7)〕純関数 `assemble_prompt()`（`DataBlock` から `sources`/`evidence_texts` 自動導出、Slot 4 は `KB→設問` 固定、To-Be `prefix` 禁止）と `attach_fact_card` 共有・`check_prompt_parity.py --check-layout` を実装 ／ 確認: `tests/unit/test_prompt_envelope.py`・バイト一致テスト緑 ／ 印: — ／ 前提: WF-1-03
- [ ] WF-1-05 〔既存主要ステップ計測接続 & 束 WF-1 配備〕既存挙動 0 バイト不変のまま `prompt_budget_log` 計測のみ接続し `scripts/deploy_app.sh` で DDL と同時配備 ／ 確認: 本番 `prompt_budget_log` 記録開始・`health-status` 緑 ／ 印: D ／ 前提: WF-1-01b, WF-1-04

### 束 WF-0b — Wave 0b: 非 SFT (`dialog` 4 step) の To-Be 先行完全移行（旗分離、2027-01-01+）
- [ ] WF-0b-01 〔`assistant_chat` Envelope 移行＋valid JSON クリップ (M-7, Low)〕旗 `CHAT_ENVELOPE_V2`・`CHAT_TOOL_JSON_CLIP`（単一巨大要素の文境界縮約含む）を実装 ／ 確認: 100% valid JSON テスト緑 ／ 印: F ／ 前提: WF-1-04
- [ ] WF-0b-02 〔`pir_compile`・`selector_proposal` Envelope 移行 (M-7, M-13)〕旗 `DIALOG_ENVELOPE_V2`・`PIR_COMPILE_ALL_ACTORS`（Slot 1 規則 / Slot 2 全 200 アクター語彙）を実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-04
- [ ] WF-0b-03 〔`precise_search` Envelope 移行＋1-based 統一＋基準記事つき分割 rerank (M-5, M-7, M-13)〕旗 `SEARCH_ENVELOPE_V2`・`SEARCH_RERANK_CHUNKED` を実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-04
- [ ] WF-0b-04 〔`WF-V00` (0b) 事前登録 & `gemma4:26b` 本評価＋合格旗配備 (M-7)〕`docs/replay_prereg/wf_v00_dialog.md` コミット後、全 4 step を `gemma4:26b` で評価し合格旗を配備 ／ 確認: nDCG/遅延/JSON 破損 0 合格 ／ 印: F G D ／ 前提: WF-0b-01..03

### 束 WF-G — 非 SFT `gemma4:26b` 先行設計検証（足切り・2×2 診断専用、対象: 5-Slot/KB・`spotlight`・`event_news`）
- [ ] WF-G-01 〔`WF-G` 事前登録 & `G0` 決定論的被覆計測 (GPU 0)〕`docs/replay_prereg/wf_g_non_sft_diagnostic.md` コミット後、`G0`（spotlight / event_news / 長文抽出の決定論的被覆）を GPU 0 で計測 ／ 確認: 劣化案を事前棄却 ／ 印: — ／ 前提: WF-2-04, WF-2-06, WF-2-11
- [ ] WF-G-02 〔`G1` 5-Slot 配置 & `G2` 5-Slot 上 KB 配置評価 (`gemma4:26b`)〕各 5 件速度実測後、`severity_axes`/`judgment_classify` 各 60 件＋反例 40 件+ で 5-Slot と KB 3 腕を計測・盲検 ／ 確認: `s28` 小規模試験候補を絞り込み ／ 印: G O ／ 前提: WF-1-04
- [ ] WF-G-03 〔`G3` Spotlight 4 腕（**Opus 選抜+L1 天井含む**）& `G4` `event_news` 選抜診断 (`gemma4:26b`)〕24 窓＋30 事象で設計の方向性と上限を実測（`pir_spotlight_select` 教師要否を決定） ／ 確認: `data/eval/wf_g/report.json` ／ 印: G O ／ 前提: WF-G-01, WF-G-02

### 束 WF-2 — Wave 2: タスク固有ワークフロー適正化（3 値判定、2027-01-01+）
- [ ] WF-2-01 〔`discrepancy_check` 1,800 字維持＋最大 3 差異窓 (3,600 字)＋`sources` 照合 (H-4)〕旗 `DISCREPANCY_WINDOW_EXCERPT` 実装＋パリティ同期 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-02 〔`synthesis_detect` 較正絞込＋`DETECT_CLAIM_WRITE` 実装 (H-2)〕`10-01〜10-29` で `cos` 閾値較正（再現率 `>= 98%`）、旗 `DETECT_CLUSTER_ACTIVE_TITLES`・`DETECT_CLAIM_STEP_FIX`（大型クラスタ `<ref: N>` L0 併用）実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-03 〔`WF-V01` 事前登録 & 210+ クラスタ 2×2 評価 (M-1, M-2, M-10)〕予備期間流用禁止で 4 腕評価（2×2 `WF-G` 対象外・直接判定） ／ 確認: 対応のある差 CI `<= +2.0pt` ／ 印: G O ／ 前提: WF-2-02
- [ ] WF-2-04 〔`pir_spotlight` 事象集約＋決定論的多様性選抜＋有界 L1 (16k) 実装 (H-6, H-7)〕旗 `SPOTLIGHT_EVENT_DIVERSE_L1`・`AssembledPrompt.sources` 接地実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-05 〔`WF-V02` 事前登録 & PIR 単位並べ替え検定 48 窓評価 (M-3)〕層別 48 窓で `WF-V02` 実施＋`WF-G3` と併せ 3 値判定 ／ 確認: 並べ替え検定 `p < 0.05`・GPU `<= +10%` ／ 印: G O ／ 前提: WF-2-04, WF-G-03
- [ ] WF-2-06 〔大型 `event_news` 安全カバレッジ選抜実装 (M-4)〕旗 `EVENTNEWS_COVERAGE_SELECT`（類似度下限・まとめ除外・加点上限・前回優先）実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-07 〔`WF-V03` 事前登録 & 40 事象＋`discrepancy_check` 30 件評価〕主張単位事実照合＋`WF-G4` 併用 3 値判定（`discrepancy_check` は 2×2 対象外・直接判定） ／ 確認: 捏造増 0・1,800 字外検出向上 ／ 印: G O ／ 前提: WF-2-01, WF-2-06, WF-G-03
- [ ] WF-2-08 〔出力 `hit_cap` ステップ別 allowlist 実装 & `digest_deep_dive` `hit_cap` 0 化 (M-6, M-12)〕旗 `OUTPUT_CAP_STRICT_RETRY`（csv allowlist）と `digest_deep_dive` の上限到達解消を実装 ／ 確認: 過去 12 週再生 `hit_cap=0` ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-09a 〔`digest_deep_dive` 予算拡張実装〕旗 `DEEP_DIVE_BUDGET_V2`（プール 100・L1 予算 24k）実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-2-08
- [ ] WF-2-09b 〔`synthesis_analysis` / `adversarial` 実装 (L-4, L-5)〕旗 `ACH_IMPLICATION_SENTENCE_CUT`・`ADVERSARIAL_CHUNK_GUARD` 実装 ／ 確認: 句点なしフォールバック含む単体テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-10 〔`WF-V04` 事前登録 & 12 週被覆＋30 情勢＋`adversarial` 評価〕 ／ 確認: `hit_cap=0`・被覆向上・`adversarial` 一致 `>= 95%` ／ 印: G O ／ 前提: WF-2-09a, WF-2-09b
- [ ] WF-2-11 〔単一記事長文優先段落抽出実装 (M-5)〕旗 `SINGLE_ARTICLE_PRIORITY_BODY` 実装 ／ 確認: 定型除去・見出し共起テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-12 〔`WF-V05` 事前登録 & 各 80 件評価〕別事件混在層含む各 80 件で直接判定（`G0` 決定論被覆併用・2×2 対象外） ／ 確認: 純改善 `>= +6`・混在誤爆 0・ML ドリフト `<= ±10%` ／ 印: G O ／ 前提: WF-2-11, WF-G-01
- [ ] WF-2-13 〔束 WF-2 3 値確定・採用旗配備・棄却のみ削除 (H-8)〕採用旗を有効化、**持越し旗は Wave 3 まで保持**、設計不良と確定した棄却旗のみ削除し `scripts/deploy_app.sh` 配備 ／ 確認: 配備後 7 日監視緑 ／ 印: F D ／ 前提: WF-2-03, WF-2-05, WF-2-07, WF-2-10, WF-2-12

### 束 WF-3 — Wave 3: 全 35 ステップ移行・`s28` 小規模試験→本学習→7 プローブ→9 ML→`n22`→原子切替→完全退役
- [ ] WF-3-00 〔維持 16 ステップの `layout="verbatim"` 移行 (H-1)〕残り 16 ステップすべてを `PromptEnvelope(layout="verbatim", verbatim_segments=...)` 傘下へバイト一致移管（全 35 ステップ包含完了） ／ 確認: 全 16 ステップの既存バイト一致テスト緑 ／ 印: — ／ 前提: WF-1-05
- [ ] WF-3-00b 〔DB `config_store` v1/v2 併存移行・UI 編集・週次統治ジョブ更新 (H-5)〕`schema_version=1/2` 併存＋`release_manifest` 指定版読み分け（現行 DB 編集版保護）・単体 UI 形式跨ぎ `revert` 拒否（`release_manifest` 一括復旧のみ例外許可）・保存時変数混入検査・`trained_policy_sha` 警告・週次統治ジョブ対応を実装 ／ 確認: UI/API/統治単体テスト緑 ／ 印: W ／ 前提: WF-3-00
- [ ] WF-3-00c 〔`release_manifest` 読取り/解決 API の先行実装 (H-10)〕`build_envelope(..., release_id)` が参照する `release_manifest` スキーマ・解決関数を先行実装（実行中ジョブ開始版固定含む） ／ 確認: 単体テスト緑 ／ 印: — ／ 前提: WF-3-00b
- [ ] WF-3-01a 〔全ステップ `build_envelope()` 実装 & 本番再生バイト一致 golden test (H-3)〕本番・`scripts/training/` 共用の `build_envelope(step, inputs, as_of, release_id)` を実装し、`generation_inputs` 再生（タスク印・system・chat template 込み）バイト一致を固定 ／ 確認: golden test 緑 ／ 印: — ／ 前提: WF-2-13, WF-3-00c
- [ ] WF-3-01b 〔`s28` 3 ステップ小規模試験学習（`severity_axes`・`judgment_classify`・`pir_llm_judge`）〕`WF-G2` 候補で小規模 SFT し、SFT 後も 5-Slot 配置＋KB 効果・反例耐性が残るか確定 ／ 確認: `data/eval/wf_s28_mini/report.json` ／ 印: G O ／ 前提: WF-3-01a, WF-G-02
- [ ] WF-3-01c 〔`s28` 本学習用教師データ生成（B1 / B2 rubric 圧縮・全 S タスク混合比率明記）(H-9)〕`build_envelope()` から教師生成し `check_prompt_parity.py --steps --kb-manifest --check-layout` 0 違反を確認 ／ 確認: 0 違反 ／ 印: — ／ 前提: WF-3-01b
- [ ] WF-3-02a 〔`s28` `(B1)`・`(B2 rubric 圧縮)` 学習 & dev 窓勝者選択 (H-6)〕B1/B2 を学習し、ホールドアウトと分離した dev 窓で勝者を決定 ／ 確認: 勝者確定・`importance` 分布ドリフト確認 ／ 印: G O ／ 前提: WF-3-01c
- [ ] WF-3-02b 〔`s28` `(C) 勝者 + KB` 学習 (H-6)〕確定勝者ベース＋`WF-3-01b` 確定 KB 配置で `(C)` を学習 ／ 確認: artifact 検証緑 ／ 印: G ／ 前提: WF-3-02a
- [ ] WF-3-03 〔`WF-V06` 事前登録 & 未使用窓 A 評価（全未変更 S 非劣性含む）(H-9, M-12)〕Holm 補正つき `WF-V06` で `s28` 最終採用モデル・KB 対象 step を確定 ／ 確認: prefill `-40%` 以上・全 S 非劣性（各 200 件+）・反例 `>= 90%`・幻覚純増 0 ／ 印: G O ／ 前提: WF-3-02b
- [ ] WF-3-04 〔全 7 プローブ閾値再較正〕確定 `s28` 上で全 7 プローブ閾値を再較正し `probe_thresholds.json` 登録 ／ 確認: 較正レポート緑 ／ 印: G ／ 前提: WF-3-03
- [ ] WF-3-05 〔`s28` 特徴量再生成 (~75 GPU 時間・`model_version` 付与) & 全 9 ML 再学習 → 窓 B `WF-V06b` (H-10, M-8)〕全 9 ML モデルを再学習し窓 B で数値許容線（AUC/F1 低下 `<= 0.01`）を検証 ／ 確認: 全 7 プローブ＋全 9 ML 合格 ／ 印: G O ／ 前提: WF-3-04
- [ ] WF-3-06 〔`s28` 実要約からの `n22` 教師生成・学習（全 N タスク混合）〕`build_envelope()` から `n22`（カードなし / KB あり）を生成・学習 ／ 確認: `check_prompt_parity.py` 0 違反 ／ 印: G ／ 前提: WF-3-05
- [ ] WF-3-07 〔`WF-V07` 事前登録 & 未使用窓 C 評価（全未変更 N 非劣性含む）(H-9, M-12)〕`event_news`/`synthesis`/`spotlight`＋`article_translate`/`deep_dive_select` 非劣性を評価 ／ 確認: `spotlight` prefill `-50%` 以上・全 N 非劣性・反例 `>= 90%` ／ 印: G O ／ 前提: WF-3-06
- [ ] WF-3-08a 〔`release_manifest` 切替・一括ロールバック CLI/API 実装 & （条件付き：`WF-P01` キャッシュ保持不可時）ステップ連続バッチ順変更 (H-10, H-11)〕切替・v1 一括復旧手順を実装し、必要時は `hourly-collect` のステップ連続バッチ順（途中再開＋速報遅延上限つき）を `s28` 切替と同時適用可能にする ／ 確認: 切替・一括ロールバック単体テスト緑 ／ 印: — ／ 前提: WF-3-07, WF-P-01
- [ ] WF-3-08b 〔S+N 結合・`release_manifest` 本番一括切替配備 (H-10)〕旧資源未削除のまま新 `release_manifest` を配備 ／ 確認: `health-status` 緑 ／ 印: F D ／ 前提: WF-3-08a
- [ ] WF-3-09 〔`WF-V08` 切替後 7 日本番監視 (M-9)〕呼出/1k tok あたり prefill `-40〜70%`・誤発火 0・`prompt_budget_health` 異常 0 を確認 ／ 確認: `WF-V08` 全線合格 ／ 印: O ／ 前提: WF-3-08b
- [ ] WF-3-10a 〔旧プロンプト管理層・旧 `.j2`・逆パーサの 10 項目削除 (H-1, H-10, Low)〕7 日監視合格後にのみ旧 `summarizer_composer`/`block_composer`・10 本 `legacy .j2`・3 本 `_build_prompt_legacy`・生 `.j2` 7 本・14 本 `*_COMPOSER`・逆パーサを削除 ／ 確認: `git grep` 残骸 0 件・pre-push 緑 ／ 印: D ／ 前提: WF-3-09
- [ ] WF-3-10b 〔不要旧モデルの `ollama rm`（戻し先 1 世代は旧イメージ組として保持、H-10）〕AGENTS.md §2 手順 6 に従い戻し先より古いモデルを削除し `docs/llm_stack_history.md` 更新 ／ 確認: `ollama list` 確認 ／ 印: — ／ 前提: WF-3-10a

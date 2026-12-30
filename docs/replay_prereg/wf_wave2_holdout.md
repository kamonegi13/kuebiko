# 事前登録: Wave 2 ホールドアウト評価 (`WF-V01`〜`WF-V05`)

- **作成日**: 2026-12-30
- **対象設計**: [docs/design/workflow_prompt_optimization/05_verification_and_worklist.md](../design/workflow_prompt_optimization/05_verification_and_worklist.md)
- **目的**: Wave 2 の全 10 実装旗について、**較正期間 (`2026-10-01〜10-29`) と完全非重複のホールドアウト期間 (`2026-10-30〜11-28`)** で本番モデル (`s27det28c` / `n21b_sft`) を評価し、3 値判定（採用 / Wave 3 持越し / 棄却）を確定する。

---

## 1. 標本抽出・期間分離（確定値）

| 検証 ID | 対象旗 | 標本ファイル (`data/eval/`, gitignored) | 標本数・層別 | 期間 |
|---|---|---|---|---|
| **WF-V01** | `DETECT_CLUSTER_ACTIVE_TITLES`, `DETECT_CLAIM_STEP_FIX` | `wf_v01/cal_and_eval.json` | 較正: 118 統合バンドル / 評価: 260 バンドル（情勢 1,201 件） | 較正 `10-01〜10-29`（流用禁止）→ 評価 `10-30〜11-28` |
| **WF-V02** | `SPOTLIGHT_EVENT_DIVERSE_L1` | `wf_v02/holdout.json` | 層別 **48 窓** (`<=15`: 12, `16-30`: 12, `>30`: 24) | `10-30〜11-28` |
| **WF-V03** | `EVENTNEWS_COVERAGE_SELECT`, `DISCREPANCY_WINDOW_EXCERPT` | `wf_v03/holdout.json` | 大型 `event_news` (>9 記事) **39 事象** ＋ 差異検出 **35 事象** (`EVENTNEWS_CONFLICT_ROWS=1`) | `10-30〜11-28` |
| **WF-V04** | `DIGEST_DEEP_DIVE_CAP_GUARD`, `OUTPUT_CAP_STRICT_RETRY`, `DEEP_DIVE_BUDGET_V2`, `ACH_IMPLICATION_SENTENCE_CUT`, `ADVERSARIAL_CHUNK_GUARD` | `wf_2_08a/recap_12w.json` + `wf_v04/holdout.json` | 過去 12 週 (`hit_cap` 4 週含む) ＋ 35 情勢（含意最大 400 字）＋ `>20` 情勢チャンク | `10-12〜12-28` / `10-30〜11-28` |
| **WF-V05** | `SINGLE_ARTICLE_PRIORITY_BODY` | `wf_v05/holdout.json` | `judgment_classify` (>8k) **80 件**（別事件混在層 20 件）＋ `severity_axes` (>12k) **80 件**（混在層 20 件） | `10-30〜11-28` |

---

## 2. 合格基準・3 値判定ルール（事前固定）

1. **WF-V01**: 較正窓で統合再現率 `>= 98%` の `cos` 閾値を確定 → 評価 260 クラスタの 2×2（4 腕）で重複開設の対応のある差 95% CI 上限 `<= +2.0pt` かつ盲検同等以上。`DETECT_CLAIM_STEP_FIX` 不合格時は Wave 3 へ持越し。
2. **WF-V02**: PIR 単位並べ替え検定 `p < 0.05`、全マッチ網羅率向上、アンカー/識別子ゲート劣化なし、総 GPU `<= +10%`。
3. **WF-V03**: `event_news` 独自事実被覆向上＆捏造純増 0、`v8_gate` 劣化なし。`discrepancy_check` 1,800 字外検出向上＆0〜1,800 字劣化 0。
4. **WF-V04**: `DIGEST_DEEP_DIVE_CAP_GUARD=1` で過去 12 週 `hit_cap=0/12`・`point_grounding` 維持、`DEEP_DIVE_BUDGET_V2` で被覆向上、`ACH_IMPLICATION_SENTENCE_CUT` で文途中切断 0、`ADVERSARIAL_CHUNK_GUARD` でチャンク一致 `>= 95%`。
5. **WF-V05**: 純改善 `>= +6 件` (`p < 0.05`)・別事件混在層の誤爆 0・下流 ML 特徴量ドリフト `<= ±10%`。
6. **盲検バイアス統制**: X/Y 無作為入替、A/A 対照 10% 混入、長さ統制、Opus × Gemini 二重盲検＋不一致再裁定。

---

## 3. 安全規約

- 全 GPU 評価は使い捨てコンテナ＋`scripts/prod_pause.sh`（`:05〜:29` 窓）で実施し、`LLM_USAGE_LOCAL=0 GENERATION_INPUT_RECORD=0 PROMPT_BUDGET_LOG=0 SHADOW_EVENT_SINK=0` を明示。本番 DB 書込は一切行わない。
- Opus 呼出はホスト bridge (`http://127.0.0.1:8010`) のみ、`CLAUDECODE_USAGE_TAG`・費用上限・`--resume` 必須。

# 事前登録: `WF-G` 非 SFT `gemma4:26b` 設計診断（`G0`〜`G4`）

- **作成日**: 2026-12-30
- **対象設計**: [docs/design/workflow_prompt_optimization/03_detail_common_layer_and_wave0.md](../design/workflow_prompt_optimization/03_detail_common_layer_and_wave0.md) §0.2 / [05_verification_and_worklist.md](../design/workflow_prompt_optimization/05_verification_and_worklist.md)
- **ハーネス**: `scripts/eval_wf_g.py` (`a509de7b`)
- **目的**: 現行 `s27`/`n21b` の SFT 分布外劣化と設計自体の不良を分離し、設計不良案を足切りすると同時に Wave 2 の 3 値判定（採用 / Wave 3 持越し / 棄却）材料を得る。**本番合格代替・本番旗有効化の単独根拠には一切使わない。**

---

## 1. 標本とホールドアウト保護

- 非 SFT `gemma4:26b`（および G3 天井の Claude Opus）を用いる診断のため、Wave 2/3 の貴重ホールドアウト（`10-30〜11-28`、窓 A〜C）を消費せず、直近 30〜60 日の実データ（学習期間重複可）から抽出する。
- 全出力は `data/eval/wf_g/` に保存し、本番 DB への書き込みは一切行わない。

---

## 2. 各段の評価仕様と足切り基準（事前固定）

| 段 | 対象 | 標本 | 比較腕 | 足切り / 採用判断基準 |
|---|---|---|---|---|
| **G0** (GPU 0) | 決定論的被覆 | 実 Spotlight 窓 (20+ 窓)、9 記事超 `event_news` (20+ 事象)、8,000 字超長文記事 (50+ 件) | 現行 vs `WF-2-04` / `WF-2-06` / `WF-2-11` | 事象・アクター・CVE・独立媒体・本文 8k 外 CVE 被覆が現行より劣化しないこと（劣化案は即棄却） |
| **G1** | 5-Slot 配置 | `severity_axes`・`judgment_classify` 各 60 件 | 旧配置 vs `PromptEnvelope(layout="five_slot")` | 大幅悪化（JSON 失敗増加または盲検敗北）時は Slot 4 再指示を追加し `s28` 腕を修正 |
| **G2** | 5-Slot 上 KB 配置 | 上記 2 step × 60 件＋反例 40+ 件 | `none` / `inline` / `suffix` | 反例誤追従率・正例改善から `s28` 小規模試験 (`WF-3-01b`) 候補を絞り込み |
| **G3** | `pir_spotlight` 入力設計 | 24 窓 | 現行 / 決定論+L1 / gemma 選抜+L1 / **Opus 選抜+L1（天井）** | Opus 選抜が決定論+L1 に明確優位でなければ `pir_spotlight_select` 教師作成を中止 |
| **G4** | `event_news` 選抜 | 30 事象（>9 記事） | 現行選抜 vs 安全カバレッジ選抜 | 新事実被覆の方向と捏造増 0 を確認（Wave 2 3 値判定材料） |

---

## 3. 安全規約

- GPU 実行（G1〜G4）は使い捨てコンテナ＋`scripts/prod_pause.sh` で実施し、`LLM_USAGE_LOCAL=0 GENERATION_INPUT_RECORD=0 PROMPT_BUDGET_LOG=0 SHADOW_EVENT_SINK=0` を明示する。
- G3 の Opus 呼出はホスト bridge (`http://127.0.0.1:8010`) のみを使用し、`CLAUDECODE_USAGE_TAG=wf_g_non_sft_diagnostic`・`--max-cost-usd 3.0`・`--resume` を付与する。

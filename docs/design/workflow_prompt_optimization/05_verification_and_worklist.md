# 05. 検証計画（`WF-P`・`WF-V00`〜`WF-V08`）& 作業一覧（Worklist）

> 運用規約: `coherence_1227/05_worklist.md`・`local_kb_world_knowledge/06_worklist.md` と同じ規約。
> **厳守**: **1 行 = コミット 1 つ、または承認つき操作 1 回**（L-9）。前提行が済んでいない行は始めない。
> 記号: `D` = 本番配備 (`scripts/deploy_app.sh`), `F` = 旗/設定変更, `G` = GPU 使用（使い捨て読取専用コンテナ＋`scripts/prod_pause.sh`）, `O` = Opus × Gemini 自動二重盲検・独立監査＋人手抜き取り確認。
> **時期制約 (H-5)**: 2026-12-31 までは `coherence_1227` 観測窓のため、本番出力を変える項目（Wave 0b・Wave 2 以降）の有効化は **2027-01-01 以降** とする。事前計測 `WF-P`・Wave 0a（100% バイト不変）・Wave 1（既定挙動不変）は今すぐ着手可能。

---

## 1. 共通の統計・バイアス統制規約（H-12 反映）

1. **ホールドアウト期間の完全分離（使い回し禁止）**:
   - **Wave 2 用ホールドアウト**: `2026-10-30〜11-28`（不足時は `2026-10-01〜10-29`）。`s27`/`n21` 学習期間との非重複を各事前登録書に明記する。
   - **Wave 3 用ホールドアウト**: `s28`/`n22` 学習データのカットオフ以降の **完全未使用新規期間（2027-01 以降）** を確保し、Wave 2 の標本と 1 件も重複させない。
2. **LLM 盲検審査のバイアス対策**:
   - すべての盲検対で **提示順（X/Y）の無作為入替**、**A/A 対照（同一版同士の 10% 混入による位置/長さバイアス監視）** を必須とする。
   - B 側が長文・詳細になりやすい評価（`WF-V02`・`WF-V03`・`WF-V07`）では、長さ統制の観点（冗長加点を禁止し事実誤認・重要事象網羅・簡潔性で採点）を審査プロンプトに明記する。
   - 網羅性評価の正解集合は B 側入力ではなく **全マッチ記事（DB 全量）** から独立作成する。
   - Opus × Gemini 不一致時は高 effort 独立再裁定に加え、全判定の **10%（最低 5 件）の人手抜き取り確認** を実施する。
3. **多重比較と部分採否の事前固定**:
   - `WF-V06` / `WF-V07` の複数 step 同時評価は Holm-Bonferroni 補正を適用し、**(B) のみ合格（KB なし `STATIC_FIRST` のみ採用）** vs **(C) も合格（KB 付き採用）** の決定表を事前登録書へ固定する。

---

## 2. 事前登録・検証計画（`WF-P01`〜`P03`, `WF-V00`〜`WF-V08`）

| ID | 対象 | 標本・腕構成 | 主指標・合格線（事前固定） | 守り（必須） |
|---|---|---|---|---|
| **WF-P01** | Ollama MLX キャッシュ保持方式 (M-1) | 10 記事 × 3 step（連続 AAA BBB CCC vs 交互 ABC ABC） | 交互実行時の `prompt_eval_ms` 増加率を実測記録 | 本番無影響 |
| **WF-P02** | KB 後置独立ブロック予備実験 (`KB-V07p3`, H-10) | `severity_axes` 55 件・`pir_llm_judge` 55 件（後置 vs 記事枠内 `V07p2`） | 反例本文優先 `15/15`、Opus 盲検劣化なし、末尾過影響 0 → Wave 3 配置既定を確定 | `parse_fail=0` |
| **WF-P03** | logprob A/A 揺れ基準 (M-2) | `pir_focus_claim_judge`・`geo_rescue_judge` 各 50 件（キャッシュ有無 A/A） | 反転率と logit 差の 95% 上限を記録（`WF-V00` 基準化） | 本番無影響 |
| **WF-V00** | Wave 0a / 0b 検証 (M-2, M-13) | 0a: 7 日再生＋S 枠 100 call / 0b: 対話系 30 問（`precise_search` 含む） | 0a: プロンプト＆呼出集合 **100% 一致**、logprob 反転が `WF-P03` A/A 揺れ以内、prefill 有意短縮。0b: `assistant_chat` JSON 破損 0、`precise_search` nDCG 維持＆p95 遅延許容内 | 全単体テスト・`gates/` 通過 |
| **WF-V01** | `synthesis_detect` 絞り込み＋`DETECT_CLAIM_WRITE` (H-2, H-12, R-3) | 閾値較正 `10-01〜10-29`（分離）→ 評価ホールドアウト `10-30〜11-28` **100 クラスタ以上**、**2×2 の 4 腕**（`絞り込み 0/1` × `印修正 0/1`） | 過去統合再現率 **`>= 98%`**（較正済）、重複開設率の増加が **点推定 `<= +2.0pt` かつ 95% Wilson 上限 `<= 5%`**（R-3）、盲検で同等以上（prefill 微増は月数分以内を許容） | `check_grounding` / `MergeConflictGate` 劣化なし |
| **WF-V02** | `pir_spotlight` 事象集約＋決定論的選抜＋有界 L1 (H-6, H-7, H-12) | **層別 48 窓**（`<=15件`: 12、`16〜30件`: 12、`>30件`: 24）、PIR 単位クラスタ集計 | 符号検定 **`p < 0.05`**（全体で B 有意勝、かつ `<=30件` 層で悪化なし）、全マッチ母集団に対する重要事象網羅率向上 | アンカー・識別子・確実語ゲート劣化なし、総 GPU **`<= +10%`** |
| **WF-V03** | 大型 `event_news` 安全カバレッジ選抜 & `discrepancy_check` 窓抜粋 (H-4, M-4, H-12) | 9 記事超事象 **40 事象**（主張単位の事実照合）＋`discrepancy_check` 1800 字外差異 **30 件**（自然標本不足時は過去 `event_items` の実多媒体ペアで `extract_diff_candidates` が 1800 字以降に発火した全件＋決定論的補完を事前登録、H-12） | `event_news`: 独自事実網羅向上かつ **主張単位捏造率の非劣性（増加 0・95% 上限 <= 2%）**。`discrepancy_check`: 1800 字外差異の検出率向上＆既存 0〜1800 字の劣化 0 | `v8_gate`・`parse_fail` 劣化なし、実質 L0 混入 0 |
| **WF-V04** | `digest_deep_dive` 出力 `hit_cap` 解消＋予算拡張 & `synthesis_analysis`/`adversarial` (M-12, L-3, L-5) | 過去 **12 週分** 決定論的被覆計測＋4 週分盲検＋30 `situations`＋20 件超 `adversarial` バッチ | `deep_dive` `hit_token_cap` **0 件**、`high` 記事被覆率向上、`point_grounding` 通過率維持、`evidence_verify` 劣化なし、`adversarial` チャンク一致率 `>= 95%` | 総 GPU 増加は週 2 分以内 |
| **WF-V05** | 単一記事長文（>8k / >12k）優先段落抽出 (M-5, H-12) | `judgment_classify` / `severity_axes` 各 **80 件**（うち別事件混在層 20 件） | **純改善 `>= +6 件`**（`p < 0.05`）、別事件混在層での誤判定増加 **0 件** | ML 特徴量ドリフト **`<= ±10%`** |
| **WF-V06** | **Wave 3 S 枠 (`s28`) モデル単体評価**（`KB-V07` 統合、M-9, H-12, R-4） | Wave 3 未使用新規期間、各 step 200 入力＋反例 40 件以上（**(A) `s27` (B1) `s28 STATIC_FIRST` (B2) `s28 + rubric 圧縮` (C) 勝者 + `WF-P02` 確定 KB**） | (B1) で S 枠 `STATIC_FIRST` **対象合計 prefill `-40%` 以上**（R-5）＋品質同等以上。(B2) は `importance` 分布ドリフト合格線内。(C) は Holm 補正後 `p < 0.05`＋反例 `>= 90%`（Wilson 下限 `>= 76%`）＋幻覚純増 0 | `check_prompt_parity.py --steps --kb-manifest --check-layout` 0 違反（プローブ/ML 関門は後続 `WF-V06b` で検証、R-4） |
| **WF-V06b** | **Wave 3 S 枠 7 プローブ再較正 & 9 ML モデル再学習関門** (H-9, R-4) | `s28` 確定重み＋30 日分特徴量再生成（~75 GPU 時間） | 全 **7** プローブ較正 AUC/F1 維持＋全 **9** ML モデル（[01 §5](01_step_inventory_and_baseline.md)）ホールドアウト精度維持 | `s28`→`n22` 進行の必須関門 |
| **WF-V07** | **Wave 3 N 枠 (`n22`) 評価**（`KB-V08` 統合、H-9） | Wave 3 未使用新規期間（**`s28` 実要約入力**）、`event_news` 60 対＋`synthesis` 40 対＋`spotlight` 24 窓＋反例 40 件以上（3 腕比較） | `pir_spotlight` 3 段階 prefill **`-50%` 以上**、(C) が (A)(B) 双方を有意改善（Holm 補正後 `p < 0.05`）＋反例 `>= 90%`＋幻覚純増 0 | `parse_fail`・`hit_cap` 純増 `< 2`、`IndexedSource.shown_text` 接地全通過 |
| **WF-V08** | 全体結合・prefill/総 GPU 実測・7 日監視 (H-1, R-5, H-11) | 切替後 7 日間の本番 `llm_usage`・`prompt_budget_log`・`health_findings` | 対象 `STATIC_FIRST` ステップ**合計 prefill `-40〜70%`**・総 GPU **`-2.6〜5.3%`**（R-5 算術整合）、`alert`/`japan_watch` 誤発火 0、`prompt_budget_health` 異常 0 | 7 日完了まで旧モデル/旧レイアウト保持、一括ロールバック確認済 |

---

## 3. 作業一覧（Worklist: 1 行 = 1 コミットまたは 1 操作）

### 束 WF-P — 着手前の安価な前提計測（GPU 計 <15 分・本番無影響）

- [ ] WF-P-01 〔Ollama MLX キャッシュ保持実測 (`WF-P01`, M-1)〕`s27det28c` で連続 vs 交互 3 step の `prompt_eval_ms` を実測し結果を `data/eval/wf_p01/report.json` へ記録 ／ 確認: Wave 3 バッチ順要否が確定 ／ 印: G
- [ ] WF-P-02 〔KB 後置独立ブロック予備実験 (`WF-P02` / `KB-V07p3`, H-10)〕`severity_axes` 55 件・`pir_llm_judge` 55 件で後置独立ブロックを実測・Opus 盲検し、記事枠内 (`V07p2`) との比較から Wave 3 の KB 配置既定を確定 ／ 確認: `data/eval/wf_p02/report.json` ／ 印: G O
- [ ] WF-P-03 〔logprob A/A 揺れ基準実測 (`WF-P03`, M-2)〕`pir_focus_claim_judge`・`geo_rescue_judge` 各 50 件でキャッシュ有無 A/A 揺れ上限を記録 ／ 確認: `data/eval/wf_p03/report.json` ／ 印: G

### 束 WF-0a — Wave 0a: 100% バイト不変の即効修正（今すぐ着手可・GPU 0）

- [ ] WF-0a-01 〔`pir_focus_claim_judge` ループ順反転 (W0a-01)〕`src/digest/pir_daily_focus.py` のループを `matches` 外側×`sentences` 内側へ反転（0 バイト変更） ／ 確認: 出力 100% 一致テスト緑 ／ 印: —
- [ ] WF-0a-02 〔`pir_llm_judge` ローテーション付 PIR グループ化 (W0a-02, M-3)〕`src/pir/llm_judge.py` で公平選出後のバッチを `pir_id` グループ化＋実行毎ローテーション開始位置を実装 ／ 確認: 呼出集合一致・途中中断公平性テスト緑 ／ 印: —
- [ ] WF-0a-03 〔3 step `max_tokens` 明示＋破損 JSON テスト (W0a-03, L-6)〕`event_kind.py` (`64`)・`dedup_judge.py` (`256`)・`judgment_classifier.py` (`1024`) に `max_tokens` を設定し、切断 JSON 握りつぶし防止テストを追加 ／ 確認: 単体テスト緑 ／ 印: —
- [ ] WF-0a-04 〔未使用クエリ＆退役 shim 掃除 (W0a-04, L-7)〕`severity_axes_job.py` の未使用 `fetch_published` 削除、`article_scope.py` 退役 shim の全参照確認＆削除 ／ 確認: `git grep` 0 件＋`tests/unit/gates/` 緑 ／ 印: —
- [ ] WF-0a-05 〔`WF-V00` (0a) 確認 & 束 WF-0a 配備〕pre-push 全テスト緑確認後 `scripts/deploy_app.sh` で配備、prefill 短縮と A/A 揺れ範囲内を確認 ／ 確認: `health-status` 緑 ／ 印: D ／ 前提: WF-P-03, WF-0a-01..04

### 束 WF-0b — Wave 0b: 非 SFT (`dialog`) 出力変更修正（旗つき・2027-01-01 以降有効化）

- [ ] WF-0b-01 〔`assistant_chat` To-Be `PromptEnvelope` 移行＋valid JSON クリップ (W0b-01)〕旗 `CHAT_TOOL_JSON_CLIP`（既定 `0`）で `assistant_chat` を `assemble_prompt()` へ移行＋`_clip_tool_result_json` 実装 ／ 確認: 100% valid JSON・`Envelope` テスト緑 ／ 印: F ／ 前提: WF-1-04
- [ ] WF-0b-02 〔`pir_compile`・`selector_proposal` To-Be `PromptEnvelope` 移行 (W0b-02)〕旗 `DIALOG_STATIC_FIRST`（既定 `0`）で 2 step を `assemble_prompt()` へ移行＋`known_actors` 200 件一致を実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-04
- [ ] WF-0b-03 〔`precise_search` To-Be `PromptEnvelope` 移行＋基準記事つき分割 rerank (W0b-03, M-13)〕旗 `SEARCH_RERANK_CHUNKED`（既定 `0`）で `assemble_prompt()` へ移行し `WF-V00` (0b) で順位品質・p95 遅延を計測 ／ 確認: nDCG 維持・遅延許容内 ／ 印: F G ／ 前提: WF-1-04
- [ ] WF-0b-04 〔束 WF-0b 合格旗有効化 & 配備（2027-01-01 以降）〕合格旗を有効化し `docs/changelog_flags.md` 更新後 `scripts/deploy_app.sh` 配備 ／ 確認: `health-status` 緑 ／ 印: F D ／ 前提: WF-0b-01..03

### 束 WF-1 — Wave 1: 横断共通基盤層（今すぐ着手可・既定挙動不変・GPU 0）

- [ ] WF-1-01 〔`text_budget.py` 切断基本処理＋`prompt_budget_log` 表＋`hit_cap` 計測記録 (M-6, M-7, R-1)〕`cut_at_paragraph`・`excerpt_head_plus_windows`・`extract_priority_paragraphs`（定型除去＋見出し共起）、別表 `prompt_budget_log` DDL（`pg_schema.py`/`schema_sql.py`/`data_registry.yaml`）、`Monitor(name="prompt_budget_health")`（記録 0 件検知含む）、`hit_output_cap`/`salvage_used` **計測記録のみ（挙動不変、R-1）**を実装 ／ 確認: 単体テスト・`test_data_registry.py`・`test_findings.py` 緑 ／ 印: —
- [ ] WF-1-02 〔`article_views.py` L0 (`<ref: N>`) / L1・L2 (`[N]`) 整形＋直接スライス禁止ゲート (H-7, M-7, R-2)〕`src/tools/article_views.py`（L0 割当 ID と L1/L2 引用 `[N]` の厳格分離・有界 L1 必須引数）と新規無言スライス禁止 AST ゲートを追加 ／ 確認: `tests/unit/test_article_views.py`・`gates/` 緑 ／ 印: — ／ 前提: WF-1-01
- [ ] WF-1-03 〔`citation_contract.py` 無害化後 `shown_text` 正・終端記号・内容判定 (H-8, M-8, R-2, M-14)〕`IndexedSource`・無害化（行頭 `[N]`/`##`/`---`/`<!-- END_CANDIDATES -->`/`[task:`）・`view_level in (L1,L2)` かつ 20 字以上判定・最小 16 字一意一致解決・攻撃文テスト・KB 限定 CVE 不通過テストを実装 ／ 確認: `tests/unit/test_citation_contract.py` 緑 ／ 印: — ／ 前提: WF-1-02
- [ ] WF-1-04 〔`src/prompts/envelope.py`（5-Slot `PromptEnvelope` + `AssembledPrompt`）& 本番・教師同一 KB 配置ヘルパ＋パリティ関門 (To-Be 中核, H-10)〕`src/prompts/envelope.py`（Slot 0〜4 組立・`END_DATA_MARKER`・`sources` fail-closed 検査・`budget`/`prompt_sha` 確定）と `src/kb/fact_card.py::attach_fact_card`（本番既定は Wave 3 まで現行維持、`sft_parity.py` と共有）を実装し、`check_prompt_parity.py --check-layout` と現行モデル保護テストを追加 ／ 確認: `tests/unit/test_prompt_envelope.py`・バイト一致・パリティテスト緑 ／ 印: — ／ 前提: WF-1-03, WF-P-02
- [ ] WF-1-05 〔既存主要 10 step への `prompt_budget_log` 読取り計測接続 & 束 WF-1 配備 (M-6)〕既存挙動 0 バイト不変のまま計測記録のみ接続し、`scripts/deploy_app.sh` で `prompt_budget_log` DDL とともに配備 ／ 確認: 本番 `prompt_budget_log` に記録開始・`health-status` 緑 ／ 印: D ／ 前提: WF-1-01..04

### 束 WF-2 — Wave 2: タスク固有ワークフロー適正化（全項目旗つき・2027-01-01 以降有効化）

- [ ] WF-2-01 〔`discrepancy_check` 1800 字維持＋差異窓＋`shown_excerpt` 照合 (W2-01, H-4)〕旗 `DISCREPANCY_WINDOW_EXCERPT`（既定 `0`）を実装し、`IS13_STEP_SPECS`・パリティ同期 ／ 確認: char 2,500 差異可視・0〜1800 保持・`shown_excerpt` 照合テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-02 〔`synthesis_detect` 較正済クラスタ別 `active_titles`＋`DETECT_CLAIM_WRITE` 実装 (W2-02, H-2)〕過去統合実績で再現率 `>= 98%` の `cos` 閾値を較正し、旗 `DETECT_CLUSTER_ACTIVE_TITLES`・`DETECT_CLAIM_STEP_FIX`（大型クラスタ L0 併用／分割含む）を実装 ／ 確認: 単体テスト緑・既定 `0` 不変 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-03 〔`WF-V01` 事前登録 & 2×2 4 腕評価〕`docs/replay_prereg/wf_v01_detect_narrow.md` コミット後、ホールドアウト 100 クラスタで 4 腕評価＋二重盲検 ／ 確認: 再現率 `>= 98%`・重複非劣性 `<= +2pt` ／ 印: G O ／ 前提: WF-2-02
- [ ] WF-2-04 〔`pir_spotlight` 事象集約＋決定論的多様性選抜＋有界 L1 実装 (W2-03, H-6, H-7, H-8)〕旗 `SPOTLIGHT_EVENT_DIVERSE_L1`（既定 `0`）で `event_items` 集約・多様性選抜（最大 18 件・必須 5 枠）・有界 L1（総予算 16k・1 件 1.2k）・`IndexedSource.shown_text` 接地を実装 ／ 確認: 単体テスト緑・既定 `0` 不変 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-05 〔`WF-V02` 事前登録 & 層別 48 窓評価〕`docs/replay_prereg/wf_v02_spotlight_l1.md` コミット後、`<=15` / `16-30` / `>30` 層別 48 窓で二重盲検＋全マッチ正解網羅率評価 ／ 確認: 符号検定 `p < 0.05`・総 GPU `<= +10%` ／ 印: G O ／ 前提: WF-2-04
- [ ] WF-2-06 〔大型 `event_news` 安全カバレッジ選抜実装 (W2-04, M-4)〕旗 `EVENTNEWS_COVERAGE_SELECT`（既定 `0`、類似度下限・まとめ除外・加点上限・前回優先・L0 禁止）を実装 ／ 確認: 単体テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-07 〔`WF-V03` 事前登録 & 40 事象＋`discrepancy_check` 30 件評価〕`docs/replay_prereg/wf_v03_eventnews_coverage.md` コミット後、主張単位事実照合＋二重盲検 ／ 確認: 捏造非劣性・1800 字外差異検出向上 ／ 印: G O ／ 前提: WF-2-01, WF-2-06
- [ ] WF-2-08 〔出力 `hit_cap` 厳格規約実装 & `digest_deep_dive` `hit_cap` 0 件化 (M-12, R-1, L-9)〕旗 `OUTPUT_CAP_STRICT_RETRY`（既定 `0`）と `digest_deep_dive` の出力上限到達解消を実装 ／ 確認: 単体テスト・過去 12 週再生で `hit_cap=0` ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-09 〔`digest_deep_dive` 予算拡張 & `synthesis_analysis`/`adversarial` 実装 (W2-05, W2-06, L-4, L-5, L-9)〕旗 `DEEP_DIVE_BUDGET_V2`・`ACH_IMPLICATION_SENTENCE_CUT`・`ADVERSARIAL_CHUNK_GUARD`（既定 `0`）を実装 ／ 確認: 単体テスト緑（句点なしフォールバック含む） ／ 印: F ／ 前提: WF-2-08
- [ ] WF-2-10 〔`WF-V04` 事前登録 & 12 週被覆＋30 情勢評価〕`docs/replay_prereg/wf_v04_deep_dive_ach.md` コミット後、決定論的被覆＋盲検＋`adversarial` チャンク一致評価 ／ 確認: `hit_cap` 0 件・被覆向上・`adversarial` 一致 `>= 95%` ／ 印: G O ／ 前提: WF-2-09
- [ ] WF-2-11 〔単一記事長文優先段落抽出実装 (W2-06, M-5, L-9)〕旗 `SINGLE_ARTICLE_PRIORITY_BODY`（既定 `0`）を実装 ／ 確認: 定型除去・見出し共起フィルタ単体テスト緑 ／ 印: F ／ 前提: WF-1-05
- [ ] WF-2-12 〔`WF-V05` 事前登録 & 各 80 件評価 (L-9)〕`docs/replay_prereg/wf_v05_priority_body.md` コミット後、別事件混在層含む各 80 件で二重盲検 ／ 確認: 純改善 `>= +6 件` (`p<0.05`)・混在層誤爆 0・ML ドリフト `<= ±10%` ／ 印: G O ／ 前提: WF-2-11
- [ ] WF-2-13 〔束 WF-2 合格旗有効化・不合格 10 項目削除 & 配備（2027-01-01 以降）〕合格旗のみ有効化・不合格旗を削除、`docs/changelog_flags.md` 更新後 `scripts/deploy_app.sh` 配備 ／ 確認: 配備後 7 日監視緑 ／ 印: F D ／ 前提: WF-2-03, WF-2-05, WF-2-07, WF-2-10, WF-2-12

### 束 WF-3 — Wave 3: 次期 SFT（`s28` → 7 閾値再較正 → 9 ML 再学習 → `n22`）厳格直列展開（H-9・H-11・R-4・L-9）

- [ ] WF-3-01 〔S 枠 `s28` `PromptEnvelope` 教師パイプライン構築（04 §2.1 SSoT 表準拠）〕Wave 2 確定入力（`detect_claim_write` 含む）＋`WF-P01` キャッシュ方式＋`WF-P02` KB 配置を反映し、**本番と同一の `assemble_prompt()` から直接** `s28` 教師（`editorial_stance` 47c 削除含む）と `importance` 圧縮独立腕（M-9）＋`sft_manifest.json` を生成 ／ 確認: `check_prompt_parity.py --steps --kb-manifest --check-layout` 0 違反 ／ 印: — ／ 前提: WF-2-13, WF-P-01
- [ ] WF-3-02 〔`s28` 学習（3 系統: B1 / B2 / C）(L-9)〕`(B1 STATIC_FIRST)`・`(B2 rubric 圧縮)`・`(C KB あり)` を学習 ／ 確認: 学習完了・artifact 検証緑 ／ 印: G ／ 前提: WF-3-01
- [ ] WF-3-03 〔`WF-V06` 事前登録 & `s28` 単体評価（Wave 3 未使用新規ホールドアウト、R-4, L-9）〕Holm 補正つき `WF-V06` 評価で勝者モデル・KB 採用 step を確定 ／ 確認: S 枠対象合計 prefill `-40%` 以上・品質改善・反例 `>= 90%`・幻覚純増 0 ／ 印: G O ／ 前提: WF-3-02
- [ ] WF-3-04 〔全 7 Logprob プローブ閾値再較正 (H-9)〕確定 `s28` 重み上で全 **7** プローブ（`org_identity`, `thin_body`, `claim_support`, `subject_harm`, `assign_evidence`, `pir_focus_claim`, `geo_rescue`）の閾値を再較正し `probe_thresholds.json` へ登録 ／ 確認: 較正レポート＋単体テスト緑 ／ 印: G ／ 前提: WF-3-03
- [ ] WF-3-05 〔`s28` 特徴量再生成（~75 GPU 時間）& 全 9 ML モデル再学習 → 関門 `WF-V06b` (H-9, R-4, L-8)〕`s28` で特徴量を再生成し、全 9 ML モデルを再学習・`WF-V06b` 合格確認 ／ 確認: 全 7 プローブ＋全 9 ML モデル合格 ／ 印: G O ／ 前提: WF-3-04
- [ ] WF-3-06 〔`s28` 実要約からの N 枠 `n22` 教師生成・学習 (H-9, H-10, L-9)〕`s28` 実要約を入力に `n22`（`spotlight` 3 段階間キャッシュ解放・`event_news`・`discrepancy_check`・`synthesis_narrative`・`digest_deep_dive`・`WF-P02` 確定配置 KB）の教師作成・学習を実施 ／ 確認: `check_prompt_parity.py` 0 違反・学習完了 ／ 印: G ／ 前提: WF-3-05
- [ ] WF-3-07 〔`WF-V07` 事前登録 & `n22` 3 腕評価 (L-9)〕Wave 3 未使用新規ホールドアウトで `WF-V07` 3 腕評価を実施 ／ 確認: `spotlight` prefill `-50%` 以上・品質有意改善・反例 `>= 90%`・幻覚純増 0 ／ 印: G O ／ 前提: WF-3-06
- [ ] WF-3-08 〔S+N 結合・一括リリース版の本番切替配備 (H-11)〕`s28`/`n22`・新テンプレート・新 9 ML モデル・新 `probe_thresholds.json`・合格 `KB_PROMPT_FACT_CARD_STEPS` を 1 つの版として切替配備（旧資源は未削除のままロールバック可能維持） ／ 確認: `health-status` 緑・一括ロールバック手順確認済 ／ 印: F D ／ 前提: WF-3-07
- [ ] WF-3-09 〔`WF-V08` 切替後 7 日本番監視 (H-1, R-5, H-11)〕7 日間の `llm_usage`・`prompt_budget_log`・`health_findings` を集計し、対象合計 prefill `-40〜70%`・総 GPU `-2.6〜5.3%`・誤発火 0 を確認 ／ 確認: `WF-V08` 全線合格 ／ 印: O ／ 前提: WF-3-08
- [ ] WF-3-10 〔旧プロンプト管理層・14 本 `legacy .j2`・逆パーサ・旧モデルの 10 項目完全退役 (To-Be 完了, H-11)〕7 日監視合格後にのみ旧 3 種コンポーザ（`summarizer_composer.py`/`block_composer.py`）・14 本 `legacy .j2`・14 本 `*_COMPOSER` 旗・正規表現逆パーサ・不要旧モデル（戻し先 1 世代は残す）を AGENTS.md §2・§7 の 10 項目手順で完全削除 ／ 確認: `git grep` 残骸 0 件・pre-push 緑 ／ 印: D ／ 前提: WF-3-09

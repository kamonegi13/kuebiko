# 02b. 全 35 ステップ To-Be マトリクス・全体フロー 8 連接要領・詳細インターフェース仕様

> 本書は [02_requirements_and_architecture.md](02_requirements_and_architecture.md)（Rev 8: 実コード突合＋Opus 最終ゲート B-1〜B-7・R-1〜R-4・Minor 全件反映済）の具体的設計図である。
> **複数プロンプト所有ステップの `prompt_id` 展開（C-2・B-6）**: `EnvelopeSpec` は `step` ではなく `prompt_id` を主キーとする。複数プロンプトを持つステップは以下の全 `prompt_id` を個別に登録する（全 36 `.j2`＋3 `python_block`＋Wave 0b 旧資産の処遇は §1.2 網羅表を参照）：
> - `ledger_ach_aux`: `ground_ach`, `adversarial`, `claim_rewrite`, `claim_direction_rewrite`（計 4）
> - `synthesis_narrative`: `render_patterns`, `overall_assessment`, `render_v9`（fallback・`verbatim`）, `status_synthesis`（legacy・`10a1` 退役）
> - `event_news`: `event_news_refine_v9_slim`（現行主経路・`five_slot`）, `event_news_refine_v8`（fallback・`verbatim`）, `event_news_refine_v7`（shadow/fallback・`verbatim`）
> - `article_translate`: `article_translate_body`, `article_translate_title`（計 2）
> - `assistant_chat`: `assistant_chat_plan`, `assistant_chat_answer`（計 2）
> - `precise_search`: `precise_search_plan`, `precise_search_rerank`（計 2）
> - `pir_spotlight`: `pir_spotlight_staged`（3 stage・`five_slot`）, `pir_spotlight`（single fallback・`verbatim`）
> - `digest_deep_dive`: `weekly_recap_v3`（現行主経路・`five_slot`）, `weekly_recap`（legacy v2・`10a1` 退役）
> - `synthesis_detect`: `detect_new`（fallback・`verbatim`）, `detect_ml_select`（fallback・`verbatim`）※`WF-V01` で `DETECT_CLAIM_STEP_FIX` が不合格時も `verbatim` 存続（B-6）

---

## 1. 全 35 稼働ステップ × To-Be 5-Slot / 4 パターン 適用範囲マトリクス

凡例（パターン）: `P1`=Single-Shot / `P2`=Multi-Probe over Shared Data / `P3`=Bounded Selection → Substantive Generation / `P4`=Pre-Decomposed Clustering
凡例（移行期）: `W0a`=即効最適化 / `W0b`=非 SFT 先行 `PromptEnvelope` 移行 / `W1`=計測接続 / `W2`=固有フロー適正化 / `W3-5slot`=次期 SFT で 5-Slot 移行 / **`W3-verb`=`WF-3-00` で `layout="verbatim"` バイト一致移管（全 35 ステップ完全包含、H-1）**

| # | Step (`STEP_REGISTRY`) | ジョブ周期 | パターン | Slot 1 (静的 Policy) | Slot 2 (共有 `DataBlock`) | Slot 3 (可変 `DataBlock`) | Slot 4 (`KB → 設問/段階`) | 接地契約 | 移行期 & 方針 |
|---:|---|---|---|---|---|---|---|---|---|
| 1 | `triage` | 毎時 | P1 | DB `triage_rubric` / flat 基準 (1.7k) | — | 記事 1,500 字 | — | × | W1 計測 → **W3-5slot** |
| 2 | `triage_geo_rescue` | 毎時 | P1 | DB `triage_geo_rescue_rubric` (v2 分離) + PIR 基準 | — | 記事 1,500 字 | — | × | **W3-verb**（非学習・DB キー分離でバイト一致） |
| 3 | `geo_rescue_judge` | 毎時 | **P2** | 短い役割指示 | **同一記事 1,500 字** | — | 設問 QW/QC/QD | × | **W3-verb**（既に Slot 2→4 最適） |
| 4 | `thin_body_judge` | 毎時 | P1 | 役割指示 | — | `<600` 字本文 | 1 行質問 | × | **W3-verb** |
| 5 | `article_summary` | 毎時 | P1 | DB `summarizer_rubric` (14.8k→圧縮別腕) | — | 本文 `<=40k` + Grok link | —（KB 保留 H13） | × | W1 計測 → **W3-5slot** |
| 6 | `article_translate` *(本文+見出し)* | 毎時 | P4 | system 翻訳規則 | — | 5k 段落チャンク / 原題 | — | × | W1 計測 → **W3-verb**（非劣性検証必須 H-9） |
| 7 | `judgment_classify` | 毎時 | P1 | DB `judgment_rubric` 全 3.6k | — | L2 本文 (`<=8k`) + `{candidates}` | **KB** | **◎ `EvidenceText` (H-12)** | W0a → W2 L2 → **W3-5slot** |
| 8 | `severity_axes` | 毎時 | P1 | 7/9 軸定義 3.3k | — | L2 本文 (`<=12k`) | **KB** | **◎ `EvidenceText` (H-12)** | W0a → W2 L2 → **W3-5slot** |
| 9 | `victim_record` | 待機 | P1 | SHA-256 固定 4.5k 指示 | — | 本文 `<=12k` | — | × | **W3-verb** |
| 10 | `ioc_llm_verify` | 毎時 | P4 | DB `ioc_llm_verifier_rubric` | — | 40 件チャンク ±80 字窓 | — | × | W1 計測 → **W3-verb**（非劣性検証 H-9） |
| 11 | `event_kind` | 毎時 | P1 | system 分類規則 | — | タイトル + `summary[:400]` | — | × | W0a `max_tokens=64` → **W3-verb**（非劣性検証 H-9） |
| 12 | `pair_judge` | 毎時 | **P2** | `DEFINITION_V3` | **基準記事 A** | 候補記事 B | `_ASK_V3` | × | W1 計測 → **W3-verb**（v3 最適） |
| 13 | `org_identity_judge` | 毎時 | P1 | 305 字判定規則 | — | ±130 字名対窓 | 1 行質問 | × | **W3-verb** |
| 14 | `dedup_cluster_judge` | 毎時(無効) | P1 | system 規則 | — | 2 記事タイトル | — | × | W0a `max_tokens=256` → **W3-verb** |
| 15 | `event_news` | 毎時 | **P3** | 出力ルール・スキーマ | — | 安全カバレッジ選抜 8 件 **L2 (`[N]`)** + 識別子カタログ | **KB** | **◎ `sources` + `EvidenceText`** | W2 カバレッジ選抜 → **W3-5slot** |
| 16 | `discrepancy_check` | 毎時 | P3 | 判定ルール・スキーマ | — | 1,800 字維持＋最大 3 差異窓 **L2 (`[N]`)** + `diff_lines` | — | **◎ `sources` 正** | W2 窓抜粋 → **W3-5slot** |
| 17 | `pir_llm_judge` | 毎時/夜間 | **P2** | 判定ルール | **対象 SIR 定義** | 単一記事要約+本文 2k | **KB** | **◎ `EvidenceText` (H-12)** | W0a PIR グループ化 → **W3-5slot** |
| 18 | `pir_daily_focus` | 日次 | P1 | DB `pir_daily_focus_rubric` | 対象 SIR 定義 | 上位 3 件完全要約 | — | ○ 識別子整合 | W1 計測 → **W3-5slot** |
| 19 | `pir_focus_claim_judge` | 日次 | **P2** | NLI3 役割 | **同一記事ブロック（外側）** | — | 判定文 1 文（内側・無害化） | × | W0a ループ反転 → **W3-verb** |
| 20 | `pir_spotlight` | 日次(深夜) | **P2+P3** | 共通決まり・スキーマ | **事象集約＋選抜 18 件 有界 L1 (`[N]`, 16k)＋前期/台帳** | — | **KB → `stage` (`events`/`notes`/`outlook`)** | **◎ `sources` + `EvidenceText`** | W2 事象集約＋決定論的選抜＋有界 L1 → **W3-5slot** |
| 21 | `synthesis_detect` | 毎時/随時 | **P4** | —（`detect_claim_write` へ統合、M-10 分岐あり） | — | — | — | × | W2 2×2 評価（印修正不合格時は `SYNTHESIS_DETECT` 維持、M-10） |
| 22 | `detect_claim_write` | 毎時/随時 | **P4** | 書き方・スキーマ | PIR＋較正済クラスタ別 `active_titles` | クラスタ L1（残余は **`<ref: N>` L0**） | — | ×（割当 `<ref: N>`） | W2 較正絞込 → **W3-5slot** |
| 23 | `synthesis_analysis` | 毎時/随時 | P4 | DB `ground_incremental_rubric` | 情勢前回判定＋仮説 | 新着最大 8 件 **L2 (`[N]`, 4k)** | — | **◎ `sources` 正** | W1 計測 → W2 → **W3-5slot** |
| 24 | `ledger_ach_aux` | 毎時/随時 | P4 | DB `ground_ach`/`adversarial` | 仮説/情勢文脈 | 新着/過去 **L2 (`[N]`)** / 状況チャンク | — | **◎ `sources` 正** | W2 → **W3-5slot** |
| 25 | `synthesis_narrative` | 日次/週次 | P1 | 出力規則・禁止語 | — | 構造化台帳サマリ | **KB** | **◎ `EvidenceText`** | **W3-5slot**（既に静的先頭＋KB） |
| 26 | `digest_deep_dive_select` | 週次 | **P3** | DB `deep_dive_rubric`＋軸定義 | PIR/既出一覧 | 25 件チャンク **L1 (`[N]`, 600 字)** | — | ○ チャンク番号 | W2 プール 100 → **W3-verb**（非劣性検証 H-9） |
| 27 | `digest_deep_dive` | 週次 | **P3** | 出力制約・スキーマ | 期間ラベル | 選抜 40 件 **有界 L1 (`[N]`, 24k)** | — | **◎ `sources` 正** | W2 `hit_cap` 0 化→予算 24k → **W3-5slot** |
| 28 | `assign_evidence_judge` | 毎時 | **P2** | 静的判定規則 | **対象情勢＋アンカー** | 候補記事 1 件（40 件連続） | 1 行質問 | × | W1 計測 → **W3-verb** |
| 29 | `subject_harm_judge` | 毎時 | P1 | 239 字判定規則 | — | 4k 段落抜粋 (`text_budget`) | — | × | **W3-verb** |
| 30 | `claim_support_judge` | 毎時(shadow) | P1 | 定義 | — | 結論文＋抜粋 300 字 | — | × | **W3-verb** |
| 31 | `assistant_chat` | 対話 | **P3** | 接地規則・ツールカタログ | 会話履歴 | valid JSON ツール結果 (6k) | ユーザ質問 | ○ `SPEC_CHAT_ANSWER` | **W0b: 先行 5-Slot 完全移行** |
| 32 | `precise_search` | 対話 | **P3** | rerank 規則 | クエリ＋基準アンカー | 20 件チャンク L1（**1-based `[1]..[N]` 統一、M-5**） | — | ○ 1-based `[N]` | **W0b: 先行 5-Slot 完全移行** |
| 33 | `pir_compile` | 対話 | P1 | DNF 規則・スキーマ（100% 静的） | **全 200 アクター語彙（同期変動のため Slot 2、M-13）** | SIR タイトル＋説明文 | — | × | **W0b: 先行 5-Slot 完全移行** |
| 34 | `selector_proposal` | 対話 | P1 | task＋制約＋JSON スキーマ | — | URL＋hint＋HTML 12k | — | × | **W0b: 先行 5-Slot 完全移行** |
| 35 | `actor_sync` | 週次 | P1 | system 翻訳規則 | — | MITRE 英語解説 | — | × | W1 計測 → **W3-verb** |

*注*: 全 35 ステップのうち 18 ステップが `W0b`/`W3-5slot`、統合対象 #21 を除く残り **16 ステップすべて（および #21 `synthesis_detect` の fallback 2 本）が `WF-3-00a`/`00b2` で `W3-verb` (`layout="verbatim"`) へ移行**されるため、旧管理層退役（`WF-3-10a1`）で壊れるステップ・fallback 経路は **0 件**（H-1・B-6 解消）。

### 1.2 全旧資産（全 36 `.j2`・3 `python_block`・Wave 0b 旧経路）の完全処遇対応表（B-6）

| 区分 | 旧資産ファイル / 経路 | 所属 Step | 移行後 `prompt_id` | 処遇 | 担当行 |
|---|---|---|---|---|---|
| 共通部分 (2) | `prompts/_persona.j2`, `_persona_local.j2` | 共通ペルソナ | *(Slot 1 参照部品)* | **維持**（削除対象外） | — |
| `field_rubric` legacy (1) | `prompts/briefing/summarizer.j2` | `article_summary` | `summarizer` | `five_slot` 移行 → 旧 `.j2` 退役 | `WF-3-00b2` → `10a1` |
| `block` legacy (10)＋`skeleton` (10) | `deep_dive_rubric(.j2/_skeleton.j2)` | `digest_deep_dive_select` | `deep_dive_rubric` | `verbatim` (DB v2 直読) → 旧 `.j2` 退役 | `WF-3-00b2` → `10a1` |
| 〃 | `pir_daily_focus`, `ground_ach`, `ground_incremental`, `adversarial` | 各対応 step | 同名 `prompt_id` | `five_slot` 移行 → 旧 `.j2` 退役 | `WF-3-00b2` → `10a1` |
| 〃 | `pir_spotlight(.j2/_skeleton.j2)` | `pir_spotlight` (single fallback) | `pir_spotlight` | `verbatim` (DB v2 直読) → 旧 `.j2` 退役 | `WF-3-00b2` → `10a1` |
| 〃 | `detect_new(.j2/_skeleton.j2)` | `synthesis_detect` (fallback) | `detect_new` | `verbatim` (DB v2 直読・存続保証) → 旧 `.j2` 退役 | `WF-3-00b2` → `10a1` |
| 〃 | `status_synthesis`, `weekly_recap`, `nominate` (各 legacy+skeleton) | legacy / 補助 | 同名 (`nominate` は `verbatim`) | `status_synthesis`/`weekly_recap` 退役、`nominate` は `verbatim` 移管後 `.j2` 退役 | `WF-3-00b2` → `10a1` |
| `python_block` (3) | `article_triage.py` (`_build_prompt_pir_driven_legacy`) | `triage` / `triage_geo_rescue` | `triage` (`five_slot`) / `triage_geo_rescue` (`verbatim`) | DB キー分離（`triage_rubric` vs `triage_geo_rescue_rubric`）→ legacy 関数退役 | `WF-3-00b1/b2` → `10a1` |
| 〃 | `judgment_classifier.py`, `ioc_llm_verifier.py` (legacy 関数) | `judgment_classify`, `ioc_llm_verify` | `judgment_classifier` (`five_slot`), `ioc_llm_verifier` (`verbatim`) | DB v2 直読 → legacy 関数退役 | `WF-3-00b2` → `10a1` |
| 生 `.j2` (13) | `prompts/digest/weekly_recap_v3.j2` | `digest_deep_dive` | `weekly_recap_v3` | `five_slot` 移行 → 生 `.j2` 退役 | `WF-3-01a` → `10a1` |
| 〃 | `prompts/eventnews/discrepancy_check.j2` | `discrepancy_check` | `discrepancy_check` | `five_slot` 移行 → 生 `.j2` 退役 | `WF-3-01a` → `10a1` |
| 〃 | `prompts/eventnews/refine_v9_slim.j2` | `event_news` (主経路) | `event_news_refine_v9_slim` | `five_slot` 移行 → 生 `.j2` 退役 | `WF-3-01a` → `10a1` |
| 〃 | `prompts/eventnews/refine_v8.j2`, `refine_v7.j2` | `event_news` (fallback/shadow) | `event_news_refine_v8`, `event_news_refine_v7` | `verbatim` 移管（fallback 保護）→ 生 `.j2` 退役 | `WF-3-00a` → `10a1` |
| 〃 | `prompts/spotlight/pir_spotlight_staged_v7.j2` | `pir_spotlight` (主経路) | `pir_spotlight_staged` | `five_slot` 移行 → 生 `.j2` 退役 | `WF-3-01a` → `10a1` |
| 〃 | `prompts/synthesis/detect_cluster_claim.j2` | `detect_claim_write` | `detect_cluster_claim` | `five_slot` 移行 → 生 `.j2` 退役 | `WF-3-01a` → `10a1` |
| 〃 | `prompts/synthesis/detect_ml_select.j2` | `synthesis_detect` (fallback) | `detect_ml_select` | `verbatim` 移管（fallback 保護）→ 生 `.j2` 退役 | `WF-3-00a` → `10a1` |
| 〃 | `prompts/synthesis/claim_rewrite.j2`, `claim_direction_rewrite.j2` | `ledger_ach_aux` | 同名 2 本 | `verbatim` 移管 → 生 `.j2` 退役 | `WF-3-00a` → `10a1` |
| 〃 | `prompts/synthesis/overall_assessment.j2`, `render_patterns.j2`, `render_v9.j2` | `synthesis_narrative` | 同名 3 本 (`render_v9` は fallback) | `overall_assessment`/`render_patterns` `five_slot`、`render_v9` `verbatim` → 生 `.j2` 退役 | `WF-3-00a/01a` → `10a1` |
| Wave 0b 旧経路 | `orchestrator.py` / `compiler.py` / `_source_html_preview.py` / `planner.py` / `reranker.py` の旧プロンプト・旧移行旗 7 本 | `dialog` 4 step | 6 `prompt_id` | 既定切替後 `WF-3-10a1` で旧分岐・旧旗を削除 | `WF-0b-04` → `10a1` |

---

## 2. 全体フローとの 8 連接要領（Opus H-3〜H-5・H-10・H-12 反映）

| # | 連接先サブシステム | To-Be における連接要領と不変条件 |
|---|---|---|
| **J-1** | **上流取込 & 事象時刻の錨** (`body_limits.py`, `event_time.py`) | `ArticleViewInput.anchor_ts` は必ず `event_time.py` (`EVENT_TS_EXPR`) 由来（`created_at` 禁止）。保存上限 100k / 要約上限 40k は `body_limits.py` を唯一の正とする。 |
| **J-2** | **DB `config_store`・UI 編集・週次統治ジョブ & 旧資産退役** (`WF-3-00c` → `WF-3-00b` → `WF-3-10a`, B-3・C-1・C-2・H-5) | ・**`EnvelopeSpec` 登録簿 (`src/prompts/envelope.py`)** は **`prompt_id`** を主キーとして全プロンプトを所有する。DB `app_config_versions` へ `schema_version INTEGER NOT NULL DEFAULT 1` 列を専用マイグレーションモジュールで追加し（`test_size_ratchet.py` 遵守）、`get_config(key, *, schema_version=None)` / `list_history(key, *, schema_version=None)` を設ける。<br>・**`schema_version=None` の解決規則 (B-3・R-2)**: **manifest の版（`release_manifest.policy_schema_version`、未設定時は `1`）へ解決する対象は、`EnvelopeSpec` 登録済みのプロンプトキー（`ENVELOPE_PROMPT_CONFIG_KEYS`）のみに厳格限定**する。それ以外の全設定キー（`model_tiers`, `feeds`, `pir`, `channels`, `routing`, `release_manifest` 自身など非プロンプト設定すべて）は **`schema_version=1` 固定**とし、v2 manifest 下でも非プロンプト設定が読めることを単体テストで固定する。これにより既存呼出が v2 行を誤読する事故と非プロンプト設定の欠損双方を構造遮断する。<br>・**v2 DB ペイロード契約 & `triage_rubric` 共用解消 (B-3・H-5)**: `summarizer_rubric` は既存 `SummarizerRubricEditor.tsx`（24 フィールドカード・`field-stats`/`contract`/`/rubric/test`）を維持するため構造化 `sections` 形式を継承し、それ以外は `PolicyDocumentV2(schema_version=2, prompt_id, policy_text)` とする。共用キーだった `triage_rubric` は v2 で **`triage` (`triage_rubric`, 5-slot) と `triage_geo_rescue` (`triage_geo_rescue_rubric`, `verbatim`, v1 `triage_rubric` から自動 seed) へ分離**し、バイト一致と 1:1 `prompt_id` を両立する。<br>・**保存時変数検査の範囲 (B-3・H-5)**: **適用対象を `schema_version == 2` かつ `EnvelopeSpec.layout == "five_slot"` のみに限定**（v1 の `judgment_rubric` にある `{candidates}` 編集や `verbatim` 編集を拒否しない）。禁止対象は Jinja 制御（`{{`, `{%`, `{#`）および予約プレースホルダ（`{candidates}`, `{body}`, `{summary}`, `{title}`, `{articles}`）のみで、JSON 例 `{...}` は許可する。<br>・**移行中の編集統制 & 勝者登録 (B-3)**: `WF-3-01c`（教師生成）開始時点で v1 プロンプト編集を凍結（または開始直前に再同期）し、B1/B2 勝者確定後に **`WF-3-02c` で勝者ポリシーを `schema_version=2` として DB 登録＆`trained_policy_shas` を算出**する。<br>・**キャッシュ無効化＆統治**: `config_history.py::_invalidate()` の欠落を修正し全 prompt key＋`release_manifest` を無効化。単体 UI 形式跨ぎ `revert` 拒否（`release_manifest` による v1 一括復旧のみ例外許可、`WF-3-10a1` 退役時に v1 復旧 API も無効化）、`trained_policy_sha` 不一致の M3 所見（`Finding.key="prompt.policy_drift"`, severity=`warn`）、`weekly-prompt-governance` の `EnvelopeSpec` 対応、`src/ui/write_policy.py` (`test_write_policy.py`) の 1:1 同期を含む。 |
| **J-3** | **来歴 ContextVar・`budget_scope` & `call_id` 結合** (`provenance.py`, `provenance_client.py`, `llm_usage`, `generation_inputs`, `prompt_budget_log`, B-1・C-4・H-4) | ・`assemble_prompt()` は純関数（DB 書込なし）。呼び出し側は `with budget_scope(assembled.input_budget):` で `InputBudget` を伝播し、`ProvenanceClient`（`generate` と `generate_structured` **双方**で `watch_truncation()` を有効化）が `CallProvenance.call_id`（UUID）を発行する。`TaskPrefixClient` との内外順は **`[task: ...]` 付与後の実送信文字列から `prompt_sha` を算出する構成を単体テストで固定**する。<br>・**`prompt_budget_log` 1 行に対し `llm_usage` 0..N 行（B-1）**: 内部再試行で `llm_usage` 側が複数行になるため `UNIQUE` 禁止。`decision_probe.py` 由来（`pair_judge` 等）は `call_id IS NULL`。再試行時は **`hit_output_cap` = いずれかの試行で上限到達（`any_attempt`）、`salvage_used` = 最終採用応答で salvage 使用**と定義する。`budget_scope` 未接続ステップは入力統計 6 列を `NULL` にして `CallOutcome` のみ記録する。<br>・`llm_usage` / `generation_inputs` への `call_id TEXT` 追加（PG・SQLite 双方の `ALTER TABLE`）は **`src/storage/prompt_budget_schema.py` に集約**し、`pg_schema.py`/`schema_sql.py` の行数を 1 行も増やさない（ラチェット厳守）。<br>・`PROMPT_BUDGET_LOG` 旗（既定 `1`、`tests/conftest.py` と教師生成では `0`）を `config/runtime_flags.yaml`＋`gen_compose_env.py` へ登録。`asyncio.to_thread` の `copy_context()` 伝播をテスト固定。 |
| **J-4** | **DB デュアルバックエンド・800 行ラチェット回避・自動 Purge・M3 監視** (`prompt_budget_schema.py`, `repo_prompt_budget.py`, `data_registry.yaml`, `finding_runner.py`, B-1・C-3・H-1) | ・`pg_schema.py`（1386/1391L）・`schema_sql.py`（1215/1216L）・`model_tiers.py`（933/933L）の `test_size_ratchet.py` 上限に抵触しないよう、DDL＋既存表 `ALTER` はすべて **`src/storage/prompt_budget_schema.py`**、CRUD は **`src/storage/repo_prompt_budget.py`** へ分離し、`tests/unit/test_data_registry.py::_DDL_FILES` へ追加する（`kb_schema.py` と同一方式）。<br>・`config/data_registry.yaml` に `writers`（`repo_prompt_budget.py::PromptBudgetMixin.insert_prompt_budget`）と `readers`（`src/ops/monitors/prompt_budget.py::check_prompt_budget_health`）双方と `retention: {current_days: 30, days: 30, column: ts, purge: registry}` を登録（`test_data_registry.py` 必須要件）。<br>・M3 監視は **`src/ops/monitors/prompt_budget.py`** に実装し **`src/ops/finding_runner.py::MONITORS`** へ登録。**記録 0 件検知の対象は、同モジュール自身が保持する明示リスト `MONITORED_BUDGET_STEPS`（`WF-1-05a` 接続済の非プローブ 10 ステップ＋独立した周期辞書: 毎時 6h / 日次 36h / 週次 10 日）に限定**し、`WF-1-04` への先行依存と `decision_probe.py` 系（`pair_judge` 等）の誤報を排除する（B-1）。 |
| **J-5** | **ローカル KB & 下流ゲート群** (`src/kb/`, `content_gates/`, `semantic_gates/`, `v8_gate`, `staged.py`, `revision_grounding`, `point_grounding`, H-12) | ・番号付き引用ステップ（`event_news`, `discrepancy_check`, `pir_spotlight`, `synthesis_analysis`, `ledger_ach_aux`, `digest_deep_dive`）は `AssembledPrompt.sources`、全 6 KB ステップ（`judgment_classify`, `severity_axes`, `pir_llm_judge`, `synthesis_narrative`＋上記 `event_news`, `pir_spotlight`）は `AssembledPrompt.evidence_texts` を接地母体とする（KB カード文面は絶対に含めない）。<br>・`event_news` 生成物を次工程へ再入力する際は元記事の `evidence_texts` まで遡って照合する。既存 `content_gates/`・`semantic_gates/` の出力契約は不変。 |
| **J-6** | **公開面・アクセス制御・機密隔離** (`export_public_site.py`, `export_mirror.py`, `read_only_policy.py`) | ・`prompt_budget_log` は Tier2 ローカル専用（`PUBLIC_GET_ALLOWLIST` 非追加・Tier0 公開面非出力・記事本文/URL/PII 非保存）。`local:` 漏えい 0 件を維持。 |
| **J-7** | **APScheduler ジョブ帯 & タイムアウト枠** (`job_registry.py`, `job_recovery.py`, `PIPELINE_TIMEOUT_SECONDS`) | ・`WF-P` / `WF-G` は朝夕（06:30/19:30）・深夜（00:10〜03:30）を避け、`prod_pause.sh` の枠内で実施。Wave 2 `pir_spotlight`（GPU 0 選抜＋18 件 L1）・`weekly-recap`（+78 秒/週）は既存 timeout 枠内。`WF-P01` でキャッシュ保持不可の場合のステップ連続バッチ順変更は Wave 3 `WF-3-08a2` で `s28` 切替と同時に導入する（途中再開・速報遅延上限つき）。 |
| **J-8** | **`build_envelope()` 共有・特徴量版分離 & `release_manifest` 原子ロールバック** (`WF-3-00c`, `WF-3-00b3`, `WF-3-04b/c`, `WF-3-08a1/a3/b`, B-4・B-5・R-3・R-4・C-1・H-3・H-4・H-5・H-10) | ・`build_envelope(prompt_id, inputs, as_of, release_id) -> PromptEnvelope` を本番と `scripts/training/` で共有し、`generation_inputs` 再生の最終送信バイト一致を golden test 固定。<br>・**`release_manifest`**（`config_store` key=`release_manifest`、常に `schema_version=1`）は `{release_id, policy_schema_version (1|2), model_tiers, policy_versions, flags, ml_model_dir ("config/models/releases/<id>/"), probe_thresholds_path, feature_models_allowlist, kb_fact_card_steps, trained_policy_shas}` を保持し、ジョブ開始時に ContextVar へスナップショット固定。**優先順位は `release_manifest` を `.env` / DB `model_tiers` より上位**とし、緊急キルスイッチ `RELEASE_MANIFEST_FORCE_V1=1` のみ最上位例外とする（v1 退役の `WF-3-10a1` で撤去、B-5）。<br>・**特徴量表の複合 PK 版分離と既存行互換 (B-4・R-4)**: `article_kinds` / `article_severity_axes` / `article_importance_v2` は現行 `PRIMARY KEY (article_id)` のため、`WF-3-04b` で専用マイグレーションにより複合 PK **`(article_id, model)`** へ移行する（`article_importance_v2` へ `model TEXT NOT NULL DEFAULT ''` 追加）。読取は `feature_models_allowlist` 方式へ一本化し、**v1 は優先順（`現行 S モデル > 旧 S モデル > ''`）で 1 記事 1 行に重複排除、v2 は `[<v2_s_model>]` のみ参照**する。移行前後で v1 読取結果が 100% 全件一致すること、および「旧行あり → `s27` 再処理 → 読取 1 行かつ新しい値」をテスト固定する。<br>・**段階先行配備（案 A、R-3）**: 新 DDL を使う行の直前に v1 manifest のまま段階配備する（`WF-3-00b3`: `schema_version` 列先行配備 → `02c` で v2 書込可、`WF-3-04c`: 複合 PK＋`ON CONFLICT (article_id, model)` 書込＋版別読取先行配備 → `05` で `s28` 併存再生成可、`WF-3-08a3`: 最終切替コード配備＋v2→v1 復旧演習 → `WF-3-08b`: manifest のみ原子切替）。 |

---

## 3. 共通基盤 5 モジュールの詳細インターフェース仕様（Rev 5 確定版）

### 3.1 モジュール依存グラフ（循環 import ゼロ保証）

```text
src/tools/sentences.py (既存・葉)
        │
        ▼
src/tools/text_budget.py           ← 切断基本処理・InputBudget / CallOutcome・prompt_budget_log 記録
        │
        ├──► src/tools/citation_contract.py  ← 無害化・DataBlock・IndexedSource・EvidenceText・参照解決
        │            │
        │            ▼
        └──► src/tools/article_views.py      ← L0 (<ref: N>) / 有界 L1 ([N]) / L2 ([N]) の DataBlock 生成
                     │
                     ▼
src/prompts/envelope.py            ← EnvelopeSpec・5-Slot PromptEnvelope (verbatim 含む)・AssembledPrompt
        ▲                            (純関数 assemble_prompt() — DB 書き込みなし)
        │
src/kb/fact_card.py::attach_fact_card()  ← KB 配置の単一実装 (To-Be で prefix 禁止、local: 0)
```

### 3.2 `src/tools/citation_contract.py`（`DataBlock`・`EvidenceText`・無害化、H-2・H-12）

```python
END_DATA_MARKER = "<!-- END_DATA -->"
MIN_SUBSTANTIVE_CHARS = 20

@dataclass(frozen=True)
class DataBlock:
    """Slot 2 / Slot 3 へ投入する外部データ・前段 LLM 出力の単一単位 (H-2)。"""
    label: str                                      # セクション見出し (例: "## 候補記事")
    raw_text: str                                   # 元のテキスト (sanitize 前)
    is_untrusted: bool = True                       # 外部記事・前段 LLM 出力は True (必ず無害化)
    citation_index: int | None = None               # 引用用 [N] のみ 1-based 整数、割当 L0/単一は None
    article_id: str = ""
    view_level: Literal["L0", "L1", "L2", "RAW"] = "RAW"

@dataclass(frozen=True)
class IndexedSource:
    index: int                                      # 1-based [1]..[K] (precise_search も統一、M-5)
    article_id: str
    view_level: Literal["L1", "L2"]
    shown_text: str                                 # DataBlock から自動導出・sanitize 後・KB 非含有

@dataclass(frozen=True)
class EvidenceText:
    """番号なし KB 対象ステップ (judgment/severity_axes/pir_llm_judge/synthesis) 用の接地母体 (H-12)。"""
    article_id: str
    shown_text: str                                 # sanitize 後・KB 非含有の元記事テキスト

def sanitize_untrusted_text(text: str) -> str:
    """行頭 [N] / ## / --- / <ref: N>、および END_DATA_MARKER / [task: / チャット制御トークン
    (<start_of_turn>, <end_of_turn>, <|...|>) を安全文字列へ無害化する (H-2・M-14)。"""
    ...

def resolve_citation_index(
    raw_ref: int | str,
    sources: Sequence[IndexedSource],
    *,
    min_prefix_chars: int = 16,                     # 完全一致を最優先し、前方一致のみ >= min_prefix_chars かつ一意 (M-11)
) -> IndexedSource | None: ...
```

### 3.3 `src/tools/text_budget.py`（`InputBudget` と `CallOutcome` の分離、H-4）

```python
@dataclass(frozen=True)
class InputBudget:
    """組立時 (LLM 呼出前) に純関数で確定する入力予算統計。"""
    step: str
    total_items: int
    included_items: int
    omitted_items: int
    original_chars: int
    emitted_chars: int
    truncated_items: int

@dataclass(frozen=True)
class CallOutcome:
    """LLM 呼出後にクライアント層で確定する実行結果 (B-1・R-1・H-4)。"""
    call_id: str                                    # UUID: prompt_budget_log 1 行に対し llm_usage 0..N 行・generation_inputs と結合
    step: str                                       # budget=None (scope 未接続) でも NOT NULL 列へ確実に供給する (R-1)
    prompt_sha: str                                 # TaskPrefixClient 印付与後の実送信直前に算出
    prompt_ref: str
    hit_output_cap: bool = False                    # 再試行時は「いずれかの試行で上限到達 (any_attempt)」
    salvage_used: bool = False                      # 最終採用応答で salvage を使った場合 True

def record_prompt_budget(
    budget: InputBudget | None, outcome: CallOutcome, *, con: Any | None = None, enabled: bool = True,
) -> None:
    """クライアント層から呼ぶ。step は outcome.step から取得するため budget=None (scope 未接続) でも
    入力統計 6 列を NULL にして CallOutcome のみ 1 行記録する。
    DB 障害時は Fail-Open (WARNING のみ)。教師生成・テスト時は PROMPT_BUDGET_LOG=0 / enabled=False (B-1・R-1・H-4)。"""
    ...
```

### 3.4 `src/prompts/envelope.py`（`EnvelopeSpec`・`PromptEnvelope`・`AssembledPrompt`、H-1〜H-4・H-7）

```python
EnvelopeLayout = Literal["five_slot", "verbatim"]

@dataclass(frozen=True)
class EnvelopeSpec:
    """全プロンプト (全 35 ステップ＋サブプロンプト) の登録簿エントリ (C-2)。"""
    prompt_id: str                                  # 主キー (例: "ground_ach", "assistant_chat_plan")
    step: str                                       # 所属 Step 値 (多対一)
    pattern: Literal["P1", "P2", "P3", "P4"]
    layout: EnvelopeLayout                          # 移行完了は "five_slot"、維持は "verbatim"
    policy_config_key: str | None = None            # DB config_store key (Slot 1 編集面がある場合)
    policy_format: Literal["flat", "field_rubric", "none"] = "none"
    expects_citations: bool = False
    requires_evidence_texts: bool = False           # KB 対象 6 ステップは True (H-12)
    schedule_cadence: Literal["hourly", "daily", "weekly", "ondemand"] = "hourly"

@dataclass(frozen=True)
class PromptEnvelope:
    prompt_id: str
    step: str
    layout: EnvelopeLayout
    policy_text: str                                # Slot 1
    policy_ref: str                                 # 例: "envelope:v1|summarizer_rubric:v9"
    system_text: str | None = None
    shared_blocks: tuple[DataBlock, ...] = ()       # Slot 2 (共有外部データも必ず DataBlock 経由、H-2)
    variable_blocks: tuple[DataBlock, ...] = ()     # Slot 3 (可変外部データ)
    kb_fact_card: str = ""                          # Slot 4a: 必ず ephemeral_query より前 (H-7)
    kb_placement: Literal["suffix", "inline"] = "suffix"  # To-Be では "prefix" を型で禁止 (H-7)
    kb_snapshot_id: str | None = None
    ephemeral_query: str = ""                       # Slot 4b: 設問・stage 指示 (末尾固定、H-7)
    ephemeral_untrusted: bool = False               # 前段 LLM 出力を含む場合 True (無害化対象、H-2)
    verbatim_segments: tuple[str, ...] = ()         # layout=="verbatim" 専用: 任意順の文字列列を無加工連結 (記事先行の triage_geo_rescue 等でバイト一致保証)
    input_budget: InputBudget | None = None

@dataclass(frozen=True)
class AssembledPrompt:
    """純関数 assemble_prompt() の戻り値 (副作用ゼロ、H-4)。"""
    step: str
    system: str | None
    user: str
    sources: tuple[IndexedSource, ...]              # shared_blocks + variable_blocks から自動導出 (H-2)
    evidence_texts: tuple[EvidenceText, ...]        # 全 KB 対象ステップ必須の元記事根拠 (H-12)
    input_budget: InputBudget
    prompt_ref: str
    kb_snapshot_id: str | None = None

def assemble_prompt(envelope: PromptEnvelope) -> AssembledPrompt:
    """純関数:
    - layout=="verbatim": verbatim_segments を無加工連結 (空なら policy_text) し、無害化・終端を追加せず既存バイト完全一致を返す (H-1)。
      input_budget が None の場合は 0 切断統計 InputBudget(step, 1, 1, 0, len(user), len(user), 0) を自動補完する。
    - layout=="five_slot": Slot 2/3 の全 is_untrusted DataBlock を無害化し、sources と evidence_texts を
      自動導出 (KB 文面は除外)。kb_placement=="inline" 時は最後の variable_blocks 末尾・END_DATA_MARKER 直前へ
      kb_fact_card を挿入、kb_placement=="suffix" 時は END_DATA_MARKER + 再指示の後に KB -> ephemeral_query 順で連結する (H-2, H-7, H-12)。"""
    ...
```

### 3.5 `prompt_budget_log` DDL（`prompt_budget_log` 1 行 対 `llm_usage` 0..N 行、B-1・H-4）
```sql
CREATE TABLE IF NOT EXISTS prompt_budget_log (
    id              BIGSERIAL PRIMARY KEY,  -- SQLite: INTEGER PRIMARY KEY AUTOINCREMENT
    ts              TEXT NOT NULL,          -- ISO-8601 UTC (registry_purge.py retention.column)
    call_id         TEXT NOT NULL,          -- UUID: llm_usage.call_id (0..N 行, 非 UNIQUE) / generation_inputs.call_id と結合
    step            TEXT NOT NULL,
    prompt_sha      TEXT NOT NULL DEFAULT '',
    prompt_ref      TEXT NOT NULL DEFAULT '',
    total_items     INTEGER,                -- budget_scope 未接続呼出は NULL 許容 (CallOutcome のみ記録, B-1)
    included_items  INTEGER,
    omitted_items   INTEGER,
    original_chars  INTEGER,
    emitted_chars   INTEGER,
    truncated_items INTEGER,
    hit_output_cap  SMALLINT NOT NULL DEFAULT 0,  -- any_attempt で 1
    salvage_used    SMALLINT NOT NULL DEFAULT 0   -- 最終採用応答で 1
);
CREATE INDEX IF NOT EXISTS idx_prompt_budget_log_ts_step ON prompt_budget_log (ts, step);
CREATE INDEX IF NOT EXISTS idx_prompt_budget_log_call_id ON prompt_budget_log (call_id);
```
*(あわせて `llm_usage` と `generation_inputs` へ `call_id TEXT` 列を NULL 許容で追加移行する。PG/SQLite 双方の `ALTER TABLE` は `src/storage/prompt_budget_schema.py` に集約し `pg_schema.py`/`schema_sql.py` には一切追記しない。)*

### 3.6 エラー・異常時のフェイルモード（M-4 反映）
- **薄い/空要約記事の扱い (M-4)**: `render_l1_citation_pool` / `render_l2_citation_pool` の整形時に事前除外して `[1]..[K]` を振り直し、`InputBudget.omitted_items` へ計上する（1 件の薄い記事で事象全体の生成を落とさない）。`assert_substantive_citation_pool()` の `ValueError` は呼び出し側バグ検知専用とする。
- **`_clip_tool_result_json` の単一巨大要素 (Low 反映)**: 配列を 0 件まで落としても単一要素が `6,000` 字を超える場合は、その要素の最長文字列フィールドを `cut_at_sentence(..., remaining_budget)` で縮めて valid JSON を保証する。
- **`record_prompt_budget` 障害**: Fail-Open（`WARNING` のみ、本番パイプライン不停止）。
- **`local:` 混入**: Fail-Closed（`render_fact_card` で強制除外＋テスト固定）。

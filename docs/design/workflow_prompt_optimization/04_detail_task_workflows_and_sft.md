# 04. 詳細設計 — Wave 2（タスク固有ワークフロー適正化）& Wave 3（次期 SFT 抜本改革）

> 前提: [03_detail_common_layer_and_wave0.md](03_detail_common_layer_and_wave0.md)（Rev 8: 実コード突合＋Opus 最終ゲート B-1〜B-7・R-1〜R-4 全件反映済）。
> Wave 2 は全項目にロールアウト旗（既定 `0`、`config/runtime_flags.yaml`＋`gen_compose_env.py`＋`changelog_flags.md` 同時登録）を設け、**2027-01-01 以降**に事前登録評価（`WF-V01`〜`WF-V05`）で 3 値判定する。

---

## 1. Wave 2: タスク固有ワークフロー適正化（6 系統）

### W2-01: `discrepancy_check` の 1,800 字維持＋最大 3 差異窓＋照合母体整合（C-3・H-4）
- **前提確認 (C-3)**: 本番は現在 `EVENTNEWS_CONFLICT_ROWS=0`（`state: off`）のため、`WF-V03` 評価では `EVENTNEWS_CONFLICT_ROWS=1` を明示指定して実行する。また `discrepancy_check` は `IS13_STEP_SPECS` 対象外（8 キー固定テスト保護）。
- **対象 (`src/eventnews/discrepancy_check.py`)**: 旗 `DISCREPANCY_WINDOW_EXCERPT=1`（既定 `0`）。
- **変更内容**:
  1. 先頭 **1,800 字は一切削らず維持**し、1,800 字以降の差異候補に対してのみ `text_budget.excerpt_head_plus_windows()` で最大 3 窓・合計上限 3,600 字を追加する。
  2. 収まり切らなかった差異候補は `diff_lines` から除外し `prompt_budget_log` へ記録。**有効な `diff_lines` が 0 件になった場合は `skip_reason` と同様に LLM を呼ばず `[]` を返す**。
  3. 既存 `build_discrepancy_prompt() -> str` の互換を保ちつつ新ヘルパ `build_discrepancy_prompt_with_texts() -> tuple[str, dict[int, str]]` を設け、`check_discrepancies()` が `filter_discrepancies()` へ実際の `shown_excerpt` 辞書を渡す。

### W2-02: `synthesis_detect` クラスタ別 `active_titles` 絞り込み＋`Step.DETECT_CLAIM_WRITE` 2×2 評価（H-1・H-2）
- **実コード整合 (H-1)**:
  1. `score_merge_pairs()` の 2-tuple 戻り値（`test_detect_decompose.py` がモック）を壊さず、別ヘルパ `load_cluster_situation_vectors()` で `sit_vecs`/`art_vecs` を取得する（`merge_enabled=False` 時も動作）。
  2. 較正専用期間 `10-01〜10-29`（`WF-V01` 評価での流用禁止）で `cos` 閾値を再現率 `>= 98%` へ較正。直近更新 5 件安全枠は `detect_active_titles` 絞り込み前の `inp.situation_keys` から `SituationRow.updated_at` 降順で取得する。
  3. 大型クラスタ（12 記事超）の `<ref: N>` L0 併用は現行 `s27` にとって未学習形式のため、Wave 2 の `WF-V01`（2×2 評価）には混ぜず、Wave 3（`s28` 教師生成）でのみ有効化する（NFR-01 遵守）。
  4. `Step.DETECT_CLAIM_WRITE` 配線修正（旗 `DETECT_CLAIM_STEP_FIX=1`）とクラスタ絞込（旗 `DETECT_CLUSTER_ACTIVE_TITLES=1`）を独立コミット・2×2（210+ クラスタ）評価する。

### W2-03: `pir_spotlight` — 事象集約＋決定論的多様性選抜＋有界 L1（C-4・H-6・H-7・H-8）
- **実コード整合 (C-4)**:
  1. **新規モジュール `src/spotlight/selection.py`** へ分離し、`src/spotlight/generator.py`（現在 693 行 / 上限 800 行）のラチェット違反を回避する。
  2. **`PirMatch` 欠落列のバッチ取得**: `evaluate_pir_matches()` 後に `repo.event_item_ids_by_article(ids)`・`repo.entities_for_articles(ids)`（actor/cve）・記事メタ（`victim_sector_canonical`/`i_infra`/`victim_country_iso`）を一括ロードして `SpotlightCandidate` へ付与する。
  3. **事象集約 & `< 5` 件フォールバック**: 同一 `event_item_id` を代表 1 件（公式/research 優先＋最新）へ畳み込む。集約後が `_KEY_EVENTS_MIN`（5 件）未満に縮んだ場合は、集約元イベントから重要度上位の副次記事を補完して 5 件を確保（元から 5 件未満なら現行どおり `None`）。
  4. **選抜後リスト統一 & テンプレート二重切断解消**: `generator.py:384`（TTP 取得）と `:623`（`candidate_matches` 解決）を `matches[:candidate_limit]` から **`selected_matches`（最大 18 件・必須 5 枠）** へ統一し、**`prompts/spotlight/pir_spotlight_staged_v7.j2:47` の `art.summary[:300]` も旗連動で解除**する（総予算 16,000 字・1 件上限 1,200 字の有界 L1）。
  5. **下流互換維持**: `staged_render.recommendations`/`source_caveats` が要求する `reliability`/`feed_title`/`title` は `candidate_articles` 辞書で維持し、`scripts/training/sft_gate_n20_schemas.py` が依存する `prompt_candidates()` は Wave 3 の `sft_gate` 移行まで壊さない。

### W2-04: 大型 `event_news`（9 記事超）の安全カバレッジ優先 8 件選抜（C-5・M-4）
- **実コード整合 (C-5)**:
  1. **新規モジュール `src/eventnews/coverage_select.py`** に `SelectionContext(embeddings, original_titles, prev_source_ids, contributed_new_facts)` と `select_members_coverage()` を実装し、`src/eventnews/runner.py`（945 行・ラチェット対象）への追記を最小呼び出し（既存行圧縮含む）に抑える。
  2. `select_members(members, *, context=None)` の既存シグネチャ後方互換を維持（3 テストのモック非破壊）。
  3. **二重呼出 `[N]` ズレ防止 (C-5)**: `runner.py:458` で選抜した `selected` を `build_prompt(selected, ..., preselected=True)` / `anchored_generator` へ渡し、2 回目の `select_members()` 再ソートによる `[N]` ズレを構造遮断する。
  4. 5 安全制約（中心類似度下限 `>= 0.55`、`original_title` 込みの `digest_form.is_digest_article` まとめ除外、識別子加点上限 `+3`、前回 `prev_source_ids` 優先、公式不在時フォールバック）を適用。

### W2-05: `digest_deep_dive` `12k hit_cap` 解消後の予算拡張（B-2・H-2・M-12）
- **実コード整合 (H-2)**: `ProvenanceClient` はすでに `Step.DIGEST_DEEP_DIVE`（`salvage=False`）で salvage 出力を `LLMStructuredOutputError` として拒否している。現状の 2/10 件 `hit_cap` は `_DIGEST_MAX_TOKENS_CEILING = 12_000` 到達（過密 point 生成・反復）が原因。
- **`WF-2-08a`（旗 `DIGEST_DEEP_DIVE_CAP_GUARD`、既定 `0`、印 `F G`）**: 過去 2 件の `hit_cap` 実ログを解析し、`RecapPointsOutput` の point 冗長抑制／上限調整をロールアウト旗つきで実装、使い捨てコンテナ上で過去 12 週再生し `hit_cap=0` を確認する（棄却時は旗で即時戻し可能）。
- **`WF-2-08b`（旗 `OUTPUT_CAP_STRICT_RETRY`、既定 `""`、印 `F`）**: salvage 無しでも `probe.hit_cap=True` を検知して再試行する共通規約をステップ別 csv allowlist 旗として実装する。
- **`WF-2-09a`（旗 `DEEP_DIVE_BUDGET_V2`、既定 `0`、印 `F`）**: 上記 2 件確認後、プール 100・L1 予算 24k 拡張を実装する。

### W2-06: `synthesis_analysis`・`adversarial_review`・単一記事長文（H-3・H-7・M-5）
- `WF-2-09b`: `passes.py:436` の `implication[:400]` → `cut_at_sentence(..., 400)`（旗 `ACH_IMPLICATION_SENTENCE_CUT`、句点なしフォールバックテスト固定）。
- `WF-2-09c`: `adversarial_review` の旗 `ADVERSARIAL_CHUNK_GUARD`（H-3 反映: `KeyJudgment` に `actor`/`salience` 列が無いため、優先度には `src.assessment.salience.salience(j)`、アクター集約には `stateful.py` 既存の `entities_by_sid`（optional 引数）を用い、20 件超時のみ上位 20 件一括＋残余チャンク実行）。
- `WF-2-11`: 旗 `SINGLE_ARTICLE_PRIORITY_BODY` の適用対象を **`judgment_classify`（`>8k` 字、`summary_text` フォールバック時は非適用）と `severity_axes`（`AXES_FROM_BODY=1` の `>12k` 字のみ、中略マーカ時は末尾 `(本文はここで切れています)` を `(本文は中略を含みます)` へ切替）の 2 ステップに限定明示**（H-7）。

---

## 2. Wave 3: 次期 SFT（`s28` → ML 再学習 → `n22`）抜本改革

### 2.1 Wave 3 対象ステップ単一 SSoT 対応表（M-11 統一正表）

> 本表を全設計文書（README / 03 / 04 / 05）の唯一の正とする。

| Step | 枠 | 配置変更 (`STATIC_FIRST`) | 追加変更 | Stage 2 KB (`WF-G2`＋`s28` 小規模試験確定配置) | 教師・パリティ検査 | 評価 ID |
|---|---|---|---|---|---|---|
| `article_summary` | S (`s28`) | 14.8k rubric 先頭化 | `editorial_stance` 47c 削除＋**別腕で `importance` 圧縮検証 (M-9)** | 対象外（H13 保留） | `RUBRIC_TARGETS["summarizer_rubric"]` | `WF-V06` |
| `severity_axes` | S (`s28`) | `# 欄` 3.3k 先頭化 | — | **対象**（空 ≥30%・反例 5-10%・無関係 5-10%） | `check_prompt_parity.py --kb-manifest --check-layout` | `WF-V06` |
| `triage` | S (`s28`) | 1.7k 基準先頭化 | — | 対象外 | `RUBRIC_TARGETS["triage_rubric"]` | `WF-V06` |
| `triage_geo_rescue` | S (`s28`) | **学習対象外 (`UNTRAINED_STEPS` 維持)**、`triage_rubric` 同期のみ | — | 対象外 | `triage_rubric` 同期 | `WF-V06` |
| `detect_claim_write` | S (`s28`) | `【書き方】`先頭化＋W2-02 確定入力（クラスタ別 `active_titles`）反映 | `[task: detect_claim]` 統一 | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V06` |
| `pir_spotlight_select` *(任意比較腕)* | S (`s28`) | 新設 `STATIC_FIRST` 選抜タスク（`WF-G3` で Opus 選抜が決定論に勝った場合のみ） | `STEP_REGISTRY` 登録（採択時のみ） | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V06` / `WF-V07` |
| `judgment_classify` | S (`s28`) | `{candidates}` 末尾寄せ（3.6k 完全先頭化） | — | **対象** | `IS13_STEP_SPECS["judgment"]` + `--kb-manifest` | `WF-V06` |
| `pir_llm_judge` | S (`s28`) | 判定ルール先頭化 | — | **対象** | `check_prompt_parity.py --kb-manifest --check-layout` | `WF-V06` |
| `pir_daily_focus` | S (`s28`) | 664c 規則先頭化 | — | 対象外 | `config/prompts/pir_daily_focus_rubric.yaml` / `v6_3` 同期 | `WF-V06` |
| `synthesis_analysis` | S (`s28`) | `【手順】`・schema 先頭化 | — | 対象外（または `WF-V06` 後検討） | `IS13_STEP_SPECS["ach"]` | `WF-V06` |
| `ledger_ach_aux` | S (`s28`) | `ground_ach`/`adversarial`/`rewrite` 規則先頭化 | — | 対象外 | `RUBRIC_TARGETS["ground_ach_rubric"]` | `WF-V06` |
| `pir_spotlight` | N (`n22`) | **`stage` 行後置＋共通決まり先頭化（3 段階間キャッシュ解放）** | W2-03 事象集約＋有界 L1 反映 | **対象**（検証の上採否） | `IS13_STEP_SPECS["spotlight"]` + `--kb-manifest` | `WF-V07` |
| `event_news` | N (`n22`) | `### 出力ルール` 先頭化＋`END_DATA_MARKER` | 逆パーサ廃止・`sources` 正移行 | **対象** | `IS13_STEP_SPECS["event_news"]` + `--kb-manifest` | `WF-V07` |
| `discrepancy_check` | N (`n22`) | `### 判定ルール` 先頭化 | W2-01 窓抜粋反映 | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V07` |
| `synthesis_narrative` | N (`n22`) | 既に静的先頭（維持） | — | **対象** | `IS13_STEP_SPECS["synthesis"]` + `--kb-manifest` | `WF-V07` |
| `digest_deep_dive` | N (`n22`) | `# 出力`・`# 制約` 先頭化 | W2-05 予算反映 | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V07` |

### 2.2 厳格な直列実行順（H-1・H-5・H-6・H-9・H-10 反映）

1. **Stage 3-0（`release_manifest` 読取り先行 → 全 `prompt_id` 包含 → DB/UI/統治移行 → v1 先行配備、B-3・B-6・R-2・R-3）**: `WF-3-00c`（`release_manifest` 既定 v1 読取り）→ `WF-3-00a`（非 DB 維持・fallback `prompt_id` 群を `layout="verbatim"` 移管）→ `WF-3-00b1`/`00b2`（`app_config_versions.schema_version=1/2` 併存、`schema_version=None` の manifest 解決は `EnvelopeSpec` プロンプトキーのみ限定、非プロンプト設定は常に `1` 固定、`triage_rubric`/`triage_geo_rescue_rubric` 分離、`schema_version=2 & five_slot` 限定の変数禁止、UI/API/`write_policy`/週次統治対応）→ **`WF-3-00b3`（v1 manifest のまま DB 移行コード先行配備）**。
2. **Stage 3-1（`s28` 3 ステップ小規模試験学習）**: `severity_axes`・`judgment_classify`・`pir_llm_judge` の 3 ステップ限定で `WF-G2` 通過候補を小規模 SFT し（評価は窓 A〜C と非重複の事前 dev 部分集合）、KB 配置を確定。
3. **Stage 3-2（`s28` 本学習：v1 編集凍結 → B1/B2 → dev 勝者選択 → 勝者 DB v2 登録 `WF-3-02c` → C 学習 → 窓 A `WF-V06`）**: `WF-3-01c` 開始時に v1 プロンプト編集を凍結し、`build_envelope()` から教師生成＋最終送信バイト一致 golden test。`B1`/`B2` 学習 → dev 窓勝者選択 → `WF-3-02c` で勝者ポリシーを DB `schema_version=2` 登録＆S 側 `trained_policy_shas` 算出 → `C` 学習 → 窓 A で `WF-V06` 評価（プローブは AUC のみ評価、閾値込みは `WF-V06b` へ分離、B-7）。
4. **Stage 3-3（プローブ再較正 → 特徴量表複合 PK 移行 `WF-3-04b` → v1 先行配備 `WF-3-04c` → `s28` 特徴量再生成 ~75 GPU 時間 & 全 9 ML 再学習 → 窓 B `WF-V06b`、B-4・R-3・R-4）**:
   - `scripts/archive/research/calibrate_probes.py` を復元・整備し、窓 A〜C と非重複の較正専用標本で **S 枠 5 プローブ・6 設問**（`thin_body_judge`, `pir_focus_claim_judge`, `org_identity_judge`［`event_logit`/`org_logit`］, `subject_harm_judge`, `claim_support_judge`。`assign_evidence_judge` は `gemma4:26b` 固定のため対象外）を再較正。
   - **`WF-3-04b` → `WF-3-04c`（v1 manifest 先行配備）** で `article_kinds` / `article_severity_axes` / `article_importance_v2` を複合 PK `(article_id, model)`・`ON CONFLICT (article_id, model)` 書込・`feature_models_allowlist` 優先順 1 記事 1 行読取へ移行（移行前後 v1 読取 100% 一致＋再処理時 1 行重複排除を固定）。これにより本番 `s27` 特徴量・旧 `ON CONFLICT` を一切壊さず `s28` 特徴量を併存再生成し、全 9 ML モデル再学習（`config/models/releases/<id>/`）→ 窓 B `WF-V06b`（S 枠 5 プローブ閾値込み＋`geo_rescue_model*.json` 含む全 9 ML 検証）。
5. **Stage 3-4（`s28` 実要約からの `n22` 教師生成・学習 → N 側 DB v2 ポリシー登録 `WF-3-06b` → 窓 C `WF-V07` 評価）**: `build_envelope()` から `n22`（カードなし / KB あり）を生成・学習し、`WF-3-06b` で N 側 DB 管理プロンプトを `schema_version=2` 登録＆N 側 `trained_policy_shas` を算出、窓 C で未変更 N 非劣性（標本数・許容幅明記、B-7）込みの評価。
6. **Stage 3-5（最終切替コード v1 先行配備＋復旧演習 `WF-3-08a3` → `release_manifest` のみ原子切替 `WF-3-08b` → 7 日監視 `WF-V08` → 旧資産 10 項目完全退役、B-5・B-6・R-3）**: `WF-3-08a3` で切替 API（および必要時バッチ順変更）を v1 manifest のまま配備して 24h 観測＆v2→v1 復旧演習を通過した後、`WF-3-08b` で manifest のみを原子切替。7 日監視合格後にのみ旧 5 方式・旧 `.j2`・Wave 0b 旧旗/旧経路・`RELEASE_MANIFEST_FORCE_V1`・v1 復旧 API・逆パーサ・不要旧モデル（`ollama rm`）を削除。

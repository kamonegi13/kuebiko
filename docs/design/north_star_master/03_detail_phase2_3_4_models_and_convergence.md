# Phase 2・3・4 詳細設計：ML 疎結合化・ステップ別 SFT 公平判定・骨格収束

> **上位文書**: [00_overview.md](00_overview.md)（v4・Opus Go 確定） / **唯一の現役タスク・期日 SSoT**: [04_master_worklist_by_phase.md](04_master_worklist_by_phase.md)
> **位置づけ**: 本書は Phase 2〜4 の**設計仕様と理由**を保持する（進捗・期日・現在本数の SSoT は `04_master_worklist_by_phase.md` および `config/runtime_flags.yaml`）。
> **核心原則**: Phase 2（`$0`）で **ML の 75h 鎖解体** と **非 SFT `gemma4:26b` vs 現行 SFT のステップ別公平対決** を完了してから、初めて Phase 3 の RunPod 課金有無と対象枠を決定する。

---

## 1. Phase 2 詳細設計：ML 疎結合化 & ステップ別 SFT 科学判定（`$0`）

### 1.1 P2-1：75h 再生成内訳実測 ＋ 中核 7 ML モデルの S 特徴量抜きアブレーション（A/B 共通前提）
SFT を継続する場合も非 SFT へ移行する場合も、モデル切替のたびに 75 時間の特徴量再生成が発生する密結合を先に解体する。

1. **75h 内訳の実測 (`scripts/profile_75h_regen_breakdown.py`)**:
   - `scripts/s_switch_retrain.py` の各工程（`event_kind`・`severity_axes`・`probes`［深刻さ C 9 問］・`pair_judge`・`article_summary` 再生成対象件数）ごとに、実対象記事数 × 実測平均処理時間（ms）を算出し、どの特徴量が何 GPU 時間（%）を占めているかを確定する。
2. **中核 7 ML の特徴量抜きアブレーション (`scripts/ablate_ml_s_features.py`)**:
   - 対象 7 モデル: `pair_judge_v3.json`, `detect_model.json`, `severity_s3_model.json`, `deep_dive_model.json`, `relation_model.json`, `geo_rescue_model_gemma4.json`, `assign_model.json`。
   - 各モデルについて、以下 3 条件を同一 CV / Holdout で比較：
     - **Arm 0（現行）**: S 由来特徴量すべて使用
     - **Arm 1（S 特徴量抜き）**: S 由来特徴量（`severity_axes`, `event_kind`, `article_summary` 由来特徴）を除去し、原文埋込・決定論・KB・非 SFT プローブのみで学習
     - **Arm 2（固定ベースモデル特徴量）**: 不可欠な特徴量（例: `event_kind` 0.79h/月）だけ非 SFT `gemma4:26b` 固定出力（モデル版＋プロンプトハッシュ保存）で供給
   - **判定規則**:
     - Arm 1 の AUC/F1 低下 **`<= 0.01`** → 当該 S 特徴量を **永久削除**（再生成コスト 0 化）。
     - `deep_dive_model` / `relation_model` が決定論スコアで AUC/相関差 `<= 0.01` → モデル自体を退役（`7 → 5 本` 達成）。
     - Arm 1 で `> 0.01` 低下する必須特徴量のみ Arm 2（固定モデル疎結合）または現行維持を確定。

### 1.2 P2-2：ステップ別公平比較（同条件・事前固定非劣性幅・VRAM 切替遅延込み）
- **評価対象**:
  - 区分 E（S 枠 10 ステップ：`article_summary`, `triage`, `triage_geo_rescue`, `judgment_classify`, `severity_axes`, `ioc_llm_verify`, `event_kind`, `pir_llm_judge`, `detect_claim_write`, `victim_record`）
  - 区分 F（推論 3 ステップ：`synthesis_analysis`, `ledger_ach_aux`, `synthesis_detect`）
  - 区分 D 暫定 5 ステップ＋`event_news`（本標本 `n>=30` で小標本 3-0 を再検証）
  - 区分 C 暫定 7 プローブの非劣性確認
- **公平比較 4 規約（`scripts/eval_base_vs_sft_matrix.py`）**:
  1. **完全同条件＋現行本番プロンプト参考腕**: 非 SFT `gemma4:26b` と現行 SFT（`s27det28c` / `n21b_sft`）の双方に同一の `v2_compiler` (`five_slot` + Compact Slot 4 + `local_kb`) と `format=schema`、`think=False` を与える。さらに現行 SFT が未学習書式で不利にならないよう、**現行 SFT × 現行本番プロンプト（v1/DB v3）の参考腕 1 本を併記** して公正性を担保する。
  2. **Disjoint Split 厳守**: [wf_wave3_splits.md](../../replay_prereg/wf_wave3_splits.md) の Split 1〜2（学習カットオフ `< 2026-12-01` と完全非重複）を使用。
  3. **事前固定の非劣性幅**:
     - 定量分類/抽出: F1/AUC 差 **`>= -0.015`** かつ JSON 破損率 **`<= 0.5%`** かつ 決定論関門違反率悪化 **`<= +1.0pp`**
     - 散文/要約: Opus 盲検（`n>=30`、両順採点）で勝率 **`>= 45%`** かつ 重大事実誤り **`0 件`**
     - 遅延: P50 遅延増加 **`<= +15%`**
  4. **VRAM 常駐・モデル入替遅延の実測**:
     - MacBook Pro 128GB 上で「非 SFT `gemma4:26b` ＋ N 枠 SFT（2 本常駐）」vs「S 枠 SFT ＋ N 枠 SFT（2 本常駐）」vs「3 本混在（入替発生）」の実測スワップ遅延（`load_ms`）を計測し、**1 ステップ単独の精度だけでなくシステム全体の常駐構成として最適解を決定**する。
- **成果物**: `data/eval/phase2_model_decision/decision_sheet.md`（全ステップ別の「SFT 更新［P3-A］vs 非 SFT 切替［P3-B］vs 現行維持」最終判定表 → 利用者承認）。

---

## 2. Phase 3 詳細設計：ステップ別モデル更新 & 対称 Canary 契約

### 2.1 P3-A：SFT 維持・更新経路（優位立証ステップのみ、RunPod 課金は承認制）
- **N 枠（`n22` + 拡充 DPO、優位立証時）**:
  - 教師カットオフ `< 2026-12-01` 厳守、`exclude_local=True`、`five_slot` + `inline` KB + `spotlight` 3 段共通プレフィックス。
  - **正規化アクター履歴統合**: `src/graph/same_actor_context.py`（`VerifiedGraphEdge`: `EDGE_SAME_ACTOR` のみ、精度 96.7%、最大 8 本/`<=250 tok`）を `synthesis_narrative` の Slot 2 へ注入し、**負例（空または無関係履歴でも繋がない例）約 20%** を同梱。`src/synthesis/grounded/pattern_gates.py`・`overall_gates.py` の `grounding_violation` のみ `graph_edges` を許容し、`wording_violation`（経路語・頻度語）は一切緩めない。
  - **拡充 DPO**: `n22` on-policy 出力から `translate` / `title_translate` / `event_news` / `discrepancy_check` の選好ペアで DPO（RunPod H200 `~$10–15`）、マージは **`--quantize int8` 固定**。
- **S 枠（`s28`、P2-2 で非 SFT に対し明確優位が立証された場合のみ）**:
  - [06](../workflow_prompt_optimization/06_wave3_sft_overview_design.md) / [07](../workflow_prompt_optimization/07_wave3_sft_detailed_design.md) 準拠で `s28_mini_r2`（多課題正則化・`judgment` 過学習解消・限定 Opus KB 金 110 件、~$3）で合格確認後、`s28` フル学習（`title_ja` 撤去・`dedup_cluster_judge` 退役・`--quantize int8`、~$25–30）。
  - 特徴量再生成が残る場合のみ `scripts/regen_wave3_features.py`（複合 PK `(article_id, feature_step, model_tag, prompt_schema_ver)` 冪等・3 時間チャンク × `prod_pause.sh`・DLQ 分離）で安全実行。

### 2.2 P3-B：非 SFT 採用経路（P2-2 で非劣性合格ステップ）
- `POST /api/v1/model-tiers`（ローカル専用）で対象ティアまたはステップを `gemma4:26b` へ切替、`release_manifest.json`（`schema_version=2`）と原子連動させる。
- 切り替えたステップの SFT 教師生成・再学習パイプラインを退役対象としてマーク。

### 2.3 P3-C：P3-A / P3-B 共通 48–72h Canary & 自動ロールバック契約
SFT 更新（P3-A）・非 SFT 切替（P3-B）の **双方に完全に同一の 5 KPI ゲート（`scripts/check_model_canary.py`）** を適用し、**1 項目でも赤信号なら即座に `POST /api/v1/config-history/model_tiers/revert` で 1 コマンド復帰**する：

| Canary KPI | 緑（昇格確定） | 赤（即時ロールバック） |
|---|---|---|
| JSON 構造化出力失敗率 | `< 0.5%` | `>= 1.5%` または 連続 5 件失敗 |
| ステップ別プリフィル/合計遅延 P50 | 切替前比 `<= +10%` | 任意主要ステップで `> +25%`（VRAM スワップ悪化含む） |
| 判定クラス分布ドリフト（`intent=unknown` 等） | 過去 14 日平均比 `+-10pp` 以内 | `> +-15pp` の偏り |
| `#alert` / `#japan-watch` 重大誤報 | `0 件` | 委託先混入・創作による重大誤報 `>= 1 件` |
| `local:` KB 漏れ / 未展開 `{{}}` | **`0 件`** | **`>= 1 件`（即停止）** |

- **黄信号帯（緑と赤の中間：例 JSON 失敗率 `0.5〜1.5%`・遅延 `+10〜+25%`・ドリフト `10〜15pp`）の扱い**: 即ロールバックせず **観測窓を +48h 延長して原因調査** し、延長後も緑基準へ解消しなければ赤扱いとしてロールバックする。
- **Canary 中の ML 特徴量供給（不一致防止）**: `P3-05`〜`P3-06` の Canary 観測期間中は、残存 ML が依存する特徴量ステップ（`event_kind`・`severity_axes` 等）だけ `step:` 上書きで旧モデルからの供給を維持し、`P3-07` の再学習済み ML と **原子的に同時切替** する（Canary 中の `pair_judge_v3` 型不一致を防止）。
- **特徴量再生成の発動条件（`P3-07`）**: S 枠を SFT へ更新した場合だけでなく、**非 SFT 切替を含め「残存 ML が依存する S 由来特徴量（`event_kind`・`severity_axes` 等）の供給元モデルが変わった場合すべて」** に冪等チャンク再生成＋残存 ML 再学習を実行する。
- **全ステップ現行維持時（切替 0 件）**: `P3-05`〜`P3-07` は `N/A` 完了として Phase 4 へ直行可能。
- 昇格確定後、`docs/llm_stack_history.md` 更新＋1 世代前を超える旧 Ollama モデルを `ollama rm`（現行＋1 世代前のみ保持）。

---

## 3. Phase 4 詳細設計：骨格収束（L1・L2・死分岐完全焼却・二重ストア吸収）

### 3.1 P4-1：L1 `article_victims` C1〜C12 段階切替（※DDL・shadow 書込は Phase 1 `P1-12a` で前倒し配備済）
*(※`article_victims` テーブル DDL は以下仕様で Phase 1 `P1-12a` にて先行作成・`data_registry.yaml`/`fill_rate_audit.py` 登録済とする。)*
   ```sql
   CREATE TABLE IF NOT EXISTS article_victims (
       article_id         TEXT NOT NULL,
       row_idx            INTEGER NOT NULL,
       name               TEXT NOT NULL,
       role               TEXT NOT NULL,  -- subject | supplier | customer | other
       impact             TEXT NOT NULL,
       confirmation       TEXT NOT NULL,
       count_expr         TEXT,
       count_scope        TEXT NOT NULL,
       size               TEXT NOT NULL,
       access_confirmed   INTEGER NOT NULL,
       country_llm        TEXT,
       country_resolved   TEXT,
       sector_llm         TEXT,
       sector_resolved    TEXT,
       kb_entity_id       TEXT,
       is_critical_infra  INTEGER NOT NULL DEFAULT 0,
       resolution_source  TEXT NOT NULL,  -- article | kb_exact | kb_nta | none
       created_at         TEXT NOT NULL,
       PRIMARY KEY (article_id, row_idx)
   );
   CREATE INDEX IF NOT EXISTS idx_article_victims_role ON article_victims(article_id, role);
   CREATE INDEX IF NOT EXISTS idx_article_victims_kb ON article_victims(kb_entity_id);
   ```
2. **消費者 C1〜C12 の段階切替（shadow 比較 → 確定）**:
   - 波 1（速報・重要度）: C1 (`jp_urgent_alert`)・C2 (`V2.alert`)・C4 (`japan_relation`)・C5 (`stated_victim_count`)・C6 (`victim_country`)・C7 (`jp_ci_board` / `victim_sector`)。
   - **独立安全網昇格条件 (`ALERT_DEMOTION_V2` / L1 `article_victims`)**: 旧 `SUBJECT_HARM_GATE` は実被害 2/2 誤降格のため 2027-01-01 に先行撤去済。後継の C1 + `ALERT_DEMOTION_V2` 昇格条件は、(a) 直近観測の E1 誤報抑止、(b) **重大実被害の誤降格 0 件** (抽出欠損 `victim_orgs=[]` / `country=None` / 匿名被害 / 海外子会社でも `KEEP_ALERT`)、(c) **`article_victims.role` の独立正解率検査** (標本不足時は昇格期日を延長) とする。
   - 波 2（同一性・台帳・STIX）: C8 (`dedup` 主題行照合)・C9 (`alert_dedup`)・C10 (`assessment` 強い錨)・C11 (`eventnews` 結合)・C12 (`geocoder` / STIX relationship を `role` から生成＋TLP/有効期限付与)。

### 3.2 P4-2：L2 同一性単一エンジン統合
- 入口 `dedup`・毎時 `eventnews/hourly.py`・事象統合 `one_path_live` がすべて既存 **`org_identity_pairs` / `pair_probes_v2`**（未使用の `org_identity_cache` / `event_pair_cache` は二重管理回避のため YAGNI 廃止）と単一 `identity_decide`（**既存 `pair_judge_v3.json`［追加学習なし・`$0` 維持］**＋L1 `role="subject"` 正規化組織 ID 錨、CVE は候補のみ）を共有する構造へ収束。
- 用途別閾値（重複通知抑止＝高適合 / 事象統合＝バランス）を維持。
- `config/models/pair_model.json` の呼出元をゼロ化して退役。
- Phase 0-① O3 監査結果に応じ、`dedup I-4` と `event_identity_reading_v3`（誤群化率 `>5%` だった場合のみ）を本統合へ合流。
- **3 値関係分類の先行定義 (2027-01-01 追記)**: 旧 `EVENTNEWS_ISOLATED_MEMBER` 撤去を受け、`P4-04` 単一エンジン統合前に事象ペア関係を **`same_incident` (同一事象・統合対象) / `related_campaign` (関連キャンペーン・リンクのみ) / `unrelated` (無関係)** の 3 値分類で設計固定する。

### 3.3 P4-3：残余引き算の完遂（North Star 副指標の最終達成）
1. **残余 `final` 二値死分岐の焼却（`final_binary_toggles.txt` → 安全スイッチ ~5 本）** ＋ 名指し不要パラメータ削減（14 本以上）＋ 実験 `off` 旗整理 ＋ 期日到来旗（SSoT: `config/runtime_flags.yaml`）の段階判定（採用・不採用ともに同 PR で分岐撤去） → **実行時フラグ `<= 58 本`** 達成。
2. **旧知識テーブル `geo_orgs` / `geo_cities` / `geo_admin1` の `local_kb` 吸収**: 読み取り専用の同等性ゲート合格・`P4-02b` 判定後に全読取箇所を `kb_entities` / `kb_aliases` へ切替・`kb_health.py` 更新 → DDL/シード撤去・安定確認・`pg_dump`＋復元試験後に旧 `geo_*` 3 表＋参照 0 確認済の空/旧シャドウ表を削除 → **PG テーブル現実目標 `<= 78 表`（旧シャドウ追加整理時 `69〜72 表`）** 達成。
3. **UI 週次 15 分導線 & 海外軍事×CTI 並列ビュー完遂**（`c902da29` 実装済）および **CSP 強制化 (`P4-09`)**。
4. **`#1 ledger_semantic_grounding` の最終採否判定**: Phase 4 収束後の O4 盲検結果を見て不要ならクローズ、必要なら独立案件化。

### 3.3b P4-10：L1 IOC 単一キュレーション関門 & STIX 2.1 一本化（契約 #1・O5 ④ 達成）
全コード・実 DB 監査＋Opus 第三者監査（M1〜M10）により、IOC 誤抽出の主因が ① `summary.iocs` による `ioc_llm_verify` DROP 上書き復活、② `s27det28c` 自身の誤 KEEP（DB ルブリック v1 に被害ドメイン/共有エンドポイント規則が欠落）、③ 構文検証バグ（多ドットファイル名・非実在 TLD・`_DOMAIN_RE` 末尾誤切断）、④ `_HOSTING_CUE` の過大発火（24.5%）、⑤ `facts_from_db()` の生本文再抽出による STIX split-brain にあることが確定した。新フラグ 0・新表 0 の 3 段配備（Wave 1〜3）で単一所有権へ収斂する：

1. **Wave 1（構文 SSoT・型直結 STIX・審査済マーカー・決定論履歴浄化）**:
   - **構文検証 SSoT (`src/cti/ioc_extractor.py`, `src/pipeline/persistence.py`)**:
     - `looks_like_filename()` の `count(".") != 1` 制限を外し、多ドットファイル名（`PhotoCache_v1.4.2.59.exe`, `mh-vendors-1.a9062d7.js`, `*.nls`, `*.pkg`, `*.service`, `*.pl`）を末尾拡張子で遮断。
     - 実在 IANA TLD ＋ 特殊許可リスト（`.onion`/`.i2p`/`.bit`/`.bazar`/Punycode `xn--`）の単一判定 `is_valid_domain_tld()` を `_classify_ioc_type()` と共用し、`.solidity`/`.NLS`/`.core`/`.hlp`/`.kls`/`.lock` 等の非 TLD を決定論で排除。DNS ラベルの `_` は C2/DNS トンネリング保護のため保持する。実在 TLD と衝突する拡張子（`.sh`/`.py`/`.zip`/`.app` 等）は明白なファイル名以外を LLM 審査へ委ねる。
     - `_DOMAIN_RE` の末尾境界 `\b` を負の先読みへ改め、`bsh.com.bh → bsh.com` / `vizagcitypolice.gov.in → .gov` 型の誤切断を防止する。`extract_iocs()` 自体は純粋構文抽出のまま維持し、`src/tools/identifier_match.py`（`G-0131-A`）への非干渉を 30 日本文差分で確認する。
   - **STIX SSoT と審査済マーカー (`articles.ioc_curation_ver`, `src/cti/stix/facts.py`, `src/cti/stix_from_briefing.py`)**:
     - 既存 `articles` 表に `ioc_curation_ver` 列（`SMALLINT NOT NULL DEFAULT 0`、新表 0）を追加。`facts_from_db()` は `ioc_curation_ver >= 1` なら `article_entities` の `ioc_*` のみから生成し（審査結果 0 件でも空出力＝DROP 復活ゼロ）、`ioc_curation_ver == 0` の旧記事のみ従来フォールバック＋決定論フィルタ適用とする。TTP / CVE は `ioc_*` 廃止の影響を受けないよう回帰テストで固定する。
     - `briefing_to_stix_bytes` は文字列からの `extract_iocs()` 再分類 (`_reclassify`) を廃止し、型付きキュレーション結果から直接 STIX を生成する（33 TLD 外ドメインの欠落解消）。`incidents[*].iocs` にも同一の構文・出典フィルタを通す。
   - **決定論履歴浄化（`P4-03` 前提）**: 非実在 TLD・多ドットファイル名など決定論確定の汚染行のみをバックアップ退避・承認の上で削除する。
2. **Wave 2（単一キュレーション関門・本文実在チェック・`_HOSTING_CUE` 近傍精密化）**:
   - `curate_article_iocs()` を確立し、`extract_iocs(body)`（URL 許可集合は `body` のみ＝2026-06-16 R-B 厳守）＋ `link_text` 非 URL ＋ `summary.iocs`（defang 後の値が `body + link_text` に実在することを決定論で必須化）を先に統合・`is_source_reference` 適用してから `verify_iocs_with_llm` に 1 回だけ通す。**CVE は現行契約どおり本関門から分離**する。
   - `is_victim_own_host` は `persisted_entities()` 済の `victim_orgs`（複数受領可・`article_victims` 移行互換）に対して適用し、`_HOSTING_CUE` は対象ドメイン近傍文脈＋否定文除外へ精密化する（`dearfoams.com`/`westkiss.com`/`khaleejtimes.com`/`sabis.net` 保護、`pittohio.com`/`towaelex.co.jp`/`data.entouch.jp` 除外を固定テスト）。
   - **縮退契約（契約 #8）**: `enrich.enabled=False` / verifier 例外時は「本文実在の決定論抽出分のみ残し、`summary.iocs` 単独分は落とし、`degraded` ログを残す」。入口 DROP は監査ログ（値・型・段階・理由・ルブリック版）を `P4-08` 完了まで保持する。
3. **Wave 3（ルブリック v2 明文化・3 モデル再生検証・切戻し手順）**:
   - `ioc_llm_verifier_rubric` v2 に「被害組織自身の正規公式ドメイン DROP（改ざん・水飲み場・スキマー設置時は KEEP）」「正規共有基盤の単独エンドポイント／公開 RPC DROP（`*.workers.dev` 等の攻撃者テナントは維持）」「CVE 羅列規則」を明記し、実機 `s27det28c` / `s26r` / `gemma4:26b` の 3 モデルで再生合格後に DB 適用する。
   - **ロールバック順序（契約 #9）**: 異常時は ① `POST /api/v1/config-history/ioc_llm_verifier_rubric/revert` (`{"version": 1}`) → ② 必要に応じ Wave 2 を `git revert` + `scripts/deploy_app.sh` の順で復帰する。`summarizer.j2` は変更しない。

### 3.4 課題 × 現行本番防御策 台帳 (2027-01-01 同期)

| 課題クラス | 稼働中防御策 (Active) | 移行期・次段防御策 (Shadow / Planned) |
|---|---|---|
| **E1 日本 `#alert` 誤報** | `triage` ルーブリック + `law_enforcement_gate` + `denied_body_grounding` | `ALERT_DEMOTION_V2` (shadow → `01-08` 中間確認 / `01-31` 打切り) + `DENIED_DETERMINISTIC_FILL` (`01-17`) |
| **事象時刻 年欠落** | `resolve_missing_year_event_date` + `apply_source_rule_event_date` + `EVENT_TS_EXPR` | なし (抽出時決定論で完結) |
| **台帳 捏造識別子** | `CLAIM_SUPPORT_PROBE` + `excerpt_is_supported` | `LEDGER_IDENTIFIER_CHECK` (一次テキスト 3 層接地、第 2 波以降標本のみで `01-08` 中間確認 / `01-31` 打切り) |
| **台帳 弱規則ノイズ・押し出し** | `dormant` 弱割当禁止 + `assigned_article_ids` 再評価復帰 + 強優先読み出し + 弱→強昇格 + `build_estimate_stateful` `_apply_assign_gate` + `StrongAnchorRun` + `weak_at` | `P4-01a`: `active` 99 件の弱規則延命問題は事前点検後に処置確定 |
| **EventNews 異事象混入** | `pair_judge_v3` + `eventnews_merge_undo` + `v8_gate` | `P4-04`: 3 値関係分類 (`same_incident` / `related_campaign` / `unrelated`) |
| **EventNews 暫定値更新** | `EVENTNEWS_COUNT_SUPERSEDE` + `v8_gate` | なし (生成後書換えを廃止) |
| **翻訳エコー誤弾き** | `is_tag_line` 常時統合 + `retainable_head_kind` + `TRANSLATE_FIDELITY_GATE=ident` | なし |
| **IOC ノイズ・被害ドメイン混入・STIX 分裂** | `ioc_extractor` + `ioc_llm_verify` (`s27det28c`) + `ioc_source_filter` + `ioc_noise_filter` + `ioc_victim_filter` (`KB_VICTIM_DOMAIN_FILTER=1`) | `P4-10a` (Wave 1〜3: 構文 SSoT＋`ioc_curation_ver`＋型直結 STIX＋単一キュレーション関門＋ルブリック v2) → `G-P410b` (O5 ④ IOC 誤抽出 `<= 3%` 封印盲検) |

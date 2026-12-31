# kuebiko 全体棚卸し・統合スコープ & 整合性監査（Wave 3 SFT 着手前ゲート）

> **目的**: `coherence_1227`・`local_kb_world_knowledge`・`workflow_prompt_optimization` の 3 計画だけでなく、過去数か月の増築で棚上げ・半完成になっている全課題（GraphRAG・`per_org_record`・`structure_redesign_1212`・`s27_structural_gates`・`holistic_redesign_1225`・`feature_consolidation`・`open_decisions.md` 22 件・非 final 旗 48 本）をすべて棚卸しし、**「全体が矛盾なく融合する To-Be 像」と「Wave 3 SFT (`s28`/`n22`) の適正スコープ境界」** を確定する。
> **作成日**: 2026-12-31

---

## 1. 全体棚卸し：増築で生じた 6 つの構造断層（棚上げ課題の全量マップ）

リポジトリ内の全設計文書・[open_decisions.md](../open_decisions.md)（22 件）・[runtime_flags.yaml](../../config/runtime_flags.yaml)（非 final 48 本：shadow 29 / judging 6 / off 13）・`data/eval/plan_ledger/plan.yaml` を突合した結果、未解決課題は **歴史的なプロジェクト名ではなく、パイプラインの 6 つの構造断層** に整理できる。

### 断層 1: L1「記事の記録（誰の値か）」断層 — `per_org_record` × `local_kb` × `severity_axes`
- **現状の歪み**:
  - [per_org_record.md](per_org_record.md) / [structure_redesign_1212.md](structure_redesign_1212.md) が特定した根本病理（`victim_orgs[]` と `severity_axes` に「どの組織についての値か」の鍵がない → 委託先と主題組織が混ざる E1〜E5）に対し、`Step.VICTIM_RECORD` は `s27` で学習済（339 行）・`src/cti/victim_record.py` も実装済だが、**DB テーブル `article_victims` と下流消費者 C1〜C12（alert / 重要度 v2 / 重複 / 台帳 / STIX）が未接続のまま棚上げ**。
  - 一方、直近配備した [local_kb_world_knowledge](local_kb_world_knowledge/README.md) Stage 1 は「組織名 → 国・業種・重要インフラ」を決定論解決するが、現状はフラットな `victim_orgs[]` に対して適用している。
- **あるべき融合像**:
  - **`per_org_record`（誰が `subject` / `supplier` / `customer` で、各自の被害・件数は何か）** と **`local_kb`（各組織の正規名・国・業種・重要インフラ属性の決定論解決）** は本来 **同じ L1 `ArticleRecord` の表裏**。`victim_record` が組織別行と `role=subject` を出し、`local_kb` が各行の `country`/`sector`/`is_critical_infra` を補完・正規化すれば、E1〜E5（委託先混入・国/業種の取り違え）が構造的に消える。
- **SFT 依存性**: **中〜高**。`s27` の `victim_record` 出力をそのまま使えるなら `s28` は `verbatim` 維持で済むが、もし `victim_record` 自体のスキーマ変更や `five_slot`+KB 化を行うなら `s28` 学習前に決める必要がある。

### 断層 2: L2「同一性判定の分散」断層 — `one_path` × `dedup` × `pair_judge_v3` × `assignment`
- **現状の歪み**:
  - [structure_redesign_1212.md](structure_redesign_1212.md) §1.2 のとおり、「同じ事象か」の判定が 4 系統（毎時 `eventnews/hourly.py`・統合 `one_path_live`・重複抑止 `dedup_v2`/`pair_probe`・台帳 `assessment/assignment`）に分散したまま。
  - `open_decisions.md` の `event_identity_reading_v3`・`dedup I-4`・`eventnews_field_embed_candidates` もここに属する。
  - 一方、入口の `dedup_cluster_judge`（題名のみ重複判定）は `DEDUP_CLUSTER_SKIP=0` で本番停止済。
- **あるべき融合像**:
  - `identity_decide.decide` + 単一記録表へ段階収束し、強い錨には L1 `victim_record` の `role=subject` 行のみを使う。
- **SFT 依存性**: **低（ほぼ独立）**。判定器は ML (`pair_judge_v3.json`)・プローブ・決定論ルールであり、`s28` 重みへ影響するのは「入口廃止済 `dedup_cluster_judge` を `s28` 教師から退役させるか」のみ。

### 断層 3: L3「知識グラフ / GraphRAG」断層 — `same_actor` 線 × `synthesis` × `assistant_chat`
- **過去の厳密実測で確定済みの事実**（[graphrag_e1_e2_result_2026_11_02.md](../../data/eval/graphrag_e1_e2_result_2026_11_02.md)）:
  - **Spotlight・事象ニュースへの線注入**: バイアス除去後の両順再採点（E1）で **効果ゼロ（8/15 vs 8/15, p=0.86）** → **採用しない確定済**（`SPOTLIGHT_GRAPH_CONTEXT` 削除済）。
  - **線の精度（E2）**: 文章へ渡してよい精度（`>=0.90`・Wilson 下限 `>=0.80`）を満たすのは **`same_actor`（58/60 = 96.7%, 下限 88.6%）のみ**。`incident`（89.2%, 下限 75.3%）は画面表示限定、`lineage`（59.1%）は利用不可。
  - **唯一効果が残った書き手タスク**: **状況総括 (`synthesis_narrative`) への `same_actor` 線注入**（両順符号検定 **25:5, p=0.0003**、型①帰属誤り **0 件**）。
  - **未着手領域**: **分析チャット (`assistant_chat`) の多段グラフ探索ツール**（文献上 GraphRAG が最も効く領域、非 SFT `gemma4:26b`）。
- **あるべき融合像**:
  - `n22` の `synthesis_narrative`（`render_patterns` / `overall_assessment`）の `five_slot` Slot 2 に **`DataBlock(label="## 同一アクター関連履歴")`（`same_actor` 線のみ）** を統合し、KB 事実カード（静的組織属性）＋ GraphRAG `same_actor` 線（動的キャンペーン履歴）を重複なく補完させる。
  - 分析チャットには `get_actor_graph_neighborhood` ツールを追加（非 SFT のため `s28`/`n22` と完全独立）。
- **SFT 依存性**: **S 枠 (`s28`) = 0 影響 / N 枠 (`n22`) = 直結**（`n22` 学習前に `synthesis_narrative` の Slot 2 設計へ組み込めば `n22` 再学習 1 回で完結）。

### 断層 4: L1/L4「下流構造ゲート & S/N スキーマ残件」断層 — `s27_structural_gates` × `holistic_redesign_1225`
- **現状の歪み**:
  1. [s27_structural_gates_design_1225.md](s27_structural_gates_design_1225.md) の **4 旗が実装済のまま `state: off` で塩漬け**：`CI_POSTURE_SIGNAL_V2` / `IMPORTANCE_RECOVERY_SUMMARY_V2` / `VULN_SUBJECT_SCOPE_V2` / `DETECT_NONCLAIM_GATE`（すべて既存の `article_scope` + `summary` を使う `$0` 改善）。
  2. [s27det28c_cutover_and_weakness_plan_1225.md](../handoff/s27det28c_cutover_and_weakness_plan_1225.md) の **`s28` 送り 4 件**：
     - `article_summary` から **`title_ja` 撤去**（`TITLE_TRANSLATE_VIA_N=all` 本番安定済）
     - `dedup_cluster_judge` 整理（`DEDUP_CLUSTER_SKIP=0`）
     - `geo_rescue` `qc`/`qd` 弱点診断（質問文改善 `$0` が先、足りなければ `s28` logprob 教師追加）
     - `detect_claim.skip_reason` 整理（Wave 2 で `skip_reason` が 8/24 件の真の重複開設を止める実益を確認済 → 撤去せず活かす＋非主張のみ `DETECT_NONCLAIM_GATE` で前段分離）
  3. [kuebiko_holistic_pipeline_redesign_1225.md](kuebiko_holistic_pipeline_redesign_1225.md) の **`n22` DPO 拡充**（`translate` / `title_translate` / `event_news` / `discrepancy_check` の on-policy DPO）。
- **SFT 依存性**: `s27_structural_gates` 4 旗は SFT 非依存（`$0`）。一方、`title_ja` 撤去・`dedup` 整理・`geo_rescue` 教師・`n22` DPO は **`s28`/`n22` 学習構成に直結**。

### 断層 5: 運用負債断層 — 非 final 旗 48 本 & `open_decisions.md` 22 件 & `feature_consolidation` 残件
- **現状の歪み**:
  - `config/runtime_flags.yaml` に **48 本の非 final 旗**（`shadow` 29・`judging` 6・`off` 13）。うち `EVENTNEWS_STALE_REGEN`（超過）、`HOST_WAIT` (01-05)、`HEALTH_FINDINGS`/`SUBJECT_HARM_GATE` (01-11)、`PIR_FOCUS_CLAIM_GATE` 等 (01-15) が直近に迫る。
  - `open_decisions.md` 22 件のうち少なくとも 6〜8 件は **陳腐化・上位互換済**（`thin_body_s`, `cnru_translate`, `geo_leadlag`, `O3-ALERT-REPLAY` 期限 12-28 超過, `intelligence_requirements_layering` 保留, `pir_brief_design` 現行安定等）。
  - `feature_consolidation_1218` の残り（`scripts/archive`・`docs` 整理・兆候の Discord 1 行表示）は未着手。
- **SFT 依存性**: **0（完全独立）**。ただし `off` 旗や陳腐化判断を放置すると、`s28`/`n22` 切替時に「どれが現役仕様か」が曖昧になり事故を招く（今回の `judgment_classifier` 旧テンプレート誤参照と同型）。

### 断層 6: Wave 3 プロンプト共通基盤 & SFT 学習基盤（[06](workflow_prompt_optimization/06_wave3_sft_overview_design.md) / [07](workflow_prompt_optimization/07_wave3_sft_detailed_design.md)）
- **現状**: Opus 最終レビュー `Go` 済の D-1〜D-6 修正設計（`v2_compiler.py`・DB キー整合・48-spec `{{}}` ゼロ化・Compact Slot 4・`eval_wave3_sft.py`・多課題正則化 `s28_mini_r2`）。
- **位置づけ**: 断層 1〜4 のうち SFT に載せる全要件を受け止める **共通の器（Single Policy SSoT + 5-Slot + `release_manifest` 原子切替）**。

---

## 2. 全課題の融合関係（相互作用マトリクス）

バラバラに実装すると衝突・二度手間になる組み合わせを明示する：

| 組み合わせ | 放置した場合の衝突・二度手間 | 統合設計での解決 |
|---|---|---|
| **`per_org_record` × `local_kb`** | `local_kb` がフラット `victim_orgs[]` の全組織（委託先含む）を解決してしまい、主題組織以外の国・業種が混入する。後で `victim_record` に繋ぎ直すと `s28` 再学習や特徴量再生成が再発。 | **L1 統一契約**: `victim_record` が組織ごとの `role (subject/supplier/customer/other)` を持ち、`local_kb` が各行の `country/sector/is_critical_infra` を決定論解決。KB 事実カードも `subject` 優先でソート。 |
| **`GraphRAG (same_actor)` × `local_kb` × `synthesis_narrative`** | `n22` 学習後に GraphRAG `same_actor` 線を足すと、未学習のブロック形式で根拠帰属誤り・再学習が発生。 | **`n22` の `five_slot` Slot 2 へ同時設計**: 静的組織属性は `kb_fact_card (inline)`、動的アクター過去活動は `DataBlock(label="## 同一アクター関連履歴")`（`same_actor` 線のみ）として役割分離して 1 回で `n22` 学習。 |
| **`title_ja` 撤去 × `summarizer_rubric` 圧縮 (B1/B2)** | `s28` で `summarizer` を再学習した直後に `title_ja` を抜くと、`s28` + 75h 特徴量 + 9 ML をやり直す羽目になる。 | **`s28` B1/B2 教師生成 (`WF-3-01c`) に `title_ja` 撤去を同時適用**（`TITLE_TRANSLATE_VIA_N=all` 本番安定済）。 |
| **`s27_structural_gates` 4 旗 × `detect_claim` / `importance_v2`** | `s28` 特徴量再生成 (~75h) と 9 ML 再学習の後に `IMPORTANCE_RECOVERY_SUMMARY_V2` や `DETECT_NONCLAIM_GATE` を有効化すると、`RULE_VERSION` や `detect` 入力分布がズレる。 | **75h 特徴量再生成・9 ML 再学習の前に `$0` 評価で 4 旗の採否を確定**（採用分を反映した状態で 9 ML を 1 回だけ再学習）。 |
| **非 final 旗 48 本 / `open_decisions` × `v2_compiler`** | 旧コード・旧旗が生きていると、`v2_compiler` や `release_manifest` 切替時に対象外キーや旧テンプレートを誤参照する（今回 `judgment_classifier` で実発症）。 | **Phase 3A 着手と並行して `off` 旗・期限超過/陳腐化 `open_decisions` を棚卸し整理**し、現行仕様の単一 SSoT を確立。 |

---

## 3. 提案する 3 リング・スコープ境界（過小も過大も避ける最適解）

「全部載せて永遠に出荷できない巨大モノリス」と「外しすぎて 75 GPU 時間＋`$60` を二度払いする分割ミス」の双方を避けるため、スコープを **3 つのリング** に厳格分離する：

### Ring 0: SFT 前に `$0` で片付ける「土台整備 & 即効ゲート確定」（RunPod 0・約 1〜2 日）
1. **共通プロンプト基盤のバグ根治 (`W3-D1` / `W3-D2`)**: `v2_compiler.py`・DB `config_key` 整合・全 48 spec `{{}}` ゼロ化・Compact Slot 4・`eval_wave3_sft.py`（これ自体は全リング共通の必須土台）。
2. **`s27_structural_gates` 4 旗（実装済・`state: off`）の `$0` 層化評価 & 採否確定**: `CI_POSTURE_SIGNAL_V2`, `IMPORTANCE_RECOVERY_SUMMARY_V2`, `VULN_SUBJECT_SCOPE_V2`, `DETECT_NONCLAIM_GATE` を過去ホールドアウトで評価し、採用/削除を確定（75h 特徴量・9 ML 再学習前の前提を固める）。
3. **`geo_rescue` `qc`/`qd` の `$0` 失敗分析**（429 行 replay 精査 → 質問文修正で済むか `s28` 教師追加が要るかを判定）。
4. **陳腐化 `open_decisions.md` & 期限超過旗の掃除**: 期限超過・上位互換済案件を明示クローズし、現役仕様をクリーン化。
5. **（独立即効）`assistant_chat` 向け GraphRAG ツール設計・実装**: 非 SFT `gemma4:26b` 用なので SFT を待たず即価値を出せる。

### Ring 1: Wave 3 SFT（`s28` → 75h 特徴量/9 ML → `n22`）に「1 回で束ねる」確定スコープ
- **S 枠 (`s28`) 同梱項目**:
  1. `workflow_prompt_optimization` `five_slot` + Compact Slot 4（9 S タスク）＋ `local_kb` Stage 2 `inline` KB（`axes` / `judgment` / `pir`＋限定 Opus KB 再教師 110 件）
  2. **`article_summary` から `title_ja` 撤去**（`TITLE_TRANSLATE_VIA_N=all` 前提で S 枠を純粋抽出へ特化）
  3. **`dedup_cluster_judge` の扱い確定**（`DEDUP_CLUSTER_SKIP=0` で入口廃止済 → 維持不要なら `s28` 教師から退役）
  4. **`per_org_record` (`Step.VICTIM_RECORD`) の位置づけ確定**:
     - **選択肢 1-A（推奨・段階安全）**: `s28` では `Step.VICTIM_RECORD` を現行 v5 スキーマで維持（＋必要なら `five_slot` 化のみ検討）し、**下流消費者 C1〜C12 への接続（`article_victims` 表＋`local_kb` 組織別解決融合）は `s28` と並行/直後にモデル非依存コードとして段階切替**する（`s27` 時点で既に学習済のため、消費側実装を理由に `s28` 全体を長期ブロックしない）。
     - **選択肢 1-B（完全先行）**: 先に `per_org_record` 下流 C1〜C12＋`local_kb` 融合を全実装・評価し、スキーマ改修が必要と判明したらそれを `s28` 教師へ反映してから `s28` を学習する（二度手間リスクは 0 だが、`s28` 着手が 1〜2 週後ろ倒しになる）。
  5. **（Ring 0 診断次第）`geo_rescue` `qc`/`qd` の層化 logprob 教師追加**
- **N 枠 (`n22`) 同梱項目**:
  1. `workflow_prompt_optimization` `five_slot` + `inline` KB（`event_news` / `synthesis` / `spotlight` 3 段共通プレフィックス / `discrepancy_check` / `deep_dive`）
  2. **GraphRAG `same_actor` 線（E1 25:5 勝・E2 精度 96.7%）の `synthesis_narrative` Slot 2 統合**（`render_patterns` / `overall_assessment` へ本番コード実装＋教師反映を `n22` で 1 回完結）
  3. **`n22` SFT 後の拡充 DPO パック**（`translate` / `title_translate` / `event_news` / `discrepancy_check`）

### Ring 2: 意図的に Wave 3 SFT の外へ分離（独立トラック・期限順）
- **L2 同一性判定の 1 経路完全統一**（`eventnews/hourly.py` 統合・`event_identity_reading_v3`・`dedup I-4`）: 決定論/ML であり SFT 重み非依存。`s28` 後の `pair_judge_v3` 再学習と合流させれば無駄がない。
- **`coherence_1227` 観察待ち shadow 旗群**（`01-11` / `01-15` / `01-31` 期日）: 観察期間満了時に個別判定。
- **`ledger_semantic_grounding` / 台帳データ掃除 / `feature_consolidation` の docs・scripts 整理 / `PIR/SIR/EEI` 追加階層**: SFT 非依存。

---

## 4. Opus 監査への問い（厳格・批判的評価依頼）

1. **棚上げ課題の網羅性**: 上記 6 断層・3 リング整理において、kuebiko の過去の増築や未解決設計から **見落としている重大な課題・衝突** はないか？
2. **全体融合・整合性**:
   - `per_org_record` × `local_kb` × `severity_axes` の L1 融合に矛盾はないか？（特に `per_org_record` について **選択肢 1-A（`s28` は現行 v5 維持＋消費側を並行実装） vs 選択肢 1-B（消費側＋KB 融合を先に完遂してから `s28`）** のどちらが構造リスク・総コスト面で優れるか？）
   - `GraphRAG (same_actor)` を `n22` の `synthesis_narrative` Slot 2 へ載せる設計は、`local_kb` 事実カードや `pattern_gates.py`（入力外事実の禁止）と衝突しないか？
3. **スコープの適正性（過小 vs 過大）**:
   - Ring 0（`$0` 土台＆即効ゲート確定）→ Ring 1（`s28` → 75h/9ML → `n22`＋GraphRAG＋DPO）→ Ring 2（独立トラック）の境界は適切か？
   - **「先にやらないと二度手間になるもの」が Ring 2 に漏れていないか？** 逆に **「Ring 1 に混ぜると危険（検証の変数が増えすぎて因果が壊れる・永遠に終わらない）なもの」** はどれか？
4. **実行戦略の最終勧告**:
   - ユーザーへ提示すべき **最も合理的で整合性の高いロードマップ** を、明確な根拠とともに提示してください。

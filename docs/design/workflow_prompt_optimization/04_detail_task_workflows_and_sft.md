# 04. 詳細設計 — Wave 2（タスク固有ワークフロー適正化）& Wave 3（次期 SFT 抜本改革）

> 前提: [03_detail_common_layer_and_wave0.md](03_detail_common_layer_and_wave0.md)（Rev 2: Opus レビュー H-1〜H-12 / M-1〜M-14 全件反映済）。
> Wave 2 は全項目にロールアウト旗（既定 `0`）を設け、**2027-01-01 以降**に事前登録評価（`WF-V01`〜`WF-V05`）へ合格したものだけを本番有効化する。

---

## 1. Wave 2: タスク固有ワークフロー適正化（6 系統）

### W2-01: `discrepancy_check` の 1,800 字維持＋差異箇所窓追加＋照合母体整合（H-4）
- **対象 (`src/eventnews/discrepancy_check.py`)**: 旗 `DISCREPANCY_WINDOW_EXCERPT=1`（既定 `0`）。
- **変更内容**:
  1. 先頭 **1,800 字は一切削らず維持**し、1,800 字以降に存在する差異候補トークン（数値・日付・CVE・主体）に対してのみ `text_budget.excerpt_head_plus_windows()` で `±300` 字窓（重複マージ後、**最大 3 窓・合計上限 3,600 字**［1,800 + 3×600］、H-4 算術整合）を追加する。
  2. 3,600 字予算に収まり切らなかった差異候補は **`diff_lines` からも除外**し、`prompt_budget_log` へ省略件数を記録する（LLM に見えないヒントを渡さない）。
  3. 後段 `filter_discrepancies()` のアンカー照合母体を `prompt_member_texts` から **`IndexedSource.shown_text`（＝実際に提示した `shown_excerpt`）** へ統一する（FR-03 整合）。
  4. `IS13_STEP_SPECS` およびパリティ検査を同期し、単体テスト＋`WF-V03` と合わせて検証する。

### W2-02: `synthesis_detect` クラスタ別 `active_titles` 絞り込み＋`Step.DETECT_CLAIM_WRITE` 2×2 評価（H-2）
- **目的の明確化 (H-2)**: 現状の `synthesis_detect` は同一 run 内でプレフィクスキャッシュが効いており prefill 時間は月約 13 分（765 秒実測）と小さい。クラスタ別絞り込みを行うと run 内キャッシュ共有が減るため prefill 自体は微増する可能性がある。したがって **本改修の主目的は「31k tok 注意散漫の解消による重複開設抑止と統合再現率の向上」および「欠落している `[task: detect_claim]` の正常化」** とする。
- **変更内容**:
  1. **閾値較正（事前実施・期間分離、R-3）**: 過去の統合実績（**較正専用期間 `2026-10-01〜10-29`** の `situation_evidence` 割当済ペア、評価ホールドアウト `10-30〜11-28` と完全分離）で `sit_vecs`・`art_vecs`（`detect_decompose.py:562` で算出済）の類似度分布を計測し、**正しい統合先が上位 25 件に入る再現率 `>= 98%`** を満たす `cos` 閾値を確定する。
  2. **クラスタ別 `active_titles` 絞り込み**（旗 `DETECT_CLUSTER_ACTIVE_TITLES=1`）: 上記較正閾値＋上位最大 25 件＋直近更新 5 件安全枠を渡す。
  3. **大型クラスタの間引き禁止 (H-2・R-2)**: 12 記事超のクラスタでも記事を黙って捨てない。上位 10 記事を L1、残り記事は **割当専用 `<ref: N>` 形式の L0 索引**（引用用 `[N]` は使わない、R-2）で全件提示（または 12 記事単位でサブクラスタ分割）し、兆候見落としを防ぐ。
  4. **`Step.DETECT_CLAIM_WRITE` 配線修正**（旗 `DETECT_CLAIM_STEP_FIX=1`）: `detect_step.py:72` で `client_for_step(self.llm, Step.DETECT_CLAIM_WRITE)` を使う。`WF-V01`（**210 クラスタ以上**・予備期間 `10-01〜10-29` 使用禁止、M-1・M-2）で **2×2 の 4 腕** を比較する。万一印修正が `s27` で不合格の場合は `WF-2` では `SYNTHESIS_DETECT` 維持とし、Wave 3（`s28`）で `[task: detect_claim]` を正規再学習して統合する（M-10）。

### W2-03: `pir_spotlight` — 事象集約＋決定論的多様性選抜＋有界 L1（H-6・H-7・H-8）
- **方針転換 (H-6)**: 現行 `s27det28c` は「200 件からの番号選抜」を未学習のため、Wave 2 で LLM 選抜を強行すると分布外劣化（位置バイアス・範囲外番号・件数不足）を招く。よって Wave 2 の基本案は **GPU 0 の決定論的 2 段選抜＋有界 L1** とし、LLM 選抜は `s28` の教師へ組み込んだうえで Wave 3 で比較する。
- **設計（旗 `SPOTLIGHT_EVENT_DIVERSE_L1=1`、既定 `0`）**:
  1. **Step 1（`event_items` による同一事象の事前集約、H-6）**: `evaluate_pir_matches`（最大 5,000 件スキャン）で得たマッチ記事のうち、同一 `event_item_id` に属する重複報道を **1 事象＝1 代表記事**（公式/research 優先＋最新報）へ畳み込む（事象未所属記事は単独扱い）。これだけで実質候補数を大幅に圧縮し、同一事件の重複枠消費を根絶する。
  2. **Step 2（決定論的多様性・カバレッジ選抜、GPU 0）**: 集約後の候補群から **最大 18 件**（統一値、H-7）を選ぶ：
     - 必須フロア枠（最大 5 件）: 高重要度 (`high`/`alert`) かつ日本重要インフラ該当の上位 3 件＋期間内最新重要 2 件。
     - 残り枠（最大 13 件）: PIR 適合度・重要度・新鮮度の複合スコアに、**同一アクター/同一業種/同一脆弱性の過集中ペナルティ**（多様性確保）を掛けて決定論的に選抜。
     - 全母集団数・集約後件数・選抜件数・除外件数を `prompt_budget_log` へ記録（200 件超を「全件俯瞰」とは呼ばない）。
  3. **Step 3（有界 L1 整形、H-7）**: `summary[:300]` の二重無言切断を廃止し、`article_views.render_l1()` に **総予算 `16,000` 字・1 件上限 `1,200` 字** を明示指定して整形する（18 件 × 平均 700〜900 字 ≈ 13,000〜16,000 字、最悪ケースでも 65k ctx を圧迫せず、`n21b_sft` の入力分布 12k tok 前後と整合）。
  4. **Step 4（`AssembledPrompt.sources` 接地＋`END_DATA_MARKER`、H-2・H-8）**: 無害化と `END_DATA_MARKER`（`<!-- END_DATA -->` 統一）を入れ、`staged.py` のアンカー検証を `AssembledPrompt.sources` 正へ切替える。
  5. **層別評価 (`WF-V02`, H-12)**: 現行挙動が変わる **全件数帯（`<=15 件`・`16〜30 件`・`>30 件`）** を層別した 40〜60 窓で評価する。

### W2-04: 大型 `event_news`（9 記事超）の安全カバレッジ優先 8 件選抜（M-4）
- **対象 (`src/eventnews/generator.py::select_members`)**: 旗 `EVENTNEWS_COVERAGE_SELECT=1`（既定 `0`）。
- **誤混入・不安定化を防ぐ 5 制約 (M-4)**:
  1. **事象中心類似度下限**: 事象メンバー重心（summary 埋込平均）とのコサイン類似度が下限（`>= 0.55`、過去正常事象で較正）未満の記事はカバレッジ加点対象から除外（クラスタ誤混入記事の優先選出を防止）。
  2. **週次まとめ記事の除外**: `digest_form.py` のまとめ記事判定に該当する記事は選抜優先度を下げる。
  3. **識別子加点の上限**: 1 記事あたりの新規識別子加点を最大 `+3` 件で頭打ちにする（IOC 大量羅列ブログの独占防止）。
  4. **前回採用メンバーの優先（安定性）**: 再生成時は直前バージョンで採用済みのメンバーを優先保持し、既出事実が更新のたびに消える揺れを防ぐ（`contributed_new_facts` は初回未設定と確認済のため、再生成時のタイブレークのみに使用）。
  5. **公式記事不在時のフォールバック**: `official`/`research` が 0 件の事象では最古第一報 1 件＋最新 2 件を必須枠とし、残り 5 枠を上記安全カバレッジで選ぶ。本文/要約なし記事（実質 L0）の `[N]` 混入禁止は `citation_contract.py` で強制。

### W2-05: `digest_deep_dive` 出力 `hit_cap` 解消後の予算見直し（M-12・L-3）
- **前提順序 (M-12)**: 現状 `digest_deep_dive` は **10 回中 2 回（20%）が出力上限 `hit_token_cap` に到達**している。入力を増やす前に、まず出力構成・`_digest_max_tokens` と `hit_cap` 時の再試行/記録規約（Wave 1）を整備して `hit_cap` 率を 0% へ抑える。
- **その後の拡張（旗 `DEEP_DIVE_BUDGET_V2=1`）**:
  - `RUBRIC_POOL_MAX`: `60` → `100`（実測 1 呼出 ~39 秒のため 2 チャンク増で約 **+78 秒/週**、繁忙週の `high` 記事被覆率を約 33%→約 55% へ改善、L-3 訂正）。
  - `llm_digest.py`: `_SUMMARY_BUDGET_CHARS` を `12,000` → `24,000`（`n=40` でも 1 件 600 字確保）。

### W2-06: `synthesis_analysis`・`ledger_ach_aux`・単一記事長文（L-4・L-5・M-5）
- `passes.py:436` の `implication[:400]` → `cut_at_sentence(..., 400)` 統一は出力変更に当たるため旗 `ACH_IMPLICATION_SENTENCE_CUT=1`（または変更ログ明記）とし、句点なし長文のフォールバックをテスト固定（L-4）。
- `adversarial_review` のバッチ過大時対策は旗 **`ADVERSARIAL_CHUNK_GUARD=1`**（既定 `0`）とし、単純 15 件分割による全体比較喪失を避けるため「同一 `situation_id` / 同一アクター群を同チャンクへ集約し、20 件超のときのみ優先度上位 20 件を全件一括＋残余を別チャンク実行（相互参照メタをログ記録）」とする（合格線: `WF-V04` で 20 件超バッチの `hit_cap` 0・判定一致率 `>= 95%`、L-5）。
- 単一記事長文（>8k / >12k）向けの `SINGLE_ARTICLE_PRIORITY_BODY=1` は、M-5 対策（定型フッタ除去＋見出し共起段落フィルタ）を入れた `extract_priority_paragraphs` を `WF-V05`（別事件混在層を含む 60 件）で評価して採否決定する。

---

## 2. Wave 3: 次期 SFT（`s28` → ML 再学習 → `n22`）抜本改革

### 2.1 Wave 3 対象ステップ単一 SSoT 対応表（M-11 統一正表）

> 本表を全設計文書（README / 03 / 04 / 05）の唯一の正とする。

| Step | 枠 | 配置変更 (`STATIC_FIRST`) | 追加変更 | Stage 2 KB (`WF-P02` 確定配置) | 教師・パリティ検査 | 評価 ID |
|---|---|---|---|---|---|---|
| `article_summary` | S (`s28`) | 14.8k rubric 先頭化 | `editorial_stance` 47c 削除＋**別腕で `importance` 圧縮検証 (M-9)** | 対象外（H13 保留） | `RUBRIC_TARGETS["summarizer_rubric"]` | `WF-V06` |
| `severity_axes` | S (`s28`) | `# 欄` 3.3k 先頭化 | — | **対象**（空 ≥30%・反例 5-10%・無関係 5-10%） | `check_prompt_parity.py --kb-manifest --check-layout` | `WF-V06` |
| `triage` | S (`s28`) | 1.7k 基準先頭化 | — | 対象外 | `RUBRIC_TARGETS["triage_rubric"]` | `WF-V06` |
| `triage_geo_rescue` | S (`s28`) | **学習対象外 (`KNOWN_UNTRAINED` 維持)**、`triage_rubric` 同期のみ (M-11) | — | 対象外 | `triage_rubric` 同期 | `WF-V06` |
| `detect_claim_write` | S (`s28`) | `【書き方】`先頭化＋W2-02 確定入力（クラスタ別 `active_titles`）反映 (M-11) | `[task: detect_claim]` 統一 | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V06` |
| `pir_spotlight_select` *(任意比較腕)* | S (`s28`) | 新設 `STATIC_FIRST` 選抜タスク（Wave 2 決定論的選抜との比較用、M-11） | `STEP_REGISTRY` 登録（採択時のみ） | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V06` / `WF-V07` |
| `judgment_classify` | S (`s28`) | `{candidates}` 末尾寄せ（3.6k 完全先頭化） | — | **対象** | `IS13_STEP_SPECS["judgment"]` + `--kb-manifest` | `WF-V06` |
| `pir_llm_judge` | S (`s28`) | 判定ルール先頭化 | — | **対象** | `check_prompt_parity.py --kb-manifest --check-layout` | `WF-V06` |
| `pir_daily_focus` | S (`s28`) | 664c 規則先頭化 | — | 対象外 | `pir_daily_focus_rubric_v6_3.yaml` 同期 | `WF-V06` |
| `synthesis_analysis` | S (`s28`) | `【手順】`・schema 先頭化 | — | 対象外（または `WF-V06` 後検討） | `IS13_STEP_SPECS["ach"]` | `WF-V06` |
| `ledger_ach_aux` | S (`s28`) | `ground_ach`/`adversarial`/`rewrite` 規則先頭化 | — | 対象外 | `RUBRIC_TARGETS["ground_ach_rubric"]` | `WF-V06` |
| `pir_spotlight` | N (`n22`) | **`stage` 行後置＋共通決まり先頭化（3 段階間キャッシュ解放）** | W2-03 事象集約＋有界 L1 反映 | **対象**（検証の上採否） | `IS13_STEP_SPECS["spotlight"]` + `--kb-manifest` | `WF-V07` |
| `event_news` | N (`n22`) | `### 出力ルール` 先頭化＋`END_DATA_MARKER` | 逆パーサ廃止・`sources` 正移行 | **対象** | `IS13_STEP_SPECS["event_news"]` + `--kb-manifest` | `WF-V07` |
| `discrepancy_check` | N (`n22`) | `### 判定ルール` 先頭化 | W2-01 窓抜粋反映 | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V07` |
| `synthesis_narrative` | N (`n22`) | 既に静的先頭（維持） | — | **対象** | `IS13_STEP_SPECS["synthesis"]` + `--kb-manifest` | `WF-V07` |
| `digest_deep_dive` | N (`n22`) | `# 出力`・`# 制約` 先頭化 | W2-05 予算反映 | 対象外 | `check_prompt_parity.py --check-layout` | `WF-V07` |

### 2.2 厳格な直列実行順（H-1・H-5・H-6・H-9・H-10 反映）

1. **Stage 3-0（全 35 ステップ包含 & DB/UI/統治移行）**: `WF-3-00`（残り 16 ステップを `layout="verbatim"` で `PromptEnvelope` へ移管）＋ `WF-3-00b`（DB `config_store` `schema_version=2` 変換・UI 変数混入拒否・形式跨ぎ `revert` 拒否・`trained_policy_sha` 警告・週次統治ジョブ更新）を完了。
2. **Stage 3-1（`s28` 3 ステップ小規模試験学習 — 本学習前の橋渡し）**: `severity_axes`・`judgment_classify`・`pir_llm_judge` の 3 ステップ限定で `WF-G2` 通過候補（5-Slot＋KB 配置）を小規模 SFT し、「SFT 後も配置と KB の効果・反例耐性が残るか」を確定してから本学習へ進む。
3. **Stage 3-2（`s28` 本学習：B1/B2 → dev 勝者選択 → C 学習 → `WF-V06`、H-6・H-9）**:
   - 各ステップの `build_envelope(step, inputs, as_of, release_id)` から教師を生成し、`generation_inputs` 再生の最終送信バイト一致 golden test を通す（H-3）。
   - まず `(B1) 5-Slot 原文 rubric` と `(B2) 5-Slot + importance 圧縮` を学習し、**開発用標本（dev、ホールドアウトとは分離）で勝者を選択**（H-6）。続いて勝者ベースで `(C) + KB` を学習し、未使用ホールドアウト窓 A で **`WF-V06`（変更ステップ＋全未変更 S ステップ非劣性表、H-9）** を評価する。
4. **Stage 3-3（全 7 プローブ閾値再較正 → `s28` 特徴量再生成 ~75 GPU 時間 & 全 9 ML モデル再学習 → 関門 `WF-V06b`）**:
   - 全 7 プローブ較正と全 9 ML モデル（`geo_rescue_model_gemma4.json` 含む）を再学習し、未使用窓 B で事前固定した数値許容線（M-8）を検証。生成特徴量へ `model_version` を記録（H-10）。
5. **Stage 3-4（`s28` 実要約からの `n22` 教師生成・学習 & `WF-V07` 評価）**:
   - `s28` 実要約を入力に `build_envelope()` から `n22` 教師を生成・学習し、未使用窓 C で **`WF-V07`（全未変更 N ステップ非劣性表含む、H-9）** を評価。
6. **Stage 3-5（`release_manifest` 実装 → 一括版切替 → 7 日監視 `WF-V08` → 旧資産 10 項目完全退役、H-10）**:
   - `release_manifest` でモデル・DB Policy 版・旗・9 ML・7 プローブ・KB 旗を原子切替。7 日監視（呼出/1k tok あたり prefill 正規化指標、M-9）合格後、旧 5 方式（`summarizer_composer`/`block_composer`/10 本 `legacy .j2`/3 本 `_build_prompt_legacy`/生 `.j2` 7 本/14 本 `*_COMPOSER`/逆パーサ）を完全削除。退役後の戻し先は「旧コンテナイメージ＋DB Policy 版＋旧モデル 1 世代」とする。

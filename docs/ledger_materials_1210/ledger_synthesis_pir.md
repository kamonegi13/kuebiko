# 部品ごとの精度の台帳 素材: 状況台帳・総括・PIR/SIR・国別の面 (調査日 2026-12-10、読み取りのみ)

凡例
- 【事実】= 文書・ファイルに書かれた値。【推定】= 12-09 の全体監査 (担当 = Sonnet の推定を含む、裏取りは SUMMARY.md の H1 のみ) またはこの調査の読み取り。
- 「線」= 事前登録または docs/accuracy_targets.md (2026-11-28 利用者承認) の目標値。無ければ「線なし」。
- 「同標本」= 規則・しきい値を選んだ標本と同じ標本で測った値 (見込み)。「別標本」= 調整に使っていない標本。
- 出典の略: AT = docs/accuracy_targets.md / RP = docs/replay_prereg/ / AUD = data/eval/audit_1209/ / A1128 = docs/output_audit_1128_synthesis.md (11-28 の通し読み監査、Opus 1 回判定) / RF = config/runtime_flags.yaml / CM = CLAUDE.md §7 の表。
- 12-09 監査の型 (data/eval/audit_1209/SUMMARY.md): B1 国別の地政学面に主題でない記事 / B2 日本の重要インフラ盤の分野の取り違え / B3 総括の注目が別事案・同一行の重複・KEV の claim の逆転・seed の混入 / B4 事象ニュース (範囲外) / B5 SIR の重なり・誤該当・スパークライン・Daily Focus の「該当しない」文 / B6 攻撃者面に主題でないアクター・概観 active_apt が言及起点 / B7 取り込み (範囲外)。共通の型: ①言及で数え主題で数えない ②件数が記事数で事象数でない ③一度付いた印・根拠が後で検証されない ④直しが shadow のまま放置。
- 全体の所見 (推定): この範囲の部品の多くは「事前登録の線 + Opus の別標本」の組が無く、線がある部品でも標本は 13〜60 件前後。標本は 1 モデル (Opus 5.5) の判定で、人手の確認は記録なし。

---------------------------------------------------------------------

## 1. detect (台帳の開設の候補選び)

### 1.1 detect ML (開設候補の絞り込み)
- 場所: src/synthesis/grounded/detect_ml.py・detect_features.py、config/models/detect_model.json、`DETECT_ML_PREFILTER` (上位 30 件)・`DETECT_ML_SHADOW`・`DETECT_ML_UNION`・`DETECT_SCORE_RECORD`。
- 出力: 未割当の記事 (候補) に開設すべき確率を付け、上位 K + high の下限だけを LLM へ渡す。
- 指標と線: AT に detect ML の行なし。データ側の事前登録 (D1/D2) は「対応のある AUC 差の 95% 区間の下限 > 0」「held-out での開設すべき・見送りの比較」。【事実】
- 最新の実測 (そのまま引用):
  - 10-16 D2 (本文入力の軸の RF 対 本番 LR、正解 = detect_goldset の審判、`data/mlx/detect_goldset.jsonl` 1,886 行): AUC stratified 0.9033 → 0.9198 (差 +0.0165、区間 [-0.0000, +0.0330])、time 0.8948 → 0.9156 (差 +0.0208、区間 [-0.0060, +0.0475]) = **不合格** (下限が 0 未満)。条件 2 (held-out の開設すべき 52 → 76) は学習集合との重なり 1,041/1,575 の in-sample で信用不可と報告書自身が明記。出典 data/eval/D2_detect_rf_report.md。
  - 11-17 の s26r 軸での学び直し: CM §2 「(11-17) S 枠を s26r へ完全に切替」に「detect・severity_s3 が関門不合格、中身を読み利用者判断で例外として切替 (本番の detect は上位 30 件の候補にだけ ML を使い、審判の開設 137 件中 133 対 134 で差 1 件)」。数値の出典は data/eval/s26r_mk/SWITCH_GATE_REVIEW.md (この調査では未読、CM の転記)。
- 正解の出どころ: detect_goldset の「審判」(判定者は記録で確認できず。deep dive の goldset と同様、判定者の欄なしの可能性)。件数 1,886 行 (ファイル行数)。
- 既知の失敗の型: 全候補の確率は `DETECT_SCORE_RECORD=1` (11-28 から本番) で `detect_candidate_records` に残る (消費者は再較正と前段で落ちた記事の事後検証。まだ読み手なし)。
- 未解決: s27 切替後の再較正。期日つきの旗なし。

### 1.2 塊化 + 書き手 (DETECT_DECOMPOSE = 候補 → 塊 → 割当の判定器で合流 → 残りだけ LLM が claim 1 文)
- 場所: src/assessment/detect_decompose.py・claim_bundle.py・detect_merge_gate.py・claim_salvage.py・claim_grounding.py・detect_step.py。
- 出力: 開設する claim と根拠の塊、合流先、見送り。旗: DETECT_DECOMPOSE / DETECT_WRITER_GATES / DETECT_CLAIM_SALVAGE / DETECT_WRITER_INPUT_V2 / DETECT_WRITER_CAP_REFILL / DETECT_MERGE_CONFLICT_GATE (11-13 22:16 から本番 1、RF は final)。【事実】
- 線 (RP detect_rejudge_v2.md §6、結果の前に固定): P1 d_w の平均の bootstrap 95% 下限 ≥ -0.5 かつ Wilcoxon で出荷腕が有意に悪くない / P2 誤開設率の差 (出荷−現行) の上限 ≤ +5 点 / P3 裁定の関門で止めた claim 割合 ≤ 0.20 / P4 分けた形の適用率 ≥ 90% / P5 開設数の比 ≤ 1.5。
- 最新の実測 (DETECT-REJUDGE-2、2026-11-10、使い捨てコンテナで 2 腕 × 19 窓、Opus 5.5 high 盲検 2 回、単位 260 を裁定、R18 閉包で 117 単位除外、2 回目の一致 0.975・κ 0.911): 【事実、別標本 = 窓の乱数種を変えた再判定】
  - 出荷腕の「正しい開設」の窓あたり C 77.3 → 99.4、誤り W 30.9 → 20.8、誤開設率 28.6% → 17.3% (差 -11.3 点、区間 [-16.1, -6.0])、mean d_w = +1.69 (区間 [1.02, 2.33])、符号検定 p = 0.0044・Wilcoxon p = 0.0005。開設数 406 → 441 (比 1.09)。P3 = 7/448 = 1.6%、P4 = 57/57。**5 条件すべて合格 = pass**。
  - 先の 1 回目 (DETECT-REJUDGE、2026-11-10、旗 4 つなし): **fail** (P1 下限 -0.83、P2 上限 +0.065、開設比 0.70、忠実さで止めた 120)。出典 data/eval/detect_rejudge/judge/summary.json・detect_rejudge_v2/judge/summary.json。
  - さらに前 (DD、10-24、shadow 18 run): 固有名詞の違反率 19/105 = 0.181 > 線 0.10 で **不合格** (機械の指標のみ、違反の大半は関門の誤検出と目視)。出典 data/eval/DD_verdict_2026_10_24.md。
- 正解の出どころ: Opus 5.5 (bridge 経由)、窓から抽出した開設単位の Q1〜Q3 判定。人手の確認は記録なし。
- 既知の失敗の型: **B3 (開設 seed の別事案混入が 12-09 時点でも継続)** → §2。書き手の印: 12-03 に s26 系統の detect_claim の印を修正し、90 塊の再現で開設 89/90・差は標本の揺れの範囲と記録 (CM の 12-03 の行、正解付きの測定ではない = 線なし)。
- 未解決: 開設の上限 8/run (ML 和集合込み 12) を 12 に上げる条件 = §2.4 の E2 適用後 1 週間の再確認 (RP seed_filter_combo_1204.md §7.4)。DETECT_PRIORITY_ORDER は 12-04 に利用者承認で本番 1 (再現は 14 日の detect_bundles、正解付きではない)。

---------------------------------------------------------------------

## 2. 開設時の seed の根拠の関門 (台帳の「最初に何を根拠に入れるか」)

### 2.1 LEDGER_SEED_STRICT (拡張の絞り込み) / LEDGER_ASSIGN_STRONG_ANCHOR
- 場所: src/assessment/clustering.expand_claim_sources 経由、name_relevance.py、assign_strong_anchor.py。11-18 14:45 に本番 1 (final)。
- 線と実測: 事前登録の線は docs/ledger_upstream_fixes_2026_11_17.md (CM に転記): SEED_STRICT = 当て直しで外れる 631 行・Opus 盲検 40 件で本物を外した 0 件 (合格) / ASSIGN_STRONG_ANCHOR = 落ちる 392 件・盲検 40 件で無関係 92.5% (合格)。標本はそれぞれ 40 件。【CM 転記、未再確認】
- 既知の失敗の型: **B3**。AUD audit_ledger_synthesis.md F3 (12-09 標本、11-20 以降の開設): SEED_STRICT=1 でも seed が同じ週報・同じ Grok レポートの兄弟記事を丸ごと拾う (標本 8 件中 6 件が別事案、他の標本でも 6〜7 件が無関係)。seed 由来で未評価 (assessed_at NULL・非 weak) の根拠が active に 1,545 件。【推定: 担当の標本】

### 2.2 LEDGER_SEED_CLUSTER_FILTER (claim 自体に名前が出る記事だけ残す)
- 場所: src/assessment/seed_cluster_filter.py。RF: shadow (prod shadow)、decide_by **2026-12-12**。
- 線 (RP ledger_seed_cluster_filter.md §3、結果の前に固定): 線 1 = 外す行の無関係 ≥ 85% / 線 2 = 残す行の無関係 ≤ 23.8% (現状 47.5% の半分)。
- 最新の実測 (2026-11-28、同標本 = 11-28 監査の seed 505 行): 線 1 **合格** 91.8% (外す 110 行中 無関係 101・関係あり 9)、線 2 **不合格** 35.2% (残す 395 行中 無関係 139)。母集団 457 開設・2,914 行で外れるのは 1,045 行 (塊 518 行中 4 行 / それ以外 2,396 行中 1,041 行)。【事実】
- 正解: 11-28 監査の Opus 5.5 の判定 (`offtopic_evidence_ids`、1 回判定、割れの検査なし)。件数 seed 505 行 (開設 108 情勢の窓)。出典 RP ledger_seed_cluster_filter.md §6。
- 失敗の型: 残る誤りは一般語の一致と「同じ供給元の侵害の下流の別の被害組織」(後者は正解の側の基準が割れていた → 12-04 利用者判断 D1 で基準を決定)。
- 未解決: 12-12 に判定。P4 (親子の情勢) の扱いを決めてから。

### 2.3 LEDGER_SEED_PROBE (開設の seed を Jev 型の問い + しきい値で判定、shadow の記録)
- 場所: src/assessment/seed_probe.py、イベント `ledger_seed_probe_shadow`。RF: shadow、decide_by **2026-12-12**。
- 線 (RP evidence_link_probe.md §5、seed_probe_confirm_1203.md §4): OR (残した行の無関係の Wilson 上限) ≤ 0.25 かつ LOSS (関係ありを外す割合) ≤ 0.05。
- 実測:
  - 11-29 (主、同標本で選択、780 行、Gemma 3 書式): 問い + しきい値 Q の OR 0.136 (上限 0.171)・LOSS 0.058 = 全体では**不合格** (LOSS が 0.008 超過)。seed の層だけ OR 0.122・LOSS 0.045 = 線を満たす (層は結果を見る前の規則 §5-4 で許された)。QL (問い + 特徴) は採らない。問いだけの AUC 0.967 (G3)・0.983 (G4)。出典 RP evidence_link_probe.md §9。
  - 12-03 (別標本 = shadow の新しい記録 47 開設・310 組、Opus 5.5 high 2 回一致、unclear 2 組除外): 今のしきい値 t=0.2018 で OR 89/155 = 0.574 (Wilson 0.495〜0.649)・LOSS 0/66 = **確認は不合格** (OR 上限 0.649 > 0.25)。外す 155 組は全部無関係、外し足りないのが問題 (本番の開設 seed は 79% が無関係で、測定した 780 行の母集団の 47% と分布が違う)。出典 RP seed_probe_confirm_1203.md §6。
- 失敗の型: B3 (混入の継続)・「適用は未実装」。4 の「しきい値 t_new = 0.852 は次の新しい記録で確かめる候補」。

### 2.4 LEDGER_SEED_E2 (E2 = 塊は常に残す・塊以外は p2 ≥ 0.15 かつ cos ≥ 0.5)
- 場所: src/assessment/seed_probe.py (`e2_would_keep`・`e2_split`)、旗の適用実装は HEAD 627a6aea。RF: judging (prod 0)、decide_by **2026-12-19**。
- 線 (RP seed_filter_combo_1204.md §7-3、12-04 に固定): 別事案の残りの Wilson 上限 ≤ 0.25 かつ関係ありを外す割合 ≤ 0.05 (確認用の分割で判定)。
- 実測 (2026-12-09、**固定の規則、この標本では調整していない = 別標本**): 12-05 以降の 56 開設 (学習 24 / 確認 32 を正解の前に固定)、seed 306 行 (塊 66・拡張/過去文脈 240)、Opus 5.5 high・D1 の定義・2 回独立 (一致 305/306)。E2 の判定が記録された 268 行で:
  - 全体: 残した 93 行中 別事案 6 = 0.065 (Wilson 上限 0.13)、関係ありを外す 4/91 = 0.044。
  - **確認用: 残す 57 行中 別事案 3 = 0.053 (上限 0.14)、外す 0/54 = 0.000 → 線を満たす**。学習用の分割だけ LOSS 4/37 = 0.108 (2 開設に集中)。
  - 塊以外だけ: 別事案 176 行のうち 171 外す (97%)・関係あり 26 行のうち 4 外す (15%)。LOSS の合格は「塊 (分母の 7 割) を無条件に残す」効果が大きい。p2 の AUC 0.961。
  - 限界: 正解は Opus のみ、記録の無い 35 行は評価外、LOSS の区間上限 0.11 は線 0.05 を超える = 「点推定が線を満たした」止まり。
  - それ以前 (12-04、**同標本で選択 = 見込み**): E2 は S2 (310 組) で OR 0.143 (上限 0.238)・LOSS 0 を満たす一方 S1k (399 行) では LOSS 0.104 で不合格。出典 RP seed_filter_combo_1204.md §3〜4。
- 正解の出どころ: 12-03 の 310 組 (旧基準: 下流の被害組織は別事案)・11-28 の 505 行 (D1 に近い基準)・12-09 の 306 行 (D1 の基準: 下流の被害組織・同じ脆弱性の別の攻撃も同じ情勢の根拠)、いずれも Opus 5.5。基準の違いで LOSS が動いた (§3.4)。
- 未解決: 12-19 の判定 / 適用後 1 週間の開設を D1 の基準で再確認 → 上限 8 → 12。§7.2 の学習器 (問いなし・安い特徴との比較) は未実施。

---------------------------------------------------------------------

## 3. 台帳の証拠の割当 (assign、極性)

### 3.1 割当の規則 + ML + 埋込の関門
- 場所: src/assessment/assignment.py・assign_model.py・assign_features.py・assign_gate.py・assign_probe.py、config/models/assign_model.json。ASSIGN_ML=1・ASSIGN_EMBED_GATE=on (final)、ASSIGN_PROBE_FEATURE=0 (本番、11-12 に確率なしの ML へ)。
- 線 (AT §4.4、2026-11-28 承認): **正式の指標 = 評価に使われる supports/contradicts の行の適合率 ≥ 80% (向きの正しさ ≥ 85%)**。neutral 込みの全行の適合率は 11-28 に正式の指標から外し「見張りの行 = 目標なし」。
- 実測:
  - 正式 (11-28、別標本 50 行、Opus 2 回、境界 0): **適合率 48/50 = 96.0% (Wilson 86.5〜98.9) = 達成**。向きの正しさ 38/48 = **79.2% (線 85% に未達)**。誤り 2 件 = 別グループの類似キャンペーン。向きのずれの型: 未確認の判定文と事実を報じる記事、同じ原因の別の被害報道を「直接の文脈」とする、続報を supports/contradicts どちらと読むか。向きの定義が曖昧で台帳と Opus の基準が約 2 割一致しない。出典 RP ledger_assign_polarity_1128.md 結果 §1、AT。
  - 見張り (11-28、母集団 11-18 15:00 以降の非 weak 1,812 行から無作為 60、Opus 2 回一致 60/60): **全行の適合率 31/60 = 51.7% (Wilson 39.3〜63.8)**。誤り 29 件はすべて neutral の行 (neutral 25/54 = 46.3%)。母集団の約 87% が neutral。層別: seed 18/32、anchor 7/15、token 3/7。出典 RP ledger_assign_precision_1128.md。
  - 割当 ML の別標本 (RP-5-3、2026-10-31、新しい 200 組、Opus 1 回 same/related/unrelated): ML (確率なし、閾値 0.58) **適合率 36/41 = 0.878 (Wilson 0.745〜0.947)・回収 36/44 = 0.818**、規則のみ (R1) は適合 0.22。事前登録の線 (RP assign_noprobe.md §6: 点推定 ≥ 0.80 かつ bootstrap 下限 ≥ 0.70、回収 ≥ 0.60) に対し results.json の verdict = 「合格」。ただし対象は「規則が候補を出した組 (本番の ML が実際に判定する組)」で、毎時の `refresh_ledger_assignments` は関門を通さず規則の割当をそのまま書く (同文書 §0 付記) ので、本番の根拠の多くは R1 側と同じ扱い。出典 data/eval/rp5_3_assign_2026_10_31/results.json。
- 正解の出どころ: 全て Opus 5.5 (11-28 は effort medium/2 回、RP-5-3 は 1 回)。学習側 `data/mlx/assign_goldset.jsonl` 662 組 (09-24)。
- 既知の失敗の型: **B3 / 共通の型 ③** (一度付いた根拠が後で検証されない)。AUD F3: 非 weak 未評価が 2,507 件 (28%)、うち 2,239 件は 3 日超。active 518 事象のうち 151 件 (29%) は評価済み supports/contradicts が 0 (確度は全て low で整合)。【推定】
- 未解決: neutral・未読の行が画面の件数・常設の問いの確度の上限・出典基盤に入る問題 (RP ledger_assign_polarity_1128.md §2 の消費者表 15 行。確度の上限 `has_jp_direct_evidence` は 11-28 に厳格化済み、出典基盤は `SOURCE_BASIS_COUNTED` shadow = §4.3)。supports/contradicts だけの追加標本 (50 件程度) は記録なし。

---------------------------------------------------------------------

## 4. ACH の見立てと確度 (hypotheses・stateful・source_basis・occurrence_floor)

### 4.1 ACH の分析本体 (`synthesis_analysis`) とその補助 (`ledger_ach_aux`)
- 場所: src/synthesis/grounded/hypotheses.py (仮説の語彙 SSoT)・estimate.py・passes.py、src/assessment/stateful.py。
- 線: AT に ACH の行なし。S26 評価の事前登録 H1 = 妥当率の差の層化 bootstrap 下側 ≥ -0.10、H2 = 実在率 ≥ 0.95 かつ差 ≥ 0 (RP s26_eval_syn.md)。
- 実測 (2026-11-12、s26 対 s24ci65、30 情勢): 妥当 0.733 対 0.800 (差 -0.067、下側 -0.267) → H1 **不合格**。ACH 補助 (反証役・証拠の実在) 78/81 = 0.963 対 138/146 = 0.945 → H2 **合格**。標本 30 は小さい。出典 data/eval/s26_eval/report.md。その後 s26r へ切替 (CM §2、11-17) の経緯のこの部分の判断記録は CM の転記のみ。
- 台帳の確度・見立ての正しさの直接の正解集: **記録なし**。11-28 監査は台帳 108 件で claim の事実の誤り 47/108・支持なし/矛盾 6 件 (A1128 P14、Opus 1 回、割れの検査なし)。
- 既知の失敗の型 (AUD audit_ledger_synthesis.md、【推定: 担当の標本】):
  - F4 (B3): 脆弱性・KEV 型の情勢に帰属用の ACH をかけ claim が事実と逆に書き換わる (active の CVE/KEV 系 55 件中 leading = unverified_or_false 10 件ほか)。
  - F5: 被害組織自身が公表した侵害の 66% が「虚偽/報道上の見かけ」を leading に持つ (active 528 中 leading ∈ {unverified_or_false 133, reporting_artifact 37, propaganda 3} = 173、うち「発生: 確認済」116)。根は仮説が「発生」でなく「帰属」を主語にしていること。A1128 P2 では台帳 63/108 を Opus が「誤認させる」と判定。
  - F6: 「発生: 確認済 (政府の確認)」の根拠種別の誤付与 (seed 混入からの拾い、26+9+9 件)。
- 未解決: SYNTHESIS_OCCURRENCE_DISPLAY (shadow、decide_by 2026-12-12) は表示だけの変更で、AUD は「DISPLAY を on にする前に台帳側を直す」と推定。

### 4.2 見立ての安定 (反転の保留、LEDGER_FLIP_HYSTERESIS)
- 線: AT §4.4 「次の改訂で元に戻る反転 ≤ 5%」。事前登録 RP ledger_flip.md §6: 達成 = 点推定 ≤ 5%、改善 = bootstrap 上限 < 20%、観測できる反転 30 件未満で判定不能。
- 実測 (DB の数のみ、LLM なし): 10-02 前 20/103 ≒ 19.4%、10-03〜11-09 7.9% (7/89)、**10-19〜11-28: 5.3% (5/94、Wilson 2.3〜11.9、situation bootstrap 1.1〜10.8、76 situation)**、11-18 14:45 の前 6.6% (5/76)・後 0% (0/18、標本小)。点推定は目標 5% をわずかに超え、区間上限は線超え = 「改善、目標ほぼ」。出典 RP ledger_assign_precision_1128.md 結果 (前半)・AT。**12-09 以降の測り直しは記録なし**。

### 4.3 出典基盤・発生の床 (`source_basis` / `LEDGER_OCCURRENCE_FLOOR`)
- 出典基盤を厳格な行で数える `SOURCE_BASIS_COUNTED`: shadow、decide_by **2026-12-12**。読み取りの当て直し (CM): 519 状況のうち最終の確度が変わるのは 14 件 (2.7%)。線は RF に記載なし。AUD audit_pir.md F8 (推定): 常設の問い 10 問すべてが source_basis=high 表示で、根拠の数えた件数 0〜10 と大きく乖離 (4 問は 0 件でも high)。
- OCCURRENCE_FLOOR: 11-18 に本番 1 (CM: 3 回目の版で適合 95%、標本 40 前後 = 数値は CM の転記)。AUD F6 は誤付与を指摘。

---------------------------------------------------------------------

## 5. claim の関門 (向き・長さ・主語・根拠・内部文)

### 5.1 向きの関門 (LEDGER_CLAIM_DIRECTION_GATE、11-28 から本番 1)
- 場所: src/assessment/claim_guard.py (`direction_conflict`・`apply_direction_gate`)。
- 線 (RP claim_direction_gate.md §5、結果の前に固定): 正しさで新 ≥ 旧 ≥ 36/40 / 新が重要な事実を失う ≤ 4/40 / 総合で新を選好 ≥ 24/40。
- 実測 (2026-11-28、別標本の当て直し = 書き直しを s26r で生成、Opus 5.5 high 盲検 2 回、母集団 10-01〜11-28 の該当 117 件から 40 件層化): **37/40 = 92.5%・1/40・37/40 = 3 条件すべて合格**。ただし独立な単位は 13 状況・異なる (旧, 新) の組は 23、常設の問い 29/29 で新を選好、事象の台帳の反転は 8/11 (不合格 3 件は書き直し自体の品質)。出典 RP claim_direction_gate.md 結果。
- 既知の失敗: **AUD F7 (12-09、【推定】)**: 旗が on でも常設の問い 1 本は見立て = trend_worsening なのに claim が「悪化を示す証拠は乏しく据え置く」で固着し、書き直しが成立せず前回保持 (版 299、毎 2 時間 no_change)。「向きの語表」の取りこぼしの型は 11-28 に直した (観測 9 → 72 行)。
- 未解決: 固着が続くとき見立て側を再評価する仕組みは未実装 (AUD の案)。

### 5.2 向きの意味判定 (CLAIM_DIRECTION_PROBE、shadow)
- 場所: src/semantic_gates/ (`claim_direction_judge`)。RF: shadow、decide_by **2026-12-12**。線: RP semantic_gates_v1.md §2.2 = 回収が語表以上かつ適合 0.85 以上 (12-03 以降の Opus の正解で)。
- 実測: **正解がないので判定不能** (docs/semantic_gates_v1_result.md §4、555 改訂の目視のみ: 語表だけ当たる 20 件・問いだけ当たる 3 件 = 取りこぼしの型が違う)。12-12 までに Opus の正解は記録なし。適用 (`=1`) は未実装。

### 5.3 長さ・主語・内部文・根拠の関門
- `LEDGER_CLAIM_LENGTH_GATE`: 11-27 の当て直しで不合格 (失わない 18/40) → 11-28 に撤去 (CM)。表示側の `SLOT_CLAIM_DISPLAY_FIRST_SENTENCE` は final。AUD F12: active の claim 528 中 400 字超 11 (最大 1,104)、250 字超 45。
- `LEDGER_CLAIM_SUBJECT_GATE` (on): 10-12〜10-19 の 76 改訂で発火 1 (1.3%、事前の基準は 1 割未満)【CM】。
- `LEDGER_CLAIM_INTERNAL_RESET` (final): AUD F3 で、on でも別事案の新着を引いた内部文「新着ソースは…」が 5 件残る【推定】。
- `LEDGER_IMPL_GROUNDING` (11-18 本番 1): 適合 95% (CM 転記、標本 40 前後)。
- 文ごとの裏付けの logprob 判定 (`PIR_FOCUS_CLAIM_GATE` と同じ部品): RP claim_support_probe_v2.md の結果 (docs/claim_support_probe_v2_result.md): **未学習のまま置き換えられる形は無い**。台帳の文 (v2、80 文) では崩れ、日次の要点の裏付けなしはほぼ 0 (df 60 文中 支えない 0、境界 3)。s27 で FA (NLI 3 択) を学習してから測り直す (§9.4)。

---------------------------------------------------------------------

## 6. 状況総括 (synthesis: slot render → パターン版 → 総括)

### 6.1 パターン版 (SYNTHESIS_PATTERNS=1、本番)
- 場所: src/synthesis/grounded/patterns.py・pattern_render.py・pattern_sections.py・pattern_gates.py・pattern_fallback.py。
- 線 (docs/synthesis_pattern_redesign.md §6、結果の前に固定): (1) B の勝ち ≥ 8/12 (2) B の重い誤り ≤ A (3) 関門で欄を落とした率 ≤ 30% (4) 事案 1 件の見出し ≤ 2 本 (+ 5 回目で題の途中切れ 0・S3 単独事案に触れる)。
- 実測の推移: 1 回目 (無効 = 実装不具合)・3 回目 11-17 不合格・4 回目 11-17 不合格・**5 回目 11-27 合格**: shadow の日次 12 本 (独立な日は 7)、Opus 盲検 2 名、勝ち 12/12、重い誤り B 20 / A 101、関門で落とした欄 10/57 = 17.5%、事案 1 件の見出し 0。標本が少なく (12 窓、うち 11 本は朝夕の組)、判定者は Opus のみ、A は旧版。重い誤り 20 のうち 11 は「共通の手口」の一般化 (判定の後に件数 M/N を出す直しを入れた = その直しの再測定は記録なし)。出典 docs/synthesis_pattern_redesign.md §6 結果 5 回目。
- 絶対的な誤りの率: **未測定** (AT §4.5 「Spotlight・総括 根拠の無い主張を含む割合 ≤ 2%: 未測定」)。
- 既知の失敗の型 (AUD F1・F2・F9、**B3**、【推定】): 
  - F1: 総括の「注目」の見出し文と箇条が別事案を指す (seed 混入した事象の見出しが情勢題でなく事象の見出しを引くため)。案: 行の見出しは claim の第 1 文を優先。
  - F2: 週次の継続中の判定に同一行が 4 回 (同じ事象にぶら下がる別々の情勢が同じ見出しに解決され、確度の主語がずれる)。週次 631 の cog 節は表示 ~50 件に対し 79% 省略 (省略が重い順かの確認が要る = 推定)。
  - F9: 週次の「注目」が 7 週前の事案。F10: 「考慮 N 記事」が軸別件数の合計で posted 件数と合わない (日次 211 対 346)。F11: 90 日超・非サイバーの active が残る。
  - A1128 P3 (見出しが単独事案から始まる): 構図が伝わる窓 0/9 (これが SYNTHESIS_OVERALL_ASSESSMENT の動機)。

### 6.2 総括 (SYNTHESIS_OVERALL_ASSESSMENT、shadow) と見出し・表示の旗
- 場所: src/synthesis/grounded/overall_inputs.py・overall_history.py・overall_gates.py・overall_render.py、設計 docs/synthesis_overall_assessment.md。RF: shadow、decide_by **2026-12-10 (本日)**。
- 線 (RP synthesis_overall_assessment.md §6、結果の前に固定): Q1 B の勝ち (同等を除く) ≥ 2/3 / Q2 重い誤りのある窓の数 B ≤ A + 1 / Q3 作り出した傾向のある窓 12 窓あたり ≤ 1 / 参考 = 欄を決定論の文に置き換えた割合 > 1/2 なら LLM の寄与が小さい。窓は 12-03 以降・12 窓以上、Opus 5.5 高・独立 2 回。
- 実測: **結果の記録なし** (RP §7 「(12-03 以降に追記)」のまま、§8 の判定スクリプトの記載もなし)。shadow の記録は data/eval/synthesis_overall_shadow/ に 25 行 (2026-11.jsonl 6 行・2026-12.jsonl 19 行) あるが、判定した記録は確認できない。
- 関連 shadow の旗 (全て期日 12-12): SYNTHESIS_HEADLINE_PATTERN (総括が 1 なら置き換えられ撤去を提案、線なしで目視)、SYNTHESIS_OCCURRENCE_DISPLAY (目視)、SYNTHESIS_REST_CLOSING_COUNT (目視)。**SYNTHESIS_CLAUSE_CHUNK は decide_by 2026-12-04 で期日超過** (「shadow の束の節を盲検で読んでから 1」、判定の記録なし)。
- 正解の出どころ: Opus 5.5 のみ。

### 6.3 長さの関門・切れの検知
- SYNTHESIS_LENGTH_GATE (本番 1)・暫定の `trim_to_boundary`: 出力上限で途中切れした版の注記を 11-28 に追加 (本番 218 件中 10 件が該当、週次 9・日次 1)。AUD (12-09): 直近 14 本で後ろの節の欠落なし【推定】。線なし。

---------------------------------------------------------------------

## 7. Spotlight (PIR 縦断の narrative、多段 `SPOTLIGHT_STAGED`、n20rd)

- 場所: src/spotlight/ (generator.py・staged.py・staged_render.py・tail_gate.py・repetition_guard.py・identifier_check.py)。
- 出力: headline・key_events・outlook (a/b/c/d の観点) を SIR ごとに日次で生成 (対象 15 SIR)。
- 線: AT §4.5 「Spotlight・総括 根拠の無い主張を含む割合 ≤ 2%」→ **未測定**。モデル切替時の盲検は「n19 対 前モデル 22:0」(AT)・n20rd の盲検は CM の記載のみ (教師との比較ではない)。
- 最新の実測: 11-28 監査 A1128 (最新 15 本、Opus 1 回判定): 内部矛盾 25 件 (重い 8)・過度の一般化 14 件 (重い 6)・(b) 来週の指標が指標になっていない 6/15 (P7・P16)。12-09 AUD audit_pir.md F6 (読み取り、【推定】): 同一事案の重複 3 本 (F1 の帰結)、outlook が key_events に無い [N] を引用 3/15、見出しで「該当事例は示されていない」と自認しつつ無関係の key_events を並べる、更新が止まっている SIR (最終更新: apt_leak 09-03、emergency_alerts 11-10、integrated_cyber_ops 11-21、russia_apt 11-25、apt_attribution は 0 件)。
- 失敗の型: **B5**。繰り返し (同文 3 回以上) は SPOTLIGHT_REPETITION_GUARD=1 で 0 (AUD)。
- 未解決: SPOTLIGHT_TAIL_V2 (shadow、decide_by 2026-12-12: 再サンプルの回数を見て 1)。正解付きの評価は記録なし。

---------------------------------------------------------------------

## 8. 深掘り (weekly deep dive: 選定と本文)

- 場所: src/digest/deep_dive_selector.py・deep_dive_ml.py・deep_dive_features.py・recap_points.py・recap_render.py・point_grounding.py。旗: DEEP_DIVE_SLOT_RENDER (本番 1)・DEEP_DIVE_POINT_GROUNDING (本番 1)・DEEPDIVE_ML_PREFILTER。
- 選定 (RP-5-4、2026-10-31 事前登録、leave-window-out、判定集 `data/mlx/deep_dive_goldset.jsonl` 470 行 13 窓): 線 = 「Σd_w ≥ 0 かつ B が劣る向きの片側符号検定 p ≥ 0.05」(現行以上)。結果 = 13 窓全勝 (wins 13・losses 0)、K=40 の適合率 A 0.642 → ML 0.811・回収 0.344 → 0.540、判定 = 「現行以上 (合格) / 現行より良い」。**注意** (RP §0): 本番の前選びの ML は実際には効いていなかった (候補が 60 件に切られてから届くため素通し)・判定集の判定者は記録で確認できず (作成スクリプトの既定は Sonnet)・時間の向きの漏れ (副解析の学習外 3 窓は p=0.125 で有意でない)。出典 data/eval/rp5_4_deep_dive_2026_10_31/results.json。
- 本文: 週次深掘りの正解付きの精度は**記録なし**。AUD F8 (12-09、週次 id 25、【推定】): 節をまたぐ内容の混入 (5 節中 3 節目・5 節目)、出典欄が別の節の記事・Grok の投稿リンク (discord 型) で辿れない、本文の崩れ (意味不明な語)。点ごとの裏付け関門 (DEEP_DIVE_POINT_GROUNDING=1) は別の節の点を検出できていない。
- 失敗の型: 近いのは **B3** (一度付いた印の再検証がない)。AUD F8 の案: 節内の根拠 id 集合に属さない文の除去、出典は article_ids から原 URL を解決。

---------------------------------------------------------------------

## 9. PIR/SIR の照合と Daily Focus

(コード上の名前は pir だが、読むときは SIR。CLAUDE.local/メモリの規約)

### 9.1 SIR の照合 (signal-first、`src/pir/signal_match.py`・evaluator.py、定義は DB config key=pir 版 35)
- 出力: 記事 × SIR の該当 (entity_type='pir') → 件数・KPI・Spotlight・Daily Focus・常設の問いの根拠候補。
- 線・実測: **SIR 照合そのものの適合率の事前登録の線・正解集は記録なし**。AT §4.3 の「SIR の判定 正解率 ≥ 95%」は LLM 主題判定 (9.2) の行。12-09 AUD audit_pir.md は **担当が題・要約を読んで SIR ごと 6〜8 件を判定した概算 (±20pt、層化なし、【推定】)** のみ:
  - 良好: jp_company_breach 6/6・dprk_apt 6/6・general_agency_alert 7/7・geopolitical_cyber 5/6・china_apt 5/7・jp_targeted 5/7・geo_* 4 本 (約 85%)。
  - 低精度: minor_security_vendor_breach 2/7 (30 日 122 件)・critical_infra 4/8 (849 件)・sw_supply_chain 4/8・disinfo 2/6・integrated_cyber_ops 3/7・state_ransomware 4/7・apt_leak 2/4・ally_cyber_event 4/8 (619 件)・supply_chain_broad 3/8 (428 件)・minor_supply_chain 3/7 (420 件)・**emergency_alerts 1/7 (30 日 8 件)**。
  - Daily Focus の LLM が「本 SIR に該当しない」とした割合が高い SIR (独立の裏付け): minor_security_vendor 12/18 日・sw_supply_chain 8/17・broad 8/20・ally 8/21。
- 失敗の型: **B5 / 共通の型 ①**。F1 broad と minor_supply が同集合 (Jaccard 0.69、両方 347 件) / F2 emergency_alerts が本文全体の語に当たる / F3 語が text に出るだけで当たる / F4 actor 辞書の同名衝突 (ハンドルが APT 名に解決) / F9 high の 36% (219/609) はどの SIR にも該当しない (設計意図の可能性あり)。P12 (jp_targeted ⊂ jp_company_breach 96%) は 11-28 に直し済み (513 → 52 件、標本 5/7)。
- 未解決: SIR の定義の変更は API (config key=pir) 経由で、利用者の判断が要る。期日つきの旗なし。AUD の案は「題 + 要約 + category との AND」「broad と minor の統合」、評価は 150 件程度の Opus 正解で、とある (記録なし = まだ作っていない)。

### 9.2 SIR の LLM 主題判定 (`PIR_LLM_JUDGE`、概念 SIR 4 + geopolitical)
- 場所: src/pir/llm_judge.py、`pir_llm_judgments`。
- 線・実測: AT §4.3 「SIR の判定 正解率 (境界を除く) ≥ 95%」。i58 (10-10): **100% (26/26、境界除く)** = 件数が小さい (AT も「件数を増やす」)。s26 評価 (11-12、`pir_judge30.jsonl`): 標本 30 記事に組が 3 件のみで**判定不能** (探索値 全 32 組 0.9375 対 旧 0.969)。出典 data/eval/s26_eval/report.md。
- 文面の旗 PIR_JUDGE_SIR_WORDING (本番 1、11-28): 反転 2/100 = 2.0% ≤ 線 3% で 1 に (RP pir_judge_sir_wording.md、標本 100 = matched=1 全 36 + matched=0 64)。反転 2 件は Opus と 0/2 一致 (n=2 で判定不能)。数日 matched=1 の件数を見る (「前の週より増えていないか」) は記録なし。
- gold: `data/eval/pir_judge_gold_v2.jsonl`・`_v3.jsonl` 各 63 行 (判定者は未確認)。

### 9.3 Daily Focus (SIR 別の要点、朝のブリーフ)
- 場所: src/digest/pir_daily_focus.py・focus_v6.py・discord_brief.py・pir_brief.py。BRIEF_FOCUS_STRICT=1 (11-28)。
- 線 (AT §4.5): 事実の誤りを含む要点 ≤ 2%。実測 **27.5% (22/80、i58、10-11)**、旧の組み立て 32.5% — Opus 1 回の裁定は揺れが大きい (同じ出力が 16/80 と 26/80)。「済 (未達)」。
- 11-28 の厳格化: 該当しない要点 21 行 → 0、🔴 の割合 59% → 23% (再現、朝 20 本)。出典 RP delivery_audit_fixes_1128.md。
- 12-09 AUD F5 (21 朝 = 269 セクション、【推定】): 「該当しない」文を含むセクション 125 (46%)、全文がそれのみ 67 (25%)。厳格化後 (id 340 以降 10 本) でも 41/117 に NA を含み、全 NA が 28 残る (Discord では畳まれるが Web の payload には出る)。要点の中央値 667 字 (最大 3,317 字)。SIR をまたぐ同一記事の重複 (8 日中 8 組)。🔴 の 3/13 領域は新 PoC (medium 目標) が 🔴。**スパークラインは偽 (7 等分の placeholder、F7)**。
- 失敗の型: **B5**。
- 文ごとの裏付け関門 `PIR_FOCUS_CLAIM_GATE`: shadow、decide_by **2027-01-15**、11-28 判定 = on にしない (日次の要点は裏付けなしがほぼ無く誤発火 0/57、未学習の形はどれも線を満たさない → s27 で FA を学習してから測り直す)。10-11 の測定は検出 15/34 (44.1%)・誤検出 2/97 (2.1%)。AT 脚注: 本番では実質未稼働だった期間あり (config 未配線、11-18 に shadow 化)。

---------------------------------------------------------------------

## 10. 常設の問い (standing questions、台帳 kind=standing、10 問)

- 場所: src/assessment/standing.py・standing_scope.py・standing_proximity.py・question_frame.py・question_store.py、src/ui/services/standing_posture.py。旗: STANDING_SITUATIONS=1 (final)・STANDING_EVIDENCE_SCOPE・STANDING_EVIDENCE_PROXIMITY。
- 出力: 問いごとの見立て (leading 仮説) と確度、答えの claim、根拠件数、近さの内訳。
- 線・正解集: **答えの正しさの事前登録された線・正解集は記録なし** (AT に常設の問いの行なし)。見立ての安定 (§4.2)・向きの関門 (§5.1) が間接の指標。
- 12-09 AUD (読み取り、【推定】): 10 問すべて「評価済み supports/contradicts」を持ち確度は根拠に見合う、H-P1 の上限は有効 (F の「問題なし」)。一方 F7 向きの固着 (1 問 299 版)・moderate なのに「直接の証拠は乏しい」(別の 1 問)・no_change が 7 日で 453 行 (63%)・F8 根拠の「数えた件数」が assigned の 4〜6% (criminal-financial の問いは 126 → 5、counted=0 が 4 問) なのに source_basis=high が固定。画面の proximity が全行と厳格の 2 種で意味が混ざる。A1128 P10: 「答えが動いた」の 14/16 件が文言だけの改訂 (11-28 に直し済み)。A1128 P15: 常設の問い 10 問中 3 問で答えと見立て・件数が食い違い。
- 未解決: SOURCE_BASIS_COUNTED 12-12。

---------------------------------------------------------------------

## 11. 国別の情勢ボード (nation board: 攻撃者面・標的面・地政学面・概観)

- 場所: src/ui/services/situation.py (国別の面)・threat_operations.py・actor_threat.py・src/ui/api/overview.py (概観)。
- 共通: これらの面の**精度の事前登録の線・正解集は 12-09 の地政学面の標本を除き記録なし**。AT の「主題アクター 適合率 ≥ 90%」が攻撃者面の土台 (0.88 信頼できる経路 / LLM medium 61% = 集計から除外済み、標本数は AT に記載なし)。

### 11.1 地政学面 (involved_country 起点)
- 線 (事前登録 data/eval/nation_geo_face_1209/PREREG.md、正解を見る前に固定): R1 (題にその国の別名、または絡む国が 2 か国以下) の主題面の適合率 ≥ 0.85 かつ回収率 ≥ 0.85 (確認用の check 半分で判定、Wilson 下限 0.7 を目安)。
- 実測 (2026-12-09 夜、記事 × 国 98 件 = 14 か国 × 7、Opus 5.5 high 2 回独立・割れ 0): **正解の分布 subject 52 (53%)・involved 37 (38%)・unrelated 9 (9%) = 約半数 (47%) がその国の主題でない**。R1: 全体 適合 29/36 = 0.81 [0.65, 0.90]・回収 29/52 = 0.56 [0.42, 0.68]、check 適合 14/17 = 0.82・回収 14/26 = 0.54 → **R1 は不採用**。出典 data/eval/nation_geo_face_1209/PREREG.md 結果・labels.jsonl (98 行)。
- 失敗の型: **B1 / 共通の型 ①**。前提の数 (AUD F、PREREG): 30 日の posted で 2 か国以上が絡む記事は約 85%。地図の地政学レイヤー (victim_country_iso 起点、UA 100) と国別面 (involved_country 起点、UA 822) が同じ呼び名で 8〜200 倍ずれる (F10、【推定】)。サイバー言及レーン `cyber_mention` に AI・半導体・暗号政策が過剰点灯 (US 175 件中 159 が policy、10 件標本で 5 件は無関係、F8、【推定】)。
- 未解決: 次の案は規則でなく主題を直接付ける (a) LLM が主題国を 1〜2 か国付ける (要約の教師・プロンプトの変更)、(b) 記事 × 国の主題を logprob の問い + 特徴 + RF で判定 (別標本で確認)。**どちらも画面・API の変更を伴うので利用者の方針待ち、期日の旗なし**。

### 11.2 攻撃者面 (cyber、国の APT が主題の記事)
- 線: 一般の「主題アクター適合率 ≥ 90%」のみ (AT)。この面専用の線・標本は記録なし。
- 12-09 AUD F3・F4 (読み取り、【推定】): 米国 4 件すべて誤り (防衛側の機関・言及のみのアクターが `subject_actor_source='title'` の主題に残る)、CN の標本 2 件も同型。title 起源 614 行のうち理由欄が「主題でない・言及のみ・防衛側」と書く行は 27 (4.4%)。原因: 見出しの別名一致が LLM の主題判定の否定を上書き (`_attacker_face_rows` は title 起源を無条件に信頼)。RU・KP・IR の標本 8 件ずつは主題一致。F4 概観の active_apt (current 68) のうち窓内に主題として一度も出ないもの 43 (63%) = 言及起点が残る。F11 標的面の top actors は llm medium 36/435 (8%) と legacy 行を混ぜる (面ごとに基準が違う)。
- 失敗の型: **B6 / 共通の型 ①③**。
- 未解決: 期日つきの旗なし。AUD の案は title 起源でも理由欄の否定で主題を空にし防衛側機関を面から外す、概観を主題起点に反転。

### 11.3 標的面・概観・面間の件数
- 実測 (AUD F5・F6・F9、読み取り、【推定】): 件数は記事数で、事象 (root) に畳むと攻撃者面 CN 50 → 24、KP 38 → 27、標的面 JP 1,179 → 767、US 519 → 370 (CN の 50 件の 52% は 1 事案)。標的面 US の 29%・JP の 19% が重複判定で「分析に残した」行、analysis_only が JP 50・US 49。vulnerability の被害国付き 24 件中約 6 件は明白な誤り (Patch Tuesday を単一国に等)。`articles.victim_country_scope` 列は 30 日 3,018 行すべて空 (死んだ列)。概観の sectors/regions/nations は窓を created_at で切り (事象時刻の規約から外れる) analysis_only を除かない。発生日付き被覆 72% は disclosed を発生日に数えており真の発生日は 36% (F7)。
- 失敗の型: **B6 / 共通の型 ②**。正解集は記録なし。

---------------------------------------------------------------------

## 12. 日本の重要インフラ盤 (jp-ci-board)

- 場所: src/ui/services/jp_ci_board.py (`_collect_actor_items`・`_collect_article_buckets`)、src/cti/ci_posture.py、設計 docs/jp_critical_infra_board_design.md。
- 出力: NISC 分野ごとの近接度ラダー (静穏 → 予兆 → 標的化 → 侵害 (IT) → 制御系接近) と昇降 (changes)。
- 線・正解集: **記録なし**。ゲート (敵対性・canonical・報道クラスタ集約) の標本確認は設計書のみ。
- 12-09 AUD (読み取り + DB 実測、【推定】):
  - F1 (高): 「当分野を標的 (日本 N 件)」が世界の分野 × 日本全体の件数の合成で、分野別の事実ではない (例: ランサムウェアのグループの医療の日本被害は 0 なのに医療に「日本 7 件」)。標的化は医療 6・金融 5・政府 3 が同型。`victim_country_sectors` を使っていない。
  - F2 (高): 記事の分野でなく、被害組織の列に偶然入った名簿の組織で分野が決まる。board 観測 46 件中約 10 件 (22%) で記事の victim_sector と食い違い、headline の誤りが明白なのは 3〜4 件 (約 8%)。最上位段 (制御系接近) の誤りが 1 件、1 事案が 9/46 件 (6 分野) を占める型 (委託元・委託先・利用企業の列挙)。
  - 問題なし: 事務事故の除外・調査記事の除外・報道クラスタ集約・教義上の分野一覧 (Volt Typhoon 型は日本標的として出さない) は標本で効いている。
- 失敗の型: **B2 / 共通の型 ①③**。
- 未解決: 期日つきの旗なし (旗でなくコード修正)。

---------------------------------------------------------------------

## 横断の所見 (推定を含む、台帳化の優先度の材料)

1. 「線 + 別標本の測定」が揃っている部品: detect の分けた形 (REJUDGE-2)、claim の向きの関門 (40 件)、割当の supports/contradicts の適合率 (50 件)、割当 ML (200 組、規則の候補に限る)、深掘りの前選び (13 窓)、パターン版総括 (12 窓)、E2 (確認用 54 行)。いずれも標本は 13〜60 件規模で、判定者は Opus 5.5 のみ、人手の確認は記録なし。
2. 事前登録の線があるのに**結果が記録されていない**: SYNTHESIS_OVERALL_ASSESSMENT (期日 12-10 本日)・SYNTHESIS_CLAUSE_CHUNK (期日 12-04 超過)・CLAIM_DIRECTION_PROBE (正解がない)。
3. **線も正解集もない**: ACH の見立て・確度の正しさ、常設の問いの答え、国別の攻撃者面・標的面・概観の面、日本の重要インフラ盤、SIR 照合の適合率 (監査の目視概算のみ)、深掘りの本文、Spotlight・総括の絶対的な誤りの率 (AT で「未測定」)。
4. shadow / 判断待ちで残る旗 (RF の期日): LEDGER_SEED_CLUSTER_FILTER・LEDGER_SEED_PROBE・SYNTHESIS_HEADLINE_PATTERN・SYNTHESIS_OCCURRENCE_DISPLAY・SYNTHESIS_REST_CLOSING_COUNT・SPOTLIGHT_TAIL_V2・ARTICLE_SCOPE_GATE・CLAIM_DIRECTION_PROBE・SOURCE_BASIS_COUNTED = 12-12 / LEDGER_SEED_E2 = 12-19 (judging) / SYNTHESIS_OVERALL_ASSESSMENT = 12-10 / SYNTHESIS_CLAUSE_CHUNK = 12-04 (超過) / PIR_FOCUS_CLAIM_GATE = 2027-01-15。停止 (off、再開条件なし): LEDGER_DUP_RESCUE・LEDGER_JP_IMPLICATION・SLOT_PIR_COMPACT・SLOT_CHAIN_GROUPING・SPOTLIGHT_GRAPH_CONTEXT・BRIEF_SYNTHESIS_LINE・SYNTHESIS_ANCHOR_RELATIONS。
5. 読み取りの限界: data/eval/s26r_mk/SWITCH_GATE_REVIEW.md・detect_goldset の判定者・pir_judge_gold の判定者・A1128 の Opus 判定の生データ (data/eval/output_audit_1128/) は直接確認していない (CM・docs の転記)。audit_1209 の数値は担当の推定を含み、H1 以外は裏取りされていない。

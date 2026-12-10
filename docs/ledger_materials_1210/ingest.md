# 精度の台帳 素材: 取り込み・判定系の部品 (調査 2026-12-10、読み取りのみ)

凡例: 【事前】= 事前登録された線 / 【実測】= 値 / 【同標本】= 設計・調整に使った標本と同じ / 【別標本】= 調整に使っていない標本 /
【推定】= 調査者の読み。出典はリポジトリ相対パス (docs/replay_prereg = P、data/eval = E)。
最上位の横断出典: docs/accuracy_targets.md (§4 の目標値と現状値の表。2026-11-28 承認。以下 AT と略)。
ただし AT の現状値は更新が止まった行がある (10 月の値のまま)。部品ごとに「最新」の日付を書いた。
正解は特記なき限り **Opus (5.5)** の盲検裁定。人手の正解は記録なし (人が付けたものは見つからなかった)。

---

## 1. triage (平たい / PIR 駆動)
- **場所**: src/tools/article_triage.py、src/tools/triage_flat_rubric.py (平たい、本番 `TRIAGE_FLAT=1` = 10-12 から)。PIR 駆動版 (`_build_prompt_pir_driven`) は本番に届かない (CLAUDE.md §7 10-30 注記)
- **出力**: 記事の importance (high / medium / low) と落選理由。low は取り込まない (`triage_rejections`)
- **指標と事前登録の線**
  - AT §4.1: 重い取り違え (正解 high/medium を low) ≤ 2%、正解率 (境界除く) ≥ 95%。これは目標であって個別の prereg の線ではない
  - s26 評価 (P/s26_eval.md §6-1): T1 重い取り違え 0 件 (1 件でも不合格) / T2 正解率 Wilson 下側 ≥ 0.85 かつ s24ci65 と McNemar で悪くない / T3 取り込みの取りこぼし 0 件
  - 基準の明確化 c1・c2 (P/triage_rubric_clarify.md, triage_rubric_c2.md): 2 回の Opus の importance の割れ ≤ 2/106 (c2 で改めた線)、鍵との一致 ≥ 0.90、生成の正解率が下がらない、重い取り違えが増えない
  - ML 置換 (P/triage_probe_ml.md): ML の正解率 ≥ 0.962 かつ重い取り違え ≤ 3
- **最新の実測**
  - 平たい triage (本番): 正解率 0.972 (103/106、境界除く) / 重い取り違え 3 / 過大 0 (11-27、P/triage_value_probe.md)。AT は 96.2% (102/106)・重い 0・過大 4 と記載 (E/C6_flat_triage_gold_report.md 由来、数え方が違う)。全 150 件では正解率 0.907 (重い 7)。【同標本】triage_gold_flat_v1 は基準 (flat rubric) の調整にも使われた
  - 別標本 (E/triage_train_1128、新 228 件、11-28): 本番の生成 0.991・重い 1 (P/triage_probe_ml.md、探索値)
  - s26r の評価 (P/s26_eval.md §23、11-14): T1 = 1 件 (重い取り違え) で不合格。s24ci65 も同じ記事で同じ誤り。利用者判断で線未満のまま採用
  - c2 (12-03、Opus 425 回、P/triage_rubric_c2.md): 割れ d(c2)=0/106 (合格)・鍵一致 25/25・対照 60/60・生成の正解率 0.896→0.906 (合格)、**重い取り違え 現行 1 → c2 2 で不合格**。基準文は変えず、s27 の教師は現行の文の正解で作る
  - c1 (11-28): 境界の率 0.276→0.172 で線 (≤0.138) 未達、生成の正解率が下がり不合格
- **正解の出どころ**: E/triage_gold_flat_v1.jsonl (150 件・境界 44、Opus 5.5 中、題+概要入力) / gold:triage_fresh_s26 (150、境界 39) + supp (70) 合計 220、`data/eval/triage_fresh_s26/` (Opus、本番の保存本文から入力) / E/triage_train_1128 (学習 318 件)。triage_fresh_s26 は本番を通った記事だけ = 生存者の偏り (P/triage_gold_s26.md §2.1: 落とした記事の取りこぼしは測れない)
- **既知の失敗の型**: 境界の記事に重い取り違えが集中 (AT: 境界込みで i58 5/95・s22 8/95、境界除く 0/40)。業務停止の条件の無視・「ロシア」の語への反応 (AT)。取り違え 27 件中 25 件が境界 (triage_rubric_clarify.md)。本文が確認画面の文だけで low にする型 (`TRIAGE_BLOCKED_MATERIAL`)。**入力の食い違い**: 正解は題+概要、判定特徴は本文で、評価値が食い違う (triage_probe_ml.md)
- **未解決 / 判断待ち**
  - 「落とした記事」の取りこぼしは固定の母集団で測れていない (記録なし)
  - ML 置換 (速度 4.4 倍): 不合格 (正解率 0.858)。速さは今は不要として保留
  - 旗: `TRIAGE_BLOCKED_MATERIAL` shadow (decide_by 12-04、0 件なら撤去候補。期日超過の可能性)、`TRIAGE_DECISION_REUSE=1` (shadow 一致 250/251、11-27)、`TRIAGE_SHADOW_PER_RUN=0` 停止、PIR 駆動 prompt は本番に届かないまま

## 2. 地政学の救済 (geo_rescue)
- **場所**: src/pipeline/geo_rescue_judge.py / geo_rescue_v2.py / geo_rescue_learned.py / geo_rescue_cues.py / geo_rescue_shadow.py、config/models/geo_rescue_model.json (学習版)
- **出力**: triage が地政学を理由に low とした記事を救うか (medium 止まり、`GEO_RESCUE_MODE=analysis` で分析専用 `analysis_only='geo_rescue'`)。戦域ヒント (`INGEST_GEO_THEATRE_HINT`) は題・概要の語で取り込む別経路
- **指標と事前登録の線**: 救う率 (正解 yes での回収) ≥ 0.70 かつ pir − 20pt、誤救済 ≤ 20%、標本全体の救済率 ≤ 50%、保持 ≥ 90% (P/geo_rescue_judged.md §7、P/geo_rescue_measure.md §6)。学習版の採用条件 (P/geo_rescue_learned.md): 食い違い行の正答 学習版 > v2、推定回収 学習版 ≥ v2、推定誤救済 学習版 ≤ v2 + 5pt。戦域ヒント: 価値あり ≥ 80% かつ Wilson 下限 ≥ 0.65 (P/geo_theatre_hint.md)
- **最新の実測**
  - pir 単独 (10-29〜30、E/geo_rescue_measure_2026_10_30/verdict.json): 不合格。【同標本】探索 196 件の結果から問い・しきい値を設計した
  - v1 (Q1∧Q2、E/geo_rescue_judged_2026_10_30/verdict.json): 435 標本・正解 yes 49 / no 386。回収 0.796、**誤救済 22.0% (線 20%) で不合格**、保持 0.965
  - v2 (影の記録 → 盲検、11-16、E/geo_rescue_shadow_2026_11_15/RESULT.md): 枠 2,026・標本 429・正解 yes 149。回収 0.763 (線 0.70 は満たすが pir 0.993 − 20pt = 0.793 に届かず **FAIL**)、誤救済 12.1%、救済率 34.7%、κ 0.933 (60 行)。flat は回収 0.155・誤救済 1.8%。【別標本】新しく抜いた標本。ただし利用者判断で v2 を本番採用 (CLAUDE.md 11-16)
  - 学習版 (11-27、P/geo_rescue_learned.md): 食い違い 60 行の正答 学習版 46 / v2 14、推定回収 0.960 / 0.833、推定誤救済 22.9% / 21.7%。3 条件すべて **採用**。標本 120 (食い違い 60・一致 60)、確信なし 64/120 (境界が多い)。参考: 学習版 CV 回収 0.853・誤救済 15.4% (同標本調整の見込み)
  - 戦域ヒント (11-28、P/geo_theatre_hint.md): 価値あり 54/58 = 93.1%、Wilson 下限 0.836 → 合格、`INGEST_GEO_THEATRE_HINT=1`。題だけの照合 = 発火の下限、量約 1.3 件/日
- **正解の出どころ**: E/geo_rescue_judged_2026_10_30/gold*.jsonl (v1/v2 の定義 gold_v2_definition.md)、E/geo_rescue_shadow_2026_11_15/gold.jsonl + definition.md、E/geo_learned_1124/、E/geo_theatre_hint_1128/。すべて Opus
- **既知の失敗の型** (E/geo_rescue_shadow_2026_11_15/RESULT.md 中身の読み): 取りこぼし = 和平協議・首脳外交・注視国どうしの連携 (約半分、問いが「発言・外交」を行為として拾わない)、軍事・戦域、入力の不良 (ボット検証画面・題と本文の不一致)。誤救済 = 論評・注視国の関わらない米国内の話・発言だけ。v1 は P(Q1) の分布が飽和して AUC 0.54 (E/geo_rescue_judged_2026_10_30/error_analysis.md)。入力が要約の行は回収 0.691 (本文より低い)
- **未解決 / 判断待ち**: 学習版の誤救済は 22.9% と高い (線は v2 比 +5pt のみで絶対線なし)。学習版 `=1` は採用済み。しきい値 0.3 (s26r) は同標本の事後の値で、新標本確認は宿題 (CLAUDE.md 11-17)。旗: `GEO_RESCUE_DECISION_REUSE` shadow (judging、decide_by 12-05)、`GEO_RESCUE_DEFER` shadow (judging、同)、`GEO_RESCUE_SHADOW_PER_RUN=0` 停止。s27 切替で Gemma 4 書式のしきい値 (`geo_rescue_model_gemma4.json`: CV 回収 0.907・誤救済 15.8%) に移行予定

## 3. 要約 (summarizer)
- **場所**: src/pipeline/summary.py、prompts/briefing/summarizer.j2、関門 src/pipeline/summary_repetition.py・summary_meta.py・summary_grounding.py、薄い本文関門は §8
- **出力**: summary / BLUF / importance / category / TTP / 被害情報 などの JSON
- **指標と事前登録の線**: AT §4.2: 事実の誤りを含む要約 ≤ 2%、重要事実の欠落 ≤ 10%。s26 評価 (P/s26_eval.md §6-2): S1 重い誤り 点推定 ≤ 0.065 かつ上側 ≤ 0.12 かつ s24ci65 との差の上側 ≤ +0.05 / S2 欠落 ≤ 0.207 / S3 薄い本文の層で s24ci65 以下 / S4 TTP 裏付け ≥ 0.71 (Wilson 下側 ≥ 0.55) / S6(ii) 暴走 ≤ 16/300
- **最新の実測**
  - i58 (10-11、AT): 中核の誤り 6.5% (6/92 境界除く)、欠落 20.7% (19/92)。Opus 5.5 全件裁定、学習記事と Grok 発を除く
  - s26r (11-14、P/s26_eval.md §23): **S1 重い誤り 15.8% で不合格** (s24ci65 は 16.7% でこちらも線を超える)、S6(ii) 21/300 > 16 で不合格。比較では S5 盲検 89:48 (p=0.0006)、S4 TTP 裏付け 94% 対 38%、S6(i) 2 対 7 で s26r が上。**事前登録の判定は不合格のまま、利用者判断で採用**。s26r 固有の欠陥: 長文 (1.5〜2 万字) で同文反復 7/300 (→ `SUMMARY_REPETITION_GUARD`)
  - 現行 AT の最新行は 10-11 の値で、s26r 以降の絶対率の再測定は **記録なし** (s27 の教師・評価待ち)
- **正解の出どころ**: gold:rp9_frozen 150 (E/rp9_frozen、層 5×30)、`data/mlx/measure_C2a.py` の全件裁定 (Opus 5.5 中)
- **既知の失敗の型**: 本文がタイトルと「Listen/Watch」だけでタイトルから中身を作る (薄い本文)、停戦の対象の反転・所属の取り違え・主体の取り違え・肩書きの格上げ (AT)。欠落の中身は被害の対象・件数と記事の結論。要約へのメタ文 (重要度の理由づけ) の混入 (0.8%、`SUMMARY_META_GUARD`、27/27 で合格 → 1、P/shadow_replay_1127.md)。Grok 薄い投稿の本文に無い数字・日付の付け足し (`GROK_SUMMARY_GROUNDING`: 4/40 で不合格 → 11-28 撤去)
- **未解決**: 絶対線 (誤り ≤ 2%・欠落 ≤ 10%) は未達のまま。s26r 後の再測定なし。`HOSTILE_PROMPT_FRAMING` shadow (線未設定、decide_by 12-04)、s27 の教師で要約基準 v8r8 を使う

## 4. 翻訳 (body_translator) と保持行
- **場所**: src/cti/body_translator.py・translate_passthrough.py・translate_retain_rules.py・translate_json_shape.py・translation_fidelity.py、src/pipeline/title_translation.py。`step:article_translate` / `step:actor_sync` は **n20rd** (版 52 以降)
- **出力**: 本文の和訳 (body_ja)。崩れ・識別子化けは保存させない (`TRANSLATE_FIDELITY_GATE=ident`)
- **指標と事前登録の線**: n20 評価 T1 重い問題の率 Wilson 上側 ≤ 5% (200 チャンク、重い 3 件以下で合格)、T2 26b 比で有意に悪くない、T3 JSON 混入 0/200、T4 写し ≤ 1 件 (P/n20c_translate.md §6)。素通し: clean 84 窓で重い誤りの窓の差 (pt − raw) ≤ 2・dpo 36 窓で pt ≤ raw・URL 消失が増えない (P/translate_passthrough.md)。中露語: 層ごと p ≤ 10% かつ上側 ≤ 25% で合格 (P/cnru_translate.md §6)
- **最新の実測**
  - 26b (n 系初版、10-11、AT): 重い問題 17.1% (18/105 境界除く)、境界込み 30.7%。固有名詞・数字の 1〜数文字の化けが 35%。目標 ≤ 5% は未達
  - n20 系 (P/n20c_translate.md §14・§15、11-14〜16): n20r 重い誤り 55/240 = 22.9%、n20rd 20/120 = 16.7% (同じ窓の対で n20r のみ 11・n20rd のみ 6、p≈0.3 で有意差なし)。**T1 (≤5%) は不達のまま、T3・T4 は結果を見た後に数え方を改訂** (事前登録の強さなし)。利用者判断で採用。CLAUDE.md の 11-14 行は n20 の盲検で 21.6% 対 26b 40.1% と記載 (n20r の値、別の測定)
  - 素通し (11-16、P/translate_passthrough.md): 120 窓・Opus 117 窓判定。clean 重い誤り raw 9 / pt 5、dpo 22 / 16、URL 消失 10+1 / 2+1 → 全条件合格、`TRANSLATE_RETAIN_PASSTHROUGH=1`。揺れの目安: 同構成 2 標本で片方だけ重い窓 12
  - 中露語 (P/cnru_translate.md): 結果の記録なし (標本の抽出・採点の実施記録を見つけられなかった)
- **正解の出どころ**: Opus 盲検 (チャンク単位、A/B 入れ替え)。標本は 200 チャンク層化 + 和訳 50 件 (actor_sync_holdout.json)、passk_tr_1116 の 120 窓
- **既知の失敗の型**: 固有名詞・数字・識別子の化け、段落の欠落、非英語原文の写し、URL 行の欠落・書き換え、URL だけの窓での本文の創作、保持行 (URL・コード・タグ行) を写しと誤検出 (約 11% の正訳が捨てられる → `TRANSLATE_ECHO_EXEMPT_RETAINABLE=1`)。インドの数の単位の取り違えは記録だけで撤去。中国語のまま残る見出し 7/610 (`TITLE_ZH_RETRY` shadow)
- **未解決**: 絶対線 (≤5%) 未達のまま運用 (16.7% 前後)。`TRANSLATE_RETAIN_LINES_V2` shadow (decide_by 12-04、条件記載なし)、`TITLE_ZH_RETRY` shadow (12-05)。n20rd 後の翻訳の再測定計画は記録なし

## 5. 深刻さの軸 (severity_axes) と importance_v2 (S1〜S3 導出)
- **場所**: src/cti/severity_axes.py (軸 12 欄の LLM 抽出、`AXES_FROM_BODY=1`、s26r)、src/cti/importance_v2.py (決定論の導出、RULE_VERSION `2026-10-24.12`)、importance_v2_inline.py、vuln_extra_basis.py、routing_v2.py
- **出力**: 軸 (範囲・性質・確認・規模・悪用・行為者・標的・回復可能性 ほか) → S1/S2/S3 と根拠 (basis) → alert/vuln/japan_watch の配信
- **指標と事前登録の線**: AT §4.3: 軸 各欄 ≥ 80%・平均 ≥ 85%、S3 の見逃し ≤ 2%、S3 適合 ≥ 80%、深刻さ正解率 ≥ 85%、S3↔S1 取り違え ≤ 1%。s26 評価 X1 (各欄点推定 ≥ 0.80 かつ平均 ≥ 0.85 かつ平均の下側 ≥ 0.80) / X2 退行なし / X3 S3↔S1 ≤ 1 件 (P/s26_eval.md §6-3)
- **最新の実測**
  - 軸 (i58、10-10、AT): 平均 87.2% (範囲 86・性質 82・確認 84・規模 93・悪用 95・行為者 87・標的 83)。Opus 正解 387 件 (学習記事を除く)
  - s26r 軸 (P/s26_eval.md §23、11-14): **X1 不合格** (recoverability 0.789 < 0.80。s24ci65 は 0.733)。不一致の多くは unknown / not_applicable の定義の境目で S3 の付与が変わる記事は 0
  - S3 見逃し (10-10): 無作為 200 件・境界除く 0/200 (区間 0〜1.9%)、境界込み 4/200 (E/severity_random_v3.jsonl)。S3 適合 v4 本番の軸 75.2% / 正解の軸 81.1%。正解率 測定用 85.8% / 無作為 89.2%。S3↔S1 1/387
  - **alert (配信) の見逃し**: 回収 0.355 (AT、AT-5 重み付き・境界除く 152 件・正解 alert 71)。11-28 の probe 試験 (P/alert_severity_probe.md §9) で 今のコード R は回収 0.347・適合 0.757、問い + しきい値 Q は回収 0.580・適合 0.506 (適合の下限 0.61 で線 0.80 未達) → **どの腕も線 1 不合格、S3 の規則は今のまま**。目標 (見逃し ≤ 5%) とは大きく離れている
  - 被害件数の読み (VICTIM_COUNT_SCOPED、11-28): 変わる 10 件で規模の帯の一致 old 4/10 → new 10/10 (母集団 21 日・同標本設計) → 本番 1。Q1 (件数を意味の問いで読む) の prereg は 12-05 以降の結果記録なし (P/alert_victim_count_q1.md に結果節なし)
  - importance の low への寄り (s26r、P/s26r_importance_shift_stage2.md、11-28): 不一致 86 件で D_s=58 / D_o=28、正解 high → s26r low 0 件 → **受容**。low 率 36.4% → 61.2%。正解 high/medium → low は 31 件あり日本の組織の自社公表の漏えいに寄る (報告用)
  - 日本の組織の被害の importance 基準 (v8r5 / v8r8): v8r5 rev2 は境界 9/42 (線 ≤9、ちょうど線上) で合格、v8r8 rev2 は 10/48 (線 ≤10、線上) で合格 → s27 教師の基準。いずれも 2 回目で、1 回目は不合格 (v8r5 18/71 > 15、v8r8 11/42 > 9)
  - `JP_VICTIM_IMPORTANCE_FLOOR`: 1 回目 p=0.48 (Wilson 下限 0.28、境界 50/71) で不採用、v2 (見出しの攻撃の語) の 12-01〜10 標本での判定は **結果の記録なし** (decide_by 12-12、judging)
- **正解の出どころ**: Opus 裁定 (軸 387 件・無作為 200・測定用・v4/v5_final 437 ほか、E/severity_random_v3.jsonl、E/i58_severity_eval_v1.jsonl、gold:axes_s26_1112 は 90 記事×12 欄)、AT-5 は E/at5_alert_gold/
- **既知の失敗の型**: 要約に件数が無く規模不明、国家系の新しい道具を被害者なしと読む、サプライチェーン攻撃を悪用でないと読む、まとめ記事の S3、配布経路の汚染 (AT)。アラートの見逃しの重みの 71% が 1 層 (B4) に集中し半分近くは製品定義と rubric の食い違い (AT)。件数の抽出: 会員数・利用者数を被害数に数える (`VICTIM_COUNT_SCOPED`)。recoverability の矛盾 (被害ありなのに not_applicable)
- **未解決**: S3 の絶対値の再測定が s26r 後に無い (最新の i58 / 版 .8 は旧モデルの値)。`AXES_RECOVERABILITY_FIX` は 0 (s27 で軸ごと外す利用者判断、prereg P/axes_recoverability_fix.md に結果の記録なし)。`AXES_LOW_JP_BREACH` shadow (decide_by 12-05、GPU 再現未実施)。`RECAP_EVENT_DATE_NULL` shadow (12-12)。`EVENT_DATE_SOURCE_RULE_ONLY` shadow (12-12、76 行 = 0.84%)。`SEVERITY_C_SHADOW=0` 停止 (深刻さ C の適合 0.69 は A に届かず)。alert の回収改善 (alert_japan_urgent_d1 の rubric 定義の決定後の測り直し) は未着手の記録

## 6. 被害国 (victim_country) / 関与国 (involved_country) / 主題アクター
- **場所**: src/cti/victim_country_gate.py・victim_country_fill.py・victim_org_filter.py / involved_country_gate.py / subject_actor.py・subject_gate.py・subject_kind_gate.py
- **出力**: 被害国 ISO、関与国のリスト、記事の主題アクター (信頼できる主題経路)
- **指標と事前登録の線**
  - 被害国の関門 (非インシデント∧被害組織なし → 落とす): 適合率 ≥ 95% (AT)
  - 被害国の補完 `VICTIM_COUNTRY_FILL` v2: 精度 ≥ 95% かつ Wilson 下限 ≥ 0.85 かつ層 A の誤り ≤ 1 (P/victim_country_fill_v2.md §5)
  - 関与国: 回収 ≥ 80%、適合 (未設定、案 ≥ 85%) (AT)。学習器の置換: 問いありが (a) +0.05 かつ (b) +0.02、JP を落とさない (P/involved_country_choice.md §4)
  - 被害者役の問い (victim_role / victim_choice probe): 外すべきを外す ≥ 0.50 かつ 正しいのを外す ≤ 0.03 (P/victim_choice_probe.md §4)
  - 主題アクター: 適合率 ≥ 90% (AT、線は目標)
- **最新の実測**
  - 被害国の関門: 98.6% (138/140、10-11、【同標本】関門設計に使った 140 件を除く過去 90 日) (AT、E/ 測定は data/mlx/measure_C1.py)。関門を通った残りの値の誤り 81.4% (35/43 被害組織あり) → `VICTIM_COUNTRY_GATE_KEYWORD` で別標本 120 件: main 層 損失 0/34・誤り 55 件中 34 件修正、jp 層 損失 0/13 (再測定後合格)
  - 被害国 補完 v2 (11-28): 全体 46/47 = 0.979、Wilson 下限 0.889、層 A 誤り 1 → 合格、本番 `VICTIM_COUNTRY_FILL=1`。V1 (履歴なし) は 20/20 = 1.0 (下限 0.912) で V2 との差は 365 日で 2 件のみ。11-27 の旧規則は 33/62 で不合格だった
  - 関与国: 回収 94.2% (325/345)、適合 69.1% (325/470) (i58、10-11)。関門 (10-15 on): 適合 87.0%・回収 81.7% (【同標本】)、調整外 Opus 143 件 (B4) で適合 62→82%・回収 99→94%・JP 誤落ち 0 (E/C1_icg_tune_report.md)。学習器試験 (11-27): 記事単位の完全一致 (a) 0.765 → (c) 0.879 だが (c)−(b)=0 で**不合格**、さらに +11.4pt は関門前の古い値との比較で見かけ (訂正: 関門後の新 150 件で食い違い 7 記事のみ)
  - 被害者役 (victim_role / victim_choice): 外すべきを外す 0.672 (11/15) / 正しいのを外す 0.247 (49/124) で線 ≤0.03 に遠く **不合格**。2 回目の規則 (地政学で被害組織を全部外す): 0.321 / 0.014 で不合格
  - 主題アクター: 0.88 (信頼経路)・LLM medium 61% (集計から除外) (AT)。測定日・標本件数は **記録なし**
  - `SUBJECT_KIND_GATE` (種別 advisory/stats/roundup の主題を指標から外す): 記事全体の主題でない 10/12 (線 ≥9) 合格 → 1 (P/shadow_replay_1127.md、n=12)
- **正解の出どころ**: Opus。関与国は `data/mlx/measure_c2d.py` の 150 件 (地政学・政策 130 + サイバー 20)・A2 の 70 記事・B4 層化 150 ほか。被害国の関門は 140 件 / 120 件
- **既知の失敗の型**: 被害国 = 被害組織の欄に被害者でない組織 (防衛・政策記事の機関名・発行元) が入る、発行元の国を被害国と混同 (publisher_country、jp 層 8/13)、本社が別の国の多国籍企業を US にする履歴の規則の誤り、取引所など単一の本拠国のない組織。関与国 = 列挙されただけの国を付けすぎる (6 か国以上が付けすぎの約半分)、サイバー記事は欄が空が正なのに付ける。被害者役の問いは 1 問目「被害組織はいるか」が明らかな侵害の記事にも「いない」と答える
- **未解決**: 関与国の適合 87% は目標案 85% は超えたが同標本調整 (調整外 82%)。被害業種の誤り 66.7% (44/66) は対処見送り。`DEDUP_VICTIM_ORG_V2` / `DEDUP_VICTIM_PRIMARY` は shadow (12-05 期日)。`ORG_IDENTITY_CONTEXT_WINDOW` は s27 切替時に再学習と同時

## 7. IOC / TTP 抽出 (ttp_evidence)
- **場所**: src/cti/ttp_evidence.py (本文裏付け関門 `TTP_EVIDENCE_GATE` = on、件数歯止め `TTP_LIMIT` = on)、src/cti/ioc_extractor.py・ioc_llm_verifier.py・ioc_victim_filter.py (`IOC_VICTIM_HOST_FILTER=1`)、辞書 data/cti/attack_techniques.json
- **出力**: LLM が付けた ATT&CK 技術のうち本文に ID・技術名・言い回しの裏付けがあるものだけ残す / IOC の検証
- **指標と事前登録の線**: TTP 適合率 ≥ 80% (AT)。s26 評価 S4 ≥ 0.71・Wilson 下側 ≥ 0.55 (P/s26_eval.md §6-2)。IOC 検証 I1: s26 の誤り ≤ s24ci65 かつ重い誤り 0 (n=30)
- **最新の実測**: 関門後の適合 0.70 (Opus 盲検、AT、日付は 09-27 の導入時 = docs/research/event_knowledge_graph.md §19 の元データ。LLM 素の TTP は裏付け 3〜4 割)。s26r の TTP 裏付け 94% 対 s24ci65 38% (11-14、P/s26_eval.md §23。n は **記録なし**)。`TTP_LIMIT`: 300 件の通しで 20 件以上 0 件、語の裏付けのある技術の脱落 3〜4/300 (10-24、CLAUDE.md §7)。IOC 検証 (印を揃えた測り直し、11-17、P/s26_eval.md §28): s26r 誤り候補 3 (重い 3) / s24ci65 2 (2) → **I1 ioc 不合格** (被害組織の正規ドメイン・自社サイトの URL を keep する型、s24ci65 も同じ記事で同じ誤り)
- **正解の出どころ**: Opus 盲検 (TTP は 09-27 の標本、IOC は gold:ioc_s26_1112 30 入力)
- **既知の失敗の型**: 定番の技術を当て推量、同じ一節を 30 技術に使い回す (引用の使い回し)、連番の捏造 ID、辞書が enterprise のみで ICS (T08xx)・Mobile の実在 ID を弾く (11-28 に辞書追加、本番は次回同期まで未反映の可能性)。IOC: 被害組織の正規ドメインを IOC として残す、CVE を IOC 検証で扱う (CVE の羅列 14 件を keep)
- **未解決**: TTP 適合 0.70 は目標 0.80 未達で、最新の再測定は記録なし。IOC は I1 不合格のまま関門 (`IOC_VICTIM_HOST_FILTER`) で対処

## 8. 薄い本文の関門 (thin body)
- **場所**: src/pipeline/briefing.py の `_degenerate_body_reason` ほか (`THIN_BODY_GATE`=1 決定論の 1 段目、`THIN_BODY_PROBE`=1 logprob の 2 段目、`Step.THIN_BODY_JUDGE`)、src/pipeline/thin_body_recovery.py、src/tools/block_page.py
- **出力**: 本文が実質ない (タイトル + Listen/Watch・確認画面) なら要約せず機械変換へ
- **指標と事前登録の線**: A (s26 系・R3 較正の閾値) の誤発火 ≤ 3%、回収が s24ci65 と同じ記事で McNemar により有意に悪くない、`thin` (境界除く) < 20 件なら回収は判定不能 (P/thin_body_s.md §6、P/s26_eval.md §6-6)。B (見直しの閾値) を採る条件は P/thin_body_s.md §6.3 (回収差 McNemar p<0.05・誤発火差上限 +1.0pt・B の誤発火 ≤ 3%)
- **最新の実測**: 別標本 p2b 99 件 (調整外、10-11): 2 段構成の回収 70.4% (19/27)・誤発火 1.4% (1/72) (AT)。版 44 (10-28): 回収 67%・誤発火 0.6%。s26r (11-14、P/s26_eval.md §23): R3 較正 0.407 で誤発火 0.8%・回収 84% → 合格 (閾値の取り違えを道具の誤りとして訂正後)。新判定集 gold:thin_fresh_1103 は 150 件 (content 112 / thin 26 / boundary 12、E/thin_fresh_1103/gold.jsonl)。THIN-JUDGE (A 対 B) の判定結果 (SW-THIN の可否) は **記録なし** (prereg 末尾は空、変更履歴に B の閾値宣言もなし)
- **正解の出どころ**: Opus。R3_thin.jsonl 250 key、版 44 測定集 216 行、gold:thin_fresh_1103
- **既知の失敗の型**: 決まり文句 (Video / Listen / Register 等) が長い記事の末尾にあるだけで落とす (10-30 に本文 600 字未満に限定、561 件が分析外だった)、確認画面の文 (block_page) の語が増え続ける、後から取れた本文の回収 (`LATE_BODY_PROMOTE`)。S3 の薄い本文層の再発確認は件数のみ
- **未解決**: THIN-JUDGE の判定の記録、s27 での較正のやり直し (Gemma 4 書式は thin 0.562 の項あり: `probe_thresholds.json` の `s26r@gemma4`)

## 9. 日本関連性
- **場所**: src/cti/japan_relevance.py (判定の SSoT)、src/cti/relevance_ml.py (ML カスケード、`RELEVANCE_JP_CASCADE_LLM=0` で LLM 段停止)、src/cti/ingest_relevance.py (取り込みヒント `INGEST_RULE_V2=1`)
- **出力**: 日本関連 (被害・標的) の記事か (japan_watch 配信・取り込みの根拠)
- **指標と事前登録の線**: 回収 ≥ 98%、適合 ≥ 90% (AT。個別 prereg の線は **記録なし**)
- **最新の実測**: 回収 ≈97.0% (10-11、母集団へ外挿、粗い区間 48〜99%、判定外 20,309 件を層別 100+50 件、E/c2b_japan_gold.jsonl 300 行)、適合 95.1% (137/144、区間 90.3〜97.6、判定 1,548 件から無作為 150)。いずれも Opus 正解。【別標本】だが旧モデル・10-11 時点。再測定の記録なし
- **既知の失敗の型**: 見逃し 2 件は対日の情報工作・経済的威圧。誤検出 7 は防衛政策・外交・行政処分 (被害者なし) が主。死角: 日本の語も JP タグも無い記事は薄い層 50 件でしか拾えない。ML カスケードの LLM 段は 11-07 に停止 (影の記録のみ)
- **未解決**: 区間が広い。`JAPAN_WATCH_PUSH_CONFIRMED=1` (7 日の当て直しで約 10.9 件/日、軸が無い 37/136 件は push しない) の push 適合の測定は **記録なし**

## 10. 記事の種別 (article_kinds) / まとめ記事 (roundup)
- **場所**: src/cti/roundup_detector.py (見出しの語 + LLM 種別の SSoT)、src/cti/article_classifier.py、src/pipeline/roundup_guard.py、`EVENT_KIND_DIGEST_OVERRIDE=1` (日報・ニュースレター)、`ROUNDUP_IMPORTANCE_CAP=title`
- **出力**: 記事の種別 (breach/advisory/stats/roundup 等)、まとめ記事は群化・統合・重要度の上限から除く
- **指標と事前登録の線**: まとめ判定の正解率 ≥ 95% (P/roundup_accuracy_1128.md、AT の目標)。event_kind 回帰: s26 評価 K1 は重み付き正解率が s24ci65 の 0.977 を下回らない・roundup の回収が 34/35 を下回らない (P/s26_eval.md §6-8、判定集は tainted のため回帰の目安のみ)
- **最新の実測**: 11-28 (s26r): 正解率 97.0% (97/100)、母集団重み付き 99.8%、適合 92.5% (37/40、Wilson 80〜97%)、再現 100% (37/37、非まとめ層 60 件のため見落とし上限約 6%)。Opus 5.5 2 回独立・割れ 0。【別標本】。旧値 90% (09-03)。見出しの題の判定 U2: 適合 24/25 → 24/24・回収不変 (正解 200 件、E/U2_roundup_fix_report.md)、過去 30 日の当たりは 232 → 196 (外れた 36 件は目視で誤検出)
- **既知の失敗の型**: 誤り 3 件はすべて LLM kind の過剰適用 (単一テーマの定例記事)。日報 (World Brief・【資安日報】) が筆頭の話題の事象に誤統合 (11-22 に強い印で上書き)。「第N回」・weekly 等の語の誤検出 (11-22 修正)。まとめ記事に high が付く (U1)
- **未解決**: 非まとめ層の追加標本 (再現率を締める) は未実施。種別を特徴に持つ ML の学び直し (S26-J-ML) の結果は記録なし。記事種別の SSoT が辞書 (roundup_detector の語) と LLM 種別に分かれている点は意味の関門 (`ARTICLE_SCOPE_GATE`、shadow、P/semantic_gates_v1.md) へ置換検討中 (判定は 12 月以降)

---

## 全体メモ (調査者の推定を含む)
- 事実: 事前登録で「不合格」だった部品が、利用者判断で線未満のまま本番採用されている (s26r の要約・axes・pir_judge、n20r/n20rd の翻訳 T1、geo_rescue v2、n20 の triage T1 =1)。台帳には「事前登録の判定」と「採用の判断」を別の列で持つと誤読を避けられる
- 事実: AT の現状値は 10-10〜11-28 の複数のモデル世代 (i58・s21・s24ci65・s26r) が混在。モデル名と日付を列に持たないと比較できない
- 推定: 同標本で設計・調整した値 (被害国の関門 98.6%、関与国の関門 87%、GEO の CV、triage_gold_flat_v1、Q の probe しきい値) は「見込み」で、別標本での確認が済んだのは geo v2 (盲検)・学習版 (食い違い標本)・roundup・victim_country_fill v2・戦域ヒント程度
- 記録なしの主なもの: 要約の s26r 後の絶対誤り率、日本関連性の 10-11 以降の再測定、主題アクターの測定日・標本数、TTP の s26r の n、cnru_translate と THIN-JUDGE の結果、jp_victim_importance_floor v2 の判定、AXES_RECOVERABILITY_FIX の判定
- 期日が過ぎている旗 (本日 12-10): TRIAGE_BLOCKED_MATERIAL・TRANSLATE_RETAIN_LINES_V2・TITLE_ZH_RETRY・HOSTILE_PROMPT_FRAMING・ADVERSARY_TIER/IOC_GATE・GEO_RESCUE_DECISION_REUSE・GEO_RESCUE_DEFER・AXES_LOW_JP_BREACH・DEDUP_VICTIM_*。12-12 期日: JP_VICTIM_IMPORTANCE_FLOOR・RECAP_EVENT_DATE_NULL・EVENT_DATE_SOURCE_RULE_ONLY (config/runtime_flags.yaml)

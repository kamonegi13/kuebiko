# 部品ごとの精度の台帳 — 素材 (事象・配信系)

作成: 2026-12-10 (読み取りのみ。DB・LLM・GPU は使っていない)。範囲 = 事象の群化・統合・事象ニュース生成・投稿直前の重複抑止・配信先の決定・alert の降格・日次ブリーフ。

凡例
- 【事実】= 文書・ファイルに書いてある値。【推定】= 12-09 監査の担当 (Sonnet) の推定、または私 (この調査) の集計・読み。
- 「同標本」= 関門・しきい値を作るのに見た標本と同じ標本で測った値 (見込み。採否の根拠にならない)。「別標本」= 調整に使っていない標本での確認。
- 12-09 監査 (data/eval/audit_1209/) は SUMMARY.md に「裏を取ったのは H1 (露出) のみ、他は担当の推定を含む」とある。監査由来の件数は全て【推定】扱い。
- 運用固有の被害組織名・提供元名は書かない (監査の例示は「大手金融機関」等に一般化した)。

共通の注意 (事実)
- 正解の出どころは基本的に Opus 5.5 (多くは effort high、2 回独立、割れたら unclear/3 回目)。人手の正解は無い。accuracy_targets.md §2-4 は「目標は人どうしの一致を超えて置かない」としているが、人どうしの一致は測られていない (記録なし)。
- 「同じ事象」の定義は docs/event_identity_definition.md (§1、読み方 v2、§1.4 = 12-03 追記で論評・解説・反応は主題で分ける)。正解の付け直しは定義が変わるたびに必要で、v2 の読み方の正解と 11-28 以降の定義 (提供者と下流は別) が混在している (pair_question_v3.md §1 に注記あり)。
- 精度目標の SSoT は docs/accuracy_targets.md (2026-11-28 利用者承認)。そこに無い部品は「線なし」と書く。
- 12-10 時点で Opus の週枠が低く、12-05 以降に予定された Opus 判定 (1205 の群化の標本・event-level 評価・Q1・D1・意味の関門の新しい正解など) は**結果の記載が見当たらない** (記録なし)。MEMORY.md に「12-10 に Opus 復活」とある。

---------------------------------------------------------------------

## A. 事象の群化 (毎時の参加)

### A1. 群化の判定 (pair_model + pair 判定 LLM + 毎時の参加 assign_article)
- 場所: src/eventnews/grouping.py・pair_judge.py・pair_model.py・pair_shadow.py・runner.py (process_candidates)。config/models/pair_model.json (学習 365 組、2026-09-03)。
- 出力: 新しい記事をどの事象に入れるか (入れる/新設)。同じ事象 = 1 事案 (定義 §1)。
- 指標と線 (accuracy_targets.md §4.4、利用者承認 11-28):
  - 群単位の正しさ 目標 ≥ 90%
  - 回収率 (同じ事象が同じ群に入る) 目標 ≥ 80% (10-22 利用者判断: 統合の適合率 95% 以上を優先し、回収は関係の表示でも補う)
- 最新の実測:
  - 群単位の正しさ 85.0% (51/60、区間 74〜92)。測定 10-15、本番の複数記事の群を無作為 60 群、Opus が Sonnet の暫定 91.7% を独立に判定し直した。別標本の確認 (accuracy_targets.md §4.4)。→ 未達
  - 回収率 46% (24/52、区間 33〜59)。測定 10-12。Opus が重複と裁定した alert の組との照合 (日本の漏えい・大型事案に偏る)。漏れの主因: 表記ゆれで共有が成立しない 15/32、頻出ガード超え 10/32。→ 未達
  - 無作為の回収の標本 (別標本、12-03、docs/replay_prereg/eventnews_random_recall_1203.md §7): 無作為 150 錨・Opus 309 回・same の組 295。**今の群化 (抽出時点で統合の木の根が同じ) の回収 106/295 = 35.9% (30.7〜41.6%)**。錨の単位の平均 44.4%。⚠ 組は錨の中で独立でなく区間は実際より狭い (文書内の注記)。
  - 群の純度・統合の適合を同じ物差しで測り直す事前登録 (eventnews_event_level_eval_1205.md) は**結果なし** (§5 凍結の記録が「(未)」のまま)。
- 正解の出どころ: 10-15 の 60 群 = Opus (Sonnet 暫定 + Opus 再裁定)。1203 の 295 組 = Opus 5.5 high、錨ごと 1 回 × 2 回独立 (候補の並びを変える)、割れた 22 件に 3 回目。gold: data/eval/random_recall_1203/same_pairs.jsonl・anchors.jsonl (gitignore 配下)。
- 既知の失敗の型:
  - 回収側 (1203 §7.5、作業者の読み・事後): 研究の公表への解説・論評 18/46、大きな国内漏えいの続報 9/46 (頻出ガードで被害組織名が外れる・6〜14 日後)、脆弱性初報 ⇔ 数日後の PoC・別媒体 6/46 ほか。名前なしの組 (被害組織・CVE を共有しない) の今の候補の回収は 23.2% (194 組)。
  - 12-09 監査 (audit_eventnews.md F2、【推定】): 大事件ほど多数の事象に割れる (暗号資産取引所の大型窃取で生きた事象が 18 以上)。単独事象 5,821 件のうち 252 件 (4.3%) は被害組織を共有する複数記事の事象が別にある。
- 未解決・判断待ち: 回収 80% 目標は未達のまま。再設計 (docs/eventnews_grouping_redesign.md) の段 1〜6 が進行中 (A2〜A4)。1203 §7.6「論評は同じ事象か」は 12-03 利用者判断で定義 §1.4 に反映済み。

### A2. 群化の候補の作り方 (固有名の共有 C0 + 2 段の cos 窓 C1 + 段 6 欄の ML)
- 場所: src/eventnews/cos_window.py・docs/eventnews_candidate_reach.md・eventnews_field_embed_candidates.md。
- 出力: 判定にかける記事の組 (候補) を作る。候補に入らない same は群化されない。
- 線 (事前登録・いま固定):
  - 段 1: 候補の回収 ≥ 95%。量 ≤ 3,000 組/日 (12-03 改訂で 2,000 から引き上げ、eventnews_random_recall_1205.md §6)。
  - 段 6 (欄の埋込 ML): L1 回収 ≥ 95%、L2 (同じ量で +3pt かつ McNemar p<0.05、または同じ到達で量 0.8 倍以下)、L3 量 ≤ 2,000/日 (field_embed_candidates §5。§10 改訂で量の線は W* と同じ 3,000 に揃える旨あり)。
  - 抽出の正しさ: 欄 scope・act・victim の正しさ各 ≥ 80%。
- 最新の実測 (1203 §7.2、別標本ではなく診断用 = **採否に使えない**と文書が明記):
  - C0 (今の候補) 46.1% (40.5〜51.8%)、C1 の 2 段 cos 窓だけ 72.9%、**C0 ∪ C1 = 84.4% (79.8〜88.1%)** → 線 95% **不合格**。錨の単位の平均 90.5%。どの信号でも見つからない same は 46/295 (15.6%)。
  - 11-28 の到達の再現 97.6% (candidate_reach.md §9.5) は候補の作り方から抜いた正解の偏りで過大 (1203 §7.3 の注記)。
  - 事後の参考 (判定に使わない): 窓を (cos ≥ 0.50 ∧ ≤ 72h) に広げると 92.2%、(0.45) で 94.2%。窓 W* (0.50/72h ∪ 0.65/14 日) は 1203 を見てから選んだ幅で、採否は 1205 だけで判定する (1205 §6)。
- 採否の標本 1205: 無作為 150 錨、Opus 12-05 以降、予算上限 420 回。**結果の記載なし** (1205.md §5 が「(未)」)。
- 既知の失敗の型: A1 の回収側と同じ (名前なし・時間差 72h 超の組)。
- 判断待ち: 1205 の Opus 判定 → W* と段 6 の採否。段 1 の shadow (量) の 7 日平均の記録は文書に見当たらない (記録なし)。

### A3. 1 経路の判定 (identity_decide + 対の問い v3 + RF pair_judge_v3.json) — EVENTNEWS_ONE_PATH
- 場所: src/eventnews/identity_decide.py・pair_probe_v3.py・judge_v3.py。config/models/pair_judge_v3.json (sha256 08e1ca1d…、τ=0.7495)。
- 出力: 毎時の参加と統合を同じ関数で判定 (承認を要する形: 判定する組の P(同一) の最大 ≥ τ のときだけ結ぶ)。本番は影の記録のみ (shadow)。
- 線 (eventnews_event_level_eval_1205.md §1、11-28 利用者判断で固定):
  1. 群の純度 ≥ 90% (無作為 60 事象)
  2. 統合の適合 ≥ 95% (40 組)
  3. 回収が今の値を下回らない
  (3 つとも満たせば本番投入を提案。適用 =1 は未実装)
- 最新の実測:
  - 問い v3 の開発 (pair_question_v3.md §6、同標本 = 開発用の 884 組、v3 の文面はこの組を含む 2,181 組を読んで作った): RF の out-of-fold AUC 同一⇔別 0.9938、同一⇔系統 0.9033、同一⇔包含 0.9392、適合 0.95 の点の回収 0.764 (今の B0: 0.9915/0.8777/0.9212/0.699)。τ=0.7495 で適合 0.938・回収 0.802 (out-of-fold)。→ v3 採用の線は合格 (線: 同一⇔別 ≥ 0.98 かつ B0−0.005 以上、系統・包含が B0 以上で一方が +0.02 以上)。
  - 1203 の指標 3 (別標本、無作為): 1 経路の判定の回収 210/295 = **71.2% (65.8〜76.1%)** (今の群化 35.9%)。適合は測っていない。候補で絞った後の回収は 66.8% (61.2〜71.9%)。⚠ 組の単位の承認で、本番の判定 (事象のメンバー上位 8 組の最大) とは単位が違う。範囲 (scope) の除外は当てていない。
  - 事象の単位 (純度・統合の適合) = 結果なし (1205 の event-level 評価)。
- 正解: 開発の 884 組 = data/eval/pair_judge_v2/features.jsonl (same 339・different 408・contains 94・lineage 43、Opus 判定)。1203 の 295 組 (A1 参照)。
- 既知の失敗の型: v2 の問いは「修正と悪用を併報する同一の脆弱性の続報」を系統に引く (A5)。v3 は 4 択の残り 3 つの確率が並びで小さく揺れうる (7 組で 0.106 入れ替わり、P(同一) と 0.5 判定は不変)。
- 判断待ち (registry): EVENTNEWS_ONE_PATH=shadow、decide_by 2026-12-19。1205 の Opus 判定の後に段 4 の判定。

### A4. 対の判定 v2 (PAIR_JUDGE_V2 / PAIR_JUDGE_V2_UNION)
- 場所: src/eventnews/judge_v2.py・pair_probe.py、ui/services/pair_judge_v2_shadow.py、config/models/pair_judge_v2.json。
- 出力: 群化・統合の対の判定の置き換え候補。本番は影の記録のみ (shadow、表 pair_judge_v2_shadow)。
- 線: pair_judge_v2_apply.md §4 = (a) 新だけ承認の same ≥ 0.85、(b) 旧だけ承認の「same でない」≥ 0.70、(c) 両方承認の same ≥ 0.90。UNION 案 (pair_judge_v2_union_grouping.md §4) = 新だけ承認の same ≥ 0.85 かつ Wilson 下限 ≥ 0.70、かつ大きい事象 (8 件以上) への誤合流 ≤ 1 組。
- 最新の実測 (置き換え案、別標本、2026-11-28、Opus 208 回、2 回一致 93/104):
  - (a) 新だけ承認 13/15 = 0.867 → 合格
  - (b) 旧だけ承認で v2 の却下が正しい 14/36 = **0.389** → 不合格 (v2 が誤って却下する same 22 組: 同じ脆弱性の勧告・悪用の束 13、同じベンダー報告の別媒体 4、続報 2 ほか)
  - (c) 両方承認 15/18 = **0.833** → 不合格 (誤りは全て lineage)
  - → 置き換えは実装しない。UNION 案の結果は「(未実施)」(§5)。
  - V1 (11-27 の事前登録、199 組): 新 適合 0.99・回収 0.48 / 現行 0.54・0.14 (CLAUDE.md §7、v2 の影の記録の行)。
- 正解: data/eval/pair_v2_apply_1128/gold.jsonl (104 組、Opus 5.5 high 2 回独立)。
- 既知の失敗の型: 修正 ⇔ 悪用を併報する同一脆弱性の続報を別に倒す。
- 判断待ち: registry PAIR_JUDGE_V2=shadow、decide_by **2026-12-04 (期日超過)**、decision「新だけの承認を Opus で確かめ、適用を実装」。UNION の標本抽出は新だけ承認が 20 組に達してから (記録なし)。

### A5. 記事の範囲 (article_scope) と まとめ記事の判定 (roundup)
- 場所: src/semantic_gates/ (ARTICLE_SCOPE_GATE、記録のみ)・src/cti/roundup_detector.py (is_roundup_article、本番)・src/eventnews/article_scope.py (群化の受け口、仮の KindScopeProvider)・digest_form.py・leak_listing.py。
- 出力: 記事が「単一 / 一括 / 複数 / なし」のどれか。まとめ記事の重要度の上限 (ROUNDUP_IMPORTANCE_CAP=title)、群化・統合の候補から外すかに使う。
- 線:
  - まとめ判定の正解率 ≥ 95% (accuracy_targets.md §4.1、roundup_accuracy_1128.md)
  - 意味の関門 v2 (semantic_gates_v2.md §3): まとめの上限 = Q が R1 に対して v1 §1.4 の線 (a) または (b)、群化の除外 = 同じ線 かつ 正解 単一 を除外する割合 ≤ 2%
- 最新の実測:
  - roundup の判定 (別標本、11-28、roundup_accuracy_1128.md): 標本 100 (予測 roundup 40・non 60)、Opus 2 回独立、割れ 0。正解率 97.0% (97/100)、重み付き 99.8%、適合率 92.5% (37/40、区間 80〜97%)、再現率 100% (37/37、ただし非まとめ層に正解のまとめが 0 件で見落としの上限は約 6%)。誤り 3 件は全て kind=roundup の偽陽性 (単一テーマの定例記事)。→ 線 95% 達成。
  - 意味の関門 v2 (別標本、12-03、semantic_gates_v2.md §4): 標本 125 件 (正解付き)。まとめの上限: R1 適合 0.969・回収 0.655 に対し Q (問いだけ) 適合 0.357・回収 0.958、QL 適合 0.859 → 線に届かず**切り替えない**。群化の除外: G (今の仮実装) 適合 1.000・回収 0.109 に対し Q 適合 0.902・回収 0.707、ただし正解 単一 を Q が除外する割合 3.6% > 2% → **進めない**。⚠ G の適合が 1.0 の標本ではどの腕も線を満たせないという線の性質を文書自身が注記。
  - 意味の関門 v1 (同標本、11-28、data/eval/semantic_gates_v1/report.md、正解 287 件 = U2 200 + roundup_acc_1128 100 のうち borderline・割れを除く): Q の argmax は適合 0.823・回収 0.908、QL 適合 0.911・回収 0.943、今の判定 R 適合 0.571・回収 0.828。文面の決定に使った標本なので採用の根拠にしない (v2 §冒頭)。
- 正解の出どころ: U2 = data/eval/U2/gold.json 150 + gold2.json 50 (10-18、Opus)、roundup_acc_1128 100 (Opus 5.5 2 回独立)、v2 の 128 件 (Opus 5.5 high 256 回)。
- 既知の失敗の型: 問いは「例示が多い論説・背景の多い単一の報道」を複数にする (v2 §4.1)。辞書側は定例記事の過剰適用。
- 判断待ち: ARTICLE_SCOPE_GATE=shadow、decide_by **2026-12-12**、decision「Opus の新しい正解で辞書の適合以上かつ回収が上。1 の適用は未実装」。12-03 以降の新しい正解 (食い違いの 2 セル各 40 件 + 一致セル各 20 件、上限 260 回) の結果は記録なし。群化の担当の受け口は仮実装のまま (G の回収 0.109)。
- 12-09 監査 F4 (【推定】): 小さい事象の誤統合の一因はまとめ・混成記事の結合で、article_scope の shadow が未適用。

---------------------------------------------------------------------

## B. 統合 (event_merge、retro_merge)

### B1. 統合の ML 承認 + 関門群 (本番)
- 場所: src/eventnews/merge.py・hub_split.py・merge_closure.py・identity/focus.py・runner/eventnews_merge_job.py、判断記録は event_merge_decisions・event_merge_vetoes。
- 出力: 事象どうしを 1 つに統合するか (戻しにくい操作)。
- 線: accuracy_targets.md §4.4 = 統合の適合率 ≥ 95% (戻しにくい)、「統合したものの適合率」≥ 95% は未集計。
- 最新の実測 (別標本ごと、Opus):
  - 10-15 (C2、data/eval/C2_merge_remeasure_report.md): 関門 (CVE 不一致・組織名照合キー、10-12) の後の本番統合から無作為 40 組 = 同一 32 / 別 5 / 境界 3 → **32/40 = 80% (65〜90)**、境界除外 86%。関門の前の 40 組は 65% (26/40)。
  - 11-11 (AT-1 v2、docs/replay_prereg/merge_precision_v2.md、data/eval/at1_merge_precision_v2/report.json): 100 組、3 値の一致 96/100。same 77・different 14・境界 5・割れ 4 → **P = 0.846 (Wilson 0.758〜0.906)、悲観値 0.77** → 判定「未達」(線: P ≥ 0.95 かつ下限 ≥ 0.90 かつ n ≥ 70)。
  - 12-09 監査 (audit_eventnews.md F4、【推定】、標本 30 前後で区間広い): 2〜3 記事の事象 32 件で明確な誤り 2 (6%)・まとめ込み 4 (12.5%)・疑わしい込み 5 (16%)。3〜12 記事 30 件で誤り 2 (7%)。
- 正解: Opus 盲検 2 回 (AT-1 v2 = data/eval/at1_merge_precision_v2/gold.jsonl 100 組)。
- 既知の失敗の型:
  - 10-15: 事象の CVE の和集合が膨らむハブへの吸収、同一 CVE の別の行為 (ベンダー修正 vs KEV 追加)、別被害者 (伏字ドメイン・取り違え)、続報・派生。
  - 11-11: 誤り 14 のうち 7 が 1 つの勧告のハブへの吸収 (悪用・作戦の報道 3・別主体の修正 2・PoC 1・教材 1)。
  - 12-09 監査 F1 (【推定】): retro_merge の推移閉包で巨大事象が別事案を束ねる。15 記事以上の生きた事象 26 件中、retro_merge 由来の記事が平均 66%、14 件は公開日の幅が 14 日超、9 件は 30 日超 (記事単位の影響は約 2,000 記事)。別事案 3〜4 個が 1 事象の例あり (28 記事ずつ読んだ標本)。
- 未解決: 適合率 95% は未達のまま。「統合したものの適合率」は未集計。12-09 F1 の分割案 (a)(b)(c) は未実施。
- 備考: 辺の時間差上限 60 日 (EVENTNEWS_MERGE_MAX_GAP_DAYS) は A–B・B–C の連鎖を防がない (CLAUDE.md §7 の 10-22 の行にも注記あり)。

### B2. 統合のハブ関門 EVENTNEWS_MERGE_HUB_SPLIT (本番 on)
- 場所: src/eventnews/hub_split.py。
- 出力: seed が advisory で記事 8 件以上のハブへ、種別の違う事象・辺 1 本の救済の事象を吸収させない。
- 線 (merge_hub_split.md §6、11-12 改訂で線 B は外す): A (止める組の本当に別 = different/(same+different)) Wilson 下限 ≥ 0.80、かつ根ごと 1 票でも ≥ 0.80。C (失う正しい統合) ≤ 0.05。A・C を満たせば on を提案。
- 最新の実測: **事前登録の確かめは判定不能のまま** (CLAUDE.md §7 の 11-11 の行: 「事前登録の確かめは判定不能のまま出した」、利用者判断 11-12 で本番 on)。同標本の見込み (AT-1 v2 の 100 組、関門を考えた標本): 止める 16 組 = different 6・same 6 (全て定義では別)・境界 2・割れ 2、P の点推定 0.846 → 0.899 [0.813, 0.948]。直近 30 日の統合 344 件のうち 42 件 (12%) を止める。
- 既知の失敗の型: 止めた組の週次裁定 (B5) は hub_split 起因を含む。12-09 F3: hub_split の 41 組は読んだ範囲で妥当 (別事案)【推定】。
- 判断待ち: 本番 on のまま。確認用の事前登録の判定は未了 (記録なし)。EVENTNEWS_MERGE_HUB_GATE (ハブの CVE 関門、10-22) は off (停止中、再開条件の記載なし)。

### B3. 統合の焦点の関門 (EVENTNEWS_MERGE_FOCUS_GATE、本番 on) と 追加関門
- 場所: src/eventnews/identity/focus.py、merge_closure.py。
- 出力: 焦点 (名前 + 行為) が conflict の組を結ばない。
- 線: docs/eventnews_focus_redesign.md §9.4 の継続の線 = 止めた組の本当に別の Wilson 下限 ≥ 80% (週 10 組を裁定し、割り続けるなら shadow に戻す)。
- 最新の実測:
  - 導入時 (同標本に近い F1b、CLAUDE.md §7 10-24 の行): 新標本 31 組で本当に別 26/31 = 84% (区間 67〜93)。直近 30 日の再現で止まる統合 37 件 (4%)。
  - 週次の止めた組の裁定 (別標本、ラベル data/eval/veto_samples/labels/2026-W47〜W49.jsonl、私の集計 = 【推定】): W47 different 6・lineage 4、W48 different 5・lineage 3・unclear 2、W49 different 3・lineage 5・same 1・unclear 1。30 組のうち same 1 / same でない 26 / unclear 3 (same でない 26/27 = 96%)。ただし lineage 12 は「別事象で系統の関係」で、different (別) ではない点に注意 (線の「本当に別」にどちらを含めるかは文書に明記なし = 記録なし)。
- 既知の失敗の型 (12-09 監査 F3、【推定】、blocked 45 組を読んだ): victim_org 衝突 28 のうち約 6〜7 組 (20〜25%) は親会社 ⇔ ブランド名・「当社」の通知文の組織名を別組織と見た偽の conflict veto。CVE 衝突 17 と hub_split 41 はほぼ妥当。
- 判断待ち: EVENTNEWS_ORG_IDENTITY=shadow (decide_by 2026-12-04、期日超過)。shadow でも org_identity_pairs の判定が焦点の関門に入るため「止めると本番が変わる」(registry)。EVENTNEWS_MERGE_CLOSURE_RECHECK / _HUB_RESCUE_BLOCK = shadow、decide_by **2026-12-04 (期日超過)**、線は「12-04 までのイベントが合計 5 組未満なら off、5 組以上なら全件 Opus で裁定 (本当に別 ≥ 80%)」。判定結果の記載なし。

### B4. 頻出の名前だけを共有する近い時期の統合 (EVENTNEWS_MERGE_FREQUENT_RECENT、本番 on、P≥0.85・72h)
- 場所: src/eventnews/merge.py (frequent_entity_pairs)、eventnews_merge_job._apply_recent_floor。
- 線: merge_frequent_recent.md = 範囲内の標本で誤統合 ≤ 1 件かつ適合 ≥ 0.95 を満たす最初の範囲 (P,G) を採る。
- 最新の実測: 3 回目 (検証用 50 組): (P 0.75, 72h) 38/41 = 0.927 不合格、**(P 0.85, 72h) = 19/20 = 0.95 → 合格** (n=20、区間約 0.75〜0.99)。4 回目 (本番初回の統合 52 件、11-21): same 50 / contains 2 = **0.962** (線 0.90 以上)。誤り 2 件は日報・論評 (後に EVENT_KIND_DIGEST_OVERRIDE で対処)。
- 正解: Opus (台帳 MERGE-FREQ-RECENT-GOLD-3/-4)。以降は週次の近さの統合の抜き出し (data/eval/merge_recent_samples/labels/W47〜W49、私の集計 = 【推定】: W47 same 9・contains 1、W48 same 7・unclear 3、W49 same 9・different 1 → 計 same 25/27 = 0.926、線 0.9 に対し区間は広い)。
- 判断: 週 10 組裁定し 0.9 を割り続けたら shadow に戻す (CLAUDE.md §7 11-21)。

### B5. 統合の追加ゲート群 (CVE 不一致・伏字 victim・一括勧告の橋・月次レポート・日報上書き・lineage)
- 場所: merge.py (CVE_GATE 本番 1・MASKED_VICTIM_GATE 1・BULLETIN_BRIDGE_GATE 1・REPORT_PERIOD_GATE 1・FREQUENT_LEAK_EXCLUDE 1)、event_kind override (EVENT_KIND_DIGEST_OVERRIDE)。
- 実測の要点 (CLAUDE.md §7、いずれも同標本 or 小標本): 伏字 victim 関門 = 14 日で 3 件止め Opus 裁定 誤り 0/3。一括勧告の橋 = 14 日で 5 件止め誤り 0/5・正解 80 組で適合 78→81%。CVE 不一致の関門 G1 (記事対) は効果 0 で不採用 (C3 report)。月次レポート関門 = 正解 80 組で誤り 1 件を止め正しい統合 0 件。
- 判断待ち: 個別の期日なし。

### B6. 組織名の別名判定 org_identity (EVENTNEWS_ORG_IDENTITY=shadow) と 辞書案 (ORG-D / D2 / D3)
- 場所: src/eventnews/org_identity.py・org_alias_dict.py、data/eval/org_alias_d*_judge/。
- 出力: 被害組織名の別名 (日本語 ⇔ 英語・略称・親子) を同一視して群化・統合の結合と衝突判定に使う。
- 線: org_alias_d.md / d2 / d3 = L1 (同一とした組の適合率 ≥ 0.95、クラスタ bootstrap 下限 ≥ 0.90) ∧ L2 (P より悪くない) ∧ L3 (veto の通る→拒否 ≤ max(2, 2%))。org_identity_s26_eval.md = L1 ≥ 0.95、L2 回収 ≥ 0.70。
- 最新の実測:
  - 本番の同一判定 28 組 (A1_org_identity_report.md、10-15): 誤り 3/28 (別ホテル・競合・別 EC 事業者)。修正後 0/3 に (同標本 = 調整標本 = 測定標本、文書が明記)、回収 23/25。正解は Sonnet 系の目視 (Opus は枠切れで未実施)。
  - ORG-D (D): L1 0.817 不合格。D2: L1 0.944・L2 大敗 (b=27, c=3) 不合格。**D3 (data/eval/org_alias_d3_judge/result.json、正解は独立の付け手 Fable): L1 144/144 = 1.0 (Wilson 0.974〜1.0)・L2 b=8, c=20 (p=0.994)・L3 0 件 → 判定「合格」**。Opus と Fable の一致 97.7%・κ 0.90。
  - s26 の別名判定の評価 (org_identity_s26_eval.md): gold 100 行は用意されているが結果ファイルなし (記録なし)。
- 既知の失敗の型: 同業・同時期の別組織の取り違え、文脈依存 (同じ名前の組でも文脈で margin が +3 ⇔ −27)、12-09 監査 F3 の偽 conflict veto。
- 判断待ち: D3 の ORG-D-SWITCH (辞書の切替) が進んだかは記録なし。registry EVENTNEWS_ORG_IDENTITY shadow・decide_by 2026-12-04 (期日超過)。「1 (群化の entity キー置換) は統合の適合率の再測定の後」。

### B7. 週次の止めた組・近さの統合の抜き出しと裁定 (測定の仕組み)
- 場所: ui/services/veto_sample_job.py (weekly-veto-sample、月曜 07:40 JST)・scripts/weekly_adjudicate.py。ラベル: data/eval/veto_samples/labels/・merge_recent_samples/labels/ (W47〜W49 の 3 週分を確認)。
- 12-09 監査 (【推定】): 「週次裁定 LaunchAgent 未導入」。W47〜49 のラベルは存在するので手動または過去の稼働分 (どちらかは記録なし)。

---------------------------------------------------------------------

## C. 事象ニュースの生成

### C1. 事象ニュース本文の事実の正しさ (eventnews generator、n20rd、fact_anchor・draft_fixes・identifier_gate 等)
- 場所: src/eventnews/generator.py・runner.py・fact_anchor.py (FACT_ANCHOR=1)・draft_fixes.py (EVENTNEWS_DRAFT_FIXES=1)・unit_swap.py (1)・zh_terms.py (1)・identifier_gate.py・quantities.py。
- 出力: 事象の見出し・BLUF・事実・留保・相違点の文。
- 線 (accuracy_targets.md §4.5、11-28 承認): 事実の誤りを 1 件以上含む案の割合 = 段 1 (n21 の切替時) ≤ 50%、段 2 (時系列の先抜きの後) ≤ 20%、最終は行の 2% 以下。
- 最新の実測 (別標本、Opus 5.5 本文つき 2 回独立):
  - 大きな事象 (9 件以上): 24 案中 15 案に誤り = **62%** (11-27、eventnews_error_reduction.md §1)。選抜比較 (SELECT_RECENT) の判定は同じ標本なので誤りは選抜に依らない (誤り 8 対 7)。
  - 小さな事象 (2〜8 件): **16/20 = 80% (Wilson 0.58〜0.92)** (11-28、eventnews_small_event_errors.md §4、基準線の測定で線なし)。標本の版はほぼ DRAFT_FIXES 前の生成。型は主体 9・other 9・時期・段階 5・言い過ぎ 3・付け足し 1・「1 媒体のみ」0。
  - 12-09 監査 F8 (【推定】): 標本 8 事象の BLUF・日付・件数・組織名を構成記事の要約と突き合わせ、誤り 0 (数値・日付・組織名は一致)。物差しが Opus 盲検と違い粗い。
  - dropped_lines: 窓内の版 1,704 中 351 (21%) で関門が行を落とした (異常ではない、監査 F8)。
- 正解: Opus 5.5 high (judge.py、data/eval/eventnews_small_1128/items.jsonl 20 案、data/eval/eventnews_select_recent/ 24 案)。
- 既知の失敗の型 (eventnews_error_reduction.md): 時期・段階の取り違え、主体の取り違え、記事に無い付け足し、作り出した媒体間の相違 (小さな事象で 6/20)、既知の事実を不明点に挙げる (3/20)、版・CVE・数値の取り違え、「1 媒体のみ」(大きな事象のみ)。
- 打ち手の個別実測 (同標本寄り): DRAFT_FIXES の夏時間の直しは 24 案の当て直しで直した 6 行のうち 5 行が盲検で誤りとされた行。EVENTNEWS_VERSION_EXTRACT_V2 は 30 日 1,616 版でカタログに版が増えるのは 91 版 (5.6%)。UNIT_SWAP は 30 日 1,616 版で実例 1 版 2 行のみ。
- 未解決: 段 1〜2 の目標は未達 (n21 の切替と時系列の先抜きが前提、docs/eventnews_n21_v8_schema.md)。デプロイ後の版での測り直しは未実施 (記録なし)。
- 12-09 監査: 見出しが中国語のまま 1/1,069 (0.1%)。

### C2. 構成記事の選抜 EVENTNEWS_SELECT_RECENT (本番 1)
- 線 (eventnews_select_recent.md §4): 続報を入れる選抜の勝ちが同等を除く判定の 2/3 以上、かつ誤りを含む案の数が「今の選抜 + 1」以下。
- 実測: 初回 (要約のみで判定) = 勝ち 10 対 2、誤り 8 対 5 で不合格。判定の不備を直し本文つきで再判定 → **続報 11 対 今 1、誤り 8 対 7 → 合格** (11-27、12 事象・24 案、同標本の再判定)。
- 備考: どちらの選抜でも 12 中 7〜8 案に事実の誤り (C1 の基準線)。

### C3. 現行版の更新 EVENTNEWS_STALE_REGEN (shadow)
- 出力: 続報が積もった古い版を作り直す (規則 = 版の後の参加 3 件以上など)。
- 実測: 線なし (規則の記述のみ)。12-09 監査 F5 (【推定】): 生成済み 1,069 事象のうち 201 (19%) が現行版の生成後に参加した記事を持ち、3 件以上遅れが 20 件。
- 判断待ち: decide_by **2026-12-05 (期日超過)**、「shadow の候補を数日読み、作り直した版を盲検で比べてから 1」。

### C4. 他の生成物関連の旗
- EVENTNEWS_ZH_TERMS (中国語の台湾語彙の置換、本番 1、registry state=judging): decide_by 2026-12-05 (期日超過)、「本番投入後の出力で誤置換 0 を確認」。確認結果の記録なし。
- 事象ニュースの小さい誤りの打ち手 (相違の両側出典・主体の欄) は n21 v8 スキーマ待ち (未マージ枝)。

---------------------------------------------------------------------

## D. 投稿直前の重複抑止 (dedup)

### D1. 4 層の抑止 (dedup_key・CVE・content・victim_org)
- 場所: src/cti/identity_dedup.py・content_dedup.py・dedup_key.py・entity_dedup.py・dedup_strict.py・dedup_v2.py、src/pipeline/dedup_*.py。
- 出力: 新しい記事を「同じ事象の既出」として配信しない (記事は分析に残る、DEDUP_KEEP_FOR_ANALYSIS)。
- 線 (accuracy_targets.md §4.2): 別の事象を重複として扱う誤り ≤ 2%。
- 最新の実測:
  - 11-27 (別標本、dedup_v2_check.md §5): 配信直前の抑止 73 組のうち境界 3 を除く 70 組、Opus 判定 = **49% (34/70) が別の事象**。層別: 同じ内容 17/24・被害組織 9/33・別チャンネル 6/10・CVE 2/3。→ 線 2% に対し大幅未達。
  - 12-09 追記 (別期間 12-01〜、delivery_audit_fixes_1128.md 追記): 厳格な腕でも残る抑止 (kept) 49 組のうち、2 回とも same 以外 = **27/49 = 0.55 (0.41〜0.68)**。層別: victim_org 25 件中 24 件・content_dedup 20 件中 16 件が「配信すべき」。
  - 規則の追加案 I-2/I-3/I-4 (dedup_rule_i2_i4.md、同標本の再現 876 件): I-2 (CVE の焦点) 外す側の正しさ 0.176 不合格・I-3 (被害組織の焦点) 0.758 (下限 0.59) 不合格・I-4 (high を high でない根で抑止しない) 0.800 (下限 0.652) ぎりぎり合格。→ 直ちに 1 にしない。
  - 12-09 監査 F1 (【推定】): victim_org 層が提供元・委託先・当局名を被害組織として照合し、alert 規則の記事の抑止 61 件 (21 日) のうち標本 49 件の約 8 件 (16%) が別の被害者。alert 抑止全体で概算 20/61 (約 3 割)。
- 正解: Opus 5.5 high (data/eval/dedup_v2_check/gold.jsonl 73、data/eval/dedup_strict_1128/gold.jsonl 110 回、data/eval/dedup_rule_1128/gold.jsonl、data/eval/opus_run_1209/b1_labels.jsonl)。
- 既知の失敗の型: 委託先・提供元・当局名で別の被害者を抑止 (D3)、根が push されない channel (watch / japan_watch) の記事 (D4)、まとめ記事・ニュースレターと 1 件の組 (contains)、同じ事象の続報で新事実があるもの、CVE が後から付く事案 (CVE 層・content 層が当たらず、逆に取りこぼす型、監査 F4 の 12%【推定】)、KEV 告知型 (CVE 群が同じで見出しに CVE が無い)。
- 判断待ち: D2〜D5 参照。

### D2. DEDUP_PAIR_PROBE (定義 v2 の問いで抑止を外す、shadow)
- 場所: src/pipeline/dedup_pair_probe.py。P(同一) < 0.5 で抑止を外す。
- 線: 外す組の 85% 以上が別、外さない組の 85% 以上が同じ (shadow の 3 日分を Opus 判定、上限 80 組)。
- 実測: 同標本 (11-27 の 70 組): 単独 AUC 0.971、P<0.5 で誤った抑止 29/34 を外し正しい抑止 2/36 を外す (同じ標本で見たしきい値 = 見込み)。low 帯 (P<0.3) の抑止が誤り 29/31 = 94%。**shadow の 3 日分の判定結果は記録なし**。
- 判断待ち: registry decide_by **2026-12-01 (期日超過)**。

### D3. victim_org 層の再設計 DEDUP_VICTIM_PRIMARY / DEDUP_ROOT_DELIVERED (shadow) と DEDUP_VICTIM_ORG_V2・DEDUP_CVE_SET (shadow)
- 場所: src/cti/dedup_strict.py・dedup_v2.py。
- 線 (delivery_audit_fixes_1128.md §A.4): lifted (外す組) の「配信すべき」≥ 0.80 かつ Wilson 下限 ≥ 0.65、kept (残す組) の「抑止が正しい」≥ 0.85。両方満たせば両旗を 1 に推奨。
- 実測:
  - 11-28 (別標本、Opus 110 回): lifted 47/57 = 0.825 (下限 0.706) **合格**、kept 抑止が正しい 26/49 = 0.531 **不合格**。→ shadow のまま。再現: 抑止 876 件のうち外れる 374 件 (43%)。P1 だけで外れる 20/21 が配信すべき。
  - 12-09 夜追記 (別期間 12-01〜12-09、99 組): lifted は「保存のみ = 未配信」の定義では 47/49 = 0.96 (下限 0.86) 合格だが、同じ事象で根が保存のみという**定義だけで決まっており**、配信の定義に依らない「別の事象」は 18/49 = 0.37 → §A.3 の定義 (watch も配信済み) では線に届かない。kept は抑止が正しい 7/49 = 0.14〜最大 0.45 で不合格。厳格な腕が外すのは本番の抑止の 1.4% (360 件中 5 件)。→ 旗は変えない。
  - DEDUP_VICTIM_ORG_V2 / DEDUP_CVE_SET: 線は「外れる組を週 10 組裁定し別事案が 1 割未満なら 1」「KEV 告知型の同一性 9 割以上なら 1」。結果の記載なし。
- 判断待ち (期日超過): DEDUP_VICTIM_ORG_V2・DEDUP_CVE_SET・DEDUP_ROOT_DELIVERED・DEDUP_VICTIM_PRIMARY の decide_by はいずれも **2026-12-05**。12-09 追記で「配信の定義 (保存のみの channel を読者に届いたと数えるか) は利用者判断に委ねる」と明記。

### D4. DEDUP_PUSH_ROOT_ONLY (根が保存のみの重複抑止を外す、shadow、12-10 に適用部分を実装済み)
- 場所: src/pipeline/dedup_nonpush_root.py。
- 実測 (記録の件数のみ。精度の線はなし): 直近 21 日の当て直しで 87 件 (4.1 件/日、vuln←watch 32・vuln←根が空 33・alert←japan_watch 14 ほか、層は content_dedup 50・victim_org 19・dedup_key 11・CVE 7)。12-09 監査 F2 (【推定】): V2.alert 規則の抑止 69 件のうち 17 件 (25%)、V2.vuln 190 件のうち 43 件 (23%)、合計約 60 件が誰にも Discord へ出ないまま消えた。
- 判断待ち: decide_by **2026-12-12**、「週 10 組ほど裁定し =1 に切り替えるか決める。前提は『保存のみの channel を読者に届いたと数えない』方針」(delivery_audit_fixes_1128.md 12-09 追記)。

### D5. 定期の発表の別の号・まとめ記事の免除 (DEDUP_PERIODIC_EXEMPT=1 / involves_roundup)
- 実測: DEDUP_PERIODIC_EXEMPT は 11-27 の当て直しで「定期の別の号 29/29」合格し本番 1 (shadow_replay_1127.md、CLAUDE.md §7)。まとめ・ニュースレターの根・抑止側にある組の免除漏れは 12-09 追記で contains 10 件として残る問題と記載。

---------------------------------------------------------------------

## E. 配信先の決定 (routing_v2)

### E1. alert / vuln / japan_watch / watch の規則 (src/cti/routing_v2.py M3B_RULES、DB ルールセット v15、importance_v2 の深刻度 S3 が入力)
- 出力: 記事をどのチャンネルに出すか (alert = S3 ∧ 関連性、vuln = S3 ∧ 悪用の根拠 ∧ 関連性なし、japan_watch、watch)。
- 線 (accuracy_targets.md §4.5): alert の「通知のうち対象外」≤ 10%、「通知すべき事象の見逃し」≤ 5%。深刻さ S3 の見逃し ≤ 2%、S3 の適合率 ≥ 80%、S3 と S1 の取り違え ≤ 1%。
- 最新の実測:
  - alert の対象外率 13% (点推定、区間 4〜24%、境界を除く。境界を alert に倒すと 37%)。AT-5 (11-05、別標本、data/eval/at5_alert_gold/)。→ 線近傍で区間は線を含む。
  - alert の見逃し (回収) **0.355** (今のコードの再生、AT-5 の重み付き、境界を除く 152 件・正解 alert 71 件、件数 Wilson 0.53〜0.75)。11-29 の数え方 (vuln 配信と根が alert の重複抑止も届いたと数える) で再生 0.375・配信の記録 0.309→0.370。見逃し ≤ 5% に大きく届かない。事前登録 alert_severity_probe.md §9 (11-29): R = 回収 0.347・適合 0.757 (重み付き)。
  - 見逃し 25 件の落ちた段 (alert_miss_analysis.md §0、机上): 定義の違い 9 件 (重み 48%)・上流の抽出 11 件 (38%)・規則 5 件 (14%)。見逃しの重みの 71% は 1 つの層 B4。製品の定義 (日本の単一組織の確認済み被害は S2 → japan_watch、push なし) と正解 rubric (日本の組織に実際の被害 = alert) の食い違いが主因の一つ。
  - S3 の見逃し: 境界を除く 0/200 (95% 区間 0〜1.9%、10-10、版 .8) = 目標内。S3 の適合率 v4: 本番の軸 75.2% / 正解の軸 81.1% (線 ≥ 80% に本番の軸では未達)。深刻さの正解率 測定用 85.8%・無作為 89.2% (i58、10-10)。
  - vuln: 無作為 25 件で妥当性 18/21 (10-11 の旧測定)。12-09 監査 F9 (【推定】): 標本 30 件のうち誤り 2 (約 93%)。
  - 12-09 監査 (【推定】): 21 日の配信 = alert 236 (importance 高 21・中 215)・vuln 144・japan_watch 490 (Discord 送信 164)・watch 3,389。alert の標本 30 件の約 8 割は妥当。F3 = large_magnitude の alert 164 件のうち保存済み軸の magnitude が 10 万未満/unknown が 29 件 (18%)、本文を読んで小規模・件数なし約 15 件 (9%)。F5 = 日本標的の APT・マルウェア報告が jp=mentioned/none で watch 止まり (21 日で 8 件程度)。F6 = importance と channel の食い違い (alert の 91% が importance=medium、importance=high の watch が 221 件)。F7 = S3 で relevant=false の非日本事案が一律 watch (161 件)。
- 正解: AT-5 = data/eval/at5_alert_gold/gold.jsonl (層 A2 63・B1 26・B2 13・B3 41・B4 30・B5 20・B7 20 を標本、Opus 盲検。事前登録 alert_gold.md は main に無いと alert_miss_analysis.md に注記)。深刻さの正解 = data/eval/severity_random_v3.jsonl 200・i58_severity_eval_v1.jsonl 193・v4/v5_final (Opus 5.5)。
- 既知の失敗の型: 件数の取り違え (親会社・委託先全体の件数を拾う)・配信の時点の不具合 (distribution_compromise を Python の True で渡し、S3 が配信の時点で一度も発火しなかった、alert_miss_analysis §0-1)・v13 切替の配信の不具合 (10-10 20:33〜10-11 17:25 に alert 0 件)。
- 未解決の問い: 見逃し 0.355 → 目標 5% は定義の決め直しなしには届かない (alert_miss_analysis §0-5)。
  - 「日本の緊急」の規則 D1 (alert_japan_urgent_d1.md): 線 = (1) 回収 +0.10 かつ下限 ≥ 0.50、(2) 適合の下限 ≥ 0.55 など 4 条件。標本は 12-07 以降の新規抽出。**結果なし**。
  - 深刻さを問い (Jev 型) で決める案 (alert_severity_probe.md): どの腕も線 1 (R_Q ≥ R_R+0.10 かつ P_Q 下限 ≥ 0.80) を満たさず **不合格** (Q 回収 0.580・適合 0.506、QL 0.500・0.632 など)。S3 の規則は今のまま。副 (Gemma 4) の QL は回収 0.507・適合 0.815 (下限 0.758) で参考のみ、s27 切替後に再測定。
  - 件数を問いで読む案 (alert_victim_count_q1.md): 12-03 以降の標本、**結果なし**。

### E2. 被害の件数の抽出 (VICTIM_COUNT_SCOPED) と low の国内漏えいの軸 (AXES_LOW_JP_BREACH)
- VICTIM_COUNT_SCOPED: 線 = 帯の一致 ≥ 0.85 かつ old より高く監査の 3 件が直る。実測 (11-28、変わる 10 件の全数、Opus 10 回): old 4/10 → new 10/10、合格 (n=10 と小さい)。⚠ registry は state=final・prod_expected=**1**、12-05 に見直すと記載。12-09 監査 F3 は「shadow のまま」と書いている (監査の推定が registry と食い違う。どちらが現状かは本番確認が要る = 記録なし)。
- AXES_LOW_JP_BREACH (shadow): 線 3 = 新たな alert を全件読んで 0.80 以上妥当。実測 7/10 = 0.70 で不合格 (11-28、実装者が全件読んだ盲検でない値)。decide_by **2026-12-05 (期日超過)**。

### E3. japan_watch の確認済み被害 push (JAPAN_WATCH_PUSH_CONFIRMED、本番 1)
- 出力: 保存のみの japan_watch のうち、軸が confirmation=confirmed ∧ impact が実際の被害の記事だけ Discord に出す。軸なしは push しない。まとめ・日報・ニュースレターは除く (12-03)。
- 線: 事前登録なし (利用者判断 11-29 (1))。記録は当て直しの件数のみ (7 日で約 10.9 件/日)。
- 実測: 12-09 監査 F (問題なしの節、【推定】): Discord 送信の標本 20 件は妥当、low importance の push 0 件。⚠ 保存済みの軸の一部は毎時の段の軸で、配信の時点の inline の軸とは限らない (registry doc 注記)。
- 既知の失敗の型: 12-03 に週次まとめが 1 件 push された (対処済み)。
- 判断待ち: なし (final)。

### E4. VULN_EXTRA_BASIS (配布経路の汚染・国家系の広域・重要インフラへの国家系被害を vuln へ、shadow)
- 線: 事前登録なし (利用者判断 11-29 (4)、12-03 に絞り込み)。記録は件数のみ: 直近 21 日の当て直しで watch・japan_watch から vuln へ移るのは約 60 件 (distribution 31・国家 16・重要インフラ 13)。
- 判断待ち: decide_by **2026-12-12**、「shadow の記録を読み 1 にするか決める。1 の前に DB のルールセットへ V2.vuln_extra を足す」。12-09 監査 F7: DB ルールセット v15 に V2.vuln_extra が無い (コードにはある) ので旗だけでは効かない (【推定】、監査担当は diff を取ったと記載)。

### E5. 法執行の関門 (ALERT_EXCLUDE_LAW_ENFORCEMENT、本番 1、語の条件のみ)
- 出力: 当局の摘発・無力化・起訴・押収・逮捕の発表を alert から watch へ降格。
- 線: 事前登録なし。実測: 185 件の正解 (data/eval/R1b_le_gold.jsonl) で精度 10/11・回収 10/10、213 件中 11 件検出・既存 Opus 裁定との一致 9/11 (同標本)。logprob 版は全件「はい」に偏り退役。
- 既知の失敗の型 (12-09 監査 F8、【推定】): 取りこぼし = 「没収を申し立て」(forfeiture) が語に無い。過剰降格 = 9 件中 2 件 (摘発の発表でない記事に「制裁」「sanction」が当たったと推定)。
- 判断待ち: なし (final)。

### E6. 重複 alert の抑止 ALERT_DEDUP_EVENT (alert_dedup_gate、off)
- 場所: src/cti/alert_dedup_gate.py。本番は off (停止中、再開条件の記載なし)。ML の記録 alert_dedup_shadow は 11-28 に撤去 (CLAUDE.md §7)。
- 実測: 重複 alert 52/213 (24%)、うち新事実の続報 21 件 (10-11、旧測定)。正解 65 組での再現で誤抑止 12% (alert_dedup 旧 ML は誤抑止率 5/43 = 0.116→合算 75 組で 6/49 = 0.122、抑止の回収 9/26 = 0.35、B7 report)。再現率ほぼ 0% の旧 Jaccard 版は作り直し済み。
- 判断待ち: decision_point_probe_inventory.md G8 = 「P7・E1 の結果を待つ」(B 区分)。

---------------------------------------------------------------------

## F. 日次ブリーフ (朝夕) と PIR Daily Focus

### F1. 朝夕ブリーフの構成 (BRIEF_ALERT_BLOCK=1・BRIEF_SKIP_EVENING_LISTED=1、本番 on)
- 線 (delivery_audit_fixes_1128.md §B): 監査の朝 3 本で alert 節の上位 3 に当日窓の alert 最多の事象が入る / 朝 21 本で前夜の夕に載った項目の再掲 0 かつ夕に載っていない項目は消えない / 3,300 字の予算に収まる。
- 実測 (11-28、再現 20 本、同標本の再現): 前夜の夕の再掲 163 件 → 0、予算超過 0 本、(1) は構成上満たす。→ 合格。ただし「事象で束ねる限り供給網の連鎖を 1 行にはできない」(群化の課題)。
- 12-09 監査 F10 (【推定】): 11-29 以降の再掲 0。夕刊の section_count が常に 0 (設計どおりか要確認)。夕刊 12-09 で同じ事案が 2 行 (束ね不足)。
- 12-09 監査 F6 (【推定】): 「本日の高脅威 0 件」と「速報で配信 alert 6 件」が併存する (11-30・12-06 朝)。importance=high と alert の語が食い違う。
- 正解: なし (再現と構成上の検査)。

### F2. PIR Daily Focus (SIR 別の要点、BRIEF_FOCUS_STRICT=1、PIR_FOCUS_FIDELITY_GATE=1、PIR_FOCUS_CLAIM_GATE=shadow)
- 線: accuracy_targets.md §4.5 = SIR 別の要点の事実の誤りを含む要点 ≤ 2%。BRIEF_FOCUS_STRICT の線 (delivery_audit §C) = 「該当しない」の要点 0、🔴 の割合 ≤ 50%。
- 実測:
  - 誤りを含む要点 27.5% (22/80、i58、10-11)・旧組み立て 32.5% (26/80)。同じ旧出力が 16/80 と 26/80 に揺れた (Opus 1 回の裁定の揺れが大きい)。重い型は別の記事の数値・事例の混合・場所や主体の取り違え。→ 未達。
  - BRIEF_FOCUS_STRICT の再現 (11-28、朝 20 本、同標本): 「該当しない」要点 21 行 → 0、🔴 の割合 59.1% → 22.8% → 合格 (肯定のメタ文 2 行は残る)。
  - 12-09 監査 (audit_pir.md F5、【推定】): 直近 21 朝 269 セクションのうち「該当しない」を含む 125 (46%)、全文がそれのみ 67 (25%)。BRIEF_FOCUS_STRICT=1 以後 (id 340〜、10 本) でも 41/117 セクションが NA を含み、全て NA が 28 本残る (Web の payload には出る)。要点長の中央値 667 字・最大 3,317 字 (設計 1〜2 文を超える)。同じ記事が複数 SIR の冒頭になる重複あり。
  - PIR_FOCUS_CLAIM_GATE (文ごとの裏付け判定): 11-28 判定 = on にしない (誤発火 0/57、未学習の形はどれも線を満たさない、registry)。較正に使っていない 40 key・131 文で検出 15/34 (44.1%)・誤検出 2/97 (2.1%) (10-11 の測定)。
- SIR の照合 (Daily Focus の入力、G1): 12-09 監査 F1〜F3 (【推定】、各 SIR 6〜8 件の標本で適合率 ±20pt): supply_chain_broad と minor の同集合 (Jaccard 0.69)、emergency_alerts 標本 1/7 など。SIR 照合は src/pir/ の範囲で本台帳の範囲外。この表では Daily Focus への波及だけ記す。
- 判断待ち: PIR_FOCUS_CLAIM_GATE decide_by 2027-01-15 (s27 で FA を学習してから測り直す)。「該当しない」セクションの payload 時点での除去 (監査案) は未実装。

---------------------------------------------------------------------

## G. 期日超過・近い期日の旗 (registry 抜粋、本日 2026-12-10)

超過 (decide_by < 12-10、registry の state=shadow/judging):
- DEDUP_PAIR_PROBE 12-01 / PAIR_JUDGE_V2 12-04 / EVENTNEWS_ORG_IDENTITY 12-04 / EVENTNEWS_MERGE_CLOSURE_RECHECK 12-04 / EVENTNEWS_MERGE_HUB_RESCUE_BLOCK 12-04 / DEDUP_VICTIM_ORG_V2 12-05 / DEDUP_CVE_SET 12-05 / DEDUP_ROOT_DELIVERED 12-05 / DEDUP_VICTIM_PRIMARY 12-05 / EVENTNEWS_STALE_REGEN 12-05 / AXES_LOW_JP_BREACH 12-05 / EVENTNEWS_ZH_TERMS 12-05 (judging)。
- 判定結果が文書に無いもの (記録なし): 上記のほぼ全て。DEDUP_ROOT_DELIVERED / VICTIM_PRIMARY のみ 12-09 夜の追記で再確認があり、旗は変えない結論。

近い期日: ARTICLE_SCOPE_GATE 12-12 / DEDUP_PUSH_ROOT_ONLY 12-12 / VULN_EXTRA_BASIS 12-12 / EVENTNEWS_ONE_PATH 12-19。

registry と別資料の食い違い (事実):
- VICTIM_COUNT_SCOPED: registry は final・prod=1。12-09 監査 F3 は「shadow」と書く (監査の記述が古い可能性。【推定】)。
- EVENTNEWS_MERGE_HUB_SPLIT: CLAUDE.md §7 は本番 `.env` で 1 (11-12)。registry は final・prod=1。事前登録の確かめは判定不能のまま (B2)。

---------------------------------------------------------------------

## H. 横断の留意点 (台帳に入れるとき)

1. 「同標本」と「別標本」の混在: 関門・問い・しきい値の多くは、その調整に使った標本の値しか無い (hub_split・focus_gate の導入時・I-4・E2 規則・v3 の問い・W*)。別標本の確認が済んだのは: B1 (10-15 C2・11-11 AT-1 v2)、A4 (11-28 置き換え案、不合格)、D3 (11-28 と 12-09 追記)、A5 (12-03 v2)、B4 (4 回)、B6 D3 (Fable)。
2. 正解の同一性: 群化・統合・重複抑止の正解は全て Opus 5.5 の読み (定義 §1 + 読み方 v2)。定義は 11-28 (提供者と下流は別)・12-03 (§1.4 論評) に変わっており、古い正解は読み替えしないと文書が明記 (pair_question_v3.md §1)。
3. 「配信した」の定義: D3・D4 の合否は、保存のみの channel (watch / japan_watch) の記事を読者に届いたと数えるかで反転する。利用者判断待ち (12-09 追記)。
4. 12-05 以降に予定された Opus 判定は結果の記載が無い (1205 の群化の標本・event-level 評価・D1 alert・Q1 件数・意味の関門の新しい正解・週次の追加裁定)。Opus 枠が戻る 12-10 以降の消化待ちと読めるが、これは【推定】。
5. 監査 (12-09) の件数は標本 6〜8 件〜30 件の目視 (±20pt の概算を含む) で、Opus 盲検ではない。台帳には「推定」の印で入れるのが安全。

# 教師データの完全性監査: 素材 (読み取りのみ、2026-12-10 時点)

凡例: 【事実】= ファイル・集計で確認した値 / 【推定】= 読み取りからの推測 / 記録なし = 該当の記録を見つけられなかった。
調べた方法: manifest・assembly_report・quality_gate の読み取り、jsonl の meta の頻度集計 (python 読み取りのみ)、各 NOTE / DECISIONS / docs の通読。DB・docker・GPU・LLM は未使用、ファイルは変更していない。本文の引用なし。
実際に集計した jsonl: `data/mlx/dataset_n21_a7/{train,valid}.jsonl`、`dataset_s27_rb8_det11/{train,valid}.jsonl`、`dataset_n20_b3/{train,valid}.jsonl`。`docs/research/llm_training/` は一覧のみ確認し、中身は精読していない (記録なし)。

---

## 0. 最初に知っておくべき要点 (優先順)

1. 【事実】**n21 の最新データセットは `dataset_n21_a7` (train 5,352 / valid 110)**。a5 (12-10 02:30) → a6 (05:28) → a7 (11:03)。`manifest.json` の `created` は全版とも "2026-12-03" の固定文字列で、実際の作成時刻とずれている (`n21_teacher/assemble_n21_a2.py` 136・318 行、ファイルの mtime は 12-10)。版の取り違えを招く。
2. 【事実】**a8 は翻訳の行ファイルだけ存在し、データセットとして組まれていない** (`n21_teacher/translate/n21_translate_rows_a8.jsonl` 1,025 行、12-10 12:52。`relabel_1210b/merge_a8.py`)。a8 は旧 Sonnet 翻訳行の Opus 監査で「重い問題あり」7 行と監査不能行を外し、残る全行に監査の証跡 (meta.audit) を付ける。ただし Opus 生成の 133 行は audit が None のまま (`relabel_1210b/opus133_audit.jsonl` は 12 行のみで途中、12:54)。
3. 【事実】**a6・a7 の `quality_gate_n21.json` は `passed: false`**。落ちる項目は `3_provenance` だけ (translate が rubric 2 版 `prod-2026-10-18+gate-v1` と `prod-translate+passthrough-v1` を持つ)。他の項目 (1,2,4〜12,8b) は違反 0。a6 と a7 の関門結果は同一 (a7 は翻訳行 +41 のみ)。
4. 【事実】**n21 の関門 (`gate_n21.py` + 標準の関門) に `13_teacher_defects` / `18_teacher_defects_info` が入っていない** (a7 の checks に無い)。11-28 の不具合の型の掃引は s27 (`gate_s27.py`) と枝 `feat/sft-gate-defects-1128` (未マージ) にあり、n21 の最終データには当て直した記録が見つからない (記録なし)。下の 2-A で自分が簡易再掃引した結果を載せた。
5. 【事実】**n21 の「3 回露出」は同一の (入力, 出力) の複製**。a7 の event_news は 724 一意 × 3 = 2,172 行、spotlight 271 × 3、synthesis 89 × 3、deep_dive 90 × 3、deep_dive_select 355 × 2。各グループで出力文字列は 1 種類のみ (私の集計: 全 1,529 グループで一意出力 = 1)。関門 9 は意図した露出として通している。実効の教師量は行数でなく一意数で見る必要がある。
6. 【事実】**valid が train と記事単位で重なる課題がある** (input_sha の重なりは全課題 0)。a7 の valid に出る article_id のうち train にも出るもの: spotlight 321/321、deep_dive 123/141、deep_dive_select 265/292、translate 1/35、event_news 0/43。synthesis・actor_sync は meta に article_id が無く判定不能 (記録なし)。valid の loss は spotlight・深掘り系で楽観的になる。
7. 【事実】**s27 (`dataset_s27_rb8_det11`, train 6,592 / valid 279、合計 6,871。うち train の 266 行は meta キー無し) は gate `passed: false`**。落ちるのは `3_provenance` の 73 (pair 70 行の meta なし ほか、課題ごとに rubric が複数版 = ioc_verify・triage・dedup_judge) だけ。`13_teacher_defects` は 0、`18_teacher_defects_info` は 63 (情報のみ)。

---

## 1. データセットの系統と版 (棚卸し)

| データセット | 行数 train/valid | 作成 (ファイル mtime) | 備考 / 出典 |
|---|---|---|---|
| `data/mlx/dataset_n20_b3` | 5,356 / 116 (gate 5,472) | 11-14 (本体)、11-28 追加ファイル `defect_corrections_1128.jsonl` | n21 の親。関門は 11-14 時点 (1〜13_untranslated_paragraph) で PASS。11-28 の不具合の型の掃引には未対応 (後述) |
| `dataset_n21_a2〜a5` | a4 5,154 / 110、a5 5,354 / 110 | a4 12-04、a5 12-10 02:30 | 途中版。a4 は深掘りの選定 v2 の付け直し中断時の暫定 (対象 218 位置を外した) |
| `dataset_n21_a6` | 5,311 / 110 | 12-10 05:28 | 翻訳 +旧 Sonnet 行 76 の Opus 付け直し (relabel_1210) |
| **`dataset_n21_a7`** | **5,352 / 110** | **12-10 11:03** | 最新。a6 + 翻訳 41 (relabel_1210b)。親 = `dataset_n20_b3`。生成 `n21_teacher/assemble_n21_a2.py` |
| (a8) | 翻訳行ファイルのみ 1,025 行 | 12-10 12:52 | 未組立 (上記) |
| `dataset_s27_rb8_det11` | 6,592 / 279 (gate 6,871) | 12-04 05:00 | s27 の最新。親 `dataset_s26_rb7_sirword` → det → det2…det11。manifest の `note` に「要約の基準の挿入と importance の Opus の付け直しは未」とあるが det 初版の文のままで古い (docs/s27_teacher_plan.md §12 で v8r8 rev2/rev3 は反映済み) |
| `dataset_s27_claim_fa_only` | — | — | claim_support 確認用 (本体へは det11 で統合済み) |

出典: 各 `manifest.json` / `assembly_report.json` / `quality_gate*.json`、`docs/s27_teacher_plan.md` §8〜18、`data/mlx/n21_teacher/DECISIONS.md`。

---

## 2. n21 (a7) の課題別の表

行数は a7 の train / valid。出どころは meta の rubric・teacher の頻度集計 (私の集計) と assembly_report。

| 課題 | 行 train/valid | 一意入力 | 教師・effort | rubric / 版 | 出どころ (assembly_report) |
|---|---|---|---|---|---|
| event_news | 2,172 / 25 | 724 | Opus 5.5 high (全行) | `eventnews/refine_v8.j2` (eventnews-v8、subject + discrepancy 側 + date)。v7 から差し替え (親の v7 2,212 位置 → v8b) | origin v8_fixed 2,130 / s2_large_event 42。audit2 status: pass 2,019 / fixed 147 / recovered_date 6。v8b 保持 770 行のうち pass 713・fixed 55・recovered 2 |
| spotlight | 813 / 16 | 271 (段ごと: events 273 / outlook 270 / notes 270) | Opus 5.5 medium | `pir_spotlight_staged_v7.j2` (段ごと) | 親の kept_parent 730 + audit2 差し替え 99 (pass 93・fixed 6)。drop 3。全行 meta.provisional=True (意味は meta から読めない = 記録なし) |
| synthesis | 267 / 3 | 89 | Opus 5.5 medium | `render_v9.j2` (slot_render、cot_notes=False) | fix1128 の audit2 版に差し替え (pass 255・fixed 15)、drop 55 |
| deep_dive (本文) | 270 / 5 | 90 | Opus 5.5 medium | `weekly_recap_v3.j2` (teacher_variant anchored_v4) | 親 (n20_b3) のまま 275 位置、11-28 の defect_corrections で relabel/decide のうち書き直していない 10 位置を除外 |
| deep_dive_select | 710 / 18 | 355 | Opus 5.5 medium | DB deep_dive_rubric を元に**規則 v2** (pir 1 =「どの SIR にも当たらない海外事案」・roi 1 の定義変更・rationale 3 文以内) | 全 710 行が v2 の文面 (`SIR への該当を優先` を含む、私の集計 710/710)。v2 の付け直し (fix1204): 対象 221 のうち ok 198・drop 23 (12-10 02:29 FINISHED、使用 Opus 約 1,013 回) |
| translate | 1,002 / 37 | 1,002 | Sonnet (claudecode:sonnet) 862、Opus 140 | `prod-2026-10-18+gate-v1` 797 (Sonnet・素の入力)、`prod-translate+passthrough-v1` 205 (token 入り) | plain 803・token 199。内訳: no_tokens_plain 770・token_added 187・token_replaces_plain 128・token_with_plain_kept 59 (assembly_report)。DPO chosen 36・gaps 29・trillion 40・recovered 25 ほか |
| actor_sync (MITRE 和訳) | 118 / 6 | 118 | Sonnet | `prod-2026-10-18+gate-v1` | 親のまま。n20_b3 は 119 (1 行を defect で除外) |

### 2-A. 品質の確認 (課題ごと)

- **event_news**: 【事実】v8b の書き直し (Opus 5.5) → 一次監査 → **二次監査 audit2** (逆引き: 主張ごとに原文の該当箇所を探す、audit2 パイロット 11 行で S3 の誤り 4/4 検出・通過 7 は誤報 0) → 直しは最大 2 回。保持 770 のうち pass 713・fixed 55・dropped 2 (うち 2 行は 12-03 追補で決定論の関門に通し `recovered_date` として復帰)。S3 の抜き取り 60 件では保持行のうち 4/60 に誤りが残っていた (DECISIONS 12-03 の記述)。決定論の関門: 8b_event_news_length_v8・fact_anchor 系・guard 除外 (guard 18 行・leak 3 行を除外)。【事実】私の簡易再掃引: BLUF 5 文以上の行 0 (n20_b3 の旧版では 111/756 一意)、「1 媒体のみ」系の語 0 (event_news)。caveats が空の行 615/2,172 (28%、内容の問題かは不明)。
- **spotlight**: 【事実】audit2 の対象は 99 位置 (pass 93・fixed 6) のみ。残り 730 位置は「親のまま kept_parent」で、11-28 の開いた監査 (n20_b3 spotlight) で重い指摘 3/6・「単一の source」32/288 (誤りは標本 1/10) が出た層。【事実】私の簡易再掃引: 「単一 source / 単一のニュース source」系の語を含む出力 108/813 行 (13%)。これは本番でも実際に出る言い回しか、誤りかの裁定は 11-28 で「標本 1/10 が誤り」(教師の誤りは少数) で止まっている。
- **synthesis**: 【事実】11-28 の掃引で文数超過 59/111 行、Opus 標本 6/6 に重い指摘 (出典の捏造・未確認の帰属の断定)。fix1128 で付け直し (state_1128 ok 454 / drop 110、audit2 pass 394・fixed 59・dropped 1)。a7 では 267 行が差し替え後、drop 55 位置。私の簡易再掃引: implication 2 文以上・world 3 文以上・headline 2 文以上の行 = 0。
- **deep_dive (本文)**: 【事実】a7 は親のまま。11-28 の開いた監査で標本 4/6 に重い指摘 (段階の断定・根拠の無い因果・入力の見出しと本文の不一致)。NOTE_defects_1128 の注記「n20 の親を継ぐなら全件の点検が要る」に対する全件点検の記録は見つからない (記録なし。`n20_teacher/dd_*` に 11-13 の n20 時点の Opus 監査 `dd_audit_1113.py`・`dd_opus_full_1113.py` あり。結果の件数は未確認)。
- **deep_dive_select**: 【事実】11-28 の開いた監査で標本 6/6 重い指摘 → 根はプロンプトの anchor 矛盾 (サイバー前提の pir anchor と「(サイバー以外)」の SIR、233/419 行で減点)。fix1128 (state ok 454 の一部) → audit2 → 規則 v2 付け直し (fix1204、221 対象で ok 198 / drop 23)。落とし率 90/419 (21%、12-03 見直し)。12-03 の見直しで落とした理由の最大は pir 48・事実/留保 22・文数 18・roi 16・novelty 7。
- **translate**: 【事実】(1) 親の Sonnet 行 839 → **a8 用に Opus が 825 行を監査**: 問題なし 694・軽微のみ 124・重い問題あり 7 (`relabel_1210b/sonnet_audit.jsonl`)。a7 にはこの除外が未反映 (a8 のみ)。(2) 保持行を壊した旧教師 76 行を Opus で token 入りに付け直し (relabel_1210: 監査 76 行で問題なし 45・軽微 20・重い 11 → 修正・再監査) +64 行 (relabel_1210b: 問題なし 45・軽微 17・重い 2 → 修正 6 → 5 問題なし・1 軽微)。(3) trillion 40・recovered 25 は全件 Opus 点検済み (REPORT.md: 重い 11 → 直し 5 + 落とし 6、再監査 5/5 合格)。(4) DPO 36・gaps 29 は Opus 検証済み (REPORT_dpo_gaps.md)。(5) 11-28 の n21 翻訳標本 Opus 監査: 重い指摘 1/5 (組織名の和訳・意味の付け足し)、n20 翻訳 1/10。【事実】a7 の translate 行の audit 証跡 (meta.audit) は 0/1,039 (a8 で付与予定)。
- **actor_sync**: 【事実】Sonnet 生成 (親のまま)。11-28 の開いた監査 6 行中 1 行に重い指摘。n20 時点の `n20_actor_sync_audit_fix_1113.jsonl` で直し済みの記録あり (件数は未集計)。

### 2-B. 既知の欠陥の状態 (NOTE_defects_1128 / teacher_defect_audit_1128 / DECISIONS)

| 欠陥 (出典) | 状態 | 根拠 |
|---|---|---|
| 事象ニュース「1 媒体のみ」系 268/756 | **直した** (v8b の指示が媒体数を書くことを禁止、a7 の出力で 0 件)。本番プロンプトの規則 (refine_v7.j2 181・199 行ほか) は**教師と食い違ったまま** (切替時は feat/n21-v8-gate の refine_v8.j2 を使う前提) | DECISIONS 12-03 |
| 事象ニュース BLUF 4 文超 111 行・カタログ値の直接記載 28 行 | **直した** (v8b 書き直し。私の再掃引で BLUF 5 文以上 0) | NOTE_defects_1128 / 再掃引 |
| 事象ニュース「但し書きの創作・中心事実の脱落・留保の脱落」(Opus 標本 14/15) | v8b 書き直し + audit2 で対処。S3 抜き取りの残り誤り 4/60 は audit2 で対処。**audit2 後の独立標本での率は記録なし** | DECISIONS 12-03 |
| 状況総括の文数超過 59/111・出典の捏造 | **直した** (fix1128 + audit2、再掃引で文数違反 0) | 同上 |
| 深掘りの選定 pir anchor の矛盾 | **規則 v2 で直した** (教師 710 行が v2 文面)。**本番の DB rubric は版 5 のまま**で教師の追加規則・v2 が無い。下書き `fix1204/deep_dive_rubric_db_draft.json` は未適用。切替時に DB rubric 更新が必須 | DECISIONS 12-03 追補 A / 12-04 |
| 深掘り本文 標本 4/6 重い指摘 | **残っている (全件点検の記録なし)** | NOTE_defects_1128 |
| Spotlight「単一のニュース source」32 行・前期の見立てに当期が混入 1 件 | **見直しのみ**、教師は未修正。私の再掃引で 108/813 行に該当語 | teacher_defect_audit_1128 / 再掃引 |
| 翻訳の組織名の和訳・意味の付け足し (標本 2/15) | a8 の Opus 監査で重い 7 行を除外 (a7 では未除外) | relabel_1210b |
| translate の文字化け入力 4 行 (n20_b3 の train:1095・3979・4165・4755、Shift_JIS を GBK で読んだ形) | **除去の記録は不明**。a7 では「units_note 6 行」と「defect_opus_open_audit_heavy 1 行」を親から除外 (parent_pre)。この 4 行が含まれるかは記録なし。【事実】a7 の event_news 入力 6 行 (= 2 一意 × 3) に U+FFFD (置換文字) が残る | NOTE_units_1128 / 私の集計 |
| 数値の単位の誤り | 真の誤り 0 件 (lakh/crore は gaps で直し、b3 の 2 行は置換) | NOTE_units_1128 |
| fix1128 の予算超過 (ach 系、s27) | 約 1,395 回で上限 1,100 超 (並走で計数が二重)。整合は監査の最終出力で照合 | teacher_defect_audit_1128 §6 |

### 2-C. 被覆の弱さ (n21、本番の分布に対して)

- **事象ニュース**【事実】一意入力 724 の記事数分布: 1 記事 295・2〜3 記事 387・4〜7 記事 26・8〜14 記事 16・15 記事以上 0 (私の `^[N]` 集計、近似)。12-09 監査 F1/F2 は 15 記事以上の生きた事象 26 件・巨大事象の混成を指摘している。教師は**大事象 (4 記事以上) が 42 一意 (5.8%)** で、`s2_large_event` 42 行が補い。巨大事象・別事案混在の入力の教師は 0 (【推定】本番の入力は 8 件超なら `select_members` で絞られるが、混成事象での書き方 (複数事案の並記を避ける等) は教師に無い)。F4 の混成 (まとめ記事が入った事象) の入力が教師にあるかは記録なし。
- **synthesis**【事実】一意 89。日次/週次の別が user の先頭 3,000 字から読めたのは 5/89 のみ (日次 2・週次 3) = 判別不能 (記録なし)。【推定】**本番は 11-27 から `SYNTHESIS_PATTERNS=1`** (パターン版 `render_patterns.j2`) で、教師は `render_v9` の slot_render。パターン版・見出しの件数文・総括 (OVERALL_ASSESSMENT) の課題の教師は n21 にない (CLAUDE.md の 11-19・11-27・11-28 行)。12-09 F1 (注目と箇条の別事案)・F2 (同一行 4 回)・F4 (KEV 情勢の claim が事実と逆) はいずれも台帳・パターンの出力側の問題で、synthesis の教師にその型の手当ては見当たらない。
- **spotlight**【事実】一意 271 (段ごと)、PIR 18 種に分布: 最多 pir_geopolitical_cyber 26・pir_minor_supply_chain 25・pir_minor_security_vendor_breach 22・pir_critical_infra 22、最少 pir_emergency_alerts 3・pir_integrated_cyber_ops 3・pir_russia_apt 3。【推定】SIR が増えた状態 (本番 PIR 21 件前後) に対し、教師の PIR の被覆に偏り。
- **deep_dive / deep_dive_select**【事実】as-of の窓の月が 2026-05〜10 (deep_dive は 05〜10、select は 05〜11 の 10 件のみ)。**11 月・12 月の窓が教師にほぼ無い**。deep_dive 一意 90・select 一意 355。select の rationale は 3 文以内 (v2) だが、12-09 F8 の型 (節をまたぐ内容の混入・出典欄が Grok の投稿リンク) に対応する教師の手当ては見当たらない (記録なし)。
- **translate**【事実】言語 (stratum がある 797 行): en 595・fr 79・zh 58・other 31・ko 19・pt 7・de 4・es 3・ru 1。長さ: 3,500+ 294・500〜1,500 250・1,500〜3,500 162・500 未満 91。stratum の無い 205 行は n21 追加 (gaps・DPO・trillion・recovered・relabel)。日本語原文は教師に含まれない (翻訳対象外)。12-09 監査の取り込み (GBHackers の本文が取れない・薄い Grok・SCMP の paywall) は翻訳教師の被覆とは別件。
- **actor_sync**【事実】入力は 500 字未満が 96/118。MITRE 同期の和訳として妥当だが 118 行の単純な課題。
- **版の混在**【事実】translate は rubric 2 版 (関門 3 が落ちる原因)。a7 の translate は Sonnet 862 + Opus 140 で教師モデルが混在し、passthrough (token 入り) 行にも Sonnet 生成 65 行がある。event_news は 100% v8 (v7 混在なし)。
- **リークの疑い**【事実】(a) valid の article_id が train と重なる (上の 0-6)。(b) 評価集合との重なりは guard 除外済み (event_news 18+3 行を除外、translate は `translate_eval_disjoint` で clean_regression 84 窓との重なり 0)。(c) DPO 36 窓は評価から除外 (`translate/dpo/heldout_keys.json`)。

---

## 3. s27 (`dataset_s27_rb8_det11`) の課題別の表

行数は gate の `rows_per_task` (train+valid 合計 6,871) と manifest の `task_counts` (new_train / new_valid)。教師は meta の頻度集計。

| 課題 | 行 (gate 合計) | 教師・effort | rubric / 版 | 品質確認 (出典の文書) |
|---|---|---|---|---|
| summary | 1,003 (train 943 / valid 60) | Opus 553、**s22 継承 390 (行ごとの教師記録なし)** | summarizer_rubric **v8r7 → v8r8 rev3** (日本の被害の節・title_ja の規則を差し替え) | Opus 開いた監査 3/15 に重い指摘。v8r8 rev2 の新標本 48 件で事前登録の 3 線合格、日本の被害 75 行を付け直し (low→medium 11)。題のコピー 144 行を決定論で直し (rev3)。**390 行は教師の記録がなく Opus 確認の有無は不明 (記録なし)** |
| triage | 1,073 (993 + 80 pir 駆動 = 地政学の救済) | Opus (medium / high 混在) | `2026-10-08.8-flat` + `s27-probe-labels-1128` 混在 (gate 3 の複数版) | 開いた監査 2/15。det9/10 で平たい triage を現行の文の正解に統一 (triage_train_1128 の 318 件のうち 194 行を追加 = train 189 + valid 5。境界 90・評価重なり 15・長い理由 19 は外した) |
| pir | 434 | Opus | `pir_teacher_v2` (SIR 文面。434/434 が SIR 化済み) | 開いた監査 0/15 |
| pir_focus | 235 | Opus | pir_focus_teacher_s24c_v62 | 開いた監査 1/15 |
| judgment | 389 | Opus medium | judgment_teacher_s24b_v1 (vnext rubric ブロック) | 開いた監査 6/15 に重い指摘 → 24 行直し + recap 21 行 + T5/T7/T8 の決定論の変換 (日付・例外 3 種)。残る動機/rationale の食い違い 5 行は情報のみ (`18`) |
| axes | 316 | Opus | `2026-10-17.10-axes` ほか。T9 で recent_action・recoverability を外した形 | 開いた監査 3/15。決定論で入力・出力の鍵を変換 (316 行)、NA の新行 3 + 差し替え 1 行は Opus 2 回一致 |
| kind | 429 | Opus | `kind-roundup-2026-10-29b` 424 ほか | 開いた監査 1/15 |
| ach | 203 (train 197 / valid 6) | Opus high | ground_incremental 等の現行版 + 11-28 の約束 K1〜K8 | **全 354 行 (ach+ach_aux) を Opus で付け直し** (入力だけから書き直し → 決定論の関門 → 独立監査 → 直し → 再監査)。合格 306/354 (86%)、直し 2 回で不合格の 48 行は外した。13 の ach 項目は合格行で 0 |
| ach_aux | 103 (train 100 / valid 3) | Opus high | `ach_fix_1128_v1` | 同上 (red-team 49/52・ground 22/35 合格) |
| detect_claim | 191 | Opus medium | detect_claim_s26_v1 (`synthesis/detect_cluster_claim.j2`、input_v2) | 開いた監査 1/15。**教師の印 `[task: detect_claim]` と本番の `DETECT_CLAIM_WRITE` の印 `[task: detect]` の食い違いが既存 (12-03 に印の登録を s26 系統のみで追加)** |
| org_identity | 386 (Yes 179・No 207) | Opus high | org-alias-d-v1 ほか | 開いた監査 0/15。文脈の窓を本番の関数 (`ORG_IDENTITY_CONTEXT_WINDOW=1`) で 72 行再生成、Yes 44 行を Opus で確認、材料の記事が無い 68 行を除外、層 XS の No を 20 行追加 (比率 15.5%) |
| ioc_verify | 217 | Opus medium | ioc_verify_teacher_s24b_v1 184・s26-teacher-ioc-v1 23 (複数版) | 開いた監査 3/15。v4 パッチ 31 行。CVE を羅列で drop する v4 の方針がプロンプトに書かれていない 26 行は判断待ちのまま (情報のみ) |
| dedup_judge | 164 | Opus medium/high | dedup_judge_teacher_s24b_v3 90 + s27_v1 69 (複数版) | 開いた監査 1/15。unclear の基準を 1 つに統一 (duplicate 47.0%・different 32.9%・unclear 20.1%、Opus 49 回) |
| pair | 70 | (meta なし) | — | 開いた監査 1/15。**70 行は meta が無く出どころ不明** (関門 3 の違反) |
| pair_probe | 445 (train のみ) | Opus high | s27-probe-labels-1128 | 対の問い v2 257 + v3 110 + 定義 78。評価との重なり 0。logprob 書式 (Gemma 4) との roundtrip 一致を全行確認 |
| geo_judge | 240 (train のみ) | Opus high | s27-probe-labels-1128 | QD の正例 3 → 14 に補強 (D の手掛かり 20 件、Opus 13 回) |
| claim_support | 605 (A 218・B 60・C 327) | Opus high (2 回独立) | s27-probe-labels-1128 (NLI 3 択) | 食い違い・boundary 144/704 組を外した。数値の作り替え行から非現実の日付を除去。claim_probe_v2 判定集との重なり 0 |
| article_scope | 170 (train 164 / valid 6) | Opus high (2 回独立 + 3 回目) | s27-probe-labels-1128 | 一致 245/256 (95.7%)、割れ・境界の行は教師にしなかった (200 行 → 評価 guard で 30 除外 → 170) |
| 知識 QA (MITRE 等) + 「none」 | 198 (meta 無し 198 行) | 記録なし | — | 開いた監査 1/4。**meta が無く出どころ不明** (Explain/Describe MITRE の系) |

注記 【事実】
- gate の行数 6,871 と train+valid の合計 (6,592+279=6,871) は一致。train の 266 行 (知識 QA 198 + pair 68) は meta キーが無い。
- logprob で答える課題の比率: 1,460 行 = 21.2% (org_identity を含めると 26.9%)。以前の上限 12% は利用者判断で超過を許容 (s27_teacher_plan §18)。干渉は評価で課題ごとに見る方針で、評価結果はこの調査の範囲外 (記録なし)。
- 評価との重なり 82〜83 行 (ach 系・多記事評価の根拠のみ) は意図して残し manifest の `eval_evidence_overlap` に記録。
- 要約の本文長 【事実・私の集計】943 行中、本文 <600 字が 70 行 (7.4%)、<300 字が 20 行、最小 0 字。ソース 192 種。12-09 の取り込み監査が指摘した「薄い Grok 投稿から本文に無い要約」型の教師 (本文が URL のみ・x.com/i/article のみ) が含まれるかは記録なし。

### 3-A. 12-09 監査が見つけた失敗の型 × 教師への入り方

| 12-09 の失敗の型 (出典) | 対応する課題 | 教師に入っているか |
|---|---|---|
| F4 KEV・脆弱性情勢の claim が悪用の事実と逆に書き換わる (audit_ledger_synthesis F4) | ach / ach_aux / claim_rewrite | 【事実】ach 教師の K1〜K8 は極性・帰属根拠・二重計上を扱うが、**KEV の「悪用の確認」を claim が落とす型への明示の規則は記録なし**。標本に KEV 情勢が含まれるかも記録なし |
| F5 被害組織自身の公表が leading=unverified_or_false (台帳の主語が「帰属」) | ach | 【事実】教師は帰属を leading にする現行設計のままで、発生と帰属の分離は教師に無い (本番側の設計課題。教師を先に直すと本番の台帳と食い違う) |
| F7 常設の問いの向き食い違い (固着) | ach (claim の向き) | 【事実】11-10/11-28 の向きの関門は本番側。教師に固着の型の行があるかは記録なし |
| F3 開設時 seed に別事案が混入 | detect_claim / 台帳の seed | 【事実】detect_claim 教師は塊 → claim 1 文で、塊の混入を含む入力の手当ては記録なし。seed の E2 検証は本番の影の記録 (LEDGER_SEED_PROBE) で、教師には入っていない |
| F8 週次深掘りの節をまたぐ混入・出典が投稿リンク | deep_dive | 【事実】教師は親のまま (標本 4/6 重い指摘が未解消)。「別の節の点」を落とす手当ての教師は記録なし |
| F1/F2/F4 事象の巨大化・分裂・混成 | event_news / pair 系 | 【事実】event_news 教師の最大規模は 8〜14 記事 (16 一意)、15 記事以上 0。混成事象の入力は記録なし。pair 系は対の定義 v2/v3 と article_scope で混成の境目を扱う |
| B7 薄い Grok 投稿の要約の捏造・CVE の本文照合 | summary | 【事実】gate 6 (本文にない識別子) は 0。薄い本文 70 行は含む。本文が URL のみの入力は記録なし |
| B3/B5 SIR・PIR の過剰該当 (低精度 SIR) | pir / pir_focus | 【事実】pir 434・pir_focus 235 で、開いた監査 0/15・1/15。12-09 の低精度 SIR 7 本・emergency_alerts の誤該当への教師の追加は記録なし |
| A2 重複抑止が別の被害者を抑止 | dedup_judge / pair_probe | 【事実】unclear 基準統一・different の補強 (5 組) を実施。委託先・提供元の別の被害者の型の行が含まれるかは記録なし |

---

## 4. 版・rubric の混在・重複・リークの一覧

| 項目 | データ | 内容 | 出典 |
|---|---|---|---|
| rubric 版の混在 | n21 translate | `prod-2026-10-18+gate-v1` (Sonnet・素の入力) 797 と `prod-translate+passthrough-v1` 205 | a7 quality_gate 3 |
| rubric 版の混在 | s27 triage / dedup_judge / ioc_verify | triage 2 版 (`2026-10-08.8-flat` と probe-labels)、dedup_judge 2 版 (unclear 基準統一済み)、ioc_verify 2 版 | s27 quality_gate 3 |
| 出どころ不明 | s27 | pair 70 行 (meta なし)、知識 QA 198 行、summary の s22 継承 390 行 (行ごとの記録なし) | s27 quality_gate 3 / meta 集計 |
| 教師モデルの混在 | n21 translate | Sonnet 862 + Opus 140。**Sonnet の親 832 行のうち Opus 監査済みは a8 でのみ反映** | a7/a8 の meta |
| 複製 (同一入出力の水増し) | n21 | 意図した露出 3 回 (一意の 3 倍): event_news 724→2,172、spotlight 271→813、synthesis 89→267、deep_dive 90→270、select 355→710。出力は完全同一 | 私の集計・manifest の intended_exposures |
| 記事単位の train/valid 重なり | n21 | spotlight 321/321・深掘り 123/141・select 265/292 (valid の article_id が train に出る)。input_sha の重なりは 0 | 私の集計 |
| 関門 9 の train/valid 入力重なり | s27 | 0 (`train_valid_overlap_inputs: 0`、完全重複 0、同入力で別ラベル 0) | s27 gate 9 |
| 評価リーク | n21 | guard 除外 event_news 18 行 + leak 3 行 (a7)。translate は評価 84 窓と重なり 0 | assembly_report |
| 評価リーク | s27 | guard 該当 0、評価新しい行 0。ach 系 83 行・多記事評価 56 行は意図して残し記録 | s27 gate 10 / manifest |
| 古い注記 | n21 / s27 | n21 manifest の created、s27 manifest の note | 上記 |
| ゲート未適用 | n21 | `13_teacher_defects` が a6/a7 の関門に無い (s27 には有り)。**n20_b3 は 11-28 の新関門で 663 位置が違反 (FAIL)** と記録されている (teacher_defect_audit_1128 §5) | gate JSON / 監査文書 |

---

## 5. 私が確認していない点 (記録なし・要追跡)

- 深掘り本文 (n20 親継承) の全件点検の結果、spotlight 730 位置 (親のまま) の Opus 全件点検の有無。
- a7 の meta.audit が translate に付いていないため、a7 を使うと Sonnet 行の重い問題 7 行が残る (a8 未組立)。a8 の Opus 133 行の監査 (12 行まで) の完了状況。
- synthesis の日次/週次・窓の分布、spotlight/synthesis の as-of の月の分布 (meta に window_end が無い)。
- s27 の「none」198 行と pair 68 行の出どころ、summary の s22 継承 390 行の検証履歴。
- `docs/research/llm_training/` 配下 (n20_plan・s24_plan・training_recipe_v2 ほか) の教師の設計上の注意は一覧確認のみで精読していない。

## 出典ファイル (主要)

- `/path/to/kuebiko/data/mlx/dataset_n21_a7/{manifest.json,assembly_report.json,quality_gate_n21.json,train.jsonl,valid.jsonl}` (a6 も同形)
- `/path/to/kuebiko/data/mlx/dataset_s27_rb8_det11/{_manifest.json,quality_gate.json,train.jsonl,valid.jsonl}`
- `/path/to/kuebiko/data/mlx/dataset_n20_b3/{quality_gate.json,train.jsonl,valid.jsonl}`
- `/path/to/kuebiko/data/mlx/n21_teacher/{NOTE_defects_1128.md,NOTE_units_1128.md,DECISIONS.md,assemble_n21_a2.py,gate_n21.py}`、`eventnews/v8b/audit2_results.jsonl`、`fix1128/{state_1128,audit2_state}.jsonl`、`fix1204/{state_dds_v2.jsonl,progress.log,rubric_v2.py}`、`translate/{REPORT.md,REPORT_dpo_gaps.md,relabel_1210*,n21_translate_rows_a7/a8.jsonl}`
- `/path/to/kuebiko/data/mlx/s27_teacher/{DECISIONS.md,BUILD_PLAN.md}`
- `/path/to/kuebiko/docs/s27_teacher_plan.md`、`docs/teacher_defect_audit_1128.md`、`docs/teacher_numeric_unit_audit_1128.md`
- `/path/to/kuebiko/data/eval/audit_1209/{SUMMARY.md,audit_eventnews.md,audit_ledger_synthesis.md,audit_ingestion.md}`

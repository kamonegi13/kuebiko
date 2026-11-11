# EVAL-S26: s26 (`kuebiko-sft:s26`) の step ごとの評価の事前登録 (s24ci65 との対の比較)

- 作成: 2026-11-12 (台帳の項目 EVAL-S26。利用者の指示「Claude Max が 11-17 で終わる、17 までに可能な限り前倒し」に合わせた日程)。
  **この文書のコミットが、判定集の凍結 (§9)・両腕の実行 (枠 GPU-D1、11-14 11:00 JST)・Opus の裁定のどれよりも前**。
  作成時点で s26 は学習前 (教師の完成 11-13、起動 11-13 夜の見込み) で、本書の標本に対する s26 の出力・裁定は 1 件も存在しない
- 対象の判断: **SW-S26** が S 枠 (fast / reasoning ティア) を `kuebiko-sft:s24ci65` から `kuebiko-sft:s26` へ移す 15 step
  (台帳 EVAL-S26 の `judged_config.steps`) のうち、**本書が判定する step** と、他の事前登録に判定を委ねる step の振り分け (§2)
- 判定の単位は **step**。束 (SW-S26) の出荷は step ごとの合否の合成 (§7)
- 範囲外: dialog ティア (`claudecode:haiku` のまま。s26 に dialog は求めない、利用者決定)・embedding・n20 の 5 step (`n20_eval.md`)・翻訳 (`n20c_translate.md`)

## 0. 作成時に見たもの (正直に書く)

1. 台帳 plan.yaml の EVAL-S26・EVAL-S26-SYN・GPU-D1〜D4・SW-S26・TRIAGE-GOLD-S26・THIN-JUDGE・P0-11-GOLD の欄、`data/eval/plan_ledger/frontload_1112.md` (日程・窓 W1〜W4・Opus 回数)
2. 既存の事前登録: `triage_gold_s26.md`・`triage_gold_s26_supp.md`・`s26_importance_relabel.md` (§6-C)・`thin_body_s.md`・`pir_focus_claim.md`・
   `s26_eval_syn.md`・`s26_capability_check.md`・`org_identity_s26_eval.md`・`s26_ml_gold.md`、過去のモデル評価の型 `data/eval/S24_eval_preregistration.md`
   と結果 `data/eval/S24c_results.md`、精度の目標 `docs/accuracy_targets.md`、学習の手順 `data/mlx/s26_train_plan_1113.md`
3. 判定集の構造の数だけ: `rp9_frozen` の層 (A_cyber_high / B_cyber_medium / C_cyber_low / D_noncyber / E_grok 各 30、重み付き)・`frozen_focus_units` 19・
   `triage_fresh_s26` (正解 high 13 / medium 38 / low 99・境界 39) と補い 70 (high 23 / medium 32 / low 15・境界 30)・`rp9_imp_s26` (high 25・境界 78)・
   `thin_fresh_1103` (<300 字 43 / 300-450 字 57 / 450-600 字 50)。**s26 の出力は見ていない**
4. 過去の水準 (s24c の結果表) は**線を決めるときの参考にしたが、現行 s24ci65 の値を真値として線に使わない** (§6 の原則 1)。s24ci65 は同じ入力に当てる対照の腕

## 1. 仮説

H1: 同じ入力で、s26 の各 step の出力の質は s24ci65 に劣らない (非劣性)。
H2: s26 の重い誤り (行為者・対象・数値の誤り、重い取り違え、見逃し) は、step ごとの絶対の上限 (§6) を超えない。
H3: s26 が新しく学習した step (要約の v8r7・SIR 別の要点の v6 系・IOC・判断の型・軸など) で、s26 は s24ci65 より良い、または同等である。H3 は判定に使わず記録する (合否は H1 と H2)。

## 2. step の振り分け

| step | 判定する事前登録 | 備考 |
|---|---|---|
| `triage` | **本書 §6-1** | 判定集 gold:triage_fresh_s26 ∪ supp (作成済み) |
| `article_summary` (要約・TTP・importance) | **本書 §6-2** + `s26_importance_relabel.md` §6-C (拘束) | 判定集 gold:rp9_frozen・gold:rp9_imp_s26 |
| `severity_axes` | **本書 §6-3** | |
| `pir_llm_judge` | **本書 §6-4** | |
| `pir_daily_focus` | **本書 §6-5** | rp9_frozen の要点 19 単位 |
| `thin_body_judge` | **本書 §6-6** + `thin_body_s.md` §6 (拘束) | 判定集 gold:thin_fresh_1103 |
| `dedup_cluster_judge` | **本書 §6-7** | |
| `event_kind` | **本書 §6-8** (回帰の確認のみ) | |
| `ioc_llm_verify`・`judgment_classify` | **本書 §6-9** | 旧台帳は指標が無かった |
| `synthesis_analysis`・`ledger_ach_aux`・`synthesis_detect`・`detect_claim_write`・`pir_focus_claim_judge` | `s26_eval_syn.md` (§9 は §9.8 で改訂済み。本書 §8) | |
| 型 D の「実証済み」の癖 | `s26_capability_check.md` | 本書の束の合否には、その結果を「参考」として載せる (§7) |
| 組織同一性・ML 5 本 | `org_identity_s26_eval.md`・`s26_ml_gold.md`・S26-J-ML | 本書の対象外 |

## 3. 腕と入力

| | 基準腕 (対照) | 候補腕 |
|---|---|---|
| モデル | `kuebiko-sft:s24ci65` (全 step) | `kuebiko-sft:s26` (全 step。step 上書きは台帳 `judged_config` の 15 step がすべて s26) |
| 要約の基準 | v8r4 (`SUMMARIZER_RUBRIC_V8R4=1`、**今の本番**) | v8r7 (DB の版 8 = `data/eval/S24A_rubric_v8r7.json`、`SUMMARIZER_RUBRIC_V8R4=0`) |
| 旗・プロンプト | 本番の値 | s26 を入れるときの旗の組 (`DETECT_CLAIM_TASK_MARKER=1`・`PIR_JUDGE_SIR_WORDING=1`・`ORG_IDENTITY_ORG_QUESTION_V2=1`・`LEDGER_CLAIM_DIRECTION_GATE=on`・`ORG_IDENTITY_SFT_JUDGE=1`) |
| 課題の印 (`task_prefix`) | 本番の値 | s26 の学習どおり。**s26 が `model_registry` に登録される前は `prefix_for` が空**のため、使い捨てのコンテナで `SFT_TASK_PREFIX_MODELS`・`MODEL_EVAL_ALLOW` に s26 を入れる。印が付いたことを各 step の最初の 3 件で確かめ、付いていなければ中止 |
| その他の割当・ML・関門 | 本番の値 (両腕で同一、sha256 を manifest に) | 同左 |

- **要約の「基準の版の違い」を分けて測る**: 腕の組は 2×2 のうち 2 つ (s24ci65×v8r4 = 今の本番、s26×v8r7 = 出荷の形) が主。
  台帳の記述どおり s24ci65×v8r4 は rp9_frozen **全 150 件**で作る。併記の組 s26×v8r4 を **30 件**
  (各層 6 件、`random.Random(20261112)`) だけ作り、「基準の版の効果」と「モデルの効果」を分ける記録にする (判定に使わない)
- 同じ入力に両腕を当てる。入力は凍結物から本番の組み立てで 1 回だけ作り、sha256 を manifest に残す。各入力 1 回 (再試行は本番と同じ構造化の再試行のみ)
- 生成の設定は各 step の本番の値 (`think`・温度・timeout)
- 実行は**使い捨てのコンテナ**で、本番の毎時の LLM ジョブを止めて (PSTOP-GPU-D1)。評価を本番コンテナの中で回さない (CLAUDE.md §7)
- モデルの digest (`ollama show` の値) と取り込みの時刻を manifest に残す

## 4. 母集団と標本 (判定集の同一性を含む)

判定集は**ファイルのパスと sha256** で同一視する (README)。学習・調整に使った集合は判定集にしない。

| 判定集 | path | sha256 | 行 | 作成 | 使う step |
|---|---|---|---|---|---|
| `gold:triage_fresh_s26` | `data/eval/triage_fresh_s26/gold.jsonl` | e5446d60…37d4 | 150 | TRIAGE-GOLD-S26 (作成済み) | triage |
| `gold:triage_fresh_s26_supp` | `data/eval/triage_fresh_s26/supp_gold.jsonl` | d4603330…f555 | 70 | 同 (作成済み) | triage |
| `gold:rp9_frozen` (記事) | `data/eval/rp9_frozen/frozen_articles.jsonl` | 886cb53c…5601 | 150 | RP-9 (作成済み、層 5 × 30) | 要約・TTP・importance の盲検・軸・SIR・dedup の材料 |
| `gold:rp9_frozen` (要点) | `data/eval/rp9_frozen/frozen_focus_units.jsonl` | ef5001d1…4e07 | 19 | RP-9 (作成済み) | pir_daily_focus |
| `gold:rp9_imp_s26` | `data/eval/rp9_imp_s26/gold.jsonl` | b6d93620…8ac | 150 | S26-IMP-RP9-GOLD (作成済み) | importance (`s26_importance_relabel.md` §6-C) |
| `gold:thin_fresh_1103` | `data/eval/thin_fresh_1103/gold.jsonl` | 6649fc6e…a3a | 150 | THIN-GOLD (作成済み) | thin_body_judge |
| `gold:pir_focus_fresh_1104` | (P0-11-GOLD が凍結時に追記) | 凍結時 | 90 | P0-11-GOLD | pir_focus_claim_judge (`pir_focus_claim.md`) |
| `gold:event_kind_fresh` | 台帳 gold_sets | — | 100 | — | **回帰の確認のみ** (11-03 に tainted。判定集にしない) |
| `gold:axes_s26_1112` | `data/eval/s26_eval/axes45.jsonl` | 凍結時 | 45 | 本書 (§4.1) | severity_axes |
| `gold:pir_judge_s26_1112` | `data/eval/s26_eval/pir_judge30.jsonl` | 凍結時 | 30 記事 | 本書 (§4.1) | pir_llm_judge |
| `gold:dedup_s26_1112` | `data/eval/s26_eval/dedup20.jsonl` | 凍結時 | 20 組 | 本書 (§4.1) | dedup_cluster_judge |
| `gold:ioc_s26_1112`・`gold:judgment_s26_1112` | `data/eval/s26_eval/ioc30.jsonl`・`judgment30.jsonl` | 凍結時 | 各 30 | 本書 (§4.1) | ioc_llm_verify・judgment_classify |

- **判定にしない集合**: `gold:triage_flat_v1`・`gold:thin_r3`・`gold:detect_goldset`・`gold:detect_fresh_1027`・`gold:imp_precheck_s26`・
  README の tainted の一覧 (SIR 別の要点の関門の閾値に使った 300 文、深刻さ v4・v5_final、被害国・関与国の調整標本ほか)。`axes_fields` の旧集合 (`heldout_agreed` 111) も学習側に入りうるため使わない
- 既存の判定集は**各事前登録の母集団・標本・乱数種のまま**使う (本書で再抽出しない)。本書は新しい標本を抜かず、不足する正解を §4.1 の標本で足す

### 4.1 本書が新しく凍結する標本 (5 本)

- 乱数種 **20261112** (`random.Random`)。母集団の行を主キーの昇順に並べて shuffle し、先頭から本採用 + 予備 (本採用の 30%、同じ層の予備から順に補う。尽きたら n を減らして報告)
- **軸 (45)**: `rp9_frozen` の層 A・B・C (サイバー 90 記事) から層ごと 15。正解は Opus が**腕に依らず 1 回**付ける (本文入力・本番の軸の定義、腕の出力は見せない)
- **pir_llm_judge (30)**: `rp9_frozen` 150 から層 5 × 各 6 記事。単位は「本番の `pir_llm_judge` が当該記事で判定した (記事, SIR) の組」の両腕の和集合。正解は Opus が SIR の定義だけを見て付ける
- **dedup の cluster 帯 (20 組)**: 事象時刻 [2026-10-19 00:00 JST, 2026-11-13 00:00 JST) に本番の `dedup_cluster_judge` が判定した組から、cluster 帯 (ベクトル類似度の中間帯) の組を無作為 20。汚染は §5
- **ioc_llm_verify (30)・judgment_classify (30)**: 同じ窓で本番の当該 step が走った入力から各 30 を無作為
- 5 本の入力は **§9 の凍結の時刻**までに作り sha256 を manifest に書く。**汚染を除いた後**に抜く

## 5. 汚染の鍵 (R18.2)

- 学習側 = **実際に学習に使った `data/mlx/dataset_s26/train.jsonl` と `valid.jsonl` (最後の組み直しの版、sha256 を manifest に)** の全行の `meta.article_ids` ∪ guard (`build_dataset_s24.load_guard` + `data/mlx/s26_teacher/guard_s26.json`) ∪ s26 の全教師 (`data/mlx/s26_teacher/` の manifest の記事)
- 判定側 = §4 の各判定集の記事・組・文
- README の閉包 (最新の事象の根 ∪ CVE・被害組織の共有 ∪ 要約埋込 cos ≥ 0.80)。段は **R18.2 の L0→L4 を弱い方から試し、最大成分 < 0.30 の最初の段**。
  既存の判定集は作成時の閉包 (R18.1) を持つが、**s26 の最終の学習集合に対して `data/eval/rp9_frozen/check_teacher_gate.py` を train / valid の両方で走らせ、重なり 0 を確認する** (凍結の前、§9)
- 重なりの行は**判定集から外し**、外した行数・源・段を報告に書く。外した後の n が §6 の「判定不能の条件」を下回れば判定不能。学習側へ寄せ直さない
- **逆向きの保証**: §4.1 の 5 本の標本と §4 の既存集合は、s26 の追加の教師づくりから `article_id` で外す。教師づくりは 11-13 に終わる見込みで、**本書の凍結 (§9) より後に教師を足してはならない** (足した場合は汚染の再検査をやり直し、標本を作り直す)
- 除外が標本の 50% を超える、または L4 でも最大成分 ≥ 0.30 なら、その判定集を使う step は判定不能

## 6. step ごとの指標・検定・合否の線

### 6.0 共通の規則 (結果を見る前に固定)

1. **線は「絶対の安全線」と「s24ci65 に対する非劣性」の両方を満たすことを合格とする** (AND)。現行の s24ci65 の水準そのものを線にしない (現状を真値に置かない)。非劣性の余白 δ は step ごとに書く
2. **区間で判定する**: 「悪い率が線以下」は **95% 区間の上側が線以下**で合格、**区間の下側が線を超えれば不合格**、またぐなら**判定不能**。「良い率が線以上」は区間の**下側**が線以上で合格。
   区間は Wilson (単純な率)・cluster bootstrap 2,000 回 (乱数種 20261112、事象の根を cluster、層つきの重み)・対の差は同じ bootstrap で出す
3. **判定不能は合格ではない**。判定不能の step は、利用者が**出力を中身で読んだ上で**決める (§7)。標本を足して測り直す場合は新しい prereg から
4. **重い誤りは平均に埋もれさせず別に数える**。重い = 行為者・対象・数値・日付の誤り、確度の格上げ、別の記事の事実の混入、high/medium を low に落とす取り違え、本文に無い事実の補い。
   step ごとに「重い誤りの上限」を書き、それは**非劣性と独立に**満たすこと
5. **対の検定**: 2 値の正誤は McNemar の正確検定 (両側 α = 0.05)。Opus の好み (A/B) は引き分けを除く符号検定 (両側 α = 0.05)、Wilcoxon の符号順位を併記。多重比較は補正しない (step ごとが別の判断)
6. **境界は別に数える**。境界 (基準の文からどちらとも言える) は主の指標から外し、境界の件数と、境界を両側に倒した 2 通りの感度を併記する。境界が標本の 40% を超える判定集は主の指標を「判定不能」とする
7. 判定が割れた記事・項目は**全件読む** (調整役が `human_read` に書く)。読んで覆すのは**裁定の誤り (引用の取り違え等) が明白なときだけ**で、覆した件数と理由を報告に書く

### 6-1 triage (`Step.TRIAGE`、平たい triage)

- 判定集: `gold:triage_fresh_s26` ∪ `gold:triage_fresh_s26_supp` (合わせて 220)。**境界を除く**。集合の重みは `triage_gold_s26_supp.md` §4 の層の重み (本体 150 と補い 70 を層 N_h/n_h で合成)。検定は重みなしの和集合で行い、重み付きの点推定を併記
- 入力: 正解付けと同じ作り方の入力 (`strip_html(body)[:1500]`、`triage_gold_s26.md` §5)。保存された importance は使わない
- T1 **重い取り違え (正解 high/medium → 予測 low)**: **0 件** (点の数。境界を除く。S24 の規則 `triage_heavy` と同じ)。1 件でもあれば不合格
  - 判定不能の条件: 境界を除く正解 high + medium が **40 件未満**なら T1 は「判定不能に近い」と注記 (補いで 51 件の見込み。下回れば報告のみ)
- T2 **正解率 (境界を除く 3 値)**: Wilson **下側 ≥ 0.85** (絶対の床。目標 0.95 は記録) **かつ** s24ci65 との McNemar で s26 が有意に悪くない
- T3 **取り込みの取りこぼし**: 正解が medium 以上で予測 low、かつ取り込みヒント (`INGEST_RULE_V2=1` の `ingest_relevance_hint`) も発火しない件数 **0** (点の数)
- 併記: 過大 (正解 low を high/medium)・理由が 200 字を超える率 (合否に使わない)・層別の値
- 合格 = T1 ∧ T2 ∧ T3

### 6-2 article_summary (要約・TTP・importance)

- 判定集: `gold:rp9_frozen` 記事 150 (層 5 × 30、重み = 層の `weight`)。Opus が両腕の要約を**同じ 1 呼び出しで盲検に**読む (A/B の順を乱数種 20261112 で入れ替え、腕の名前は見せない)。
  見せるもの: 本文 (または保存された本文) と 2 つの要約と TTP。見せないもの: 本番の importance・配信先
- S1 **重い誤りを含む要約の割合** (core の誤り): s26 の点推定 ≤ **0.10** かつ上側 95% ≤ **0.15** (絶対の上限。目標 ≤ 0.02 は記録)、**かつ** (s26 − s24ci65) の対の差の上側 95% ≤ **+0.05**
  - 不合格: s26 の下側 95% > 0.10、または差の下側 95% > +0.05
- S2 **重要な事実の欠落を含む割合**: s26 の点推定 ≤ **0.207** (S24 の線) かつ差の上側 95% ≤ **+0.05**
- S3 **薄い本文 (Grok 発・本文 600 字未満) の層**の重い誤り: 層 E (Grok) と本文 600 字未満の記事で、s26 の重い誤りの件数が **s24ci65 の件数以下** (S24c の主因だった「本文に無い事実の補い」の再発の確認。件数のみ、検定しない)
- S4 **TTP (本文の裏付けあり) の適合**: 関門後 (`find_ttp_evidence` が非空) の「明記・文面から明らか・可能性として明記」の割合。s26 の点推定 ≥ **0.71** かつ Wilson 下側 ≥ **0.55**、差 (s26 − s24ci65) の下側 95% ≥ **−0.10**。
  あわせて TTP が 20 件以上の要約の数: s26 ≤ s24ci65
- S5 **盲検の好み**: s26 が s24ci65 に**有意に負けない** (引き分けを除く符号検定で s26 の負けが有意に多ければ不合格)
- S6 **形の崩れ・暴走**: rp9_frozen 150 の出力で、JSON 包み・空・要約 2,000 字超・同じ文の反復・解析失敗の件数 s26 ≤ s24ci65。**0 でなければ全件を読む**。あわせて `runaway_set` (300、`data/eval/runaway_set.jsonl`) の広い定義 (`s24_verdict.wide_flag`) の件数を記録する (D1 に含まれるか **要確認**。含まれないなら記録のみで合否に使わない)
- S7 **importance の high**: `s26_importance_relabel.md` §6-C の C1・C2 (まとめ記事・境界を除く、C1 = 「s24ci65 だけ high」−「s26 だけ high」≤ 1、C2 = 適合 s26 ≥ s24ci65)。**そこで固定した線をそのまま使う**
- 合格 = S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5 ∧ S6 ∧ S7

### 6-3 severity_axes

- 判定集: `gold:axes_s26_1112` (45 記事 × 12 欄)。入力は本番の `AXES_FROM_BODY=1` の経路 (本文入力、公開日つき)
- X1 **各欄の正解率**: 各欄の点推定 ≥ **0.80** かつ**平均の下側 95% (記事単位 bootstrap) ≥ 0.80** (S24 の線 平均 85% は目標として記録。n = 45 では欄ごとの Wilson は広く、欄ごとは点推定で見て、80% 未満の欄は全件読む)
- X2 **s24ci65 に退行しない**: 欄をまとめた (記事 × 欄) の対の McNemar で s26 が有意に悪くない
- X3 **重い取り違え (S3 ↔ S1 の導出)**: 本番の `derive_sev` で導出した深刻さが、正解の軸から導いた値と **S3 ↔ S1 で食い違う件数 0** (点の数)
- 合格 = X1 ∧ X2 ∧ X3

### 6-4 pir_llm_judge

- 判定集: `gold:pir_judge_s26_1112` (30 記事の (記事, SIR) の組)。境界を除く
- J1 **正解率**: 点推定 ≥ **0.90** かつ s24ci65 との McNemar で有意に悪くない
- J2 **重い誤り (該当する SIR を非該当にする見逃し)**: s26 の件数 ≤ s24ci65 の件数 **かつ** ≤ **2 件**
- 注: 目標 0.95 (docs/accuracy_targets.md §4.3) は記録。n が小さく、区間は広い (報告に区間を書く)
- 合格 = J1 ∧ J2

### 6-5 pir_daily_focus (SIR 別の要点)

- 判定集: `frozen_focus_units.jsonl` の 19 単位。Opus が 2 腕を盲検に読む。**A/B の順を入れ替えて 2 回** (38 回、S24 の `focus_pair` と同じ)
- F1 **重い誤り (別の記事の事実・数値・事例の混入、主体の取り違え) を含む要点の件数**: s26 ≤ s24ci65 の件数
- F2 **盲検**: 引き分けを除いた勝ち ≥ 負け。符号検定で s26 の負けが有意に多ければ不合格。**崩れ (JSON 包み・空・暴走) は 0 件**
- n = 19 は検定に足りない。**判定は件数の非劣と崩れ 0 で行い、有意性は主張しない**。`pir_focus_claim_judge` の関門 (P0-11) は `pir_focus_claim.md` の別判定
- 合格 = F1 ∧ F2

### 6-6 thin_body_judge

- 判定集: `gold:thin_fresh_1103`。判定は `thin_body_s.md` §6 の A (s26 + PROBE-ROWS-S26 の R3 較正の閾値) と B (R3 のみで決めた見直しの閾値) で行い、**その合否と §6.3 は変えない**
- 本書の合否: **A の誤発火 (`content` を落とす重み付きの率) の点推定 ≤ 0.02** かつ **A の回収 (重み付き) ≥ s24ci65 の回収 − 0.05** (McNemar で有意に悪くない)。`thin` (境界を除く) が **20 件未満なら回収は判定不能**
- 合格 = 上の 2 つ。B を採る (`SW-THIN`) かは `thin_body_s.md` の結果で別に決める

### 6-7 dedup_cluster_judge

- 判定集: `gold:dedup_s26_1112` (20 組)。Opus が両腕の判定 (同じ事象 / 別) と本文を見て、正しい判定を付ける (腕に依らない)
- D1 **cluster 帯の救済の誤り (同一ベンダの別製品・別の件を同じとする)**: s26 の件数 ≤ s24ci65 の件数 **かつ** ≤ **1 件**
- 注: n = 20 は小さく、検定を主張しない。目標 (別の事象を重複として扱う誤り ≤ 2%) は記録
- 合格 = D1

### 6-8 event_kind (回帰の確認)

- 判定集: `gold:event_kind_fresh` の 100 件は 11-03 に tainted のため**判定集にはせず、同じ入力の s24ci65 対 s26 の回帰の確認だけ** (新しい Opus を使わない)
- K1 重み付き正解率が s24ci65 の値 (0.977) を**下回らない**、かつ roundup の回収が s24ci65 の 34/35 を下回らない
- 回帰の確認は「合格の目安」であって判定集の独立性を主張しない (報告に明記)。1 件でも下回れば全件読み、種別を特徴に持つ ML の学び直し (S26-J-ML) の結果と併せて利用者が決める
- 合格 = K1

### 6-9 ioc_llm_verify・judgment_classify

- 判定集: `gold:ioc_s26_1112`・`gold:judgment_s26_1112` (各 30 入力)。**1 入力 = 1 呼び出し**で、Opus が両腕の出力を盲検に読み、各腕の正誤を付ける (30 + 30 = 60 回)
- I1 s26 の誤り (IOC の誤検証・判断の型の誤り) の件数 ≤ s24ci65 の件数 **かつ** 重い誤り (実在する IOC を誤って捨てる・誤った IOC を採る) **0 件**。n = 30 は小さく検定を主張しない
- 合格 = I1 (各 step 別)

## 7. 束の合否・不合格の扱い (step ごと)

- 各 step が §6 (と §8 の他の事前登録) で**合格**なら s26 へ移す。**不合格・判定不能**の step の扱いは次のとおり (結果を見る前に固定):
  1. **detect の 2 step (`synthesis_detect`・`detect_claim_write`)**: §8 の判定が不合格・判定不能・未実施なら、**この 2 step だけ s24ci65 に残す** (`step:synthesis_detect`・`step:detect_claim_write` の上書きを `kuebiko-sft:s24ci65` で保存)。利用者承認済みの規則 (台帳 `detect_policy_20261110`)
  2. **他の step (`triage`・`article_summary`・`severity_axes`・`pir_llm_judge`・`pir_daily_focus`・`thin_body_judge`・`dedup_cluster_judge`・`event_kind`・`ioc_llm_verify`・`judgment_classify`・`synthesis_analysis`・`ledger_ach_aux`・`pir_focus_claim_judge`)**:
     - **不合格**の step が 1 つでもあれば、**SW-S26 は出さず s24ci65 のまま**。不合格の step が 1 つだけで、利用者が内容を読んで「その step だけ旧モデルに残して出す」と決めたときに限り、その step の上書きを s24ci65 にして出す (理由を台帳に書く)
     - **判定不能**の step は、利用者が出力を読んで**合格と同等かを判断**する。判断は §6.0-7 の `human_read` と合わせて記録する。判断が得られないときは**その step を s24ci65 に残す**
  3. s24ci65 に残る step が 1 つでもあると**常駐が 3 本 (s24ci65 + s26 + n20) になり**、`MODEL_RESIDENT_ENFORCE` の保存が拒否される。その場合は END-STATE の終着が崩れるので、例外の期限 (`model_registry` の 2 定数、現行は s23i と assign/org の例外が 2026-12-30・kuebiko-sft:26b が 2027-02-15) の扱いを SW-RETIRE-2SLOT の側で決め直す (**要確認**)
- 本書の合否に、`s26_capability_check.md` の結果 (参考)・`s26_importance_relabel.md` §6-C (S7、拘束)・`thin_body_s.md` の結果 (§6-6) を載せる
- **ML 5 本 (S26-J-ML) の判定は別**。S26-J-ML が不合格なら、その ML は切替前の版 (BACKUP-S26) のまま (台帳の定めに従う)

## 8. 他の事前登録に委ねる判定 (本書の束への取り込み)

- `s26_eval_syn.md` §1〜§8 (ACH・台帳の補助・型の汎化) と **§9 (detect)**。**§9 の窓・日程は §9.8 で 2026-11-12 に改訂した** (本書のコミットと同じコミット)
- **D4b (detect の分けた形の 2 腕) の扱い**:
  - 実行: 枠 W4 (11-17 10:00〜13:30 JST)。窓は事象時刻 `[2026-11-14T00:00Z, 2026-11-16T12:00Z)` の 6 時間の区間 10 本
  - Opus の裁定: 11-17 14:00〜19:00 JST、最大 150 回。**Claude Max の契約の終了時刻は不明**。次の規則で固定:
    1. **11-17 09:00 JST に Opus の疎通を 1 回確かめる**。疎通しなければ D4b の裁定は行わず**判定不能**
    2. 裁定は乱数で固定した順 (乱数種 20261208) に進め、**11-17 18:00 JST までに裁定できた単位が抽出の 80% に満たなければ判定不能** (`s26_eval_syn.md` §9.5)
    3. 判定不能は合格ではない → **detect の 2 step は s24ci65 に残す** (§7-1)。SW-S26 の出荷 (11-17 22:16 JST) は D4b の結果が出てから sets を決める
  - 利用者の「Opus の審判は 11-16 中に終える」は **D4b には適用できない** (窓が 11-16 12:00Z まで閉じない)。これは意図的な例外で、**要確認**
- **11-16 中に終わる Opus の判定**: §6 の全 step と `s26_eval_syn.md` の ACH・汎化 (§2〜§4)。日程は §10

## 9. 固める時刻と中止の条件

- **本書のコミット**: 2026-11-12 中 (D1 の入力を作る前)
- **判定集の凍結**: **2026-11-14 08:00 JST** (GPU 窓 W1 の開始 11:00 の前、s26 の取り込みの完了後・モデルの出力を作る前)。この時刻までに次を終えて manifest に残す:
  (1) s26 の最終の学習集合に対する `check_teacher_gate.py` の重なり 0 の確認・外した行 (2) §4.1 の 5 本の標本と sha256 (3) R18.2 の `closure_plan.json` (4) 両腕のモデルの digest・本番の旗の値・入力の sha256
- **凍結の後に変えるもの**: なし。凍結後に標本・線・母集団を変えない (README「線を変えてよいとき」の手続きによる変更のみ)
- **中止の条件**: (a) 枠の最初の固定プロンプトの tok/s が **45 tok/s 未満** (R22。実測 74 tok/s の見込み) (b) 課題の印が付いていない (§3) (c) §5 の判定不能の条件 (d) 入力の sha256 が両腕で食い違う (e) s26 の取り込みに失敗・digest が学習の成果と一致しない
- 本番は PSTOP-GPU-D1 で止める。06:30・19:30 のブリーフの前後 60 分を避ける

## 10. 日程と Opus 回数の上限

| 日時 (JST) | 内容 |
|---|---|
| 11-12 | 本書のコミット |
| 11-14 08:00 | 凍結 (§9) |
| 11-14 11:00〜17:30 | GPU 窓 W1 = D1 (本書の全 step の両腕の出力 + thin / pir_focus の較正 + P0-11-GOLD の採点) + D4a (ACH 30 情勢の 2 腕、`s26_eval_syn.md` §2〜§3) + E2 (`n20c_translate.md`) |
| 11-14 18:00〜23:00 | Opus の裁定 (本書 §6) |
| 11-14 夜〜11-15 | `s26_eval_syn.md` の ACH・汎化の裁定 |
| 11-15 11:00〜16:30 | W2 = D2・D3 (**EVAL-S26 の合格が前提**。BACKUP-S26 は 11-15 09:00) |
| 11-16 中 | 本書の全 step・ACH・汎化の Opus の判定を終える。`s26_capability_check.md` の裁定もここ |
| 11-17 10:00〜 | W4 = D4b、Opus は 11-17 (§8) |
| 11-17 22:16 | SW-S26 (§7 の合成の結果で sets を決める) |

**Opus 回数の上限 (本書の判定分、合計 360)**:

| 項目 | 回数 |
|---|---|
| 要約・TTP・盲検 (rp9_frozen 150、1 記事 1 回、両腕を同じ呼び出しで) | 150 |
| pir_daily_focus (19 単位 × 順入替 2 回) | 38 |
| 軸の正解 (45) | 45 |
| pir_llm_judge の正解 (30) | 30 |
| dedup の cluster 帯 (20) | 20 |
| ioc_llm_verify・judgment_classify (各 30) | 60 |
| 予備 (失敗・拒否の再試行 1 回ずつ。標本を増やす・裁定をやり直すためには使わない) | 17 |
| **合計** | **360** |

- 範囲外の Opus (各事前登録が持つ): `s26_eval_syn.md` 216 (ACH 30 + 汎化 36 = 66、detect 150。台帳は 210 で 6 の差、**要確認**)・P0-11-GOLD 90・`s26_capability_check.md` 最大 40 (台帳の枠に入っていない、**要確認**)
- **上限を超える裁定は行わない**。超えそうなときは、判定を未実施として報告する (標本を縮めて合否を出さない)。Opus の契約が切れた場合は未実施のまま報告し、未実施の step は §7 の「判定不能」と同じ扱い
- 審判: `claude-opus-5-5`、effort medium (`docs/accuracy_targets.md` §3 の固定)、`data/eval/adjudication.lock` を取り `adjudication_ledger.jsonl` に記録。腕の名前・本番の判定 (importance・配信先・ラベル)・他の記事を見せない。順は乱数で並べ替える

## 11. 既知の偏り

1. **対照の現行 s24ci65 は要約の基準が違う** (v8r4 / v8r7)。基準の違いを分けるため 30 件を併記するが、主の比較は「出荷の形 vs 今の本番」でモデルの効果だけではない
2. 判定集 `triage_fresh_s26` は「本番の triage を通った記事」の分布 (triage が low にして落とした記事は含まない、`triage_gold_s26.md` §2.1)。**今の本番の取りこぼしは測れない**
3. s26 の学習集合 (教師) と判定集は R18 で分けるが、教師の組み直しが 11-13 まで続くため、凍結 (11-14 08:00) の時点の最終集合で確認する。**11-14 08:00 の後に教師を足した場合は無効**
4. 一部の判定集 (axes 45・pir_judge 30・dedup 20・ioc 30・judgment 30・focus 19) は小さく、区間が広い。判定不能が出うる (§7 に取り扱いを固定)
5. Opus の 1 回の裁定は揺れる (docs/accuracy_targets.md §3)。単独の小さな差は「判定不能」と読み、割れた項目は全件読む
6. 本書の絶対の線 (S1 の 0.10・X1 の 0.80・J1 の 0.90 など) は S24 の線・accuracy_targets の目標・S24c の結果を参考にした**案**で、利用者の承認を得ていない数値を含む (**要確認**)

## 12. 変更履歴

- 2026-11-12: 作成

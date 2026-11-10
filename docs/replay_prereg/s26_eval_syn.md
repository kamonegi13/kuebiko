# EVAL-S26-SYN: s26 の ACH・台帳の補助・学習に無い型への汎化 (と detect の分けた形) の事前登録

- 作成: 2026-11-10 (台帳の項目 EVAL-S26-SYN、判定の日 12-09、腕の実行は枠 GPU-D4 12-08)。**この文書のコミットが、
  両腕 (s26 / s24ci65) の実行・Opus の裁定のどれよりも前**。作成時点で s26 は学習前 (教師の固定 11-27) で、本書の標本に
  対する両腕の出力・裁定は 1 件も存在しない
- 対象の判断: **SW-S26** のうち `step:synthesis_analysis`・`step:ledger_ach_aux` (と detect の 2 step、§9) を s26 へ移すか。
  あわせて SIR-QTYPE-S26 (利用者決定 11-10、2-B) の「入れない型の汎化」を測る
- 判定集の id: `gold:ach_fresh_s26` (§3・§4 の Opus 盲検の裁定、n = 30 + 36)・`gold:detect_fresh_s26` (§9、未定)
- **凍結の範囲**: §1〜§8 (ACH・台帳の補助・汎化) は本コミットで凍結。**§9 (detect) は未定** — DETECT-REJUDGE-2
  (`docs/replay_prereg/detect_rejudge_v2.md`、窓 11-04〜11-10) の結果の後に追記する。§9 の追記は §1〜§8 を変えない

## 0. 作成時に見たもの (正直に書く)

1. 台帳 plan.yaml の EVAL-S26-SYN・GPU-D4・SIR-QTYPE-S26・`detect_policy_20261110` の欄
2. `docs/sir_pir_s26_decisions_2026_11_10.md` §2.4 (汎化の腕の素案: X・P・S × 3 問 × 改訂 3、2 腕、線 −0.10)
3. `docs/standing_type_capability.md` §7.4 (型 D の教師から本書の記事を article_id で外す順序)
4. DB の読み取り (出力・正誤を含まない構造の数): 10-29〜11-09 の台帳の改訂の数 (track ごと)、常設の問い 10 問の一覧、
   汎化の候補の問いごと・区間ごとの収穫の件数 (§4.3 の表)。**この件数を見て X の 3 問目を `x-cn-tw-info` から
   `x-cn-us-cyber` に替えた** (cn-tw は第 3 区間が 0 件、予備 kp-kr は第 1 区間が 0 件で 3 改訂が組めない)。
   出力の中身・どちらの腕の出来も見ていない
5. s26 の学習集合 `data/mlx/dataset_s26/train.jsonl` の ach / ach_aux 行の meta (key と記事 id のみ)。
   s26 の常設の問いの教師の最も新しい改訂は 2026-10-28 09:43 UTC (`ach_standing_s25_fin_inputs.jsonl`)

## 1. 仮説

H1 (ACH): 同じ入力で、s26 の増分の ACH (`synthesis_analysis`) の改訂は s24ci65 と比べて妥当さが劣らない (非劣性)。
H2 (台帳の補助): s26 の `ledger_ach_aux` の出力の根拠の実在率が 95% 以上で、s24ci65 と同等以上。
H3 (汎化): 教師 0 行の型 (X エスカレーション・P 波及・S 支援・連携) で s26 の改訂の妥当の率が、学習に在る型
(A 存在・進行・E 趨勢・H 閾値) の率から 0.10 を超えて下がらない。

## 2. ACH 30 情勢 (H1・H2) の母集団と標本

### 2.1 母集団

- 台帳 (`situations` × `situation_revisions`) の改訂のうち、**改訂の時刻 `created_at` が `[2026-10-28T15:00Z, 2026-11-09T15:00Z)`**
  (= 10-29 00:00 JST 〜 11-10 00:00 JST) で、直前の改訂 (prior) があるもの (rev の一つ前)
- 層 = 情勢の型: `actor` (track=actor の事象) / `campaign` (track=campaign の事象) / `standing` (kind=standing の常設の問い)。
  track が空の事象 (`kind=event` で track NULL) は母集団に入れない
- 新着 = `situation_evidence` (`weak_at IS NULL`) のうち `prior.created_at < assessed_at(欠けは added_at) <= rev.created_at`、
  `added_at` の降順で先頭 8 件 (`stateful._MAX_NEW_SOURCES_PER_UPDATE`)。前回の抜粋 = `assessed_at <= prior.created_at` の
  抜粋を支持/反するを先・新しい順で 5 件 (`incremental._PRIOR_EXCERPTS_MAX`) — 再構成は s24b の
  `build_ach_standing.py prepare` と同じ式
- 除外 (件数は凍結の manifest `data/eval/s26_eval_syn/manifest.json` の `ach_selection_stats`):
  (1) 新着 0 件 (actor 6・campaign 43・standing 3) (2) 改訂の key が s26 train の ach / ach_aux の `meta.key` にある、
  または新着の記事が s26 train の ach / ach_aux の `meta.article_ids` と交わる (campaign 1・standing 1)

### 2.2 標本 (凍結済み)

- 乱数種 **20261110** (`random.Random`)。層ごとに情勢 id を昇順に並べて無作為に並べ替え、先頭から**本採用**、続く 10 を**予備**。
  情勢ごとに窓内の候補の改訂から 1 つを同じ乱数で選ぶ
- 枠: standing = 候補の全情勢 (8、最大 10)、actor 10、campaign = 30 − 両者 = **12** (不足は母集団の最も大きい campaign が受ける)
- 予備の使い方: 本採用の行が §2.3 の汚染の除外・本文の欠け (凍結の後に読めない) で落ちたら、**同じ層の予備を rank の順に**
  補う。予備も尽きたら補わず n を減らして報告する
- 凍結: `data/eval/s26_eval_syn/ach30.json` sha256 `b64a925d76f286a07ea78fc19339380ae4b248017a889e706073cbeb62996931`
  (本採用 30・予備 30 の 60 行、各行に新着の記事 id と前回の抜粋の記事 id)。作るコードは `scripts/s26_eval_syn/freeze_sets.py`
  (同じ DB から 2 回走らせて sha が一致することを確かめた)

### 2.3 汚染の鍵 (R18.2)

- 学習側 = s26 train の全行の `meta.article_ids` と guard (`build_dataset_s24.load_guard` + `data/mlx/s26_teacher/guard_s26.json`)、
  判定側 = §2.2 の本採用 + 予備の新着・前回の抜粋の記事。README の R18 の閉包 (事象の根・CVE・被害組織・要約埋込 cos)、
  段は R18.2 の L0→L4 を弱い方から試し最大成分 < 0.30 の最初の段。閉包の計算は枠 GPU-D4 の準備で、腕の実行の前
- 判定側の行の記事 (新着) が学習側と同じ成分に入れば、その行を外して §2.2 の予備で補う。外した数・段を報告に書く
- 逆向きの保証: 本書の記事は**型 D の教師 (SIR-QTYPE-S26) から article_id で外す** (`exclusion_article_ids.json`、§5)

### 2.4 両腕と入力

- 入力は本番の組み立て (`incremental_ground_and_score` に捕獲クライアント、`hypotheses_for_standing`、集約は改訂時刻の時点、
  `_prior_view(reset_internal_claim=True)`) で 1 回だけ作り、両腕に同じ文字列を当てる (sha256 を manifest に)。
  課題の印は本番の `task_prefix` のとおり
- 腕: **s26** (`kuebiko-sft:s26`) / **s24ci65** (`kuebiko-sft:s24ci65`)。生成の設定は本番の `Step.SYNTHESIS_ANALYSIS` の値
  (think・温度・timeout)。各行 1 回 (再試行は本番と同じ構造化の再試行のみ)
- 台帳の補助 (`ledger_ach_aux`): 同じ 30 行で、**各腕は自分の増分の出力を反証役 (`adversarial_review`) に渡す** (本番の
  経路と同じ)。見立てが変わった行は本番どおり書き直し (claim rewrite) も同じ腕で走る

## 3. ACH の判定 (H1・H2)

### 3.1 裁定 (Opus 盲検、1 行 1 回 = 30 回)

- 裁定者 `claude-opus-5-5`、effort medium、`data/eval/adjudication.lock` を取り `adjudication_ledger.jsonl` に記録
- 1 回の裁定に入力 (問い・新着の本文・前回) と 2 腕の出力を **A/B の順を乱数種 20261209 で入れ替えて**見せる。
  腕の名前は見せない
- 各腕について 3 項目を 0/1 で付ける (どちらとも読める点は 1 = 妥当側):
  (i) **仮説の対称性** — 各仮説の consistent / inconsistent が引用した証拠と矛盾しない
  (ii) **引用の実在** — evidence の excerpt が index で指す本文に逐語で在る (機械検査の結果も並記して見せる)
  (iii) **見立ての反転の根拠** — leading が前回から変わったなら新着に変える根拠がある / 変わらないなら変えるべき強い根拠を無視していない
- **妥当** = (i)〜(iii) がすべて 1。補助として選好 (A / B / 同等) も 1 つ取る (判定には使わない)

### 3.2 台帳の補助の実在率 (機械、Opus なし)

- 反証役・書き直しの出力の指標・予測の行 (indicators / fired_indicators / 反証の根拠の引用) の根拠が入力に在る率
  (引用の逐語一致、`ach_fix_s24.mechanical_problems` の引用検査と同じ規則)。行 = 指標 1 件

### 3.3 対の検定と合否の線

- 単位 = 行 (情勢)。差 = s26 の妥当 − s24ci65 の妥当 (−1/0/+1)
- **H1 合格**: 妥当の率の差の、層 (actor / campaign / standing) で層化した cluster bootstrap 2,000 回 (乱数種 20261209) の
  下側 95% (片側) が **≥ −0.10**。符号検定 (同点を除く) を併記 (判定には使わない)
- **H2 合格**: s26 の実在率 ≥ 0.95 **かつ** s26 − s24ci65 の差の点推定 ≥ 0 (実在率は行 = 指標で数え、区間は情勢の cluster bootstrap で併記)
- 多重比較: H1・H2・H3 はそれぞれ別の step / 問いの判定で、補正しない (どれか 1 つの不合格がその step の不合格)

## 4. 汎化の腕 (H3)

### 4.1 問い (凍結済み、`gen_questions.json` sha256 `0d3c4653ca0d8abffa45edcff9ae15221cd27ed95e64f423bd3d900e6102435b`)

型ごとに本採用 3 問 + 予備 1 問。スロットと宣言条件はデータ (問いの文は `render_question` で作る)。

| 型 | key | スロット | 宣言条件 (要旨) |
|---|---|---|---|
| X | `x-ir-us-cyber` | ir / US / 破壊的サイバー作戦 | 主体の国家系アクター ir ∧ 関与国 ∋ US or IL |
| X | `x-ru-ua-cyber` | ru / UA / 破壊的サイバー作戦 | 国家系 ru ∧ 関与国 ∋ UA |
| X | `x-cn-us-cyber` | cn / US / 破壊的サイバー作戦 | 国家系 cn ∧ 関与国 ∋ US |
| X 予備 | `x-cn-tw-info` | cn / TW / 情報・世論工作 | 国家系 cn ∧ 関与国 ∋ TW |
| P | `p-us-export-jp` | US / 輸出管理 / JP / 重要インフラ | 関与国 ∋ US ∧ ∋ JP ∧ category ∈ {geopolitical, policy} |
| P | `p-cn-supply-jp` | CN / 供給網侵害 / JP / 重要インフラ | 国家系 cn ∧ (被害国 JP ∨ 関与国 ∋ JP) |
| P | `p-ru-sanction-jp` | RU / 制裁 / JP / エネルギー | 関与国 ∋ RU ∧ ∋ JP ∧ category ∈ {geopolitical, policy} |
| P 予備 | `p-cn-infra-jp` | CN / インフラ支配の拡大 / JP / 重要インフラ | 関与国 ∋ CN ∧ ∋ JP ∧ category ∈ {geopolitical, policy} |
| S | `s-kp-ru-military` | KP / RU / 軍事支援 | 関与国 ∋ KP ∧ ∋ RU |
| S | `s-cn-ru-tech` | CN / RU / 技術移転 | 関与国 ∋ CN ∧ ∋ RU |
| S | `s-ir-ru-military` | IR / RU / 軍事支援 | 関与国 ∋ IR ∧ ∋ RU |
| S 予備 | `s-cn-kp-diplomatic` | CN / KP / 外交的庇護 | 関与国 ∋ CN ∧ ∋ KP |
| 対照 A | `ctl-presence` | 本番 `s-standing-prepos-cn` | 本番の seed の規則 R1〜R3 |
| 対照 E | `ctl-trend` | 本番 `s-standing-q-f2d6409132cf` | 本番の config_store の宣言条件 |
| 対照 H | `ctl-threshold` | 本番 `s-standing-q-a02eafcafa67` | 本番の config_store の宣言条件 |

- 予備は、本採用の問いの 3 区間のどれかが §4.3 の後 (汚染の除外・本文の欠け) に新着 0 件になったときだけ使う
- 対照は学習に在る型の問いそのもの (s26 は同じ問いの過去の改訂を学習している)。**対照の方が有利な向きの偏り** (汎化の線を
  厳しくする側) であることを承知で使う。対照の記事も §4.3 の R18 で s26 train から外す

### 4.2 改訂の区切りと連鎖

- 窓: 事象時刻 **`[2026-09-10T15:00Z, 2026-11-09T15:00Z)`** (= 09-11 〜 11-10 JST の 60 日) を 20 日ずつ 3 区間
- 収穫: 本番の宣言条件の照合 (`scope_for_question` → `_eval_condition`、対照 A は seed の `_match_rules`) を事象時刻の窓で全件
  (`scripts/s26_eval_syn/harvest.py`)。収穫の全件 = `gen_evidence.json` sha256 `97603ce7eee0e6d5b6cf23abd0f34bce84c72d8ac933947fba821cc4b6992447`
- 改訂 1 = 初回評価 (`ledger_ach_aux` の client で `ground_and_score`、本番の standing の初回と同じ) に区間 1 の新着、
  改訂 2・3 = 増分 (`synthesis_analysis` で `incremental_ground_and_score`) に区間 2・3 の新着。新着 = 区間の収穫を事象時刻の
  降順に並べ、本文の読める先頭 8 件
- 連鎖: **前回 = その腕自身の直前の改訂の出力** (本番の後処理 = 確度の上限・claim の関門を通した値)。腕どうしで前回を共有しない
- 集約 (E・H の対照のみ): 本番の `build_measurement` を各区間の終わりの時刻で
- 1 問 × 3 改訂 × 2 腕。本採用 9 問 + 対照 3 問 = 12 問 × 3 = **36 改訂の対** (GPU 約 72 呼び出し)

### 4.3 汚染の鍵

§2.3 と同じ (学習側 = s26 train ∪ guard、R18.2 の段)。判定側 = 各改訂の新着。外した記事は区間の次の記事で補う
(区間の本文の読める先頭 8 件の定義のまま)。区間が 0 件になれば §4.1 の予備。

### 4.4 裁定と合否の線

- 裁定は §3.1 と同じ 3 項目・同じ盲検 (A/B の入れ替えの乱数種 20261209)。1 改訂の対に 1 回 = **36 回**
- 率 = 「妥当」の改訂の割合。学習に無い型 = X・P・S の 27 改訂、学習に在る型 = 対照 9 改訂
- **H3 合格**: s26 の (学習に無い型の率 − 学習に在る型の率) の点推定が **≥ −0.10**。区間は問いを cluster にした bootstrap
  2,000 回 (乱数種 20261209) で併記する (n が小さく区間は広い — 判定は点推定、区間の下限が −0.30 を下回れば
  「判定不能に近い」と注記する)
- 併記 (判定に使わない): s24ci65 の同じ差、型ごとの率、s26 − s24ci65 の学習に無い型での差
- 不合格のとき: 型の追加は再学習の判断とセットにする (sir_pir_s26_decisions §2.4)

## 5. 型 D の教師 (SIR-QTYPE-S26) から外す記事

`data/eval/s26_eval_syn/exclusion_article_ids.json` sha256 `ad19257f161855e796049ab21cffa0a1d456aa538e47a18f939c21b9ce3765be`
(1,379 記事) = §2.2 の 60 行 (本採用 + 予備) の新着・前回の抜粋 ∪ §4.2 の 15 問 (予備・対照を含む) の収穫の全件。
型 D の連鎖の教師はこの集合と交わる記事を証拠に使わない。§9 の detect の記事は未定のため、**後から足せる**
(型 D の教師の manifest に除外集合の sha を残し、§9 の追記で集合が増えたら、増えた記事を使った教師の行を外す)。

## 6. 判定集の同一性

| 判定集 | path | sha256 | 行 | 作成 |
|---|---|---|---|---|
| ACH 30 の標本 | `data/eval/s26_eval_syn/ach30.json` | b64a925d…6931 | 60 (本採用 30) | 本書 |
| 汎化の問い | `data/eval/s26_eval_syn/gen_questions.json` | 0d3c4653…435b | 15 | 本書 |
| 汎化の収穫 | `data/eval/s26_eval_syn/gen_evidence.json` | 97603ce7…2447 | 15 問 | 本書 |
| `gold:ach_fresh_s26` | `data/eval/s26_eval_syn/verdicts.jsonl` (裁定の後に作る) | 裁定の後に記録 | 30 + 36 | EVAL-S26-SYN |

学習・調整に使った集合 (`gold:detect_goldset` ほか README の tainted の一覧) は判定集にしない。

## 7. 中止の条件

- §2.3 / §4.3 の R18.2 で L4 でも最大成分 ≥ 0.30、または除外が標本の 50% を超える
- GPU-D4 の準備の tok/s の測定で 12 tok/s 未満 (plan の GPU-D4 の注記)
- s26 の入力の組み立てが本番と一致しない (入力の sha が両腕で食い違う)

## 8. 既知の偏り

1. 対照 (学習に在る型) は s26 が同じ問いを学習している → H3 は厳しめに出る
2. 汎化の第 3 区間 (10-21〜11-09) は X の供給が薄い (3〜4 件)。区間ごとの新着の数は腕で同じなので対の比較は崩れない
3. ACH 30 の standing は 8 情勢 (10 問のうち 2 問は窓内に条件を満たす改訂が無い)

## 9. detect の分けた形 (`synthesis_detect`・`detect_claim_write`) — **未定**

DETECT-REJUDGE-2 の後に追記する (利用者決定 11-10: detect は分けた形 + s26 で判定、plan の `detect_policy_20261110`)。
追記するまで §1〜§8 は凍結のまま。追記で足す記事 (`gold:detect_fresh_s26` の窓の入力) は §5 の除外集合へ足す。

## 10. 変更履歴

- 2026-11-10: 作成 (§1〜§8 凍結、§9 未定)

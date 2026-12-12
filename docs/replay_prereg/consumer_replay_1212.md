# 事前登録 — 消費者の再現 C1・C5 (R-a: 正解の記録で下流の効きの上限を測る)

状態: **凍結 (2026-12-12、採点の前)**。

## 1. 目的
被害組織ごとの記録 (主題の行 = role が subject の行) が、後段の消費者の判断を良くするかを、**正解の記録 (Opus 3 回判定の集約) を使い、s27 の学習を待たずに**測る
(structure_redesign_1212 §4.3 の R-a: 上限の見積り)。モデルの記録 (R-b) との差は別の測定。対象は C1 (jp_urgent) と C5 (被害件数の帯)。

## 2. 標本 — 既に判定に使った標本で、採点専用
- C1: D1 の 180 件 (`data/eval/alert_d1_gold/`、sample・labels_d1・replay)。
- C5: Q1 の試験 98 件 (`data/eval/q1_count/test_*`、正解 = labels_d1 の `subject_victim_count`)。D1 と同じ記事の部分集合。
- 記録 (正解の入力) = `data/eval/per_org_gold_1212/results_REP_v4/pass{1,2,3}.jsonl` を `aggregate.resolve` で集約 (主題の集合が 2 回以上一致で採用・行の値は多数決)。
- **これらの標本は D1・Q1 の判定を見た後のもの**。記録の仕組み・指示 (第 4 版)・規則の定義をこれらで調整しない。使うのは採点だけ。
- unclear / unresolved の記事と記録の無い記事は**記録なし = 今の値**に戻す (設計 §5 冒頭)。件数を報告する (selfcheck: 180 件中 ok 177・unresolved 2・unclear 1)。

## 3. 規則の定義 (一意)
### C1 (`c1_jp_urgent.py`)
今の規則 = replay の D1 腕 (R の alert ∨ `jp_urgent_basis`)。新しい規則 REC = R の alert ∨ 同じ `jp_urgent_basis` (本番の関数を呼ぶ) の引数を次のように替えたもの。
法執行の除外・記事の型の除外・R の alert 側・vuln・title/summary/article_type/body は今のまま。
| 引数 | 新しい規則での値 |
|---|---|
| 選ぶ主題の行 | country=JP の主題の行の先頭。無ければ先頭の主題の行。主題の行が無い記事は緊急にしない |
| jp | 主題の行に country=JP があれば `affected` / 主題の国が JP 以外と分かる、または主題の行が無ければ `none` / 主題の国が全て空なら今の jp。**supplier・customer の行の国は見ない** |
| axes.impact / confirmation / victim_size | 選んだ行の impact / confirmation / size |
| 件数 | 選んだ行の count_expr を本番の数の解析 (`importance_v2._sentence_counts`、単位が無い句は `_ja_number` と英語の位取り) で数にした値。**count_scope が own 以外は 0**。`jp_urgent_alert.stated_victim_count` を差し替えて渡す |
### C5 (`c5_count.py`)
記録の件数 = 主題の行のうち count_scope=own の count_expr を同じ解析で数にした最大値 (own が無ければ 0)。帯・重み・ambiguous の扱いは Q1 の `analyze.line_metrics` をそのまま使う。比べる相手 R = `stated_victim_count` (VICTIM_COUNT_SCOPED=0)。

## 4. 指標
- C1: D1 の `analyze.py` の `arm_metrics` (主の見方 = boundary を除く、層の重み付き): R_alert・P_strict (・P_lenient・alert の件数/日)。加えて、誤報の数 (新しい規則が alert で正解が alert でない)・**失う alert** (今の規則が alert で新しい規則が alert でない記事の件数、うち正解が alert・push_urgent の件数)・増える alert。
- C5: 帯の一致・≥10 万の適合・回収 (Q1 と同じ定義)。参考に ≥1 万。
- 誤報の型の別報告: 「主題の行に JP が無く supplier / customer の行にだけ JP がある」記事 (委託先・顧客の取り違えの型) について、今の規則と新しい規則の alert の件数・誤報の件数を**件数で**別に報告する。

## 5. 線 (設計 §8.2 から転記。結果を見て動かさない)
- C1: R_alert ≥ D1 の 0.576 − 0.03 (= 0.546)、かつ P_strict ≥ 0.949。
- C5: 帯の一致 ≥ R、かつ ≥10 万の適合・回収がどちらも R − 0.02 以上 (R: 帯 0.829・適合 0.833・回収 0.689)。

## 6. 事前の読み方 (設計 §4.3 の R-a の規則)
- 線に届いた消費者だけ、P2 (記録の本番化) の切替の対象に残す。届かない消費者は対象から外す (作っても利得が無い)。
- 線に届いても、失う alert のうち正解が push_urgent のものがあれば、その件数を併記して利用者が判断する (自動では採否を決めない)。
- 誤報の型が実際に減ったか (件数) は、線とは別に判断材料として使う。減らず線にも届かなければ対象外。

## 7. 限界 (推測と確かめたことを分ける)
- 標本が小さい (D1 180・Q1 98。≥10 万の正例が少なく区間は広い)。点推定の差を線で切るため、境界付近は判断が割れうる。
- 正解の記録は Opus 判定 (3 回の集約) で、人手の確かめは 16 件の利用者判定のみ。誤りが共通なら上限が甘く出る。
- 主題の定義 第 4 版は 16 件の利用者判定に合わせて決めたもの。**D1・Q1 の標本はこの調整に使っていない**が、判定後の標本で採点するため独立な確認ではない。
- 上限の見積りであり、s27 の記録 (R-b) では下がる。選ぶ主題の行 (JP 優先の先頭) と「主題が無ければ緊急にしない」は事前の選択で、複数の主題の行・主題なしの記事の扱いは件数だけを報告する。
- 件数の解析は count_expr 内の複数の数を最大で取る (本番の `stated_victim_count` の最大規則に合わせた)。
- jp_urgent_basis は件数を引数に取らないため、モジュールの `stated_victim_count` を一時的に差し替える。本番の関数本体は呼ぶだけで複製しない。
- 今の規則の再現 (replay の値と jp_urgent_basis の一致) を全記事で確かめ、不一致は報告する (道具の整合。結果を見て規則を動かさない)。

## 8. 実行 (採点は凍結の後)
```
uv run python data/eval/consumer_replay_1212/test_synthetic.py
uv run python data/eval/consumer_replay_1212/c1_jp_urgent.py --selfcheck   # 件数のみ
uv run python data/eval/consumer_replay_1212/c1_jp_urgent.py               # c1_result.json
uv run python data/eval/consumer_replay_1212/c5_count.py                   # c5_result.json
```


## 9. 凍結の記録 (採点の前)
- 記録 (正解の入力): `results_REP_v4/pass1..3.jsonl` sha256 9eb3b978c03f8443, 66cfc26cfbb59bad, 72f1a45e928043a1 (先頭 16 桁)・標本 `sample_REP.jsonl` `dfac8ee07538455c`。
- 道具 (先頭 16 桁): `record_view.py` 98816e5d0b007002・`c1_jp_urgent.py` e25bbae4489ac96c・`c5_count.py` 90d577f9e4151ee0・`test_synthetic.py` f2f49b411c414383。
- 担当が仮に決めた 8 点 (主題の行が複数のときは JP の行の先頭・主題の行が無い記録は「緊急にしない」・主題の国が空なら今の jp・件数の複数の数は最大・vuln と R_jw は D1 腕のまま・
  C5 は own が 0 件なら件数 0・線は 0.546 の定数・importance_v2 の private 関数を import) は、**上の §3 の規則の定義の一部として固定する** (結果を見て動かさない。代替の定義での感度は別の追補で、採点の後に事前登録してから測る)。
- 主題なしの記録の件数・複数の主題の行の件数は、結果に件数として出る。

## 10. 結果 (2026-12-12、Opus 0 回・GPU 0 回、採点専用)

### C5 (被害件数の帯、Q1 の試験 98 件 = 正解のある 82 件): **線に届いた**
| | 帯の一致 | ≥10 万の適合 / 回収 | ≥1 万の適合 / 回収 |
|---|---|---|---|
| 正規表現 R (今) | 0.829 | 0.833 / 0.689 | 0.864 / 0.767 |
| 記録 (主題の行の own の件数) | **0.988** | **1.00 / 1.00** (12/12) | **1.00 / 1.00** (26/26) |
- 線 (帯 ≥ R・適合と回収が R − 0.02 以上) を満たす。記録が使えない 2 件は R に戻した。≥10 万の正例は 12 件で区間は広い (適合・回収 Wilson 下限 0.76)。
- 解釈: 件数は「誰の件数か」(主題の行の own か、提供者の全体・母数・別の事案か) が決め手の欄で、**記録の `count_scope` が今の語の表 (`VICTIM_COUNT_SCOPED`) より正確**。上限の見積り (正解の記録)。

### C1 (jp_urgent、D1 180 件): **線に届かない**
| | R_alert | P_strict | 誤報 | alert/日 |
|---|---|---|---|---|
| 今の規則 (D1 腕) | 0.576 | 0.949 | 3 | 13.6 |
| 主題の見方 (REC) | **0.515** (線 0.546 未満) | 0.965 (線 0.949 以上) | 2 | 11.9 |
- 失う alert 7 (正解が alert 5・正解が push_urgent は 0)・増える alert 1 (正解は alert でない)。誤報の型「委託先・顧客の取り違え」は D1 に 1 件で、今も新しい規則も alert にしておらず、**型の効きは測れない**。
- 記録 177 件のうち**主題なしの記録が 72 件 (40%)** (研究・論説・法執行等で、定義どおり)。
- **失う 9 組 (7 件 + 境界) の中身 (調整には使わない、事後の読み)**: 主題の行は 1 行 1 つの impact と 1 つの confirmation しか持てないため、
  「不正アクセスは確認済み・漏えいはおそれ」(8 件が confirmation=possible) や「情報漏えい + サービス停止」の複数の被害を 1 つに丸める。今の軸 (事象全体の confirmation) は前者を「確認済み」と数え、
  数万件の規模で alert にしていた。別の失い方は、主題の own の件数が小さい (14 件・191 名・400 件) のに、記事の別の大きな数 (提供者の全体・母数) で今は alert にしていたもの (これは記録の方が正しいが、正解の側は alert とした)。
- 事前の読み方 (§6) に当てる: **R_alert が線に届かない → C1 は P2 (記録の本番化) の切替の対象から外す**。
  ただし原因は「1 行 = 1 impact・1 confirmation」の型の制約 (構造) に見え、そのまま作っても利得が無いことを、学習の前に見つけられた (R-a の目的どおり)。

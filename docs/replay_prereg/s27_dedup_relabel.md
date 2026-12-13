# s27 重複判定 (dedup_judge) 旧定義の 95 行の付け直し (事前登録、12-13、det14 用)

## 目的
det13 の dedup_judge 163 行のうち meta.rubric が旧定義 `dedup_judge_teacher_s24b_v3` の 95 行を、新定義
`dedup_judge_teacher_s27_v1 (docs/event_identity_definition.md)` の 68 行と同じ判定の仕方で付け直す。
プロンプト (messages の system・user) は同一で、ラベルを付けた定義だけが違う (利用者承認 12-13)。
関門 3_provenance の「rubric が 2 版」を解消するのが動機。

## 対象 (Opus を呼ぶ前に固定)
- 95 行 = det13 (`data/mlx/dataset_s27_rb8_det13`) の dedup_judge で rubric が旧定義の行。
- input_sha の昇順を改行で結んだ文字列の sha256: `54ee14fb4dba6cd18c39199c8a86c0006578b784783d0b1ed4195d9ee35d2fb3`
- 現在のラベル: duplicate 69・different 7・unclear 19。
- 入力は行の messages そのもの (A の媒体・A の題・B の題)。B の本文は教師の DB 抽出 (`dedup/bodies_1128.json`) にある 41 行だけ点検・3 回目に使う。

## 道具と規則 (変えない)
- 道具: `data/mlx/s27_teacher/dedup_relabel_s27v1.py` (sha256 `9c23ff576d390506ec7f44f28ff841cbd185da317d9549d4b51a274db6cab5ac`、
  `dedup_unclear_relabel.py` を差し替えなしで呼ぶ。sha256 `e0c57d8d343690342fd7cd992f098a6beaf9341194140b9d3b0e9992ce67a223`)。
- 判定役: claude-opus-5-5・effort high。基準: DECISIONS.md 11-28 の dedup_unclear_v1 の節だけ (sha256 `de292cd2a31df7e048d1235dae5c8b0bc23042ee03efae7a451467fda8ed118f`、基準の本文 + 先頭の見出し行)。
  元の `criterion()` は DECISIONS.md の末尾まで取る実装で、その後に足された節を含んでしまうため、この道具は基準の節の終わりで切る (文面は 11-28 の実行時と同じ)。
- 手順: 題だけで 2 回独立 (束の組み方・並びを変える) → 本文つきの敵対的な点検 → 2 回が割れた行・点検が異を唱えた行は本文つきの 3 回目で決める。
  割れたまま残さない (3 回目が決める)。verdict が変わらない行は既存の reason を残す。
- 上限 220 回 (キャッシュ当たりは数えない)。試行 1 回 (1 件の pass1、キャッシュには効かない) を含む。pid 排他・外側の再実行ループなし。
- **結果を見て規則を変えない。** 付け直しの結果がそのまま det14 の completion になる。

## 判断の線 (結果の前)
- 規則どおりの結果を採用する。遷移の数・型は報告するだけで、採否の線は置かない。
- 3 回目でも決められない (欠落) 行があれば外す (det14 から落とす)。

## 結果 (12-13、規則どおり・変更なし)
- Opus: 試行 1 回 + 本実行 27 回 (pass1 7・pass2 7・点検 7・3 回目 6 束) = 28 回 (上限 220)。キャッシュ当たり 0。
- 経路: 2 回が一致し点検の異議なし 89 行 (agree)・3 回目で決めた 6 行 (final)。3 回目でも決まらない行 0 (外す行 0)。
- 旧ラベル → 新ラベル (95 行): duplicate 69 → 67・different 7 → 7・unclear 19 → 21。変わったのは 4 行のみ (91 行は同じ)。

| 旧 → 新 | 行数 |
|---|---|
| duplicate → unclear | 2 |
| different → unclear | 1 |
| unclear → different | 1 |
| 他の 5 通り | 0 |

- 4 行とも rb7 由来 (新しい行の 69 行は対象外)。旧 95 行は 11-28 の dedup_unclear_v1 の付け直し (24 行変更) を既に通っていたため、
  今回の基準 (同じ基準・同じ判定役) との差が小さい。
- 食い違いの型 (固有名は架空化):
  - 実体は同じだが同じ発表か別の段階か題から決められない (different → unclear): 「ある製品のゼロデイに追加修正の予告」と「同じゼロデイの発見経緯の公表」。
    旧は別段階と断定、新は題の語だけでは決められないと判断。
  - 同じ人物・同じ発言かが題に出ない (duplicate → unclear ×2): 「ある国の国防相が資産活用を拒否」と「ある国が資産活用に扉を閉ざした」(人物の名が両題に無い)、
    「米国が組織の幹部に懸賞金」と「米国がある人物の情報に懸賞金」(対象者名が無い)。
  - 段階の違いを題が明示 (unclear → different): 「悪用が侵入に拡大」と「当局が複数の欠陥を悪用済みと指定」。旧は unclear、新は題の段階の語から different。
- 付け直し後の dedup 95 行の reason は、verdict が変わらない行は既存、変わった 4 行は新しい reason。

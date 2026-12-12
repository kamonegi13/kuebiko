# 事前登録: 被害組織ごとの記録 第 5 版 (access_confirmed) のパイロット (2026-12-12)

設計 [docs/design/per_org_record.md](../design/per_org_record.md)、第 4 版の記録は [per_org_record_gold.md](per_org_record_gold.md)。
結果を見る前に書いて固定する。標本・指示・正解の基準・線は結果を見て調整しない。

## 1. 動機

記録は 1 行に impact と confirmation を 1 つずつしか持てず、日本の開示の「不正アクセスは確認済み、情報流出は可能性」の型が
`data_exposure / possible` になる。消費者の再現 C1 (`ALERT_JP_URGENT` の足) で失った alert 7 件のうち 5 件がこの型だった
(`data/eval/consumer_replay_1212/c1_result.json`)。件数が主題の行に付かない型 (供給元・other の行に付く) も 2 件あった。
対策 (利用者承認済み): 各行に `access_confirmed` (その組織自身への侵入・不正アクセス・侵害が本文で確認されているか。
「可能性・疑い・調査中」は false) を足す。流出の確認は従来の confirmation のまま。件数は「主題の事案で本文が述べる被害の件数」を
主題の行に書く規則に明確化する。

## 2. 第 5 版の指示

第 4 版 (`data/eval/per_org_gold_1212/instruction_v4.txt`) の写しに、次だけを足した (他の文は逐語):
(1) 「その組織についての値」に `access_confirmed` の定義、(2) `count_expr` の件数の規則の明確化 (主題の事案の件数を主題の行に・
提供者全体の件数のみなら provider_total)、(3) 「追加の決まり (第 5 版、access_confirmed の判断の基準)」3 項目、(4) 末尾の版の印。
出力スキーマは `label_v4.py` の Victim に `access_confirmed: bool` を足したもの (`label_v5.py` の Victim5)。

## 3. 標本 (評価に使った H/E/T/R/REP・Q1・D1・定義の確認と重ならない)

- 母集団 `data/eval/subject_def_1211/population.jsonl` (4,392 件、本文つき。DB は使わない)。
- 除外: `draw.py` の EXCLUDE_FILES (alert D1・Q1 の開発/試験・定義の確認の 2 本) に加え `sample_H/E/T/R/REP.jsonl` の記事、
  およびそれらと事象の根 (event_tree.tsv の祖先) が重なる記事 (除外の記事 1,130 件)。
- 条件: 被害国 JP ∧ 軸の impact が不正アクセス・漏えい・停止・破壊 ∧ category が breach / incident ∧ article_type = breaking (サイバーの被害記事)。
  除外後の母集団 437 (confirmation が confirmed 308・possible/claimed_only 124)。
- 層: confirmed 30 + possible/claimed_only 30 = 60。1 つの事象の根から 1 記事。種 20261214 (`draw_v5.py`)。
- 凍結: `data/eval/per_org_gold_1212/sample_V5.jsonl` sha256 `ebddf8b0fcca95b124caefa6952f5b829bbba3fb8545504ee463ee15e54facbb` (`draw_v5.meta.json`)。

## 4. 道具の sha256 (実行の前)

| ファイル (data/eval/per_org_gold_1212/) | sha256 |
|---|---|
| instruction_v4.txt | aeb731a5f600c20a339e96eae9ae3bbf229f33a7eb37584e82c49925aea184ea |
| instruction_v5.txt | 6c50d8f3e69541275c726ece6a382aeb32a2cb2233106ed866798ad15c95e08d |
| direct_instruction.txt (正解の問い) | d1a43150bc71ab608401bfedd89534a26817de67d880ac8b5ebeb693ac4ec30c |
| draw_v5.py | e531ac4f041fe1d5a6a3bcc9303627a3838271d557ce069cc885052cc16d5d15 |
| label_v5.py | 45a80e137958356ced66a86e6c798ba9d02cf2679c5c5cb8abf5842bdf560135 |
| analyze_v5.py | 7e04e603a00ae1caf1a5ac161bd61fc66dc69df066ad0cd89861a42b41b71a15 |
| aggregate.py (第 4 版の集約、再利用) | e0f7d58e4e93b51785ab905eb6105c012e3b08890a0c02350048e9f8e80387f2 |
| ../consumer_replay_1212/record_view.py (件数の解析、再利用) | 98816e5d0b00700252a936d41f6fd368daba0ea082e0cdde831af4034055aa4e |

判定者 Opus 5.5 (`claude-opus-5-5`)・effort high・入力 = 見出し・媒体・日付・本文 (`label_v4.py` と同じ。要約・軸は見せない)。
adjudication_cache 経由、pid の排他、外側の再実行ループなし、nohup、GPU 不使用。

## 5. 正解 (記録の枠とは別の直接の問い)

`direct_instruction.txt` の 2 問を記事ごとに 3 回独立 (Opus 5.5 high):
(1) 主題の事案の被害組織自身への侵入・不正アクセス・侵害が確認されているか (可能性・疑い・調査中だけなら いいえ)、
(2) 主題の事案の件数として本文が述べる最大の件数 (無ければ 0)。

- access の正解 = 3 回の多数決。**3 回が割れた (2:1) 記事は unclear** として (a) の主集計から除く (全記事の集計も参考に併記)。
- 件数の正解 = 3 回のうち 2 回が相対 1% 以内で一致した値 (最初の組の値)。どの 2 回も一致しなければ unclear として (c) から除く。

## 6. 比べる値の定義

- v5 の記事の access_confirmed = 主題の行 (role=subject) のどれかが `access_confirmed=true` (3 回の多数決)。主題の行が無ければ false。
- v4 の代用 (比較の相手) = 主題の行のどれかが `confirmation==confirmed ∧ impact が被害あり (不正アクセス・漏えい・停止・破壊)` (3 回の多数決)。
- 件数 = 主題の行のうち `count_scope=own` の行の count_expr を `record_view.parse_count_expr` で数にした最大 (無ければ 0)。回ごとに出す。
- 欄の回帰 (d) = 第 4 版・第 5 版それぞれ `aggregate.resolve` (主題の集合が 2 回以上一致 = ok) で記事の記録にし、両方 ok の記事で
  主題の集合 (名前の包含照合、`aggregate.set_equal`) が同じで、各主題の行の impact と confirmation も同じ。

## 7. 線 (結果を見る前に固定。4 つすべてを満たして合格)

- **(a)** v5 の access_confirmed と正解の一致 ≥ 0.90 (unclear 除く)、かつ v4 の代用の一致より高い。
- **(b)** v5 の 3 回の記事ごとの access_confirmed が 3 回とも同じ記事の率 ≥ 0.85 (60 件の分母)。
- **(c)** 正解の件数 > 0 の記事について、v5 の回ごとの主題の行の件数 (own・数値化可) が正解と相対 1% 以内で一致する率 (3 回の平均) が、v4 の同じ率より低くない。
- **(d)** v5 と v4 で、記事の記録の主題の集合・主題の行の impact・confirmation が一致する率 ≥ 0.90 (両方 ok の記事)。

参考の併記 (線ではない): 回ごとの一致・v5 の provider_total を含めた件数の一致・正解 0 の記事で件数を出した数・ok/unresolved/unclear の内訳・不一致記事の型。

## 8. 回数の上限

見込み = 60 件 × 3 回 × (直接 + v5 + v4) = 540 回、上限 600 回 (`label_v5.py` の `OPUS_CALL_CAP`、キャッシュ外の呼び出しの累計)。
超えそうなら止めて報告。順序は 直接 → v5 → v4。

## 9. 結果

12-12 実行 (`label_v5.py` 1 処理、Opus 5.5 high、キャッシュ外 540 回 = 直接 180・v5 180・v4 180、失敗 0、上限 600 に達せず)。
集計は `analyze_v5.py` (sha は §4 のまま = 結果を見る前)。出力 `data/eval/per_org_gold_1212/results_V5_summary.json`。

正解 (直接の問い): access = はい 31・いいえ 29、3 回が割れた記事 2 (unclear として主集計から除く → 分母 58)。件数は unclear 0・正解 > 0 が 40・= 0 が 20。

| 線 | 結果 | 合否 |
|---|---|---|
| (a) v5 の access_confirmed と正解の一致 ≥ 0.90、かつ v4 の代用より高い | **v5 0.983 (57/58)** / v4 の代用 0.466 (27/58)。全 60 件では 0.967 / 0.483。回ごとの v5 は 0.983・0.966・0.966 | **合格** |
| (b) v5 の 3 回の一致 ≥ 0.85 | 55/60 = **0.917** (参考: v4 の代用の 3 回一致は 0.983) | **合格** |
| (c) 件数 (own・数値化可) の一致が v4 より低くない | n = 40: v5 **0.842** / v4 0.825 (3 回平均)。provider_total を含めると v5 0.867 / v4 0.825。正解 0 の記事で件数を出した数は v5・v4 とも 0 | **合格** (差 +0.017 は標本 40 で誤差の範囲。件数の規則の明確化は「悪化させない」を確かめただけで、改善とは言えない) |
| (d) 欄の回帰 (主題の集合・impact・confirmation の一致) ≥ 0.90 | 54/59 = **0.915** (v5 の主題の集合が決まらない 1 件 = unclear は分母外。v4 は 60 件とも ok) | **合格** (線に近い: 余裕は 1 件) |

4 線すべて合格。

### 読み取り (線の判定には使わない)

- v4 の代用 (`confirmed ∧ 被害あり`) の一致が 0.47 と低い理由は 2 つ。(1) 正解が「侵入は確認」でも v4 は流出が possible なので代用が false になる型
  (possible 層 12 件・confirmed 層 4 件は v5 が正しく true。目的の型)。
  (2) 代用が true なのに正解は「その組織自身への侵入は確認されていない」型が confirmed 層に 13 件。**13 件の読み = すべて委託先・提供元・利用先サービスが侵害され、
  主題の組織自身への侵入は書かれていない (顧客情報の漏えい自体は確認済み)** 型で、正解も v5 も false。
  つまり `access_confirmed` は「主題の組織自身への侵入」で、委託先経由の確認済み漏えいは false になる。**消費者 (jp_urgent) が委託先経由の確認済み漏えいも alert にしたいなら、
  `access_confirmed ∨ (confirmation==confirmed ∧ impact=data_exposure)` のように従来の欄と併用する必要がある** (要判断。access_confirmed 単独に置き換えると、この型 13/60 を alert から失う)。
- 誤りは主集計 58 件中 1 件: 正解 true・v5 false (委託先サーバーへの不正アクセスは確認、主題の会社の顧客情報は「おそれ」の型)。Opus の正解は委託先への侵入を true としており、
  上の 13 件 (委託先の侵入 → false) と基準が揺れている — 正解側の揺れでもある (3 回とも同じ読みだったので unclear にならなかった)。他に正解が割れた 2 件 (主集計の外) のうち 1 件は v5 が true。
- (d) の不一致 5 件のうち 3 件は、v5 で主題の行の confirmation が confirmed → possible に動いた (「不正アクセスは確認、流出は可能性」の型で、新しい「確認」の定義が流出の確認の読みを厳しくした)。
  これは狙いの型で、消費者が `confirmation==confirmed` を流出の確認として使うなら期待どおりの変化だが、過去の第 4 版の教師との互換は取れない。3 件のうち 2 件は impact も unauthorized_access → data_exposure に動いた。残り 2 件 (台湾の媒体の記事・海外の週報型の記事) は中身を未確認。
- 未達・懸念: (d) の余裕が 1 件のみ。標本は 60 件・JP の被害記事に限る (他の国・まとめ記事・非 JP の供給元の型は未検証)。(c) は件数の規則の明確化の効果を示せていない (own の一致は v4 から +0.017 のみ、不一致の中身は未分類)。
  access の正解と v5 は同じ Opus の別の問いの組で、独立の人手の確認はない (人が読む確認は未実施)。

### 次の判断 (利用者)

線は満たした。第 5 版を教師・本番の記録の課題に採るかは、(1) confirmation の読みの変化 (confirmed → possible) を受け入れるか、(2) 人が読む確認を足すか、(3) 件数の規則のさらなる直し (供給元の行の件数) が要るか、による。src / config は触っていない。


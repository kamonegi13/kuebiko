# 事象ニュースの帰属の関門 (誰が言った・誰がした)

2026-11-15。対象は事象ニュース eventnews-v7 (旗 `FACT_ANCHOR`) の facts・caveats・discrepancies。

## 0. 問題

EVAL-N20 (n20rd、`FACT_ANCHOR=1`、100 出力) を Opus が確かめた結果、重い違反で最も多かったのは
**行為者・対象の誤り** (90 件中 30 件) だった。例: アナリストの発言を勤務先の発言にする、報道側の助言を
被害企業の告知にする、被害組織を別の組織と取り違える。次に多かったのは **出典ずれ** (20/90) で、
記事 1 の内容を `source_index=2` の下に書いていた。今の関門 (`src/eventnews/fact_anchor.py`) が確かめるのは、
anchor が [N] にあることと、数値に裏付けがあることだけ。**誰が**は確かめていない。

## 1. step 1 (実装済み、スキーマは変えない) — `src/eventnews/entity_grounding.py`

旗は `EVENTNEWS_ENTITY_GATE=0|shadow|1`。コードの既定は 0、compose の既定は shadow。
`FACT_ANCHOR` が on か shadow のときだけ効く。

- 行の text から名前を取り出す。英字の名前は `claim_grounding.extract_terms` で取り、一般語を除き、
  空白だけを挟んで並ぶ語は 1 つの名前にまとめる。カタカナの名前も同じ関数で取る。識別子は
  `identifier_match` で取り、対象は cve・ip・hash・domain・actor_id。辞書のアクターは
  `actor_aliases.yaml` の別名や訳名を同じアクターとして扱う。アクターや識別子の範囲に入る語は、語としては数えない。
- **`entity_unsupported`**: 名前が出典 [N] の本文 (プロンプトで見せた範囲) にない。discrepancies と
  出典 0 の行は、どの本文にあってもよい。detail は 2 種類で、`other_source` は別の [M] にはある
  (出典ずれの型)、`nowhere` はどの記事にもない。カタカナだけの名前は `other_source` のときだけ数える
  (point_grounding と同じ判断。訳語や音写の揺れがあり、どこにもないカタカナ語は判定できないため)。
  媒体名 (feed_title) にだけある語は、出典を示す名前として違反に数えない。
- **`entity_far_from_anchor`**: 主語らしい名前が [N] にはあるのに、anchor の位置から正規化後の 300 字
  (`ENTITY_ANCHOR_WINDOW_CHARS`) より遠い所にしかない。主語らしい名前とは、最初の「は・が・によると・
  の発表」等より前にある名前のこと。区切りがなければ行の最初の名前を使う。discrepancies と出典 0 の
  行は見ない。音の類似だけで当たった名前も見ない (位置がない)。
- 組み込み: `fact_anchor.apply_anchor_gate(entity_gate=…)` で使う。on では違反の行を落とす。
  number_unsupported と同じく作り直しはしない。shadow では log `eventnews_entity_gate_shadow` に
  件数だけを残す (`entity` は `kind:detail` ごとの件数、`lines_flagged`、`would_drop_extra`)。
  教師の completion の経路 (`anchored_completion`) は旗を見ないので変わらない。
- **できないこと**: 漢字の組織名や代名詞 (「同社」「同庁」) は拾えない。報道側の助言を被害企業の告知に
  付け替える型の多くは「同社は」で書かれるので、この関門では止まらない。

### 一度だけの確かめ (EVAL-N20、調整には使っていない)

EVAL-N20 の生成物には関門前の anchor が残っていない (`output.body_json` は関門後で anchor なし)。
そのため名前があるかどうかしか測れず、近さ (`entity_far_from_anchor`) は測れなかった。
Opus が重い違反とした 2 型の行のうち、facts・caveats・discrepancies に対応づけられたのは 33 行。
残りの 16 件は見出し・BLUF・要点にあった。結果は、旗を立てた 63 行のうち 2 行が 2 型と一致し
(回収 2/33 = 6%)、61 行は Opus が指摘していない行だった。**名前の在否だけでは 2 型をほとんど拾えない。**
主な型は「名前はどちらの記事にもあり、付け替え先も同じ記事にある」というもので、近さの検査と
step 2 が要る。この数で窓や規則は**変えていない** (調整は dev 集合で行う)。

### dev 集合での採点

```bash
uv run python scripts/eval_eventnews_entity_gate.py \
  --items data/eval/n21_eventnews_dev/items_eventnews.jsonl \
  --outputs data/eval/n21_eventnews_dev/arms/<arm>/eventnews.jsonl \
  --confirm data/eval/n21_eventnews_dev/judge/confirm_eventnews_run1.jsonl \
  --arm n20 [--window 300] [--list]
```

**dev の生成物には、関門前の `AnchoredEventNewsDraft` を `raw_anchored` として 1 行ごとに保存すること。**
保存がなければ、近さの検査は n/a になる。出力は種類ごとに、旗を立てた行の数、そのうち Opus が確かめた
重い違反 (2 型と、それ以外) の数、Opus が指摘していない行 (誤検出の候補で、その数の上限) の数、回収率。
Opus は全行を判定していないので、「Opus が指摘していない」をそのまま誤検出とは読まない。on にする前に、
旗を立てた行を標本にして Opus に裁定させる。

## 2. step 2 (実装済み、2026-11-16。既定 0) — 行ごとの `subject` 欄

### 2.0 実装の要約

- 旗 `EVENTNEWS_SUBJECT_SCHEMA=0|1` (shadow なし)。コード・compose とも既定 0。**`FACT_ANCHOR=1` のときだけ効く**
  (`n20_flags.eventnews_subject_schema_on`)。on で `prompts/eventnews/refine_v8.j2`、構造化出力
  `fact_anchor.SubjectEventNewsDraft` (行は `SubjectFactItem` = v7 の行 + 末尾に `subject`)、版
  `eventnews-v8`。主体の違反の行は v7 の anchor の違反と同じく落とす (作り直さない)。log
  `eventnews_fact_anchor_gate` の `issues` に件数だけ。⚠ 本番の n20rd は v8 を学習していない (n21 用)。
- 旗 0 のプロンプトは不変 (v7 の 2 記事 / 1 記事の sha256 を `tests/unit/test_eventnews_subject_gate.py` が固定)。
- 関門は `src/eventnews/subject_gate.py`。照合は `entity_grounding` (名前・識別子・辞書のアクター) を再利用。
- 学習の形の検査 `scripts/sft_gate_n20_schemas.py` は v8 のプロンプト (出力例に `"subject":`) の行で
  subject を必須にし、本番と同じ `line_issues(subject_gate=…)` を当てる。
- 採点 `scripts/eval_eventnews_entity_gate.py` は `raw_anchored` の行に subject があれば主体の関門も同じ表で数える。
- n21 の教師の変換 `scripts/n21_build/eventnews_v8_teacher.py` (§2.4 の結果)。

### 2.0.1 設計からの変更 (n21 教師 714 行 = 7,550 行で測った。調整に使ったので dev で確かめ直す)

設計どおりの規則を教師に当てると 7,550 行中 2,472 行 (33%) が違反になり、大半は正しい行だった。
次のように絞った (教師の違反は 256 行 = 3.4% に)。

| 規則 | 設計 | 実装 | 教師の違反 (設計 → 実装) |
|---|---|---|---|
| `[記事]` の text | 報道の型 (記事は/報道によると/報じ) を必須 | 報道の型 (記事・原文・報道・報じ・伝え・媒体名) が無く、**主語の位置に名前か照応語 (同社等) があり、発言・助言の述語 (呼びかけ・推奨・述べ・としている 等) がある**ときだけ違反 | 1,606 → 94 |
| 名前の subject の text | 主語の区切りより前に subject の名前か照応語 | 区切りは は・が・によると だけ (「X の研究者 Y 氏は」の「の研究者」で切らない)。**区切りの直前の名前** (社・氏・側を許す) が別の名前で、subject の主名 (括弧の添え書きを除く・語 1 つ・頭字語・辞書の別名) と照応語が text のどこにも無く、主語の位置に人の役割の語 (広報担当者・研究者 等) も無いときだけ違反。カタカナだけの語は名前に数えない | 395 → 67 |
| anchor との近さ | ±300 字 (step 1 と同じ) | ±1,500 字 (`SUBJECT_ANCHOR_WINDOW_CHARS`)。原文は主体を冒頭で名乗り以後 he / the company で受ける | 530 → 100 |
| [N] に無い | — | 変更なし | 1 |

教師が分けた `[記事]` は 3,110 行 (41%) で、設計の「記事自身の解説・助言」より広く、報道の地の文・
但し書きを含む (subject の sidecar の指示が「報道としての記述なら [記事]」だったため)。

### 2.0.2 n21 教師の変換 (2026-11-16)

- 入力: `data/mlx/dataset_n20_b3` の事象ニュース 2,212 位置 = 一意 756 行、`rows_final.jsonl`・
  `fixed_rows.jsonl` (9 行)・`subjects.jsonl` (714 行・7,550 行分)。
- v7 のプロンプトから描画の入力を読み戻し、v7 で描き直して元と 1 バイトも違わないことを確かめて
  から v8 を描いた: 756/756 一致。
- 変換 714 行 → 2,088 位置 (train 2,061 / valid 27)。**subject の無い 42 行 (単一記事 41・複数記事 1、
  124 位置) は変換せず** `v8/unresolved.jsonl` に挙げた (うち直した行 2)。
- 直した 9 行: b3 では 25 位置。全位置で旧 completion の sha256 と一致を確認。変換できた 7 行の 19 位置に
  直した completion を当てた (残り 2 行 6 位置は subject 無しで未変換)。
- 本番の関門 (主体の関門 + v7 の anchor の関門) を全 7,550 行に当てた: anchor の違反 0、主体の違反
  256 行 (149 教師行。内訳 far_from_anchor 100・mismatch:article 94・mismatch:other_name 67・
  unsupported:other_source 1、複数記事 92 行 / 単一記事 57 行)。違反の行も落とさず `v8/gate_report.json`
  に記録した。目視 (各 14 行) では、mismatch の多くは教師の subject の付け方の揺れ (「JVN は…呼びかけて
  いる」に `[記事]`、「watchTowr によれば」に研究者個人) で、一部は関門の誤り (製品名・マルウェア名が
  主語の行)。直すか関門を緩めるかは未決。

### 2.0.3 教師の誤検出の許容 (2026-11-16 夜、relabel の後)

教師を Opus で付け直した後 (`v8/fixed`、7,973 行) も 220 行 (99 教師行) が違反で、Opus は全て関門の誤検出と
判定していた (pronoun_chain 116・name_variant 30・product_subject 24・other 37・role_word 13・
conditional 3、残り 1 は未判定)。次の許容を足した (関門の誤検出を減らし、真の違反の型 =
**報道側の助言を被害組織の告知に付け替えた行**・**アナリストを勤務先に付け替えた行**・出典ずれは
固定したテストで残す)。

| 型 | 許容 (`subject_gate.py`) |
|---|---|
| pronoun_chain | 近さの違反は、subject が anchor より前に在り、(a) subject の最後の言及から anchor までに**別の話者の発言** (`X said` の X が subject でも代名詞でもない固有名、日本語の述べ・によると 等) が挟まらない、または (b) anchor の文頭付近 (前 300 字〜先頭 20 字) に照応語 (he / she / they / we / the company / the researchers / 同社 / 同氏 / 報告書 等)、または text の主語の位置に人の照応語 (同氏・研究者・筆者 等) があるとき免除。別話者が挟まり照応語も無い行は従来どおり止める |
| name_variant | 先頭の「<出典> によると」(と媒体名の主語) は主語ではない: 出典そのもの・その次の主語の**どちらかの読み**で食い違わなければ違反にしない。「X は … Y が … と報じた」の Y も別の読みとして数える。subject の別名: 組織の括弧の略称 (`(FSB)`・`(CERT-FR)`。個人名の括弧は勤務先なので数えない)・`@` ハンドルと末尾の research / labs / team・敬称 (氏・Dr. 等) を外した形・`/` 区切り・大文字の略称が主名の語の頭の綴りを順に繋いだもの (CENTCOM = CENT + COM)。subject が漢字だけ等でラテン文字・かなを含まず、text の名前がラテン文字なら判定しない (西門子 ⇔ Siemens) |
| product_subject | 主語の位置の名前が製品・マルウェア・ツール・脆弱性らしいとき (`is_thing_name`: 末尾が ware・bot・loader・stealer・Server・Series 等 / 数字を含む / `malware_aliases.yaml` と AI 製品名の語彙) は発言者の付け替えとみなさない (`[記事]` の行も同様) |
| role_word | 人の役割の語を拡張 (次長・副長官・研究員・司令官・筆者・読者・利用者・取締役 等) |
| conditional | text の最初の文に条件・疑問・引用の従属節 (なければ・ならば・場合・かどうか・という点 等) があれば食い違いを判定しない。受け身・否定の発言述語 (公表されておらず 等) は `[記事]` の発言に数えない。`[記事]` の discrepancies 行 (複数の当事者の食い違いの比較) は食い違いを判定しない |

教師 (relabel 後、7,973 行) の違反: **220 行 → 73 行** (far_from_anchor 143 → 43・mismatch:other_name
59 → 21・mismatch:article 18 → 5・unsupported 5 → 5)。Opus の分類別: pronoun_chain 116 → 32、
name_variant 30 → 9、product_subject 24 → 10、other 37 → 17、role_word 13 → 4、conditional 3 → 0。
**⚠ 調整は教師の同じ標本で行った**ので、この数字は楽観的 (許容が当てはまる型を教師の誤検出から選んだ)。
本当の確認は dev 集合 (`data/eval/n21_eventnews_dev`、n21 の v8 出力が出てから) で、そこで
真の違反を取りこぼしていないか (許容を足した前後の違反率と、違反で落ちた行の Opus 確認) を見る。
残る 73 行の多くは、(1) 引用・発言の合間に別の話者が挟まる長い記事の行 (far_from_anchor)、
(2) 話題の組織が文頭に在り subject が報じた側の行 (mismatch:other_name)。教師の付け方の誤りの候補は
subject がハンドル名のまま (`@realdgame`・`@socradar`) で本文に無い行・subject が語り手と別の行。

### 2.1 スキーマ (eventnews-v8)

`AnchoredFactItem` に `subject: str` を足す。中身は、その行で「言う・する・受ける」主体の名前を
**原文の表記のまま**書いたもの (例: `"John Doe (Mandiant)"`・`"Acme Corp"`・`"the outlet"`)。
主体が記事そのもの (報道側の助言・解説) なら、固定の値 `"[記事]"` を書かせる。主体がない
(製品の性質など) なら `""` にする。v7 と同じく表示も保存もしない。関門を通した後で捨てる。

### 2.2 関門 (決定論、設計時。実装は §2.0.1 で絞った)

1. `subject` が `[記事]` でも空でもなければ、[N] の本文 (見せた範囲) にあること
   (`entity_grounding` の照合を使う。アクターは辞書で畳む)。なければ `subject_unsupported`。
2. `subject` が anchor と同じ文、または ±`ENTITY_ANCHOR_WINDOW_CHARS` の中にあること。なければ
   `subject_far_from_anchor`。これは step 1 の近さの検査を、推測した主語ではなく宣言された主語で行うもの。
   「同社」のような照応も、subject を原文の表記で書かせれば照合できる。
3. text の主語と `subject` が食い違わないこと。text の主語の区切り (は・が) より前に subject の名前
   (正規化・音の類似を含む) か照応語 (同社・同氏・同庁) があること。text が別の名前を主語にしていれば
   `subject_mismatch`。`[記事]` なら、text が「記事は/報道によると/〜と報じている」の型であることを求める。
   ここが報道側の助言を被害企業の告知にする型を止める箇所になる。
4. `source_index` と anchor の記事が一致していることは v7 の関門が既に見ている。subject が別の [M] の
   anchor の近くにしかなければ、`subject_unsupported` の detail を `other_source` にする (出典ずれの型)。

### 2.3 プロンプト (refine_v8.j2)

- 出力例の各行に `"subject"` を足し、「anchor と同じ箇所から、言う・する主体を原文の表記で写す。
  記事自身の解説・助言なら `[記事]`」と書く (指示は補助。止めるのは関門)。
- 例を 2 つ置く。アナリストの発言 (subject はアナリストで、勤務先ではない) と、報道側の注意喚起
  (subject は `[記事]` で、text は「記事は…と注意を促している」)。

### 2.4 教師データ (n21)

- 教師の completion に `subject` を持たせる。今の v7 の教師を Opus/Sonnet が補う場合は、anchor の
  近くから主体を写させ、§2.2 の関門 1〜3 を教師にも当てる。通らない行は直す。
  外すのは直しても通らない行だけ (11-12 の方針: 外すのは最後の手段)。
- `scripts/sft_gate_n20_schemas.py` に subject の欄と関門を足す (本番と同じ関数を呼び、複製しない)。
- 行為者・対象の誤りを狙った対照例を入れる。同じ記事に組織が複数出る事象 (研究者と被害企業、
  報道と当局) を層化して増やす。特定領域には偏らせない。
- 評価: dev 集合で step 1 と step 2 を比べる。指標は、2 型の重い違反の回収率と、誤って落とす行の率
  (Opus 裁定)。on にする条件は、落とす行の誤り率が 1 割未満であること。

### 2.5 対象外 (別の経路が要る)

EVAL-N20 では、2 型の重い違反のうち 16 件が見出し・BLUF・要点にあった。これらの欄には anchor が
ない。step 2 の後は、BLUF・要点の各文が facts のどの行に由来するかを番号で持たせ、その行の
subject・anchor を継がせるのが次の候補 (別の設計)。

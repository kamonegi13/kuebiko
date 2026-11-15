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

## 2. step 2 (設計のみ) — 行ごとの `subject` 欄

### 2.1 スキーマ (eventnews-v8)

`AnchoredFactItem` に `subject: str` を足す。中身は、その行で「言う・する・受ける」主体の名前を
**原文の表記のまま**書いたもの (例: `"John Doe (Mandiant)"`・`"Acme Corp"`・`"the outlet"`)。
主体が記事そのもの (報道側の助言・解説) なら、固定の値 `"[記事]"` を書かせる。主体がない
(製品の性質など) なら `""` にする。v7 と同じく表示も保存もしない。関門を通した後で捨てる。

### 2.2 関門 (決定論)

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

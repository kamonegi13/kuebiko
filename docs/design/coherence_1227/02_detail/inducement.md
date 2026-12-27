# システムが誘発する誤りの除去 (M14、事象ニュース・台帳・総括・Spotlight・要点・要約)

> [全体の整合の立て直し](../README.md) の詳細設計 — 仕組みが誘う誤り（事象ニュース・台帳・総括ほか）と、誘発の除去（M14）。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案（未承認）。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約
1. 項目は 12 件 (IN-01〜IN-12)。仕組みは 1 つ (M14)。M14 は誘発の台帳・再生の手順・書き方の決まりの 3 つから成る。
2. 決まり: **生成の step は、入力が支えられないものを必須にしない。**
3. 学習した入力を変えずに直せるのは IN-01・IN-05・IN-06・IN-07 (a)・IN-08 (a)・IN-09・IN-12 の 7 件。残りは旗を既定 off で入れ、再生で決める。
4. 食い違いの step は、出力の片方を捨て、もう片方を不明点へ移しているだけ。今は呼ばない (IN-01)。
5. 不明点の欄は教師 850 件のうち 849 件で埋まっている。「空でよい」を教えていない (IN-02)。
6. 新旧の取り違えは、見出しと BLUF では教師に無かった (読んだ 20 件で 0 件)。並び順は変えない (IN-03)。
7. 書き直しは、足りない識別子 1 つのために全文を作り直す。現行モデルはその指示文を学習していない (IN-05)。
8. 131 件のうち、元の直しが扱うのは 26〜33 件の見込み。うち 19 件は 3 巡目の設計 と重なる。追加は 7〜14 件。
9. 向き・主体・発言者の取り違えは、元の直しでは減る根拠が無い。判定のモデルか次の教師が要る。
10. 利用者の判断は 6 つ: IN-01、IN-02、IN-05、IN-06、IN-08 (a) の一覧、再生の判定に外部モデルを使う費用。

## 調べて分かったこと
標本の規則は「利用者側の文面の md5 の小さい順」。「読んだ」と書いた数以外は、正規表現での集計である。

### A. 教師データ
| 誤りの型 | 入力に誘発があるか | 出力に型が出ているか | 正しい振る舞いの例 |
|---|---|---|---|
| 食い違いでない行 (専用の step、422 件) | ある。「不在」も同じ欄に求める | 313 件 (74%) に「どの記事も〜していない」の行 | 空は 85 件 (20%) |
| 同 (前の世代の教師 2,212 件) | 欄がある | 1,193 件 (54%) が埋まる。記事 1 本でも 928 件中 171 件 | 空は 1,019 件 (46%) |
| 不明点 (850 件) | ある。空の書き方が無い | 849 件が埋まる | 1 件 |
| 古い事実を今の状態と書く (間隔 24 時間以上 280 件) | 記事は古い順 (551 件中 507 件) | 72 時間以上の 20 件を読み、見出しと BLUF では 0 件 | 172 件に時点か経過の言い方 |
| 時点の無い古い但し書き (同 280 件) | 日付は渡している | 未確定を書く 49 行のうち 35 行に時点が無い | 14 行 |
| 別々の出来事を 1 つにする | 551 件すべてに「同一事象」 | 読んだ 20 件で 1 件。関連は不明と書き分けていた | その 1 件 |
| 根拠の無い注記 (943 件) | 「日本の担当者の視点」を求める | 265 件 (28%) が、本文に日本の語が無いのに日本に触れる | 空は 162 件 |
| 対処 (同) | 「本文にあるときだけ」 | 読んだ 45 件で 1 件に独り言 | 空は 514 件 |
| SIR の要点 (188 件) | 「当たらないとは書かない」と指示 | - | 示していない |

- 向き・主体・発言者・国は、教師を読んで確かめていない。学習の影響は言えない。
- 別の候補モデルは、食い違いの欄がある同じ入力 27 件で 1 度も埋めなかった。埋める癖は、欄だけでなく教師から来ている。
- 前の世代の教師の組は、名前から推定した。学習の記録とは照合していない。

### B. 前の版 (v7) と今の版 (v9)
- 本番の読み取り 40 件では、今の版の方が誤りが多く見えた (食い違いの行を除き 8/20 対 19/20)。間隔や記事の数で分けても差は残る。
- 同じ入力 60 件に両方の版を通した保存済みの出力がある。外部モデルの盲検は 42 対 18 で今の版が良い。
- その判定理由を数えた。主体と発言者の誤りは前 約 15 件・今 約 10 件。関連する別件の混入は前 5 件・今 2 件。**記事に答えがある不明点は前 2 件・今 8 件**。
- 言えること: 同じ入力なら、今の版が悪いとは言えない。
- 言えないこと: 40 件の差の理由。項目の違いか、読み方の違い (盲検でない) が残る。
- モデルと文面は同時に替わった。片方だけを替えた出力は見つからない。どちらの効果かは分けられない。

### C. 誤りの伝わり方 (中以上の誤り 25 件)
- その step で生まれた 13 件、上流から来た 11 件、決められない 1 件。
- 台帳の 7 件はすべて台帳で生まれた。台帳より下流の 18 件では 11 件 (61%) が上流から来た。
- 上流から来た 11 件のうち、その step の入力だけで気付けたのは 2 件。
- 例 (形だけ。数と組織は架空): 記事の要約は「複数の機関を攻撃・調査した」。台帳の結論文が「侵入した」に変え、総括がそのまま書いた。

## M14 誘発の除去 の仕様

### 目的
- 誤りを、生まれる場所で止める。後段の検査 (M13) は残りを受ける。
- 学習した入力を変える直しは、比べてから入れる。

### 書き方の決まり
1. 欄を足すときは、空の値とその条件を文面に書く。例の JSON を埋めた形だけにしない。
2. 入力から言えないことを前提として書かない (「同一事象」など)。
3. 決定論で「無い」と分かるときは step を呼ばない。
4. 次の step へ渡すとき、試行か成功か・誰の主張か・日付の役割・出典の種別を落とさない。
5. 文字数で切るときは文の終わりで切り、切ったことを書く。
6. 書き直しは、直す行だけを対象にする。

### 構成
| ファイル | 中身 |
|---|---|
| `config/inducements.yaml` (新) | 誘発の台帳 |
| `src/tools/inducement_register.py` (新) | 読み込みと検証 |
| `scripts/replay_generation.py` (新) | 2 つの設定で作り直して並べる |
| `src/replay/variants.py` (新) | step ごとの組み立てと採点 |

### インターフェース
```python
# src/tools/inducement_register.py
InducementClass = Literal["I1", "I2", "I3", "I4", "I5", "I6", "I7", "I8", "I9"]
class Inducement(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str                      # "IN-01"、"IS-03"
    cls: tuple[InducementClass, ...]
    step: str                    # Step の値
    location: str                # "prompts/…:行の目印" か "module:function"
    touches_trained_input: bool
    flag: str | None             # config/runtime_flags.yaml の名前
    status: Literal["open", "replay", "fixed", "accepted"]
    next_teacher: bool
def load_inducements(path: Path = REGISTER_PATH) -> tuple[Inducement, ...]: ...

# src/replay/variants.py
@dataclass(frozen=True)
class ReplayStep:
    step: Step
    product_kind: str                                   # generation_inputs の値
    rebuild: Callable[[Mapping[str, Any]], str]         # input_json → プロンプト
    schema: type[BaseModel]
    score: Callable[[str, str], Mapping[str, float]]    # (プロンプト, 出力) → 機械の指標
REPLAY_STEPS: dict[str, ReplayStep]
```
検証: `touches_trained_input=True` で `status="fixed"` の項目は、旗の `evidence_source` が再生の結果ファイルを指すこと。

### 再生の手順
1. 実行:
   ```
   scripts/prod_pause.sh --max-minutes 150 --reason replay -- \
     uv run python scripts/replay_generation.py --step event_news --n 60 \
       --a "" --b "EVENTNEWS_TIMELINE_BLOCK=1" --out data/eval/replay/<日付>_<名前>
   ```
   ホストで動かす。本番のコンテナの中では動かさない。DB は読むだけ。`--a` と `--b` は環境変数の組。
2. 標本: `generation_inputs` の直近 30 日から、`md5(product_id)` の小さい順。層ごとに同じ数を取る。
   | step | 層 | 数 |
   |---|---|---|
   | event_news | 記事 2〜3 本 / 4 本以上 × 間隔 24 時間未満 / 以上 | 15 × 4 = 60 |
   | article_summary | high・medium / low × 本文に日本の語がある / 無い | 25 × 4 = 100 |
   | pir_daily_focus | SIR ごとに順に 1 件 | 60 |
   | pir_spotlight | SIR ごとに順に 1 件 | 30 |
   | synthesis の描画 | 日次 25・週次 5 | 30 |
   - article_summary は `generation_inputs` に無い。記事の本文から組み立てる。
   - IS の項目の標本は各項目の指定 (IS-01: 100+50+50、IS-03: 60、IS-07: 見出し 100、IS-09: 200 など)。`REPLAY_STEPS` に triage・judgment・pir_llm_judge・synthesis_analysis・event_kind・detect_claim_write・見出し翻訳を足す。`generation_inputs` に無い step は記事と状況から組み立てる。
   - 旗の組の例: IS-04 は `--b "EXCERPT_MODE_STEPS=triage"`。
3. 再現の確認: A の設定で組み立てた文面が、保存した `prompt_text` と一致する項目だけを使う。一致が 80% 未満なら中止し、原因を直す。
4. 生成: 項目ごとに A と B を続けて流す。奇数番目は B を先にする。温度と上限は本番と同じ。A をもう 1 回流した A2 も 20 件作り、同じ設定での揺れを測る。
5. 出力: `outputs.jsonl` (item_key・arm・prompt_sha256・output・elapsed_s・error)、`report.json`、`pairs.jsonl` (名前を伏せた A と B)。
6. 機械の指標: 形式の合格、上限到達、反復、出力の長さ、欄ごとの行数と空の割合、M13 の各検査の当たり、所要時間。
7. 読む人: 利用者か、外部モデル (裁定だけに使う。利用者の承認が要る)。目安は、過去の盲検 178 件 (短い見出しの対 58 件を含む) で 22.72 ドル相当。事象ニュースの対は長いので、60 対で 8 ドルより高くなる。上限を 20 ドルに置き、呼び出し側のループで止める。
   - 読む単位は誤りの型ごとの件数。どちらが好きかは聞かない。
   - 型: 食い違いでない行、答えがある不明点、古い事実、別件の混入、主体と発言者、向き、数と識別子、日付の役割、根拠の無い文、抜け。
8. 合格の線 (すべて):
   - 狙った型の件数が B で半分以下。かつ、片方だけに誤りがある項目で B の勝ちが 5 件以上多い。
   - ほかの型は、どれも B が A より 2 件以上多くない。
   - 形式の合格が下がらない。上限到達と反復が増えない。所要時間の中央値が 1.2 倍以内。
   - 狙った型が A で 5 件に届かなければ「測れない」。入れない。
   - 差が A と A2 の差より小さければ「差なし」。入れない。
   - **合わせるだけの変更** (本番の入力を教師の形に戻す。IS-07) は、狙う型が無いので 1・4 番目の条件を見ない。残りの条件で決める。
   - IN・IS の項目が「合格 (M14 の線に足す条件)」を持つときは、両方を満たす。
9. 記録: 旗の `evidence_source=file:data/eval/replay/…/report.json`、`judge_cmd` に 1 の実行文。state は `judging`、`decide_by` は配備の 21 日後。
10. 戻し方: 旗を既定に戻す。

所要時間の目安: event_news は保存済みの評価で 1 件平均 52 秒。60 件 × 2 と A2 の 20 件で約 2 時間。

### 旗の登録の欄 (M1。IN と IS の旗はここが正)
共通: `prod_expected` は採用まで `code_default` と同じ。state は `judging` (再生や判定を待つ)、採否が決まったら `final` にするか旗を消す。`decide_by` は配備日の 21 日後を登録時に日付で書く。`evidence_source` は `file:data/eval/replay/<日付>_<旗>/report.json`、`judge_cmd` はそれを作った再生の実行文 (再生の手順 1)。下の表は違う点だけ。

| 旗 | code_default | values | 項目 | evidence_source / judge_cmd の違い |
|---|---|---|---|---|
| `EVENTNEWS_UNKNOWNS_STATED` | 0 | 0\|1 | IN-02 | 共通 |
| `EVENTNEWS_TIMELINE_BLOCK` | 0 | 0\|1 | IN-03 | 共通 |
| `EVENTNEWS_MIXED_HINT` | 0 | 0\|1 | IN-04 | 共通 |
| `EVENTNEWS_COVERAGE_REWRITE` | 1 | 0\|1 | IN-05 | `file:data/eval/coverage_rewrite_<日付>/report.json` / `manual: 本書 IN-05` |
| `SUMMARY_ANALYST_NOTE` | 1 | 0\|1 | IN-06 | `table:articles (analyst_note)` / `manual: 本書 IN-06` (利用者の判断) |
| `SYNTHESIS_CASE_EVIDENCE` | 0 | 0\|1 | IN-07 (b) | 共通 |
| `SPOTLIGHT_SUMMARY_CHARS` | 300 | 整数 | IN-08 (b) | 共通 |
| `LEDGER_PRIOR_ASOF` | 0 | 0\|1 | IN-10 | 共通 |
| `EVENTNEWS_BODY_EXCERPT` | 0 | 0\|1 | IN-11 | 共通 |
| `SUMMARIZER_RUBRIC_CANDIDATE` | 0 | 0\|v9_ttp | IS-01 | 共通 |
| `LEDGER_EXCERPT_MODE` | head | head\|select | IS-03 | 共通 |
| `EXCERPT_MODE_STEPS` | (空) | csv: triage,pir_judge,judgment,summary | IS-04 | step ごとに 1 report |
| `SUMMARY_TRIM_BOUNDARY` | (空) | csv: step 名 | IS-05 | step ごとに 1 report |
| `TITLE_SYSTEM` | 0 | 0\|1 | IS-07 | 共通 (合わせるだけの線) |
| `JUDGMENT_RUBRIC_CANDIDATE` | 0 | 0\|候補名 | IS-09 | 共通 |
| `LEDGER_RUBRIC_CANDIDATE` | 0 | 0\|empty_ok | IS-10 | 共通 |

`report.json` が無い間の判定日超過は、M1 の超過の扱いに従う。

### 既存からの移行の順
1. 台帳のファイルを入れ、IN と IS の項目を全部書く。
2. 再生の仕組みを event_news だけで動かす。A と A で流し、差が出ないことを確かめる。
3. ほかの step を足す。

### テスト
- `tests/unit/test_inducement_register.py::test_fixed_trained_input_needs_replay_evidence`、`…::test_flags_exist_in_registry`
- `tests/unit/test_replay_generation.py::test_sample_is_deterministic`、`…::test_prompt_mismatch_is_excluded`、`…::test_aborts_when_match_rate_low`、`…::test_pass_line`

### 戻し方
台帳と script は本番の動きに関わらない。revert で消える。

### この仕組みで構造的に解決する項目
IN-01〜IN-12、IS-01〜IS-12 ([inducement_steps.md](inducement_steps.md))。CT-02・CT-03・CT-07・CT-08・CT-09・CT-11 の前段。

## 誘発の一覧
| ID | 型 | step・成果物 | 影響の大きさ | 元の直し | 学習した入出力を変えるか | 再生 | 残す後段 |
|---|---|---|---|---|---|---|---|
| IN-01 | I1・I2・I8 | 食い違いの step | 教師の 74% に不在の行。131 件中 19 件 | 呼ばない | いいえ | 不要 | CT-02 |
| IN-02 | I1・I8 | 事象の不明点 | 同じ入力 60 件で 8 件が記事と矛盾 | 条件と空を書く | はい | 要る | なし |
| IN-03 | I3・I8 | 事象の新旧 | 131 件中 11 件 | 時点の表を足す | はい | 要る | CT-03 |
| IN-04 | I2 | 事象の統合 | 131 件中 10 件 (台帳を含む) | 別件の可能性を渡す | はい | 要る | CT-07 |
| IN-05 | I9・I7・I8 | 事象の書き直し | 版の 51% で全文の書き直し | 識別子では書き直さない | いいえ (未学習の入力が減る) | 保存済みの対で判定 | 識別子の関門 |
| IN-06 | I6・I8 | 記事の注記 | 切替後の注記 94 件中 40 件 | 使わない。次の教師で消す | いいえ | 不要 | CT-09 |
| IN-07 | I5 | 事象 → 台帳・総括 | 下流の誤りの 61% が上流から | 捨てている欄を保存して渡す | 保存はいいえ、渡すのははい | 渡すとき要る | CT-04 |
| IN-08 | I5・I4 | Spotlight | 131 件中 出所の誤り 4 件 | 出典の種別、要約の切り方 | 種別はいいえ、切り方ははい | 切り方は要る | CT-11 |
| IN-09 | I1・I8 | SIR の要点 | 1 件。12-25 以降の文面すべて | 当たらない記事を渡さない | いいえ (入力の件数だけ) | 不要 | 要点の関門 |
| IN-10 | I3・I1 | 台帳の結論文 | 131 件中 古い結論 2 件、矛盾 1 件 | 前回の文に時点を付ける | はい | 要る | CT-10 |
| IN-11 | I4 | 事象の本文 | 記事の 23% が切れる | 抜粋の関数 | はい | 要る | なし |
| IN-12 | I7 | 正規化 | 版の番号、国、別名 | CT-01・CT-05・CT-06 | いいえ | 不要 | 同左 |

### 文字数と件数の上限 (担当した経路)
ほかの上限は [inducement_steps.md](inducement_steps.md) の「切り詰めの台帳」にある。
| 上限 | 場所 | 失うもの | 扱い |
|---|---|---|---|
| 本文 2,600〜12,000 | `generator.body_cap` | 記事の 23% で後半 | IN-11 |
| 記事 8 本 | `PROMPT_MEMBER_CAP` | 9 本目以降の途中の経過。最初の 2 本と新しい 6 本は残る | そのまま |
| 要約 600・本文 1,800・候補 12 | `discrepancy_check` | 食い違いの後半 | IN-01 で止まる |
| 不明点 10・行 25・要点 | `v8_rows` | 上限を超えた分 | そのまま (反復の歯止め) |
| anchor 160 | `SLIM_ANCHOR_MAX_CHARS` | 引用だけ | そのまま |
| 新着 8 本 | `_MAX_NEW_SOURCES_PER_UPDATE` | 9 本目以降は次の回 | そのまま |
| 前回の抜粋 5 | `_PRIOR_EXCERPTS_MAX` | 古い証拠 | IN-10 |
| 証拠 4 件 × 120 字 | `claim_guard` | 引用の後半。試行か成功かの語 | 120 を `trim_to_boundary(…, 300)` に。IN-10 の再生に入れる |
| 意味合い 400 | `_IMPLICATION_MAX_CHARS` | 文で切る | そのまま |
| 結論 60・180・120 | `render`・`overall_inputs` | 後ろの留保 | IN-07 |
| 要約 300、前回の見通し 600 | Spotlight | 要約の 80% が切れる | IN-08 |
| 対処 300 | `briefing` | 文の途中で切れる | CT-09 |

## IN-01 食い違いが無いのに、食い違いの欄を埋めさせている
- 重大度・規模: HIGH・S　依存: CT-02 (表示)。型: I1・I2・I8
- 現状: `discrepancy_check.j2` は、食い違い (`conflict`) と「全記事が特定していない重要事項」(`absence`) を同じ欄に求める。`EVENTNEWS_CONFLICT_ROWS=0` なので `conflict` は生成の後で捨てる。残る `absence` は、表示で不明点へ移る。
- 原因: 不在を食い違いの欄に入れた設計。教師の 74% も同じ形。専用の step は 12-25 に入った (`83bb5df4`)。
- 変更:
  1. `src/eventnews/discrepancy_check.py`:
     ```python
     def should_check(selected: Sequence[MemberArticle]) -> bool:
         """conflict の行を出さない間は呼ばない。出すときも、比べる値が無ければ呼ばない。"""
         if not eventnews_conflict_rows_on() or not has_distinct_outlets(selected):
             return False
         return bool(extract_diff_candidates(selected).as_lines())
     ```
  2. `src/eventnews/runner.py` (465 行目付近) の `discrepancy_check.has_distinct_outlets(selected)` を `discrepancy_check.should_check(selected)` に替える。`check_discrepancies` の先頭も同じ。
  3. 呼ばなかったときは `eventnews_discrepancy_skipped` (理由 `rows_off`・`one_outlet`・`no_candidate`) を info で残す。
  3b. 旗は `EVENTNEWS_SPLIT_DISCREPANCY=1`・`EVENTNEWS_CONFLICT_ROWS=0` のまま。SPLIT の判定 (`llm_usage` の `discrepancy_check`) は呼び出しが無くなるので、本項目を実施するときに final にする (flags M1 の表)。
  4. 文面は変えない。旗を 1 にする日に文面も変える: 「食い違いだけを書く。同じ対象・同じ時点について、2 つの記事が両立しない値を書いているときだけ。後の記事での更新、範囲や数え方の違い、片方が触れていないことは書かない。無ければ `[]`」。`absence` は schema から外す。これは学習した入出力を変えるので再生が要る。
- 限界: 教師の 422 件中 411 件に候補があった。候補の有無では、ほとんど減らせない。今の効果は 1 行目の条件から出る。
- データの移行: v7 以前の行は CT-02 が表示で隠す。書き換えない。
- テスト (`tests/unit/test_discrepancy_check.py`): `test_step_not_called_when_rows_off`、`test_called_when_rows_on_and_candidates`、`test_not_called_for_single_outlet`
- 確認: 配備の 1 日後、`eventnews_discrepancy_check` の記録が 0 件。新しい版の `discrepancies` が空。
- 学習との関係: 呼ばないだけ。変えない。
- 戻し方: revert。
- 完了の条件: 上の確認。
- 後段: CT-02 は古い版のために残す。
- 利用者の判断: step を止めるか。推奨は止める。失うのは不明点へ移っていた「どの記事も〜していない」の行。不明点の欄は、本体が既に埋めている。
- コミット: `fix(eventnews): skip discrepancy step while conflict rows are off`

## IN-02 不明点を必ず書かせている
- 重大度・規模: HIGH・S　依存: M14 の再生。型: I1・I8
- 現状: `refine_v9_slim.j2:82` は「どの記事にも書かれていない不明点」を最大 10 件求める。空でよいとは書いていない。但し書きの欄には「無ければ `[]`」がある。
- 原因: 書かれていないことは、いくらでも作れる。教師は 850 件中 849 件で埋めた。同じ入力の評価 60 件で、記事に答えがある不明点が 8 件あった。
- 変更:
  1. 旗 `EVENTNEWS_UNKNOWNS_STATED` (0/1、既定 0)。`build_prompt` が `unknowns_stated` として渡す。
  2. 82 行目を分ける。1 のとき: 「**unknowns**: 記事が『不明』『未公表』『調査中』『確認できていない』と書いている点だけ。ほかの記事に答えがあれば書かない。最大 5 件。無ければ `[]`。日本への影響など、記事が触れていない問いを足さない。」
  3. JSON の例の行も 1 のときは `"unknowns": []` にする。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_prompt_v9.py`): `test_unknowns_text_unchanged_when_flag_off` (文面が 1 字も変わらない)、`test_unknowns_empty_allowed_when_flag_on`
- 学習との関係: **変える**。再生が要る。狙う型は「答えがある不明点」。
- 確認: 再生の `report.json`。空の割合も見る。空が 0% のままなら、文面では学習した癖を変えられない。旗を消し、次の教師へ回す。
- 戻し方: 旗を 0。
- 完了の条件: 合格して 1、または旗を削除。
- 後段: なし。語の一致では、答えの有無を判定できない。
- 利用者の判断: 「日本への影響は不明」の行を無くしてよいか。推奨は無くす。
- コミット: `feat(eventnews): ask only for unknowns the articles state (default off)`

## IN-03 記事の新旧を伝えていない
- 重大度・規模: HIGH・M　依存: CT-03、再生。型: I3・I8
- 現状: 各記事に時刻はある。どれが最新かの表示も、新しい記事を優先する決まりも無い。
- 並べ替えの検討:
  - 本番は出典の格、次に古い順。教師も 551 件中 507 件が古い順。
  - 教師の見出しと BLUF は、読んだ 20 件すべてで新しい状態を書いていた。モデルは古い順の入力で、最新を使うことを学んでいる。
  - 新しい順にすると、学習と違う入力になる。良くなる根拠が無い。**並び順は変えない。** 次の教師でも古い順を保つ。
  - 誤りが残るのは但し書きと行。教師でも、未確定を書く古い但し書き 49 行のうち 35 行に時点が無い。
- 原因: 事象ニュースの最初の設計 (`8ad960ed`) から、記事に時刻は付けたが、新旧をどう扱うかの決まりを文面に書いていない。古い記事の「調査中」が、今の状態と同じ重みで並ぶ。教師にも同じ形がある (見出しと BLUF は正しく、但し書きに時点が無い)。
- 変更:
  1. 旗 `EVENTNEWS_TIMELINE_BLOCK` (0/1、既定 0)。新規 `src/eventnews/timeline_block.py`:
     ```python
     MIN_SPAN = timedelta(hours=24)
     def timeline_block(selected: Sequence[MemberArticle], texts: Mapping[int, str]) -> str:
         """記事の時点の表。間隔が 24 時間未満なら空文字。"""
     ```
  2. 文面 (記事の一覧の直後、出力の指示の前):
     ```
     ## 記事の時点 (機械で作成)
     - 最も新しい記事: [4] 3月9日。最も古い記事: [1] 3月2日
     - 死者の数: [1] 3 人 (3月2日) → [4] 5 人 (3月9日)
     - 古い記事の「調査中」「未公表」は、その記事の時点の状態。新しい記事に続きがあれば、そちらを今の状態として書く。古い状態を書くときは「3月2日の時点では」と付ける。
     ```
     - 2 行目は CT-03 の `casualty_counts` で、値が動いた区分だけ。無ければ行ごと出さない。
     - 日付は日本時間。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_timeline_block.py`): `test_empty_for_short_span`、`test_newest_and_oldest_are_named`、`test_changed_count_is_listed`、`test_prompt_unchanged_when_flag_off`、`test_member_order_unchanged`
- 学習との関係: **変える** (表を足す)。再生が要る。間隔 24 時間以上の層を 45 件に増やす。
- 確認: 再生。同じ入力 60 件の評価では、古い見出しがほとんど無かった。「測れない」になる可能性が高い。そのときは入れない。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。
- 後段: CT-03 (人数と但し書きの時点)。表が合格しても残す。
- 利用者の判断: なし。
- コミット: `feat(eventnews): add deterministic timeline block for long-span items (default off)`

## IN-04 「同一事象」と言い切って渡している
- 重大度・規模: HIGH・M　依存: AN-01・AN-03 (群化)、再生。型: I2
- 現状: 記事が 2 本以上なら「同一事象を報じている複数記事」と書く (`8ad960ed` から)。群化が間違えた項目でも同じ。
- 原因: 群化の誤りを、生成の側が知る方法が無い。
- 変更:
  1. 旗 `EVENTNEWS_MIXED_HINT` (0/1、既定 0)。`src/eventnews/mixed_signal.py`:
     ```python
     GAP = timedelta(days=3)
     def may_be_mixed(selected: Sequence[MemberArticle]) -> bool:
         """隣り合う記事の時刻が 3 日以上空く。"""
     ```
  2. 当たる項目だけ、15 行目の文の後に足す: 「ただし、記事には同じ組織や同じ製品の**別の出来事**が混ざっていることがあります。発生日・被害の数・対象システムが違えば別の出来事として分け、見出しは最も新しい出来事に合わせてください。関連が書かれていなければ『関連は公表されていない』とします。」
- 効き目の限界: 読み取りで見つけた混入 3 件は、すべて間隔が 3 日以上 (4.6・7.6・16.2 日)。ただし本番の項目の 39% (642 件中 249 件) も当たる。信号としては粗い。だから分けずに、注意を足すだけにする。
- 生成の前に分ける案: 採らない。精度の低い信号で分けると、正しい続報を割る。分けるのは群化の仕事。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_mixed_signal.py`): `test_gap_of_three_days_hits`、`test_short_gap_does_not_hit`、`test_prompt_unchanged_when_flag_off`
- 学習との関係: **変える**。再生が要る。標本は当たる項目だけで 60 件。正しい続報を割る数も読む。
- 確認: 再生。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。
- 後段: CT-07 (a)。台帳の混入は AN-01・AN-03。
- 利用者の判断: なし。
- コミット: `feat(eventnews): warn about possibly mixed incidents on long gaps (default off)`

## IN-05 識別子 1 つのために全文を書き直させている
- 重大度・規模: HIGH・S　依存: CT-06 (a) (版の番号)。型: I9・I7・I8
- 現状: 重要な識別子が本文に無いと、全文を作り直す (`runner._rewrite_hints`、`ffd82efc` から)。前のモデルの版の 51% (2,176 件中 1,108 件)、今のモデルの 27 件中 10 件が書き直しだった。保存した対 400 行のうち 59% は、最初の理由がこれ。
- 害の証拠:
  - 書き直すと、400 行すべてで見出し・BLUF・要点のどこかが変わった。212 行では事実の行が減った。
  - 版の分割が `7.8-90.1` 型の表記から `90.1` を作った (例の番号は架空)。書き直しがそれを求め、実在しない版の番号が BLUF に入った (I7 と I9 の連鎖)。
  - 今の教師 850 件に書き直しの指示は 1 件も無い。
  - 全体で中身が悪くなった割合は、保存データの機械集計では分からない。
- 原因: `ffd82efc` が、識別子の抜けを全文の作り直しで埋める設計にした。1 つの値を入れるために、正しかった文も作り直され、一覧の値が誤っていてもそれを書かせる。教師には書き直しの入力が無く (850 件中 0 件)、モデルは学習していない指示に従っている。
- 変更:
  1. 旗 `EVENTNEWS_COVERAGE_REWRITE` (0/1、`code_default` 1、state judging)。0 のとき、`missing` は `eventnews_coverage_missing` に記録し、`hints` に足さない。
  2. 足りない識別子は捨てない。詳細 API に `related_identifiers` (種類・値・記事の番号) を足し、画面の本文の下に「記事に出てくるほかの識別子」として出す。モデルは通さない。
     - `src/ui/api/eventnews.py` と `public_news.py` が、読むときに `identifier_gate.build_member_catalog` から作る。`cve` と `cvss` だけ。版は出さない (分割の誤りがあるため)。
  3. ほかの理由 (写し・数値・重複) の書き直しは残す。
- 判定: 生成は要らない。`event_draft_rejects` の草稿と採用版の対から、最初の理由が識別子だけのものを `md5(item_id||version)` 順に 60 件取り、伏せて誤りの型を数える。
  - 草稿側の誤りが採用版より多くなければ、旗を 0 にする。
  - 数えるのは「識別子の抜け」以外の型。抜けは 2 の欄が受ける。
- データの移行: なし。
- テスト: `tests/unit/test_eventnews_runner_hints.py::test_missing_identifier_does_not_trigger_rewrite_when_off`、`…::test_verbatim_still_triggers_rewrite`、`tests/unit/test_eventnews_api.py::test_related_identifiers_listed`
- 学習との関係: 学習していない入力を減らす方向。再生は不要。
- 確認: 旗を 0 にした後、7 日間の書き直しの割合が半分以下。
- 戻し方: 旗を 1。
- 完了の条件: 判定済み。
- 後段: 識別子の関門はそのまま。
- 利用者の判断: 本文に識別子が無く、下の欄にだけある表示でよいか。推奨はよい。
- コミット: `feat(eventnews): list related identifiers without a rewrite` → `feat(eventnews): make coverage rewrite switchable`

## IN-06 日本の視点の注記を求めている
- 重大度・規模: MEDIUM・S　依存: CT-09。型: I6・I8
- 現状: `summarizer.j2` は「日本の CTI 担当者の視点での補足」を求める。例 3 つのうち 2 つが、本文に無い一般の助言。
- 規模: 教師の 28%。切替後の high・medium の記事 136 件で、注記は 94 件。うち 40 件は、本文に日本の語が無いのに日本に触れる。
- 注意: 「触れる」がすべて誤りとは限らない。「国内でも確認を」は助言で、事実の誤りではない。131 件の誤りに数えたのは一部だけ。
- 原因: 最初の公開版 (`b7deec8d`) の文面が、本文の要約と別に担当者の視点を求め、例でも本文に無い助言を示した。本文に材料が無い記事では、一般論で埋めるしかない。教師も同じ形で、943 件中 781 件で注記が埋まり、265 件は本文に日本の語が無いのに日本に触れる。
- 変更:
  1. 旗 `SUMMARY_ANALYST_NOTE` (0/1、`code_default` 1)。0 のとき `briefing.py` の `analyst_note_clean` を None にする。Discord・画面・公開面は、欄が無ければ出さない作りなので変えない。
  2. 文面と schema は変えない。モデルは書き続けるが、使わない。
  3. `src/ui/services/fill_rate_audit.py` の該当の行は、旗が 0 の間は対象外にする。
- データの移行: なし。過去の注記は残る。
- テスト: `tests/unit/test_briefing_fields.py::test_note_dropped_when_flag_off`、`tests/unit/test_fill_rate_audit.py::test_note_metric_skipped_when_off`
- 学習との関係: 変えない。再生は不要。
- 確認: 旗を 0 にした後の記事で、`analyst_note` が NULL。
- 戻し方: 旗を 1。
- 完了の条件: 利用者の判断が済み、旗の state が final。
- 後段: 残す判断なら CT-09 の検査が要る。使わない判断 (現在の推奨) なら、CT-09 の注記の検査と旗 `SUMMARY_NOTE_JAPAN_CHECK` は作らない。
- 利用者の判断: 注記を使い続けるか。推奨は使わない。CT-09 の推奨 (検査を付けて残す) を、この数字で改める。
- コミット: `feat(summary): allow dropping the analyst note`

## IN-07 受け渡しで、留保と日付の役割を捨てている
- 重大度・規模: HIGH・M　依存: M10 (列の登録)、DA-06、再生 (渡すとき)。型: I5
- 現状:
  - `v8_rows.to_plain_slim_draft` は、行ごとの日付・日付の役割・主体・anchor を捨てる。モデルは毎回書いている。
  - 総括のパターンの文は、題 1 行と確度だけを受け取る。証拠の文は渡らない。
- 原因: 行の形を足した変更 (`690e865a`、今の版は `83bb5df4`) が、保存の形を古いまま残し、新しい欄を変換で捨てた。総括のパターンの入力 (`4e212bad`) も、証拠の文を持たない形で作られた。後の step は、試行か成功か、いつの話かを確かめられない。総括の教師が同じ形かは未確認。
- 変更 (a) 保存 (生成は変えない):
  1. `event_item_versions` に `rows_json TEXT` (NULL 可) を足す。`pg_schema.py` と SQLite の両方。M10 の台帳に登録する。
  2. 新規 `src/eventnews/handover.py`:
     ```python
     EventStatus = Literal["confirmed", "attempted", "claimed", "suspected", "unstated"]
     class HandoverFact(BaseModel):
         model_config = ConfigDict(frozen=True, extra="forbid")
         text: str
         article_id: str
         source_tier: str            # classify_source_tier
         subject: str
         date: str
         date_role: str              # event / report / plan / ""
         status: EventStatus
         anchor: str                 # status の判定にだけ使い、保存しない (data DA-06 と同じ)
     def event_status(anchor: str, text: str) -> EventStatus: ...
     def handover_facts(draft: EventNewsDraftV9Slim, selected: Sequence[MemberArticle]) -> tuple[HandoverFact, ...]: ...
     ```
  3. `rows_json` には `anchor` を除いて保存する (`model_dump(exclude={"anchor"})`。テスト `test_rows_json_has_no_anchor`)。`event_status` は anchor と文の両方を見る。順に当て、最初に当たったものを使う。
     | 値 | 正規表現 (大文字と小文字を区別しない) |
     |---|---|
     | claimed | `主張\|犯行声明\|claim(?:s\|ed)?\b\|alleg` |
     | suspected | `可能性\|疑い\|おそれ\|恐れ\|とみられ\|may have\|suspected\|possibl` |
     | attempted | `試み\|試行\|偵察\|標的に\|attempt\|prob(?:e\|ed\|ing)\b\|scann\|targeted` |
     | confirmed | `確認\|公表\|認め\|confirm\|disclos\|acknowledg` |
     どれにも当たらなければ `unstated`。「調査した」は入れない。当局や被害組織の調査と区別できない。
  4. 消費者 (同じ変更で入れる): 事象の詳細 API の行に `date`・`date_role`・`status` を足し、画面の行の右に「試行」「主張」「疑い」の印を出す。`confirmed` と `unstated` は印なし。`fill_rate_audit.py` に `rows_json` の埋まり率を 1 行足す。
- 変更 (b) 渡す (再生の後):
  1. 旗 `SYNTHESIS_CASE_EVIDENCE` (0/1、既定 0)。`PatternCase` に `evidence_head: str = ""` を足す。台帳の支持する証拠のうち最新の 1 件を `trim_to_boundary(…, 200)` で切る。
  2. `render_patterns.j2` の事案の行の次に、値があるときだけ `  根拠の文: …` を足す。指示に「『侵入』『侵害』は、根拠の文がそう書くときだけ使う。『攻撃』『調査』『標的』なら、その語のまま書く」を足す。
- 限界: (b) は台帳の結論文の誤りを直さない。総括が気付ける材料を足すだけ。結論文が「攻撃」を「侵入」に変える誤りは、CT-04 の問いが受ける。
- データの移行: なし。古い版の `rows_json` は NULL。
- テスト (`tests/unit/test_eventnews_handover.py`): `test_probe_is_attempted`、`test_claim_wins_over_confirmed`、`test_date_role_survives`、`test_old_version_without_rows_is_accepted`。`tests/unit/test_render_patterns_prompt.py::test_prompt_unchanged_when_flag_off`
- 学習との関係: (a) は変えない。(b) は**変える**。
- 確認: (a) 配備後の新しい版で `rows_json` が 100% 埋まる。印を 30 件読み、誤りが 3 件以下。超えたら印を出さず、保存だけにする。
- 戻し方: (a) は列を残して書き込みを revert。(b) は旗。
- 完了の条件: (a) の確認。(b) は判定済み。
- 後段: CT-04。
- 利用者の判断: なし。
- コミット: `feat(eventnews): keep row dates, subjects and status` → `feat(synthesis): pass evidence text to pattern render (default off)`

## IN-08 Spotlight が出典の種別と要約の後半を失う
- 重大度・規模: MEDIUM・S　依存: IS-05、再生 (b)。型: I5・I4
- 現状: 公的機関の公式アカウントが、ホスト名だけで「SNS」に分類される。文面は SNS を未検証と扱う。候補の要約は 300 字で切れる (4,030 件中 3,224 件が 300 字超、中央値 523 字)。
- 原因: `classify_source_tier` は最初の公開版 (`b7deec8d`) から、SNS のホストを公的機関より先に調べる。300 字の切り詰めも同じ版からあり、文字数だけで決めている。教師では、公的機関の投稿を未検証と書いた出力が 286 件中 2 件。教師の要約が 300 字で切れているかは未確認。
- 変更 (a) 種別: `classify_source_tier` には、購読ソースごとの上書きがある。コードは変えない。公的機関の公式アカウントの購読ソースに `official` を設定する。対象は、有効な購読ソースのうち SNS のホストで、発行者が CERT・政府機関のもの。実施の前に一覧を作り、利用者が確かめる。
- 変更 (b) 切り方: 3 つの template の `art.summary[:300]` を `art.summary` に替え、`generator._format_candidates` の `[:300]` だけで切る。旗 `SPOTLIGHT_SUMMARY_CHARS` (整数、既定 300)。300 のときは今と同じ切り方。300 以外は `trim_to_boundary(summary, 値)`。試す値は 600。
- データの移行: (a) は設定の版として残る。
- テスト: `tests/unit/test_spotlight_generator.py::test_default_cut_is_unchanged`、`…::test_longer_cut_ends_at_sentence`、`tests/unit/test_source_basis.py::test_override_wins_over_social_host`
- 学習との関係: (a) は印の値が変わるだけで、どちらの値も学習している。(b) は**変える**。
- 確認: (a) 次の Spotlight で、対象の候補の信頼度が `official`。(b) 再生 30 件。入力が伸びるので、上限到達も見る。
- 戻し方: (a) 設定の前の版。(b) 旗を 300。
- 完了の条件: (a) は設定済み、(b) は判定済み。
- 後段: CT-11 (番号の照合)。見出しだけが別の攻撃者を書く誤りは、元の直しでは減らない。
- 利用者の判断: (a) の一覧の確認。
- コミット: `feat(spotlight): make candidate summary length configurable`

## IN-09 SIR に当たらない記事でも、要点を書かせている
- 重大度・規模: MEDIUM・S　依存: なし。型: I1・I8
- 現状: 12-25 以降の要点の文面は「SIR に当たらないとは書かない。動きが無いとも書かない」と指示する (直近 2 日の 18 件すべて)。教師も同じ。関係の薄い記事が来ると、注目点として書く。
- 原因: 前の文面は「該当しない」と書かせていた。その文が配信に出るのを避けるために変えた。記事を渡す前に落とす処理は無い。
- 変更 (`src/digest/pir_daily_focus.py`):
  1. `_filter_meaningful_matches` の後に足す。
     ```python
     def _drop_judged_out(matches: list[PirMatch], verdicts: Mapping[str, bool]) -> list[PirMatch]:
         """主題の判定で「当たらない」と決まった記事を外す。判定が無い記事は残す。"""
         return [m for m in matches if verdicts.get(m.article_id, True)]
     ```
  2. `src/storage/repo_pir.py` に `load_pir_verdicts(pir_id: str, pir_rev: str, article_ids: Sequence[str]) -> dict[str, bool]` を足す。`pir_rev` が今の版と違う判定は使わない。
  3. 残りが 0 件なら、その SIR の節を作らない (今の `if not meaningful: continue` と同じ扱い)。
- 限界: 判定は概念で照合する SIR にしか無い。判定が無い SIR では変わらない。
- データの移行: なし。
- テスト (`tests/unit/test_pir_daily_focus.py`): `test_judged_out_article_is_not_sent`、`test_unjudged_article_is_kept`、`test_stale_verdict_is_ignored`、`test_section_skipped_when_all_out`
- 学習との関係: 記事の件数が減るだけ。文面は同じ。再生は不要。
- 確認: 配備前に、直近 30 日の要点の入力で、外れる記事の数と、消える節の数を数える。外れる記事を 20 件読み、正しく外れたものが 18 件以上なら配備する。
- 戻し方: revert。
- 完了の条件: 上の確認。
- 後段: 要点の関門はそのまま。
- 利用者の判断: なし。
- コミット: `fix(focus): do not summarise articles judged outside the requirement`

## IN-10 台帳が前回の結論文に引きずられる
- 重大度・規模: MEDIUM・S　依存: IS-03・IS-10 (同じ再生に入れる)、CT-10。型: I3・I1
- 現状: 増分の文面は、前回の結論文を時点なしで先頭に置く。結論文が 5 か月前の状態のまま残る例と、法案の進展を書かない例があった。
- 原因: 「変えない」が最も楽な答えになる。前回の文がいつのものか、書いていない。
- 変更:
  1. 旗 `LEDGER_PRIOR_ASOF` (0/1、既定 0)。
  2. `ground_incremental_skeleton.j2` の `- claim: {{ prior.claim }}` を、1 のとき `- claim ({{ prior.asof }} の時点): {{ prior.claim }}` にする。`prior.asof` は、結論文が最後に変わった改訂の日付 (日本時間)。
  3. 1 のとき、抜粋の一覧の後に足す: 「前回の claim は上の時点のもの。新着ソースが状態の変化 (可決・復旧・確認・件数の更新) を書いていれば、claim に反映する。変化が無ければそのまま残す。」
  4. `claim_guard._EXCERPT_CHARS` の切り方も、1 のとき `trim_to_boundary(…, 300)` にする。
  5. 意味合いの欄を空にできるようにする変更は IS-10 が持つ。
- データの移行: なし。
- テスト (`tests/unit/test_ground_incremental_prompt.py`): `test_prompt_unchanged_when_flag_off`、`test_prior_claim_has_date_when_on`
- 学習との関係: **変える**。IS-03・IS-10 と同じ再生に入れるが、腕は分ける。
- 確認: 再生。結論文を書き換えすぎないことも見る。証拠が無い書き換えが A より 2 件以上多ければ不合格。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。
- 後段: CT-10。
- 利用者の判断: なし。
- コミット: `feat(ledger): show the date of the previous claim (default off)`

## IN-11 事象の本文を先頭だけで切る
- 重大度・規模: MEDIUM・S　依存: IS-03 の 1 つ目のコミット (`src/tools/excerpt.py`) が先、再生。型: I4
- 現状: 直近の入力で、記事 916 本のうち 208 本 (23%) が切れた。見える割合の平均は 93%。切れた後ろにあることが「不明」と書かれる。
- 原因: `02e4aed3` が本文の上限を広げたが、先頭から切る方法は残した。更新や訂正が後ろにある記事では、モデルに見えない部分ができ、切れたことも知らされない。教師の本文が同じ切り方かは未確認。
- 変更: 旗 `EVENTNEWS_BODY_EXCERPT` (0/1、既定 0)。1 のとき `generator._numbered_members` の `[:cap]` を `select_excerpt(本文, cap)` に替える。`cap` は変えない。anchor の照合に使う文 (`prompt_member_texts`) も同じ関数で作る。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_generator.py`): `test_body_cut_unchanged_when_flag_off`、`test_excerpt_keeps_late_update`、`test_anchor_text_matches_prompt`
- 学習との関係: **変える**。再生が要る。標本は、切れる記事を含む項目だけで 60 件。
- 確認: 再生。狙う型は「答えがある不明点」と「抜け」。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。
- 後段: なし。
- 利用者の判断: なし。
- コミット: `feat(eventnews): use excerpts instead of head cut (default off)`

## IN-12 正規化が事実を変える
- 重大度・規模: HIGH・S　依存: CT-01・CT-05・CT-06 が実装を持つ。型: I7
- 現状と担当:
  | 副作用 | 起きること | 実装 |
  |---|---|---|
  | 国が空なら「海外」 | 国内の被害が海外に数えられる | CT-01 (a) |
  | 別名が大文字と小文字を区別しない | 別の名前に攻撃者が付く | CT-05 (a) |
  | 版の番号の後ろを落とす、範囲を割る | 実在しない番号が、書き直しで本文に入る | CT-06 (a) と IN-05 |
  | 業種の既定値 | 本文に無い業種 | IS-11・IS-12 |
- 原因: 正規化の関数が、分からない値を既定値に寄せるか、似た値にまとめる。後の step はその値を事実として受け取る。国の「海外」は `2331e60d`、今の版の番号の正規表現は `53e2c72f` で入った。別名と業種の導入の経緯、教師が同じ副作用を含むかは未確認。
- 変更: ここでは CT-06 (a) に試験を足すだけ。`7.8-90.1` 型 (数字-数字の後ろに点。例は架空) を 1 つの版として読む。
- データの移行: なし。
- テスト: `tests/unit/test_identifier_match_versions.py::test_hyphenated_version_is_not_split` (正規表現は `src/tools/identifier_match.py` の `_VERSION_RE_V2`)
- 学習との関係: 識別子の一覧の中身が正しくなるだけ。形は同じ。
- 確認: 試験の成功。
- 戻し方: CT-06 と同じ。
- 完了の条件: CT-06 の完了。
- 利用者の判断: なし。
- コミット: CT-06 に含める。

## 3 巡目の設計 の設計との関係
| 3 巡目の設計 | 変わること |
|---|---|
| CT-02 | 残す。古い版の表示だけを受け持つ。新しい版は IN-01 で行が生まれない |
| CT-03 | 残す。IN-03 が先。並び順を変えない結論は同じで、理由を教師の実測に替えた |
| CT-07 (a) | 残す。IN-04 と IN-10 が前段 |
| CT-08 | 残す。発言者の誤りに効く元の直しは無い |
| CT-09 の注記 | IN-06 で使わない判断なら不要。日付と切り方は残す |
| CT-10 | 残す。IN-10 が前段 |
| CT-11 | 残す。IN-08 (a) が、種別の言い間違いの一部を受ける |

## 除ける誤りの見込み (131 件のうち)
見積もりであり、測定ではない。再生と 2 回目の監査で確かめる。
| 区分 | 件数 | 中身 |
|---|---|---|
| 3 巡目の設計 の見込み | 45〜50 | 変えない |
| うち元でも止まる | 19 | 食い違いの行 (IN-01) |
| 追加 | 7〜14 | 下の表 |
| 合計 | 52〜64 | |

| 追加の内訳 | 件数 | 条件 |
|---|---|---|
| 新旧 (IN-03・IN-10) | 1〜3 | 再生に合格 |
| 混入 (IN-04) | 1〜3 | 再生に合格 |
| 数と識別子 (IN-05・IN-12) | 1〜2 | なし |
| 注記 (IN-06) | 1〜2 | 利用者の判断 |
| 出所 (IN-08) | 1 | なし |
| 受け渡し (IN-07) | 1 | 再生に合格 |
| 要点 (IN-09) | 0〜1 | 判定がある SIR だけ |
| 矛盾 (IN-02・IN-10) | 1 | 再生に合格 |

- 元の直しが扱うのは合わせて 26〜33 件 (19 と 7〜14)。
- 再生にすべて落ちれば、追加は 3〜6 件に減る。
- 残る 67〜79 件の中心は、向き・主体・発言者・数の読み違い・抜け。文の意味を比べるモデルか、次の教師が要る。

## 次の教師に必ず入れること
1. 食い違い: 不在の行を入れない。空の例を半分以上にする。更新・範囲の違い・片方の省略で空を返す例を入れる。
2. 不明点: 記事が不明と書いた点だけ。空の例を 3 割以上。
3. 古い但し書き: 未確定を書く行には必ず時点を付ける (今は 49 行中 35 行に無い)。
4. 新旧: 状態が変わった項目 (停止→復旧、疑い→確認)。古い順の入力を保つ。
5. 混入: 別の出来事が混ざった入力を、分けて書いた例。「同一事象」と言い切らない文面で作る。
6. 注記: 欄を消す。残すなら、本文に日本の語が無い記事では空にする。
7. 対処: 「本文に記載なし」などの独り言を関門で落とす。
8. 要点: 当たらない記事を渡さない形で作り直す。
9. 書き直し: 指示を本番で使い続けるなら、その入力の教師を作る。使わないなら入れない。
10. 試行と成功: 「攻撃・調査」を「侵入」にしない例。
11. 再生に合格した文面 (IN-02・IN-03・IN-04・IN-07・IN-08・IN-10・IN-11) で教師を作る。
12. 組み立ての関門に、1〜6 の割合の検査を足す。
13. ATT&CK は観測した行動だけ。公表だけの脆弱性は空配列の行を十分に入れる (IS-01)。
14. intent は根拠が無ければ unknown (利用者が IS-09 の (b) を選んだ場合)。
15. 台帳と判定の入力は抜粋の関数で作った形 (`(中略)` を含む) にする (IS-03・IS-04。事象の本文は 11 の IN-11)。
16. 要約は文の境界で切った形、題は切らない (IS-05)。
17. 見出し翻訳は本番と同じ system の有無。教師は本番の組み立て関数で作り、手で system を足さない (IS-07)。
18. 台帳の欄は 0 件の行を入れる (IS-10)。
19. 学習に無い組を埋める: ACH の初回の行、render_v9 の行、判断分類の版 4 の文面 (LM-06・LM-10)、印の無い step (LM-11)。

## 作業の順
記号: D = 本番への配備、W = DB の書き込み、F = 旗か設定の変更、H = ホストで GPU を使う。D・W・F・H は利用者の承認が要る。

| 順 | 作業 | 理由 | 印 |
|---|---|---|---|
| 1 | CT-02 と IN-01 | 最も多い型が、表示と生成の両方で止まる | D |
| 2 | CT-06 (a) と IN-12 | IN-05 の前提 | D |
| 3 | IN-05 の判定 (保存済みの 60 対) と実装 | GPU が要らない | D・F |
| 4 | IN-06 | 利用者の判断だけ | D・F |
| 5 | IN-09 | 配備前の数え上げの後 | D |
| 6 | IN-07 (a)、IN-08 (a) | 生成を変えない | D・W・F |
| 7 | M14 の台帳と再生 (event_news) | 以降の前提。prod_pause (M4) が先 | H |
| 8 | IN-02 の再生 | 最もはっきりした証拠がある | H |
| 9 | IN-11、IN-03、IN-04 の再生 | IN-11 は IS-03 の抜粋の関数の後。1 つずつ。合格したものを A にして次を測る | H |
| 10 | IN-10 (IS-03・IS-10 と)、IN-08 (b)、IN-07 (b) の再生 | step を足してから | H |
| 11 | 合格した旗を 1、落ちた旗を削除 | 期日は配備の 21 日後 | D・F |
| 12 | 2 回目の監査 | 効果を測る。版を伏せて読む | なし |

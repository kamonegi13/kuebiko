# システムが誘発する誤りの除去 (M14、事象ニュース・台帳・総括・Spotlight・要点・要約)

> [全体の整合の立て直し](../README.md) の詳細設計 — 仕組みが誘う誤り（事象ニュース・台帳・総括ほか）と、誘発の除去（M14）。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約
1. 項目は 18 件 (IN-01〜IN-18)。IN-14〜IN-18 は、向き・主体・発言者・古い状態・混入の読み違いを受ける。仕組みは 1 つ (M14)。M14 は誘発の台帳・再生の手順・書き方の決まりの 3 つから成る。
2. 決まり: **生成の step は、入力が支えられないものを必須にしない。**
3. 学習した入力を変えずに直せるのは IN-01・IN-05・IN-06・IN-07 (a)・IN-08 (a)・IN-12・IN-14・IN-16 と、IN-18 の外す案。IN-15 は生成を変えない影の判定。IN-09 の後継は、実験 V08 に合格したときだけ作る。残りは旗を既定 off で入れ、再生で決める。
4. 食い違いの step は、出力の片方を捨て、もう片方を不明点へ移しているだけ。今は呼ばない (IN-01)。
5. 不明点の欄は教師 850 件のうち 849 件で埋まっている。「空でよい」を教えていない (IN-02)。
6. 新旧の取り違えは、見出しと BLUF では教師に無かった (読んだ 20 件で 0 件)。並び順は変えない (IN-03)。
7. 書き直しは、足りない識別子 1 つのために全文を作り直す。現行モデルはその指示文を学習していない (IN-05)。
8. 131 件のうち除けるのは、3 巡目の設計の分と合わせて 49〜64 件の見込み。保存済みの出力で模擬できたのは 29〜31 件、残りは判断である。
8b. 5 巡目で教師の全行 (N 枠 3,454 行) を機械で数え、型ごとに読んだ。向き・主体・国の誤りは教師に見つからない。教師が持つのは、不明点の定型、不在の行、食い違いの 23%、「同一事象」の言い切りである。
9. 向き・主体・発言者の取り違えの大半は、今の部品では直らない。常駐モデルの判定は、発言者の誤りを 1 件も拾えなかった (IN-15)。直せるのは、書き直しで生まれる分 (IN-14)、時点の表示 (IN-16)、一部の混入 (IN-18)。残りは次の教師。
10. 利用者の判断は 8 つ: IN-01、IN-02、IN-05、IN-06、IN-08 (a) の一覧、IN-14、IN-18、再生の判定に外部モデルを使う費用。

## 調べて分かったこと
標本の規則は「利用者側の文面の md5 の小さい順」。「読んだ」と書いた数以外は、全行の機械の集計である。区間は 95% (Wilson)。5 巡目で数を直した。

### A. 教師データ
| 誤りの型 | 入力に誘発があるか | 出力に型が出ているか | 正しい振る舞いの例 |
|---|---|---|---|
| 食い違いでない行 (専用の step、422 件) | ある。「不在」も同じ欄に求める | 313 件 (74%) に「どの記事も〜していない」の行 | 空は 85 件 (20%) |
| 同 (前の世代の教師 2,212 件) | 欄がある | 1,193 件 (54%) が埋まる。記事 1 本でも 928 件中 171 件 | 空は 1,019 件 (46%) |
| 不明点 (850 件、4,809 行) | ある。空の書き方が無い | 849 件が埋まる。525 件 (62%) に「日本への影響」の不明点。うち 505 件は記事に日本の語が無い。約 40% の行が定型 | 記事に答えがある不明点は、読んだ 60 行で 0 (上限 約 6%) |
| 古い事実を今の状態と書く (間隔 24 時間以上 280 件) | 記事は古い順 (551 件中 507 件) | 72 時間以上の 20 件を読み、見出しと BLUF では 0 件 | 172 件に時点か経過の言い方 |
| 時点の無い古い但し書き (850 件) | 日付は渡している | 最新の記事より 24 時間以上古い記事の未確定 69 行のうち 52 行に時点が無い。52 行を全部読み、新しい記事で古くなっていたのは 3 行 (6%)、不明 2〜3 行 | 17 行 |
| 別々の出来事を 1 つにする | 記事 2 本以上の 551 件すべてに「同一事象」。日付が 3 日以上離れた 173 件のうち 75 件を読み、4〜5 件は本当に別の出来事 | 1 つの話にした出力は 75 件で 0 (上限 約 5%) | その 4〜5 件とも書き分けていた |
| 根拠の無い注記 (943 件) | 「日本の担当者の視点」を求める | 265 件 (28%) が、本文に日本の語が無いのに日本に触れる | 空は 162 件 |
| 対処 (同) | 「本文にあるときだけ」 | 読んだ 45 件で 1 件に独り言 | 空は 514 件 |
| SIR の要点 (188 件) | 「当たらないとは書かない」と指示 | - | 示していない |

- 向き・主体と発言者・国: 事実の行 180 行 (60 件 × 3) を読み、誤りは 0 (上限 約 2%)。訳文の否定の文 60 も反転 0 (上限 約 5%)。**この型の誤りは教師から来ていない**。
- 今の関門を教師の出力に当てた。12,178 行のうち 279 行 (2.3%)、850 件のうち 96 件 (11%) が、本番なら落ちる行を持つ。多くは主語の食い違い (146 行) と指示語の主語 (129 行)。日付の軽い違反は 381 行。
- 食い違いの行 329 行のうち、読んだ 100 行の 23 行が食い違いではなかった (区間 16〜32%)。後の更新が 8、範囲や対象の違いが 15。329 行の 47% は 24 時間以上離れた記事を比べている。10 行は記事の番号が組み立てで消えた。
- 総括 47 件の傾向の文は、件数の表とすべて合う (上限 約 6%)。Spotlight で出所を書いた文 34 も誤り 0。
- 入力の切り詰め: 事象の本文は記事 1,904 本のうち 237 本 (12%)、食い違いの抜粋は 63%、Spotlight の要約は 74% が途中で切れている。教師の入力も本番と同じ切り方。
- 別の候補モデルは、食い違いの欄がある同じ入力 27 件で 1 度も埋めなかった。埋める癖は、欄だけでなく教師から来ている。
- 今のモデルの教師は 3,277 行 + 検証 177 行。前の世代の教師の組は、学習の記録の行数と重みの組から確かめた (5 巡目)。

### B. 前の版 (v7) と今の版 (v9)
- 本番の読み取り 40 件では、今の版の方が誤りが多く見えた (食い違いの行を除き 8/20 対 19/20)。間隔や記事の数で分けても差は残る。
- 同じ入力 60 件に両方の版を通した保存済みの出力がある。外部モデルの盲検は判定者 2 人で割れた (今の版 対 前の版が 42 対 18 と 25 対 29 (同点 6)、一致 39/60)。優劣は言えない。
- その判定理由を数えた。主体と発言者の誤りは前 約 15 件・今 約 10 件。関連する別件の混入は前 5 件・今 2 件。**記事に答えがある不明点は前 2 件・今 8 件**。
- 言えること: 同じ入力なら、今の版が悪いとは言えない。
- 言えないこと: 40 件の差の理由。項目の違いか、読み方の違い (盲検でない) が残る。
- モデルと文面は同時に替わった。片方だけを替えた出力は見つからない。どちらの効果かは分けられない。

### C. 誤りの伝わり方 (中以上の誤り 65 件、5 巡目で全件に広げた)
| 成果物 | 中以上の誤り | その step で生まれた | 上流から来た | 上流の中身 |
|---|---|---|---|---|
| 記事の要約 | 18 | 15 | 3 | 抽出で版の表が消えた 1、別名と機関の扱い 2 |
| 事象ニュース | 21 | 18 | 3 | 群化で別件が入った 3 |
| 台帳 | 7 | 7 | 0 | - |
| 総括・Spotlight・要点・朝のまとめ | 18 | 6 | 12 | 台帳、記事の欄、種別 |
| 本文の訳 | 1 | 1 | 0 | - |
| 合計 | 65 | 47 (72%) | 18 (28%) | |

- 台帳より下流の 18 件では、12 件 (67%) が上流から来た。4 巡目で決められなかった 1 件は、台帳が別件の記事を根拠に入れたものと分かった。
- 事象ニュースと台帳は記事の本文を読む。要約の文の誤りは伝わらない。伝わるのは欄 (国・主体・日付) だけ。
- 要約の誤り 18 件のうち 5 件の要約が、Spotlight の候補に延べ 10 回入った。番号を付けた文に、その誤りは出ていない。
- **事象の誤りのうち 4 件は、書き直しで生まれた**。草稿が残る 10 件を比べた。2 つの県の件数を 1 つの範囲にまとめた、版の番号が「同版以前」になった、別件の説明の行が消えて但し書きだけ残った、記録の件数の意味が変わった (別件の行が消えた 1 件は、群化の混入とも重なる)。
- 前の版で正しかった文が、作り直した版で誤りになった例が 3 件 (発言者・向き・割合が 1 件ずつ)。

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
7. 学習済みの欄を形から外さない。外すと、出力の上限到達や隣の欄への移動が起きる (12-27 の試し)。空にしたいときは、生成の後に機械で落とす。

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
   scripts/prod_pause.sh --max-minutes 120 --reason replay -- \
     uv run python scripts/replay_generation.py --step event_news --n 60 \
       --a "" --b "EVENTNEWS_TIMELINE_BLOCK=1" --out data/eval/replay/<日付>_<名前>
   ```
   ホストで動かす。本番のコンテナの中では動かさない。`prod_pause.sh` (host M4) ができるまでは、verification.md 3.2 の `pstop.py` の手順で代える (`docker stop` はしない)。DB は読むだけ。`--a` と `--b` は環境変数の組。
2. 標本: `md5(product_id)` の小さい順、層ごとに同じ数。事象ニュースは今の版 (v9-slim) の行と保存済みの評価 60 件を使う (直近 30 日の保存行は大半が旧版)。実験ごとの標本は verification.md のカードが正で、下の表は指定の無い場合の既定。
   | step | 層 | 数 |
   |---|---|---|
   | event_news | 記事 2〜3 本 / 4 本以上 × 間隔 24 時間未満 / 以上 | 15 × 4 = 60 |
   | article_summary | high・medium / low × 本文に日本の語がある / 無い | 25 × 4 = 100 |
   | pir_daily_focus | SIR ごとに順に 1 件 | 60 |
   | pir_spotlight | SIR ごとに順に 1 件 | 30 |
   | synthesis の描画 | 日次 25・週次 5 | 30 |
   - article_summary は `generation_inputs` に無い。記事の本文から組み立てる。
   - IS の項目の標本も verification.md のカードが正 (IS-01 は V12、IS-03 は V10、IS-07 は V16、IS-10 は V11、LM-10 の版 4 は V13)。`REPLAY_STEPS` に triage・judgment・pir_llm_judge・synthesis_analysis・event_kind・detect_claim_write・見出し翻訳を足す。`generation_inputs` に無い step は記事と状況から組み立てる。
   - 旗の組の例: IS-04 は `--b "EXCERPT_MODE_STEPS=triage"`。
3. 再現の確認: A の設定で組み立てた文面が、保存した `prompt_text` と一致する項目だけを使う。一致が 80% 未満なら中止し、原因を直す。
4. 生成: 項目ごとに A と B を続けて流す。奇数番目は B を先にする。温度と上限は本番と同じ。A をもう 1 回流した A2 も 20 件作り、同じ設定での揺れを測る。
5. 出力: `outputs.jsonl` (item_key・arm・prompt_sha256・output・elapsed_s・error)、`report.json`、`pairs.jsonl` (名前を伏せた A と B)。
6. 機械の指標: 形式の合格、上限到達、反復、出力の長さ、欄ごとの行数と空の割合、M13 の各検査の当たり、所要時間。
7. 判定の順: ①機械の指標、②利用者が小さい固定の標本を読む、③2 人の読みが割れた行だけ bridge の裁定 (上限つき。bridge の認証が通るときだけ。HO-05)。順と読み手は verification.md 2.5。裁定の費用の目安は過去の盲検 178 件で 22.72 ドル相当、上限は 1 実験 20 ドルで呼び出し側のループが止める。
   - 読む単位は誤りの型ごとの件数。どちらが好きかは聞かない。
   - 型: 食い違いでない行、答えがある不明点、古い事実、別件の混入、主体と発言者、向き、数と識別子、日付の役割、根拠の無い文、抜け。
8. 合否の線 (**定義はここ 1 か所**。verification.md と IS の項目はここを参照する):
   | 判定 | 条件 | 動作 |
   |---|---|---|
   | 合格 | 主指標が p<0.05 で改善し、カードの最低効果を満たし、守りを全て通る | 旗を既定 off で入れ、利用者の承認の後に on |
   | 不合格 | 主指標の改善が A 対 A2 の差以下、または守りに違反 | その腕を捨てる |
   | 決められない | 向きは良いが p≥0.05、または最低効果に届かない | 件数を 1 回だけ増やす (最大 2 倍)。それでも届かなければ捨て、次の教師の課題へ |
   | 測れない | A の対象が 5 件未満 | 出さない。監査で数え続ける |
   - 主指標は基準率の高い機械の指標を先に使う。読みは 1 実験 1〜2 個の指標に限る。
   - 守り (既定): ①中〜大の誤りの合計で、悪化した品目 − 改善した品目が n の 10% 未満。②型ごとの +3 件以上は不合格にせず、その行を全部読む警報とする。③形の失敗・出力上限への到達・反復が A より 2 件以上増えない。④重要事実の欠落が A より n の 5% 以上増えない (`keyfact_lib.py`)。⑤所要時間の中央値が A の 1.2 倍以下。⑥後段の関門で落ちる行の率が A より 5 ポイント以上増えない。
   - **合わせるだけの変更** (本番の入力を教師の形に戻す。IS-07) は、狙う型が無いので改善を求めず、守りとカードの線で決める。
   - 以前の線 (狙った型が半分以下で純減 5 件以上、ほかのどの型も +2 未満) は使わない。基準 8/60 では本当に半減しても 19% しか通らず、無害な変更の約 9 割が落ちる。
   - IN・IS の項目の「合格 (M14 の線に足す条件)」と verification.md のカードの線は、この表に足して両方を満たす。
9. 記録: 旗の `evidence_source=file:data/eval/replay/…/report.json`、`judge_cmd` に 1 の実行文。state は `judging`、`decide_by` は配備の 21 日後。
10. 戻し方: 旗を既定に戻す。

所要時間の目安: event_news は保存済みの評価で 1 件平均 52 秒。60 件 × 2 と A2 の 20 件で約 2 時間。1 回の停止は最大 120 分 (verification.md 3.2) なので、2 回に分ける。続きは `outputs.jsonl` の途中再開で流す。

### 旗の登録の欄 (M1。IN と IS の旗はここが正)
共通: `prod_expected` は採用まで `code_default` と同じ。state は `judging` (再生や判定を待つ)、採否が決まったら `final` にするか旗を消す。`decide_by` は配備日の 21 日後を登録時に日付で書く。`evidence_source` は `file:data/eval/replay/<日付>_<旗>/report.json`、`judge_cmd` はそれを作った再生の実行文 (再生の手順 1)。下の表は違う点だけ。

| 旗 | code_default | values | 項目 | evidence_source / judge_cmd の違い |
|---|---|---|---|---|
| `EVENTNEWS_UNKNOWNS_STATED` | 0 | 0\|gate\|1 | IN-02 | 共通 |
| `EVENTNEWS_TIMELINE_BLOCK` | 0 | 0\|1 | IN-03 | 共通 |
| `EVENTNEWS_MIXED_HINT` | 0 | 0\|1 | IN-04 | 共通 |
| `EVENTNEWS_COVERAGE_REWRITE` | 1 | 0\|1 | IN-05 | `file:data/eval/coverage_rewrite_<日付>/report.json` / `manual: 本書 IN-05` |
| `EVENTNEWS_REWRITE_MODE` | always | always\|drop_first | IN-14 | `file:data/eval/rewrite_mode_<日付>/report.json` / `manual: 本書 IN-14` |
| `EVENTNEWS_LEAD_CONSISTENCY` | 0 | 0\|shadow | IN-15 | `table:semantic_gate_decisions` / `manual: 本書 IN-15` (V20 に合格するまで 0) |
| `EVENTNEWS_SPEAKER_COLUMN` | 0 | 0\|1 | IN-17 | 共通 |
| `EVENTNEWS_ISOLATED_MEMBER` | 0 | 0\|shadow\|hint\|exclude | IN-18 | 共通 |
| `SUMMARY_ANALYST_NOTE` | 1 | 0\|1 | IN-06 | `table:articles (analyst_note)` / `manual: 本書 IN-06` (利用者の判断) |
| `SYNTHESIS_CASE_EVIDENCE` | 0 | 0\|1 | IN-07 (b) | 共通 |
| `SPOTLIGHT_SUMMARY_CHARS` | 300 | 整数 | IN-08 (b) | 共通 |
| `LEDGER_PRIOR_ASOF` | 0 | 0\|1 | IN-10 | 共通 |
| `PIR_FOCUS_JUDGE_UNJUDGED` | 0 | 0\|1 | IN-09 | 共通 (V08 が合格するまで作らない) |
| `SUMMARY_TTP_AXIS_FILTER` | 0 | 0\|shadow\|1 | IS-01 | `shadow_event:ttp_axis_filter_would_drop` / `manual: 本書 IS-01` |
| `LEDGER_IMPLICATION_GATE` | 0 | 0\|1 | IS-10 | 共通 |
| `EVENTNEWS_BODY_EXCERPT` | 0 | 0\|1 | IN-11 | 共通 |
| `SUMMARIZER_RUBRIC_CANDIDATE` | 0 | 0\|v9_ttp | IS-01 | 共通 |
| `LEDGER_EXCERPT_MODE` | head | head\|select | IS-03 | 共通 |
| `EXCERPT_MODE_STEPS` | (空) | csv: triage,pir_judge,judgment,summary | IS-04 | step ごとに 1 report |
| `SUMMARY_TRIM_BOUNDARY` | (空) | csv: step 名 | IS-05 | step ごとに 1 report |
| `TITLE_SYSTEM` | 0 | 0\|1 | IS-07 | 共通 (合わせるだけの線) |

`report.json` が無い間の判定日超過は、M1 の超過の扱いに従う。

### 既存からの移行の順
束は 4-10 の先頭 (実験より前)。3 つともリポジトリの中だけで終わる。
1. 台帳のファイルを入れ、IN と IS の項目を全部書く。
2. 再生の仕組みを event_news だけで動かす。A と A で文面を組み立て、バイトで同じことを確かめる (生成はしない。GPU は使わない)。
3. ほかの step を足す。

### テスト
- `tests/unit/test_inducement_register.py::test_fixed_trained_input_needs_replay_evidence`、`…::test_flags_exist_in_registry`
- `tests/unit/test_replay_generation.py::test_sample_is_deterministic`、`…::test_prompt_mismatch_is_excluded`、`…::test_aborts_when_match_rate_low`、`…::test_pass_line`

### 戻し方
台帳と script は本番の動きに関わらない。revert で消える。

### この仕組みで構造的に解決する項目
IN-01〜IN-18、IS-01〜IS-13 ([inducement_steps.md](inducement_steps.md))。CT-02・CT-03・CT-07・CT-09 の前段。

## 誘発の一覧
| ID | 型 | step・成果物 | 影響の大きさ | 元の直し | 学習した入出力を変えるか | 再生 | 残す後段 |
|---|---|---|---|---|---|---|---|
| IN-01 | I1・I2・I8 | 食い違いの step | 教師の 74% に不在の行。131 件中 19 件 | 呼ばない | いいえ | 不要 | CT-02 |
| IN-02 | I1・I8 | 事象の不明点 | 同じ入力 60 件で 8 件が記事と矛盾 | 条件と空を書く | はい | 要る | なし |
| IN-03 | I3・I8 | 事象の新旧 | 131 件中 11 件 | 先に決定論の日付 (CT-03)。届かないときだけ時点の表 | 決定論はいいえ、表ははい | V03。表は要る | CT-03 |
| IN-04 | I2 | 事象の統合 | 131 件中 10 件 (台帳を含む) | 別件の可能性を渡す | はい | 要る | CT-07 |
| IN-05 | I9・I7・I8 | 事象の書き直し | 版の 51% で全文の書き直し | 識別子では書き直さない | いいえ (未学習の入力が減る) | 保存済みの対で判定 | 識別子の関門 |
| IN-06 | I6・I8 | 記事の注記 | 切替後の注記 94 件中 40 件 | 使わない。次の教師で消す | いいえ | 不要 | CT-09 |
| IN-07 | I5 | 事象 → 台帳・総括 | 下流の誤りの 67% が上流から | 捨てている欄を保存して渡す | 保存はいいえ、渡すのははい | 渡すとき要る | CT-04 |
| IN-08 | I5・I4 | Spotlight | 131 件中 出所の誤り 4 件 | 出典の種別、要約の切り方 | 種別はいいえ、切り方ははい | 切り方は要る | CT-14 (題の切り方) |
| IN-09 | I1・I8 | SIR の要点 | 1 件。12-25 以降の文面すべて | 未判定の記事を既存の判定に通し、当たらないものを渡さない | いいえ (入力の件数だけ) | V08 (判定の測定) | 要点の関門 |
| IN-10 | I3・I1 | 台帳の結論文 | 131 件中 古い結論 2 件、矛盾 1 件 | 前回の文に時点を付ける | はい | 要る | CT-10 |
| IN-11 | I4 | 事象の本文 | 記事の 23% が切れる (教師は 12%) | 抜粋の関数 | はい | 要る | なし |
| IN-12 | I7 | 正規化 | 版の番号、国、別名 | CT-01・CT-05・CT-06 | いいえ | 不要 | 同左 |
| IN-13 | I8 | 台帳の証拠の極性 (S 枠) | 教師の 53% の行に支持の証拠が無い。本番の証拠の 85% が中立 | 次の教師で直す。今は CT-07 (a) の読み方で受ける | いいえ | 不要 | CT-07 |
| IN-14 | I9 | 事象の書き直し | 監査の 4 件が書き直しで生まれた | 草稿から悪い行だけ外し、書き直さない | いいえ | 不要 (保存済みの対) | IN-15 |
| IN-15 | - (読み違い) | 事象の見出し・BLUF・要点 | 131 件中 約 15 件の型のうち一部 | 自分の事実の行と矛盾しないかを問う (影) | いいえ | 不要 (問いの試験) | 次の教師 |
| IN-16 | I3 | 事象の表示 | 131 件中 11 件の型のうち一部 | 行に記事の日付を出す | いいえ | 不要 | CT-03 |
| IN-17 | - (読み違い) | 事象の行の発言者 | 131 件中 6 件 | 行に発言者の欄を足す | はい | 要る | 次の教師 |
| IN-18 | I2 | 事象の混入 | 131 件中 10 件の型のうち一部 | 孤立した記事を外すか、注意を足す | 外す案はいいえ、注意ははい | 要る | AN-01・AN-21 |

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
- 完了の条件: 上の確認。 実験カード: verification.md V18。
- 後段: CT-02 は古い版のために残す。
- 利用者の判断: step を止めるか。推奨は止める。失うのは不明点へ移っていた「どの記事も〜していない」の行。不明点の欄は、本体が既に埋めている。
- コミット: `fix(eventnews): skip discrepancy step while conflict rows are off`

## IN-02 不明点を必ず書かせている

> 12-27 の試しの結果（[pilot_result.md](pilot_result.md) の「設計への反映」）を、この節に反映してある。

- 重大度・規模: HIGH・S　依存: M14 の再生。型: I1・I8
- 現状: `refine_v9_slim.j2:82` は「どの記事にも書かれていない不明点」を最大 10 件求める。空でよいとは書いていない。但し書きの欄には「無ければ `[]`」がある。
- 原因: 書かれていないことは、いくらでも作れる。教師は 850 件中 849 件で埋めた。同じ入力の評価 60 件で、記事に答えがある不明点が 8 件あった。教師の不明点そのものは正しい (読んだ 60 行で誤り 0)。教えているのは「必ず埋める」ことと定型で、「日本への影響」は教師の 62%、本番の v7 の 73% (946 版中 689)、v9 の 27 版中 17 にある。
- 変更 (V01 に進めるのは、引用を必須にして後段の関門で落とす形だけ。正確な置換は verification.md 3.3 の実験 1a の置換 3・4):
  1. 旗 `EVENTNEWS_UNKNOWNS_STATED` (`0`|`gate`|`1`、既定 0)。`build_prompt` が `unknowns_stated` として渡す (`1` のときだけ文面と形が変わる)。
  2. `1` の文面: 82 行目を置換 4 に、JSON の例の行を置換 3 に分ける。「`anchor` にその原文を逐語で写す。最大 5 件。無ければ `[]`」。
  3. `1` の形: `EventNewsDraftV9Slim` を継ぎ、`unknowns` を `{text, anchor}` の行にする (`src/eventnews/v8_rows.py`)。件数の上限 5 は `json_schema_extra={"maxItems": 5}` で形に入れる。**文字列の `maxLength` は入れない** (09-26 に暴走を誘発した。`src/pipeline/summary.py` の注記)。
  4. `1` の関門 (`src/eventnews/v8_gate.py`): `anchor` が 12〜160 字で、原文にあり (空白と全半角をそろえて照合)、不明を示す語 (3.3 の `U`) に当たる行だけを残す。保存と表示は今までどおり `text` だけの一覧にする。
  5. `gate` の動き (下げる形): 生成は今のまま変えず、入力の本文に日本の語 (3.3 の `J`) が無いのに日本を書いた不明点の行だけを落とす。
- 進め方: 先に `maxItems` 5 が実際に効いているかを確かめ、試しと同じ 16 件を流し直す。上限到達が 0 件なら V01 の本実験へ進む。1 件でも残れば `1` は作らず、`gate` だけにする。
- 採らない (12-27 の試し): 文面だけで条件と空を書く案 (空になったのは 2/10 で、日本への言及は減らない)、機械で抜き出した箇所を渡す案 (3/10)、欄を頼まない案 (但し書きの欄が上限まで膨らむ)。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_prompt_v9.py`): `test_unknowns_text_unchanged_when_flag_off` (文面が 1 字も変わらない)、`test_unknowns_rows_need_anchor_when_flag_on`、`test_unknowns_schema_caps_items_without_max_length`。`tests/unit/test_eventnews_unknowns_gate.py`: `test_row_without_matching_anchor_is_dropped`、`test_gate_mode_drops_only_ungrounded_japan_rows`
- 学習との関係: **変える**。再生が要る。狙う型は「答えがある不明点」。
- 確認: 再生の `report.json`。空の割合も見る。生の出力と関門の後を分けて出す (試しでは、生の出力で空は 0 件だった。モデルの癖は変わらず、落とせる形になるだけ)。
- 戻し方: 旗を 0。
- 完了の条件: 合格して 1、下げて `gate`、または旗を削除。 実験カード: verification.md V01。
- 後段: 上の 4 と 5 の関門。別の記事に答えがある不明点は、語の一致では判定できないので残る。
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
  0. **先に決定論の案を測る** (V03。実装は CT-03 の `caveat_asof_hits`)。線を満たせば下の区画も旗 `EVENTNEWS_TIMELINE_BLOCK` も作らない。満たさないときだけ 1 以下を実装して再生する。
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
- 完了の条件: 判定済み。 実験カード: verification.md V03。
- 後段: CT-03 (人数と但し書きの時点)。表が合格しても残す。
- 利用者の判断: なし。
- コミット: `feat(eventnews): add deterministic timeline block for long-span items (default off)`

## IN-04 「同一事象」と言い切って渡している
- 重大度・規模: HIGH・M　依存: AN-01・AN-21、再生。型: I2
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
- 6 回目の確認 の注意: 条件を「3 日以上」から IN-18 の「孤立した記事」に替える案を V23 で比べる。3 日の条件は項目の 39% に当たり、粗い。
- 効き目の限界: 読み取りで見つけた混入 3 件は、すべて間隔が 3 日以上 (4.6・7.6・16.2 日)。ただし本番の項目の 39% (642 件中 249 件) も当たる。信号としては粗い。だから分けずに、注意を足すだけにする。
- 生成の前に分ける案: 採らない。精度の低い信号で分けると、正しい続報を割る。分けるのは群化の仕事。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_mixed_signal.py`): `test_gap_of_three_days_hits`、`test_short_gap_does_not_hit`、`test_prompt_unchanged_when_flag_off`
- 学習との関係: **変える**。再生が要る。標本は当たる項目だけで 60 件。正しい続報を割る数も読む。
- 確認: 再生。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。 実験カード: verification.md V04。
- 後段: CT-07 (a)。台帳の混入は AN-21。
- 利用者の判断: なし。
- コミット: `feat(eventnews): warn about possibly mixed incidents on long gaps (default off)`

## IN-05 識別子 1 つのために全文を書き直させている
- 重大度・規模: HIGH・S　依存: CT-06 (a) (版の番号)。型: I9・I7・I8
- 現状: 重要な識別子が本文に無いと、全文を作り直す (`runner._rewrite_hints`、`ffd82efc` から)。前のモデルの版の 51% (2,176 件中 1,108 件)、今のモデルの 27 件中 10 件が書き直しだった。保存した対 400 行のうち 59% は、最初の理由がこれ。
- 害の証拠:
  - 書き直すと、400 行すべてで見出し・BLUF・要点のどこかが変わった。212 行では事実の行が減った。
  - 版の分割が `7.8-90.1` 型の表記から `90.1` を作った (例の番号は架空)。書き直しがそれを求め、実在しない版の番号が BLUF に入った (I7 と I9 の連鎖)。
  - 今の教師 850 件に書き直しの指示は 1 件も無い。
  - 5 巡目で、草稿と採用版が両方ある 2,485 対を全部数えた。
    | 見たもの | 草稿 | 採用版 |
    |---|---|---|
    | BLUF に出典の無い数がある | 80 | 64 (61 が直り、**43 が新しく生まれた**) |
    | 裏付けの無い識別子がある | 259 | 241 |
    | 事実の行の平均 | 16.1 | 15.7 (**123 対で 4 割以上減った**) |
    | 丸写しの行の割合 (写しが理由の対) | 9.4% | 4.3% |
  - 先頭の欄を約 65 対読んだ。ほとんどは同じ質。別の事案へ話の中心が移ったもの 1、別の言語の漢字が混ざったもの 1。平均では害も益も小さい。
  - ただし、監査で見つけた事象の誤りは、草稿が残る 10 件のうち 4 件が書き直しで生まれていた。4 件の理由は、写し 3・識別子 1。**識別子の書き直しを止めるだけでは足りない**。
- 原因: `ffd82efc` が、識別子の抜けを全文の作り直しで埋める設計にした。1 つの値を入れるために、正しかった文も作り直され、一覧の値が誤っていてもそれを書かせる。教師には書き直しの入力が無く (850 件中 0 件)、モデルは学習していない指示に従っている。
- 変更:
  1. 旗 `EVENTNEWS_COVERAGE_REWRITE` (0/1、`code_default` 1、state judging)。0 のとき、`missing` は `eventnews_coverage_missing` に記録し、`hints` に足さない。
  2. 足りない識別子は捨てない。詳細 API に `related_identifiers` (種類・値・記事の番号) を足し、画面の本文の下に「記事に出てくるほかの識別子」として出す。モデルは通さない。
     - `src/ui/api/eventnews.py` と `public_news.py` が、読むときに `identifier_gate.build_member_catalog` から作る。`cve` と `cvss` だけ。版は出さない (分割の誤りがあるため)。
  3. ほかの理由 (写し・数値・重複) の書き直しは IN-14 が受ける。採用の前に比べる案 (`rewrite_loses_content` と旗 `EVENTNEWS_REWRITE_ACCEPT`) は**IN-14 に替えた**。比べる案は監査の 4 件のうち 2 件にしか当たらない見込みで、IN-14 は 4 件とも避ける。
- 判定: 生成は要らない。`event_draft_rejects` の草稿と採用版の対を伏せて読み、誤りの型を数える。標本と線は V05 が正 (今のモデルの対が 40 に達するまで判断しない。旧モデルの対は参考)。
  - 線: 書き直しで増えた誤りが、増えた正しい事実以上なら、旗を 0 にする。
  - 数えるのは「識別子の抜け」以外の型。抜けは 2 の欄が受ける。
- データの移行: なし。
- テスト: `tests/unit/test_eventnews_runner_hints.py::test_missing_identifier_does_not_trigger_rewrite_when_off`、`…::test_verbatim_still_triggers_rewrite`、`tests/unit/test_eventnews_api.py::test_related_identifiers_listed`
- 学習との関係: 学習していない入力を減らす方向。再生は不要。
- 確認: 旗を 0 にした後、7 日間の書き直しの割合が半分以下。
- 戻し方: 旗を 1。
- 完了の条件: 判定済み。 実験カード: verification.md V05。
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
- 完了の条件: 利用者の判断が済み、旗の state が final。 実験カード: verification.md V18。
- 後段: 残す判断なら CT-09 の検査が要る。使わない判断 (**採用、12-27**) なら、CT-09 の注記の検査と旗 `SUMMARY_NOTE_JAPAN_CHECK` は作らない。
- 利用者の判断: 注記を使い続けるか。推奨は使わない。CT-09 の推奨 (検査を付けて残す) を、この数字で改める。
- コミット: `feat(summary): allow dropping the analyst note`

## IN-07 受け渡しで、留保と日付の役割を捨てている
- 重大度・規模: HIGH・M　依存: M10 (列の登録)、DA-06、再生 (渡すとき)。型: I5
- 現状:
  - `v8_rows.to_plain_slim_draft` は、行ごとの日付・日付の役割・主体・anchor を捨てる。モデルは毎回書いている。
  - 総括のパターンの文は、題 1 行と確度だけを受け取る。証拠の文は渡らない。
- 原因: 行の形を足した変更 (`690e865a`、今の版は `83bb5df4`) が、保存の形を古いまま残し、新しい欄を変換で捨てた。総括のパターンの入力 (`4e212bad`) も、証拠の文を持たない形で作られた。後の step は、試行か成功か、いつの話かを確かめられない。総括の教師も同じ形 (題と確度だけ) と確かめた (5 巡目、114 行の全部)。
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
  1. 旗 `SYNTHESIS_CASE_EVIDENCE` (0/1、既定 0)。`PatternCase` に `evidence_head: str = ""` を足す。台帳の支持する証拠のうち最新の 1 件を `trim_to_boundary(…, 200)[0]` で切る (戻り値は文と省いた数の組)。
  2. `render_patterns.j2` の事案の行の次に、値があるときだけ `  根拠の文: …` を足す。指示に「『侵入』『侵害』は、根拠の文がそう書くときだけ使う。『攻撃』『調査』『標的』なら、その語のまま書く」を足す。
- 限界: (b) は台帳の結論文の誤りを直さない。総括が気付ける材料を足すだけ。結論文が「攻撃」を「侵入」に変える誤りは、CT-04 の問いが受ける。
- データの移行: なし。古い版の `rows_json` は NULL。
- テスト (`tests/unit/test_eventnews_handover.py`): `test_probe_is_attempted`、`test_claim_wins_over_confirmed`、`test_date_role_survives`、`test_old_version_without_rows_is_accepted`。`tests/unit/test_render_patterns_prompt.py::test_prompt_unchanged_when_flag_off`
- 学習との関係: (a) は変えない。(b) は**変える**。
- 確認: (a) 配備後の新しい版で `rows_json` が 100% 埋まる。印を 30 件読み、誤りが 3 件以下。超えたら印を出さず、保存だけにする。
- 戻し方: (a) は列を残して書き込みを revert。(b) は旗。
- 完了の条件: (a) の確認。(b) は判定済み。 実験カード: verification.md V06 ((b) のみ。(a) は V18)。
- 後段: CT-04。
- 利用者の判断: なし。
- コミット: `feat(eventnews): keep row dates, subjects and status` → `feat(synthesis): pass evidence text to pattern render (default off)`

## IN-08 Spotlight が出典の種別と要約の後半を失う
- 重大度・規模: MEDIUM・S　依存: IS-05、再生 (b)。型: I5・I4
- 現状: 公的機関の公式アカウントが、ホスト名だけで「SNS」に分類される。文面は SNS を未検証と扱う。候補の要約は 300 字で切れる (4,030 件中 3,224 件が 300 字超、中央値 523 字)。
- 原因: `classify_source_tier` は最初の公開版 (`b7deec8d`) から、SNS のホストを公的機関より先に調べる。300 字の切り詰めも同じ版からあり、文字数だけで決めている。教師の入力も同じ: 候補の要約 6,273 本のうち 4,623 本 (74%) が 300 字の文の途中で切れ、公的機関の公式アカウント 39 本が「SNS」と書かれている。それに触れた出力 9 件のうち約 6 件が「未検証」と書いた (5 巡目)。
- 変更 (a) 種別: `classify_source_tier` には、購読ソースごとの上書きがある。設定の保存は印 F (利用者の承認の後)。コードは変えない。公的機関の公式アカウントの購読ソースに `official` を設定する。対象は、有効な購読ソースのうち SNS のホストで、発行者が CERT・政府機関のもの。実施の前に一覧を作り、利用者が確かめる。
- 変更 (b) 切り方: 3 つの template の `art.summary[:300]` を `art.summary` に替え、`generator._format_candidates` の `[:300]` だけで切る。旗 `SPOTLIGHT_SUMMARY_CHARS` (整数、既定 300)。300 のときは今と同じ切り方。300 以外は `trim_to_boundary(summary, 値)[0]`。試す値は 600。
- データの移行: (a) は設定の版として残る。
- テスト: `tests/unit/test_spotlight_generator.py::test_default_cut_is_unchanged`、`…::test_longer_cut_ends_at_sentence`、`tests/unit/test_source_basis.py::test_override_wins_over_social_host`
- 学習との関係: (a) は印の値が変わるだけで、どちらの値も学習している。(b) は**変える**。
- 確認: (a) 次の Spotlight で、対象の候補の信頼度が `official`。(b) 再生 30 件。入力が伸びるので、上限到達も見る。
- 戻し方: (a) 設定の前の版。(b) 旗を 300。
- 完了の条件: (a) は設定済み、(b) は判定済み。 実験カード: verification.md V07 ((b) のみ)。
- 後段: 題の切り方は CT-14。番号の照合は無い (CT-11 は取り下げ)。見出しだけが別の攻撃者を書く誤りは、元の直しでは減らない。
- 利用者の判断: (a) の一覧の確認。
- コミット: `feat(spotlight): make candidate summary length configurable`

## IN-09 SIR に当たらない記事でも、要点を書かせている
- 重大度・規模: MEDIUM・S　依存: V08。型: I1・I8
- **旧案は取り下げ**: 「判定済みで当たらない記事を落とす」は何も外さない。評価器が不該当を先に落としている (898 件中、判定のある 66 件はすべて該当、832 件は未判定。12-27)。再実装しない。
- 現状: 12-25 以降の要点の文面は「SIR に当たらないとは書かない。動きが無いとも書かない」と指示する。教師も同じ。関係の薄い記事が来ると、注目点として書く。
- 原因: 前の文面は「該当しない」と書かせていた。その文が配信に出るのを避けるために変えた。対象の大半は、主題の判定を通っていない記事である。
- 変更 (V08 が線を満たしたときだけ): 旗 `PIR_FOCUS_JUDGE_UNJUDGED` (`0`|`1`、既定 0)。`src/digest/pir_daily_focus.py` の `_filter_meaningful_matches` の後で、判定の無い記事を `src/pir/llm_judge.py` の既存の判定に通して保存し、当たらないものを外す。版の違う判定は使わない。残りが 0 件ならその SIR の節を作らない。判定に失敗した記事は残す。
- データの移行: なし。
- テスト (`tests/unit/test_pir_daily_focus.py`): `test_unjudged_article_is_judged_then_dropped_when_out`、`test_judge_failure_keeps_article`、`test_stale_verdict_is_ignored`、`test_flag_off_calls_no_judge`
- 学習との関係: 要点の文面は同じで、件数が減るだけ。本番の呼び出しが 1 日 30 回弱増える (1 回約 0.9 秒)。
- 確認: V08 の線 (不該当を 70% 以上落とし、該当を落とすのが 5% 以下)。配備後 7 日の外れた件数を読む。
- 戻し方: 旗を 0。
- 完了の条件: V08 の判定。不合格なら旗もコードも作らない。実験カード: verification.md V08。
- 後段: 要点の関門はそのまま。
- 利用者の判断: なし (呼び出しが増えることは推奨どおり認められた)。
- コミット: `fix(focus): judge unjudged articles before summarising a requirement`

## IN-10 台帳が前回の結論文に引きずられる
- 重大度・規模: MEDIUM・S　依存: IS-03 (同じ再生に入れる)、CT-10。型: I3・I1
- 依存の追加: AN-21 (割当の関門) が有効になった後の更新を標本にする。有効にならなかったときは、関門が落とすはずの割当を含む更新を除いて標本にする。
- 現状: 増分の文面は、前回の結論文を時点なしで先頭に置く。結論文が 5 か月前の状態のまま残る例と、法案の進展を書かない例があった。
- 原因: 「変えない」が最も楽な答えになる。前回の文がいつのものか、書いていない。
- 変更:
  1. 旗 `LEDGER_PRIOR_ASOF` (0/1、既定 0)。
  2. `ground_incremental_skeleton.j2` の `- claim: {{ prior.claim }}` を、1 のとき `- claim ({{ prior.asof }} の時点): {{ prior.claim }}` にする。`prior.asof` は、結論文が最後に変わった改訂の日付 (日本時間)。
  3. 1 のとき、抜粋の一覧の後に足す: 「前回の claim は上の時点のもの。新着ソースが状態の変化 (可決・復旧・確認・件数の更新) を書いていれば、claim に反映する。変化が無ければそのまま残す。」
  4. `claim_guard._EXCERPT_CHARS` の切り方も、1 のとき `trim_to_boundary(…, 300)` にする。
  5. 含意を落とす処理は IS-10 が持つ (生成の後。この再生には影響しない)。
- データの移行: なし。
- テスト (`tests/unit/test_ground_incremental_prompt.py`): `test_prompt_unchanged_when_flag_off`、`test_prior_claim_has_date_when_on`
- 学習との関係: **変える**。IS-03 と同じ再生に入れるが、腕は分ける。
- 確認: 再生。結論文を書き換えすぎないことも見る。証拠が無い書き換えが A より 2 件以上多ければ不合格。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。 実験カード: verification.md V09。
- 後段: CT-10。
- 利用者の判断: なし。
- コミット: `feat(ledger): show the date of the previous claim (default off)`

## IN-11 事象の本文を先頭だけで切る
- 重大度・規模: MEDIUM・S　依存: IS-03 の 1 つ目のコミット (`src/tools/excerpt.py`) が先、再生。型: I4
- 現状: 直近の入力で、記事 916 本のうち 208 本 (23%) が切れた。見える割合の平均は 93%。切れた後ろにあることが「不明」と書かれる。
- 原因: `02e4aed3` が本文の上限を広げたが、先頭から切る方法は残した。更新や訂正が後ろにある記事では、モデルに見えない部分ができ、切れたことも知らされない。教師の本文も同じ切り方で、1,904 本のうち 237 本 (12%)、850 件のうち 120 件に切れた記事がある (5 巡目)。
- 変更: 旗 `EVENTNEWS_BODY_EXCERPT` (0/1、既定 0)。1 のとき `generator._numbered_members` の `[:cap]` を `select_excerpt(本文, cap)` に替える。`cap` は変えない。anchor の照合に使う文 (`prompt_member_texts`) も同じ関数で作る。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_generator.py`): `test_body_cut_unchanged_when_flag_off`、`test_excerpt_keeps_late_update`、`test_anchor_text_matches_prompt`
- 学習との関係: **変える**。再生が要る。標本は、切れる記事を含む項目だけで 60 件。
- 確認: 再生。狙う型は「答えがある不明点」と「抜け」。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。 実験カード: verification.md V02。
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
- 原因: 正規化の関数が、分からない値を既定値に寄せるか、似た値にまとめる。後の step はその値を事実として受け取る。国の「海外」は `2331e60d`、今の版の番号の正規表現は `53e2c72f` で入った。別名の `ELECTRUM` と業種の既定の「複数の業種」は、公開した最初の版 (`b7deec8d`) からあり、その前の経緯は公開の履歴では追えない。教師にも副作用がある: 総括の入力に、海外の事案が「日本」に入った行がある。要約の教師は、業種を書いた 300 行のうち 71 行 (24%) が「複数セクター」。
- 変更: ここでは CT-06 (a) に試験を足すだけ。`7.8-90.1` 型 (数字-数字の後ろに点。例は架空) を 1 つの版として読む。
- データの移行: なし。
- テスト: `tests/unit/test_identifier_match_versions.py::test_hyphenated_version_is_not_split` (正規表現は `src/tools/identifier_match.py` の `_VERSION_RE_V2`)
- 学習との関係: 識別子の一覧の中身が正しくなるだけ。形は同じ。
- 確認: 試験の成功。
- 戻し方: CT-06 と同じ。
- 完了の条件: CT-06 の完了。 実験カード: verification.md V18。
- 利用者の判断: なし。
- コミット: CT-06 に含める。

## IN-13 台帳の教師が、支持の証拠を「中立」と付けている
- 重大度・規模: MEDIUM・S　依存: CT-07 (a)。S 枠の次の教師。型: I8
- 現状: 台帳の教師 164 行のうち 87 行 (53%) に、支持の証拠が 1 件も無い。証拠 838 件の内訳は中立 656・支持 170・反対 12。
  - 支持の無い行を 22 行読んだ。9 行 (41%、区間 23〜61%) は、結論を直接支える文 (帰属の評価、被害の公表) を中立と付けていた。残りは本当に関係の薄い記事だった。
  - 結論文を書き換えた 148 行のうち 74 行は、支持の証拠が無いまま書き換えている。
  - 本番も同じ形: 12-13 以降の証拠 1,687 件のうち中立 1,428 (85%)・支持 252・反対 7。
- 原因: 極性の決まりが「結論を強めるか」と「前回から新しいか」を分けていない。前回と同じ内容の支持を、教師は中立にした。組み立ての関門は極性の割合を見ない。中立の割合が高い理由のうち、関係の薄い記事が混ざる分は IN-04・AN-21 の問題。
- 影響: 支持を条件にする規則 (CT-07 (a)、確度の上限) が、正しい更新も止める。
- 変更:
  1. 今の本番の生成は変えない (新しい学習はしない)。
  2. CT-07 (a) の shadow を読むとき、中立だが結論を支える証拠がある当たりを wrong に数える。線 (90%) を割ったら、条件を「新しい証拠の記事が 1 本以上あり、その記事が別件でない」に替える。
  3. 次の教師: 極性の決まりを「この文だけを読んで、結論が正しい見込みが上がるなら支持。新しいかどうかは問わない」と書く。教師の全行を付け直す。
- データの移行: なし。
- テスト: 次の組み立ての関門に `test_ach_rows_without_support_share` (支持が 0 件なのに結論を書き換えた行を一覧にし、人の確認なしで通さない)。
- 確認: 次の教師で、支持の無い行の割合と、その 30 行の読み取り。
- 戻し方: なし。
- 完了の条件: CT-07 (a) の判定と、次の教師の関門。
- 利用者の判断: なし。
- コミット: 次の教師の作業に含める。

## 読み違いの型に使う手の比較 (6 回目の確認)
対象は向き・主体、発言者、古い状態、混入の 4 つの型で、131 件中 42 件。数は保存済みの出力と判定の記録から計算した。新しい生成はしていない。

| 案 | 測った値 | 結論 |
|---|---|---|
| (a-1) 今の nli3 の問いを、事実の行と出典に当てる | 事象の行 (支持 87・支持なし 12) で AUC 0.82。正しい行の 2% を失う線で 12 件中 2 件、5% で 3 件、10% で 5 件を拾う。発言者の誤り 5〜6 件は 0 件で、支持の確率が 0.95 以上だった。台帳の結論文は AUC 0.63 | そのままでは使わない。毎日の要点 (AUC 0.94) でだけ役に立つ |
| (a-2) 見出し・BLUF・要点を、自分の事実の行と比べる | 近い問い (2 文が矛盾するか、正例 63) は、誤発火 5% で 33〜44% を拾う。紛らわしい負例では 27〜35% | 前提が短く、一番見込みがある。ただし 1 項目に約 8 問あるので、誤発火 5% では項目の約 3 割に誤りの印が付く。線は 0.5% 以下が要る → IN-15 (影だけ) |
| (b) 発言者や役割を入力・行の欄で明示 | 保存済みの出力では模擬できない。上流の被害者の欄にも誤りがある (CT-05) | 再生で決める → IN-17 |
| (c) 書き直さずに草稿を使う | 書き直しで生まれた監査の誤り 4 件を、4 件とも避ける。書き直しは 98.1% 減る | 最初に入れる → IN-14 |
| (d) 行に記事の日付を出す | 監査の 5 件で、古い行だと読み手に分かる。語の一覧は要らない | 入れる → IN-16 |
| (e) 混入の信号 | 「共通の固有名が無い」は項目の 31% に当たり粗い。「孤立した記事」は 418 件中 12 件に当たり、題を読むと 10 件が別の出来事 | 入力から外す案を試す → IN-18 |

- (a) の見積もりの根拠は既存の採点の記録である。強い読み手は、同じ形の問いの正例 30 件中 20 件を、誤り 50 件中 1 件で当てた。問いは解ける。足りないのは今のモデルの力である。
- 自由に書き直す動きは、どの案でも使わない。動きは「行を落とす」「印を付ける」「記事を外す」だけ。

## IN-14 書き直さずに、草稿から悪い行だけを外す
- 重大度・規模: HIGH・S　依存: IN-05 (識別子の一覧)。型: I9
- 現状: 写し・根拠の無い数・識別子の抜けがあると、全文を作り直す。理由が事実の行だけにあっても、見出し・BLUF・要点も作り直される。
- 原因: 書き直しの指示は全文を対象にする。今の教師にその入力は無い (IN-05)。後段には行を落とす関数 `_drop_transcribed_lines` と `_drop_unsupported_lines` があるのに、書き直しの後にしか使わない。
- 変更 (`src/eventnews/runner.py` `_generate_version`):
  1. 旗 `EVENTNEWS_REWRITE_MODE` (`always` | `drop_first`、既定 `always`)。
  2. `drop_first` のとき、`hints` があっても先に草稿へ 2 つの関数をかける。
     ```python
     MIN_ROWS_AFTER_DROP = 5
     def keep_draft(before_rows: int, after_rows: int) -> bool:
         """落とした後も 5 行以上残るか、草稿がもともと 5 行未満で 1 行も落ちていない。"""
         return after_rows >= MIN_ROWS_AFTER_DROP or after_rows == before_rows
     ```
  3. 真なら草稿を使い、LLM を呼ばない。偽なら今までどおり書き直す。
  4. 識別子の抜けだけが理由のときは、行を落とさずに草稿を使う。抜けた識別子は IN-05 の 2 の欄に出る。
  5. 記録は `_log.info("eventnews_draft_kept", item_id=…, reasons=…, dropped=…)`。書き直さないので `event_draft_rejects` には書かない。
- 模擬 (草稿と採用版の 2,485 対。写し 1,205・識別子 1,159・ほか 121):
  | 見たもの | 値 |
  |---|---|
  | 落とす行が 1 つも無い対 | 1,212 (49%)。識別子の対では 80% |
  | 残る行の平均 (草稿を使う / 採用版) | 写し 13.5 / 14.5、識別子 16.5 / 17.3 |
  | 採用版の 6 割未満に減る対 | 179 (7.2%) |
  | それでも書き直しに回る対 | 46 (1.9%) |
  | BLUF に出典の無い数 (草稿 / 採用版) | 80 / 64 |
  - 監査で「書き直しで生まれた」と決めた 4 件は、4 件とも草稿に無い。
  - 失うもの: 1 対あたり平均約 1 行と、BLUF の数の直し (差し引き 16 対、0.6%)。
  - 別の条件「採用版の 6 割を切ったら書き直す」に当たる形 (落とした後が草稿の 6 割未満) も試した。書き直しは 158 対に増え、4 件のうち 1 件を逃す。だから 5 行の線だけにする。
- 確かめていないこと: 草稿の側だけにある誤り。V19 が両方の向きを数える。
- 時間: 書き直し 1 回あたり約 47 秒が無くなる。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_rewrite_mode.py`): `test_drop_first_keeps_draft_without_second_call`、`test_falls_back_to_rewrite_below_five_rows`、`test_missing_identifier_only_keeps_all_rows`、`test_short_draft_without_drops_is_kept`、`test_always_mode_is_unchanged`
- 学習との関係: 変えない。未学習の入力が減る。
- 確認: V19。配備後 7 日で `eventnews_draft_kept` の件数と、書き直しの割合 (5% 以下)。
- 戻し方: 旗を `always`。
- 完了の条件: V19 の判定と 7 日の確認。 実験カード: verification.md V19。
- 後段: IN-15。
- 利用者の判断: 事実の行が平均 1 行減ることを受け入れるか。推奨は受け入れる。
- コミット: `feat(eventnews): keep the draft and drop only flagged rows (default off)`

## IN-15 見出しと要点が、自分の事実の行と矛盾しないかを問う (影)
- 重大度・規模: MEDIUM・S　依存: V20。`src/semantic_gates/`。型: 読み違い
- 現状: 監査の誤りの一部は、同じ項目の中で食い違っていた。事実の行は正しいのに、見出し・BLUF・要点が逆や別の数を書く。別の行どうしが逆のこともある。
- 原因: 関門は生成した文を記事の本文と比べる。生成した文どうしは比べない。
- 変更:
  1. 先に V20 の試験だけを行う。合格するまで本番には何も入れない。
  2. 合格したら `src/semantic_gates/lead_consistency.py` を足す。
     ```python
     CONSISTENT, CONFLICT, UNRELATED = "一致", "矛盾", "無関係"
     LEAD_CONSISTENCY = GateSpec(name="lead_consistency", step=Step.LEAD_CONSISTENCY_JUDGE, template=_TEMPLATE,
         input_fields=("lead", "rows"), choices=(CONSISTENT, CONFLICT, UNRELATED), positive=CONFLICT,
         mode_env="EVENTNEWS_LEAD_CONSISTENCY", on_unavailable="fail_open",
         unavailable_reason="影の記録だけ。使えないときは今の文のまま")
     MAX_ROWS = 4   # lead (見出し・BLUF・要点の 1 文) と 2 文字組の重なりが大きい順
     ```
     問いの文面は「文と事実の行を比べる。矛盾 = 誰が誰に・したか否か・試みか成功か・数が食い違う」。語の一覧は持たない。
  3. 呼ぶ場所は `src/ui/services/semantic_gates_job.py`。生成の途中では呼ばない (N と S の入れ替えを起こさないため)。`LEAD_PER_RUN = 10` 項目。`Step` は FAST、`probe_format` の一覧に足す。
  4. 動きは影の記録だけ。合格後に許すのは、要点の行を 1 つ落とすこと (残りが 2 つ以上のとき) だけ。見出しと BLUF は直さず、運用画面に印を出す。
- 見込み: 監査の項目のうち 7 件が、読めば分かる矛盾を持つ (読み手の判断)。うち 2 件は IN-14 が、2 件の但し書きは IN-16 が受ける。残るのは 3 件で、これが**上限**である。既存の近い問いの値 (27〜44%) を掛けると約 1 件。誤発火を 0.5% まで下げるとさらに減るので、0〜1 件と置く。
- 誤って落とす費用: 1 問の誤発火が 5% なら、項目の約 34% に誤りの印が付く [計算、8 問]。0.5% なら約 4%。
- 時間: 1 問 0.2〜0.4 秒 (似た問いの実測の中央値)。1 項目 8 問で約 2〜3 秒。全部の行 (約 28 問) に広げると 5〜11 秒。
- (a-1) を選ばない理由: 発言者と役割の誤りを高い確率で「支持」と答えた。問いを増やしても直らない。
- データの移行: なし。
- テスト: `tests/unit/test_semantic_gate_lead_consistency.py::test_rows_are_ranked_and_capped`、`…::test_shadow_never_changes_the_item`、`…::test_keeps_at_least_two_key_points`
- 学習との関係: 生成は変えない。S の未学習の問いなので、式は V20 で固定する。
- 確認: V20。影なら当たり 40 件を読む (`decide_by` は配備の 21 日後)。
- 戻し方: 旗を 0。
- 完了の条件: V20 の判定。不合格なら旗も作らず、次の教師に回す。 実験カード: verification.md V20。
- 後段: 次の教師 (25)。
- 利用者の判断: なし。
- コミット: `feat(semantic-gates): shadow check of lead sentences against own facts`

## IN-16 行に、出典の記事の日付を出す
- 重大度・規模: MEDIUM・S　依存: **CT-16 (出典の番号の直し)。先に直さないと誤った日付が出る**。型: I3
- 現状: 日付の違う記事から作った行が、区別なく並ぶ。古い「復旧の見込みは不明」が、新しい「復旧した」の隣に出る。
- 原因: 行は記事の番号を持ち、記事は日付を持つのに、表示が日付を使わない。
- 変更:
  1. 出典の記事の日付 (JST) が 2 日以上に分かれる項目だけ、事実・但し書き・食い違いの行の番号を `[2・12/21]` の形にする。同じ日付だけの項目は今のまま。
  2. 但し書きには今、番号も日付も出ていない。同じ部品で出す。
  3. 場所: `frontend/src/public/PublicNewsSite.tsx` の `CiteRef` に `date?: string`、`FactParagraph` と但し書き・食い違いの一覧。運用画面は `frontend/src/pages/eventnews/EventNewsDetail.tsx`。日付の関数は 1 つにする (`frontend/src/utils/citeDate.ts` の `citeDates(citations): Map<number, string>`。1 日だけなら空)。
  4. 日付が無い記事は番号だけを出す。
- 模擬: 記事が 2 本以上ある 642 件のうち、日付が分かれるのは 475 件 (74%)。監査の古い状態の 11 件のうち 5 件で、行の古さが読み手に見える。うち 3 件は CT-03 の但し書きの規則にも当たる。日付だけで分かるのは 2 件の追加。
- 見出しと BLUF: 直らない。「見出しに近い 3 行の記事が、最新の記事より 24 時間以上古い」という決定論の規則も試した。642 件中 122 件 (19%) に当たり、狙った 4 件のうち 1 件しか拾わない。**採らない**。
- 誤って落とす費用: 0 (何も落とさない)。時間: 0。
- V03 (決定論の日付付け) との関係: V03 は文の中に日付を足す。本項は表示だけで、対象は全部の行。本項を先に入れ、V03 は但し書きの文を他へ渡すとき (総括・Discord) に限る。
- データの移行: なし。静的な書き出しは次の回で変わる。
- テスト (`frontend/src/utils/citeDate.test.ts`): `returns empty when all sources share a day`、`uses JST day boundaries`、`skips sources without a date`。画面: 但し書きに番号が出る。
- 学習との関係: 変えない。
- 確認: 日付の分かれる項目 20 件で、表示の日付と記事の公開日が一致。
- 戻し方: revert。
- 完了の条件: 上の確認。 実験カード: verification.md V21。
- 後段: CT-03 の人数の規則。
- 利用者の判断: なし。
- コミット: `feat(frontend): show source dates on event rows spanning several days`

## IN-17 行ごとに、誰の発言かを書かせる
- 重大度・規模: MEDIUM・M　依存: V22。型: 読み違い (発言者・役割)
- 現状: 記事の筆者や第三者の助言が、当事者の発言になる。131 件中 6 件。被害者と攻撃者の入れ替わりもある。
- 原因: 行は `subject` を持つが、発言者の欄が無い。モデルは文の主語に当事者を置く。教師の行 180 行に、この誤りは無かった。教師の癖ではなく、読み違いである。
- 変更: 旗 `EVENTNEWS_SPEAKER_COLUMN` (0/1、既定 0)。`src/eventnews/generator.py` の文面と出力の形に欄を 1 つ足す。
  1. 事実の行に `speaker` を足す。値は「記事」か、`anchor` の中に書かれた名前。言えないときは「記事」。空も許す。
  2. 決定論の確認: `speaker` が「記事」以外で、その文字列が出典の記事に無ければ空にする。行は落とさない。
  3. 表示は変えない。`speaker` が「記事」なのに文が「〇〇は〜と述べた」の形なら影に記録する。
  4. 被害者と攻撃者の表は渡さない。上流の欄に誤りがあり (CT-05)、渡すと誤りを固定する。CT-05 の直しの後に別の実験とする。
- 模擬: できない (出力に欄が無い)。見込みは 0〜2 件の判断。
- 誤って落とす費用: 0 (落とさない)。時間: 1 行に数トークン。1 項目で約 2〜4 秒。
- 決定論の代わり: 発話の語を探す規則は適合率 約 2% で取り下げた (CT-08)。
- データの移行: なし。古い版は欄が無いまま。
- テスト (`tests/unit/test_eventnews_speaker_column.py`): `test_prompt_and_schema_unchanged_when_flag_off`、`test_unknown_speaker_is_blanked`、`test_row_is_never_dropped`
- 学習との関係: **変える**。再生 (V22) が要る。
- 確認: V22。
- 戻し方: 旗を 0。
- 完了の条件: V22 の判定。不合格なら旗を消し、次の教師に回す。 実験カード: verification.md V22。
- 後段: 次の教師 (5b・26)。
- 利用者の判断: なし。
- コミット: `feat(eventnews): optional speaker field per fact row (default off)`

## IN-18 ほかのどの記事とも同じ出来事でない記事を、入力から外す
- 重大度・規模: MEDIUM・S　依存: CT-16、AN-01・AN-21 (群化と台帳の割当の持ち主)、V23。型: I2
- 現状: 別の出来事の記事が 1 本入ると、1 つの話に混ざる。IN-04 の「3 日以上」の条件は項目の 39% に当たる。
- 原因: 群化は記事を 1 本ずつ足す。足した後に、その記事がほかの全部と合うかを見直さない。対の問いの答えは `event_pair_probe` に保存済みだが、生成は読まない。
- 変更:
  1. `src/eventnews/mixed_signal.py`:
     ```python
     SAME_MIN = 0.5
     def isolated_members(ids: Sequence[str], newest: str, p_same: Mapping[tuple[str, str], float]) -> tuple[str, ...]:
         """記事 3 本以上の項目で、最新の記事を除き、ほかの半分以上と対の答えがあり、
         そのどれとも P(同一)+P(包含) が 0.5 未満の記事。全部が孤立なら空を返す。"""
     ```
     `p_same` は `event_pair_probe` (今の群化が使う `question_version`) から読む。新しい問いはしない。
  2. 旗 `EVENTNEWS_ISOLATED_MEMBER`。`shadow` = 記録だけ。`exclude` = その記事を `select_members` の前に外す。項目の一員のままで、出典の一覧には残る。`hint` = 外さず、IN-04 の注意の文を足す。
  3. 記録 `eventnews_isolated_member` (item_id・article_id・最大の確率) を群化の見直しに渡す。
- 模擬 (対の答えが 1 つ以上ある 418 件):
  - 上の条件に当たるのは 12 件 (3%)。題だけを読むと、10 件は別の侵害・別の被害者・別の日の攻撃で、2 件は同じ出来事の続きだった。
  - 最新の記事も数えると当たりは増えるが、多くは正しい続報だった。だから除く。この線は同じ標本を見て決めたので、新しい項目で確かめるまで 83% は信じない。
  - 監査の事象の混入 3 件のうち 1 件に当たる。残り 2 件は当たらない (1 件は対の答えが「同一」、1 件は答えが保存されていない)。
- 固有名の一致で止める案: 採らない。共通の固有名が無い項目は 651 件中 201 件 (31%)。「両方に固有名があり重ならない」は 27 件で、題から別件に見えたのは 3〜4 件。
- 合成をやめる案 (1 つの話にしない): 採らない。当たりの 12 件でも、残りの記事だけで正しい話が書ける。
- 群化の持ち主に残すもの: 一般的な道具の名前で結ばれた記事、日ごとの攻撃の続き物、台帳への割り当て (AN-21)、まとめ記事を通した総括の混入。台帳と総括の 7 件は本項では減らない。
- 誤って落とす費用: 12 件中 2 件で、正しい記事 1 本の事実が本文から消える。出典の一覧には残る。時間: 0。
- データの移行: なし。
- テスト (`tests/unit/test_eventnews_isolated_member.py`): `test_isolated_middle_member_is_returned`、`test_newest_member_is_never_isolated`、`test_two_member_item_returns_empty`、`test_missing_probes_return_empty`、`test_all_isolated_returns_empty`、`test_excluded_member_stays_in_sources`
- 学習との関係: `exclude` は変えない (記事が 1 本減るだけ)。`hint` は**変える**。
- 確認: 影で 30 日か当たり 30 件。V23。
- 戻し方: 旗を 0。
- 完了の条件: V23 の判定。 実験カード: verification.md V23。
- 後段: AN-01・AN-21。
- 利用者の判断: 外した記事を出典の一覧に残すか。推奨は残す (関連する記事として役に立つ)。
- コミット: `feat(eventnews): detect members that match no other member (shadow)`

## 3 巡目の設計との関係
| 3 巡目の項目 | 変わること |
|---|---|
| CT-02 | 残す。古い版の表示だけを受け持つ。新しい版は IN-01 で行が生まれない |
| CT-03 | 残す。IN-03 が先。並び順を変えない結論は同じで、理由を教師の実測に替えた |
| CT-07 (a) | 残す。IN-04 と IN-10 が前段 |
| CT-08 | 5 巡目で取り下げ。発言者の誤りは、元の直しも後の検査も無い |
| CT-09 の注記 | IN-06 で使わない判断なら不要。日付と切り方は残す |
| CT-10 | 残す。IN-10 が前段 |
| CT-11 | 5 巡目で取り下げ。種別は IN-08 (a)、題の切り方は CT-14 が受ける |

## 除ける誤りの見込み (131 件のうち)
**測定ではない。** 「模擬」は、保存済みの出力に規則を当てて、狙った誤りが消えるか見えるようになることを確かめた数。規則を本番に入れた場合の数で、副作用は別に測る。「判断」は設計者の見積もり。

| 区分 | 模擬 | 判断 | 中身 |
|---|---|---|---|
| 3 巡目の設計 (CT-02) | 19 | - | 食い違いの行。IN-01 と同じ誤り |
| 3 巡目の設計 (CT-03) | 4〜5 | - | 人数と但し書きの規則 |
| 3 巡目の設計のほか | - | 14〜17 | CT-01・05・06・07・09・10・12 |
| 書き直し (IN-14) | 4 | - | 書き直しで生まれた 4 件。草稿の側の誤りは未確認 |
| 行の日付 (IN-16) | 2 | - | CT-03 と重ならない分。直るのではなく、古いと分かる |
| 孤立した記事 (IN-18) | 0〜1 | - | 当たる 1 件は IN-14 と同じ項目 |
| 矛盾の問い (IN-15) | - | 0〜1 | V20 に合格したとき |
| 発言者の欄 (IN-17) | - | 0〜2 | V22 に合格したとき |
| 新旧 (IN-03・IN-10) | - | 1〜3 | 再生に合格 |
| 混入 (IN-04) | - | 1〜3 | 再生に合格 |
| 識別子 (IN-05・IN-12) | - | 0〜1 | 書き直しの分は IN-14 へ移した |
| 注記 (IN-06) | - | 1〜2 | 利用者の判断 |
| 出所 (IN-08)・受け渡し (IN-07) | - | 2 | IN-07 は再生に合格 |
| 要点 (IN-09)・矛盾 (IN-02・IN-10) | - | 1〜2 | 判定がある SIR、再生に合格 |
| 合計 | **29〜31** | **20〜33** | **49〜64** (前回 44〜56) |

- 残る 67〜82 件の中心は、向き・主体・発言者・数の読み違い・抜け。
- 出典の番号の誤り (CT-16) は 131 件に入っていない。監査は生成時の並びで読んだため、数えていなかった。

### 新しい教師なしでは直らないもの
| 型 | 今の部品で届かない理由 |
|---|---|
| 発言者の取り違え | nli3 は 5〜6 件中 0 件。語の規則は適合率 約 2%。IN-17 だけが試す価値を持つ |
| 記事の題と要約での役割・向きの逆転 | 比べる相手の行が無い。1 記事に 1 回の生成で、書き直しも無い |
| 台帳の結論文の向き | 今の問いの AUC は 0.63。CT-04 の影は測るだけ |
| 見出しと BLUF の状態の変化 (停止 → 復旧) | 決定論の規則は 19% に当たり、4 件中 1 件しか拾わない |
| 訳文での否定の反転 | 対になる検査が無い。件数も少ない |
| 信号の弱い混入 | 対の問いが「同一」と答える。群化の問題 |

## 次の教師に必ず入れること
1. 食い違い: 不在の行を入れない。今の食い違いの行の 23% は食い違いではないので、使うなら全行を読み直す。空の例を半分以上にする。更新・範囲の違い・片方の省略で空を返す例を入れる。
2. 不明点: 記事が不明と書いた点だけ。空の例を 3 割以上。日本の語が無い記事に「日本への影響」を書かない (今は 62% の行にある)。
3. 古い但し書き: 未確定を書く行には必ず時点を付ける (今は 69 行中 52 行に無い)。
4. 新旧: 状態が変わった項目 (停止→復旧、疑い→確認)。古い順の入力を保つ。
5. 混入: 別の出来事が混ざった入力を、分けて書いた例。「同一事象」と言い切らない文面で作る。
5b. 発言者: 媒体の助言を「記事は」と書き、組織の発言と分けた例 (CT-08 の取り下げの分)。
6. 注記: 欄を消す。残すなら、本文に日本の語が無い記事では空にする。
7. 対処: 「本文に記載なし」などの独り言を関門で落とす。
8. 要点: 当たらない記事を渡さない形で作り直す。
9. 書き直し: 指示を本番で使い続けるなら、その入力の教師を作る。使わないなら入れない。
10. 試行と成功: 「攻撃・調査」を「侵入」にしない例。
11. 再生に合格した文面 (IN-02・IN-03・IN-04・IN-07・IN-08・IN-10・IN-11) で教師を作る。
12. 組み立ての関門に、1〜6 の割合の検査を足す。
12b. 本番の決定論の関門を教師の出力にも当て、落ちる行を 0 にする (今は 96 件・279 行)。日付の軽い違反 381 行も直す。
12c. 組み立てで記事の番号が消えた行 (10 行) を通さない。CTI と関係の無い行を外す。
12d. 訳文と事象の出力に、同じ語のくり返しと別の言語の漢字が無いことを検査する。
13. ATT&CK は観測した行動だけ。公表だけの脆弱性は空配列の行を十分に入れる (IS-01)。
14. intent は根拠が無ければ unknown (IS-09。04 の #46。今の指示の文はここで直す)。
15. 台帳と判定の入力は抜粋の関数で作った形 (`(中略)` を含む) にする (IS-03・IS-04。事象の本文は 11 の IN-11)。
16. 要約は文の境界で切った形、題は切らない (IS-05)。
17. 見出し翻訳は本番と同じ system の有無。教師は本番の組み立て関数で作り、手で system を足さない (IS-07)。
18. 台帳の欄は 0 件の行と、含意が空の行を入れる (IS-10)。
19. 学習に無い組を埋める: ACH の初回の行、render_v9 の行、判断分類の版 3/版 4 の統一文面 (LM-06・LM-10; V13 B4 不合格で版 3 維持のため次期教師で統一)、印の無い step (LM-11)。

12e. Spotlight: 公的機関の公式アカウントを「公的機関」と書いた入力で作る。要約は文の終わりで 600 字まで渡した形で学習する (V07 再生で現行 300 字学習モデルへ 600 字を直渡しすると選好は B=22 vs A=10 で改善する一方、`unsupported_fill` は A=25→B=27/40 で下がらず不合格となったため、次期教師で 600 字入力と記事境界の厳守を学習させる)。
12f. 総括の定性メモは、本番の今の欄の形で作る (今の形の行は 0。IS-13)。また総括パターンの `根拠の文:` 付与は V06 再生で現行 SFT の分布外となり誇張が増加 (A=8→B=14/C=13) したため、IN-07 (b) を採用する場合は `根拠の文:` 付きの入力形式で教師を作る。
12g. 台帳の証拠: 結論を直接支える文を「支持」と付ける (IN-13)。

### 読み違いの型 (6 回目の確認)
25. 検証の行 (`claim_support`) を、事象ニュースと台帳にも作る。支持しない例は、監査の型から作る: 役割の入れ替え、発言者の入れ替え、否定の反転、試みと成功、古い状態。語をほとんど変えない難しい例にする。
26. 事実の行に発言者の欄を持たせ、「記事」と組織を分ける。筆者の助言、第三者の専門家、当事者の発表が同じ記事にある例を必ず入れる (V22 再生で現行 `n21b_sft` へ未学習の `speaker` 欄を足すと 24 件中 3 件で JSON パース失敗 [143〜152s 暴走、A=0→B=3 で既定の守り③ `+3 >= 2` 違反]、有効 21 対の二重盲検 [κ=0.767] でも発言者誤りは Claude A=8→B=10・Gemini A=6→B=6・一致 A=6→B=5 で半減せず不合格となったため、旗とコードを削除し次期教師で学習させる)。
27. 見出し・BLUF・要点と、自分の事実の行の対。矛盾する対と、しない対 (V20 再生で未学習の S/N は 0.5% 誤発火時に P1=24.5%・P2=18.4%・P3=10.2%、監査 7 件全腕 0/7、`role_swap`/`attempt_vs_success` 全腕 0/8 で未達だったため、未学習プローブは作らず次期教師で直接学習させる)。
28. 記事の題と要約: 原題が「試み」「包囲」「標的」のとき、「成功」「掌握」「攻撃」にしない例。
29. 状態が変わった項目では、見出しと BLUF を最新の状態で書いた例 (4 の強化)。
30. 別の出来事の記事を 1 本混ぜた入力。関係を書かずに分けた出力 (5 の強化。V04 再生で現行 `n21b_sft` への未学習注意文追加は混在を減らせず悪化 [一致 A=4→B=7/22] したため、プロンプト注意文は不採用とし次期教師と群化側で対応)。
31. 検証の行は、監査した項目と同じ記事を使わない。評価用に型ごと 30 件以上を別に残す。

### S 枠と prompt の一致 (5 巡目、教師の全件確認から)
20. 教師の入力は本番の組み立て関数だけで作る。写した文面・作成 script 独自の定義を使わない (IS-13)。
21. 判断分類は本番の版の定義を使う。recap の行にも event_date を持つ例を入れる (今は 60 行中 0)。
22. ACH は版 7 の指示の全行で作り、初回と常設の問いの行を入れる。key_assumptions・missing_evidence・indicators が 0〜1 件の行と、implication が空の行を入れる (今は 0 行)。
23. 日本の注記・implication は、入力に日本の根拠がある行だけに書く (今は summary の注記が 884 行中 730 行で非空、implication は証拠に日本の語が無い行が 155 行中 78)。
24. ioc_verify は本番が読む版の rubric で作る。

## 作業の順
束の割り当てと順の正は [03_procedure.md](../03_procedure.md)。下の表は、項目どうしの前後だけを示す。
記号: D = 本番への配備、W = DB の書き込み、F = 旗か設定の変更、H = ホストで GPU を使う (03_procedure の印では G)。D・W・F・H は利用者の承認が要る。

| 順 | 作業 | 理由 | 印 |
|---|---|---|---|
| 1 | CT-02 と IN-01 | 最も多い型が、表示と生成の両方で止まる | D |
| 2 | CT-06 (a) と IN-12 | IN-05 の前提 | D |
| 3 | IN-05 と IN-14。V05・V19 の読みは同じ対で一度に行う | GPU が要らない。書き直しで生まれる誤りが止まる | D・F |
| 3b | CT-16 → IN-16 | 番号が直ってから日付を出す | D・W |
| 4 | IN-06 | 利用者の判断だけ | D・F |
| 5 | IN-09 (V08 を先に。合格したときだけ実装。束 4-12) | 旧案は何も外さない | H・D・F |
| 6 | IN-07 (a)、IN-08 (a) | 生成を変えない | D・W・F |
| 7 | M14 の台帳と再生 (event_news) | 以降の前提。prod_pause (M4) が先 | H |
| 7b | IN-18 を影で開始、V20 の試験 (IN-15) | 数え始めを早くする。V20 は 20 分以内 | D・F・H |
| 8 | IN-02 の再生 | 最もはっきりした証拠がある | H |
| 9 | IN-11、IN-03、IN-04 と IN-18 (V23 で一緒に)、IN-17 (V22) の再生 | IN-11 は IS-03 の抜粋の関数の後。1 つずつ。合格したものを A にして次を測る | H |
| 10 | IN-10 (IS-03 と)、IN-08 (b)、IN-07 (b) の再生 | step を足してから。台帳の実験 (IS-10 の確認を含む) は AN-21 が有効になった後の更新を標本にする | H |
| 11 | 合格した旗を 1、落ちた旗を削除 | 期日は配備の 21 日後 | D・F |
| 12 | 2 回目の監査 | 効果を測る。版を伏せて読む | なし |

# 公開内容の正しさ — 詳細設計 (3 巡目の設計)

> [全体の整合の立て直し](../README.md) の詳細設計 — 出力の中身の正しさ。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案（未承認）。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

1. 項目は 12 件 (CT-01〜CT-12) と、くり返す監査 1 件。すべて実装できる粒度で書いた。
2. M13 (内容の関門) を全体で定義した。登録簿・記録・検査器 11 個・有効化の決まりを含む。
3. 規則の候補は、12-13 以降の本番の行 (記事 4,030 行・事象 719 件・台帳 545 件) で空打ちした。結果で 2 巡目の調査 の案を直した。
4. **CT-04 の語表の案は取り下げる**。出典と向きが逆という判定は 29 件当たったが、表示して読んだ 21 件のほぼ全部が誤検知だった。問いの影の判定に替える。
5. CT-01 の国内媒体の規則は、国のある過去 2,175 行で 1,680 行に当たり、1,679 行が日本だった。空の 48 行のうち既存規則とあわせて 30 行が埋まる。
6. CT-02 の対象は、統合されていない現行の全項目で 3,295 件・7,150 行。2 巡目の調査 の「583 件・964 行」は 12-13 以降だけの数だった。
7. 2 巡目の調査 の案を直した点は 7 つある (CT-01・02・03・04・05・07・11 の「2 巡目の調査 の訂正」)。
8. 新しい表は作らない。影の記録は `shadow_events` の 1 つの event 名 `content_gate_hit` に集める。
9. 除ける誤りの見込みは 131 件中 45〜50 件。2 巡目の調査 の約 55 件から下げた。
10. 利用者の判断は 6 件: CT-01 の規則、CT-02 の非表示、CT-04 の未解決の受け入れ、CT-07 の seed の絞り込み、CT-09 の注記を残すこと、公開済み 3 件の訂正の実行。

行番号は main `e04164b4` の目安。テストの例は架空の名前と数だけを使う。

---

## M13 内容の関門 の仕様

### 目的
- 生成した文を、その材料と比べる場所を 1 つの決まりにそろえる。
- 検査器を足すときに、対象・規則・当たったときの動き・有効化の線を必ず書かせる。
- 効かない検査器が残らないようにする。

### 境界 (3 つの置き場所)
| 置き場所 | 役割 | 持ち主 |
|---|---|---|
| `src/tools/gate_register.py` `GATES` | 生成の Step × 失敗の型の表。既存の関門を含む全体の地図 | AN-13 |
| `src/content_gates/` `CHECKS` (新規) | 決定論の比較。文と材料を比べる検査器の宣言と記録 | **M13** |
| `src/semantic_gates/` `GATES` (既存) | ローカルモデルに 1 問だけ問う判定。向きや主体の取り違え | 既存。CT-04 が 1 つ足す |

- `gate_register.GATES` の値 `"module:function"` は、M13 の検査器なら `src.content_gates.…:…` を指す。
- AN-13 の G1〜G8 も `CheckSpec` で宣言し、event は `content_gate_hit` を使う。G1 と G4 は既存の event と旗のまま残す。G2・G3・G5〜G8 の `name`・旗・呼び出し位置は AN-13 が持つ (`recap_identifier`・`focus_number`・`focus_repetition`・`spotlight_number`・`ledger_identifier`・`synthesis_identifier`。旗はそれぞれ `RECAP_IDENTIFIER_CHECK` など)。

### 構成
| ファイル | 中身 |
|---|---|
| `src/content_gates/__init__.py` | 空 (docstring だけ) |
| `src/content_gates/spec.py` | `CheckSpec`・`CheckHit`・`check_mode` |
| `src/content_gates/register.py` | `CHECKS: tuple[CheckSpec, ...]` |
| `src/content_gates/record.py` | `record_hits` |
| `src/content_gates/event_supersede.py` | CT-03 |
| `src/content_gates/event_head.py` | CT-06 |
| `src/content_gates/event_speaker.py` | CT-08 |
| `src/content_gates/article_fields.py` | CT-05 (b)・CT-09・CT-12 |
| `src/content_gates/spotlight_citation.py` | CT-11 |
| `src/content_gates/ledger_escalation.py` | CT-07 (a) |
| `src/content_gates/chat_answer.py` | AN-13 の ASSISTANT_CHAT の欄 |
| `scripts/read_content_gate_hits.py` | 影の記録を読む表を作る |

### インターフェース
```python
# src/content_gates/spec.py
Mode = Literal["0", "shadow", "1"]
Action = Literal["rewrite", "drop", "prefix", "fallback", "correct", "observe"]
FailureMode = Literal["fabricated_id", "wrong_number", "unsupported", "wrong_subject",
                      "repetition", "copied", "format", "superseded", "wrong_source"]

@dataclass(frozen=True)
class CheckSpec:
    name: str                 # 例 "event_count_supersede"
    product: str              # Step の値。例 "event_news"
    fields: tuple[str, ...]   # 例 ("headline", "bluf", "key_points")
    failure: FailureMode
    compares: str             # 何と何を比べるか (1 文)
    action: Action
    mode_env: str | None      # None = 旗なし (常に有効)
    where: str                # "src.eventnews.runner:_generate_version"
    checker: str              # "src.content_gates.event_supersede:count_supersede_hits"
    lexical: str = ""         # 語の一覧を持つなら、増えない理由

@dataclass(frozen=True)
class CheckHit:
    field_name: str           # "bluf"、"caveats[2]"
    rule: str                 # "count_superseded:dead"
    before: str               # 対象の文。記録には sha256 の先頭 12 桁だけを残す
    after: str | None = None  # 直した文。落とすときは None
    detail: str = ""          # 数・版・番号だけ。文は入れない (最大 80 字)

def check_mode(spec: CheckSpec) -> Mode: ...
    # mode_env が None なら "1"。あれば M1 の flag(spec.mode_env, "shadow") (登録簿の code_default と同じ)。未知の値は "0"

# src/content_gates/record.py
EVENT = "content_gate_hit"
def record_hits(spec: CheckSpec, item_ref: str, hits: Sequence[CheckHit], *, applied: bool) -> None: ...
```
- `record_hits` は当たり 1 件につき 1 行を `_log.info(EVENT, …)` で出す。欄は `check, product, item_ref, field_name, rule, detail, detail_hash, action, mode, applied`。
- 欄の名前に `key / token / body / text / prompt / summary / title` を含めない。`shadow_event_sink` がその欄を落とすため。
- `src/ops/shadow_event_sink.py` `SHADOW_EVENT_ALLOWLIST` に `"content_gate_hit",` と `"content_gate_failed",` を足す (後者は監視 `content.gate_silent` が件数を読むため)。
- `item_ref`: 記事は `articles.id`、事象は `item_id`、台帳は `situation_id`、Spotlight は `pir_id`、チャットは空。
- 検査器は純粋な関数にする。DB・LLM・時計を読まない。現在時刻は引数で受ける。
- 呼び出し側の形はすべて同じにする。
```python
mode = check_mode(SPEC)
if mode != "0":
    hits = checker(...)
    record_hits(SPEC, item_ref, hits, applied=mode == "1")
    if mode == "1":
        value = apply(value, hits)
```
- 検査器の例外で生成を止めない。呼び出し側で `except Exception` を受け、`_log.warning("content_gate_failed", check=…, error_type=…)` を出し、元の値を使う。

### 検査器の一覧 (新規)
| name | product・欄 | 失敗の型 | 比べるもの | 動き | 旗 (コード既定) | 項目 |
|---|---|---|---|---|---|---|
| `event_count_supersede` | event_news・headline/bluf/key_points | superseded | 主張の人数と、各記事の人数・時刻 | rewrite → 行を drop | `EVENTNEWS_COUNT_SUPERSEDE` (shadow) | CT-03 |
| `event_caveat_asof` | event_news・caveats | superseded | 但し書きの出典の時刻と、最新の記事の時刻 | prefix | `EVENTNEWS_CAVEAT_ASOF` (shadow) | CT-03 |
| `event_head_unsupported` | event_news・headline/bluf/key_points | wrong_number | 数・識別子と、全記事の文 | rewrite → 文を drop・見出しは fallback | `EVENTNEWS_HEAD_CHECK` (shadow) | CT-06 |
| `event_speaker` | event_news・facts/caveats | wrong_subject | 発話の主体と、出典の文 | rewrite → 行を drop | `EVENTNEWS_SPEAKER_CHECK` (shadow) | CT-08 |
| `summary_event_date` | article_summary・event_date | wrong_number | 日付と、本文でその日付の前後 40 字 | drop | `SUMMARY_EVENT_DATE_CHECK` (shadow) | CT-09 |
| `summary_note_japan` | article_summary・analyst_note | unsupported | 「国内で起きている」の文と、本文の日本の手がかり | 文を drop | `SUMMARY_NOTE_JAPAN_CHECK` (shadow) | CT-09 (IN-06 で注記を使わないなら作らない) |
| `summary_victim_org` | article_summary・victim_orgs | unsupported | 組織名と、題・本文 | 値を drop | `SUMMARY_VICTIM_ORG_CHECK` (shadow) | CT-05 |
| `summary_title_loop` | article_summary・title_ja | repetition | 見出しの中の同じ語の 3 連続 | fallback (原題) | なし (常に有効) | CT-12 |
| `summary_omission_remark` | article_summary・summary/analyst_note | format | 括弧内の「本文に記述がない・省略した」 | 括弧を drop | なし (常に有効) | CT-12 |
| `spotlight_citation` | pir_spotlight・outlook/caveats | wrong_source | [N] の文の識別子・組織名と、候補 N の文 | correct (番号) → 番号を drop | `SPOTLIGHT_CITATION_CHECK` (shadow) | CT-11 |
| `ledger_escalation_evidence` | ledger・delta_type | unsupported | 「拡大」と、今回の新しい支持の証拠 | fallback (`no_change`/`claim_revised`) | `LEDGER_ESCALATION_EVIDENCE` (shadow) | CT-07 |

AN-13 が「要 (M13)」とした欄の仕様:
- **DIGEST_DEEP_DIVE × 丸写し**: `NotApplicable("材料が自前の要約で、記事本文を渡していない")` とする。`_point_sources` は題と要約だけを持つ。丸写しの対象になる本文が無い。
- **ASSISTANT_CHAT × 識別子・数値**: `chat_answer.py` に `def unsupported_in_answer(answer: str, tool_results: str, message: str) -> list[CheckHit]`。`find_unsupported_identifiers(answer, tool_results + "\n" + message, kinds=STRICT_KINDS)` と `fact_anchor.unsupported_numbers(answer, tool_results + "\n" + message)` を呼ぶ。`src/assistant/orchestrator.py` `chat_turn` の `_ANSWER_PROMPT` の応答の直後に置く。旗は `ASSISTANT_ANSWER_CHECK` (code_default shadow)。動きは prefix で、答えの末尾に「(ツールの結果で確認できない値: …)」を足す。
- **ASSISTANT_CHAT × 裏付けのない主張**: `NotApplicable("検証役のモデルが無いと判定できない")` とする。

### 旗の登録
`config/runtime_flags.yaml` に旗ごとに 1 項目を足す。形は次のとおり。`docs/changelog_flags.md` に 1 行ずつ足す。コードの既定が唯一の既定で、compose の行は `scripts/gen_compose_env.py` (M1) が `${NAME:-}` で作る (`compose_default` の欄は M1 で廃止)。M1 の前に入れるなら `docker-compose.yml` の `kuebiko` に `EVENTNEWS_COUNT_SUPERSEDE: ${EVENTNEWS_COUNT_SUPERSEDE:-shadow}` の形で手で足す。
```yaml
- name: EVENTNEWS_COUNT_SUPERSEDE
  code_default: 'shadow'
  prod_expected: 'shadow'
  values: 0|shadow|1
  state: shadow
  decide_by: 2027-01-31
  evidence_source: shadow_event:content_gate_hit
  judge_cmd: uv run python scripts/read_content_gate_hits.py --check event_count_supersede
  decision: 当たり 20 件か 30 日で判定。線は docs/design/coherence_1227 の M13
  doc: docs/design/coherence_1227/content.md
```
同じ形で `EVENTNEWS_CAVEAT_ASOF`、`EVENTNEWS_HEAD_CHECK`、`EVENTNEWS_SPEAKER_CHECK`、`SUMMARY_EVENT_DATE_CHECK`、`SUMMARY_NOTE_JAPAN_CHECK`、`SUMMARY_VICTIM_ORG_CHECK`、`SPOTLIGHT_CITATION_CHECK`、`LEDGER_ESCALATION_EVIDENCE`、`ASSISTANT_ANSWER_CHECK`、`CLAIM_SUPPORT_PROBE` を足す。`doc` は実際に文書を置いた場所に合わせる。

### 有効化の線
1. 当たりが 20 件に達した日か、shadow の開始から 30 日のうち、早い方で判定する。
2. `uv run python scripts/read_content_gate_hits.py --check <name> --limit 40` で表を作る。出力は `data/eval/content_gate_<name>_<日付>.csv`。
   - 引数: `--check`、`--limit` (既定 40)、`--since` (ISO)。
   - 記録の `item_ref` と `detail_hash` で本番の行を引き、対象の文と材料の該当箇所を並べる。`md5(item_ref || detail_hash)` の順に選ぶ。
   - 欄: `item_ref, field_name, rule, detail, 対象の文, 材料の該当箇所, 判定 (right/wrong/unclear), 直した後が悪いか (yes/no), メモ`。
3. 読む人は開発の担当 (Claude か Antigravity)。外部モデルに裁定させてもよい。利用者が結果を承認する。
4. 通す線:
   - drop・rewrite・fallback・correct: 当たりの 90% 以上が right。
   - prefix: 80% 以上が right。
   - どちらも「直した後が悪い」が 0 件。unclear は wrong に数える。
5. 30 日で当たりが 5 件未満なら、有効化せずに検査器と旗を消す。`CHECKS`・`runtime_flags.yaml`・compose・テストを同じ変更で消す (M11)。
6. 有効にした検査器は、14 日後に applied の行を 20 件読む。線を割ったら旗を `shadow` に戻す。
7. 監視は M3 に 1 つ足す。key `content.gate_silent`、severity `info`、条件は「旗が 0 でない検査器の対象の生成が 7 日で 100 件以上あるのに `content_gate_failed` が 10 件以上」。

### 語の一覧を持つ検査器について
| 検査器 | 一覧 | 増えない理由 | 残るもの |
|---|---|---|---|
| `event_count_supersede` | 死亡・負傷・不明・拘束の 4 種、日英 | 公的な発表が数える区分だけ。固有名詞が無い | 侵害件数・金額の更新。数え方が違うため比べない |
| `event_caveat_asof` | 「未確認・調査中」型の 12 語 | 但し書きの文型。動きが日時の前置きだけで害が小さい | 前置きが付いても、答えが出たことは分からない |
| `event_speaker` | 既存の `subject_gate._SPEECH_PREDICATES` | 既存の一覧を使う。新しい語を足さない | 出典に名前が書かれていない場合 |
| `summary_note_japan` | 「国内でも〜拡散」型の文型 1 つ | 主語 2 語と動詞 9 語の組だけ | 国内以外の一般論の作り話 |
| `summary_omission_remark` | 括弧 + 「本文・要約」 + 「無い・省略」 | モデルが自分の作業を述べる文型だけ | 括弧の外の独白は既存の `summary_meta` |

一覧に語を足したくなったら、足さずに検査器の見直しとする。当たりの取りこぼしは監査 (後述) で数える。

### 既存からの移行の順
1. `feat(content-gates): add check spec, register and shadow record` — spec・register (空)・record・許可リスト。
2. CT-12、CT-06 (版の正規表現) を入れる。旗が要らない。
3. CT-03、CT-06 (先頭欄)、CT-08、CT-09、CT-05 (b)、CT-11、CT-07 (a) を 1 つずつ shadow で入れる。
4. `test(gates): …` AN-13 の `gate_register` に M13 の検査器を書き込む。
5. 判定の後、旗ごとに 1 コミットで `1` にする。

M8 との関係: 要約の検査は、M8 の `summarize_article` ができたらその中へ移す。先に入れるときは `src/pipeline/briefing.py` の下記の場所に置く。拒否記事の経路にも同じ検査を通す。

### テスト
- `tests/unit/test_content_gate_register.py::test_checker_and_where_are_importable` — 全 `CheckSpec` の `checker` と `where` が import できる。
- `…::test_names_are_unique`
- `…::test_every_mode_env_is_in_runtime_flags`
- `…::test_lexical_checks_state_why_closed` — 正規表現の一覧を持つ検査器は `lexical` が空でない。
- `tests/unit/test_content_gate_record.py::test_event_is_allowlisted`
- `…::test_payload_has_no_sentence` — `before` に架空の文を渡し、payload の全値にその文が無い。
- `…::test_unknown_mode_is_off`

### 戻し方
- 検査器ごとに旗を `0` にして `kuebiko` を再作成する。旗の無い 2 つは revert。

### この仕組みで構造的に解決する項目
CT-03、CT-05 (b)、CT-06、CT-07 (a)、CT-08、CT-09、CT-11、CT-12、AN-13 の G2・G3・G5〜G8 と「要 (M13)」の欄。

---

## CT-01 国内企業の被害が「海外」に数えられ、傾向の文が誤る
- 誘発の除去との関係: 誘発の除去 (IN-12) が元を直す。本節は backstop として残す。(a) の実装は本節が持つ。
- 重大度・規模: HIGH・M　依存: JB-10 (拒否記事の補完。`briefing.py` :1062-1065 を持つ)
- 現状:
  - 12-25 03Z 以降の breach/incident で被害国が空の行は 48 件ある。37 件は国内の媒体の記事。
  - `src/synthesis/grounded/patterns.py:277` `_keyed_moved` は、日本でなければすべて「海外」に入れる。国が空の事案も「海外」になる。
  - 総括の文は「海外が多い」「海外が増えた」と述べる。
- 原因: 国が空であることを表す値が無い。国内の媒体という手がかりを補完の規則が使っていない。
- 2 巡目の調査 の訂正: 媒体の登録簿に新しい欄は要らない。購読ソースの `folder: news_jp` が既にある。
- 変更 (a) 国不明を分ける:
  1. `src/synthesis/grounded/patterns.py` — 定数 `REGION_UNKNOWN: Final = "国不明"` を :48 の次に足す。関数を足す。
     ```python
     def region_label(region: str, kind_label: str) -> str:
         return f"{kind_label} (国の記載なし)" if region == REGION_UNKNOWN else f"{region}の{kind_label}"
     def _region_of(case: PatternCase) -> str:
         if case.is_japan: return REGION_JAPAN
         return REGION_OVERSEAS if case.has_country else REGION_UNKNOWN
     ```
     `_keyed_moved` は `_region_of(case)` を使う。`build_patterns` :313 の並び順の第 1 の鍵を `{REGION_JAPAN: 0, REGION_OVERSEAS: 1, REGION_UNKNOWN: 2}[d[0]]` に変える。
     注意: 今の並びは「日本が先、残りは重さの順」。海外と国不明の間だけ順が変わる。
  2. `src/synthesis/grounded/pattern_case.py` — `PatternCase` に `has_country: bool = False` を足す。`make_case` で `has_country=bool(merged.countries)`。
  3. 表示を `region_label` に替える (`p.region` と `の` をつないでいる全箇所): `overall_inputs.py:179` `key_label`、`overall_inputs.py:461`、`headline_pattern.py:17`、`pattern_fallback.py:43`、`pattern_sections.py:40`、`pattern_sections.py:77`。`key_label` は `return region_label(region, KIND_LABEL[kind])`。
  4. `prompts/synthesis/render_patterns.j2:34` — `{{ p.region }}の{{ p.kind_label }}` を `{{ p.label }}` に替える。`pattern_render.py:88` の辞書に `"label": region_label(p.region, p.kind_label)` を足す。日本と海外では描画結果が 1 字も変わらない。
  5. `src/synthesis/grounded/overall_inputs.py`:
     - `WindowSnapshot` に `known_country: int = 0`。`snapshot` で `sum(c.is_japan or c.has_country for c, _, _ in cases)`。
     - `PatternLine` に `region: str = ""` を足し、:461 で `p.region` を渡す。
     - 定数 `REGION_SHARE_GAP: Final = 0.20`。関数 `def region_comparable(cur: WindowSnapshot, prev: WindowSnapshot | None) -> bool`。どちらかの `total` が 0 なら False。`abs(cur.known_country/cur.total - prev.known_country/prev.total) < REGION_SHARE_GAP` を返す。
     - `keys=` と `japan=` の `classify` に渡す前期の値を、`region_comparable` が False なら `None` にする。
     - 国不明の鍵は `keys` から外す。`PatternLine` には残す。
  6. `src/synthesis/grounded/overall_gates.py` `fallback_overall` — `inp.patterns` のうち `region != REGION_UNKNOWN` だけで最多を選ぶ。空になったら `inp.patterns` が無いときの文を使う。
  7. `overall_history.load_history` は同じ `snapshot()` を使うので変更しない。過去の期間も新しい規則で数え直される。
- 変更 (b) 国内の媒体の規則:
  1. `src/cti/ingest_relevance.py` — `def is_domestic_feed(feed_title: str) -> bool: return bool(feed_title) and feed_title in _jp_feed_names()` を足す。
  2. `src/cti/victim_country_fill.py` — `infer_victim_country` に `is_domestic_feed: bool = False` を足す。`rules` の最後に `("jp_domestic_feed", _rule_jp_domestic_feed(orgs, title, summary, is_domestic_feed))` を足す。
     ```python
     _JA_SCRIPT = re.compile(r"[\u3041-\u309f\u30a1-\u30fa\u4e00-\u9fff]")
     def _rule_jp_domestic_feed(orgs, title, summary, is_domestic) -> str | None:
         text = f"{title}\n{summary}"
         if not is_domestic or not orgs: return None
         if _has_foreign_nation(text) or _SUBSIDIARY_WORDS.search(text): return None
         return _JP if all(_JA_SCRIPT.search(o) for o in orgs) else None
     ```
     `_has_foreign_nation` (:114) と `_SUBSIDIARY_WORDS` (:73) は既存のものを使う。複数の規則が違う国を出したら空のまま、という既存の決まりを保つ。
  3. 呼び出し: `src/pipeline/briefing.py` `_fill_victim_country` に `feed_title: str` を足し、`is_domestic_feed=is_domestic_feed(feed_title)` を渡す。呼び出し元 (:1062 付近) で `article.feed_title or ""` を渡す。順は JB-10 が先。拒否記事の経路の旗は JB-10 の `DENIED_DETERMINISTIC_FILL` だけで、本節は旗を足さない。`jp_domestic_feed` は JB-10 の `DENIED_SAFE_RULES` に足さない (拒否記事の経路には効かない)。
  4. `scripts/retro_victim_country_fill.py` — `_fetch_empty_rows` の SELECT に `feed_title` を足す。`_plan` で同じ引数を渡す。`main` に `--rule` を足し、指定した規則だけを適用する。
- 空打ちの結果 (10-01〜12-24、国内の媒体、国のある breach/incident 2,175 行):
  - 規則に当たる 1,680 行のうち 1,679 行が JP (99.9%)。外れは、外国の団体の名前がカタカナで書かれた 1 行。
  - 組織名が日本語という条件を外すと 1,825 行中 1,807 行 (99.0%)。条件は残す。
  - 注意: 正解は当時のモデルが付けた国。国が空の行とは母集団が違う。
  - 空の 48 行は、既存の規則 14 行 + 新しい規則 = 30 行が埋まる。残り 18 行のうち 12 行は被害組織が無い。
- データの移行:
  1. JB-10 の配備の後に流す。先に `docker exec kuebiko python scripts/retro_victim_country_fill.py --days 14 --rule jp_domestic_feed`。
  2. 20 件を目で見る。
  3. 同じ命令に `--apply`。スクリプトが `_backup_victim_country_fill_<時刻>` を作る。
  4. 確認:
     ```sql
     SET statement_timeout='20s';
     SELECT victim_country_iso, count(*) FROM articles
      WHERE victim_country_raw = 'inferred:jp_domestic_feed' AND created_at >= now() - interval '14 days' GROUP BY 1;
     ```
     JP だけが返る。
  5. 戻す: `UPDATE articles a SET victim_country_iso=b.victim_country_iso, victim_country_raw=b.victim_country_raw FROM _backup_victim_country_fill_<時刻> b WHERE a.id=b.id;`
  6. 公開済みの総括の作り直しは「公開済みの 3 件の訂正」に書く。
- テスト:
  - `tests/unit/test_synthesis_patterns.py::test_case_without_country_is_unknown_region`
  - `…::test_unknown_region_sorts_last`
  - `…::test_overseas_requires_a_country` — :107 の既存の期待は、事案に国を足して残す。
  - `tests/unit/test_synthesis_overall_inputs.py::test_region_trend_suppressed_when_known_share_moves` — 既知の割合が 90% → 60% なら前期の値が None。
  - `tests/unit/test_synthesis_overall_gates.py::test_unknown_region_is_never_most_frequent`
  - `tests/unit/test_synthesis_pattern_render.py::test_prompt_unchanged_for_japan_and_overseas` — 変更前の描画と一致する。
  - `tests/unit/test_victim_country_fill.py::test_domestic_feed_fills_japan`、`…::test_domestic_feed_skips_foreign_nation`、`…::test_domestic_feed_skips_latin_org`、`…::test_domestic_feed_skips_subsidiary`
  - `tests/unit/test_retro_victim_country_fill.py::test_rule_option_limits_plan`
- 確認: `uv run pytest tests/unit -q -k "synthesis or victim_country"` が全件成功。配備後の最初の日次総括に「海外」と「国の記載なし」が別々に出る。
- 戻し方: (a) と (b) は別の revert。データは上の 5。
- 完了の条件: 14 日の空の行が埋まり、国が空の事案が「海外」に数えられない。
- 利用者の判断: (b) を入れるか。推奨は入れる。入れない場合は (a) だけにし、国内の被害は「国の記載なし」に出る。
- コミット: `fix(synthesis): count cases without a country as unknown, not overseas` → `feat(cti): fill victim country from domestic feeds` → `feat(scripts): limit victim country backfill by rule`

## CT-02 「媒体の食い違い」に、食い違いでない行が出る
- 誘発の除去との関係: 誘発の除去 (IN-01) が元を直す。本節は backstop として残す。IN-01 は食い違いの step を呼ばないので、新しい版には行が生まれない。本節は古い版の表示だけを受け持つ。
- 重大度・規模: HIGH・S　依存: なし (STIX とグラフは DA-14)
- 現状: 分離の経路では `EVENTNEWS_CONFLICT_ROWS=0` で行を落とす。v7 以前に作った版の行は、そのまま API から出る。読んだ見本の誤りのうち 19 件がこの型。
- 原因: `src/eventnews/discrepancy_view.py` `split_absence_rows` は v8 と v9-slim だけを扱う。旗を見ていない。
- 2 巡目の調査 の訂正: 対象は現行の全項目で 4,286 件中 3,295 件・7,150 行 (公開面は期間で絞るので、見える数はこれより少ない)。
- 変更:
  1. `src/eventnews/discrepancy_view.py` `split_absence_rows` — 版の判定の分岐を次に替える。
     ```python
     if prompt_version not in ABSENCE_BY_SOURCE_INDEX_VERSIONS:
         return (rows, unknowns) if eventnews_conflict_rows_on() else ([], unknowns)
     ```
     `from src.tools.n20_flags import eventnews_conflict_rows_on` を足す。docstring に「v7 以前は、出典 0 の行にも本物の食い違いがある。見分けられないので、旗 0 の間は全部隠す」と書く。
  2. v8 と v9-slim の扱いは変えない。
  3. 呼び出し元は `src/ui/api/eventnews.py:52` と `src/ui/api/public_news.py:610`、data DA-14 が足す `src/cti/stix/event.py` の 3 つ。本節はどれも変更しない。順はどちらが先でもよい。公開サイトの `search.json` は後者の出力から作られる。
- 表示の結果:
  - v7 以前の項目から食い違いの欄が消える。本物の食い違いも消える。
  - 出典の無い行を不明点へ移すこともしない。見分けられないため。
  - 保存データは変わらない。旗を 1 にすると元に戻る。
- データの移行: なし。
- テスト (`tests/unit/test_discrepancy_view.py`):
  - `test_leaves_legacy_versions_untouched` → `test_legacy_rows_shown_when_flag_on` に改名し、`monkeypatch.setenv("EVENTNEWS_CONFLICT_ROWS", "1")` を足す。
  - `test_legacy_rows_hidden_when_flag_off` — 出典 0 と 1 の行がどちらも消え、不明点は元のまま。
  - `test_v9_slim_unaffected_by_flag`
  - `tests/unit/test_public_news_api.py::test_legacy_discrepancies_hidden_by_default`
- 確認: 上の 2 ファイルが成功。配備後に v7 の項目の詳細 API の `discrepancies` が `[]`。公開サイトは次の毎時の書き出しで変わる。
- 戻し方: 旗を `1` にする。v8 以降の新しい生成にも効くので、v7 だけ戻すなら revert。
- 完了の条件: 公開面と運用画面のどちらにも v7 以前の食い違いの行が出ない。
- 利用者の判断: 隠すか。推奨は隠す。残す場合は欄の見出しを「媒体ごとの記載の違い (未検証)」に変える。
- コミット: `fix(eventnews): hide unverified legacy discrepancy rows while the flag is off`

## CT-03 事象ニュースが、古くなった事実を今の状態として書く
- 誘発の除去との関係: 誘発の除去 (IN-03) が元を直す。本節は backstop として残す。IN-03 は時点の表を旗つきで足す (並び順は変えない)。
- 重大度・規模: HIGH・M　依存: M13
- 現状: 後の記事で死者数が増えても、見出しと BLUF に古い数が残る。「調査中」の但し書きが、何日前の記事のものか分からない。
- 原因: `select_members` は出典の格と時刻の順に並べる。行と行の新旧を比べる処理が無い。
- 2 巡目の調査 の訂正: 記事の並び順は変えない。N 枠のモデルは今の順で学習した。並べ替えると入力の分布が変わり、学習と本番がずれる。プロンプトの先頭も変わるのでキャッシュの一致も短くなる。生成の後で扱う。並び順は、次のモデルの教師を作るときに試す。
- 変更 (新規 `src/content_gates/event_supersede.py`):
  1. 材料:
     ```python
     @dataclass(frozen=True)
     class DatedText:
         index: int            # 1 始まり。プロンプトの記事番号
         anchor_ts: datetime
         text: str             # quantities.supporting_texts と同じ文

     CountClass = Literal["dead", "injured", "missing", "detained"]
     MIN_NEWER = timedelta(hours=12)
     def casualty_counts(text: str) -> dict[CountClass, frozenset[int]]: ...
     def count_supersede_hits(draft: EventNewsDraft, sources: Sequence[DatedText]) -> list[CheckHit]: ...
     ```
  2. `casualty_counts` の規則。`N = (\d{1,3}(?:,\d{3})+|\d+)`。英語の数詞 two〜twenty は先に数字へ直す。`re.IGNORECASE`。
     | 区分 | 日本語 JA | 英語 EN |
     |---|---|---|
     | dead | `死者\|死亡\|犠牲` | `killed\|dead\|deaths?\|died` |
     | injured | `負傷\|けが` | `injured\|wounded\|injuries` |
     | missing | `行方不明` | `missing` |
     | detained | `拘束\|逮捕` | `arrested\|detained` |
     - 日本語 1: `(?:JA)[^0-9。、\n]{0,6}N\s*(?:人|名)`。**読点を除く**。除かないと「3 人が死亡し、1,200 人超が負傷」型の文で 1,200 を死者に数える (空打ちで確認)。
     - 日本語 2: `N\s*(?:人|名)(?:以上|超)?(?:が|の)?(?:JA)`
     - 英語 1: `(?<![\d.,-])N\s+(?:people |civilians |others |persons |were |have been |been |are )*(?:EN)\b`
     - 英語 2 (dead だけ): `\b(?:killed|killing|death toll[^.\n]{0,20}?)\s+(?:at least |to |of )*N\b(?!\s*(?:%|percent|km|miles|hours|days|years|,\d))`
     - 1990〜2030 と 100,000 以上は捨てる。
  3. 当たりの条件。見出し・BLUF・要点の区分 c の最大値 v について、v を含む出典のうち最も新しいものを t0 とする。c の最大値が v より大きく、`anchor_ts >= t0 + 12 時間` の出典があれば当たり。v を含む出典が無ければ判定しない。
     - 減った数は当たりにしない。訂正と数え方の違いを区別できないため。
  4. 書き直しの指示 (`hints` に足す 1 行): `「{区分} {v} 人」は {t0 の月日} 時点の数です。{t1 の月日} の記事 [{index}] は {v1} 人としています。見出し・BLUF・要点は新しい数を使い、古い数を書くときは時点を付けてください。`
  5. 書き直しても残ったとき: 要点は行を落とす。BLUF はその文を落とす。見出しは変えず `applied=False` で記録する。BLUF の文は `。` だけで分ける。
  6. 但し書き:
     ```python
     CAVEAT_AGE = timedelta(hours=24)
     _UNSETTLED = re.compile(r"未確認|確認されていない|確認できていない|公表していない|明らかにしていない|"
                             r"明らかになっていない|不明|調査中|調査を(?:続け|進め)|開示していない|特定されていない")
     _HAS_DATE = re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*日|時点")
     def caveat_asof_hits(draft: EventNewsDraft, sources: Sequence[DatedText]) -> list[CheckHit]: ...
     ```
     出典の時刻が最新の記事より 24 時間以上古く、`_UNSETTLED` に当たり、`_HAS_DATE` に当たらない但し書きが対象。`after = f"{月}月{日}日の記事の時点では、{元の文}"`。日付は日本時間。
     不明点の欄は出典の番号を持たない。対象外とする。
  7. 呼び出し: `src/eventnews/runner.py` `_generate_version`。
     - `hints = _rewrite_hints(...)` の直後に `count_supersede_hits(gate.draft, dated)`。旗 1 のときだけ `hints` に足す。
     - `gate = _drop_unsupported_lines(...)` の直後に、残った行の処理。
     - `if eventnews_split_discrepancy_on()` の直前に `caveat_asof_hits`。旗 1 なら `gate.draft` を置き換える。
     - `dated = [DatedText(i, m.anchor_ts, texts[i]) for i, m in enumerate(selected, 1)]`
     - 順: models LM-05 (`prompt_version` の定数の直し) と M8 の `record_sent` は同じ関数の別の行を変える。LM-05 → M8 → 本節の順を推奨するが、行は重ならない。書き直しの指示は M8 の送信プロンプトの記録に含まれる。
     - `_generate_version` は既に長い。3 か所の処理は `src/eventnews/content_checks.py` の `before_rewrite` と `after_rewrite` にまとめ、runner は 1 行ずつ呼ぶ。CT-06 と CT-08 も同じ 2 関数に入れる。
- 空打ちの結果 (現行 642 件、記事 2 件以上):
  - 人数: 対象になる人数を持つのは 3 件。当たり 1 件で、正しい。
  - 但し書き: v9-slim で 23 件中 4 件 (6 行)、v7 で 619 件中 63 件 (73 行)。見本 9 行はどれも、時点を付けて害が無い。
  - 人数の当たりは少ない。30 日で 5 件に届かなければ M13 の決まりで消す。
- データの移行: なし。古い版は、続報で作り直すときに新しい規則が効く。
- テスト (`tests/unit/test_content_gate_supersede.py`):
  - `test_older_death_toll_hits_when_newer_source_has_more`
  - `test_newer_source_within_12h_does_not_hit`
  - `test_lower_newer_count_does_not_hit`
  - `test_injured_count_not_read_as_deaths` — 「3 人が死亡し、40 人が負傷」で dead は 3 だけ。
  - `test_english_number_words_are_counted`
  - `test_old_unsettled_caveat_gets_date_prefix`
  - `test_caveat_with_date_is_left`
  - `tests/unit/test_eventnews_runner_content_checks.py::test_shadow_does_not_change_body`、`…::test_enforced_count_adds_rewrite_hint`、`…::test_member_order_unchanged` — プロンプトが変更前と一致する。
- 確認: テスト成功。配備後 `SELECT payload_json::jsonb->>'check', count(*) FROM shadow_events WHERE event='content_gate_hit' AND ts >= now() - interval '7 days' GROUP BY 1;` に 2 つの名前が出る。
- 戻し方: 2 つの旗を 0。
- 完了の条件: 有効化の線で判定が済み、通ったものは `1`、通らないものは消えている。
- 利用者の判断: なし (有効化の承認だけ)。
- 残るもの: 状態の変化 (「停止中」→「復旧」、「疑い」→「確認」)。文の意味の比較が要る。
- コミット: `feat(eventnews): record superseded casualty counts and undated caveats (shadow)`

## CT-04 向きや主体が逆の文が、すべての関門を通る
- 誘発の除去との関係: 誘発の除去 (IN-07 (b)) は総括に根拠の文を渡す。本節の問いは backstop として残す。
- 重大度・規模: HIGH・M　依存: なし (`src/semantic_gates/` を使う)
- 現状: 「試みた」が「侵入した」に、「否定した」が「認めた」になる型。15 件見つけた。
- 原因: 関門は語・数・識別子の有無を比べる。向きと主体は比べない。
- **2 巡目の調査 の訂正: 語の対の表 (認証の要否、悪用の有無、試みと成功など) は作らない。** 本番の行で空打ちした結果:
  | 規則 | 対象 | 当たり | 内容 |
  |---|---|---|---|
  | 認証・利用者操作・悪用の向きが、行の出典と逆 | 記事 3,178 行と事象 719 件 | 29 | 表示して読んだ 21 件のほぼ全部が誤検知。出典の別の CVE の記述や、「None confirmed」型の否定を拾った |
  | 原題が「試み」で、訳題が「侵入した」 | 3,694 組 | 0 (緩い形では 5 件で、明らかな正解は無い) | 使えない |
  | 台帳の結論文が「侵入」で、証拠が「試み」 | 545 件 | 6 | 確かに正しい当たりは無い |
  | 同じ数の近くで比べる | 545 件 | 0 | 既知の誤りも拾えない |
  直すには否定の言い方を足し続けることになる。利用者の「手作りの辞書に頼らない」に反する。
- 変更 (影の問いを 1 つ足す):
  1. 新規 `src/semantic_gates/claim_support.py`。`subject_harm` の関門と同じ形 (`claim_direction.py` は flags FL-08 8-1 で消える)。
     ```python
     MODE_ENV = "CLAIM_SUPPORT_PROBE"
     SUPPORTED, CONFLICT, UNSTATED = "支持", "逆", "不明"
     _TEMPLATE = ("台帳の結論文と、根拠の抜粋を比べてください。\n結論文: {claim}\n根拠の抜粋:\n{excerpts}\n\n"
                  "支持: 誰が・誰に・何をしたか、試みか成功か、否定か確認かが、抜粋と同じ\n"
                  "逆: 主体と相手が入れ替わる、試みを成功と書く、否定を確認と書くなど、抜粋と食い違う\n"
                  "不明: 抜粋からは決められない")
     CLAIM_SUPPORT = GateSpec(name="claim_support", step=Step.CLAIM_SUPPORT_JUDGE, template=_TEMPLATE,
         input_fields=("claim", "excerpts"), choices=(SUPPORTED, CONFLICT, UNSTATED), positive=CONFLICT,
         mode_env=MODE_ENV, on_unavailable="fail_open",
         unavailable_reason="影の記録だけ。使えないときは今の結論文のまま")
     MAX_EXCERPTS = 8; MAX_EXCERPT_CHARS = 300
     async def judge_claim_support(revision_id: str, claim: str, excerpts: Sequence[str], *, config, store,
                                   model=None, probe=None) -> GateDecision | None: ...
     ```
  2. `src/tools/model_tiers.py` — `CLAIM_SUPPORT_JUDGE = "claim_support_judge"` と `StepSpec(Tier.FAST, 120.0)` を意味の関門の step の並びに足す (`CLAIM_DIRECTION_JUDGE` は FL-08 8-1 で消える)。`src/tools/probe_format.py:33` の一覧に `"claim_support_judge"` を足す。
  3. `src/semantic_gates/registry.py` `GATES` に足す。
  4. `src/ui/services/semantic_gates_job.py` — `SUPPORT_PER_RUN = 20` と `_support_items`。直近 48 時間の `situation_revisions` のうち、`delta_type IN ('opened','claim_revised','escalated','hypothesis_flip')` で記録の無いもの。抜粋は `situation_evidence` の `polarity='supports'` かつ `excerpt` が空でない行を、`added_at` の新しい順に 8 件。`BUDGET_SECONDS` は増やさない。既存の関門の後に置く。
  5. 旗 `CLAIM_SUPPORT_PROBE` は code_default `shadow` (登録の欄は M13 の形。evidence_source `table:semantic_gate_decisions`)。`decide_by: 2027-01-31`。
- 測り方: 「逆」になった最大 40 件と、「支持」の 40 件を読む。`semantic_gate_decisions` から `md5(subject_id)` の順。「逆」の適合率 70% 以上かつ「支持」の中の見落とし 10% 以下なら、書き直しの設計に進む。届かなければ消す。事象ニュースの行へ広げるのは、台帳で通ってからにする。
- データの移行: 公開済みの台帳の 1 件は「公開済みの 3 件の訂正」に書く。
- テスト: `tests/unit/test_semantic_gate_claim_support.py::test_question_contains_claim_and_excerpts`、`…::test_no_excerpts_returns_none`、`…::test_excerpts_are_capped`、`tests/unit/test_semantic_gates.py::test_support_items_skip_judged_revisions`。既存の「登録簿の件数」を固定したテストがあれば実際の件数に直す (FL-08 8-1 の後は `SUBJECT_HARM` と本関門の 2)。
- 確認: 配備の 1 日後 `SELECT label, count(*) FROM semantic_gate_decisions WHERE gate='claim_support' GROUP BY 1;` に行がある。毎時の段の時間が 120 秒以内。
- 戻し方: 旗を 0。
- 完了の条件: 80 件を読んだ結果が記録され、続けるか消すかが決まっている。
- 利用者の判断: 影の測定が終わるまで、この型が残ることを受け入れるか。推奨は受け入れる。受け入れない場合の代案は外部モデルの検証だが、本番に外部を置かない決まりに反する。
- 期待する除去: 今は 0 件。2 巡目の調査 の「約 5 件」は取り下げる。
- コミット: `feat(semantic-gates): shadow probe for claims that contradict their excerpts`

## CT-05 記事に誤った被害者と主体が付く
- 誘発の除去との関係: 誘発の除去 (IN-12) が元を直す。本節は backstop として残す。(a) の実装は本節が持つ。
- 重大度・規模: HIGH・M　依存: M13 (b)、AN-01 (`victim_org` を重複判定に使う側)
- 現状:
  - 12-03 以降に `sandworm` が付いた記事 14 件のうち 10 件が誤り。8 件は別名 `ELECTRUM` が財布ソフトの名前に当たった。
  - 国の機関が「主体」として、別々の事案を結ぶ共通点に数えられる。
  - 本文に無い組織が被害者に入る。
- 原因: 別名ごとの条件を書けない。`ActorAliasRegistry._matched_name` は大文字と小文字を区別しない。
- 2 巡目の調査 の訂正:
  - 期間は 12-13 ではなく 12-03 以降。
  - `aliases` の要素を object にしない。文字列として読む場所が多い (`mitre_sync` :366・:423・:576、`actor_editor` :117・:293、`ui/routers/pages.py` :1269・:1302・:1508、`taxonomy/apply.py`、`scripts/enrich_actors_from_mitre.py` ほか)。別の欄 `alias_rules` を足す。
  - 別名を消す案も使えない。MITRE の週次同期が翌週に足し直す。
  - 機関の種別は変えない。`kind: organization` は画面で「活動」と「言及」を分けるためにある。結びつきからだけ外す。
- 変更 (a) 別名の条件:
  1. `src/cti/actor_normalizer.py`:
     ```python
     class AliasRule(BaseModel):
         model_config = ConfigDict(frozen=True, extra="forbid")
         case_sensitive: bool = False
         requires_context: bool = False
     # ActorAlias に足す
     alias_rules: dict[str, AliasRule] = Field(default_factory=dict)   # 鍵は別名の表記そのまま
     ```
     `ActorAlias` に検証を足す: `alias_rules` の鍵が `all_names` に無ければ `ValueError`。`extra="ignore"` なので、宣言しないと黙って消える。
     ```python
     def _name_hit(actor: ActorAlias, name: str, text: str) -> bool:
         if not _name_in_text(name, text): return False
         rule = actor.alias_rules.get(name)
         if rule is None: return True
         if rule.case_sensitive and not _exact_case(name, text): return False
         return not rule.requires_context or has_identity_evidence(actor, name, text)
     ```
     `_exact_case` は `_alias_pattern` と同じ境界で、`re.IGNORECASE` を外した一致。
     - `_matched_name`: `next((n for n in actor.all_names if _name_hit(actor, n, text)), None)`。条件に落ちた別名が、有効な別の名前を隠さない。その後の `ambiguous` の処理は変えない。
     - `matched_names_for`: `_name_in_text` を `_name_hit` に替える。
     - `knows_name` と `resolve_source_slug` は変えない。登録済みかを調べる関数のため。
  2. `config/cti/actor_aliases.yaml` の `id: sandworm` (:1429) の `aliases` の後に足す:
     ```yaml
       alias_rules:
         ELECTRUM:
           case_sensitive: true
           requires_context: true
     ```
     大文字の一致だけでは、大文字で書いた製品名に当たる。両方を付ける。
  3. 同期と編集:
     - `mitre_sync.apply_auto_update` は `dict(a)` を写して決まった欄だけを変える。`alias_rules` は残る。変更しない。テストで固定する。
     - `actor_editor.apply_actor_edit` は知らない欄を残す。別名を消したときに条件だけ残るので、`alias_rules` から `aliases` と `canonical` に無い鍵を落とす処理を足す。
     - `actor_editor.move_alias` は、移す別名の条件を元から消し、先へ足す。
  4. `registry.find_all` を使う場所はすべて自動で効く: `assistant/tools.py:113`、`actor_reattribution.py:154,180`、`geo_rescue_cues.py:351`、`briefing.py:300,457`、`subject_actor.py:168`、`ingest_relevance.py:264`、`stix_from_briefing.py:218,235`、`malware_normalizer.py:241`、`point_grounding.py:81`、`search/service.py:73`、`entity_grounding.py:130,167`。
     例外: `subject_actor.resolve` 型の完全一致 (LLM が主体の名前だけを出した場合) は条件を見ない。文脈が無いため。この入口で `alias_rules` に `requires_context` がある別名は `None` を返す。`src/cti/subject_actor.py:125` 付近の `any(n.lower() == key …)` に `and not (actor.alias_rules.get(n) and actor.alias_rules[n].requires_context)` を足す。その後の `registry.find(name_text)` は条件で落ちる。
     `src/pir/evaluator.py:180` 付近の名前の照合は、利用者が書いた PIR の主体名が相手なので変えない。
- 変更 (b) 被害組織の裏付け (`src/content_gates/article_fields.py`):
  - `def ungrounded_victim_orgs(orgs: Sequence[str], *, title: str, original_title: str, body: str) -> list[CheckHit]`
  - `len(body) < 800` なら判定しない。`denied_body_grounding.is_text_grounded(org, f"{title}\n{original_title}\n{body}")` が False なら当たり。
  - 日本語の名前で本文に日本語が無い場合は判定しない。訳した名前を誤って落とすため (`_JA_SCRIPT` で両方を見る)。
  - 呼び出し: `src/pipeline/briefing.py` の、`victim_orgs` を `metadata` に入れる直前。旗 1 なら値を落とす。
- 変更 (c) 結びつきから機関を外す:
  - `src/storage/repo_judgment_attrs.py` `_attrs_of` の `links` の内包表記に条件を足す: `if not (t == "actor" and v in non_group_ids)`。
  - `def _non_group_actor_ids() -> frozenset[str]` を同じファイルに足す。`load_actor_aliases().actors` のうち `kind != "group"` の id。`_attrs_of` には引数で渡す。
  - 読み手は `patterns.py:348` と `overall_inputs._entity_keys` の 2 つ。どちらも変更しない。同じファイルの根の解決は data DA-10 が変える (行は別)。
  - `alias_rules` が `/api/v1/actors` の応答に出るので、同じコミットで surfaces の `mirror_drop.json` に理由つきで足す (足さないと `surfaces.export_unknown_key`)。`actor_aliases.yaml` は surfaces も 1 か所 (`admin_338`) を直すが別の項目。
- データの移行:
  1. `scripts/cleanup_stale_actor_entities.py` に `--actor-id` (複数可) を足し、`cleanup_stale_actor_entities(repo, actor_ids=…)` に渡す。
  2. 退避: `CREATE TABLE _backup_article_entities_ct05 AS SELECT * FROM article_entities WHERE entity_type='actor' AND value='sandworm';` (135 行)
  3. dry-run: `docker exec kuebiko python scripts/cleanup_stale_actor_entities.py --actor-id sandworm`。候補を全部読む。
  4. `--apply`。
  5. 確認: `SELECT count(*) FROM article_entities WHERE id IN (<誤りの entity 行 id 8 件>);` が 0 (id は非公開の台帳 `data/eval/coherence_1227/ledgers/`)。
  6. `articles.subject_actor_ids` に残る分: `SELECT id FROM articles WHERE created_at >= '2026-12-03' AND subject_actor_ids LIKE '%sandworm%' LIMIT 50;` を読み、誤りは `scripts/` の既存の再判定 (`actor_reattribution`) で直す。
  7. 戻す: `INSERT INTO article_entities SELECT * FROM _backup_article_entities_ct05 b WHERE NOT EXISTS (SELECT 1 FROM article_entities e WHERE e.id=b.id);`
- テスト:
  - `tests/unit/test_actor_alias_rules.py::test_case_sensitive_alias_ignores_title_case`
  - `…::test_requires_context_alias_needs_other_evidence`
  - `…::test_failed_alias_does_not_hide_other_name`
  - `…::test_rule_for_unknown_alias_is_rejected`
  - `…::test_name_only_resolution_refuses_context_alias`
  - `tests/unit/test_mitre_sync.py::test_auto_update_keeps_alias_rules`
  - `tests/unit/test_actor_editor.py::test_move_alias_moves_rule`、`…::test_removed_alias_drops_rule`
  - `tests/unit/test_content_gate_article_fields.py::test_victim_absent_from_body_hits`、`…::test_japanese_name_with_english_body_is_not_judged`
  - `tests/unit/test_repo_judgment_attrs.py::test_organization_actor_is_not_a_link`
- 確認: テスト成功。配備後 7 日、`sandworm` の新しい行を全部読み、誤りが 0〜1 件。
- 戻し方: (a) は yaml の `alias_rules` を消す。(b) は旗。(c) は revert。
- 完了の条件: 上の確認と、(b) の判定の完了。
- 利用者の判断: なし (データの削除は承認)。
- コミット: `feat(cti): per-alias match rules` → `fix(cti): require context for an ambiguous alias` → `fix(synthesis): do not link cases through state agencies` → `feat(content-gates): record victim orgs absent from the body (shadow)` → `feat(scripts): limit actor cleanup by actor id`

## CT-06 版の番号が途中で切れる。先頭の欄に数と識別子の検査が無い
- 誘発の除去との関係: 誘発の除去 (IN-05・IN-12) が元を直す。本節は backstop として残す。IN-05 は識別子だけが理由の書き直しを止める旗を足す。版の番号の直し (a) は本節が持ち、IN-05 の前提。IN-12 の試験を (a) に足す。
- 重大度・規模: HIGH・S (a)・M (b)　依存: M13 (b)
- 現状: 「7.8.9-04052」型の版が「7.8.9」に切れてカタログに入る。モデルは後ろを書けず、別の版の後ろを付ける。見出し・BLUF・要点の数は、出典と比べない。
- 原因: `src/tools/identifier_match.py:53` `_VERSION_RE_V2` がハイフンの後ろを読まない。
- 変更 (a) 版の正規表現:
  ```python
  _VERSION_RE_V2 = re.compile(
      r"(?<![0-9A-Za-z_.])"
      r"(?:\d{1,4}\.\d{1,4}\.\d{1,5}(?:\.\d{1,5})?"
      r"(?:-(?=[0-9A-Za-z]*\d)[0-9A-Za-z]{1,12}(?![0-9A-Za-z.]*\.\d))?"
      r"|\d{1,4}\.\d{1,4})"
      r"(?![0-9A-Za-z_])(?!\.[0-9A-Za-z_])"
  )
  ```
  - 架空の文字列での結果: `7.8.9-04052`・`12.1.2-90sv`・`7.8.9-rc1`・`1.2.3-hotfix2` は 1 語。`1.2.3-4.5.6` と `1.2-1.5` は 2 語。`2.0.1-beta` は `2.0.1`。`5.10-based` は `5.10`。`10.20.30.40` は従来どおり。
  - 後ろを付けるのは 3 つ以上の数の版だけ。2 つの数では範囲の書き方 (`3.1-3.4`) と区別できない。
  - `version_v2=False` の呼び手は変わらない。
  - 本番の現行 719 件で、後ろ付きの版は 4 語。出典に無い後ろを書いた項目は 1 件で、既知の誤りだった。
- 変更 (b) 先頭の欄 (`src/content_gates/event_head.py`):
  - `def head_hits(draft: EventNewsDraft, texts: Mapping[int, str]) -> list[CheckHit]`
  - 材料は全記事の文を改行でつないだもの。各文について `fact_anchor.unsupported_numbers(sentence, source)` と `identifier_check.find_unsupported_identifiers(sentence, source, kinds=STRICT_KINDS)`。
  - 指示: `見出し・BLUF・要点の「{値}」は、どの記事にもありません。記事にある値に直すか、書かないでください。`
  - 残ったとき: 要点は行を落とす。BLUF は文を落とす。全文が落ちるなら元のまま残し `applied=False`。見出しは変えずに記録する。
  - 呼び出しは CT-03 の `before_rewrite` と `after_rewrite`。
  - 見込みは少ない。読んだ 144 件で正しい当たりは 2 件だった。
- 変更 (c): AN-13 の G1 (`SUMMARY_IDENTIFIER_CHECK=shadow`) を先に入れる。要約は件数が多く、同じ検査の測定が早く進む。
- データの移行: 誤った 1 件の作り直しは「公開済みの 3 件の訂正」に書く。
- テスト:
  - `tests/unit/test_identifier_version_v2.py::test_build_suffix_is_kept`、`…::test_range_is_split`、`…::test_word_suffix_is_dropped`、`…::test_two_part_version_has_no_suffix`、`…::test_v1_unchanged`
  - `tests/unit/test_identifier_version_v2.py::test_catalog_keeps_full_build_version`
  - `tests/unit/test_content_gate_event_head.py::test_number_absent_from_all_sources_hits`、`…::test_number_present_in_one_source_passes`、`…::test_bluf_is_never_emptied`
- 確認: テスト成功。(a) の後の生成で、後ろ付きの版がカタログに出る。
- 戻し方: (a) は revert。(b) は旗。
- 完了の条件: (a) が本番。(b) は判定済み。
- 利用者の判断: なし。
- コミット: `fix(identifiers): keep build suffix of three-part versions` → `feat(eventnews): record unsupported values in headline and BLUF (shadow)`

## CT-07 別々の出来事が 1 つの話になる
- 誘発の除去との関係: 誘発の除去 (IN-04・IN-10) が元を直す。本節は backstop として残す。
- 重大度・規模: HIGH・S (a)・S (b)　依存: M13 (a)、DA-01 系の群化は analysis が持つ
- 現状: 台帳で、結論文が動いていないのに「拡大」と出る。開設のときに、別件の記事が根拠に入る。
- 原因: `stateful._final_delta` (:836) は、モデルの `scope_expanded` だけで `escalated` にする。証拠を見ない。seed の絞り込み `LEDGER_SEED_CLUSTER_FILTER` は shadow のまま、期日 12-12 を過ぎた。
- 変更 (a) 「拡大」に証拠を求める:
  1. `src/content_gates/ledger_escalation.py`:
     ```python
     def has_new_support(evidence: Sequence[EvidenceItem], new_aids: Collection[str]) -> bool:
         return any(e.polarity == "supports" and e.article_id in new_aids for e in evidence)
     ```
  2. `src/assessment/stateful.py` `_final_delta` に `has_new_support: bool = True` を足す。条件を `base == "no_change" and scope_expanded and has_new_support and not is_standing` にする。
  3. 呼び出し :1894 で、旗を見る。
     ```python
     supported = has_new_support(j.evidence, p["new_aids"])
     mode = check_mode(LEDGER_ESCALATION)
     scope = bool(p["scope_expanded"]) and not bool(p["standing"])
     delta = _final_delta(..., has_new_support=supported or mode != "1")
     if mode != "0" and delta_without_check == "escalated" and not supported: record_hits(...)
     ```
     `delta_without_check` は `has_new_support=True` で求めた値。`scope` は記録の条件に使う。
  4. `escalated` の読み手 (`_strongest_delta` :995、:2355、`overall_inputs.MOVED_DELTAS`、`_DELTA_JA`) は変えない。
  - 空打ち: 12-13 以降の `escalated` 83 件のうち、同じ時刻に評価した支持・反証の証拠が 0 件なのは 48 件。`assessed_at` と改訂の時刻が一致する行だけを数えたので、この数は多めに出ている可能性がある。だから shadow から始める。
- 変更 (b) seed の絞り込み `LEDGER_SEED_CLUSTER_FILTER`: **有効にしない。旗と経路を削除する (flags FL-08 の 8-2 が仕様を持つ)**。
  - 統合時の決定である。線 1 (外した記事が本当に無関係) は 91.8% で合格したが、事前登録の線 2 (外したことで根拠が薄くなる開設の割合) は 35.2% > 23.8% で不合格だった。どこかが悪くなる変更は入れない。同じねらいの後継 (E2) が適用済みで、その測定は FL-01 が持つ。
  - 別件の混入は、変更 (a) と AN-01・AN-03 で扱う。
- 事象ニュースと総括の混ざり (残り) は、群化と台帳の統合の問題。AN-01・AN-03 が持つ。ここでは足さない。
- データの移行: なし。
- テスト:
  - `tests/unit/test_stateful_ledger.py::test_scope_expansion_without_new_support_is_not_escalated`
  - `…::test_scope_expansion_with_only_old_support_is_not_escalated`
  - 既存の `test_scope_expansion_is_escalated` と `test_flip_takes_priority_over_escalation` は既定値で通る。
  - `tests/unit/test_content_gate_ledger_escalation.py::test_shadow_keeps_delta_and_records`
- 確認: `uv run pytest tests/unit/test_stateful_ledger.py -q`。配備後に `content_gate_hit` の `ledger_escalation_evidence` を読む。
- 戻し方: それぞれの旗。
- 完了の条件: (a) は判定済み。(b) は 14 日の読みが済んでいる。
- 利用者の判断: (b) を有効にするか。推奨は有効。しない場合は旗と経路を消す (shadow のまま残さない)。
- コミット: `feat(ledger): record escalations without new supporting evidence (shadow)` → `chore(flags): enable seed cluster filter`

## CT-08 記事自身の意見が、書かれた組織の発言になる
- 誘発の除去との関係: 誘発の除去に、この型の元の直しは無い。本節は変えない。
- 重大度・規模: MEDIUM・S　依存: M13
- 現状: 記者や媒体の助言が「〇〇社は〜を呼びかけている」になる。6 件。
- 原因: `subject_gate` は、行の主語と anchor の食い違いを見る。その組織が本当に発言したかは見ない。
- 変更 (`src/content_gates/event_speaker.py`):
  ```python
  SENTENCE_REACH = 1
  def speaker_hits(draft: EventNewsDraft, texts: Mapping[int, str]) -> list[CheckHit]: ...
  ```
  規則 (facts と caveats の行ごと):
  1. 行の述語が `subject_gate._SPEECH_PREDICATES` に当たる。
  2. `subject_gate.effective_head(行)` で主体 X を取る。取れない、または `SUBJECT_ARTICLE` なら対象外。
  3. 行の `source_index` の記事の文を、`。！？\n` と、英語は `(?<=[.!?])\s+(?=[A-Z])` で分ける。
  4. X が出典に文字どおり無ければ判定しない。訳した名前を誤って当てないため。
  5. X を含む文とその前後 1 文に、`date_gate._REPORT_WORDS`、`_SPEECH_PREDICATES`、または次の英語の発話動詞があれば通す: `\b(?:said|says|told|urg\w+|recommend\w*|advis\w+|warn\w*|stat(?:ed|es)|according to|confirm\w*)\b`。無ければ当たり。
  - 指示: `「{X}」が述べたとしていますが、記事 [{n}] に {X} の発言はありません。記事の見方なら「記事は」と書いてください。`
  - 残ったとき: 行を落とす。
  - 呼び出しは CT-03 の `before_rewrite` と `after_rewrite`。
  - `_SPEECH_PREDICATES` と `_REPORT_WORDS` は、公開名 `SPEECH_PREDICATES`・`REPORT_WORDS` にして import する。元の名前の利用箇所も同じ変更で直す。
- データの移行: なし。
- テスト (`tests/unit/test_content_gate_speaker.py`): `test_org_without_speech_in_source_hits`、`test_org_quoted_in_next_sentence_passes`、`test_translated_name_is_not_judged`、`test_article_subject_is_skipped`
- 確認: テスト成功。shadow の当たりを読む。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。
- 利用者の判断: なし。
- 残るもの: 英語の出典で、主体を日本語に訳した行。4 の条件で判定しない。割合は監査で数える。この規則は空打ちしていない。
- コミット: `feat(eventnews): record statements credited to an organisation that did not speak (shadow)`

## CT-09 日付の役割の誤りと、根拠のない注記
- 誘発の除去との関係: 誘発の除去 (IN-06) が元を直す。本節の日付の検査と切り方は残す。**注記 (`analyst_note`) の部分は置き換わる**: 現在の推奨は IN-06 (使わない)。
- 重大度・規模: MEDIUM・M　依存: M13、M8
- 現状: 発表日や更新日が「発生日」に入る。`analyst_note` に「国内でも広がっている」など本文に無い文が出る。`remediation` が 300 字で文の途中から切れる。
- 原因: 日付は形だけを検査する。注記は検査しない。`briefing.py:1172` は字数で切る。
- 変更:
  1. `src/content_gates/article_fields.py`:
     ```python
     DATE_WINDOW = 40
     def event_date_hits(event_date: str, basis: str, body: str) -> list[CheckHit]: ...
     ```
     - `len(body) < 800`、または `basis` が `reported`・`disclosed`・`relative` なら判定しない。発表日であることを既に示しているため。
     - `denied_body_grounding.is_date_grounded(event_date, body)` が False → rule `date_absent`。
     - 本文の日付の前後 40 字を全部集める。`date_gate` の `_REPORT_WORDS` があり、`_EVENT_WORDS` と `_PLAN_WORDS` が無い → rule `date_is_report`。
     - 旗 1 の動き: `date_absent` は `event_date` を None。`date_is_report` は日付を残し、`event_date_basis` を `reported` にする。
     - 呼び出し: `briefing.py` の `apply_source_rule_event_date` の直後。`_rule_filled` が True なら判定しない。
  2. 注記の国内の一般論:
     ```python
     _JP_CLAIM = re.compile(r"(?:国内|日本)(?:でも|では|において|の[^。]{0,12}(?:で|が))[^。]*"
         r"(?:拡散|確認され|発生し|観測され|報告され|被害が(?:出|生)|広がっ|増えて|増加し)")
     def note_japan_hits(note: str, body: str) -> list[CheckHit]: ...
     ```
     - 文は `(?<=。)` で分ける。本文に `日本|国内|Japan|JP(?:CERT)?` も、`ingest_relevance._PREFECTURES` も無いときだけ判定する。
     - 旗 1 の動き: その文を落とす。残りが 10 字未満なら注記を None。
     - 呼び出し: `analyst_note_clean` (:1334) の直後。
     - 空打ち: 記事 4,030 行で 3 件。3 件とも本文に無い一般論だった。
  3. `remediation` の切り方: `briefing.py` :1166-1172 の `[:300]` を `cut_at_sentence(text, 300)` に替える。
     ```python
     # src/tools/sentences.py
     def cut_at_sentence(text: str, limit: int) -> str:
         """limit 字以内の最後の「。！？改行」で切る。無ければ limit 字で切り「…」を付ける。"""
     ```
     「.」では切らない。版の番号が割れるため。`limit` は「…」を含む字数。旗は要らない。
- データの移行: なし。
- テスト (`tests/unit/test_content_gate_article_fields.py`): `test_publication_date_as_event_is_flagged`、`test_reported_basis_is_skipped`、`test_absent_date_is_flagged`、`test_note_about_japan_without_support_hits`、`test_note_kept_when_body_mentions_prefecture`。`tests/unit/test_sentences.py::test_cut_at_sentence_keeps_versions_whole`、`…::test_cut_without_boundary_adds_ellipsis`
- 確認: テスト成功。shadow を読む。
- 戻し方: 旗を 0。切り方は revert。
- 完了の条件: 2 つの検査器の判定が済んでいる ((A) の場合は日付の検査器だけ)。
- 利用者の判断: `analyst_note` を残すか。
  - (A) 使わない (**現在の推奨、IN-06**): 旗 `SUMMARY_ANALYST_NOTE=0` で欄を空にする。本節の変更 2 (注記の検査 `summary_note_japan`、旗 `SUMMARY_NOTE_JAPAN_CHECK`) は作らない。次の教師で消す。
  - (B) 残す: 本節の変更 2 の検査を付けて残す (以前の推奨)。
  - 推奨を改めた根拠は IN-06 の数字 (注記 94 件のうち 40 件が、本文に日本の語が無いのに日本に触れる)。
- コミット: `fix(summary): cut remediation at a sentence end` → `feat(content-gates): record misplaced event dates and unsupported notes (shadow)`

## CT-10 常設の問いの答えが、書き直しの後で自分と矛盾する
- 誘発の除去との関係: 誘発の除去 (IN-10) が元を直す。本節は backstop として残す。
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: 結論文は「悪化」、続く意味合いの文は「悪化とは言えない」。見立ての確度は低い。
- 原因: `claim_guard.apply_direction_gate` (:335) は `claim` だけを書き直す。`implication` は古い向きのまま残る。
- 変更 (`src/assessment/claim_guard.py`):
  1. 新しい関数:
     ```python
     def drop_conflicting_implication(j: KeyJudgment) -> tuple[KeyJudgment, str]:
         """見立ての向きと食い違う文を implication から外す。返り値 = (判定, 注記)。"""
     ```
     文は `(?<=。)` で分ける。`direction_conflict(j.leading_hypothesis, 文)` が空でない文を落とす。注記は「意味合いの N 文が見立ての向きと食い違い削除」。
  2. `apply_direction_gate` で `term` があるとき、書き直しの前に次を入れる。
     ```python
     if j.confidence == "low" and not direction_conflict(prev.leading_hypothesis, prev.claim):
         held = replace(j, leading_hypothesis=prev.leading_hypothesis, confidence=prev.confidence, claim=prev.claim)
         return held, "低確度で claim と見立てが食い違い、前回の見立てと claim を保持"
     ```
     見立て・確度・結論文を 3 つとも戻す。`_hold_unconfirmed_flip` と同じ考え方。結論文だけを戻すと矛盾が残る。この点は 2 巡目の調査 の案 (表示だけ保持) を具体にした。
     ただし、確かな出所の反証がある反転は戻さない。条件に `not has_strong_contradiction(j)` を足す。`stateful._hold_unconfirmed_flip` の中の `any(e.polarity == "contradicts" and e.attribution_basis in STRONG_ATTRIBUTION …)` を `claim_guard.has_strong_contradiction(j)` に移し、両方から呼ぶ。
  3. `guard_claim` の最後 (返す直前) で `drop_conflicting_implication` を呼び、注記を `notes` に足す。書き直しの有無にかかわらず通す。
  4. `prev is None` の経路 (`stateful.py` の「初回判定」) でも `apply_subject_gate` の後に `drop_conflicting_implication` を呼ぶ。
- 旗: なし。既存の関門の穴をふさぐ変更で、比べる関数も同じ。
- データの移行: なし。次の改訂から直る。
- テスト (`tests/unit/test_claim_direction_gate.py`): `test_low_confidence_conflict_holds_previous_judgment`、`test_strong_contradiction_is_not_held`、`test_conflicting_implication_sentence_is_dropped`、`test_consistent_implication_is_kept`、`test_no_llm_call_when_held`。既存の書き直しのテストは確度 `moderate` で通ること。
- 確認: `uv run pytest tests/unit/test_claim_direction_gate.py tests/unit/test_claim_guard.py tests/unit/test_stateful_ledger.py -q`。配備の 7 日後、常設の問いの最新の改訂を全部読み、矛盾が 0 件。
- 戻し方: revert。
- 完了の条件: 上の確認。
- 利用者の判断: なし。
- コミット: `fix(ledger): hold low-confidence direction conflicts and drop conflicting implication`

## CT-11 Spotlight が情報の出所を誤る
- 誘発の除去との関係: 誘発の除去 (IN-08) が元を直す。本節は backstop として残す。IN-08 (a) は種別の言い間違いの一部を受ける。番号の照合は本節だけが持つ。
- 重大度・規模: LOW・S　依存: M13、AN-13 の G6 (同じ場所に数の検査を足す)
- 現状: [N] の番号が、その内容を含まない候補を指す。公的機関の発表を未検証の投稿と書く。
- 原因: `identifier_check` はプロンプト全体と比べる。候補ごとには比べない。
- 2 巡目の調査 の訂正: 「出所の種別をモデルに渡していない」は不正確だった。候補ごとに `信頼度` を渡している。足りないのは番号ごとの照合。
- 変更 (`src/content_gates/spotlight_citation.py`):
  ```python
  _REF = re.compile(r"\[(\d{1,2})\]")
  def citation_hits(text: str, field_name: str, candidates: Sequence[Mapping[str, str]],
                    entity_names: Sequence[str]) -> list[CheckHit]: ...
  ```
  1. 文は `(?<=[。！？\n])` で分ける。[N] が **1 つだけ**の文を対象にする。複数ある文は、どの番号の内容か決められない。
  2. 文から値を集める。`extract_identifiers` の STRICT_KINDS と、`entity_names` のうち文に出る名前。`entity_names` は候補の記事の `article_entities` の `actor`・`victim_org`・`malware_family` の表示名。
  3. 値が 1 つも無ければ対象外。
  4. 候補 N の題と要約に値が 1 つも無く、他の候補のちょうど 1 つが全部の値を含む → `after` はその番号に替えた文 (rule `wrong_index`)。
  5. 候補 N に 1 つも無く、4 に当たらない → 番号を外した文 (rule `no_support`)。
  - 呼び出し: `src/spotlight/generator.py` の `SpotlightRecord(` を作る直前。`outlook`、`caveats`、`unknowns` に使う。段分けの経路 (`staged`) も同じ場所を通る。候補は `prompt_candidates(prompt)` ではなく、描画に使った候補の辞書を渡す。
- データの移行: なし。
- テスト (`tests/unit/test_content_gate_spotlight_citation.py`): `test_wrong_index_is_corrected_when_unique`、`test_index_removed_when_no_candidate_supports`、`test_sentence_with_two_refs_is_skipped`、`test_sentence_without_values_is_skipped`
- 確認: テスト成功。Spotlight は 1 日に数件なので、30 日で判定する。
- 戻し方: 旗を 0。
- 完了の条件: 判定済み。
- 利用者の判断: なし。
- 残るもの: 種別の言い間違い (公的機関を投稿と書く)。語で判定できない。
- コミット: `feat(spotlight): record citations that point to the wrong candidate (shadow)`

## CT-12 同じ語をくり返す見出しと、モデルの独り言が配信された
- 重大度・規模: MEDIUM・S　依存: M13
- 現状: 見出しの中で 1 語が上限まで続いた。要約の末尾に「本文に記述がないため省略した」と出た。
- 原因: `summary_repetition` は 12 字以上の文が 3 回続くときだけ見る。`summary_meta` は括弧の中の文型を持たない。
- 変更 (`src/content_gates/article_fields.py`):
  ```python
  _LOOP = re.compile(r"([^\W\d_][^\s。、]{1,19}?)\1{2,}")
  def looped_unit(title: str) -> str:
      """2 字以上の語が 3 回以上続くとき、その語。1 種類の文字だけの語 (ハハハ) は対象外。"""
      return next((m.group(1) for m in _LOOP.finditer(title) if len(set(m.group(1))) >= 2), "")

  _OMISSION = re.compile(
      r"[（(][^（）()]{0,60}(?:本文|原文|記事)に(?:は)?[^（）()]{0,30}(?:記述|記載|言及)(?:が|は)?(?:無|な)[^（）()]{0,30}[)）]"
      r"|[（(][^（）()]{0,60}(?:要約|本要約)(?:では|から|には)[^（）()]{0,30}(?:省略|割愛|含め(?:ない|ていない))[^（）()]{0,20}[)）]")
  def strip_omission_remarks(text: str) -> str: ...
  ```
  1. 見出し: `briefing.py` の `display_title = sanitize_for_display(display_title, …)` の直前。当たれば `article.title` に戻す。原題が空か、原題自身が当たるなら、最初の 1 回だけを残す。
  2. 独り言: `summary_clean = cut_repetition_tail(...)` の後と、`analyst_note_clean` の後。括弧ごと消す。消した後に空なら元のまま残す。
  3. 旗は付けない。記録は `record_hits(…, applied=True)`。
- 空打ち (記事 4,030 行): 見出しの当たり 1 件、独り言の当たり 1 件。どちらも正しい。誤検知 0 件。
- M8 との関係: M8 の `summarize_article` に反復の検査がまとまったら、見出しの検査もそこへ移す。
- データの移行: 誤った見出しの 1 行 (`<記事 A>`)。記事の行 id は非公開の台帳 `data/eval/coherence_1227/ledgers/` にある:
  1. 退避: `CREATE TABLE _backup_articles_ct12 AS SELECT id, title, summary FROM articles WHERE id IN (<記事 A>, <記事 B>);`
  2. 更新: `UPDATE articles SET title = original_title WHERE id = <記事 A> AND COALESCE(original_title,'') <> '';`
  3. 確認: `SELECT id, length(title) FROM articles WHERE id = <記事 A>;` が原題の長さ。
  4. `<記事 B>` の要約は、括弧の部分を消すだけ。`strip_omission_remarks` を通す 1 回きりの実行で直す。
  5. Discord に出た投稿は直せない。
- テスト (`tests/unit/test_content_gate_article_fields.py`): `test_repeated_word_title_falls_back_to_original`、`test_laughter_is_not_a_loop`、`test_repeated_digits_are_not_a_loop`、`test_omission_remark_is_removed`、`test_ordinary_parenthesis_is_kept`、`test_text_is_never_emptied`
- 確認: テスト成功。配備後の `content_gate_hit` を 7 日分読む。
- 戻し方: revert。
- 完了の条件: 配備済み。7 日で誤検知 0 件。
- 利用者の判断: なし (データの更新は承認)。
- コミット: `feat(summary): fall back on looped titles and strip omission remarks`

---

## 公開済みの 3 件の訂正 (利用者の承認の後)

対象の id は公開する文書に書かない。非公開の台帳 (`data/eval/coherence_1227/ledgers/`) にある。下の `<…>` は台帳の値に置き換える。

### 訂正 1 (台帳の情勢)
- 結論文を直す API は無い。改訂を足す小さなスクリプトを作る。過去の改訂は書き換えない。
- 新規 `scripts/correct_situation_claim.py`:
  - 引数: `--situation-id` (必須)、`--claim-file` (必須。訂正後の 1 文)、`--expected-rev` (必須)、`--reason` (必須)、`--apply`。既定は dry-run。
  - 処理: `SituationStore.latest_revision(situation_id)` で最新の `RevisionRow` を取る。`rev != expected_rev` なら終了コード 2。`repo.atomic()` の中で次を行う。
    `store.add_revision(replace(prev, claim=<新しい文>, delta_type="claim_revised", delta_note=f"訂正: {reason}", created_at=<UTC now>, run_id="manual-correction"))`、`title_follows_claim(row)` なら `store.update_title(sid, <新しい文>)`。
    `rev` は `add_revision` が採番する。`title_follows_claim` は `src/assessment/stateful.py:276`。
  - 注記に人名や所属を書かない。
- 実行: `docker cp <文のファイル> kuebiko:/tmp/claim.txt` → `docker exec kuebiko python scripts/correct_situation_claim.py --situation-id <情勢 id> --claim-file /tmp/claim.txt --expected-rev <現在の rev> --reason "出典の記述に合わせて、試みと成功を区別"` → 差分を読む → `--apply`。
- 文の中身は利用者が決める。根拠の抜粋にある動詞をそのまま使う。
- 確認: `SELECT rev, delta_type, created_at FROM situation_revisions WHERE situation_id='<情勢 id>' ORDER BY rev DESC LIMIT 2;` の先頭が `claim_revised`。
- 戻し方: 前の文で同じスクリプトをもう一度流す。
- テスト: `tests/unit/test_correct_situation_claim.py::test_dry_run_writes_nothing`、`…::test_stale_expected_rev_is_rejected`、`…::test_correction_appends_revision_and_updates_title`
- コミット: `feat(scripts): append a corrected claim to a situation`

### 訂正 2 (事象)
- 前提: CT-06 (a) が本番にある。先に流すと、同じ切れた版で作り直す。
- 今の版は 4 (`eventnews-v7`)。
- 実行: `docker exec kuebiko python scripts/eventnews_stale_regen.py --ids <事象 id>` (dry-run) → `--apply`。朝夕のブリーフと毎時の収集を避ける。
- 確認: `SELECT version, prompt_version FROM event_item_versions WHERE item_id='<事象 id>' ORDER BY version DESC LIMIT 1;` が版 5。本文の修正版の番号を、出典と 1 つずつ照合する。
- 戻し方: `UPDATE event_items SET current_version = 4 WHERE id = '<事象 id>';`

### 訂正 3 (日次の総括 2 行。A が古い方、B が新しい方)
- 前提: CT-01 (a)(b) が本番にあり、14 日の補完が済んでいる。
- 変更: `scripts/backfill_weekly_synthesis.py` の `--period` の選択肢に `"daily"` を足す。ほかは変えない。`_resolve_period` は `daily` を扱える。
- 退避: `CREATE TABLE _backup_status_synthesis_ct01 AS SELECT * FROM status_synthesis WHERE id IN (<総括 A>, <総括 B>);`
- 実行の前に、`SELECT id, period_end, generated_at FROM status_synthesis WHERE id IN (<総括 A>,<総括 B>);` を見る。B は 12-27 (日本時間) の行。同じ日の後の実行で上書きされ、`period_end` が変わっていることがある。変わっていて、新しい規則で作られていれば、作り直さない。
- 実行: `docker exec kuebiko python scripts/backfill_weekly_synthesis.py --period daily --as-of 2026-12-25T22:12:01+00:00 --dry-run` → 読む → `--dry-run` を外す。B は `--as-of` に、その行の `period_end` を使う。
- 限界: 台帳の改訂は当時の時刻までを使う。1 の訂正は、この 2 行には入らない。Discord に出た文は直らない。
- 確認: `headline` と `weight_section` に、国の無い事案を「海外」とする文が無い。
- 戻し方: `UPDATE status_synthesis s SET headline=b.headline, weight_section=b.weight_section, chain_section=b.chain_section, cog_section=b.cog_section, spillover_section=b.spillover_section, pir_section=b.pir_section, axes_evidence=b.axes_evidence, tradecraft=b.tradecraft, article_count=b.article_count, period_end=b.period_end, llm_model=b.llm_model, generated_at=b.generated_at FROM _backup_status_synthesis_ct01 b WHERE s.id=b.id;`
- テスト: `tests/unit/test_backfill_synthesis_script.py::test_daily_period_is_accepted`
- コミット: `feat(scripts): allow daily projection backfill`

退避の表 (`_backup_*`) は 30 日で消す。作るコミットで M10 の台帳の `backups` に `{expires: <作成日 +30 日>}` で 1 件ずつ足す (CT-05・CT-12・CT-01 の退避表も同じ)。

---

## くり返す内容の監査

### 目的
直した後の誤りの割合を、今回と同じ数え方で測る。

### 実行の時期
- モデルを切り替えるたびに 1 回。切替の 3〜7 日後。
- それ以外は月に 1 回。毎月の最初の週。
- 結果は `docs/research/content_audit_<YYYYMM>.md` に割合だけを書く。記事の文は書かない。

### `scripts/content_audit_sample.py`
- 引数: `--since` (必須、ISO)、`--until` (既定は今)、`--out` (既定 `data/eval/content_audit_<YYYYMMDD>/`)、`--model-label` (任意の名前)。
- DB は読むだけ。`SET statement_timeout='20s'` を先に流す。ID だけを書き出す。乱数を使わない。同じ引数なら同じ見本になる。
- 出力: `sample.csv` (`group, id, stratum, prompt_version, model`) と、空の読み取り表 `sheet.csv`。
- `data/eval/` は git の対象外。

| 群 | 対象 | 並び | 件数 |
|---|---|---|---|
| A 記事の要約 | `articles`: `status='posted'`、`duplicate_of IS NULL`、`length(body) >= 800`、`importance IN ('high','medium')` | 期間の前半・後半 × 日本語・英語 × 重要度の 8 層。層の中は `md5(id::text)`。層の件数は均等。足りない層の残りは大きい層へ | 30 |
| B 事象ニュース | `event_items` + 現行の版: `merged_into IS NULL`、記事 2 件以上 | `md5(id)`。`prompt_version` ごと | 各 20 |
| C 台帳 | `situations`: `merged_into IS NULL`、期間に改訂あり | `md5(situation_id)` | 20 |
| D1 日次の総括 | `status_synthesis` `daily` | 新しい順 | 5 |
| D2 週次の総括 | 同 `weekly` | 新しい順 | 1 |
| D3 Spotlight | `pir_spotlight` | `md5(id::text)`。`llm_model` ごと | 各 5 |
| D4 PIR の要点 | `generation_inputs` の該当 step | `md5(id::text)`。モデルごと | 各 5 |
| D5 朝のブリーフ | 朝の配信 | 新しい順 | 3 |
| E 本文の翻訳 | 訳のある記事 | `md5(id::text)` | 15 |

### 読み取り表の欄
`group, id, model, prompt_version, error_no, severity, type, field, description, source_ref, reader, note`
- 誤り 1 つに 1 行。誤りが無い対象は `error_no=0` の 1 行。
- `severity`: `major` (読み手の判断が変わる)、`mid` (事実が違うが判断は変わらない)、`minor` (書き方)。決められないものは `unclear` とし、割合に入れない。
- `type` は次の 15 個に固定する: `false_discrepancy, polarity, superseded, merged_events, number_or_id, wrong_entity, speaker, date_role, self_contradiction, unsupported_note, omission, region, provenance, label, garbled`。
- `description` には型の説明だけを書く。記事の文を写さない。
- 読むときは、出力 → 出典の順に読む。前回の結果を先に見ない。

### `scripts/content_audit_score.py`
- `sheet.csv` を読み、群と `prompt_version` ごとに「誤りが 1 つ以上ある割合」と「mid 以上がある割合」を Wilson の 95% 区間つきで出す。型ごとの件数も出す。
- 今回の値 (基準):

| 群 | 誤りあり | mid 以上 |
|---|---|---|
| 記事の要約 | 52% | 28% |
| 事象ニュース | 85% | 48% (v7 25%、v9-slim 70%) |
| 台帳 | 40% | 35% |
| 日次の総括 | 5 件中 4 件 | - |
| Spotlight | 10 件中 8 件 | - |
| 本文の翻訳 | 27% | 7% |

- 読み方の注意: 20〜60 件の見本なので、10 ポイント以内の差は変化と呼ばない。区間が重ならないか、型ごとの件数が半分以下になったときに「良くなった」とする。
- テスト: `tests/unit/test_content_audit_sample.py::test_same_arguments_give_same_ids`、`…::test_output_has_ids_only`、`tests/unit/test_content_audit_score.py::test_unclear_is_excluded`、`…::test_wilson_interval`
- コミット: `feat(scripts): repeatable content audit sample and score`

---

## 除ける誤りの見込み (131 件のうち)

| 項目 | 2 巡目の調査 | 3 巡目の設計 | 変えた理由 |
|---|---|---|---|
| CT-01 | 4 | 4 | - |
| CT-02 | 19 | 19 | - |
| CT-03 | 5〜6 | 4〜5 | 人数の対象が少ない。状態の変化は残る |
| CT-04 | 約 5 | 0 | 語表が使えない |
| CT-05 | 5 | 5 | - |
| CT-06 | 3〜4 | 3 | 先頭の欄の当たりが少ない |
| CT-07 | 2〜3 | 2〜3 | - |
| CT-08・09 | 約 5 | 4〜5 | 訳した主体は判定しない |
| CT-10〜12 | 約 5 | 5 | - |
| 合計 | 約 55 | 45〜50 | shadow の検査器が全部通った場合 |

検証役のモデルが無いと残るもの: 向きと主体の逆転、状態の変化、出来事の混同、記事の要点の落とし。

---

## 作業の順

記号: D = 本番への配備、W = DB の書き込み、F = 旗か設定の変更、H = ホストの変更。D・W・F は利用者の承認が要る。

| 順 | 作業 | 理由 | 印 |
|---|---|---|---|
| 1 | CT-02 | 1 つの分岐で最も多くの誤りが消える | D |
| 2 | CT-01 (a) | 誤った傾向の文を止める。(b) に依存しない | D |
| 3 | CT-06 (a) 版の正規表現 | 事象の作り直しの前提 | D |
| 4 | CT-10 | 旗が要らず独立している | D |
| 5 | M13 の土台 → CT-12 | 最初の利用者で土台を確かめる | D・W |
| 6 | CT-05 (a)(c) と行の掃除 | 誤った主体が台帳と総括へ広がるのを止める | D・W |
| 7 | CT-01 (b) と補完 (JB-10 の後) | 同じ関数を JB-10 も変える。先に JB-10 | D・W |
| 8 | 公開済みの 3 件の訂正 | 3・7 が本番にあること | W |
| 9 | CT-07 (b) seed の絞り込み | 期日を過ぎた判定。コードの変更なし | F |
| 10 | CT-03、CT-06 (b)、CT-08 を shadow で | 同じ 2 つの呼び出し場所を使う | D・F |
| 11 | CT-09、CT-05 (b) を shadow で | M8 と場所が重なる。M8 が先なら `summarize_article` の中に置く | D・F |
| 12 | CT-07 (a)、CT-11、CT-04 の問い、チャットの検査を shadow で | 当たりが少なく、測定に時間がかかる | D・F |
| 13 | 監査のスクリプト | 次のモデル切替か、2027 年 1 月の最初の週までに要る | なし |
| 14 | 判定 (2027-01-31 まで) と有効化または削除 | M13 の線 | D・F |
| 15 | 2 回目の監査 | 直した効果を測る | なし |

ホストの変更は無い。1〜4 は 1 回の配備にまとめてよい。

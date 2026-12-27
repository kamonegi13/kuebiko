# 事象ニュース n21 の教師の形 (eventnews-v8) — 設計 (2026-11-28)

> 状態 (2026-12-28 棚卸し): Merged/built: eventnews/v8_rows.py, subject_gate.py, refine_v8.j2; EVENTNEWS_SUBJECT_SCHEMA registry prod 1

- 状態: **設計のみ**。本番のコード・旗・教師データは変えていない。実装は打ち手ごとに事前登録してから
- 発端: [eventnews_error_reduction.md](eventnews_error_reduction.md) §4〜5。判定済み 44 案 (大きな事象 24・小さな事象 20)
  のうち **31 案 (70%) に事実の誤り**。段階の目標は「n21 の切替時に誤りを含む案 ≤ 50%」([accuracy_targets.md](accuracy_targets.md) §4.5)
- 範囲: 行の形を 3 点だけ足す。(A) 行ごとの主体 (既存の枝を継ぐ)、(B) 相違の行の両側の出典、(C) 行の日付とその日付の役割。
  あわせて (D) 不明点と事実の照合を **shadow の検査**として置く。時系列の先抜き (§2-4) は本設計の外 (C はその手前の最小の一歩)

## 0. 今あるもの (11-28 に実物で確認)

| 所在 | 中身 |
|---|---|
| main `src/eventnews/models.py` | `FactItem` = text / source_index (0 = 未指定) / paragraph / section。`EventNewsDraft` の discrepancies も `FactItem` (出典は 1 つだけ)、unknowns は `list[str]` (出典なし) |
| main `src/eventnews/fact_anchor.py` | v7 の `AnchoredFactItem` (+anchor)。関門 = anchor の長さ・在否、留保語の引き継ぎ、数値の裏付け (discrepancies は全記事を照合範囲に) |
| main `prompts/eventnews/refine_v7.j2` | discrepancies は「ソース間の相違、または『どの媒体も特定していない』という不在の主張」を 1 行 1 出典で書かせる。単一記事では「相違は存在しない」。unknowns は「原文に書いてある事項を書かない」と指示だけ |
| 枝 `feat/eventnews-v8-subject` (未マージ、4 コミット、11-15〜16) | e4a83d72 帰属の関門 `EVENTNEWS_ENTITY_GATE` (`entity_grounding.py`) / ac549658 eventnews-v8 = `SubjectFactItem` (v7 の行 + `subject`)・`SubjectEventNewsDraft`・`refine_v8.j2`・`subject_gate.py` (subject_unsupported / subject_far_from_anchor (±1,500 字) / subject_mismatch:article・other_name)・旗 `EVENTNEWS_SUBJECT_SCHEMA=0\|1` (FACT_ANCHOR=1 のときだけ効く、既定 0) / ae0b2eab 教師の誤検出の許容 (違反 220 → 73 行、**教師と同じ標本で調整** = 楽観的) / 4ebadf09 採点 `scripts/eval_eventnews_entity_gate.py`。変換 `scripts/n21_build/eventnews_v8_teacher.py`。設計の記録 `docs/eventnews_attribution_gate.md` (枝の側) |
| `data/mlx/n21_teacher/eventnews/v8/fixed/` | n21 の事象ニュースの教師の元 (一意 756 行 = train 2,184 + valid 28 位置、7,973 行、主体つき・未解決 0)。DECISIONS.md の 4 行の差し替えが未適用 |

枝の分岐点 (9a79e188) の後に main は `EVENTNEWS_DRAFT_FIXES` (7daea6aa、「1 媒体のみ」の節・夏時間) などを足している。
v8 の実装は枝を main に取り込み直してから行う (§6)。

教師の構成 (今回数えた): 構成記事 1 件 316 行・2〜3 件 411 行・4〜8 件 29 行・**9 件以上 0 行**。
discrepancies は 584 行 (409 教師行)。うち複数記事の教師行 350 行に 514 行、単一記事に 70 行 (59 行は不在の主張の形か出典 0)。
unknowns 4,035 行。facts・caveats の text に「M月D日」がある行 879 (342 教師行)、うち 841 行はその月日が出典の本文に明示されている。

## 1. 誤りの型と、この設計が狙う分 (判定済み 44 案)

数は「2 回の判定とも報告した案」(小さな事象、[replay_prereg/eventnews_small_event_errors.md](replay_prereg/eventnews_small_event_errors.md)) と、
大きな事象の §1 の型分け (15 案、判定の理由の全件読み) の和。1 案に複数の型がありうる。

| 型 | 大 (24) | 小 (20) | 計 | 打ち手 | 決定論 / 学習 |
|---|---|---|---|---|---|
| 主体の取り違え | 6 | 9 | 15 | A (subject) | 関門は決定論、正しい subject を書くのは学習 |
| 時期・段階の取り違え | 7 | 5 | 12 | C (日付の役割)。段階 (予定 ⇔ 済・修正の後も悪用) は対象外 | 同上 |
| 作り出した相違 (同じ記事の中の 2 記述を相違に) | 1 (付け足しに計上) | 6 | 7 | B (両側の出典) | 関門は決定論 |
| 既知の事実を不明点に | — | 3 | 3 | D (照合、shadow) + 教師の直し | 検査は決定論 (誤検出未測定)、本命は学習 |
| 付け足し・言い過ぎ・版番号の取り違え | 8 | 8 | — | 対象外 (既存の数値の関門・留保語) | — |
| 1 媒体のみ | 3 | 0 | 3 | 対象外 (`EVENTNEWS_DRAFT_FIXES` で本番済み) | — |

届く範囲の注意 (判定の引用を草稿の欄に照合した):
- 主体の誤り 9 案 (小) のうち 8 案は facts・discrepancies の行にあり v8 の関門が見られる。1 案は BLUF・要点だけ (欄に anchor が無く届かない)。
  多くは「記事の整理・注意書きを当事者の発言にする」型 = `subject_mismatch:article`。ただし関門が止めるのはモデルが
  subject を正直に `[記事]` と書いたときだけで、subject ごと当事者にされると止まらない (学習で直す部分)
- 作り出した相違 6 案のうち 4 案は、行の `source_index` が 2 つの記述の両方を含む記事を指していた (残り 2 案は片側が本文の無い記事・別の記事の記述の読み違い)。今の形ではもう片方の出典が無く検査できない
- 時期・段階 5 案 (小) の中身: 報告の時期を行為の時期にした 1 (研究者の報告月を作戦の月に、1 案に 2 行)・確認日と公表日の取り違え 2・
  「予定」のまま書いた (後の記事で済) 1・期間の起点の誤り 1。C が届くのは前 2 型 (日付の役割) の 3 案。予定 ⇔ 済は記事をまたぐ状態の更新で、時系列の先抜きの課題
- 目標との距離: 44 案で ≤ 50% にするには誤りを含む案を 31 → 22 以下に減らす (9 案を誤りなしにする)。小さな事象で
  狙った型だけを持つ案は多く見て 5〜6 案で、**全部が効いても小さな事象は 50% 前後**。段 1 の目標は届くかどうか五分と見る

## 2. スキーマ (eventnews-v8 の再定義)

v8 は本番で一度も出力していない (旗 0 のまま) ので、版の名前 `eventnews-v8` を A〜C 込みで定義し直す (v8a/v8b に分けない)。

```text
facts / caveats の行 (FactRowV8)    = AnchoredFactItem + subject + date + date_role
discrepancies の行 (DiscrepancyV8)  = text, kind, source_a, anchor_a, source_b, anchor_b, subject, paragraph, section
unknowns                            = list[str] (形は変えない)
```

- `subject`: 枝のとおり (原文の表記 / `"[記事]"` / `""`)。意味・関門は `subject_gate.py` のまま
- `date`: その行の text が述べる日付。`"YYYY-MM-DD"` / `"YYYY-MM"` / `""` (日付を述べない行)。**本文に明示された日付だけ**
  (相対の「火曜日」等は出典の報道日を基準に日本時間で解決したものを書く — 記事の日時の約束 (`feat/article-time-contract`) に合わせる)
- `date_role`: `"event"` (行為・発生・確認の日) / `"report"` (公表・報告・報道の日) / `"plan"` (予定の日) / `""` (date が空)
- 報道日はモデルに書かせない (コードが出典の記事の `ts` から持つ)
- `kind`: `"conflict"` (2 つの記事が食い違う) / `"absence"` (どの記事も特定・確認していない)
- `source_a` / `source_b`: conflict は 1-based の両側の出典、absence は両方 0。`anchor_a` / `anchor_b` は各側の原文の逐語 20〜120 字
  (absence は `anchor_a` だけ、`anchor_b` は `""`)
- subject は discrepancies では a の側だけ (b 側の subject は持たない。最小にするため)
- 表示・保存はしない (anchor・subject と同じく `to_plain` で捨てる)。§5

## 3. 関門 (決定論)

### 3.1 相違の行 (`discrepancy_gate.py`、新規、v8 の旗で on = 落とす)

conflict の行は次のどれかで落とす (理由を `AnchorIssue.detail` に残す):
1. `same_index`: source_a == source_b、どちらかが 0・範囲外
2. `same_outlet`: 両側の記事の媒体 (`feed_title` を正規化) が同じ (同じ媒体の第一報と続報の食い違いは相違ではなく続報 = facts の側)
3. `anchor_a_not_found` / `anchor_b_not_found`: 各 anchor がその側の記事の本文に無い (`fact_anchor._anchor_found` を再利用)
4. `number_unsupported`: text の数値が a ∪ b の本文に無い (今の「全記事」より狭める)

記録だけ (落とさない): `anchor_b_in_a` = b 側の anchor が a の記事にも在る (同じ記事に両方の記述 = 作り出した相違の兆候)。
件数を見て落とす規則にするかを決める。absence の行は anchor_a がどこかの本文に在ること (v7 の出典 0 の規則) だけ。
単一記事の事象では conflict は 1 で必ず落ちる (v7 の指示「相違は存在しない」を構造で守る)。

### 3.2 日付 (`date_gate.py`、新規、旗 `EVENTNEWS_DATE_GATE=0|shadow|1`、既定 shadow)

facts・caveats の行で date が空でないとき:
1. `date_unsupported`: date (月日、月だけなら月) が出典 [N] の本文に明示されていない (`data/eval/eventnews_date_gate/probe.py` の
   日付の取り出し — 日本語・英語の月名・ISO を共通部品にする)。相対の語 (yesterday / 火曜日 等) が本文に在り、date が報道日の 7 日前以内なら通す
2. `date_role_conflict`: 本文で date の前後 40 字に報告の語 (reported / announced / disclosed / first reported / 公表 / 発表 / 報告)
   しか無いのに date_role が event、または予定の語 (will / scheduled / plans to / 予定) しか無いのに plan 以外
3. `text_role_conflict`: date_role が event なのに text がその日付に公表・発表・報告の述語を付けている (確認日を発表日にした型)、
   または report なのに text がその日付に行為の語 (攻撃・使用・作戦・侵入) を付けている (報告月を作戦月にした型)
4. `text_date_mismatch`: text の月日が 1 つだけで date と違う

v8 の構造の検査 (`same_index` 等) と違い 2・3 は語の照合で誤検出がありうるので、shadow で件数を取り、§7 の測り方で on を決める。

### 3.3 不明点と事実の照合 (`unknowns_check.py`、新規、旗 `EVENTNEWS_UNKNOWNS_CHECK=0|shadow`、既定 shadow、落とす経路は作らない)

unknowns の行 u ごとに:
- 鍵 K(u) = 識別子 (`identifier_match` の cve / ip / hash / domain + 版番号 `\d+\.\d+(\.\d+)*`) ∪ 名前 (`claim_grounding.extract_terms`、一般語を除く)
- 問いの種類 Q(u) = 語の辞書で 1 つ以上: 修正 (修正版・パッチ・更新・リリース) / 悪用 (悪用・攻撃・PoC・実証) / 帰属 (帰属・攻撃者・アクター) /
  規模 (件数・被害・影響範囲・台数) / 経路 (侵入経路・原因) / 条件 (条件・構成)
- `unknown_vs_fact`: facts・caveats の行 f が K(u) と 1 つ以上の鍵を共有し、Q(u) と同じ種類の語を含み、否定・予定の語
  (予定・見込み・未・していない・not yet・no) を含まない → 印
- `unknown_vs_body` (参考の腕): 同じ条件を構成記事の本文の**同じ文**に当てる
- 鍵が 0 の u (「日本の組織への影響」等) は判定しない

見込み: 小さな事象の 3 案のうち、答えが facts の行に在ったのは 1 案だけ (残り 2 案は草稿が後の記事の事実を facts に入れていない)。
facts だけの照合では回収が低く、本文の腕は鍵がほぼ必ず本文に在るため誤検出が多いはず。**どちらも shadow の記録に留め**、
本命は教師で「本文に答えがある不明点を書かない」を学ばせること (§4)。

## 4. 教師の作り方 (n21)

元は `v8/fixed` (756 行、subject 済み)。DECISIONS.md の 4 行の差し替えを先に当てる。外すのは直しても関門を通らない行だけ (11-12 の方針)。

| 段 | 対象 | 方法 | Opus 呼び出し (見積もり) |
|---|---|---|---|
| B-1 決定論 | 単一記事の discrepancies 70 行 | 不在の主張の形か出典 0 の 59 行 → absence (source 0/0、anchor_a = 今の anchor)。残り 11 行は Opus へ | 0 |
| B-2 書き換え | 複数記事の discrepancies 514 行 (350 教師行) + B-1 の残り | 教師行ごとに 1 回: 行を conflict / absence に分け、conflict は source_a・anchor_a (今の行) に source_b・anchor_b を足す。**両側が同じ記事・同じ媒体なら行を消す** (作り出した相違を教師から抜く)。消した行は changelog に残す | 約 355 |
| C-1 決定論 | 月日のある facts・caveats 879 行のうち本文に明示の 841 行 | date = 本文の月日 + 出典の年。date_role は 3.2 の 2 の語で決まる行だけ自動で付け、決まらない行は C-2 へ | 0 |
| C-2 書き換え | 本文に明示の無い 38 行 + role が決まらない行 | B-2 と同じ呼び出しに束ねる (342 教師行のうち B-2 に入らない行だけ別に呼ぶ) | 約 190 (B-2 と重ならない教師行) |
| D-1 照合 | unknowns 4,035 行 | 3.3 の 2 腕を当てて印の付いた行だけ、B-2・C-2 の呼び出しで「本文に答えがあるか」を判定させ、あれば消す (facts へ足すかは書き換えで決める) | 束ねて +20 程度 |
| 確かめ | 書き換えた教師行から 40 行 | 独立の Opus の点検 (相違の両側・日付の役割・消した不明点が正しいか)。違反は直す | 40 |
| 再呼び出し | 関門 (3.1・3.2) を通らない教師行 | 1 回だけ直させる。通らない行は外す | 約 60 (1 割) |

合計 **約 665 回** (B-2 355 + C-2 190 + D-1 20 + 確かめ 40 + 再 60)。対象の教師行は「相違か月日のある行を持つ」544 行 (756 行中)。
11-17 から Pro の枠のため、**段 1 = A + B (約 455 回、B-2 + 確かめ + 再)** と **段 2 = C + D (約 210 回)** に分けられる。
対照例 (同じ記事に組織が複数出る事象を層化して増やす、枝の §2.4) は件数を決めていない (§8)。

組み立て: `scripts/n21_build/eventnews_v8_teacher.py` を拡張し、v8 のプロンプト (§6) で入力を描き直して completion を
`SubjectEventNewsDraft` 拡張の正規形 (`completion_json`) で書く。学習の形の検査 `scripts/sft_gate_n20_schemas.py` に 3.1 と 3.2 を足す
(本番と同じ関数を呼ぶ)。教師にも 3.1 を当てて違反 0 を確かめてから組む。

## 5. 後方互換と旗

- 保存の形 (`EventNewsDraft` / `FactItem`、body_json) は**変えない**。v8 の `to_plain`: facts・caveats は今と同じ (date・date_role・subject を捨てる)。
  discrepancies の conflict → `FactItem(text, source_index=source_a, paragraph=1, section="what")`、absence → `source_index=0`。
  古い版 (v6・v7) の描画・公開面の書き出し・STIX はそのまま読める (`event_item_versions.prompt_version` で版を区別)
- `FactItem` に欄を足さない (v6 の構造化出力の schema が変わり n20rd が未学習の欄を返さなくなるため)。source_b・date を
  画面に出す・時系列の先抜きの材料に保存するかは §8 の未決
- 旗: **`EVENTNEWS_SUBJECT_SCHEMA` を v8 の形の唯一の切替として残す** (名前は DECISIONS.md と枝が参照済み。意味を「v8 の形 = subject + 相違の両側 + 日付」に広げ、
  `config/runtime_flags.yaml` の説明を更新)。3.1 と主体の関門は v8 の構造の一部なので同じ旗で落とす。3.2・3.3 は誤検出が未測定なので別の旗
  (`EVENTNEWS_DATE_GATE` 既定 shadow・`EVENTNEWS_UNKNOWNS_CHECK` 既定 shadow)。戻しは n21 のモデル割当と組で (DECISIONS.md 2b のとおり)

## 6. n21 の切替で本番のコードが変えるもの

| ファイル | 変更 |
|---|---|
| (枝の取り込み) `src/eventnews/subject_gate.py`・`entity_grounding.py`・`anchored_generator.py`・`generator.py`・`runner.py`・`src/tools/n20_flags.py` | `feat/eventnews-v8-subject` を main へ。分岐の後の main の変更 (DRAFT_FIXES 等) と衝突を解く |
| `src/eventnews/fact_anchor.py` | `FactRowV8`・`DiscrepancyV8`・v8 の draft、`to_plain` の写像、`_line_findings` に相違・日付の検査を足す |
| `src/eventnews/discrepancy_gate.py` / `date_gate.py` / `unknowns_check.py` | 新規 (§3)。日付の取り出しは probe.py から共通部品へ |
| `prompts/eventnews/refine_v8.j2` | 相違の行の例 (conflict / absence)・date / date_role の指示と例 2 つ (報告の月 ⇔ 行為の月、確認日 ⇔ 公表日)。旗 0 の v7 のプロンプトは不変 (sha256 の固定テストを維持) |
| `src/eventnews/anchored_completion.py` | 教師の収穫の completion を v8 の形で再付着 (`_reattach` を相違の行に対応) |
| `src/eventnews/runner.py` | log `eventnews_fact_anchor_gate` に相違・日付・不明点の件数 (本文なし)。3.3 は shadow のログだけ |
| `config/runtime_flags.yaml`・`docker-compose.yml`・CLAUDE.md §7 の変更ログ | 2 つの新しい旗と v8 の旗の意味の更新。shadow の 2 つは `SHADOW_EVENT_ALLOWLIST` に足す |
| `src/tools/model_registry.py`・`task_prefix.py` | n21 の登録 (印) — モデル側の切替 (本設計の外) |
| `scripts/sft_gate_n20_schemas.py`・`scripts/eval_eventnews_entity_gate.py` | v8 の行の検査と採点 (相違・日付の違反を種類ごとに数える) |
| `src/ui/services/fill_rate_audit.py` | 新しい列は足さないので登録なし (shadow の件数は shadow_events) |
| tests | v8 の schema・`to_plain`・3 つの関門の単体テスト、旗 0 で v7 と同一の固定 |

## 7. 評価 (n21 の後)

- **主の物差し**: 判定済みの 44 事象 (`data/eval/eventnews_select_recent` の 12 事象 × 2 選抜 = 24 案 と `data/eval/eventnews_small_1128` の 20 案)
  を n21 + v8 (旗 1) で生成し直し、同じ盲検 (Opus 5.5 高・構成記事の本文つき・各案 2 回、`judge2.py` / `judge.py`、2 回とも報告で誤り) で数える。
  先に教師と 44 事象の重なり (記事の共有) を閉包で調べ、重なる事象は外して数を併記する。線 = **誤りを含む案 ≤ 50%** (段 1)。
  型別に 44 案の表 (§1) と比べる。Opus 88 回
- **確かめ**: 新しい標本 20 事象 (切替の後の生成、層 2〜3 / 4〜8 で各 10、seed を事前登録) を同じ手順で。Opus 40 回。主の物差しは
  過去の誤りを見て打ち手を選んだ標本なので、合否はこちらを併記して読む
- **関門の誤検出**: 新しい標本の出力で 3.1・3.2・3.3 が落とした (または印を付けた) 行を最大 40 行抜き、Opus に「落とすのが正しいか」を裁定させる。
  on の条件は**落とす行の誤り 1 割未満** (枝の §2.4 と同じ線)。3.3 は facts 腕・本文の腕を別に数える (適合率と Wilson 区間)。回収は判定の理由に
  対応づけた行で数える。Opus 40〜50 回
- 開発用の dev 集合 (`data/eval/n21_eventnews_dev`) は関門の調整に使ってよい。合否には使わない
- 評価の合計: Opus 約 170〜180 回。教師の 665 回と合わせて約 840 回

## 8. 未決 (利用者の判断)

1. **Opus の枠**: 教師の書き換え約 665 回 + 評価約 175 回。段 1 (A + B) だけで n21 を組み、C・D は n22 へ送るか
2. **大きな事象の教師が 0 行** (9 件以上)。誤りは大きな事象でも 62%。選抜 (SELECT_RECENT) の後の 8 件の入力で教師を足すか (足すなら Opus 追加 約 50〜100 回)
3. **同じ媒体の食い違いを落とす** (3.1 の 2): 第一報と続報の食い違いは相違ではなく続報とする方針でよいか
4. source_b・date を保存して画面・時系列の先抜きに使うか (今の設計は捨てる。保存するなら `FactItem` でなく別の列・表が要る)
5. 3.3 は shadow の記録だけでよいか (誤検出の測定の後に落とす経路を作るかは別に決める)
6. 主体の誤りのうち BLUF・要点にあるもの (今回 1/9 案、EVAL-N20 では 16 件) は v8 でも届かない。要点の各文に facts の行番号を持たせる別の設計に回すか

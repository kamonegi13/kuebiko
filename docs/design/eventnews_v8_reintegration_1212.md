# 事象ニュース v8 (主体・相違の両側の出典・日付の役割) の main への取り込み計画 (2026-12-12、structure_redesign_1212 §7 の W7)

> 状態 (2026-12-28 棚卸し): merged 3396ba21 (12-20); refine_v8.j2, subject_gate.py in tree; EVENTNEWS_SUBJECT_SCHEMA prod 1

- 状態: 計画 (読み取りだけの調査、merge は未実行)。

## 1. 枝と衝突
- 取り込む枝は **`feat/n21-v8-gate`** の 1 本。`feat/eventnews-v8-subject` の 4 コミットの上に 4 コミットを積み、前者を完全に含む。分岐点 9a79e188、main はその後 687 コミット先。
- `git merge-tree --write-tree main feat/n21-v8-gate`: **衝突は `tests/unit/test_file_catalog.py` の 1 件だけ** (両側の追記を並べれば解ける)。CLAUDE.md・docker-compose.yml・generator.py・n20_flags.py・file_catalog.py は自動マージで通る。
- main が変えたファイルとの重なり: generator.py は main が +8/-2 (自動マージ)、draft_fixes.py は main が +86 で枝は触らない、models.py・fact_anchor.py・anchored_generator.py・runner.py は main に変更なし、prompts/eventnews/ は枝が refine_v8.j2 を足すだけ。
- **取り込んでも本番の出力は変わらない**: `EVENTNEWS_SUBJECT_SCHEMA` は既定 0 (FACT_ANCHOR が on のときだけ効く)。v8_gate・date_gate・discrepancy_gate には実行時の配線が無い。runner.py の変更はプロンプト版の選択だけ。

## 2. 枝が足すもの
| 区分 | 追加物 | 旗・既定 |
|---|---|---|
| 型 | SubjectFactItem・SubjectEventNewsDraft・FactRowV8 (date・date_role)・DiscrepancyV8 (kind・source_a/b・anchor_a/b・subject)・EventNewsDraftV8・to_plain_draft | `EVENTNEWS_SUBJECT_SCHEMA` (0/1、コード・compose とも 0)。後の 4 つは配線なし |
| 検査 | entity_grounding.py (entity_unsupported・entity_far_from_anchor) | `EVENTNEWS_ENTITY_GATE` (コード既定 0・compose 既定 shadow。shadow はログ件数のみ) |
| 検査 | subject_gate.py・discrepancy_gate.py (same_index・same_outlet・anchor 不在・数値)・date_gate.py・v8_gate.py | 配線なし (教師と学習の関門だけが使う) |
| 生成 | refine_v8.j2・anchored_generator.py (+118、PROMPT_VERSION_V8) | v8 の旗が on のときだけ。v7 のプロンプトは不変 |
| 教師・学習 | eventnews_v8_teacher.py (423 行)・sft_gate_n20_schemas.py (+107)・eval_eventnews_entity_gate.py | スクリプトのみ |
- 枝の 4 コミットのうち `71fa1a2c` (数値照合の修正: 1万6000 の桁の重ね・`3 to 7 million` の共有桁) は fact_anchor.py の共通部分に効く。**旗に関わらず v7 の number_unsupported の挙動が変わりうるため、取り込み時に固定標本で前後を比べる**。
- 設計書 §3.3 の `unknowns_check` と `EVENTNEWS_DATE_GATE` は、どちらの枝にも実装が無い。

## 3. 取り込み計画
| 段 | 内容 | 規模 | テスト | 旗 | 戻し方 |
|---|---|---|---|---|---|
| 0 | `feat/n21-v8-gate` を main へ (衝突 1 件を解く) | 27 ファイル +4,517/-41 | 枝の単体テスト一式。旗 0 で v7 と同一 | SUBJECT_SCHEMA=0・ENTITY_GATE=shadow (compose) | 取り込みコミットを revert |
| 1 | 旧版 (v6・v7) の body_json を読むテスト | 約 100 行 | 旧保存行が EventNewsDraft で読める | なし | revert |
| 2 | v8_gate を runner へ配線し `EVENTNEWS_DATE_GATE` を shadow で新設 | 約 60 行 + テスト約 100 行 | 旗 0 で出力不変の固定テスト | `EVENTNEWS_DATE_GATE=0\|shadow` | 旗 0 |
| 3 | 生成プロンプトに v8 の schema (date・相違の両側) を接続 | anchored_generator・refine_v8.j2 | refine_v8.j2 の sha256 固定。旗 0 で v7 不変 | `EVENTNEWS_SUBJECT_SCHEMA` (**n21 の切替と同時**) | 旗 0 とモデル割当の版 revert を組で |
| 4 | 教師の形: eventnews_v8_teacher.py の拡張 (相違の書き換え・日付の付与) | 約 300〜400 行 | sft_gate_n20_schemas を通して違反 0 | スクリプトのみ | revert (教師は data/ に残る) |
- 段 0〜1 は「旗 0 で何も変わらない」ことを確かめるだけの段。取り込み前に確かめる 2 点: **FACT_ANCHOR の本番値** (`config/runtime_flags.yaml`)、71fa1a2c の影響。
- Opus: 段 4 の教師の付け直しが設計書 §4 の見積りで約 665 回 (主体・相違 約 455、日付・不明点 約 210)、1212 への再付与が別に約 30 回。

## 4. `FactItem` に `source_b` を足す型の案
- 設計書 §5 は保存の形を変えない (v6 の構造化出力の schema が変わると未学習の欄を返さなくなる)。足すなら: `FactItem.source_b: int = 0` を任意欄として足す (旧版 body_json は欄が無くても読める)。
  生成側の schema は別の型 (DiscrepancyV8) に分け、保存の型にだけ欄を持たせる。`to_plain_draft` の写像: conflict は source_index=source_a・source_b=b 側、absence は両方 0。旧行は source_b=0 =「両側の出典なし」。
- 注意: FactItem は公開面の書き出しや STIX でも読まれるため、禁止キー・許可キーの確認が要る (読み側は未確認)。
- **推奨**: 段 0〜3 は FactItem を変えずに進める。画面で両側の出典を見せる要件が決まってから別の変更で足す (設計書 §8-4 で未決)。

## 5. 1212 の 30 案に v8 の関門を当てる手順 (設計のみ、未実行)
- 標本 (`data/eval/eventnews_1212/`): facts 416・discrepancies 57・caveats 96・unknowns 163 行。誤りありは 2 回とも 24 案。指摘の型の合計 (2 回分): other 74・主体 27・付け足し 23・言い過ぎ 19・時期 17・1 媒体のみ 14。
- 指摘が草稿のどの欄に当たるか (4 グラム重なり 0.5 以上の概算、1 回目 / 2 回目): facts 28/25・discrepancies 20/23・caveats 11/13 は**関門が届く**。unknowns 12/13・bluf/key_points/headline 16/13 は**届かない**。
  → **関門に届く指摘は約 6 割**。言い過ぎ 19 件のうち 14 件は bluf・key_points で v8 では測れない。
- 草稿の行は text・source_index (1 つ)・paragraph・section だけで、anchor・subject・source_b・date が無いため、そのままは当てられない。
  - A (再付与なし、決定論だけ): 数値の裏付けを source_index の本文と全記事の本文の両方に照合/ text の月日が本文に無ければ印/ 構成記事の feed が 1 種類だけの案に相違の行があれば印 (same_outlet の代理)。作り出した相違は両側が分からず測れない。
  - B (再付与が必要): **草稿を固定し、各行へ anchor・subject・date を Opus に後付けさせる (約 570 行を案ごとにまとめて約 30 回)** が第 1 候補。後付けが Opus の出力なので測定は Opus の判断に依存する。
- 測り方 (行レベル): 指摘の引用を草稿の行へ割り当て (未割当は別に数え人が読む)・行の誤りラベルを「1 回でも」「2 回とも」で作り、関門ごとに「落ちた行のうち誤り行の割合」「届く欄の誤り行のうち落ちた割合」(Wilson 区間)。on の線は「落とす行の誤り 1 割未満」。
  verdicts.json は誤りの指摘だけで、正しい行の正解が無い (適合率は落ちた行を人が読んだ場合に限る)。標本 30 案の結果は見込みの値。

## 6. n21 の教師への影響・未確認
- 元の教師 `data/mlx/n21_teacher/eventnews/v8/fixed/` は 756 行 (構成記事 1 件 316・2〜3 件 411・4〜8 件 29・**9 件以上 0**)。相違の書き換えは複数記事の 514 行、日付の付与は 879 行。
  1212 の標本の 9 件以上 10 案は、教師が空白の領域を測ることになる (結果が悪くても v8 の関門の欠陥とは言えない)。
- 未確認: FACT_ANCHOR の本番値・1212 の members が本番のプロンプトの本文と同じか (summary のみの可能性)・学習の関門の追加で落ちる教師行の件数。設計書 §8 の未決 (Opus の枠・同じ媒体の食い違いを落とす方針・source_b と date の保存) は利用者の判断待ち。
- **推測**: 取り込み後も、1212 の誤り 24/30 は v8 の関門だけでは下がらない (関門が届く指摘が約 6 割・型 other の 74 件と bluf・unknowns の指摘が対象外)。

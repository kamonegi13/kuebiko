# s27 (次の S) の教師の組み立て計画 (2026-11-28)

11-28 に承認された判断を s27 の教師 (rb8) へ入れる計画。データは含めない (件数のみ)。
作業の詳細・道具は `data/mlx/s27_teacher/BUILD_PLAN.md` (gitignore)。親のデータセットは
`dataset_s26_rb7_sirword` (5,279 行)。既存のデータセットは書き換えず、新しいディレクトリへ組む。

## 1. 入れる変更と影響する行 (親で数えた値)

| # | 変更 | 影響する課題・行 | 作り方 |
|---|---|---|---|
| 1 | 要約の importance: 日本の組織の被害は外部攻撃か否かで分ける (v8r5 の文、[prereg](replay_prereg/rubric_v8r5_importance.md)。「原因が本文に無い被害の公表 = 外部攻撃」を含む) | summary の入力 1,024 行すべて / 出力の付け直し候補 82 行 (日本 × breach/incident の low 31・medium 51) | 入力 = 決定論 (節の逐語の挿入)。出力 = Opus |
| 2 | PIR 判定の見出しを SIR に (`PIR_JUDGE_SIR_WORDING`) | pir 434 行 | 確認のみ (434/434 が既に SIR の文面、旧語 0) |
| 3 | 軸から `recent_action` を外す (T9、[日時の約束](article_time_contract.md) §6) | axes 316 行 (親 313 + 新しい NA の行 3) の入力と出力 | 決定論 (欄 8 を消し番号を詰める、出力の鍵を消す) |
| 4 | CVE を IOC 検証から外す (`CVE_ENTITY_MODE`、feat/cve-not-ioc) | ioc_verify 218 行 (CVE の候補を含む 68) | 変更なし。IoC の教師は v4 のまま (旗と切り離す、11-16 の判断) |
| 5 | recap の発生日は null (`RECAP_EVENT_DATE_NULL` と同じ規則) | judgment の入力 390 行に 1 行 / 出力は既存の直し 21 行で揃う | 決定論 |
| 6 | T8: プロンプトの例外 3 種 (当局の発表・暴露サイト・勧告) の文を外す (決定論の規則が持つ) | judgment の入力 390 行 / 出力 28 行 (報道日で埋めた disclosed で本文に日付が無い行を null に) | 決定論 (+ 本文に日付があり残す 16 行は目視) |
| 7 | T5: 報道日を日本時間の日付に (`LLM_REPORT_DATE_TZ=jst`) | judgment 167/390 行 (43%) | 決定論 (published_at から再計算) |

既存の差分 (DECISIONS.md 11-16〜18) も同じ組み立てで当てる: judgment の直し 24 行・軸の直し 8 行・IoC v4 31 行・
重複判定の付け直し 6 行・新しい行 72 (軸 3・重複判定 69)。

## 2. 見つかった食い違い (判断が要る)

1. **要約の基準の土台が違う**。config の `summarizer_rubric_v8r5.yaml` は v8r4 (actionability の文) の写しに節を足したもの。
   一方 rb7 の要約の教師は `S24A_rubric_v8r7.json` (平たい深刻さ = triage と同じ基準) で組まれている (節の文字列で照合)。
   本番は `SUMMARIZER_RUBRIC_V8R4=1` で v8r4 の文が動いている (コンテナで確認)。s26 系は v8r7 で学び v8r4 で動いている。
   - 計画: s27 の基準 = **v8r7 + 日本の被害の節** (仮名 v8r8。10-28 の `S24A_rubric_v8r5.json` と 11-28 の config v8r5 の名前が衝突するので新しい名前)。
     切替で本番もこの文にすれば教師と本番が揃う。
   - 平たい基準の low (「暴露サイトへの掲載のみ」「小規模な事案」) と節 (掲載・小規模でも medium) が字面で食い違う。
     v8r5 の測定は v8r4 の土台でしか行っていないので、節に「上の判定基準より優先する」の 1 文を足し、付け直しの前に測る案を推す。
2. **軸の公開日**: 軸の入力の公開日は `recent_action` のためだけの入力。残すと `jst` で入力が約 4 割変わるが、軸の教師の行に
   記事の id がほぼ無く日本時間へ直せない → 公開日の行も外す案を推す (`--axes-drop-published` で件数は 316 行)。
3. **T8 の範囲**: 外した後は、発表の出所の記事 (当局・暴露サイト・勧告元) だけが決定論で報道日 + disclosed になる。
   報道媒体・Grok が発表を報じた記事 (28 行中 約 18) は null のまま (publication_event の範囲どおり)。
4. 試しに組んだ版の既存の関門 (`scripts/sft_quality_gate.py`): 軸の schema 316 件 (本番の `SeverityAxes` から欄を外せば消える)、
   要約 4 行がトークン上限 12,500 を超える (節で約 +430)、重複判定の新しい行 2 行が評価の guard に当たる。

## 3. Opus の付け直し (承認待ち、未着手)

| 段 | 内容 | 回数 |
|---|---|---|
| A | 節の文 (v8r7 の土台) の検証: 10 月の新しい標本 42 件 × 2 + 対照 60 件 × 1。線は prereg の 2 回目と同じ | 約 142 |
| B | 候補 82 行の importance の付け直し (2 回独立、割れた行は印を付けて人が見る。他の欄は変えない) | 約 164 |
| 計 | | 約 306 (A を省けば 164) |

## 4. 順番

1. 決めること (§2 の 1〜4、Opus の回数) を決める
2. 決定論の組み立て (P + 変更 2〜7、変更 1 の入力) → `dataset_s27_rb8_det`
3. A (節の検証) → B (付け直し) → `dataset_s27_rb8`
4. 関門 (既存 + §5) → 学習 → 評価 (未登録のモデルは印が学習と違う点に注意: 評価の前に `task_prefix` へ登録)

## 5. 関門に足す項目

| # | 内容 |
|---|---|
| G1 | 軸の行 (入力・出力) に `recent_action` が無い |
| G2 | 要約の importance 節が v8r8 の節と逐語で一致 (manifest に基準のファイルの sha256) |
| G3 | judgment の入力に例外 3 種の文が無く recap の 1 行がある / 報道日 = published_at の日本時間 |
| G4 | recap の行の event_date・basis・compromise_date が null |
| G5 | pir の見出し 3 か所が SIR・旧語なし |
| G6 | manifest に task_counts と provenance (重複判定の rubric 2 版・pair の行) |
| G7 | 軸の schema 検査を s27 の `SeverityAxes` (欄なし) で行う |

決定論の組み立ての dry-run では G1〜G5 の違反 0。

## 6. s27 の切替で入れる本番の変更 (いまは触らない)

| # | 変更 | ファイル・旗 |
|---|---|---|
| 1 | 要約の基準を v8r8 に | 新しい `config/prompts/summarizer_rubric_v8r8.yaml` + `src/prompts/rubric_store.py` の読み込み (V8R4 の旗の代わり)、テスト |
| 2 | SIR の文面 | `PIR_JUDGE_SIR_WORDING=1` (feat/pir-judge-sir-wording を先に merge)。戻すときも s27 と同時 |
| 3 | 軸から recent_action | `src/cti/severity_axes.py` (`SeverityAxes`・`EXTRA_FIELDS`・`BOOL_EXTRA_FIELDS`・3 つのプロンプトの欄と番号・欄の数・公開日)、`scripts/m3b_routing_replay.py`、`src/vocab/registry.py` のコメント、`tests/unit/test_severity_axes.py`・`test_staging_inputs.py`、教師の道具 `axes_prompt_v10` → v11。保存・staging は `EXTRA_FIELDS` 経由で自動。DB の列は残す。src/ に語が残らないことをテストで固定 |
| 4 | CVE の役割 | feat/cve-not-ioc を merge (shadow)。`CVE_ENTITY_MODE=1` は s27 と別に影の記録の後 |
| 5 | 報道日の日本時間 | `LLM_REPORT_DATE_TZ=jst` (judgment・軸・深刻さ C の入力) |
| 6 | judgment の版 3 | DB の judgment_rubric (例外 3 種の文を外し recap の 1 行)、`_PROMPT_TEMPLATE_LEGACY`・seed yaml も同文 (T7)。`RECAP_EVENT_DATE_NULL=1`・`EVENT_DATE_SOURCE_RULE_ONLY=1` を同時に |
| 7 | モデル | model_tiers の S (API)、`model_registry.RESIDENT_SLOTS`、`task_prefix` の登録 (`PREFIX_TRAINED_MODELS`・`STEP_TRAINED_ONLY_FAMILIES`)、`probe_thresholds.json`、`GEO_JUDGE_THRESHOLD_BY_MODEL` |
| 8 | 要約の基準 (11-28 改訂) | **v8r8 を DB の summarizer_rubric の新しい版として先に保存し、同じデプロイで `SUMMARIZER_RUBRIC_V8R4=0`**。s26r の切替でこの手順が抜け、教師 v8r7 / 本番 v8r4 の食い違いが起きた (replay_prereg/s26r_rubric_mismatch.md)。確かめ: 本番の要約の prompt を描画し、教師の行とバイトで比べる。v8r8 は rev3 (title_ja の規則の文も変えた) で、要約の**全節**をバイトで比べる |
| 9 | logprob の書式と印 | `decision_probe` の raw を Gemma 4 の区切りに (`<|turn>` / `<turn|>`、BOS なし)。印 `[task: geo_judge]`・`[task: pair_probe]` (新しい Step.PAIR_PROBE、dedup_pair_probe も)・pir の判定に `[task: triage]`。s27 系統だけ |
| 10 | 軸から 2 欄を追加で外す | recoverability・credential_compromise を SeverityAxes・EXTRA_FIELDS・3 つのプロンプトから外す (DB の列は残す)。AXES_RECOVERABILITY_FIX を退役 (旗・normalize_recoverability・shadow の許可リスト・registry・compose・CLAUDE.md の行・テスト) |
| 11 | **全課題のバイト比較** (切替の関門) | 課題ごとに、本番の関数で描画した入力 (プロンプトのテンプレート・合成の版・課題の印・logprob の書式・BOS・報道日の時間帯) と、教師の行を学習のテンプレートで組んだ文字列をバイトで比べる。1 課題でも違えば切替を止める |

## 7. ML の学び直し

SSoT は `src/tools/ml_s_dependency.RETRAIN_PLAN`: detect_model・deep_dive_model・severity_s3_model・pair_model・
relation_model・geo_rescue_model・pair_judge_v2。`recent_action` を特徴に持つ ML は無い (`config/models/*.json` に無く、
軸の特徴は 7 欄 + magnitude)。それでも軸・種別・問いの確率の分布が s27 で変わるので、全部を s27 の出力で付け直し、
モデルの切替と同時に差し替える (片方だけ戻さない)。

## 8. 状況 (11-28 夕、決定論の組み立てを実行)

承認: 軸の公開日も外す・重複判定の 2 行 (評価の guard に当たる) を外す・トークン上限 13,000・T8 は計画どおり。
**要約の基準は親のまま** (土台 v8r4 / v8r7 は別の測定で決める。節の挿入と Opus の付け直しはその後)。

- `dataset_s27_rb8_det`: 5,348 行 (親 5,279 − 直せない 1 行 + 新しい行 70)。
  直せない 1 行は judgment で、入力の本文が文字化けし、DB の本文も同じ化け方。
- **全行の突き合わせで、組み立ての不具合を 2 つ見つけて直した**:
  1. 報道日の置換位置のずれで judgment 167 行の入力が壊れていた
  2. 日付の照合が仏語・韓国語・日/月/年の表記を拾わず、2 行を誤って null にしていた
  - 突き合わせは「親から決めた箇所だけを変えた全文と一致するか」で照合する形にした。直した後の違反は 0
- 変えた行: 軸 316 (入力の欄・公開日、出力の鍵)、judgment 389 (入力の文と報道日)。
  T8 は null 26・残す 18。残す 18 行は本文の該当文を全件読み、どれも本文に同じ日付がある。
- 汚れの点検のやり直し:
  - judgment: 規則違反 0 (reported・recap の日付・本文に無い日付・侵害開始日)
  - 軸: recoverability の双方向の違反 0
  - IoC: v4 31/31
  - 重複判定: 付け直し 6/6、duplicate 51.8%
- 評価との重なり (s26・s27 の評価 48 ファイル、記事 id と題):
  - s27 で足した行と同じ課題の評価との重なりは 0
  - 課題をまたぐ重なりは 7 行 (軸の NA の新行 1・重複判定の新行 6)。うち 3 行を外す案を判断待ちにした
  - 親から引き継いだ要約の 4 行は評価の記事と同じ。うち 3 行は要約の基準の検証の標本でもある
- 関門: 既存の関門 + 軸の schema を s27 の形にした版 (組み立ての道具の中だけ、本番のスキーマは不変)。
  - 落ちるのは出どころの項目だけ (pair の meta なし・rubric の 2 版、rb7 と同じ型)。他の 11 項目は 0
  - 学習の `--max-seq` は起動の引数 (既定 12,500)。13,000 は H200 のピーク 80.7GB から収まる見込み
  - 上限を超えた行は学習が黙って捨てるので、節を入れたら `--max-seq 13000` を渡す
- Opus の付け直し (未着手): 2 回独立 + 敵対的な点検、食い違った行は本文つきの 3 回目で直す (そのまま残さない)。

## 9. 状況 (11-28 夜、dataset_s27_rb8_det2)

- **評価と重なる行を 37 行外した**。記事が 1 記事単位の評価と重なる行で、課題が同じか違うかは問わない。
  - 新しい行 7、親から引き継いだ行 30 (要約 21・組織名 4・triage 2・重複判定 2・IoC 1)
- **差し替え**:
  - 軸の NA 1 行: 評価・教師と重ならない記事から、同じ作り方で作った。Opus 2 回独立が一致し、点検の異議 0。
  - 重複判定 3 行 (duplicate 2・unclear 1): 最近の cluster 帯の組から付けた。**different 5 組は候補に無く不足**。
- **重複判定の unclear の基準を 1 つにした**: DECISIONS.md の dedup_unclear_v1。題から言えることだけを教え、本文で違うと分かるが題で区別できない組は unclear。
  - 手順: Opus で題だけの 2 回独立 + 本文つきの敵対的な点検。割れた・異議の 19 行は 3 回目で決めた。Opus は 49 回 (上限 120)。
  - 156 行の前 → 後: duplicate 83→75・different 63→49・unclear 10→32 (24 行が変わった)。
- **max-seq の関門**: 組み立てが全行を学習と同じトークナイザで数え、manifest の max_seq を 1 行でも超えれば失敗する。
  関門も manifest の値で上限を固定する。要約の節を入れるときは 13,000 が要る。
- 確かめ: 全行の突き合わせ 違反 0・汚れの点検 違反 0・関門は出どころ (rb7 と同じ型) だけ。
- **判断待ち (外していない)**:
  - ach 系 106 行: うち 79 行は評価と同じ状況の別の版、27 行は根拠の記事の共有だけ
  - 多記事の評価の根拠にだけ入る ach 以外の行: 56 行

## 10. 状況 (11-28 夜 (2)、dataset_s27_rb8_det3 = 5,241 行)

- ach 系で評価の状況と同じ状況の別の版の 79 行を外した (系列と根拠が同じで、実質同じ単位)。
- 外さずに記録した行は 83 行 (manifest の `eval_evidence_overlap`、記事 id 66)。
  - 多記事の評価の根拠にだけ入る記事単位の課題の行 56
  - 別の状況で根拠を共有するだけの ach 系 27
  - s27 の ACH の評価は、根拠にこれらの記事を含む状況を外した感度の測定も出す。
- 重複判定の different の差し替え 5 組を作った。
  - 候補: 題の手がかり (別の CVE・日付・版) で絞った cluster 帯の組で、評価・教師とは重ならない。
  - 付け方: 同じ手順で 6/6 が different で一致した。Opus 3 回。
  - 重複判定 164 行の内訳: duplicate 47.0%・different 32.9%・unclear 20.1%。
- 確かめ: 全行の突き合わせ・汚れの点検の違反 0。関門は出どころ (rb7 と同じ型) だけ。
  評価との重なりは記録した 83 行だけ。
- 11-28 の Opus は計 55 回。要約の基準の土台の判断を待って止めている。

## 11. logprob 判定の教師 (設計、11-28、Opus なし)

対象: 地政学の救済の問い QW/QC/QD と pir の判定・対の判定 v2 (定義の 4 択と今の問い)・配信直前の重複の問い (対の定義の問いと同じ)。
- **見つかった食い違い**: decision_probe の raw の入力は Gemma 3 の区切り (`<start_of_turn>`) で組んでいる。本番の S は Gemma 4 で、
  このトークナイザでは `<start_of_turn>` は区切りではなく普通の文字列になる。
  接頭辞を学習したモデルの logprob の判定は、学習と違う書式で読まれている。
  - 確かめの道具 (probe_roundtrip): 教師の行を学習と同じテンプレートで組むと、5 例とも今の本番と不一致、Gemma 4 の区切りにした案と一致した。
  - s27 の切替で書式を直す案。直すと問いの確率を特徴にする ML と較正値 (深刻さ C・地政学の学習版・対の判定 v2・probe_thresholds) を全部学び直す。
- 教師の入力は本番の関数で作り、組み立ての最後に全行を本番の入力と比べる。地政学は本番の入力の記録 (geo_rescue_shadow.input_text) を使う。
- 印は新しく `[task: geo_judge]`・`[task: pair_probe]` を提案 (今は地政学の問いに印が無く、対の問いは生成の pair と同じ印)。
- 正解の分け方 (連結成分・記事の単位、他の評価・教師と重なる記事は教師に置かない):
  - 対 976 組 → 評価 469 / 教師 169 / ML の学習 338
  - 地政学 549 記事 → 評価 120 / 教師 219 / ML の学習 210
  - 地政学の正解は記事ごとの救う / 救わないで、問いごとの答えは付け直しが要る
- Opus の見積もり (2 回独立 + 敵対的な点検 + 3 回目):
  - 最小 約 130 (地政学の教師 120 記事・地政学の ML の学習 +200)
  - **推奨 約 285** (混ぜ率 12% 以下。対の教師 +131・重複 80・地政学 50 記事・ML の学習の追加)
  - 最大 約 455
- ML: 地政学の学習版と対の判定 v2 は、s27 の確率で ML の学習の分だけを使って学び直す (RETRAIN_PLAN に明記)。
- 干渉の確かめ: logprob の行は 12% 以下にする。s27 の評価で次を見る。
  - s26 の全課題を同じ印・入力で比べる
  - 他の logprob 課題の AUC と P(Yes) の分布
  - (余裕があれば) logprob の行を抜いた対照
- 文字化け: det3 の全行を型ごとに走査し、triage 1 行 (Shift_JIS→GBK) だけを見つけた。
  塊ごとに戻すと置換文字なしで正しく戻ったので、次の組み直しで入力を差し替える (組み立ての段 T0、出力は不変)。

## 12. 状況 (11-28 夜 (3)、dataset_s27_rb8_det4 = 5,816 行)

- 要約の基準 v8r8 rev2: 新しい標本 (9 月 48 件) で事前登録の 3 線に合格。日本の被害の 75 行を付け直した (low→medium 11)。
  要約の全行に v8r8 の節。
- logprob 判定の教師 575 行 (全体の約 10%):
  - 対の定義の問い 257
  - 重複の定義 78
  - 地政学の 3 問 180
  - pir の判定 60
  - 全行を本番の Gemma 4 の書式と一致させてある
- 不具合の監査の決定論の直し: TTP の歯止め (21)・題のコピー (118、60 字超の 26 は判断待ち)・IoC のプロンプトの 1 文 (217)・関門 13/18 を追加
- max-seq は 13,200 (13,000 だと 1 行が超える)
- 残り:
  - ach / ach_aux の書き直し (別の担当) と org_identity の文脈の直し (本番の修正の後)
  - 関門 13 の 83 件はどちらも ach 系

## 13. 状況 (11-28 夜 (4)、dataset_s27_rb8_det5 = 5,896 行、`--max-seq 13200`)

- max-seq 13,200 を承認 (manifest の `max_seq` と学習の起動は `--max-seq 13200`。本文は切らない)。最大 13,108 トークン
- v8r8 rev3 (文言のみ): 日本語の原題は字数に関わらずそのままコピー、60 字の上限は訳した題だけ。
  title_ja の規則の文を要約 1,003 行で差し替え、題のコピーは 144 行 (rev2 で 60 字超として残した 26 行を含む)
- 地政学の教師に D の手掛かりの記事を 20 件足した (10 件ずつ、QD の確率の高い順、Opus 13 回)。
  QD の正例は 3 → **14** (目標 ~15)。logprob の教師は 655 行 (11.1%、上限 12% 以内)
- 確かめ: verify 違反 0 (要約は 2 節の外の入力が不変、出力は title_ja・TTP・importance だけ)・関門は出どころ (73) と ach 系 (83、書き直し待ち) だけ・評価との重なりは記録済みの行だけ
- 待ち: ach / ach_aux の書き直し (`ach_fixed_1128.jsonl`) と org_identity の文脈の直し

## 14. 状況 (11-28 夜 (5)、dataset_s27_rb8_det6 = 5,838 行)

- ach / ach_aux を書き直しの版に差し替え (306 行、直しても不合格の 48 行は外す)。関門 13 は 0 件
- org_identity の文脈を本番の窓の関数 (s27 と同時に旗 1) で 72 行作り直し、Yes の 44 行を Opus で確かめ直した (Yes 34・判断できない 10 は外す、Opus 17 回)
- 関門で落ちるのは出どころの項目だけ (pair の meta なし・rubric が 2 版の課題)。全行の突き合わせ・汚れの点検は違反 0
- (det7) 材料の記事が見つからない org 68 行を外した (432 → 366 行、Yes/No 0.49/0.51)。層 XS (別の組織の No) は比率が前の 78% に下がった (判断待ち)
- (det8) 層 XS の No を 20 行足した (同じ手順、Opus 11 回)。org_identity は 386 行、どの層も det6 の比率の 80% 以上

## 15. claim_support (FA、NLI 3 択) の教師の行 (12-03、別 jsonl・s27 本体 (det8) には未統合)

仕様は docs/claim_support_probe_v2_result.md §5 (ii)。印 `[task: claim_support]`、user = 印 + `_question_with_choices(fa_question(文, article_block(1, 記事)), (A,B,C))`、
assistant = `{"answer": "A|B|C"}` (A = supported / B = contradicted / C = not_stated)。1 行 = (文, 記事 1 件)、全行が `probe_roundtrip` (Gemma 4 の書式) を通る。

- 出力: `data/mlx/s27_teacher/claim_support/rows.jsonl` (基本、本文を含むのでローカルのみ)。組み立て: `collect.py` → `select_items.py` → `label.py` (Opus) → `fix_labels.py` → `build_rows.py` → `drop_overlaps.py`。
  行の型は `probe_rows.claim_support_rows()` (`build()` には入れていない)。`gate_s27.py` に課題 claim_support の出力の検査 (答え ∈ A/B/C) を足した。
- Opus (基本): **660 回** (計画 600 + 1 割、上限 700 以内。bridge への生成 1 回ごとに共有カウンタ budget.json を進めた。構造化出力の再試行の追加分は 0)。
  1 呼び出し = (文, 記事 1〜3 件) の記事ごとの verdict、独立 2 回 (2 回目は記事の並びを逆に)。文 330 (自然 285 + 補充 50 を含む。数値の作り替え 35 を別に)。
- ⚠ **label.py の不具合と直し (12-03)**: 2 回目の番号の戻しが、見出しが `[記事N]` で始まる記事 (日次の要点・台帳) で元の番号を使うべきところを提示の位置で戻していた
  (article_block は `[記事` で始まる見出しの番号を保つため、並びを逆にすると Opus は元の番号で答える)。3 件の文で 2 件が入れ替わり、**偽の食い違い**が増えていた
  (位置戻しで一致した行は正しいので、誤ったラベルは出ていない)。Opus は呼ばずに `fix_labels.py` で 149 項目の 2 回目を戻し直した (3 件の文は元の番号の対応で 400/411 一致)。
  label.py は見出しを提示の位置で振り直すように直した (top-up から有効)。**食い違いの率は直す前 16.5% → 2.0%**。
- 食い違い (直した後): 記事ごとの判定 704 組のうち verdict の食い違い 14 (2.0%)・どちらかが boundary 130 (18.5%) = 144 組 (20.5%) を外した。
- 出どころ (遮断の後): 事象ニュース n20rd v7 の facts × 引用先 + 同じ事象の別の記事 / 日次の要点 × 記事 ≤3 (10-27〜11-12 の P0-11 の期間と 320〜338 を除く) / 台帳の改訂の文 × 根拠 ≤3 (評価に出る状況を除く、文との重なりの上位)。
- 数値の作り替え (kind=perturb_number): 元の文の最初の 2 桁以上の数を 1.5 倍 + 端数 (年は ±1〜2) に変え、引用先 1 記事だけで Opus が全数を判定 (27 行 = B 18・C 9。作り替えが A になった行は無し)。
  ⚠ この版は日付の一部の数 (「11月」→「21月」・「28日」→「43日」) も変えていた。あり得ない値は現実の矛盾でなく表面の人工物を教えるので、12-03 に決定論で除いた (`perturb_valid.py`: 新しい文にだけ月 13 以上・日 32 以上・存在しない日付・年の化け・時刻の化けがあれば不採用、Opus なし)。
  **外した行 3 (B 1・C 2)**、基本は 513 → 510 行。生成側も直した: `select_items.perturb` は日付・時刻の単位の直前の数を変えず、`select2.py` は採用前に妥当性を確かめ、`finalize_topup.sh` は top-up の行に `drop_invalid_perturb.py` を当てる。日付の作り替えは別の妥当な日付 (日 ±3) にだけ変える。
- 行数 (基本、遮断・guard・関門・あり得ない値の除去の後、510 行)

  | 層 | A | B | C | 計 |
  |---|---|---|---|---|
  | 事象ニュース | 97 | 13 | 69 | 179 |
  | 日次の要点 | 51 | 6 | 155 | 212 |
  | 台帳 | 12 | 8 | 99 | 119 |
  | 計 | 160 | 27 | 323 | 510 |

  種別: 自然 434・自然 (A の補充、引用先 1 記事) 52・作り替え 24。A:B:C ≈ 5.9:1:12。
- 遮断: `check_eval_disjoint.py` は 0 件 (外した行 = 評価集合に出る題・既存の guard に当たる 47 行)。claim_probe_v2 の判定集 (文・記事の題) との重なり 0 (510 行で確認)。
- 関門 (`gate_s27.py`、確認用の `data/mlx/dataset_s27_claim_fa_only`): PASS (1〜13・18 すべて違反 0)。

### 15.1 top-up (A/B を足す、利用者判断 12-03: C は間引かず全行を保持)

- 予算 ~250 回・上限 280・別の budget ファイル (`scratchpad/claim_fa/topup/budget.json`)。**開始は 2026-12-04 00:00 JST 以降** (Opus の当日の使用量が多いため)。
  `run_topup.sh` (nohup、00:00 JST まで待ってから `label.py` → `finalize_topup.sh`) を 12-03 09:34 JST に起動済み。pid ロックは label.py 側、外側の再試行ループなし。
- 選定 (`select2.py`、pool2.jsonl は collect.py と同じ遮断で別 seed・大きい N、基本の文を除く): A 狙いの自然な文 90 (台帳 45・日次 45、文との重なりの上位 + 最も重なる 1 記事) +
  決定論の作り替え 35 (数値 12・日付 10 (+事象ニュース 1)・主体 12 (国名の入れ替え表または別の固有名詞)。元の文は重なりの上位、引用先の 1 記事だけで Opus が全数判定、2 回目は並びを逆 = 1 記事なので影響なし)。
  呼び出し = 125 文 × 2 = 250。食い違い・boundary は外す。
- 後段 `finalize_topup.sh`: `rows_topup.jsonl` を組み (guard 遮断つき)、基本の `rows.jsonl` と合わせて `rows_all.jsonl` → check_eval_disjoint (0 件になるまで drop_overlaps)・gate_s27 (確認用データセット) → `final_report.json`。
  **結果 (層 × ラベルの行数・Opus の使用数・食い違い率・関門) は 00:00 JST 後の実行が終わってから追記する** (未実行のため、ここの数字はまだ無い)。claim_probe_v2 との重なり・P0-11 と評価の brief 範囲の遮断は選定の時点で効いている (collect の遮断を流用)。
- 残り (本番側、今回は触っていない): `task_prefix.STEP_TRAINED_ONLY_FAMILIES` への claim_support の登録 (`Step.PIR_FOCUS_CLAIM_JUDGE` の s27 系統のみ)・`fa_question` / `article_block` の本番の部品への移設・確認。評価の前に `prefix_for` と学習の印を突き合わせる (11-17 の教訓)。
- **結果 (12-04 実行済み)**: Opus **248 回** (上限 280)。125 文 × 2 のうち、boundary 24・verdict の食い違い 4・評価の guard 2・作り替えのあり得ない値 3 を外し、top-up の行は **95** (A 58・B 33・C 4)。
  層: 日次の要点 76・台帳 18・事象ニュース 1。種別: 自然 62・数値の作り替え 12・日付 11・主体 10。
  基本と合わせて **605 行** (A 218・B 60・C 327。層別: 日次の要点 A 95・B 38・C 155 / 事象ニュース A 97・B 14・C 69 / 台帳 A 26・B 8・C 103)。C は利用者判断どおり間引いていない。
  遮断: `check_eval_disjoint` の hit を外した後 0 件。claim_probe_v2 の判定集 (文 637・見出し 1,137) との重なりは 605 行で 0。関門は PASS (確認用データセット)。


## 16. 状況 (12-03 夜、dataset_s27_rb8_det9 = 5,902 行 = train 5,666 / valid 236、`--max-seq 13200`、Opus 0 回)

det8 に決定論で足しただけ (既存のディレクトリは書き換えていない)。

- **triage の教師を現行の文の正解に (利用者判断 12-03)**: 変更なし。det8 の平たい triage 772 行はすべて既に現行の文 (rubric `2026-10-08.8-flat`) の Opus 正解で、c2 の文・c2 の正解は 1 行も入っていない。
  付け替える行は 0。ラベル (low / medium / high) は前後とも 470 / 165 / 137。pir 駆動の triage 80 行 (地政学の救済の判定) は別の課題で不変。
  c1・c2 の評価用の標本と学習用の 318 件の正解 (確率の学習器の材料) は教師に足していない (足すなら現行の文の正解があるので Opus なしで可能。別の判断)。
- **対の問い v3 の行 +110** (印 `[task: pair_probe]`、`eventnews/pair_probe_v3.definition_question_v3`、Gemma 4 の書式、新しい記事を記事 A に。公開時刻は DB の読み取りのみ):
  既存の対の教師 (v2 の定義の問い、重複判定を除く 257 行) と同じ組・同じ正解から作り、v2 の行は残した。
  選択肢ごとの行数: 同一 40・別 40・包含 17・系統 13 (包含・系統は全件、同一・別は上限 40 の無作為)。全行が `probe_roundtrip` の比較 (学習の prompt = 本番の raw、Gemma 4) を通る。
  評価との重なり 0。対の問い (v2 + v3) は 445 行。
- **記事の範囲・台帳 claim の向きの問いの行は作っていない (正解が無い)**:
  - 範囲: 11-28 に選択肢を 4 つ (単一 / 一括 / 複数 / なし) へ決めたが、手元の正解 (まとめ記事の 2 択の U2・287 件) は旧い定義で、一括の勧告を単一とする。流用すると境目を逆に教える。
    Opus の正解が要る: 約 120 件 × 2 回 + 割れの 3 回目で **約 260 回** (最小は 80 件 × 2 + 12 = 約 170 回)。
  - 向き: 正解なし (手元の Opus 判定は 2 つの claim の比較で、一致 / 逆 / 不明の 3 択ではない)。約 100 改訂 × 2 回 + 3 回目で **約 220 回**。
  - どちらも事前登録の判定 (12-03 以降) の標本と分けて抜く必要がある。**Opus を使うかは利用者の判断**。
- **課題の印の確認** (教師の行の印 = `prefix_for(step, s27 系統)`、s27 を登録簿へ足した想定):
  - 一致: summary・triage・pir・axes・pir_focus・ach・claim_support (今回登録、下の変更)
  - 切替で足すべき (今は不一致): judgment・ioc_verify・ach_aux・dedup_judge (s27 を `new_task_markers` つきで登録)、org_identity (`STEP_TRAINED_ONLY_FAMILIES` は `kuebiko-sft:s26` のみ、s27 を足す)
  - 本番に印が無い: pair_probe (今の `PAIR_JUDGE` は `[task: pair]`)・geo_judge・地政学の救済の pir の判定 (triage の印、80 行)
  - ⚠ **detect_claim**: 教師の印は `[task: detect_claim]` だが本番の `DETECT_CLAIM_WRITE` は `[task: detect]` (s26r の学習も `detect_claim` の印で、既存の食い違い。直すなら s26r の本番にも効くので別の判断)
- **コードの変更**: `task_prefix.STEP_TRAINED_ONLY_FAMILIES` に `Step.PIR_FOCUS_CLAIM_JUDGE` → `kuebiko-sft:s27` と印 `[task: claim_support]` を登録 (コミット f06c3359、テスト 8 件)。
  現行の本番のモデルと s27 を登録簿へ足す前は印が空のまま (固定テスト)。
- **claim_support**: 12-04 00:00 JST の top-up が未完了のため det9 には入れていない。基本 510 行 (A 160・B 27・C 323) は別 jsonl のまま。top-up の後に det10 として統合する。
- 確かめ: 関門 (`gate_s27.py`) の違反は 3_provenance 73 (det8 と同じ出どころの項目) だけ。評価との重なりは det8 と同じ記録済みの行だけ (460 件の照合結果が同一)。情報のみの 18 は 63 (det8 と同じ)。

## 17. 状況 (12-03 夜 (2)、dataset_s27_rb8_det10 = 6,096 行 = train 5,855 / valid 241、`--max-seq 13200`、Opus 0 回)

det9 に triage の学習用の正解 (`triage_train_1128`、現行の文 `2026-10-08.8-flat` の Opus 正解 318 件) を足した (利用者判断 12-03)。c1・c2 の標本 240 件は評価用のまま (教師と重なり 0)。

- 足した行: **194** (train 189 / valid 5)。318 件のうち外した 124:
  - 境界 (Opus が結果が変わると自己申告) 90: 既存の triage の教師も境界の行は入れていない (243 行すべて境界なし) ので同じ扱い
  - 評価の集合と記事が重なる 15
  - 理由の文が長い 19: 既存の関門 8 (出力長) の基準 (p99 237 × 1.2) を超える (切らずに外した)
  - 境界の 90 行は利用者の指示 (318 件を足す) と違う扱い。足すなら入力・出力の形は同じで、判断が要る
- ラベル (足した 194): low 151・medium 20・high 23。平たい triage は 772 → 966 行 (low 470 → 621・medium 165 → 185・high 137 → 160)
- 入力は `build_flat_triage_prompt` (本番) + 印、本文は正解を付けたときと同じ先頭 1,500 字。出力は既存の triage の行と同じ形
- **claim_support は未統合**: 12-04 00:00 JST の top-up が始まっておらず (final_report.json なし)、triage だけで組んだ。top-up の後に det11 として足す (基本 510 行は別 jsonl)
- 確かめ: 関門の違反は 3_provenance の 73 だけ (det8 と同じ)。評価との重なりは det8 と同じ記録済みの行だけで、足した triage の行は 0。c1・c2 の記事との重なり 0

## 17. 記事の範囲 (article_scope) の教師の行 (12-03 夜、Opus 155 回、dataset には未統合)

利用者承認の Opus 付け。行は `data/mlx/s27_teacher/scope/rows.jsonl` (gitignored)。det10 / det11 への統合は別の担当。

- 標本: 2026-09-01〜11-21 作成の記事から境目を厚く層化した 256 件 (一括の勧告・複数・流出サイトの掲載・被害者の多い単一・なし・無作為)。11-22 以降は取らず、事前登録の標本 (12-03 以降) と衝突しない。評価集合・U2・roundup_acc_1128・rejudge_scope_ids とは記事 id・題とも重なり 0 (使った id は `scope/used_article_ids.json`)。
- Opus 5.5: 独立 2 回 (束 4 件と 3 件、並び・識別子は別) + 割れた分だけ 3 回目 (理由を伏せた独立判定)。2 回の一致 245/256 (95.7%)、3 回目で 2 対 1 になったもの 10、三者割れで除外 1。
- 教師にしなかった行: 割れて決めた行のうち境界の印あり 10、単一⇔なしの境目で 2 回とも境界の印 33、要約だけでは決まらない 8、目視で支えきれない 3、評価側の id との重なり 1。残り **200 行** (単一 89 / 一括 56 / 複数 33 / なし 22)。
- 印 `[task: article_scope]` は提案 (本番は今は印なし)。切替時に登録簿へ足す。全行が probe_roundtrip の比較を通る。

## 18. 状況 (12-04、dataset_s27_rb8_det11 = 6,871 行 = train 6,631 / valid 240、`--max-seq 13200`、Opus 0 回)

det10 に claim_support 605 行 (全件、利用者判断) と記事の範囲 (article_scope) の行を足した。

- **claim_support**: 605 行 (train 573 / valid 32)。A 218・B 60・C 327。
- **article_scope**: 170 行 (train 164 / valid 6)。元の 200 行のうち 30 行は既存の関門の評価 guard (旧い評価集合の題・記事 id) に当たり外した。
  答えは 単一・一括・複数・なし の 4 択の教師 (Opus の 2 回独立 + 割れの 3 回目は別の担当が実施済み、標本は境目を厚くした層化)。
- **印**: `[task: article_scope]` を `ARTICLE_SCOPE_JUDGE` に、`kuebiko-sft:s27` 系統のみで登録 (`STEP_TRAINED_ONLY_FAMILIES`、claim_support と同じ仕組み、テスト追加)。
  現行の本番のモデルと、s27 を登録簿へ足す前の s27 は印が空のまま。`prefix_for` (s27 登録の想定) の印と教師の行を、本番の `_json_biased_prompt` (Gemma 4) の形でバイト比較して
  claim_support 605・article_scope 200 すべて一致 (`probe_roundtrip` の学習テンプレートとも一致)。
- **評価側の除外**: 範囲の教師に使った記事 id (`scope/used_article_ids.json`) を意味の関門の評価の標本 (`scripts/semantic_gates_v1/build_items.py` の母集団) から除く。
- **課題ごとの行数** (6,871 行): 要約 1,003 (14.6%)・triage 993 (14.5%、うち地政学の pir 判定 80)・claim_support 605 (8.8%)・対の問い 445 (6.5%)・pir 434・judgment 389・
  org_identity 386・軸 316・地政学の 3 問 240・pir_focus 235・ioc_verify 217・ach 203・detect_claim 191・article_scope 170・ach_aux 103・system 始まり (重複判定・MITRE 等) 861 を含む残り。
  **logprob で答える課題** (claim_support・対・地政学・範囲) は 1,460 行 = 21.2% (org_identity を含めると 1,846 行 = 26.9%)。前の上限 12% は利用者判断で超過を許容。干渉は s27 の評価で課題ごとに見る。
- 確かめ: 関門の違反は 3_provenance の 73 だけ (det8 と同じ)・18 は情報のみ 63。評価との重なり (`check_eval_disjoint`) は det8 と同じ記録済みの行 (460 件) だけ。

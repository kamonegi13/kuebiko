# 事前登録: s26r の要約の基準の学習と本番の食い違い (v8r7 で学び v8r4 で動く)

- 登録: 2026-11-28 (腕の生成の前にこの文書だけをコミットする)
- 発端: [s27_teacher_plan.md](../s27_teacher_plan.md) §2-1。

## 確かめた事実 (生成の前)

1. s26r の学習データ `data/mlx/dataset_s26_rb5_sirword` の要約の行 1,024 行 (train + valid) は、すべて
   `data/eval/S24A_rubric_v8r7.json` (sha256 `18af36a8…b9a4`) の importance 節を逐語で含み、v8r4 / DB の版の
   importance 節は含まない。v8r7 を本番の組み立て (`summarizer_composer.build_template`) で描いた静的な部分
   (記事の題・本文・媒体名の差し込みで区切った 4 片) は 1,024 行すべてにそのまま在る (行の先頭に `[task: summary]`)。
   v8r4 と DB の現行版 (版 7、09-30) では importance 節の片が 1,024 行のどれにも無い。
   meta の `rubric` も 1,024 行すべて `summarizer_rubric v8r7`。
2. v8r4 (`config/prompts/summarizer_rubric_v8r4.yaml`, sha256 `c0d017ba…7e`) と v8r7 の差は importance 節・
   summary 節・出力例 (APT41 の参考例が high → medium) の 3 か所。category 節を含む他の節は同文。
3. 本番は `SUMMARIZER_RUBRIC_V8R4=1` (コンテナで確認) で `rubric_store` が v8r4 の yaml を DB より優先する。
   DB の `summarizer_rubric` は版 7 (v8r4 以前の文) が最新で、v8r7 は DB に入っていない。
   段 2 の入力 (`data/eval/s26r_shift_s2/inputs/summary.jsonl`, 11-21 に本番の組み立てで凍結) の 360 件も v8r4 の importance 節。
4. s26r の評価 (`docs/replay_prereg/s26_eval.md` §21-23、腕 `baseline_arms_1112/arms/s26r_ev`) の要約は
   v8r7 で生成した (`summary_v8r7`、v8r4 は 30 件の併記のみ)。切替の前提の表 (`data/eval/s26r_switch_prereqs.md` #12)
   と台帳 (SW-S26) は「v8r7 を DB へ + 旗 1→0」を同じデプロイで行うとしていたが、未実行のまま 11-17 に切り替わった。
   s26 の不合格時の報告 (`data/eval/s26_eval/report.md`) は「article_summary が旧に残るので v8r4 のまま」と書いたが、
   s26r の採用 (§23) で article_summary も s26r に移った後にこの組を見直した記録は見つからない。

## 問い

本番の s26r の要約の importance は、学習の基準 (v8r7) を同じ位置に入れると正解に近づくか。

## 標本と正解 (既存・凍結済み、変えない)

- 正解: `data/eval/s26r_shift_s2/gold.jsonl` (149 件、sha256 `8782031c…240b`、Opus 5.5 high の 2 回 + 割れたら 3 回目)。
  **境界 (`boundary=true`) を除いた 136 件**を使う (low 78 / medium 55 / high 3)。category は正解の 1 回目の値。
- 記事の本文は DB から読み、`frozen.jsonl` (sha256 `612e098e…b4c5`) の `body_sha256` と違う記事は外して件数を報告する。

## 腕 (1 記事 1 回ずつ、計 約 272 回の LLM 呼び出し)

- モデルはどちらも `kuebiko-sft:s26r`、本番と同じイメージの**使い捨てコンテナ**
  (`docker compose run --rm --no-deps -T -e LLM_USAGE_LOCAL=0 -e GENERATION_INPUT_RECORD=0 -e SHADOW_EVENT_SINK=0 kuebiko python …`)。
  本番のコンテナでは回さない。入力の組み立ては段 2 の `tools/gen.py` と同じ (`GoldArticle` + テンプレートの render)。
  型は `summary_schema_for(model)`、クライアントは `build_llm_for_ref(model, Step.ARTICLE_SUMMARY, …)`、`think=False`。
- **腕 A (本番)**: `dispatch._load_template()` (旗 `SUMMARIZER_RUBRIC_V8R4=1` = v8r4)。
- **腕 B (学習の基準)**: v8r7 の JSON を `SummarizerRubric` にして `build_template(rubric, path=DEFAULT_TEMPLATE_PATH)`
  (学習の行と同じ組み立て = 上の事実 1)。
- 腕 A の入力が 11-21 の凍結入力と同じかを sha256 で照合して報告する (違っても測定は続ける)。
- 出力の importance には段 2 の `label.py:_capped` と同じ本番の上限 3 つ (脆弱性・まとめ記事 `title`・地政学 `on`) を当てて比べる。
- 生成に失敗した記事は 1 回だけ再試行し、なお失敗なら両腕から外して件数を報告する。

## 指標

- importance の正解率 (主)、low の率、正解 high → low・正解 medium → low の件数、category の正解率。
- 対の検定: importance の正誤で McNemar (不一致の対の正確な二項、両側)。

## 線 (固定)

- **腕 B の正解率 ≥ 腕 A + 3 ポイント** なら、本番の要約の基準を学習の基準 (v8r7) にすることを推奨する
  (方法: DB に v8r7 を新しい版として保存してから `SUMMARIZER_RUBRIC_V8R4` を 0 に、の順。旗を先に 0 にすると版 7 が効く)。
- それ以外は**現状維持** (v8r4 のまま)。p 値は報告するが線には使わない (標本 136 件では 3 ポイント = 約 4 件)。
- 正解 high → low が腕 B で腕 A より多い場合は、線を満たしても推奨に注記し利用者の判断に回す。

## 既知の偏り (結果の前に書く)

1. **正解は v8r4 の importance 節で付けた** (段 2 の `label.py`)。v8r7 は medium / low の境の文が違うので、
   この正解は腕 A に有利に働く。腕 B が線を越えるのは控えめな判定、越えないことは「v8r7 が劣る」ことを意味しない
   (基準の違いと学習との一致の効果を分けられない)。
2. 標本は s24ci65 と s26r の不一致に寄せた集合 (149 件中 96 件が不一致、53 件が一致からの抽出) で、本番の分布ではない。
   low の率は本番の率の推定ではない。
3. 正解 high は 3 件しかなく、high → low は事実上ほとんど測れない。
4. category 節は 2 つの基準で同文なので、category の差は importance 節・出力例の違いの間接の効果だけ。
5. s26r の Modelfile は temperature 1 だが、段 2 の自己反転率は 0 (30 件) だったので 1 回の生成で比べる。

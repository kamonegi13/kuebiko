# 事前登録: 被害組織ごとの記録 第 5 版の教師の付け直し (2026-12-12)

設計 [docs/design/per_org_record.md](../design/per_org_record.md) §12、パイロット [per_org_record_v5_pilot.md](per_org_record_v5_pilot.md) (合格)。
第 4 版の教師 377 行 (`data/mlx/teacher/victim_record.jsonl`) を、各行に `access_confirmed` を持つ第 5 版の指示で付け直す。
結果を見て指示・集約の規則を調整しない。

## 1. 手順

1. 集合 T (`data/eval/per_org_gold_1212/sample_T.jsonl`、400 件) を `label_v5_T.py` で v5 の指示により 3 回独立に判定
   (Opus 5.5 `claude-opus-5-5`・effort high・入力は見出し・媒体・日付・本文。`label_v5.py` と同じ作り。結果は `results_T_v5/pass{1,2,3}.jsonl`)。
   adjudication_cache 経由・pid 排他・外側の再実行ループなし・nohup・GPU/DB/docker 不使用。呼び出し上限 1,300 回 (400 × 3 = 1,200 + 再試行)。
2. 集約は `scripts/build_sft_teacher_victim_record.py` と同じ規則 (= `aggregate.py` の `resolve`):
   主題の集合が 2 回以上一致 → その集合、主題の行の値 (impact / confirmation / count_scope に **access_confirmed を足して**) は多数決、割れたら除外。
   採用条件・名前の確認・count_expr の逐語確認も同じ。組み立ては `scripts/build_sft_teacher_victim_record_v5.py`
   (`src/` は変更しない。Victim の拡張はスクリプト内。入力の描画は src の `render_victim_record_input`、指示だけ `instruction_v5.txt`)。
   出力 `data/mlx/teacher/victim_record_v5.jsonl`。
3. 第 4 版の教師との比較 (採用数・confirmation/impact の変化・access_confirmed の分布・委託先型・主題の変化)。

## 2. sha256 (Opus の実行の前)

| ファイル | sha256 |
|---|---|
| data/eval/per_org_gold_1212/sample_T.jsonl | 58fb7e79340b1a1b49f76fbbf7f60211249f1fd99d70a3b88f8b7cbd53345cab |
| data/eval/per_org_gold_1212/instruction_v5.txt | 6c50d8f3e69541275c726ece6a382aeb32a2cb2233106ed866798ad15c95e08d |
| data/eval/per_org_gold_1212/label_v5.py | 45a80e137958356ced66a86e6c798ba9d02cf2679c5c5cb8abf5842bdf560135 |
| data/eval/per_org_gold_1212/label_v5_T.py | 9e973e99d2a455dd6ee5ebc24036ba3f16a9910e8f0147ebce05be408c0aa9ab |
| data/eval/per_org_gold_1212/label_v4.py | 820349604b44572aef507c349dc09f93449da5cc328f8b2c8b47110c0da505ac |
| data/eval/per_org_gold_1212/aggregate.py | e0f7d58e4e93b51785ab905eb6105c012e3b08890a0c02350048e9f8e80387f2 |
| scripts/build_sft_teacher_victim_record.py (写しの元) | 58256f7907d80cfff99fde1ffa6a43313f2f7632e4e28c3b11908744f5066697 |

## 3. 結果

(実行後に記す)

実行: Opus 5.5 high、キャッシュ外 1,197 回 (試し 3 回は別、上限 1,300 に届かず)、失敗・停止なし。
道具: `data/eval/per_org_gold_1212/label_v5_T.py` (結果 `results_T_v5/`)、`scripts/build_sft_teacher_victim_record_v5.py`、`compare_v5_teacher.py`。出力 `data/mlx/teacher/victim_record_v5.jsonl`。

- 採用 367 / 400 (第 4 版 377)。うち主題なし (被害組織なし) の例 100 (第 4 版は 98)。
- 除外 33: unclear 15 (3 回とも主題の集合が割れた)・unresolved 10 (主題の行の値が割れた)・name_check_failed 8。
- 第 4 版との差 (両方に載る 361 記事): 主題の集合が変わった 15 記事、主題の行の値が変わった 27 行
  (confirmation confirmed→possible 10 (v5 は侵入が確認で流出が可能性の型を possible に寄せる)・impact unauthorized_access→data_exposure 5・count_scope own→none 5 ほか)。
  第 4 版だけ 16 記事・第 5 版だけ 6 記事。
- access_confirmed (主題の行): true 169・false 156 (全行: true 362・false 429)。
  confirmed ∧ data_exposure ∧ access_confirmed=false (委託先型) の主題の行 26。
  confirmed ∧ 被害ありの主題の行は 234 → 194。
- 指示・集約の規則は結果を見て変更していない。

## 追補 T2 (2026-12-13、Opus の実行の前に記す)

動機: 教師 367 行のうち 91 行が評価・確認の標本と重なって外れ 276 行になる (BUILD_PLAN.md §19)。s27 の学習の後に足すと次の版が要るので、
**評価と重ならない新しい記事**で教師を足す。規則は T と同じ (第 5 版の指示・3 回独立・集約・採用条件)。結果を見て規則を変えない。

標本 `data/eval/per_org_gold_1212/sample_T2.jsonl` (`draw_T2.py`、seed 20261215、DB 不使用、凍結)。
母集団 `data/eval/subject_def_1211/population.jsonl` (4,392) から、(1) `draw.py` の EXCLUDE_FILES と sample_H/E/T/R/REP/V5 の記事・事象の根の重なり
(2,734 が残る)、(2) `check_eval_disjoint.EVAL_FILES` の全評価集合の記事 id と題 (本番の入力プロンプトへの部分一致)、(3) 関門 10 の guard
(`sft_quality_gate._load_guard`、build_s27_det12.py と同じ判定)、に当たる記事を除き (残り 1,833)、層 (`draw.py` の layer() の A〜F) を
sample_T の層の比率 (A140:B80:C60:D30:E40:F50) に最大剰余法で合わせて計 130。**D 層は除外後の候補が 6 件 (独立な根は 5) しか無く 5 件で頭打ち**。
足りない 5 件は他の層へ T の比率で配り直した (A47・B27・C20・D5・E14・F17 = 130)。配り直しの規則は結果を見る前に決めた。

判定: `label_v5_T2.py` (label_v5_T.py の写し、差分は標本・sha・結果ディレクトリ `results_T2_v5`・lock・progress・呼び出し上限 450 のみ)。
Opus 5.5 `claude-opus-5-5` high・130 × 3 回 = 390 回 (上限 450)・adjudication_cache・pid 排他・nohup・外側の再実行ループなし・並列 2 (T と同じ)。
集約・組み立ては `scripts/build_sft_teacher_victim_record_v5.py --sample sample_T2.jsonl --results results_T2_v5 --out data/mlx/teacher/victim_record_v5_t2.jsonl` (規則は T と同じ)。

| ファイル | sha256 |
|---|---|
| data/eval/per_org_gold_1212/sample_T2.jsonl | 28bd5901184e5b3067cd9e9da9756a24c4204787a2c187b263180abfca67c33a |
| data/eval/per_org_gold_1212/draw_T2.py | 887cb78c8bca05c9f852766a2c671398624f4899679ce0eacfa56ab9ed6b5924 |
| data/eval/per_org_gold_1212/label_v5_T2.py | c1931b9df5615f8f73ada76eb678c0328de9be55c5e43802d5ba23ee6cb71335 |
| data/eval/per_org_gold_1212/instruction_v5.txt | 6c50d8f3e69541275c726ece6a382aeb32a2cb2233106ed866798ad15c95e08d |
| scripts/build_sft_teacher_victim_record_v5.py | d12f919c771e0fb148eb672837a6287ece7416f6fec795e01901dea8f51c6564 |

### T2 の結果

実行: Opus 5.5 high、キャッシュ外 387 回 + 試し 3 回 = 390 回 (上限 450)、失敗・停止なし。`label_v5_T2.py` (結果 `results_T2_v5/`、ログ `label_v5_T2.log`)。
組み立て: `scripts/build_sft_teacher_victim_record_v5.py --sample … --results … --out data/mlx/teacher/victim_record_v5_t2.jsonl` (変更なし。評価標本との重なり検査も通過)。指示・集約の規則は結果を見て変更していない。

- 採用 120 / 130 (92%、T は 367/400 = 92%)。うち主題なし (被害組織なし) の例 22。除外 10: unresolved 6・name_check_failed 2・unclear 2。
- 層 (採用): A 40・B 26・C 20・D 4・E 14・F 16 (標本の配分 A47・B27・C20・D5・E14・F17。A の除外が多い)。
- access_confirmed (主題の行 116): true 56・false 60。confirmation: confirmed 71・possible 28・claimed_only 17。
  impact: data_exposure 70・unauthorized_access 19・disruption 17・attempted 5・destructive 5。
  confirmed ∧ data_exposure ∧ access_confirmed=false (委託先型) の主題の行 11。
- 評価との重なり: 標本の段階で 0 (除外済み)。det13 の組み立てでも評価集合・関門 10 の guard で外れた行 0 (T2 の 120 行すべて残る)。


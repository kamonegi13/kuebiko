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

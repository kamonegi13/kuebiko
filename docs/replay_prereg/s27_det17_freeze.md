# s27 教師データ det17 の組み立てと凍結の事前登録 (2026-12-17)

結果を見る前に固定する。det16 は編集しない。作業は `data/mlx/s27_teacher/det17/freeze/` と `data/mlx/dataset_s27_rb8_det17/` だけ。
本番・DB・git のコミット・デプロイ・学習の起動はしない。

## (a) 組み立ての手順と除外

親 = `data/mlx/dataset_s27_rb8_det16` (train 6,614 / valid 386)。overlay の `line` は det16 の 1 始まりの行番号で、**すべてを元の行番号に対して同時に適用**する (逐次でない)。
適用前に、overlay が指す行が det16 の行と一致することを検証する (不一致が 1 件でもあれば止める)。

| overlay | 適用するもの | 適用しないもの |
|---|---|---|
| `det17/ioc/overlay.jsonl` | 56 行 replace (ioc_verify。train 53 / valid 3)。`meta.det17_ioc.orig_messages_sha256` と det16 行の messages の sha256 を照合 | なし |
| `det17/ach/overlay.jsonl` | **課題印 `[task: ach]` の 4 replace のみ** (train 1247・2190・3989・4130)。`det16_line_sha256` と det16 行の sha256 を照合 | `[task: ach_aux]` の replace 16・remove 2 (関門 13 との衝突が利用者判断待ち) |
| `det17/pir_focus/overlay.jsonl` | valid replace 12・train replace 179・train remove 44 (`apply_overlay.py` と同じ意味)。`backup.jsonl` (変更前の行) と det16 行の一致で照合 | なし |
| `det17/geo_sector/overlay.jsonl` | 153 行 replace (victim_record 117・summary 36)。`meta.det17_geo_sector.orig_sha` (messages の sha256) を照合 (形式が合わなければ `backup.jsonl` との一致で照合) | `overlay_rest.jsonl` |

- 行の衝突 (同じ det16 行を 2 つ以上の overlay が触る) は検出して報告する。衝突があれば該当 overlay のその行は適用せず止めて報告する。
- remove は行を落とす。順序は det16 の順を保つ (add は無い)。
- `_manifest.json` = det16 の manifest を引き継ぎ、`parent_det`="det16"、`det17_changes` (overlay ごとの件数・除外・overlay の sha256)・`task_counts` (det17 の実数)・`task_counts_before_det17` を書く。
- 組み立て道具は `data/mlx/s27_teacher/det17/freeze/assemble_det17.py`。

## (b) 凍結基準 (すべて満たすこと)

1. 関門 13 項目すべて passed: `data/mlx/s27_teacher/gate_s27.py data/mlx/dataset_s27_rb8_det17 --manifest <det17 の manifest> --baseline data/mlx/dataset_s27_rb8_det16` (tokenizers あり、max_seq 13,200)。18 番の情報項目は判定に数えない。4_input_sha は overlay の行が input_sha を持たない場合に、pir_focus 側の前例 (input_sha・teacher_input_sha を user 全文の sha にそろえる) の扱いに従う。
2. `check_eval_disjoint.py data/mlx/dataset_s27_rb8_det17` の評価との重なり 0。
3. `audit_s27_det.py data/mlx/dataset_s27_rb8_det17` の合格 (det16 と比べ新しい違反の型・件数が増えていないこと。判定に `verify_s27_det.py` は使わない)。
4. **新しい無作為標本の盲検**:
   - 対象 = det17 の全 20 課題 (manifest の task_counts の課題)。課題ごとに 20 行 (train+valid の行が 20 未満の課題は全行)。種 1217 (`random.Random(1217)`、課題名順に抽出)。
   - 優先順位: det17 で変更した行 (overlay が触った行)・過去の盲検標本 (`data/mlx/s27_teacher/det17/*/blind*.jsonl`・`blind_results*.jsonl` に出る行) と**重ならない行**から抽出する。足りない課題だけ重なる行を許す (その旨を記録)。
   - 判定者 = Opus (claude-opus-5-5、effort high、ClaudeCodeClient / bridge、`CLAUDECODE_USAGE_TAG=s27_det17_freeze`)、**独立 2 名** (判定 1・判定 2 を別の呼び出しで。互いの結果・本番の判定を見せない)。1 行 1 呼び出し。
   - 渡すもの = 行の user 全文 (課題の雛形と入力)・assistant の出力・課題ごとの定義の補足 (`data/mlx/s27_teacher/BUILD_PLAN.md`・`DECISIONS.md`・`docs/s27_teacher_plan.md` から課題ごとの決まりを抜いた `task_defs.py`)。書き手の根拠・overlay の理由・meta は渡さない。
   - 判定 = 出力が課題の定義 (行の雛形の基準 + 補足の決まり) に違反するか (violation=true/false、型、該当箇所、理由)。表現の好み・軽い言い換え・疑わしいだけで根拠を示せないものは違反にしない。
   - **2 名とも違反とした行 = 違反**。片方だけの行 = 割れ (別掲)。
   - 合格 = 課題ごとの違反 0 行 (n < 50 の線) かつ 全体の違反率 2% 以下。割れは別掲し 10% 以下を目安とする (超えても止めず報告する)。
5. 1〜4 のどれかが未達なら凍結しない。

## (c) 未達の課題への対処

- 原因が決定論の直し、または 1 回の Opus による付け直しで直せる場合のみ、直して det17 を作り直し (変更は新しい overlay `det17/freeze/fix_overlay.jsonl` として記録し、元の overlay・det16 は触らない)、**種 1217 とは別の新しい種 (1218) の標本**で、未達だった課題だけを 1 回だけ再判定する。基準 1〜3 も作り直した det17 で再実行する。
- 直せない・再判定でもなお未達なら、凍結せず報告して止まる。再々判定はしない。

## (d) 費用

Opus の費用の目安は上限 $120 (bridge の使用量ログのタグ集計)。盲検は最大 400 行 × 2 名 = 800 回。上限に達したら止めて報告する。質のための追加 (再判定など) は、報告したうえで可。

## (e) 戻し方

det17 は新しいディレクトリで、det16・overlay・backup は無変更。やめるなら `data/mlx/dataset_s27_rb8_det17` を削除し det16 を使う。凍結後に直す場合は学習後の評価の結果に基づく (FROZEN.md に記す)。

## 補遺 1 (2026-12-17、盲検の前に追記)

組み立て直後の関門で 8_length_vs_baseline が 1 件違反 (ioc_verify の入力の p90 が 3,358 → 4,389 で基準 ×1.2 超)。原因は ioc overlay が空文脈の 56 行に文脈を補った意図した変更。
triage の前例 (`length_rules` の output_only) と同じく、`S27_GATE_IOC_OUTPUT_ONLY=1` で ioc_verify を「出力の長さだけ比べる」とした関門で判定する (`gate_s27.py` の opt-in、det16 の判定は不変)。ほかの項目の基準は変えない。

## 補遺 2 (2026-12-17、盲検の結果を見る前に追記)

`check_eval_disjoint.py` は det16 でもすでに 351 件 (detect_claim:inherited 315・ach:inherited+ach_fixed_1128 32 ほか) を報告する。これは manifest の `eval_evidence_overlap` に記録済みの「多記事の評価 (ach/h3) の根拠の集合に入るだけで外さずに残した行」で、det16 の凍結前から既知。
「重なり 0」は文字どおりには det16 でも満たせないので、基準 2 を「det17 の報告が det16 と同一で、origin が `new` の重なりが 0 (overlay が評価との新しい重なりを持ち込まない)」と読む。判定の根拠として両方の報告を保存する。


## 結果 (2026-12-17、種 1217、判定は凍結せず)

- 組み立て: det16 + overlay (ioc 56・ach 4 (ach_aux 18 は除外)・pir_focus 235 (replace 191・remove 44)・geo_sector 153)。train 6,614→6,570 (pir_focus -44)・valid 386。検証 (sha・backup 一致) 全件一致・行の衝突 0。
- 関門 13 項目: 補遺 1 の設定で全 passed (設定なしでは 8_length_vs_baseline の ioc_verify 入力 p90 だけ FAIL)。評価との重なり: det16 と同一 (351 件すべて inherited・new 0)。audit_s27_det.py: flags 空 (det16 との差は ioc の v4 の行 28→22 一致 = overlay の意図した書き換え 6 行)。
- 盲検 (n=400、判定 2 名・800 回・約 $84): 両名とも違反 17 行 (4.25%)、割れ 25 行 (6.25%)、未返答 0。課題ごとの 違反/割れ: ach 4/4 / ach_aux 0/2 / article_scope 0/0 / axes 0/1 / claim_support 0/0 / dedup_judge 8/3 / detect_claim 0/1 / geo_judge 0/1 / ioc_verify 2/1 / judgment 0/1 / kind 0/0 / none 0/0 / org_identity 0/0 / pair 1/0 / pair_probe 0/0 / pir 0/0 / pir_focus 0/3 / summary 0/1 / triage 1/5 / victim_record 1/2。
- 判定: 全体 2% 以下を満たさず、課題ごとの 0 行も ach・dedup_judge・ioc_verify・pair・triage・victim_record で未達 → **不合格・凍結しない**。
- 標本は変更した行 (overlay) を含まない (pir_focus は全行が overlay 済みのため overlap 20、victim_record は fresh 5 + overlap 15)。未達の行は det16 から引き継いだ行 (overlay 外) の既存の問題。

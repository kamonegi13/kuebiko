# 要約の基準 v8r8: v8r7 (s26 の教師の基準) の上での日本の組織の被害の節 (事前登録、2026-11-28)

## 背景と決定

- s26 の要約の教師 1,024 行は `data/eval/S24A_rubric_v8r7.json` (平たい深刻さ) で作られている。本番は `SUMMARIZER_RUBRIC_V8R4=1` で v8r4
  (docs/replay_prereg/s26r_rubric_mismatch.md)。v8r5 (rev2) の測定は v8r4 の土台で行っており、v8r7 の土台では測っていない。
- 利用者判断 (11-28): s27 は **v8r8 = v8r7 + 日本の組織の被害の節 (v8r5 rev2 の文を逐語、「原因が本文に書かれていない被害の公表は外部からの攻撃」を含む)
  + 節の 1 行目に「この節は上の基準より優先する。」**。v8r4 の土台にすると教師 1,024 行の付け直しが要るため。
- 平たい基準の low (「ランサムウェアの暴露サイトへの掲載のみ」「実害のない試行・個人の被害・小規模な事案」) と節 (掲載・小規模でも medium) が
  字面で食い違うので、優先の 1 文で解く。これを v8r7 の土台で測る (測定 A)。

## 固定するもの (sha256)

- v8r8: `config/prompts/summarizer_rubric_v8r8.yaml` 50882a3e7434b34001f3932a5d70675a2047d9197cc4ad1a3acde46b86b53c05 (本番に未接続)
- v8r7 (対照の正解を付ける基準): `data/eval/S24A_rubric_v8r7.yaml` (json の yaml の写し) a29d371fe8b5eedd1daf1b711f9d3abe9630c2335ddf83e39523d34e6de210c0
- 標本 A: v8r5 rev2 と同じ 10 月の 42 件 `data/eval/rubric_v8r8_1128/items_oct.jsonl` 5399bd39…0c71
- 意図の鍵: `key_oct.jsonl` 13ed5ced…098c。attack 10・unknown_cause 8・mishap 16・mishap_exception 4・unclear 4
  (rev2 の文を当てはめた意図。v8r8 の追加の 1 文は意図を変えない)
- 標本 B (対照): 同じ 60 件 `control.jsonl` 646c98d5…963b。被害国が日本でない記事
- 指示の組み立て: `data/eval/rubric_v8r8_1128/run.py` (v8r5 の測定の道具の写し。基準のファイル・回数・台帳の名前だけを変えた)。
  Opus 5.5・effort high。保存の importance・モデルの出力は渡さない

## 手順

0. 対照の正解を v8r7 で付ける: 60 件 × 1 回 (60 回)。
   → `control_labels_v8r7.json`。v8r7 の値を正解とする対照の表 `control_v8r7gold.jsonl` を作る (境界の印の付いた記事も値で比べる)
1. v8r8 で: 標本 A を 42 件 × 2 回 (84 回、同じ告知の重複 2 件はキャッシュ) + 標本 B を 60 件 × 1 回 (60 回)

計 約 204 回。

## 線 (この登録で固定する)

1. **境界の率**: 標本 A で、どちらかの回が boundary=true か 2 回の importance が割れた記事 ≤ **9/42**
2. **意図との一致**: 標本 A の境界でない記事のうち、鍵が unclear でないものの一致率 ≥ **0.90**。
   attack・unknown_cause は medium か high、mishap は low、mishap_exception は medium を一致とする
3. **対照**: 標本 B で、v8r8 の importance が v8r7 の正解と一致する率 ≥ **0.90**

3 つとも満たせば合格。v8r8 を s27 の要約の教師の基準にし、日本の被害の候補 82 行を v8r8 で付け直す
(2 回独立 + 敵対的な点検 + 割れた行は本文つきの 3 回目)。

- 不合格なら文を**あと 1 回だけ**直してよい。そのときは新しい標本で線 1・2 を測り直す
  (被害国 JP ∧ breach/incident ∧ breaking ∧ low の配信済み記事、2026-10-29〜11-27、凍結して sha を記録)
- 留意: 標本 A は v8r5 rev2 の測定に使った標本。v8r8 の追加は 1 文で、この標本の結果を見て作った文ではない。
  ただし同じ標本の 2 回目の使用なので、合格しても 1 回目 (rev2) と同じ重みの証拠ではない。

## 結果 (2026-11-28、Opus 202 回 = 対照の v8r7 の正解 60 + v8r8 の 142)

- 指示の sha256: v8r7 639537039228…、v8r8 5368f4be9ec9…
- **境界 11/42 (線 ≤ 9) → 不合格**。
  - 11 件のうち 2 回の importance が割れたのは 0 件で、11 件とも境界の印だけ (同じ値)。
  - 内訳: unknown_cause 4 (お知らせの題と URL だけの告知・利用者の伝聞)・unclear の鍵 4・mishap_exception 2 (大規模の誤送付)・mishap 1
- 意図との一致: 境界でない 31 件の 31/31 (1.00)。内訳は attack→medium 10・unknown_cause→medium 4・mishap→low 15・mishap_exception→medium 2
- 対照: v8r7 の正解との一致 59/60 (0.983)。食い違いは海外のクラウド障害 1 件 (v8r7 high → v8r8 medium)
- 参考: v8r7 と v8r4 の正解は対照 60 件で 43/60 しか一致しない (土台の違いが大きい)
- 判定: 線 2・3 は合格、線 1 は不合格。登録どおり文の直しは**あと 1 回だけ**で、新しい標本 (10-29〜11-27) で線 1・2 を測り直す。直すかどうかは利用者の判断を待つ

# 要約の基準 v8r5: 日本の組織の自社公表の被害の importance (事前登録、2026-11-28)

- 発端: [jp_victim_importance_floor.md](jp_victim_importance_floor.md) の 1 回目で、日本の被害 (breach / incident・low で保存) 71 件の
  Opus 裁定の**境界が 50/71**。v8r4 の importance 節が「日本の組織の小規模な自社公表の被害」を medium / low のどちらとも読める。
  正解 low は全て攻撃でない事故の型だった
- 利用者判断 (11-28): 日本の組織の自社公表の被害は**規模でなく外部からの攻撃か否か**で分ける
  - 外部からの攻撃 (不正アクセス・ランサムウェア・リークサイトへの掲載・組織的な不正ログイン等) → **medium** (規模を問わない。high は既存の high の基準のまま)
  - 攻撃でない事故 (紛失・誤送信・設定不備・職員の内部不正・個人間の犯罪) → **low**。ただし重要インフラ・行政の機微な情報・大規模 (目安 1 万人以上) は medium
- 案: `config/prompts/summarizer_rubric_v8r5.yaml` = v8r4 の写しで **importance 節だけ**に上の分け方の文を足す。本番の基準の版は変えない (s27 の教師用)

## 測り方

- 標本 A (主): 1 回目と同じ凍結の 71 件 (`data/eval/jp_victim_floor_1128/items.jsonl`、sha256 ef43a4f160bad1cb3a1730941cea3870326c98dcbb9aa1bb505797721082f2ea)
- 意図の分類の鍵 (裁定の前に固定): 71 件それぞれを題・本文から 4 つに分けた (`data/eval/rubric_v8r5_1128/key.jsonl`、
  sha256 cdaf5ad71151744478f8d201c9061c6c2532cb3ee74f4753b5dfb250648fb987)
  - attack 43 件 (意図 = medium 以上) / mishap 8 件 (意図 = low) / mishap_exception 6 件 (重要インフラ・1 万人以上、意図 = medium) /
    unclear 14 件 (原因が本文に無い・解説記事・規則の列挙から決まらない型。一致の率の計算から外す)
  - 鍵は 1 回目の裁定の理由を読んだ後に作った (独立の正解ではなく、利用者の規則を当てはめた意図の表)
- 正解の付け方: 1 回目と同じ (`data/eval/jp_victim_floor_1128/run.py` の指示の組み立て) で、基準の文だけを v8r5 の importance 節・category 節 (逐語) に替える。
  Opus 5.5・effort high・2 回独立・同時 5。保存の importance・モデルの出力は渡さない
- 標本 B (対照): 段 2 の正解 (`data/eval/s26r_shift_s2/gold.jsonl`、v8r4 で 2 回一致) のうち境界でなく被害国が JP でない 123 件から
  seed 20261128 で無作為に 60 件 (`data/eval/rubric_v8r5_1128/control.jsonl`、sha256 646c98d53bf5d0289a533fb4d1b2ede46ff3a9f8dc7e6d515315dfabb2dd963b、
  本文は段 2 と同じ 40,000 字まで)。v8r5 で **1 回** (回数の上限のため)
- Opus の回数: 標本 A 142 + 標本 B 60 = 202 (全体の上限 300)

## 線 (この登録で固定する)

1. **境界の率**: 標本 A で、どちらかの回が boundary=true か 2 回の importance が割れた記事 ≤ **15/71** (1 回目 50/71)
2. **意図との一致**: 標本 A の境界でない記事のうち鍵が unclear でないものについて、importance が意図と一致 (attack は medium か high、
   mishap は low、mishap_exception は medium) する率 ≥ **0.90**
3. **対照**: 標本 B で v8r5 の importance が段 2 の正解 (v8r4) と一致する率 ≥ **0.90**
- 3 つとも満たせば合格 (v8r5 を s27 の教師の基準にしてよい)
- 不合格なら文を**あと 1 回だけ**直してよい。そのときは**新しい標本** (被害国 JP ∧ breach/incident ∧ breaking ∧ low の配信済み記事、
  2026-10-01〜10-28、凍結して sha を記録) で同じ線 1・2 を測り直し、71 件は文の調整に使ったものとして見込みの扱いにする
- 対照が不合格のときは参考として、食い違った記事だけ v8r4 で 1 回当て直し、文の変更の影響か裁定の揺れかを分ける (線には使わない)

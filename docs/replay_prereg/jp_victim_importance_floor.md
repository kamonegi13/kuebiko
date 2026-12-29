# 日本の組織の被害の重要度の下限 (事前登録、2026-11-28)

- 発端: s26r の重要度の段 2 ([s26r_importance_shift_stage2.md](s26r_importance_shift_stage2.md)) で、正解 medium の日本の組織の
  情報漏えい・攻撃を s26r が low にした型が 4 件 (段 1 の H の 3 件と同じ向き)。日本標的は PIR の中心
- 案: 要約の後・保存の前に、**被害国 JP ∧ category ∈ {breach, incident} ∧ article_type = breaking ∧ importance = low** なら medium にする
  (旗 `JP_VICTIM_IMPORTANCE_FLOOR=0|shadow|1`)。high にはしない
- 標本: 直近 30 日 (11-28 時点) の配信済みで上の条件に当たる記事の**全件** (71 件、`items.jsonl` に凍結、sha を下に記録)
- 正解: Opus 5.5 (effort high) が題・媒体・本文 (6,000 字) と要約の基準 v8r4 の importance 節・category 節 (逐語) だけで
  importance を付ける (段 2 と同じ指示)。2 回独立、割れたら境界。保存の importance・モデルの出力は渡さない

## 線 (この登録で固定する)

- 境界を除いた記事のうち、正解が medium 以上の率を p とする
- **採用 (1)**: p ≥ 0.85 かつ Wilson 下限 ≥ 0.75
- **除外つきで再測定**: p < 0.85 で、正解 low の記事の 8 割以上が 1 つの型 (例: 個人の犯罪の逮捕・自治体の小さな事務の誤り) に集中する →
  その型の除外の規則を決め、**新しい標本** (12 月の記事) で測り直す (同じ標本で除外を選んだ値は見込みとして扱う)
- **不採用**: 上のどれでもない
- 標本の sha256 (items.jsonl、71 件): ef43a4f160bad1cb3a1730941cea3870326c98dcbb9aa1bb505797721082f2ea

## 結果 1 回目 (2026-11-28、Opus 142 回)

- 71 件のうち**境界 50** (2 回で割れた 11・どちらとも言える印つき 39)。境界を除く 21 件で medium 10 / low 11、**p = 0.48 (Wilson 下限 0.28) → 不採用**
- 参考 (線には使わない): 2 回の importance が一致した 60 件では medium 38 / low 22 (63%)
- 正解 low の記事は**全て攻撃でない事故の型**: 設定不備で閲覧可能・記録媒体の紛失・誤送信・職員の内部不正・個人間の不正ログインの逮捕・
  過去の被害の対策記事。被害の大きさより「外部からの攻撃か」で分かれた → 線の「除外つきで再測定」に当たる
- 見込み (同じ標本で選んだ規則): 見出しに攻撃の語 (不正アクセス・ランサム・サイバー攻撃・侵害 等) があり事故の語 (紛失・誤送信・設定不備・
  逮捕・職員が 等) が無い記事に絞ると、2 回一致の 34 件で medium 29 / low 5 (p = 0.85)
- 境界が 7 割なのは、v8r4 の importance 節が「日本の組織の小規模な自社公表の漏えい」を medium / low のどちらとも読める書き方のため。
  下限の可否と別に、基準の文の課題 (s27 の教師の前に文を決める) として残す

## 2 回目 (v2 の規則、新しい標本で) — 事前登録

- 規則 v2: 上の条件 ∧ 見出しが `ATTACK_TITLE` に当たり `NON_ATTACK_TITLE` に当たらない (`src/cti/jp_victim_floor.py`)。旗は shadow で記録 (`shadow_events` の `jp_victim_importance_floor`)
- 標本: 2026-12-01〜12-10 に配信された記事で v2 に当たるもの全件 (上限 80)。正解の付け方は 1 回目と同じ
- 標本期間の改定 (2026-12-29、`FL-08 8-8`・判定実行前): 12-01〜12-10 は `articles` に残る行が 18 件のみで検出力が不足するため、期間を区切らず `shadow_events` (`event='jp_victim_importance_floor'`) の全記録から `articles` に存在する全 **63 件** へ期間を広げた (`data/eval/jp_victim_floor_v2/items.jsonl`, `sha256=c3e6dc04e7dfe23a63b84daba1d17c54d50032883f23d60601be9297a93e99fd`)。線は不変。
- 線: 2 回一致 (境界の印は問わない) の記事で medium 以上の率 ≥ 0.85 かつ Wilson 下限 ≥ 0.70、かつ境界の印つきを除いた記事でも ≥ 0.80 → 1

## 結果 2 回目 (2026-12-29、`FL-08 8-8`、63 記事・Opus 2 回独立裁定)

- `data/eval/jp_victim_floor_v2/report.json` (`items.jsonl` `sha256=c3e6dc04e7dfe23a63b84daba1d17c54d50032883f23d60601be9297a93e99fd`)
- 全 63 件中 2 回一致 **57 件**（不一致 6 件）: **medium 54 / low 3** → `p = 54/57 = 94.74%`（線 `≥ 85%` 合格）、Wilson 95% 下限 **`85.63%`**（線 `≥ 70%` 合格）
- 境界の印つきを除いた **32 件**: **medium 31 / low 1** → `p = 31/32 = 96.88%`（線 `≥ 80%` 合格）
- **判定: 合格** → `JP_VICTIM_IMPORTANCE_FLOOR` の既定を `1`、`config/runtime_flags.yaml` を `final` へ確定。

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

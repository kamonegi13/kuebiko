# 事前登録: 台帳の開設時の seed の絞り込み `LEDGER_SEED_CLUSTER_FILTER` の決定論の当て直し (2026-11-28)

発端: 出力の通し読み監査 (docs/output_audit_1128_synthesis.md §3.1、P1)。開設時の根拠 (assigned_by='seed')
の 48% (240/505) を Opus が「claim の事案と無関係」と判定した。開設は検出の塊の全記事を seed にし
(`stateful.py` の開設 → `clustering.expand_claim_sources` の `seed_order + …`)、`LEDGER_SEED_STRICT=1` は
seed の後ろの拡張だけを絞る。

**この文書の main へのコミットが、規則の当て直しの集計より前**。母集団の件数 (下記) だけは数えた。

## 1. 規則 (固定。当て直しの後に変えない)

開設する claim ごとに、根拠の候補 (検出の塊 + 拡張 = `expanded`、と過去文脈 `hist_ids`) の各記事について

- 名前 = `name_relevance.article_names(題 + " " + 原題, 記事の entity)` (既存の SSoT。SEED_STRICT・
  OCCURRENCE_FLOOR と同じ部品)
- **残す** = `name_relevance.is_relevant(名前, claim)` が真 (claim 自体に記事の固有の名前が 1 つでも出る)。
  照合の相手は **claim だけ** (塊の題を混ぜると塊の全記事が自明に通るため)
- **退避 (fallback)**: `expanded` のうち残る記事が 0 件なら、その開設では何も外さない (名前の無い地政学の
  claim・表記の違いで 1 件も照合できない claim を壊さない)
- 外した記事は開設の ACH に読ませず、根拠に記録しない (`detect_bundles.reason` に `seed_dropped=N`)

旗: `LEDGER_SEED_CLUSTER_FILTER=0|shadow|1` (コードの既定 0、compose の既定 shadow)。shadow はログ
`ledger_seed_cluster_filter_shadow` (件数と記事 id のみ) で出力不変。

## 2. 当て直し (LLM なし、DB は読むだけ)

- 母集団 A (件数の報告): `situations.opened_at` が 2026-10-29 以上 11-28 12:00 UTC 未満の開設 457 件の
  `assigned_by='seed'` の根拠 2,914 行。claim = `situation_revisions` の rev 1 の claim (= 開設時の claim)。
  報告: 外れる行数・外れる行のある開設の数・退避した開設の数、行の出どころ別 (塊 = 開設の
  `detect_bundles.final_article_ids` / それ以外 = 拡張・過去文脈)
- 検証集合 B (線の判定): 監査の台帳 108 件の根拠のうち `assigned_by='seed'` の 505 行
  (`data/eval/output_audit_1128/situations.json`)。正解 = 監査の Opus の判定 `offtopic_evidence_ids`
  (`sit_verdicts.jsonl`、1 回判定)。**新しい Opus は使わない**
  - 注意: 監査の判定は最新の claim に対するもの、規則は開設時の claim を使う (B の情勢の多くは窓の中で
    開設され、claim の主題は変わらない)

## 3. 線 (両方を満たせば合格)

1. B で規則が外す行のうち、Opus が無関係とした行の割合 **≥ 85%**
2. B で規則が残す行のうち無関係の割合が、現状 (505 行中 240 = 47.5%) の **半分以下 (≤ 23.8%)**

参考に、B で外す行のうち Opus が関係ありとした行 (= 失う正しい根拠) の数と、開設 1 件あたりの残る根拠の
数の分布を併記する。

## 4. 不合格のとき

規則は変えずに shadow のまま出し、不合格の型 (外した正しい根拠・残った無関係の行) を読んで次の版を
別の事前登録で決める。同じ標本 B で規則を選び直した場合は「見込み」と明記する。

## 5. 再現

`scripts/replay_seed_cluster_filter.py` (ブランチ `fix/synthesis-audit-1128`、既定は読むだけ)。

## 6. 結果 (2026-11-28、ブランチ `fix/synthesis-audit-1128` の 784cc6a6)

- 母集団 A: 開設 457 件・seed の根拠 2,914 行のうち外れる 1,045 行 (外れる行のある開設 292 件、退避 7 件)。
  出どころ別: 塊 (`detect_bundles.final_article_ids`) 518 行中外れる 4 行 / それ以外 (拡張・過去文脈) 2,396 行中
  1,041 行。**汚れの大半は塊ではなく拡張・過去文脈から来ている** (監査 §3.1 の「塊の全記事を seed にする」は
  主因ではなかった)。開設 1 件あたり残る根拠は 1 件 117・2 件 74・3 件 63 …
- 検証集合 B (監査の Opus の正解、seed 505 行): 外す 110 行 (無関係 101・関係あり 9)、残す 395 行 (無関係 139)、退避 6 情勢
  - **線 1 合格**: 外す行の無関係 91.8% (≥ 85%)
  - **線 2 不合格**: 残す行の無関係 35.2% (現状 47.5% の半分 23.8% 以下が線)
- 残す行の無関係 139 行の型 (名前の一致の中身を読んだ): 一般語の一致 (cve・データ・アプリ・メールアドレス・サイト等、
  `name_relevance.GENERIC_WORDS` に無い語) と、同じ供給元の侵害の下流の別の被害組織 (供給元の名前で一致)。
  後者は監査の Opus の判定自体が割れている (同じ型の記事が関係あり/なしの両方)
- 旗は事前登録 §4 どおり規則を変えず shadow (compose の既定)
- 参考 (**同じ標本 B で選んだ見込み**): 名前のうち直前 24h の配信記事のプールで 5 件以上に出る語を照合に使わない
  版は、残す行の無関係 21.6% (線 2 を満たす) だが外す行の無関係 80.3% (線 1 を割る)。失う正しい根拠の多くは
  供給元の下流の型で、P4 (親子の情勢、docs/output_audit_1128_followups.md §1) と一緒に決める

---

> 結果 (2026-12-28 棚卸し): FL-08 (8-2) で `LEDGER_SEED_CLUSTER_FILTER` を削除済。

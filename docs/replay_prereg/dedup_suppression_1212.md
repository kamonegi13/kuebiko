# 事前登録: 配信直前の重複判定の抑止は正しいか — s26r 世代の測り直しと `DEDUP_PAIR_PROBE` の判定 (2026-12-12)

[dedup_v2_check.md](dedup_v2_check.md) §6 の事前登録の実施。11-27 の測定 (抑止 70 組の 49% が別の事象) は厳格化・ROOT_DELIVERED・DEDUP_VICTIM_PRIMARY 等の前。
11-28 以降は shadow の記録 `dedup_pair_probe` が毎時たまっているので、**現在の抑止の質**と**問いで外す規則の質**を同じ標本で測る。

## 1. 標本 (凍結)
- 母集団: `shadow_events` の `dedup_pair_probe` (11-27 15:05Z〜12-12 04:04Z、組 (記事, 根) で重複を除いた 623 組)。
  `would_release` (P(同一) < 0.5 = 問いが「抑止は別の事象」と判定) × 層 (content_dedup・victim_org dedup・cve dedup・cross-ch dedup) の 8 セル:
  外す 158 (content 81・cross-ch 15・cve 12・victim_org 50) / 抑止のまま 465 (136・85・40・204)。
- 抽出: 各セルから seed 20261212 で 15 組 (足りないセルは全件) = **117 組**。凍結 `data/eval/dedup_1212/sample_c.jsonl` sha256 `823a48bd0691a4b9892f7f18be9802d70ea81389bbd67dc8c2c129295f8b86c8`、作り方 `build.py` 先頭 16 桁 `a4b19f67ef0095b9`。
  各側は記事 1 件 (題・媒体・日付・要約 600 字まで)。

## 2. 正解
- 道具 `label_c.py` 先頭 16 桁 `75f40cd1942f9b52` (評価 C と同じ道具・語彙・読み方 v2、Opus 5.5 高、組 1 回・2 回目は左右を入れ替え・割れたら 3 回目の多数決、上限 400 回)。
- same のみ「抑止は正しい」。lineage・contains・different は誤り (別の事象の記事を配信しなかった)。boundary・unclear は分母から外し数を報告。
  ⚠ 「同じ事象でも新しい事実を含む続報は配信すべき」場合 (I-1〜I-4) はここでは測らない (事象の同一性だけ)。

## 3. 判定 (結果を見る前に固定)
- **外す側 (would_release = true) で same でない割合 ≥ 85% かつ、抑止のまま側 (false) で same の割合 ≥ 85%** → `DEDUP_PAIR_PROBE=1` を提案 (利用者判断)。
- 報告 (線なし): 現在の抑止全体の誤りの率 = セルの母数で重み付けした「same でない」の割合、層別、P(同一) の帯別。
- 区間は Wilson 95%。標本が小さいセル (cve・cross-ch の外す側) は件数で読む。

## 4. 結果 (2026-12-12、Opus 237 回・割れ 3 組が 3 回目、上限 400)

| セル (外す × 層) | 母数 | 標本 | same | same でない |
|---|---|---|---|---|
| 外す × content_dedup | 81 | 15 | 0 | 15 (different 14・contains 1) |
| 外す × cross-ch dedup | 15 | 15 | 0 | 15 (different 14・lineage 1) |
| 外す × cve dedup | 12 | 12 | 0 | 12 (different 6・contains 4・lineage 2) |
| 外す × victim_org dedup | 50 | 15 | 1 | 14 (different 12・contains 1・lineage 1) |
| 抑止のまま × content_dedup | 136 | 15 | 10 | 5 (lineage 3・contains 2) |
| 抑止のまま × cross-ch dedup | 85 | 15 | 8 | 7 (lineage 5・contains 2) |
| 抑止のまま × cve dedup | 40 | 15 | 7 | 8 (lineage 6・contains 2) |
| 抑止のまま × victim_org dedup | 204 | 15 | 14 | 0 (境界 1 を除く) |

- **外す側 (P(同一) < 0.5): same でない 56/57 = 98.2% (Wilson 0.91〜1.00) → 線 85% を満たす。** 外した 1 組だけが本当の重複 (victim_org 層)。
- **抑止のまま側: same 39/59 = 66.1% (0.53〜0.77) → 線 85% を満たさない。** 残る誤りの抑止 20 組は全部 lineage (14)・contains (6) = 関連する別の事象 (同じ事案の別の側面・別の日の続報)。
  v2 の問い (4 択でなく「同じ事象か」) は、same と lineage / contains を分けられない。層別: victim_org 層は 14/14 で正しい。content・cross-ch・cve の 3 層に残る。
- **現在の抑止全体の誤り率 (セルの母数で重み付け): 41.9%** (11-27 の 49% から下がった。厳格化などの効果かは標本が違うので断定しない)。
- 事前登録の判定: **2 条件のうち 1 つが届かないため `DEDUP_PAIR_PROBE=1` は提案の対象外**。ただし**利用者方針 (線に届かなくても本番より良く、どの指標も悪化しないなら適用してよい)** の観点では、
  外す 25% の抑止 (約 10 件/日) はほぼ全て配信すべき別の事象 (98%)、外すことで悪化するのは本当の重複の 1.8% だけ。抑止の誤り率は 41.9% → 約 34% (残りの抑止の誤り率)。利用者に諮る。
- 次: 残る lineage / contains の誤りの抑止 (抑止の 34%) は、4 択の問い v3 (同一 / 系統 / 包含 / 別) を当てれば分けられる見込み (設計 W4、0 Opus 回)。

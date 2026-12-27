# 統合の lineage の関門 (`EVENTNEWS_MERGE_LINEAGE_GATE`) の確かめ — 事前登録 (下書き)

- 作成: 2026-11-11。**この文書のコミットが標本の選び出し・Opus の裁定より前**。作成時点で本書の標本・ラベルは 1 件も無い
- 対象の変更: ブランチ `feat/merge-lineage-gate` (焦点の照合が lineage = 修正 ⇔ 悪用 の事象の組を、旗 `1` のとき結ばない。
  既定 shadow = `event_merge_vetoes` に `lineage_shadow` で記録するだけ)
- 対象の目標: `docs/accuracy_targets.md` §4.4「事象の統合 / 適合率 ≥ 95%」(台帳 `AT-1`)。
  定義は `docs/event_identity_definition.md` (修正 ⇔ 悪用・派生は別の事象で、関係 (系統) で結ぶ)
- 状態: **下書き**。実行の道具はまだ無い (§9)

## 0. 背景と、結果を見る前に分かっていること

- AT-1 v2 (`docs/replay_prereg/merge_precision_v2.md`、`gold:at1_merge_precision_1111`、窓 decided_at 10-25〜11-11 JST) で
  P = 77 / (77 + 14) = 0.846 (未達)。different 14 のうち kind=lineage 8
- 同じ 100 組への当て直し (LLM なし、判断記録の `focus_class` を読むだけ。**この 100 組は関門を考えた標本なので「見込み」**):
  関門が止める組 = 判断記録で lineage の 11 組 = different 3 (いずれも lineage)・same 6・境界 1・割れ 1。
  P の点推定 0.846 → 0.866、正しい統合を 6/77 失う。lineage の誤り 8 のうち 5 は焦点の照合で lineage にならない
  (同じ種別どうし = 別主体の修正・PoC・教材、または片側の種別が空)
- **見込みでは本書の線 A (§6) は通らない公算が大きい** (止める組の本当に別は 3/9)。それでも測るのは、
  (1) AT-1 の 11 組がほぼ 1 つのハブ (複数の続報を束ねた大きな事象) に偏り、別の事象で同じ傾向かを確かめるため、
  (2) 関門の判断を shadow の記録から新しい組で確かめる形 (§2) を固定するため
- 直近 30 日 (判断記録 344 件、10-22〜11-11) で関門が止める統合は 28 件 (8.1%)、うち 18 件が 1 つのハブ

## 1. 仮説

- H-A: 関門が止める組 (lineage) は、Opus の盲検で「本当に別」(different、kind を問わない) の割合が 0.80 以上
- H-B: 関門が通す組 (lineage でない統合) の適合率は、AT-1 v2 の P (0.846) より下がらない
- H-C: 関門で失う正しい統合は、窓の正しい統合の 5% 以下

## 2. 母集団

- 窓: **2026-11-11 00:00 JST 以上** (`2026-11-10T15:00:00` UTC 以上 = AT-1 v2 の窓の終点の直後)、
  **終点 2026-11-16 00:00 JST** (`2026-11-15T15:00:00` UTC 未満)。UTC の文字列比較
- **止める組 S**: 表 `event_merge_vetoes` の `klass='lineage'` の行 (action は `relation_candidate` / `lineage_shadow` /
  `lineage_blocked` のどれでも — 関門の判断は 3 つとも同じ照合の結果で、action はその時の旗の違いだけ) のうち
  `first_seen_at` が窓に入るもの。組 = (item_a, item_b)
  - 本番に関門を入れる前 (旗が無い間) の行は `relation_candidate`。照合の計算は同じなので S に含める
- **通す組 P**: 表 `event_merge_decisions` の decided_at が窓に入る行のうち、(target_id, absorbed_id) が S に無く `focus_class` ≠ `lineage` のもの
- **AT-1 との重なりの除外** (数える欄を作る):
  1. 組 (順不同) が AT-1 v2 の sample.jsonl の (target_id, absorbed_id) と同じ
  2. 吸収された側 (S は item_a / item_b のうち first_seen が新しい側) が AT-1 v2 の target_id・absorbed_id のどれか
  3. 判断の辺の記事 (S は veto の組を支える記事対を判断記録・事象の構成から復元できる範囲) が AT-1 v2 の `edge_articles` に現れる
  - **同じハブを吸収先に持つことは除外しない** (除外するとハブへの統合が丸ごと外れ、関門の主な対象が測れない)。
    代わりに吸収先の根が AT-1 v2 の target の根と同じ行に印 `at1_root` を付けて層別に報告する
- 汚染の除外: AT-1 v2 §7 の `train_event`・`edge_direct`・`judge_overlap` をそのまま当てる。`judge_overlap` の一覧に
  AT-1 v2 の gold.jsonl (`gold:at1_merge_precision_1111`) の辺の記事を足す
- 除外して数える欄: AT-1 の重なり (規則ごと)・汚染 (欄ごと)・事象から記事が読めない行・undo 済み (除かず印)

## 3. 期間と事象時刻の分割

- 調整は行わない (関門の定義は AT-1 v2 の結果を見て作ったので、AT-1 v2 の窓は調整側。本書の窓はそれより後)
- 窓は判断の時刻 (decided_at / first_seen_at) で切る。統合の判断そのものが測る対象なので事象時刻ではなく判断の時刻を使う
  (記事の事象時刻は報告に分布だけ併記)

## 4. 標本と重み

- **S は全件** (上限 40。超えたら `random.Random(20261116)` で 40 を抜き、重み = |S| / 40)
- **P は 60 組** (層 = `rescued`、窓内の母集団比で比例配分、乱数種 `random.Random(20261116)`)。60 未満なら全件
- **S の最小数: 16** (全件が本当に別でも Wilson 下限が 0.80 を超える最小の n)。
  終点の時点で除外の後の |S| < 16 なら、終点を **2026-11-23 00:00 JST**、それでも足りなければ **2026-11-30 00:00 JST** に延ばす
  (延ばすのは最大 2 回、P の窓も同じ終点に揃えて抜き直す)。11-30 でも |S| < 16 なら**判定不能** (関門は shadow のまま)
- 見込み (作成時点の判断記録から): 統合は直近 7 日 95 件 (13.6 件/日)・直近 14 日 284 件 (20.3 件/日)、
  lineage の割合は 14 日で 8.1% (23/284)・7 日で 4.2% (4/95)。11-16 までの 5 日で統合 **約 68〜102 件**、
  S は **約 3〜8 件** で最小数 16 に届かない公算が大きい。11-23 で S 約 7〜19、11-30 で約 10〜30 の見込み。
  ハブへの集中 (30 日で 28 件中 18 件) が続くなら、S の多くが 1 つの根に寄る

## 5. 正解 (Opus、盲検、2 回)

- AT-1 v2 §5 と同じ: `claude-opus-5-5`、effort `medium`、1 組を独立に 2 回、2 回目は X/Y を入れ替え、入力は両側の代表記事
  (辺の記事を優先し最大 3 件、見出し・出典名・公開日・本文の先頭 1,500 字)、事象の見出しは渡さない。
  ルーブリックは `scripts/at1_merge_precision.py` の RUBRIC (rubric_id `at1-merge-precision-v1`)。
  **S と P を混ぜて順序を乱し、どちらの組かを Opus に知らせない** (盲検)
- 上限: **(|S| + |P|) × 2 × 1.1 回** (最大 (40 + 60) × 2 × 1.1 = 220)。LimitReached・利用の上限の応答で止め、途中を保存する
- 正解集の id は `gold:merge_lineage_gate_<実行日 MMDD>`。学習・調整に使わない

## 6. 指標と合否の線

- 確定ラベル = 2 回の一致 (不一致は `disputed`)。境界 (`boundary`)・`disputed` は主の数から外し、悲観側 (誤りに倒した値) を併記
- 3 値の一致率 ≥ 0.80 でなければ判定不能 (数値は探索的として報告)
- **線 A (止める組)**: 本当に別 = different (kind を問わない) / (same + different)。
  **Wilson 95% 下限 ≥ 0.80** (焦点の関門 F2 の継続の線 `docs/eventnews_focus_redesign.md` §9.4 と同じ)。
  あわせて根ごとに 1 票 (根の中の多数) にした点推定も ≥ 0.80 (1 つのハブで決まらないように)
- **線 B (通す組)**: P_pass = same / (same + different)。**点推定 ≥ 0.846** (AT-1 v2 の P)。Wilson 上限 < 0.846 なら不合格
- **線 C (失う正しい統合)**: (S の same の推定数) / (S の same の推定数 + P の母集団へ引き伸ばした same の推定数) **≤ 0.05**
- 判定: A・B・C すべて満たせば「`1` に上げる提案を出してよい」(上げるのは利用者の判断)。A か C を満たさなければ **shadow のまま**。
  B だけ満たさないときは関門と無関係の悪化なので AT-1 の再測定へ回す
- 併記 (合否に使わない): 層別 (`rescued`・`at1_root`)・different の kind の内訳・lineage の理由 (`advisory_vs_exploitation` / `derivative`)・
  関門で止まらない lineage (P の中で Opus が kind=lineage とした組の数 = 関門の取りこぼし)

## 7. 汚染の鍵

- AT-1 v2 §7 の定義をそのまま使う (調整側の集合 T も同じ一覧)。加えて AT-1 v2 の 100 組の事象・辺の記事を T の判定集との重なりに足す (§2)
- 推移的な閉包は使わない (AT-1 v2 §0 の理由と同じ)

## 8. 判定集の同一性

| id | path | sha256 | 行 | 作成 |
|---|---|---|---|---|
| `gold:merge_lineage_gate_<MMDD>` | `data/eval/merge_lineage_gate/gold.jsonl` | (作成時に manifest と台帳へ) | ≤ 100 | 本書 |

## 9. 実行の前提

- 道具はまだ無い。AT-1 v2 の道具 (`scripts/at1_merge_precision.py`) に「S の読み出し (event_merge_vetoes)」と
  「AT-1 との重なりの除外」を足す形で作る。`require_prereg("merge_lineage_gate", …)` を通す
- 本番 DB は `docker exec postgres psql` の read-only セッションで読むだけ。manifest に prereg の sha・HEAD・件数・乱数種・標本の sha256
- 関門の旗を本番で `1` にしない (S が窓の中で結ばれずに消えると P の母集団が変わる)。shadow か `0` のまま測る

## 10. 変更履歴

- 2026-11-11 下書きを作成 (実行前。窓・最小数・延長の規則・線 A〜C を固定)

---

> 結果 (2026-12-28 棚卸し): (dropped) — EVENTNEWS_MERGE_LINEAGE_GATE: no registry entry

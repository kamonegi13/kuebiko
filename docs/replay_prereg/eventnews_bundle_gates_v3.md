# 事前登録: 束ねの関門の再現 3 回目 — 結合信号を主たる被害組織に絞る (C)・一括の記事をまとめ扱いに (D) (2026-11-28、計算の前)

## 1. 発端

2 回目 ([eventnews_bundle_gates_v2.md](eventnews_bundle_gates_v2.md) §6) で、毎時の束ねは提供者名・親会社名・掲載の 1 社名を
被害組織名 (victim_org) として**共有して**入ることが分かった (判定の後段の規則・v2 では止まらない)。結合信号の側を直す 2 案を、
**LLM なし・決定論**で測る ([群化の設計 §17.5](../eventnews_grouping_plan_v2.md))。

## 2. 正解・窓・線 (1・2 回目と同じ)

- B25 の事案分け: `data/eval/bundle_gates_1128/partition_def1128.jsonl` (sha256 `4df9733bdf30d53525f620829e83290a2a47e1215be29b7c1da4d22c7e6861be`、定義 11-28)。
  凍結の後に事象へ入った記事は数えない (2 回目と同じ)。
- 窓: 2026-11-14T03:00Z 〜 2026-11-28T03:00Z の毎時の参加と統合 (`undone_at IS NULL`)。結合の一覧は 2 回目の `joins2.jsonl` を使う。
- 線: **(i) 阻止 (厳) ≥ 15/25** かつ **(ii) held-out の誤拒否 ≤ 5%**。(iii) 量 / 日は報告のみ。両方が (ii) を満たすときだけ (C) ∪ (D) も同じ線で判定する。
  参考に B25 の正しい結合を止めた割合も出す。Opus 0・GPU なし・DB は読み取り専用の接続。

## 3. 案 (いま固定)

### (C) victim_org の結合信号を記事の主たる被害組織だけに
- 記事の被害組織 = `article_entities` の victim_org を保存順 (`id` 昇順、`get_victim_orgs_ordered` と同じ) に並べたもの。
  被害組織の数 = `cti/dedup_v2.normalize_org` で畳んだ異なる値の数。
- 数が **3 以上**なら victim_org を結合信号に使わない。2 以下なら**先頭の 1 つ**だけを結合信号に残す (キーは本番と同じ `join_entity_key`、頻出ガードも本番どおり)。
- cve / actor / malware_family / tool は変えない。
- 毎時の参加: 候補と参加の時点のメンバーの組で「何が起きたか」の名前 (`concrete_shared_names` と同じ: cve / victim_org / malware_family / tool、アクター名を除く) を
  共有する組が 1 つも無くなるか、不変条件 (候補が全メンバーと名前を 1 つ以上共有) が崩れれば、参加を拒む (どちらで拒んだかも数える)。
- 統合: 判断の `edges_json` の各辺について、絞った結合信号 (頻出名の辺は頻出ガード前の名前を同じ規則で絞る) を両端が 1 つ以上共有し、
  共有がアクター名だけでなければ残す。残る辺の数が要る本数 (救済 = 1、それ以外 = 2、ただし辺の数が上限) を割れば拒む。
- held-out: S1・V1・pair_v2_apply・dedup_v2_check の same の全組で、絞る前は名前を共有し絞った後は共有しなくなる組の割合 (分母は same の全組。
  絞る前に共有していた組だけを分母にした値も出す)。

### (D) 一括の記事をまとめ扱いに
- 一括の記事 = 異なる CVE が `FOCAL_CVE_MAX` (= 3) を超える、または (C) と同じ数え方の被害組織が 3 以上。
- まとめ記事と同じく、一括の記事は既存の事象に参加せず、辺の相手にもならない。
- 毎時の参加: 候補が一括の記事、または 1 回目の結合信号で辺を持つメンバーがすべて一括の記事なら拒む。
- 統合: 一括の記事を端に持つ辺を外し、残る辺の数が要る本数を割れば拒む。
- held-out: same の組のうち片方でも一括の記事である組の割合。

## 4. 合格したとき

`feat/eventnews-bundle-gates` に旗つきで実装する (コードの既定 0・compose の既定 shadow、shadow は拒むはずの結合を事象 id・記事 id でログに出し
`SHADOW_EVENT_ALLOWLIST` に登録、`config/runtime_flags.yaml`・CLAUDE.md §7 の行、旗 0 は従来とバイト一致)。旗の名前: (C) `EVENTNEWS_PRIMARY_VICTIM_SIGNAL`、
(D) `EVENTNEWS_BULLETIN_AS_ROUNDUP`。

## 5. 結果

(計算の後に追記する)

# 台帳の証拠の割当 適合率の本番での測り直し (事前登録、2026-11-28)

docs/accuracy_targets.md §4.4「台帳の証拠の割当 | 適合率 | ≥ 80%」の測り直し。ラベル付けの前に書く。
(10-11 の交差検証 82% は規則が候補を出した 248 組での値で、本番投入後の再測定は無かった。
`ASSIGN_PROBE_FEATURE` は 11-12 から本番 0、`LEDGER_ASSIGN_STRONG_ANCHOR` / `LEDGER_SEED_STRICT` は 11-18 14:45 から本番 1。)

## 測る対象

本番の台帳の根拠 `situation_evidence` の行 (situation × article) が、その状況にとって**関連する根拠**か。
行の `assigned_by` (seed / anchor / token / nation / standing / standing_declarative) は問わない全体の値を主とし、層別を参考に出す。

## 標本

- 母集団: `added_at >= 2026-11-18T06:00:00` (= JST 11-18 15:00、上流の修正 6 旗の本番投入の後) かつ `weak_at IS NULL` の行。1,812 行
- 無作為 60 行: `(situation_id, article_id)` 昇順に並べ `random.Random(1128).sample(pop, 60)`
- 固定: `data/eval/ledger_assign_1128/items.jsonl` (gitignore 配下)。sha256 = `dace4eccf6620736cbd2faa34add0daef1fb0febc00a6715ed216d966a0ea6f6`
- 再構成: `data/eval/ledger_assign_1128/pop.py`。標本の内訳: seed 32・anchor 15・token 7・nation 3・standing_declarative 2・standing 1

## 正解の基準

Opus 5.5 (`scripts.s26_imp.opus`、ホストの bridge、effort medium) に、状況の題・現在の判定文と、記事の題・要約・本文先頭 (3,000 字まで) を見せ
「この記事は、その状況の判定を支える/反証する/文脈を与える**関連する根拠**か」を yes / no で判定させる
(本番の assigned_by・polarity は渡さない)。同じ事案・同じ主体・同じ CVE・同じ攻撃の別の報道や続報、判定の背景になる直接の文脈は yes。
名前・国・話題が似ているだけの別事案、一般論、判定文と関係のない記事は no。
独立 2 回 (2 回目は問いに札を足してキャッシュを分ける)、割れた件は境界として分母から除く。上限 140 回、並列 5。

## 指標と線

- 適合率 = yes ÷ (yes + no) (境界除く)。**線 = 80% 以上** (accuracy_targets.md の目標)。Wilson 区間を併記
- 標本は母集団からの一様抽出なので重みなし。層別 (assigned_by 別・kind 別) は件数が少ないので参考
- 1 期間・1 標本の 1 回の測定で、結果を見て線・定義を動かさない

## 結果

(下に追記)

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

### 見立ての安定 (反転) の測り直しも同日に実施 (定義は docs/replay_prereg/ledger_flip.md §2 と同一)

`scripts/replay/at3_ledger_flip.py` の `classify_flips` / `rate_block` をそのまま使い、窓だけ変えて本番の `situation_revisions` (8,730 行、SELECT のみ) から数えた (LLM なし)。
窓の再現確認: 10-03〜11-09 は 131 反転・観測できる 89・戻った 7 (7.9%) で 11-10 の結果 (result.json) と一致。

| 窓 (改訂の created_at) | 反転 | 観測できる | 元に戻った | 率 | 区間 |
|---|---|---|---|---|---|
| 10-19 〜 11-28 | 122 | 94 | 5 | **5.3%** | Wilson 2.3〜11.9 / situation 単位 bootstrap 1.1〜10.8 (76 situation) |
| 10-19 〜 11-18 14:45 (上流の修正の前) | 97 | 76 | 5 | 6.6% | Wilson 2.8〜14.5 |
| 11-18 14:45 〜 11-28 (後) | 25 | 18 | 0 | 0% | Wilson 0〜17.6 |

観測できない: 次の行が無い 24・次が 14 日超 4。分割は反転の created_at で行い、次の行は窓の外でも使う (前の期間の反転の「次」が後の期間に入りうる)。
(参考: 10-03〜11-09 は 7.9%、10-02 前は 20/103 = 19.4%。)
判定: 点推定 5.3% は目標 5% をわずかに超える (区間の上限 10.8〜11.9% > 5%)。事前登録 §6 の「改善」(bootstrap 上限 < 20%) は満たす。11-18 以降は 0/18 だが標本が小さく目標達成とは言えない。

### 台帳の証拠の割当 適合率

- Opus 2 回の判定は 60 行すべてで一致 (境界 0、取得できなかった記事 0)。呼び出し 120 回 (上限 140 以内)
- **適合率 = 31/60 = 51.7%** (Wilson 95% 39.3〜63.8)。**線 80% に未達**
- 層別 (参考、件数小):

| 層 | yes / n | 率 |
|---|---|---|
| assigned_by = seed | 18 / 32 | 56.3% |
| anchor | 7 / 15 | 46.7% |
| token | 3 / 7 | 42.9% |
| nation | 2 / 3 | 66.7% |
| standing / standing_declarative | 1 / 1、0 / 2 | - |
| polarity = neutral | 25 / 54 | 46.3% (Wilson 33.7〜59.4) |
| polarity = supports / contradicts | 5 / 5、1 / 1 | - (母集団では supports 220・contradicts 18 = 13%) |
| kind = event | 30 / 57 | 52.6% |

- 誤り 29 件の型 (理由文の通読): すべて polarity = neutral の行。(1) 同じ型の別事案 (別の組織の漏えい・別製品の CVE・別の攻撃集団) を、話題・脆弱性クラス・ランサムウェアという共通点だけで結んでいる (約 20 件)、(2) 地政学・諜報の一般論記事を日本の常設の問いに結んだもの (3 件程度)、(3) 状況の判定文が別の事案へ移っていて記事が古い題に当たるもの。seed 由来の行が半分以上で、`LEDGER_SEED_STRICT` (11-18 on) 後も開設時の拡張で無関係な行が残る。
- 解釈の注意: (a) 本測定の対象は assigned_by を問わない全 non-weak 行 (母集団の 87% は polarity=neutral = 評価で支持・反証に使われていない行)。10-11 の CV 82% は「規則が候補を出した組」を ML で絞った後の精度で、定義が異なり直接の比較はできない。(b) 評価に使われる supports / contradicts の行 (母集団の 13%) は標本が 6 件で 6/6 だが、率は推定できない。(c) Opus の基準は「判定文の支持・反証・直接の文脈」で厳しめ。neutral の行は台帳の評価 (改訂) の入力にはなるが、読まれて neutral のままのものは設計上「背景」であり、無関係と同義ではない。
- 次の候補: neutral かつ未読 (read_at NULL) の行が評価に入らず無害か、それとも画面・件数・KPI に出ていて害かを確かめる。supports / contradicts だけの適合率を別の標本 (50 件程度) で測る。
- 成果物 (gitignore): `data/eval/ledger_assign_1128/{items.jsonl,pop.py,label.py,labels.json}`

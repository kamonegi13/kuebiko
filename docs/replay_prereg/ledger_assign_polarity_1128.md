# 台帳の証拠 (supports / contradicts の行) の適合率と向きの測定 (事前登録、2026-11-28)

[ledger_assign_precision_1128.md](ledger_assign_precision_1128.md) の続き。前回は母集団の 87% が neutral で、評価に使われる
supports / contradicts の行は標本 6 件しかなく率が推定できなかった。ラベル付けの前に書く。

## 標本

- 母集団: `added_at >= 2026-11-18T06:00:00` (JST 11-18 15:00) かつ `weak_at IS NULL` かつ `polarity IN ('supports','contradicts')`。238 行 (supports 220・contradicts 18)
- 無作為 50 行: `(situation_id, article_id)` 昇順に並べ `random.Random(1128).sample(pop, 50)`
- 固定: `data/eval/ledger_assign_1128/items_polar.jsonl` (gitignore 配下)。sha256 = `88670e80d75daad455c5dd1aac9646c412e7f877fcbc475a56c9e95cadc54d9c`
- 再構成: `data/eval/ledger_assign_1128/pop_polar.py`。内訳: seed supports 31・anchor supports 10・standing_declarative supports 4・seed contradicts 2・token supports 1・token contradicts 1・nation supports 1

## 正解

Opus 5.5 (medium、ホストの bridge)、状況の題・現在の判定文、記事の題・要約・本文先頭 3,000 字を見せ (本番の assigned_by・polarity は渡さない)、
1 回の問いで 2 つを答えさせる: (1) 関連する根拠か (前回と同じ基準・文面)、(2) 向き = supports (判定文を支える) / contradicts (反証する) / neither (関連はあるが支えも反証もしない・関連しない)。
独立 2 回 (2 回目は札を足す)、(1) が割れた行は境界で適合率の分母から除く。向きは両回一致した行だけ。上限 110 回 (想定 100)、並列 5。

## 指標と線

- **適合率** = (1) が yes の割合 (境界除く)。**線 80% 以上**。Wilson 下限も報告。標本は一様抽出で重みなし
- **向きの正しさ** = 適合 yes の行のうち、本番の polarity と Opus の向きが一致する割合。supports / contradicts 別にも出す (contradicts は件数が少なく参考)。線は置かない (報告のみ)
- 結果を見て線・定義を動かさない

## 結果

(下に追記)

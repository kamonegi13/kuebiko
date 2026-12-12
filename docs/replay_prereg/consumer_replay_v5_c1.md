# 事前登録: 消費者の再現 C1 の再測定 — 第 5 版の記録 + 併用式 (2026-12-12)

設計 [docs/design/per_org_record.md](../design/per_org_record.md) §8.2・§12、第 4 版の C1 (`data/eval/consumer_replay_1212/c1_result.json`)、
パイロット [per_org_record_v5_pilot.md](per_org_record_v5_pilot.md)、教師の付け直し [per_org_record_v5_teacher.md](per_org_record_v5_teacher.md)。
**Opus を呼ぶ前に書いて固定する。併用式・欄の対応・線は結果を見て変えない。**

## 0. 位置づけ (注意)

D1 の 180 件 (標本 REP) は、第 4 版の失敗の型を見つけた標本 = **スキーマ (第 5 版の `access_confirmed`) の調整に使った標本**である。
この再測定は「第 5 版 + 併用式が C1 の失敗を直すか」の確認であって、**独立な検証ではない**。独立な部分はパイロットの新しい標本 60 件だけ。
合格しても「調整標本で直った」と読み、本番の効果の根拠にはしない。

## 1. 標本・道具 (sha 固定)

- 標本: `data/eval/per_org_gold_1212/sample_REP.jsonl` 180 件、sha256 `dfac8ee07538455cbb165881f0fee900f024120dd215ccee52f8c2dfb081d83c`
- 指示: `instruction_v5.txt`、sha256 `6c50d8f3e69541275c726ece6a382aeb32a2cb2233106ed866798ad15c95e08d`
- 判定: Opus 5.5 (`claude-opus-5-5`)・effort high・3 回独立・入力は見出し・媒体・日付・本文。`label_rep_v5.py` (= `label_v5_T.py` の写し、標本と出力先と上限だけ違う)。
  結果は `results_REP_v5/pass{1,2,3}.jsonl`。adjudication_cache 経由・pid 排他・外側の再実行ループなし・並列 2。GPU・DB・docker 不使用。
  呼び出し上限 600 (180 × 3 = 540 + 再試行)。先に `--limit 1` で形を確かめる。
- 道具の sha256 (実行前):
  - `per_org_gold_1212/label_rep_v5.py` cfe803063717e1b6e03123bdcc3e6122624b3619121532e6e77f63710e8ee550
  - `per_org_gold_1212/aggregate_v5.py` ab02e2f8948e72c0e228ff528c8b229cd9e98f30f5e9b69b42c8aa17e729e5b4
  - `consumer_replay_1212/c1_jp_urgent_v5.py` 42e01fe50034fb5152151eee9625b89df94d958b37c73dad929dbb94a988ce90
  - 変えていない既存: `c1_jp_urgent.py` e25bbae4489ac96c95cb1232d11b16c73322bd338c0c1303b4f011241361ce97、`record_view.py` 98816e5d0b00700252a936d41f6fd368daba0ea082e0cdde831af4034055aa4e、`aggregate.py` e0f7d58e4e93b51785ab905eb6105c012e3b08890a0c02350048e9f8e80387f2

## 2. 集約

`aggregate.resolve` と同じ規則 (主題の集合が 2 回以上一致 → 主題の行の値は多数決、割れたら unresolved、3 回とも違えば unclear)。
**多数決の対象に `access_confirmed` を足す** (impact / confirmation / count_scope / access_confirmed)。別ファイル `aggregate_v5.py`。
記録が使えるのは status ok のみ。unclear / unresolved / 記録なしは今の値 (replay の `j_urgent`) に戻す (第 4 版と同じ)。

## 3. 変更点 (c1_jp_urgent_v5.py)

`c1_jp_urgent.py` の写し。変えるのは axes.confirmation の作り方だけ:

```
confirmation = "confirmed"  if access_confirmed ∨ (confirmation == "confirmed" ∧ impact == "data_exposure")
             = 行の confirmation   それ以外
```

jp・impact・victim_size・件数 (主題の行の count_expr、count_scope==own のみ)・選ぶ主題の行 (country=JP の先頭、無ければ先頭)・
R の alert 側・法執行・記事の型の除外は c1_jp_urgent.py と同一。

## 4. 線 (D1 の線のまま、設計 §8.2)

R_alert ≥ 0.546 (= D1 の 0.576 − 0.03) **かつ** P_strict ≥ 0.949。両方満たして合格。
併記: 誤報数・失う alert・増える alert・第 4 版 REC (R_alert 0.515・P_strict 0.965、失った alert 7 件) との比較・まだ失っている alert の型の内訳 (架空化して記す)。

## 5. 結果

実行: Opus 5.5 540 回 (最初の形の確認 3 回 + 本番 537 回、上限 600 以内)、結果 `results_REP_v5/pass{1,2,3}.jsonl`、集約は ok 178 / unclear 1 / unresolved 1
(記録なしの 2 件は今の値)。`c1_jp_urgent_v5.py` の出力は `data/eval/consumer_replay_1212/c1_result_v5.json` (失った alert の明細つき)。
今の規則の再現 (baseline_check) の不一致は 0 件。**併用式・欄の対応・線は実行前から変えていない。**

| 腕 | R_alert | P_strict | alert 件数/日 | 誤報 |
|---|---|---|---|---|
| D1 (今の規則) | 0.576 | 0.949 | 13.6 | 3 |
| REC 第 4 版 (c1_result.json) | 0.515 | 0.965 | 11.9 | 2 |
| **REC 第 5 版 + 併用式** | **0.586** | **0.969** | 13.6 | 2 |

- 線: R_alert ≥ 0.546 → **合格** (0.586)。P_strict ≥ 0.949 → **合格** (0.969)。両方満たす = 線に届いた。
- 第 4 版との差: R_alert +0.071、P_strict +0.004、誤報は 2 件のまま。D1 比では R_alert +0.011・P_strict +0.020 (誤報 3 → 2)。
- 失う alert 6 件 (正解が alert のもの 4 件、第 4 版は 7 件・同 5 件)、増える alert 5 件 (正解が alert のもの 4 件、第 4 版は 1 件・0 件)。
- 委託先・顧客の取り違え型の記事は 1 件で、どの腕も alert にしていない。

### まだ失っている alert の型 (架空化)

1. 「不正アクセスは確認されず、流出の可能性」の型 (正解 alert、2 件): 例「ある小売の通販サイトで約 5 万件の顧客情報が流出した可能性」— `access_confirmed` が false、confirmation が possible なので併用式でも confirmed にならない。
2. 件数が小さい (閾値未満) 型 (正解 alert 2 件・japan_watch 正解 2 件を含む計 4 件): 例「ある自治体で職員 14 名分の情報が漏えい」— 侵入は確認 (access_confirmed true) だが件数が規則の閾値に届かず、規模も large/medium でない。正解 alert が 2 件、japan_watch が正解のものが 2 件 (後者は規則どおりの落ち)。

(第 4 版の失敗の主因だった「侵入は確認・流出は可能性」の型は、`access_confirmed` で救えた。残りは記録の形でなく規則の側 (件数の閾値・流出の可能性の扱い) の問題で、第 5 版の範囲外。)

### 注意 (調整標本であること)

§0 のとおり、この標本は第 4 版の失敗の型を見つけ、第 5 版のスキーマを決めた標本である。この合格は「失敗の型を直す設計が、その型を見つけた標本で効いた」という確認にすぎず、独立な検証ではない。
独立な根拠はパイロットの新しい標本 60 件 (per_org_record_v5_pilot.md) に限る。本番への効果の見積もりに使わない。
また k/n の件数は標本の層化の重みつきの率の分子・分母で、点推定の差 (+0.071) は Wilson 区間 (REC 0.515 の下限 0.441 〜 上限 0.674) に比べて小さく、第 4 版との差は統計的な有意差とは言えない。

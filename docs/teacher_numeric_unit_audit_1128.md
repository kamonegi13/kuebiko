# 教師データの数値の単位の監査 (2026-11-28)

s27 / n21 の学習に入る教師で、過去に出た数値の単位の誤り (インドの単位 lakh・crore の換算、
million/billion/thousand ↔ 万・億・兆 の桁、版範囲の端、金額・件数の桁) が残っていないかを調べた。
件数と型だけを記す (本文・被害組織名は書かない)。教師データ自体は gitignore の data/mlx にあり、編集していない。

## 1. 対象

| 系 | 集合 | 一意の行 (ioc_verify を除く) |
|---|---|---|
| S | dataset_s27_rb8_det3 (11-28 の最新)・det2・親 dataset_s26_rb7_sirword | 各 約 5,000 (全課題) |
| N | dataset_n20_b3 (n21 の親) の translate・event_news | 875・756 |
| N | n21_teacher/translate (trillion・recovered・gaps・DPO の chosen) | 167 |
| N | n21_teacher/eventnews (v8/fixed・DPO の chosen・v8b の書き直し 60 行 = 実行中の写し) | 777 + 60 |

重複を除いた全体 8,474 行のうち、出力に 万・億・兆・千 付きの数がある行は 951。

## 2. 方法 (決定論)

- 出力の 万/億/兆/千 付きの数それぞれを、入力の数量と相対 1% 以内で照合する。入力からは課題の雛形の行
  (同じ課題の 3% 以上の行に出る行) を除き、英語の scale 語 (thousand・million・billion・trillion・lakh・crore・
  lakh crore・milliard)・K/M/B の接尾辞・通貨の接頭辞 (USD2.5 billion 等)・範囲・語の数詞 (six million・
  a million)・韓国語の 만/억/천・日中の位取り (百万・千万・萬・亿)・仏語の小数点のカンマを数値にする。
- 一致しない数は型に分ける: 桁ずれ (10^±1〜4 で一致)・近似 (10% 以内)・円換算・雛形の基準値 (triage の
  「10 万件以上」等)・一致なし。
- 原文の scale 付きの量の有効数字が別の桁で出力に出ていないか (有効数字の照合)。
- 既存の照合も当てた: `src/cti/indian_units.py` と `translation_range_scale` (adb485d9、feat/translate-range-scale のみ、
  main には無い) の桁・版範囲。
- 照合の回収率の確認: 正しい行の 万/億/兆 を 1 桁ずらす・単位を替える注入 400 件で **96% を検出**
  (見逃しは入力の別の数と偶然一致したもの)。

## 3. 結果

**真の誤り 0 件**。旗はすべて読んで誤発火と判定した (不確かな行が無かったため Opus は使っていない)。

| 集合 | 課題 | 単位付きの数がある行 | 旗の立った行 | 真の誤り |
|---|---|---|---|---|
| S (det3・det2・sirword で同じ行) | summary | 196 | 4 | 0 |
| | triage | 93 | 5 (+ 雛形の基準値 68 項目) | 0 |
| | pair | 9 | 1 | 0 |
| | ach | 23〜27 | 0 (+ 共有の文脈の値 31 項目) | 0 |
| | judgment・pir_focus・detect_claim・dedup_judge・ach_aux | 17・42・9・12・4〜5 | 0 | 0 |
| N n20_b3 | translate | 106 | 6 | 0 |
| | event_news | 149 | 2 | 0 |
| N n21 | translate | 93 | 1 | 0 |
| | event_news (v8/fixed・DPO) | 155 | 2 | 0 |
| | event_news (v8b の写し) | 23 | 0 | 0 |

誤発火の型: 入力の数の合計 (30,000 + 300 + 50、4,300 万 + 4,200 万)・判定基準の閾値 (10 万件・1 億ドル)・
妥当な丸め (「34 万件超」・「100 万ポンドに迫る」)・要約が省いた crore の額・訳で lakh crore を原語のまま残した行・
`indian_units` が「4 億 5,900 万」の空白を読めない・`translation_range_scale` の有効数字の偶然の一致 (5 件)・
語の数詞 (five to 10 trillion・quatre milliards)。

- lakh / crore を含む入力は全体で 9 行。日本語にした額はすべて正しい。n20_b3 の translate 2 行は原語のまま残しており、
  n21 の gaps/quantity_rows の修正行がこの 2 行を置き換える (既知)。
- 版範囲の端 (before X → X 以前): 0 件。

### 単位と別件の発見

- 入力の本文が文字化け (Shift_JIS を GBK として読んだもの) の行: n20_b3 の translate 4 行・S 系の triage 1 行。
  出力は正しい日本語なので「読めない入力から本文を作る」形を教えてしまう。組み立ての担当に回した (外すか、正しく復号した入力に替える)。

## 4. 関門の提案 (未実装): scripts/sft_quality_gate.py の「数値単位の照合」

- 対象: summary・translate・event_news・pir_focus・ach (出力に 万/億/兆/千 付きの数がある行)。
- 落とす条件: §2 の桁ずれ型 (10^±1〜4 で入力の量と一致し、1% 以内の一致が無い) と有効数字の照合の型、
  lakh/crore の換算の不一致 (原語を残した行は除く)。
- 警告だけ: 一致なし・近似 (合計・丸め・換算の正しい形がありうるため、人が読む)。
- 雛形の行と雛形の基準値は照合から外す (外さないと triage だけで 68 項目の誤発火)。
- 測った誤発火率 (この監査の最終の照合): 単位付きの数がある 951 行のうち旗 21 行 (2.2%、すべて誤発火)。
  そのうち落とす型 (桁ずれ・有効数字・lakh/crore) は 2 行で、どちらも有効数字の照合が triage の雛形の閾値
  (10 万件・1 億ドル) に当たったもの = 雛形の値をこの照合からも外せば 0 行。素朴な版 (語の数詞・韓国語・通貨の接頭辞・改行で割れた数を読まない) では
  約 230 項目の旗で、誤発火の大半は解析の欠けだった。既存の `translation_range_scale` の桁の照合は単独では 5/5 が誤発火。
- 回収率: 注入 400 件で 96%。
- 実装の土台: data/mlx/s27_teacher/unit_audit_1128/ の nums.py・scan.py (ローカル)。

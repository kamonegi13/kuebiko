# n21 Stage 1 内容確認・先行修正レポート (2026-12-24)

## 1. 完了した作業

### 1.1 `deep_dive` 2 回目判定 (未完だった 36 行)
- スクリプト: `data/mlx/n21_teacher/audit_1224/dd_pass2_1224.py` (新規出力 `results_dd_p2_1224.jsonl`、既存 `results.jsonl` は無変更)
- 結果: 36/36 完了、`failed=0`、`stop=[]`、費用 **$9.49** (`TAG=n21_dd_p2_1224`、承認済 `n21` 枠 `CAP_USD=160` の内数 → 残枠約 **$150.51**)
- 全 91 行の 2 回判定内訳:
  - `(両方違反): 40` / `(両方問題なし): 30` / `(1回目のみ違反): 11` / `(2回目のみ違反): 10`
  - 新規に 2 回目だけ違反となった 10 行: `train:111, 820, 967, 988, 1209, 1228, 1312, 1454, 1690, 1759` (すべて `事実`、一部 `根拠` 併記)
- 内容分類 (違反 1 回以上 61 行の指摘文):
  - **両方違反 40 行のうち 28 行 (70%) が複数記事を束ねる総括文** (`共通` / `一致` / `いずれも` / `2 件とも` / `3 本` 等)。残り 12 行が個別事実・根拠
  - 割れ 21 行のうち 10 行が複数記事の総括文、11 行が個別事実・根拠

### 1.2 本番コード・プロンプト・テストの局所修正 (ローカル commit 済、**未デプロイ**)
- [claim_grounding.py](file:///path/to/kuebiko/src/assessment/claim_grounding.py): `_GENERIC_KATAKANA` に `"オンライン"`, `"インフラ"`, `"アドレス"` を追加
  - `synthesis_v10` の `overall_assessment` 47 行へ `gate_overall` を再適用した結果、置換は **4 件 → 1 件** (`5bafd040ced4`: `change: trend` のみ) に低下 (`26c937402cd5`, `e617011165e8`, `95b71c358380` の 3 件の誤検出が解消)
  - `trend_violation` は緩めず保守的に維持 (`5bafd040ced4` の教師文 1 文側を修正する)
- [body_translator.py](file:///path/to/kuebiko/src/cti/body_translator.py)・[mitre_sync.py](file:///path/to/kuebiko/src/cti/mitre_sync.py): 案 A に整合 (脅威アクター・マルウェア・ツール・作戦・民間企業・製品・サービスは原文維持。政府機関・軍・国際機関・公的機関は定着した日本語訳と初出での原語/略称の括弧併記を許容)
- [pir_spotlight_staged_v7.j2](file:///path/to/kuebiko/prompts/spotlight/pir_spotlight_staged_v7.j2): `notes` 段に「記事が単に触れていないだけの項目は unknown に書かない (記事自身が不明・未確認・未公表・調査中と書いている点だけ)」を 1 行追加
- 回帰テスト追加: [test_claim_grounding.py](file:///path/to/kuebiko/tests/unit/test_claim_grounding.py), [test_synthesis_overall_gates.py](file:///path/to/kuebiko/tests/unit/test_synthesis_overall_gates.py)
- 検証: `ruff check` OK、`mypy --strict` (2 ファイル) OK、`pytest` 関連 8 ファイル **210 passed**
- **重要**: 上記 3 本のプロンプト変更は **`n21` モデル切替と同期してデプロイ**する (まだ本番反映していない)

## 2. 課題別の内容確認サマリ (kuebiko のあるべき姿基準)

元ファイル (`dataset_n21_a10`, `synthesis_v10/outputs.jsonl`, `audit_1224/results.jsonl`) は無変更。

| 課題 | 主な内容確認結果 | 方針 |
| --- | --- | --- |
| `synthesis_v10` (114 行: overall 47 / pattern 67) | `overall` は上記関門修正で残 **1 行** (`5bafd040ced4`: `活動の活発化`→`状況の変化`)。`pattern_render` 7 行のうち **5 行が実誤り** (`58547c138b1e` `HashCorp`→`HashiCorp`、`83b0f0583791` `NHN Cloud`→`NHN PAYCO`、`e1d203ebd2a1` `生産停止`→`生産一時停止`、`fa2f60b1810b` 見出し「4 件すべて漏えい」の言い過ぎ、`bf01e37eb9e0` `VR-CIP基盤の全サービス`)。**2 行は入力どおり妥当** (`d2e16add574e`, `ec4938fcc6c6`) | 6 行を最小差分で修正 (Claude 不要)。修正後 `gate_overall` 47/47 通過を確認 |
| `spotlight` (287 行: notes 73 / outlook 5) | `notes` の **caveat 5 行 (`train:5/194/816/845/1725`) は全件正当な CTI 但し書き** (盲目的な正規表現削除はしない)。`unknown` の `(True, False)` 382〜383 件は大半が沈黙埋めだが、**候補本文には明示的非開示がある行が混在** (`train:10 #3`, `train:2100 #3`, `train:1331 #4`, `valid:41 #2`, `valid:41 #11` 前半。残り `broad_anc_hit=100` を精査)。`(False, False)` 49 件は大半が正当だが **擬装沈黙埋め等が混在** (`train:522 #11`, `train:550 #15`, `valid:33 #8`, `train:1067 #5` 前半)。`outlook` 5 行 (`train:410, 1252, 1503, 1896, 1925`) も沈黙言及を含むため個別確認 | `notes` は行・注記ごとの `keep/drop` 台帳を作成して反映。`outlook` 5 行は沈黙文の削除または最小修正 |
| `event_news` (743 行 / 両方違反 75) | 実誤りを確認: ①相対日付で `date=""` **24 行** + 未検出行の追加スキャン **64 件** (多くは `今年`/`昨年` で `YYYY-MM-DD`/`YYYY-MM` 外のため空維持、**約 16 件の `先週`/`今週`/`先月`/`今月`/`月曜` は要日付補完**。ただし「第 2・第 4 水曜日」や仮定の「今日」は除く) ②ハングル混入 1 行 (`train:1337`: `166만명`, `128억 3,600만`, `300만`) ③代名詞 `subject` 3 行 (`train:428` `Truffle Security`, `train:610` `NPO法人気象キャスターネットワーク`, `train:1654` `株式会社セレス`) ④数値の丸め (`train:1054`: `短期`/`長年` → `2年間`/`20年以上`)。一方 **`train:473, 1316, 1338, 1491, 2151` は原文・`refine_v8.j2` どおりで判定役の誤検出** (`solo` の anchor 仕様や `{I4}`/`{I5}` 識別子カタログ等) | 決定論/手修正で確定分を反映。残りの `事実`/`禁止`/`定義` 候補を原文照合し、本当に必要な行のみ Claude で修正 |
| `translate` (999 行 / 両方違反 188) | 案 A 整合で `禁止`/`定義` のみ **97 行**の大半が公的機関等の訳語+原語括弧で正当。**実誤り確定**: ①プレースホルダ崩れ **2 行** (`train:2109`, `train:2197`) ②末尾フッター・`**bold**` **68 行** (入力・出力の両側から除去する方針) ③中国語混入・誤訳・専門語未訳 (`train:1092` 先頭 `根据`、`train:2040` `Follow on`→`再生`、`train:2098` `開源`、`train:1164/1379/2142/2379` 定訳ある専門語の英語残し、`train:2454` 冒頭 2 行欠落)。`事実` 指摘の残りは原文英日照合が必要 | 確定分は手修正・両側除去。`事実` 指摘の残りを原文照合し、誤訳・欠落がある行のみ Claude 書き直し |
| `actor_sync` (124 行 / 両方違反 10) | 9/10 は公的・軍・国際機関の正当な日本語訳+略称括弧。実誤りは **`train:1423` (`initial access broker (IAB)` 未訳) の 1 行のみ** | `train:1423` を `初期アクセスブローカー (IAB)` に修正 (Claude 不要) |
| `deep_dive_select` (361 行 / 両方違反 43) | ルーブリック照合で**実違反の型を確認**: ①`roi` 見出し+リンクのみの SNS 投稿に `2` (`train:73, 157, 738` — 基準は「見出し程度は `1`」) ②`pir 5` を SIR 列挙外の APT 名へ付与 (`train:1098, 1198, 1270` 等 6 行) ③`pir 1↔2↔3` 境界 (`14` 行、台湾・豪州等) ④`novelty` 2 行、その他 16 行 | 43 行すべての候補本文と基準を照合し、実違反のみ対象化して修正 (Claude 呼び出し単価約 $0.41/件のため絞る) |
| `deep_dive` (91 行: 両方違反 40 / 割れ 21) | 両方違反の 28/40・割れの 10/21 が複数記事の横断総括文。単記事の誤記だけでなく「記事間で本当に共通しているか」の確認が必要 | 引用 `article_ids` 本文と照合し、過大一般化・根拠不足の行のみ Claude で修正・再検証 |

## 3. 次の一手と未決事項

1. **ローカル作業 ($0)**: `data/mlx/n21_teacher/fixes_1224/` に内容確認済みの決定論修正オーバーレイを作成する (`synthesis_v10` 6 行、`spotlight` 全注記の `keep/drop` 精査・`outlook` 5 行、`event_news` ハングル/代名詞/日付/数値、`translate` プレースホルダ/68 件のフッター両側除去/未訳修正、`actor_sync` 1 行)。併せて `translate` の `事実` 指摘行・`deep_dive_select` 43 行・`deep_dive` 61 行の原文照合を完了し、**Claude 書き直しが必要な確定件数と正確な費用見積もり**を提示する。
2. **未決 (Claude 実行前に確定)**: 上記照合で絞った `deep_dive` / `deep_dive_select` / `translate` / `event_news` の書き直し + 独立 2 名再検証の範囲 (残枠約 $150.51 内に収まるか確認)。
3. **その後**: `dataset_n21_a11` / `dataset_n21_a11_mix` 組み立て → `gate_n21.py` 15 項目 (`max_seq=18500`) → RunPod H200 学習承認。`s27` は `n21` 学習待ち中または完了後に着手 (`docs/handoff/s27_n21_fix_plan_1224.md`)。

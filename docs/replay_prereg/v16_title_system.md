# V16 — 見出し翻訳の system 文一致 (IS-07) 事前登録

## 1. 仮説
`title_translation.py` の `via_n` 経路で、学習データ (`dataset_n21b_sft_v2`) と同じ system 文「あなたは CTI (サイバー脅威インテリジェンス) アナリスト向けの翻訳者です。指示に従い自然な日本語の見出し 1 行のみを出力してください。」を送ることで、入力形式が学習時と一致し、見出し翻訳の品質が悪化せず検証関数 (`_is_valid_ja_title`) での棄却率が増えない。

## 2. 母集団と標本
- 母集団: 直近 30 日の `articles` のうち、原題 (`raw_title` または非日本語の `title`) に日本語かなを含まず、`summary` が存在する記事。
- 標本: 言語層（英語 / 中国語 / その他非日本語）ごとに層別抽出し、`md5(article_id)` 昇順で **100 件** 固定。
- モデル: `Step.ARTICLE_TRANSLATE` (`kuebiko-sft:n21b_sft`、`temperature=0.0`、`max_tokens=200`、`think=False`、本番と同一の `TaskPrefixClient`)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、毎時の空き時間 (`:20〜:29` / `:35〜:59`、停止なし)。

## 3. 腕
| 腕 | system 文 |
|---|---|
| A | `None`（現行本番、`TaskPrefixClient` が user 先頭へ印を付与） |
| B | `あなたは CTI (サイバー脅威インテリジェンス) アナリスト向けの翻訳者です。指示に従い自然な日本語の見出し 1 行のみを出力してください。`（`TaskPrefixClient` が system 先頭へ印を付与） |

## 4. 指標と合否の線 (`verification.md` V16 / §5.0)
- **機械指標**: `valid_rate` (`_is_valid_ja_title` 通過率)、`hit_cap` 件数、A と B の完全一致率・差分件数、`elapsed_s` 中央値。
- **主指標（出力が異なる組のみ盲検読み）**: 誤訳・固有名詞の誤り・見出しの形の崩れを数える。
  - **合格**: B で悪くなった件 − 良くなった件が **2 以下**、かつ検証関数で弾かれる率が増えない。
  - **不合格**: 旗 (`TITLE_SYSTEM`) を消す。
  - **決められない**: 200 件まで 1 回だけ増やす。

## 5. 変更履歴
- 2026-12-28: 初版作成 (束 4-12 `W-4-12-148`、実行前事前登録)。

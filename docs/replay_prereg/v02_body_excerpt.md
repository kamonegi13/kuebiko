# V02 — 事象ニュースの本文抜粋 (IN-11) 事前登録

## 1. 仮説
事象ニュース生成時に `body_cap(n_members)` を超えるメンバー記事を単純な先頭切り (`[:cap]`) で渡す代わりに、構造を見た抜粋 (`select_excerpt`) または先頭 60% + 末尾 40% で渡すことで、本文後半にある重要事実の欠落が半分以下になり、かつ主体・話者の取り違えが悪化しない。

## 2. 母集団と標本
- 本文が `body_cap(n_members)` を超えて切り詰められているメンバー記事を 1 本以上含む事象ニュース 60 件。
  - 保存済み評価集 (`data/eval/n21b_adopt_c_1226/eventnews.jsonl`) のうち本文が切れている全件 + 不足分は直近 30 日の `event_item_versions` / `generation_inputs` (`v9-slim`) からメンバー数層ごとに `md5(item_id)` 順で抽出して計 60 件に固定。
- モデル: `kuebiko-sft:n21b_sft` (`Step.EVENT_NEWS`, `temperature=0.2`, `num_predict=8192`, `think=False`, `EventNewsDraftV9Slim`, 本番と同一の `TaskPrefixClient`)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、`scripts/prod_pause.sh --max-minutes 120` 休止窓内。

## 3. 腕
| 腕 | 抜粋方式 | 字数上限 |
|---|---|---|
| A | 先頭切り (`[:cap]`、現行本番とバイト一致) | `body_cap(n_members)` |
| B | `src/tools/excerpt.py::select_excerpt` (先頭 40% + 末尾 + 更新/訂正 + CVE/数字/否定スコア、`"(中略)"`) | 同上 |
| C | 先頭 60% + `"\n(中略)\n"` + 末尾 40% (選び方の工夫が要るかの対照) | 同上 |

## 4. 指標と合否の線 (`verification.md` V02 / §5.0)
- **機械指標（先に計測）**:
  - `parsed_ok` 率、`hit_token_cap` 件数、`elapsed_s` 中央値
  - 本文後半（`cap` 以降にのみ出現する CVE / 数値 / 更新語）の拾い上げ件数（A vs B vs C）
  - `v9_slim_issues` による anchor 照合・主体関門違反件数、`facts` 行数中央値（±10% 以内）
- **盲検読み（10〜20 件固定標本、全文を見て先に重要事実一覧を作成）**:
  - **合格**: 重要事実の欠落が **半分以下**、かつ主体・話者の誤りが **+1 件以下**（+2 件で不合格）。
  - 腕 B と C が同成績ならシンプルな C、B が優れば B (`select_excerpt`) を `EVENTNEWS_BODY_EXCERPT=1` に実装する。
  - **不合格**: 抜粋の変更を入れない（先頭切りのまま）。
  - **決められない**: 件数を 1 回だけ 2 倍にする。

## 5. 変更履歴
- 2026-12-28: 初版作成 (束 4-12 `W-4-12-13`、実行前事前登録)。

# V22 — 事象ニュース事実行の発言者欄 (IN-17) 事前登録

## 1. 仮説
事象ニュースの事実の行 (`facts`) に `speaker` 欄（「記事」または `anchor` に書かれた発言者名）を追加し、出典外の `speaker` を決定論で空にする（`EVENTNEWS_SPEAKER_COLUMN=1`）と、記事の筆者や第三者の発言を当事者の発言として書く誤りが半分以下になる。

## 2. 腕
| 腕 | 内容 |
|---|---|
| A | `EVENTNEWS_SPEAKER_COLUMN=0`（現行本番の `refine_v9_slim.j2` + `EventNewsDraftV9Slim` で作り直す） |
| B | `EVENTNEWS_SPEAKER_COLUMN=1`（`refine_v9_slim.j2` + `EventNewsDraftV9SlimSpeaker` + `speaker_check.validate_speaker_rows`） |

## 3. 母集団と標本
- **標本**: 記事本文に「当事者」と「別の話し手（筆者の助言・第三者のセキュリティ研究者・専門家等）」の双方が現れる事象ニュース入力 **24 件**。
- **選択の絶対条件**: **入力本文だけを見て選ぶ**（出力の誤りを見て選ぶと平均への回帰を効果と誤認するため、既存出力は一切参照しない）。直近の事象ニュースの保存済みメンバー本文から第三者引用パターン（researcher/analyst/expert/warned/advised/recommended 等）に該当するものを `md5(item_id)` 昇順で 24 件固定。
- **モデル**: `Step.EVENT_NEWS` (`kuebiko-sft:n21b_sft`、本番同一 `TaskPrefixClient`・`temperature=0.2`)。
- **実行環境**: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、停止の窓 (`scripts/gpu_window/pstop.py`)。24 × 2 × 52 秒 ≒ 42 分。

## 4. 指標と合否の線 (`verification.md` V22 / §5.0)
- **盲検の読み**: `speaker` 欄を隠した本文 (`text`) のみを Claude Opus bridge × Antigravity Gemini 二重盲検で読む。
- **主指標**: 発言者を取り違えた行の数（および項目ごとの有無の対比較）。
- **守り**:
  - 既定の守り（形の失敗・上限到達・反復が A より 2 件以上増えない、所要時間中央値が A の 1.2 倍以下、後段関門の脱落率悪化が +5pt 未満）。
  - 腕 B で `speaker` が空、または出典記事に無い名前の行が全体の **10% 以下**（`validate_speaker_rows` での空化率を含む）。
- **合格の候補**: 誤った行が A の半分以下かつ守りを通る → **48 件まで追加** して `p<0.05` を確認の上で `EVENTNEWS_SPEAKER_COLUMN=1`。
- **不合格**: 誤りが減らない、または守り違反 → 旗とコードを消し次期教師 (`26`) へ送る。
- **測れない**: 腕 A の発言者誤りが **5 行未満** → 旗とコードを消し次期教師へ送る。

## 5. 変更履歴
- 2026-12-29: 初版作成 (`W-4-12-168`、実行前事前登録)。

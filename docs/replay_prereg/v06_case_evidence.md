# V06 — 総括パターン描画への根拠文追加 (IN-07 b) 事前登録

## 1. 仮説
状況総括のパターン描画 (`prompts/synthesis/render_patterns.j2`) に、各事案の題・確度に加えて台帳の最新支持証拠 1 件 (`trim_to_boundary(..., 200)[0]`) を `根拠の文: …` として渡すことで、「標的」「調査」「攻撃」を「侵入」「侵害」と過度に強める誤りが半分以下になる。

## 2. 母集団と標本
- 母集団: `generation_inputs` (`step='synthesis_render'` かつ `## パターン` を含む `render_patterns` 89 件)。
- 標本: 週ごとの層から `md5(product_id)` 昇順で **40 件** 固定。
- モデル: `Step.SYNTHESIS_NARRATIVE` (`kuebiko-sft:n21b_sft`、`WirePatterns`、本番と同一の `TaskPrefixClient`)。
- 実行環境: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、毎時の空き時間 (`:20〜:29` / `:35〜:59`、停止なし)。

## 3. 腕
| 腕 | 入力 |
|---|---|
| A | 現行本番 (`render_patterns.j2`、題・確度のみ) |
| B | 根拠の文 (`根拠の文: …`、200 字文末切り) ＋ 規則（「『侵入』『侵害』は、根拠の文がそう書くときだけ使う。『攻撃』『調査』『標的』なら、その語のまま書く」） |
| C | 根拠の文のみ（規則なし。文言が要るかの対照） |

## 4. 指標と合否の線 (`verification.md` V06 / §5.0)
- **事前基準率確認**: 腕 A で「根拠の文を超えて動詞を強めた」事案が `4/40` 未満なら **測れない** として (a) の保存だけ残す。
- **主指標**: 事例ごとの動詞の強さが根拠の文を超えた件数（語の対応表で候補抽出＋Claude bridge × Antigravity 二重盲検）。
- **合格**: 過度に強めた誤りが半分以下。B と C が同成績ならシンプルな C、B が優れば B を `SYNTHESIS_CASE_EVIDENCE=1` で実装。
- **不合格**: 旗を消す（(a) の保存は残す）。

## 5. 変更履歴
- 2026-12-28: 初版作成 (束 4-12 `W-4-12-94`、実行前事前登録)。

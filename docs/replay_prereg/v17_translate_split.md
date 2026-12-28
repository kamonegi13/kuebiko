# V17 — 上限で切れた翻訳の分割 (IS-02) 事前登録

## 1. 仮説
記事本文の翻訳で出力トークン上限 (`watch_truncation` / `TranslationCappedError`) に達したチャンクを、`split_for_translation(chunk, max_chars=len(chunk)//2)` で 2 分割して 1 回だけ訳し直し `\n\n` で連結すると、末尾の欠けが 90% 以上なくなり、継ぎ目の重複・訳語不一致が 2 件以下に収まる。

## 2. 腕
| 腕 | 内容 |
|---|---|
| A | 現行の 1 チャンク一括翻訳 (`_generate_translation`、`max_tokens` 上限に到達して切れた出力) |
| B | 切れたチャンクを `split_for_translation(chunk, max_chars=len(chunk)//2)` で 2 分割し、順に翻訳して `\n\n` で連結（再分割は 1 回まで） |

## 3. 母集団と標本
- **標本**: 出力上限に達しやすい長文チャンクを持つ英語記事 **30 件**（直近の非日本語記事から `split_for_translation` 後の最大チャンク文字数・`article_translate` 上限到達履歴または高トークン密度チャンクを `md5(article_id)` 昇順で選定。実際に腕 A で上限到達する記事 30 件を上限、足りなければ全件）。
- **モデル**: `Step.ARTICLE_TRANSLATE`（本番同一 `body_translator._generate_translation`、`think=False`）。
- **実行環境**: 使い捨て読取専用コンテナ (`default_transaction_read_only=on`, `LLM_USAGE_LOCAL=0`, `GENERATION_INPUT_RECORD=0`, `SHADOW_EVENT_SINK=0`)、停止の窓 (`P5`、`scripts/gpu_window/pstop.py`、V04 と同窓)。約 30 分。

## 4. 指標と合否の線 (`verification.md` V17 / §5.0)
- **主指標**: 腕 A で出力上限到達（末尾欠け）となった対象のうち、腕 B で上限未到達かつ末尾段落まで対応訳が揃った割合（**末尾の欠けが 90% 以上減る**）。
- **守り (二重盲検 / 機械 + 読み)**:
  - 継ぎ目の重複と訳語の不一致が **2 件以下**。
  - 再分割後も上限到達した件数・`broken_translation_reason` の失敗件数を記録。
- **合格**: 末尾欠け 90% 以上減 かつ 継ぎ目問題 2 件以下 → `IS-02` 手順 2（半分分割リトライ）を `src/cti/body_translator.py` へ実装。
- **不合格**: 未達または継ぎ目問題 3 件以上 → 分割は入れず「切れたら保存しない (`TranslationCappedError`)」のみ維持。
- **決められない**: 標本上限内で判定し件数を記録。

## 5. 変更履歴
- 2026-12-29: 初版作成 (`W-4-12-45`、実行前事前登録)。

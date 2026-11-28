# 事前登録: 意味の関門 v2 — 記事の範囲 4 択の Opus の標本 (2026-11-28、計算は 12-03 以降)

前の登録 [semantic_gates_v1.md](semantic_gates_v1.md) §1.5 の標本を、**4 択の問い (版 `9d60d03a2d72`) と直した比べる値**で登録し直す。
v1 の結果 ([docs/semantic_gates_v1_result.md](../semantic_gates_v1_result.md)) の 287 件は文面の決定に使ったので採用の根拠にしない。
定義は [docs/event_identity_definition.md](../event_identity_definition.md) §1.3。

## 1. 材料 (本番の shadow の記録、新たな probe の実行なし)

- 11-29 の配備 (`ARTICLE_SCOPE_GATE=shadow`) の後、`semantic_gate_decisions` (gate=article_scope、model=本番の fast ティア、
  probe_format=本番、question_version=`9d60d03a2d72`) に記録された記事。窓 = 配備の時刻から 12-02 24:00 JST
- 比べる値 (記録の `baseline` と同じ関数を当て直す): **R1** = `is_roundup_article` だけ (重要度の上限が実際に使う判定)、
  **R2** = `RegexScope.multi` (まとめ・日報・recap の題、掲載の形は含めない)。掲載の形は旗として層に使わない
- 問いのラベル Q = 記録のラベル (しきい値の項が無い間は argmax)

## 2. 標本

- 層: (R1 陽性 / 陰性) × (Q = 単一 / 一括 / 複数 / なし) の 8 セル。各セル 25 件 (少なければ全件)、seed 1203、`article_id` 昇順 → shuffle → 先頭 n
- 上限 200 件 × 2 回 = Opus 400 回 (5.5 high)。重み = セルの件数 ÷ 抜いた件数
- 見せるもの: 見出し・要約・本文の冒頭 1,500 字 (v1 の見落としの型 = 題と要約が 1 話題のニュースレター、を判定できるように)。問いの判定・辞書の判定は見せない
- 問い: §1.3 の定義の表を渡して 4 択。2 回独立 (選択肢の並びを入れ替える)。割れは unclear で外す

## 3. 線 (消費者ごとに別に判定する)

- **まとめの重要度の上限** (正 = 複数): Q=複数 が R1 に対して v1 §1.4 の線 (a) または (b) を満たす。**満たさなければ上限は切り替えない** (11-28 の結論を維持)
- **群化の除外** (正 = 一括 ∪ 複数 ∪ なし): Q の除外が、群化の担当の仮の実装 (`KindScopeProvider`: kind roundup → multi・stats → none・日報 → multi) に対して
  同じ線 (a) または (b) を満たす。加えて、Q が除外した single の正解 (= 正しい結合を止める記事) が重み付きで 2% 以下 (群化の再設計 §4 段 3 の線)
- 腕は v1 と同じ 4 つ (辞書 / 問いなしの学習器 / 問いだけ / 問い + 特徴、学習器は 5 分割 × 5 回)。問いなしの学習器を上回らなければ問いを主にしない

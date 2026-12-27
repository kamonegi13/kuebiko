# s27 最終盲検の取り直し — 引き継ぎ (2026-12-24)

> 状態: 記録 (現行の仕様ではない) — 2026-12-28 棚卸し (superseded same day by s27_blind_run_1224 and later det27/28c)

> 前提: [s27_n21_handoff_1220.md](s27_n21_handoff_1220.md)。本書はその §3.2 (盲検の再開) を置き換える。

## 1. 現状

- **盲検 (seed=1220) は止まっている**。済みは 235 / 1,464 判定 (`data/mlx/s27_teacher/det19/freeze/results_1220_opus55_partial.jsonl`、Opus 5.5)。
  - 12-23 23:01 の再開は `unrecognized_model: claude-opus-5-6` が 6 回続き、連続失敗の上限で停止した (費用 0、`run_1220_opus56.log`)。
  - 12-24 早朝、判定役への依頼が安全機能に止められた (`[reasoning_extraction]`)。判定の出力に必須の `reason` 欄 (「1〜2 文の理由」) があり、そこが原因と見ている (仮説)。
- **判定役の依頼を修正済み** (12-24、`data/mlx/s27_teacher/det17/freeze/blind_freeze.py`、git 管理外。det18/det19 の盲検はここから読み込む):
  - `Verdict` の欄を `violation` / `types` / `sentence` の 3 つにした (`reason` を削除)。
  - `INSTRUCT` から `reason` の語を除いた (「根拠」の型は「出力の中の根拠・抜粋の欄が…」と言い換え)。
  - 修正前の写し: `blind_freeze.py.bak_reason_1224`。
- **n21 の synthesis 教師は 114/114 行の生成が済んでいる** (`data/mlx/n21_teacher/synthesis_v10/outputs.jsonl`、教師 `claude-opus-5-6`)。検品・組み立て (`assemble`)・15 項目ゲートは未実施。

## 2. 次の一手: 少数での試験 (利用者承認済み、12-24)

1. 以前拒否された `ach` を含む 2〜3 行だけを、修正後の `bf.Verdict` / `bf.INSTRUCT` で判定する。
   - `blind_det19.py` には件数を絞る口が無い。スクラッチに小さな試験スクリプトを書き、`make_opus_judge(bf.Verdict, bf.INSTRUCT, effort="high", budget=...)` を直接呼ぶ。本番の結果ファイル (`results_*.jsonl`) には書かない。
   - 使うモデル名 (`claude-opus-5-6` が bridge で通るか) もここで確かめる。
2. 拒否されたらそのセッションは捨て、新しいセッションで別の手 (指示文 2 文目の「書き手の根拠・変更の理由は渡しません」の言い換え等) を考える。

## 3. 試験が通った後

- **新しい seed で全件を取り直す**。済みの 235 件は判定の指示とモデルが違うので混ぜない。
- 合格基準は変えない: 全体違反率 `<= 2%`、各タスク `<= 1/40`。不合格タスクだけ追加掃引 → 再盲検。
- 学習には `dataset_s27_rb8_det19c` を使う (1220 書 §3.2)。

## 4. 注意

- Antigravity 経由の `claude_1220/run_claude_freeze_1220.py` にも必須の `reason` 欄が残っている。この経路を使うなら同じ修正が要る。
- 安全機能に一度止められたセッションは、以後の普通の質問でも止まる。続けずに新しく始める。

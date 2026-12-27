# s27 / n21 引き継ぎ書 (2026-12-20 → Claude Code)

> 状態: 記録 (現行の仕様ではない) — 2026-12-28 棚卸し (tasks done; both slots switched)

> **作成日**: 2026-12-20 20:35 JST (Antigravity にて準備・監査完了)
> **目的**: 水曜 23:00 JST の Claude Code 枠回復後、Claude Code が迷わず **s27 最終盲検の完走** と **n21 `synthesis` 新プロンプト教師生成 → 両モデル RunPod 学習・評価・切替** を実行できるようにするための引き継ぎ。
> **前提ブランチ / コミット**: `main` (`ee243400` — `feat/n21-v8-gate` マージ済、全フラグ既定 0、関連 unit test 144/144 通過)。
> **注意**: リポジトリ内の既存の未コミット変更・untracked ファイル（`docs/replay_prereg/delivery_audit_fixes_1128.md`, `seed_filter_combo_1204.md`, `scripts/n21_dev/` 等）には触らないこと。

---

## 1. 全体スケジュール（水曜 23:00 以降）

1. **Track A (`n21` 教師完成)**: `synthesis` の本番プロンプト（`render_patterns.j2` 67 件・`overall_assessment.j2` 47 件）を Opus で生成 → ゲート検品 → `dataset_n21_a11_mix` 組み立て → 公式 15 項目ゲート PASS 確認。
2. **Track B (`s27` 最終凍結)**: `blind_det19.py`（`seed=1220`）の残り 1,229 判定を完走 → 全体違反率 `<= 2%`・各タスク `<= 1/40` を確認（不合格タスクが出た場合はそのタスクだけ追加掃引）。
3. **RunPod 学習 → 評価 → 切替**:
   - `n21`: H200 (`max_seq=18500`, 約 7.5–8h) → 評価ゲート通過後、切替と同時に `EVENTNEWS_SUBJECT_SCHEMA=1` および `SYNTHESIS_OVERALL_ASSESSMENT=1` を ON。
   - `s27`: H100/H200 (`max_seq=12500`, 約 4–5h) → 評価ゲート通過後、切替（必要に応じ `VICTIM_RECORD` 等を計画通り有効化）。

---

## 2. Track A: `n21`（N 枠）引き継ぎ詳細

### 2.1 現状（すべて `data/mlx/` に作成・検証済）
- **クリーン化原本**: `data/mlx/dataset_n21_a10/`（2,580 一意 train / 117 valid）
- **ミキシング版**: `data/mlx/dataset_n21_a10_mix/`（5,239 train / 117 valid、sha `81f83284a64b`）
  - タスク比率: `n20r` / `n21_a9` と完全同一（`event_news` 3x=41.1%, `translate` 1x=18.4%, `spotlight` 3x=15.2%, `deep_dive_select` 2x=13.0%, `synthesis` 3x=5.1%, `deep_dive` 3x=4.9%, `actor_sync` 1x=2.3%）。
  - クリーニング内容: 汚損 `translate` 23 行・`event_news` anchor 不一致 6 行・欧州ドット日付偽識別子 11 行を除去。日本語丸写し 901 文のうち **811 文（90.0%）をゼロドリフト（英字固有名詞・ファイル名・数値・`{In}`・CVE・留保・主語 100% 厳守）で言い換え済**。
  - **公式 15 項目ゲート (`gate_n21.py`, Gemma 4 実トークナイザ, `max_seq=18500`)**: **15/15 PASS（違反 0）**（`data/mlx/dataset_n21_a10_mix/quality_gate_n21.json`）。
- **本番コード側の前提**: `feat/n21-v8-gate`（`feat/eventnews-v8-subject` 含む 8 コミット）は `main` (`ee243400`) にマージ済。`EVENTNEWS_SUBJECT_SCHEMA=0` で本番挙動は不変。

### 2.2 唯一残っている穴（水曜 23:00 に実施）
本番 30 日実データ突合により、`synthesis_narrative` の教師データ（89 行）がすべて旧プロンプト `render_v9.j2` のみで、**本番稼働中の `render_patterns.j2`（`SYNTHESIS_PATTERNS=1`）と shadow 稼働中の `overall_assessment.j2`（`SYNTHESIS_OVERALL_ASSESSMENT=shadow`）が 0 行**であることが判明した。
- 実測: `overall_assessment.j2` は `n20rd`（未学習）で **29 / 41 回（70.7%）がゲート落ち**（`change:hedge` 13, `overall/japan:listing` 12, `comparison_in_overall` 6）して機械フォールバックしている。
- すでに本番 DB `generation_inputs` から **114 件の正確な実プロンプト**（`synthesis_pattern_render`: 67 件、`synthesis_overall_assessment`: 47 件）を抽出済で、`dry-run` も通過済:
  - 入力: `data/mlx/n21_teacher/synthesis_v10/inputs.jsonl`
  - 生成・組込スクリプト: `data/mlx/n21_teacher/synthesis_v10/gen_synthesis_v10_teacher.py`

### 2.3 実行コマンド（Claude Code 枠回復後）
```bash
# 1. Opus 5.5 high で 114 件の教師生成 (途中再開可能)
CLAUDECODE_USAGE_TAG=n21_synth_v10 uv run python data/mlx/n21_teacher/synthesis_v10/gen_synthesis_v10_teacher.py generate

# 2. 生成結果の検品 (必須):
#    - synthesis_overall_assessment は src/synthesis/grounded/overall_render.py の gate_overall で
#      replaced が 0 件の行だけ採用する (違反行があれば修正または除外)
#    - synthesis_pattern_render は WirePatterns 構文・共通手口 (M/N 件)・空欄なしを確認

# 3. dataset_n21_a11 / dataset_n21_a11_mix 組み立て (旧 render_v9.j2 を差し替え、3x/2x/1x 維持)
uv run python data/mlx/n21_teacher/synthesis_v10/gen_synthesis_v10_teacher.py assemble

# 4. 公式 15 項目ゲート (Gemma 4 実トークナイザ) で全項目 PASS を確認
PYTHONPATH=data/mlx/venv/lib/python3.12/site-packages uv run python data/mlx/n21_teacher/gate_n21.py \
  data/mlx/dataset_n21_a11_mix --out data/mlx/dataset_n21_a11_mix/quality_gate_n21.json
```

### 2.4 `n21` RunPod 学習・評価・切替
- **RunPod レシピ** (`n20r` と同一構成、GPU は `max_seq=18500` のため VRAM >100GB の **H200** 必須):
  ```bash
  PY=data/cloud-venv/bin/python; CTL=scripts/cloud_train/runpod_ctl.py
  $PY $CTL upload n21a11 --data data/mlx/dataset_n21_a11_mix
  $PY $CTL launch n21a11 --gpu "NVIDIA H200" --max-hours 9 \
    --train-args "--rank 64 --scale 10 --lr 6e-5 --lr-end 6e-6 --warmup 70 --accum 4 --epochs 1 --max-seq 18500"
  ```
- **切替前評価基準** (`docs/design/n21_quality_targets_1220.md` §3):
  - `event_news`: verbatim 却下率 < 10% (`n20rd` 41.1%)、`repaired_ids > 0` < 15% (同 41.9%)、`dropped_lines > 0` < 10% (同 23.3%)
  - `overall_assessment`: ゲート差し替え率大幅低下（`n20rd` 70.7% → 目標 < 10%）
  - `article_translate` / `event_news` / `digest_deep_dive`: `hit_token_cap` 暴走 0 件
- **切替時**: `POST /api/v1/model-tiers` で `narrative` を `kuebiko-sft:n21*` へ切替、同時に `.env` で `EVENTNEWS_SUBJECT_SCHEMA=1`・`SYNTHESIS_OVERALL_ASSESSMENT=1` を有効化。

---

## 3. Track B: `s27`（S 枠）引き継ぎ詳細

### 3.1 現状（本番 30 日全 21 step 突合済・重大な漏れなし）
- **データ本体**:
  - 12/18 に不合格 8 タスクの Opus 掃引 (`data/mlx/s27_teacher/det19/s34/decisions_*.jsonl`) が完了し、`data/mlx/dataset_s27_rb8_det19`（6,572 行）を再構築済。
  - 公式 14 項目ゲート＋M7 は **全項目 違反 0 (`PASS`)** (`data/mlx/s27_teacher/det19/gate_run_det19.log`)。
  - さらにクリーン版 **`data/mlx/dataset_s27_rb8_det19c`** を作成済（`detect_claim` 186 行の実験タグ `(YYYYMMDDTHHMMZ GPU-B)` を除去、`ach` 35 行の `excerpt` `...` 省略を原文逐語部分文字列へ 100% 復元。行番号・他タスクは `det19` と完全同一）。
- **本番実データとの突合結果**:
  - 本番 30 日稼働中の全 21 step のうち 18 step を網羅、`pir` (`SIR` 語彙 420/420)・`pair_probe` (v3)・`org_identity` (v2)・`axes` (`recent_action` 0 件) もすべて現行フラグと整合。
  - 意図的 0 行の 3 step（`thin_body_judge` AUC 1.000、`assign_evidence_judge` AUC 0.956–0.970、`claim_direction_judge` shadow のみ）は学習追加不要。

### 3.2 最終盲検（`seed=1220`）の再開コマンド
- 12/18 に開始した `seed=1220` が **235 / 1,464 判定**（`ach` 1/40 合格、`ach_aux` 0/12、`article_scope` 0/40、`axes` 51/80 = 0 違反）まで完了し、**残り 1,229 判定** が待機中（`results_1220.jsonl` から自動再開する設計）。
- 合格基準（厳守・緩和しない）: **全体違反率 `<= 2%`、各タスク `<= 1/40`**。

```bash
# 1. 最終盲検 seed=1220 の残りを完走 (Claude Code 枠使用)
FREEZE_SEED=1220 FREEZE_TAG=s27_det19_freeze FREEZE_CAP_USD=260 \
  uv run python data/mlx/s27_teacher/det19/freeze/blind_det19.py run

# 2. 集計レポート生成
FREEZE_SEED=1220 uv run python data/mlx/s27_teacher/det19/freeze/blind_det19.py report
```

- **不合格タスクが出た場合**: 合格済のタスクは触らず、不合格タスクだけ `s34` 方式で Opus 掃引 → 再構築 → そのタスクのみ再盲検。
- **学習時の注意**: 最終学習には **`dataset_s27_rb8_det19c`**（実験タグ除去・`ach` 逐語復元済）を使うこと（追加掃引が入った場合は同 2 修正を再適用する）。

### 3.3 `s27` RunPod 学習・評価
- **RunPod レシピ** (`s26` と同一): `google/gemma-4-26B-A4B-it`、H100 (または H200)、`--lr 2e-5 --lr-end 2e-6`、rank 32、scale 10、accum 4、1 epoch、`max_seq=12500`、`--max-hours 6`。
- **切替前評価で要確認**: 本番 `s26r` で発生している `article_summary` (`cap=101/10,747`), `pir_daily_focus` (`cap=8/404`), `ledger_ach_aux` (`cap=9/1,065`) のトークン上限到達が改善していること、および logprob プローブの較正 (`probe_thresholds.json`)。

---

## 4. 参照ファイル一覧

| 役割 | パス |
|---|---|
| `n21` 新 `synthesis` 入力 (114 件) | `data/mlx/n21_teacher/synthesis_v10/inputs.jsonl` |
| `n21` 新 `synthesis` 教師生成・組込 | `data/mlx/n21_teacher/synthesis_v10/gen_synthesis_v10_teacher.py` |
| `n21` 公式 15 項目ゲート | `data/mlx/n21_teacher/gate_n21.py` |
| `n21` 品質ターゲット・評価基準 | `docs/design/n21_quality_targets_1220.md` |
| `n21` クリーン教師 (原本 / mix) | `data/mlx/dataset_n21_a10/` / `data/mlx/dataset_n21_a10_mix/` |
| `s27` 計画書 | `docs/design/s27_upstream_first_plan_1217.md` |
| `s27` 最終盲検スクリプト (`seed=1220`) | `data/mlx/s27_teacher/det19/freeze/blind_det19.py` |
| `s27` クリーン教師 (`det19c`) | `data/mlx/dataset_s27_rb8_det19c/` |

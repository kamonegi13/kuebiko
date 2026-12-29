# Pre-registration: `KB-V01r2` — `KnowledgeResolver` 単体精度・陰性ガード再検証（未見ホールドアウト）

- **登録日**: 2026-12-30
- **前ラウンド記録**: `KB-V01` Round-1（`2026-10-30〜11-28`, `kb-20261229-441a0e43b990`, `data/eval/kb_v01/report_r1.json`）は `S2-NTA 60/60 (100%)`・`S4-CITY 60/60 (100%)`・`S3-NEG 0/100` 合格の一方、Tier A/B 国適合率が `113/120 (94.17%, Wilson 下限 88.45%)` で 1 件未達。特定した 4 件の系統的不具合を `de2cd168` で修正。
- **凍結スナップショット**:
  - `snapshot_id`: `kb-20261229-f836aca1838a`
  - `combined_sha256`: `f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27`
  - `archive_path`: `data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`
  - Cold NTA SQLite: `data/kb/nta_houjin.sqlite` (`version_tag=20261228`, `norm_version=org_match_key:v1`)
  - ソース横断未レビュー衝突: `0 件`

---

## 1. 完全未見ホールドアウト期間と決定論的抽出

- **ホールドアウト期間**: **`2026-10-01T00:00:00+09:00` 〜 `2026-10-29T23:59:59+09:00`**
  （Round-1 `10-30〜11-28` および設計期間 `11-29〜12-29` のいずれとも 1 日も重複しない完全未見期間、かつ Round-1 で既に登場した `org` / `city` 文字列も除外して完全独立を担保する）。
- **決定論的抽出鍵**: `sha256(f"kb_v01_r2_20261230|{stratum}|{key}")` 昇順で先頭 `N` 件。
- **標本構成**: `S1-JA=60`, `S1-EN=60`, `S2-NTA=60`, `S3-NEG=100`, `S4-CITY=60`（GPU 0）。

## 2. 事前固定の合否線（`KB-V01` と完全同一・変更禁止）

- **Tier A/B 国適合率（S1-JA + S1-EN, n=120）**: `>= 95.0%`（114/120 以上）、Wilson 95% 下限 `>= 89.0%`
- **Tier A/B 業種適合率（S1 内非 NULL 全件）**: `>= 90.0%`、Wilson 95% 下限 `>= 82.0%`
- **Tier C NTA 単独 JP 適合率（S2-NTA, n=60）**: `>= 95.0%`（57/60 以上）、Wilson 95% 下限 `>= 86.0%`
- **都市→国逆引き適合率（S4-CITY, n=60）**: `>= 98.0%`（59/60 以上）
- **陰性ガード誤解決（S3-NEG, n=100）**: **0 / 100 件**

## 3. 監査手順

- Claude Opus（host bridge）× Antigravity Gemini 独立二重盲検（`κ >= 0.60`）＋不一致全件・一致 10% 独立再裁定。
- 成果物: `data/eval/kb_v01_r2/report.json`。

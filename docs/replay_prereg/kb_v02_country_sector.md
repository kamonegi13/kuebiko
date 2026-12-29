# Pre-registration: `KB-V02` — 被害国・業種補完（`KB_VICTIM_COUNTRY_FILL` / `KB_VICTIM_SECTOR_FILL`）

- **登録日**: 2026-12-30
- **対象タスク**: `KB-2-05a`（消費者 #1 `src/cti/victim_country_fill.py`・消費者 #2 `src/kb/stage1_consumers.py::fill_victim_sector_with_kb`・`scripts/kb/revert_consumer.py`）
- **凍結スナップショット（ピン留め）**:
  - `snapshot_id`: `kb-20261229-f836aca1838a`
  - `combined_sha256`: `f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27`
  - `archive_path`: `data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`
  - Cold NTA SQLite: `data/kb/nta_houjin.sqlite` (`version_tag=20261228`, `norm_version=org_match_key:v1`)

---

## 1. ホールドアウト期間と決定論的抽出（H-F）

- **主ホールドアウト期間**: **`2026-10-30T00:00:00+09:00` 〜 `2026-11-28T23:59:59+09:00`**
  （設計ベースライン `2026-11-29〜2026-12-29` と 1 日も重複しない）。
- **発火数不足時の事前固定バックストップ**: 主期間内の発火記事数が目標標本数（国 100 件・業種 80 件）に満たない場合、結果確認前の決定論的規則として **`2026-10-01T00:00:00+09:00` 〜 `2026-10-29T23:59:59+09:00`** から不足分を補う。さらに未達の場合は標本不足として合否保留（`inconclusive`）とする。
- **対象母集団**:
  - 被害国補完（消費者 #1）: `victim_country_iso` が NULL または空の配信済み（`status='published'`）記事に、`KB_VICTIM_COUNTRY_FILL=1`・`KB_NTA_FALLBACK=1` で `infer_victim_country()` を適用し、**KB 規則（`rule` が `kb_` で始まる）で新規に発火した記事**から `sha256(f"kb_v02_20261230|country|{article_id}")` 昇順で **100 件**。
  - **複数組織ポリシー事前比較（H2）**: `resolved_unanimous`（既定）と `strict_all` の両ポリシーについて発火件数・適合率を併記し、差分がある記事を独立監査する。
  - 被害業種補完（消費者 #2）: `victim_sector_canonical` が NULL・空・`'uncategorized'` の配信済み記事に `KB_VICTIM_SECTOR_FILL=1` で `fill_victim_sector_with_kb()` を適用し、**新規に発火した記事**から `sha256(f"kb_v02_20261230|sector|{article_id}")` 昇順で **80 件**。
  - 非インシデント陰性検査: `article_type != 'breaking'` または `category NOT IN ('breach','incident','malware','apt')` の全ホールドアウト記事で補完発火 **0 件** を機械検査。

---

## 2. 事前固定の合否線（変更禁止）

1. **被害国補完の適合率（n=100）**: **`>= 95.0%`**（95/100 以上）、95% Wilson 下限 **`>= 88.0%`**
2. **被害業種補完の適合率（n=80）**: **`>= 90.0%`**（72/80 以上）、95% Wilson 下限 **`>= 81.0%`**
3. **守り（必須）**:
   - 非インシデント記事への誤付与: **0 件**
   - 海外事案の JP 誤認による `alert` / `japan_watch` 誤発火（補完結果が `JP` なのに実際は海外事案である件数）: **0 件**
   - `scripts/kb/revert_consumer.py` 楽観ロック巻き戻し検査（一致行のみ復元・手動修正済み行はスキップ）: **全通過**
4. **併記参考値（合否線にしない、H2）**: 欠損率削減幅（国・業種）、`strict_all` vs `resolved_unanimous` 差分。

---

## 3. 自動二重盲検・独立監査手順

- Claude Opus（host bridge `scripts/ask_claude.py`）× Antigravity Gemini（`research` subagent）の独立二重盲検（`κ >= 0.60`）を実施。
- 記事の見出し・要約・被害組織名・被害都市名・補完結果（国 ISO / 業種 canonical）を提示し、原文の被害者の実際の所在国・業種と一致するかを `CORRECT` / `INCORRECT` で判定（根拠の無い推測は不可、本文と矛盾・多国籍海外支社誤認・非被害者混入は厳格に `INCORRECT`）。
- 判定が割れた全件＋一致品の 10% 無作為抽出を Claude Opus で独立再裁定。
- 成果物: `data/eval/kb_v02/report.json`。

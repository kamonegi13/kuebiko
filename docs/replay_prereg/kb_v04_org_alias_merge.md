# Pre-registration: `KB-V04` — 組織別名・親子統合（`KB_ORG_ALIAS_MERGE` — AN-01 / AN-20）

- **登録日**: 2026-12-30
- **対象タスク**: `KB-2-05c`（消費者 #4 `same_event.py` / `eventnews_org_identity.py` / `identity_dedup.py` / `stage1_consumers.py::build_kb_same_entity_alias_mapping` & `kb_related_org_relaxes_veto`）
- **凍結スナップショット（ピン留め）**:
  - `snapshot_id`: `kb-20261229-f836aca1838a`
  - `combined_sha256`: `f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27`
  - `archive_path`: `data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`

---

## 1. 3 層標本とホールドアウト抽出（H3 / H-F）

- **ホールドアウト期間**: **`2026-10-30T00:00:00+09:00` 〜 `2026-11-28T23:59:59+09:00`**（不足時は決定論的に `2026-10-01〜10-29` バックストップ）。
- **決定論的抽出鍵**: `sha256(f"kb_v04_20261230|{tier}|{pair_key}")` 昇順。
- **3 層標本（GPU 0）**:
  1. **層 1（過剰拒否解除、目標 `n=100` 組）**: ホールドアウトの `event_merge_decisions`（`victims_conflict` で拒否された組・または同一事象候補の異表記ペア）から `same_entity` または `related_org` が発火して拒否解除するペア 100 組。
  2. **層 2（`AliasMap` 新規統合候補、目標 `n=60` 組）**: ホールドアウト記事群の `victim_org` から `build_kb_same_entity_alias_mapping()` により新たに同一キーへ統合される異表記ペア 60 組（偽統合監視用）。
  3. **層 3（既存 `org_identity_pairs` 全件自動突合）**: DB `org_identity_pairs` 全件に対し `kb.same_entity()` と `kb.related_org()` を突合し、LLM 判定 `same=0` なのに `same_entity=True` となる偽統合件数を全件検査。

---

## 2. 事前固定の合否線（変更禁止）

1. **層 1（過剰拒否解除適合率）**: **`>= 92.0%`**（95% Wilson 下限 **`>= 85.0%`**）
2. **層 2（新規統合候補適合率）**: **`>= 95.0%`**（偽統合 **`<= 3 / 60`**、95% Wilson 下限 **`>= 86.0%`**）
3. **層 3（`org_identity_pairs` 全件突合）**: `same_entity=True` × `same=0` の真の偽統合が **0 件**（または 0.1% 未満かつ全件精査で正当）。
4. **守り（必須）**:
   - `related_org` が `AliasMap` に 1 件も入らないこと（機械検査 0 件）。
   - `org_identity` GPU 呼出削減率（`same_entity` 短絡率）を併記報告。

---

## 3. 監査手順

- 層 1・層 2 を Claude Opus × Antigravity Gemini 独立二重盲検（`κ >= 0.60`）＋不一致全件・一致 10% 独立再裁定。
- 成果物: `data/eval/kb_v04/report.json`。

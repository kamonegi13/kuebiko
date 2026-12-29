# Pre-registration: `KB-V06c` — 全合格旗同時 ON 統合再生（相互作用・下流 ML ドリフト確認）

- **登録日**: 2026-12-30
- **対象タスク**: `KB-2-05f`（全合格旗同時 ON 統合再生・相互作用・ML ドリフト検査）
- **凍結スナップショット（ピン留め）**:
  - `snapshot_id`: `kb-20261229-f836aca1838a`
  - `combined_sha256`: `f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27`
  - `archive_path`: `data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`

---

## 1. 統合ドリフト検査期間と対象旗（H-F / C6）

- **検査期間**: 直近 30 日 **`2026-11-29T00:00:00+09:00` 〜 `2026-12-29T23:59:59+09:00`**（全配信済み `articles`・`event_items`・`situation_revisions`）。
- **同時 ON にする合格旗**:
  - 即時昇格組: `KB_NTA_FALLBACK=1`・`KB_GEO_ORG_HQ=1`・`KB_STIX_CANONICAL_ORG=1`
  - 12/31 保留組（相互作用と ML ドリフトを先行検証）: `KB_ORG_ALIAS_MERGE=1`・`KB_JAPAN_EVIDENCE=1`
  - 観察継続組: `KB_VICTIM_DOMAIN_FILTER=shadow`
  - ※ `KB-V02`/`V05`/`V06` で不合格・0 発火となった 5 旗（`KB_VICTIM_COUNTRY_FILL`・`KB_VICTIM_SECTOR_FILL`・`KB_VENDOR_NOISE_FILTER`・`KB_GROUNDING_ALIASES`・`KB_INGEST_JP_HINT`）は `0` 固定（`KB-3-01` でコードと旗を削除）。

---

## 2. 事前固定の合否線（変更禁止）

1. **下流 ML 選抜件数ドリフト**: `pair_model` / `detect_model` 入力・スコア分布および選抜件数変化が **`<= ±10.0%`**。
2. **`alert` / `japan_watch` 誤発火**: **0 件**（即時昇格 3 旗および `KB_JAPAN_EVIDENCE` により海外記事へ誤って JP 通知が発火しないこと）。
3. **S/N プロンプト入力への無検証波及**: **0 件**（即時昇格 3 旗は S/N プロンプト入力列を 1 バイトも変えないこと、`KB_ORG_ALIAS_MERGE` による `event_items` 結合影響有無を明記）。
4. **地図・STIX 統合整合**: 30 日全記事上で地図応答遅延 `<= +10%`・STIX 異常 0・`local:` 漏えい 0。

---

## 3. 成果物

- `data/eval/kb_v06c/report.json`（GPU 0・オフライン再生）。

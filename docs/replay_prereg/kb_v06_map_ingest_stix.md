# Pre-registration: `KB-V06` & `KB-V06b` — 地図 `ORG_HQ`（#9）・`ingest_relevance`（#8）・STIX ID 安定性（#10）

- **登録日**: 2026-12-30
- **対象タスク**: `KB-2-05e`（消費者 #8 `ingest_relevance.py`・#9 `geocoder.py`/`geo_cyber_map.py`・#10 `stix/objects.py`/`stix/article.py`）
- **凍結スナップショット（ピン留め）**:
  - `snapshot_id`: `kb-20261229-f836aca1838a`
  - `combined_sha256`: `f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27`
  - `archive_path`: `data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`

---

## 1. ホールドアウト期間と決定論的抽出（H-F）

- **ホールドアウト期間**: **`2026-10-30T00:00:00+09:00` 〜 `2026-11-28T23:59:59+09:00`**（不足時は決定論的に `2026-10-01〜10-29` バックストップ）。
- **決定論的抽出鍵**: `sha256(f"kb_v06_20261230|{part}|{id}")` 昇順。
- **標本構成（GPU 0）**:
  1. **Part 1 — 地図 `ORG_HQ`（#9、`n=60`）**: ホールドアウトの city/admin1 未解決サイバー記事のうち `Geocoder.org_from_kb()` が新規に `ORG_HQ` ピンを発火した **60 件** ＋ 地図 API 応答時間計測（OFF vs ON）。
  2. **Part 2 — `ingest_relevance` 取り込み救済（#8、`n=60`）**: ホールドアウトの `triage_rejections`（または非国内フィード記事）に対し、`KB_INGEST_JP_HINT=1` が新規に `jp:kb_org` を発火した **60 件**。
  3. **Part 3 — STIX ID 安定性（#10: `KB-V06b`、`n=100`）**: ホールドアウトの `victim_org` を持つ記事 **100 件**（うち日英併記・複数表記記事を優先包含）で `KB_STIX_CANONICAL_ORG=0` vs `1` の STIX 2.1 bundle 差分を比較。

---

## 2. 事前固定の合否線（変更禁止）

1. **地図 `ORG_HQ`（#9）**:
   - 誤国プロット（記事の被害国と異なる国の座標へのプロット）: **0 / 60 件**
   - 地図 API 応答時間悪化: **`<= +10%`**
2. **`ingest_relevance`（#8）**:
   - 取り込み救済適合率（真に日本組織・日本重要インフラに関わる記事である割合）: **`>= 85.0%`**（51/60 以上）
3. **STIX ID 安定性（#10: `KB-V06b`）**:
   - STIX 2.1 構造妥当性（`stix2validator` または全 SDO/SRO スキーマ検査）: **100% 通過**
   - `local:` 漏えい: **0 件**
   - 意図した正規エンティティ統合以外の UUID 変化: **0 件**
   - `mirror_allow.json` 未知キー: **0 件**

---

## 3. 監査手順

- Part 1（60 件）および Part 2（60 件）を Claude Opus × Antigravity Gemini 独立二重盲検（`κ >= 0.60`）＋不一致全件・一致 10% 独立再裁定。Part 3 は機械全件検査＋UUID 変化全件の妥当性確認。
- 成果物: `data/eval/kb_v06/report.json`。

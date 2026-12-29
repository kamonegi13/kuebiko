# Pre-registration: `KB-V05` — ノイズ除去・根拠照合（`KB_VICTIM_DOMAIN_FILTER` / `KB_VENDOR_NOISE_FILTER` / `KB_GROUNDING_ALIASES`）

- **登録日**: 2026-12-30
- **対象タスク**: `KB-2-05d`（消費者 #5 `ioc_victim_filter.py`・#6 `victim_org_filter.py`・#7 `claim_grounding.py` / `entity_grounding.py`）
- **凍結スナップショット（ピン留め）**:
  - `snapshot_id`: `kb-20261229-f836aca1838a`
  - `combined_sha256`: `f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27`
  - `archive_path`: `data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`

---

## 1. ホールドアウト期間と決定論的抽出（H-F）

- **ホールドアウト期間**: **`2026-10-30T00:00:00+09:00` 〜 `2026-11-28T23:59:59+09:00`**（不足時は決定論的に `2026-10-01〜10-29` バックストップ）。
- **決定論的抽出鍵**: `sha256(f"kb_v05_20261230|{consumer}|{item_key}")` 昇順。
- **標本構成（GPU 0、各消費者発火候補 60 件ずつ）**:
  1. **消費者 #5 (`KB_VICTIM_DOMAIN_FILTER`)**: ホールドアウト記事の `domain`/`url` IOC で、既存規則では落ちないが `is_victim_own_host(..., kb=resolver)` が新規に除外発火した候補 **60 件**（`has_hosting_cue` 保護下）。
  2. **消費者 #6 (`KB_VENDOR_NOISE_FILTER`)**: ホールドアウト記事（`category NOT IN ('breach', 'incident')` の脆弱性・勧告等）の `victim_org` で、既存規則では落ちないが `is_vendor_or_platform_noise(..., article_vendors=..., article_products=..., kb=resolver)` が新規に除外発火した候補 **60 件** ＋ `breach`/`incident` 記事での保護検査（0 件除外）。
  3. **消費者 #7 (`KB_GROUNDING_ALIASES`)**: ホールドアウト記事・事象ニュースの組織名対（記事本文の組織表記と生成文の別表記）で、既存文字列一致では不一致だが `names_match(..., kb=resolver)` が新規に一致救済した候補 **60 件**。

---

## 2. 事前固定の合否線（変更禁止）

1. **各フィルタ・根拠照合の適合率**: それぞれ **`>= 95.0%`**（57/60 以上、95% Wilson 下限 **`>= 86.0%`**）
2. **守り（必須）**:
   - 悪性 C2 / フィッシングドメインの誤削除: **0 件**
   - 被害を受けたベンダー自身の `breach`/`incident` 誤削除: **0 件**
   - `entity_grounding` / `claim_grounding` 偽救済（別組織を同一扱い）: **0 件**

---

## 3. 監査手順

- 3 経路それぞれの発火標本を Claude Opus × Antigravity Gemini 独立二重盲検（`κ >= 0.60`）＋不一致全件・一致 10% 独立再裁定。
- 成果物: `data/eval/kb_v05/report.json`。

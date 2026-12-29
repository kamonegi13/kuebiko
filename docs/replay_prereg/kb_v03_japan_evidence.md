# Pre-registration: `KB-V03` — 日本根拠統一 & V11 再検証（`KB_JAPAN_EVIDENCE`）

- **登録日**: 2026-12-30
- **対象タスク**: `KB-2-05b`（消費者 #3 `src/cti/japan_evidence.py` → `v8_gate.py` / `revision_grounding.py` / `claim_guard.py` / V11 再検証）
- **凍結スナップショット（ピン留め）**:
  - `snapshot_id`: `kb-20261229-f836aca1838a`
  - `combined_sha256`: `f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27`
  - `archive_path`: `data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz`
  - Cold NTA SQLite: `data/kb/nta_houjin.sqlite` (`version_tag=20261228`, `norm_version=org_match_key:v1`)

---

## 1. ホールドアウト期間と決定論的抽出（H-F / H3）

- **ホールドアウト期間**: **`2026-10-30T00:00:00+09:00` 〜 `2026-11-28T23:59:59+09:00`**（不足時は決定論的に `2026-10-01〜10-29` をバックストップ）。
- **決定論的抽出鍵**: `sha256(f"kb_v03_20261230|{stratum}|{id}")` 昇順。
- **標本構成（GPU 0）**:
  1. **ホールドアウト台帳・含意標本 `n=80`**:
     - 日本の語（`JAPAN_MENTION_RE`）なしの証拠に紐づく **国内組織名あり 20 件**（`victim_org` に日本組織を含むが本文に「日本」等の語が無い記事/事象）
     - 日本の語なしの **海外のみ 40 件**（海外事象であり国内組織・日本都市を含まない）
     - 日本の語あり **20 件**（`JAPAN_MENTION_RE` 明示あり）
  2. **`v8_gate` 事象標本 `n=60`**: ホールドアウト `event_items` のうち `unknowns` に日本言及を持つ事象 60 件（`KB_JAPAN_EVIDENCE=0` vs `1` の前後比較）。
  3. **`revision_grounding` 中台漢字偽陽性検査**: ホールドアウトの中国・台湾・香港組織（漢字名だが非 JP）に対する `has_japan_link_evidence(KB_JAPAN_EVIDENCE=0 vs 1)` 比較（レガシー `_LEGACY_CJK_RE` 偽陽性の解消を計測）。
  4. **旧 V11 60 件（参考値・別枠報告）**: DB `situation_revisions` から旧 V11 規約で抽出した 60 件を別枠で参考報告（合否判定は上記ホールドアウトで行う）。

---

## 2. 事前固定の合否線（変更禁止）

1. **海外のみ 40 件の偽日本含意残存**: **0 / 40 件**
2. **国内組織名 20 件の正当含意誤削除**: **`<= 1 / 20` 件（95% 以上保持）**
3. **`revision_grounding` 中台漢字偽陽性**: **0 件**
4. **守り（必須）**:
   - 日本の語明示 20 件の変更: **0 文字**
   - `v8_gate` 60 件で海外事象の日本 unknowns を誤保持: **0 件**
   - 下流描画破損: **0 件**

---

## 3. 監査手順

- 機械判定に加え、国内組織 20 件・海外 40 件・`v8_gate` 差分全件を Claude Opus × Antigravity Gemini 二重盲検で検証。
- 成果物: `data/eval/kb_v03/report.json`。

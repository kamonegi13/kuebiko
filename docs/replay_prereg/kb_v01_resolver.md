# Pre-registration: `KB-V01` — `KnowledgeResolver` 単体精度・陰性ガード評価

- **登録日**: 2026-12-30
- **対象旗**: `KB_NTA_FALLBACK` (`0|shadow|1`, Tier C 分離判定) および統一解決層 `src/kb/resolver.py`
- **凍結スナップショット**:
  - `snapshot_id`: `kb-20261229-441a0e43b990`
  - `combined_sha256`: `441a0e43b9900fcc998b9a5cbfa9c305a7a059fb36517350892a841ce1544d81`
  - `archive_path`: `data/kb/snapshots/kb-20261229-441a0e43b990.sqlite.gz`
  - Cold NTA SQLite: `data/kb/nta_houjin.sqlite` (`version_tag=20261228`, `norm_version=org_match_key:v1`)
  - ソース横断未レビュー衝突: `0 件` (`reconcile_clusters.py --apply --strict` 確認済)
- **設計文書**: `docs/design/local_kb_world_knowledge/05_detail_stage2_sft_and_eval.md` §3 (`KB-V01`)

---

## 1. ホールドアウト期間と決定論的標本抽出（H-F）

- **主ホールドアウト期間**: `2026-10-30T00:00:00+09:00` 〜 `2026-11-28T23:59:59+09:00`（設計ベースライン `2026-11-29〜2026-12-29` と 1 日も重複しない）
- **不足時フォールバック期間**: 発火数が下限未達の層のみ `2026-10-01T00:00:00+09:00` 〜 `2026-10-29T23:59:59+09:00` へ遡る。
- **決定論的抽出鍵**: `sha256(f"kb_v01_20261230|{stratum}|{key}")` 昇順で先頭 `N` 件を採用。
- **GPU 使用**: 0（完全オフライン、`SnapshotKBStore` + `NTAStore` + 本番 `geo_cities`/`geo_admin1` 読取のみ）。

| 層 | 内容 | 標本数 `N` | 抽出条件 |
|---|---|---:|---|
| **S1-JA** | Tier A/B 発火（日本語表記） | 60 | `victim_org` に CJK/仮名を含み `kind='entity'` かつ `confidence='high'`（`country_iso` 非 NULL） |
| **S1-EN** | Tier A/B 発火（英語・ASCII 表記） | 60 | `victim_org` が非 CJK かつ `kind='entity'` かつ `confidence='high'`（`country_iso` 非 NULL） |
| **S2-NTA** | Tier C Cold NTA 単独発火（別枠） | 60 | Tier A/B で `miss`、`KB_NTA_FALLBACK=1` で `kind='country_only', country_only_iso='JP'` 発火 |
| **S3-NEG** | 陰性ガード標本（M-g） | 100 | `homonym_risk` 25 件＋一般語/短語 25 件＋外資カタカナ・日本法人格付き外資現地法人 25 件＋疎な短名/曖昧語 25 件 |
| **S4-CITY** | 実 `victim_city` → 国逆引き（H8） | 60 | ホールドアウト記事の `victim_city` から `resolve_place()` が `confidence='high'` で発火した 60 件 |

---

## 2. 事前固定の合否線（実行後の変更禁止）

| 指標 | 合格線 | Wilson 95% 下限 |
|---|---|---|
| **Tier A/B 国適合率（S1-JA + S1-EN, n=120）** | `>= 95.0%`（114/120 以上） | `>= 89.0%` |
| **Tier A/B 業種適合率（S1 内 `sector_canonical` 非 NULL 全件）** | `>= 90.0%` | `>= 82.0%` |
| **Tier C NTA 単独 JP 適合率（S2-NTA, n=60）** | `>= 95.0%`（57/60 以上） | `>= 86.0%` |
| **都市→国逆引き適合率（S4-CITY, n=60）** | `>= 98.0%`（59/60 以上） | — |
| **陰性ガード誤解決（S3-NEG, n=100）** | **0 / 100 件**（`entity high` 誤昇格 0・現地法人親国誤上書き 0） | 上限 `<= 3.7%` |

- 解決率（coverage）は合否線にせず実測値として報告する。

---

## 3. 監査手順

- **自動二重盲検**: Claude Opus（host bridge 経由）× Antigravity Gemini が独立に各標本の記事タイトル・文脈・解決結果（国/業種/JP 実在）を判定し Cohen's `κ` を算出。
- **独立再裁定**: 判定が割れた全件および一致品の 10% 無作為抽出を高 effort で再検証し、不一致率 > 10% または合格線未達時は停止して報告する。
- **成果物**: `data/eval/kb_v01/report.json`（リポジトリ外）。

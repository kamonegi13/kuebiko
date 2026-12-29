# Stage 0 入口棚卸し表 — KB・Stage 0 変更列を読む全プロンプト / ML 特徴量 / 下流経路（`KB-0-00`）

> 基準コミット: `main` `54ffe2d6`（設計書追加のみ、コード差分 0 の時点で固定）。
> 目的: Claude Opus レビュー C6・H-A・H-B・H-G に基づき、Stage 0 区分 B および Stage 1（`KB_*`）が書き換える列・関数・エンティティを下流の **LLM プロンプト** および **学習済み ML 特徴量** のどこが読むかを全量特定し、無検証の入力シフトを構造的に防ぐ。

---

## 1. KB が書き換える対象（Producer 側）

| 対象 | 書込/変換元（Stage 1 消費者） | 変更の性質 |
|---|---|---|
| `articles.victim_country_iso` | #1 `KB_VICTIM_COUNTRY_FILL` (`src/pipeline/briefing.py:1015`) | 空行への前方補完（`article_kb_provenance` に `prev_value` 記録） |
| `articles.victim_sector_canonical` | #2 `KB_VICTIM_SECTOR_FILL` (`src/pipeline/briefing.py`) | 空/`uncategorized` 行への前方補完（`article_kb_provenance` に `prev_value` 記録） |
| `article_entities (victim_org)` | #6 `KB_VENDOR_NOISE_FILTER` (`src/pipeline/persistence.py:623`) | 非インシデント記事の提供元ベンダーノイズ除去 |
| `article_entities (domain/url)` | #5 `KB_VICTIM_DOMAIN_FILTER` (`src/pipeline/persistence.py:610`) | 被害組織自身の非悪性公式ドメイン IOC 誤抽出除外 |
| `AliasMap`（`victim_org` 統合） | #4 `KB_ORG_ALIAS_MERGE` (`src/ui/services/eventnews_org_identity.py:79`) | `same_entity()` のみ推移的 `AliasMap` へ注入（`related_org` は AN-20 拒否緩和のみ） |
| `japan_evidence` | #3 `KB_JAPAN_EVIDENCE` (`src/cti/japan_evidence.py`) | 決定論ゲート（V11 / `v8_gate` / `revision_grounding` / `claim_guard`） |

---

## 2. LLM プロンプトへの到達経路（全量棚卸し）

### 2.1 記事取込時の S/N プロンプト（**すべて KB 補完より前に実行 → 入力不変**）

| Step / モジュール | プロンプト生成関数 | 実行順 vs KB 補完 | KB 変更の影響 |
|---|---|---|---|
| `ARTICLE_SUMMARY` (`src/pipeline/briefing.py:264`) | `prompts/briefing/summarizer.j2` | 先行実行（記事本文のみ） | **影響なし**（Stage 2 第 1 波対象外） |
| `JUDGMENT_CLASSIFIER` (`src/pipeline/briefing.py:317`) | `src/cti/judgment_classifier.py::build_judgment_prompt` | 先行実行（`title/category/body/published/candidates`） | **影響なし** |
| `SEVERITY_AXES` inline (`src/pipeline/briefing.py:393`) | `src/cti/severity_axes.py::build_prompt` / `build_body_prompt` | 先行実行（L393、`victim_country_fill` は L1015） | **影響なし**（プロンプト本文に国/業種を含まない） |
| `IOC_VERIFIER` (`src/pipeline/briefing.py:418`) | `src/cti/ioc_llm_verifier.py::_build_prompt` | 先行実行（抽出直後の IOC のみ） | **影響なし** |

### 2.2 後段バッチの S/N プロンプト（**KB 補完後の DB を読む → H-G 隔離/検証対象**）

| モジュール | プロンプト生成関数 | 読む KB 変更列 | 影響の種類 | H-G 既定隔離・解除条件 |
|---|---|---|---|---|
| `src/ui/services/severity_axes_job.py:45` | `severity_axes.build_prompt` / `build_body_prompt` | `a.victim_country_iso = 'JP'`（`low` 記事の軸評価対象選抜条件のみ） | 呼び出し件数増加（プロンプト本文は不変） | 既定は `prev_value` 参照。`KB-V06c` で件数増を確認し `KB-2-06` 通過後解除 |
| `src/pir/llm_judge.py:115` | `build_judge_prompt(pir, row)` | 候補ゲートのみ `victim_country_iso` / `victim_sector_canonical`（プロンプト本文は `title/summary/body` のみ） | 候補選抜の増加（プロンプト本文は不変） | 既定は `prev_value` 参照。`KB-V06c` で候補増・適合率を確認 |
| `src/eventnews/generator.py:190` | `build_prompt(members, allowed_identifiers_text)` | `victim_org`（`KB_VENDOR_NOISE_FILTER`）・メンバー構成（`KB_ORG_ALIAS_MERGE`） | `allowed_identifiers_text` と統合メンバー集合が変化 | `KB_VENDOR_NOISE_FILTER` / `KB_ORG_ALIAS_MERGE` は `KB-V06c` で差分確認、変化があれば `KB-2-06` 通過まで `KB-3-01` 昇格保留 |
| `src/eventnews/discrepancy_check.py:161` | `build_discrepancy_prompt` | `victim_org` 集合差（L130） | 差異候補リストが変化 | 同上（`KB_VENDOR_NOISE_FILTER` の `KB-2-06` 検証対象） |
| `src/assessment/assign_probe.py:36` | 事象→状況割当プローブ | `victim_org` | プローブ入力のエンティティ表示が変化 | 同上 |
| `src/synthesis/grounded/overall_render.py:88` | `build_prompt(OverallInputs)` | `victim_country_iso` (`japan`, `japan_s3`, `japan_cases`), `victim_sector_canonical` (`standing`) | 週次総括の日本案件・業種集計入力が変化 | 既定は `prev_value` 参照（`KB-2-02` 隔離）。`KB-2-06` GPU ON/OFF 再生通過後に開放 |
| `src/synthesis/grounded/pattern_render.py:85` | `build_prompt(PatternPlan, period_label)` | `victim_country_iso`, `victim_sector_canonical` | 検出パターンの国・業種内訳が変化 | 同上 |

---

## 3. 学習済み ML 特徴量への到達経路（全量棚卸し）

| ML 特徴量モジュール | 該当行 | 読む KB 変更列 | 影響を受ける学習済みモデル | 管理方針（FR-09・C6） |
|---|---|---|---|---|
| `src/eventnews/pair_features.py` | L119, L144 | `victim_org`（entity 共有有無・`AliasMap` 適用後） | `pair_model`（同一事象判定） | 列順不変。`KB-V06c` で same 率ドリフト `<= ±10%` を確認（超過時は `prev_value` / 未マップ側を維持） |
| `src/eventnews/relation_features.py` | L83, L158, L164-167 | `victim_org`, `victim_sector_canonical`, `victim_country_iso` | 事象間関係モデル | 列順不変。`KB-V06c` で分布ドリフトを確認（超過時は `prev_value` 維持） |
| `src/synthesis/grounded/detect_features.py` & `detect_ml.py` | L48, L97, L168 / L148, L252, L264 | `victim_org`, `victim_country_iso`（`is_japan_targeted_row`） | `detect_model`（状況総括候補検出） | 列順不変。`KB-V06c` で日次選抜件数ドリフト `<= ±10%` を確認 |
| `src/assessment/assign_features.py` | なし (0 hits) | なし | — | 影響なし |
| `src/digest/deep_dive_features.py` | なし (0 hits) | なし | — | 影響なし |
| `src/eventnews/relation_pair_features.py` | なし (0 hits) | なし | — | 影響なし |

---

## 4. Stage 0 区分 B（意図的 SSoT 拡充）の到達範囲確認（H-A）

| ID | 変更内容 | LLM プロンプト到達 | 学習済み ML 到達 | 主な到達先（`KB-0-08` 30 日前後差分対象） |
|---|---|---|---|---|
| **G-02** | `nisc_sectors.JP_CI_OPERATORS` (42) → `ci_operator_roster` (340) | **なし** | **なし** | `jp_ci_board.py` / `nisc_sectors.operator_nisc_sector()`（UI 集計・NISC 16 分野分類） |
| **G-03** | 5 モジュールの組織正規化を `org_match_key` へ統一 | 間接（`victim_org_filter` 経由のみ） | 間接（`victim_org` 件数差） | `ci_operator_roster` / `victim_org_filter` / `victim_country_fill` / `entity_dedup` / `geocoder`（`org_match_key` 本体規則は不変、`org_identity_pairs` 50,647 組は完全互換） |
| **G-04** | 米国州和訳 18 → 50 + DC、47 都道府県一本化 | **なし** | **なし** | `admin1_normalizer.py`（地図表示・`ingest_relevance.py` 日本都道府県一致） |
| **G-05** | `diamond_model.NATION_LABELS_JA`（既存 11 か国完全一致 + 8 か国追加） | **なし**（UI 専用） | **なし** | `overview.py`・`geo_cyber_map.py`（既存 11 か国はゴールデンテストで文字列完全一致固定） |
| **G-06** | `overview._REGION_MAP`（19 か国 → `countries.yaml` 全 244 か国） | **なし** | **なし** | `src/ui/services/overview.py`（UI 地域別集計のみ、既存 19 か国割当不変） |
| **G-07** | `jp_ci_board._ALLY_ISOS`（5 → 8 か国、TW/KR 維持） | **なし** | **なし** | `src/ui/services/jp_ci_board.py`（UI 同盟国連携カウントのみ） |
| **G-12** | `ioc_extractor.is_plausible_technique_id()`（ATT&CK カタログ優先 + `replaced_by` 受理） | **なし** | **なし** | `src/cti/ioc_extractor.py`（機械的 TTP ID 検証のみ、過去 30 日 TTP 受理/拒否差分を `KB-0-08` で確認） |

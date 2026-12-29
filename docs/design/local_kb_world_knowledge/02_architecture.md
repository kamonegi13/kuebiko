# 02. 概要設計・アーキテクチャ — ローカル KB と既存 kuebiko の融合

> 前提: [01_requirements.md](01_requirements.md)。
> 本書は、ローカル KB を既存 SSoT（`config/cti/`・`geo_*`・`ci_operator_roster`・`org_identity`・`nvd_client`）と矛盾なく融合させる 3 層アーキテクチャ、**ソース横断の同一性統合（`same_as` クラスタ＋項目別優先マージ）**、および Stage 0/1/2 の境界設計を定める。

---

## 1. 全体アーキテクチャ

```mermaid
flowchart TD
    subgraph Sources["オフライン一次データ (実行時 Egress ゼロ)"]
        W["Wikidata SPARQL 分割取得<br/>(CC0: QID/ラベル/別名/P17/P452/P749/P856/P3225/P159)"]
        N["NVD CPE / CVE.org キャッシュ<br/>(nvd_cache.json: ベンダー/製品)"]
        G["GeoNames cities15000 / admin1<br/>(CC-BY 4.0: 33.9万都市/2,763州県)"]
        NTA["国税庁 法人番号公表データ<br/>(公共データ: 国内法人集計索引)"]
        CUR["既存 Curated SSoT<br/>(countries/victim_sectors/vendors<br/>DB jp_ci_operators / config/local)"]
    end

    subgraph Storage["3 層ローカル KB ストレージ (二重正本なし)"]
        TA["Tier A: メモリ専用 Curated 層 (PG へ複製しない)<br/>local_override (非漏えい) / jp_ci_roster / vendors.yaml"]
        TB["Tier B: PG Hot KB (スナップショット版管理)<br/>kb_entities / kb_aliases / kb_entity_domains / kb_relations<br/>kb_snapshots / kb_meta / geo_cities / geo_admin1"]
        TC["Tier C: Cold SQLite (kuebiko のみ :ro・pg_dump 対象外)<br/>data/kb/nta_houjin.sqlite (norm_key 集計型 ~150-250MB)"]
    end

    subgraph Resolver["統一解決層 src/kb/ (per-field merge & abstain)"]
        NORM["normalize.py<br/>(org_match_key + norm_version)"]
        COLL["collision.py<br/>(homonym_risk 全層適用・停止語・現地法人)"]
        RES["resolver.py: KnowledgeResolver<br/>resolve_org / resolve_place / resolve_domain /<br/>same_entity / related_org / aliases_for / is_japan_entity"]
        FC["fact_card.py (Stage 2)<br/>render_fact_card (<=300字・不変版固定)"]
    end

    subgraph Stage1["Stage 1: 決定論消費者 (プロンプト/ML 間接影響を棚卸し管理)"]
        S1A["victim_country_fill / 業種補完 (由来・スナップショット記録 + 戻し script)"]
        S1B["japan_evidence (V11 再検証 / v8_gate / revision_grounding / claim_guard)"]
        S1C["同一事象・重複・統合 (same_entity のみ AliasMap / related_org は拒否緩和のみ)"]
        S1D["ノイズ除去・根拠照合 (full_host 判定 / 記事内 CVE 限定ベンダー除去 / 別名照合)"]
        S1E["脅威地図 ORG_HQ / ingest 安全網 / STIX (local: 非出力)"]
    end

    subgraph Stage2["Stage 2: 次期 SFT 統合 (スナップショット固定 + 対照群付き評価)"]
        S2T["次期 SFT 教師生成 (IS-13 同一関数 + 30% 空カード + 反例)"]
        S2P["severity_axes / judgment / event_news / ach / pir_judge<br/>(article_summary は言及抽出器設計まで暫定保留)"]
    end

    CUR --> TA
    W --> TB
    N --> TB
    G --> TB
    NTA --> TC

    TA --> RES
    TB --> RES
    TC --> RES
    NORM --> RES
    COLL --> RES

    RES --> Stage1
    RES --> FC
    FC --> S2T
    FC --> S2P
```

---

## 2. 既存 SSoT との責務境界と「二重正本ゼロ」原則

| 知識領域 | 唯一の SSoT（正本） | `src/kb/` の関わり方 |
|---|---|---|
| **国コード・同盟国・地域** | `config/cti/countries.yaml`（`region` 属性追加、`allied_nations()` は TW/KR 含む 8 か国を維持） | 参照専用。KB 内 `country_iso` は必ず 244 大文字 ISO2 へ正規化 |
| **被害業種（21 canonical）** | `config/cti/victim_sectors.yaml` | 参照専用。Wikidata `P452` は取込時に厳格写像（多義・汎用輸送は `NULL`） |
| **脅威アクター・国家帰属** | `config/cti/actor_aliases.yaml` | 複製しない。非アクター衝突回避のため参照のみ |
| **日本重要インフラ事業者** | DB `config_store` key=`jp_ci_operators`（seed: `ci_operators_builtin.py`） | **Tier A（インメモリ読込、PG `kb_entities` へ複製しない）**。`is_critical_infra` の唯一の権威 |
| **運用者固有の上書き** | `config/local/kb_overrides.yaml`（`local_overlay.py` 経由） | **Tier A インメモリ専用（PG / `pg_dump` / 公開面 / STIX に一切書かない）** |
| **キュレーション済ベンダー/AI 基盤** | `config/cti/vendors.yaml`（新設、3 か所重複を統合） | **Tier A インメモリ読込** |
| **組織・公的機関・ベンダー・製品（公開知識）** | **PG `kb_entities` / `kb_aliases` / `kb_entity_domains` / `kb_relations`** | 本設計の中核。Wikidata + NVD CPE を統一 ID 体系で保持。旧 `geo_orgs` は網羅差分確認後に退役 |
| **国内全法人（長尾フォールバック）** | **Cold SQLite `data/kb/nta_houjin.sqlite`** | Tier A/B 未ヒット時の **`country_only`（`JP` 確認）専用**。`entity_id` を持たず `same_entity()` には使わない |
| **都市・州/県** | 既存 PG **`geo_cities` / `geo_admin1`**（DDL を `pg_schema.py` へ昇格） | 逆引き時は国名衝突語（`Georgia` 等）と他国共起を遮断 |
| **GPU 判定済み組織同一性** | 既存 PG **`org_identity_pairs`**（50,647 組） | KB で未解決のペアを担当。KB と矛盾するキャッシュ組は初回全件突合で監査し、優先規則を明文化 |

---

## 3. ソース横断の同一性統合と「項目別優先マージ（Per-Field Merge）」

レビュー指摘（C2・M3）を踏まえ、単一の「上位行が下位行を丸ごと隠す」方式は採らない。

### 3.1 統一 ID 体系とクラスタ解決（`same_as`）
- **正規 ID 規則（1 系統のみ）**:
  - `wd:<QID>`（例 `wd:Q41187`）
  - `ci:<roster_id>`（例 `ci:jp_tepco`、Tier A メモリ上）
  - `vendor:<norm_key>`（`vendors.yaml` または NVD ベンダーを統一。`nvd_vendor:` は作らない）
  - `prod:<vendor_key>:<prod_key>`（NVD 製品。`nvd_prod:` は作らない）
  - `local:<key>`（Tier A メモリ専用。DB・外部出力・ログ生出力禁止）
- **ソース横断リンク（`kb_relations.rel_type='same_as'` および `ci_wikidata_map.yaml`）**:
  - Tier A（`jp_ci_roster` / `vendors.yaml`）と Tier B（`wd:*` / `vendor:*`）を **① 13 桁法人番号（`P3225`） ② 公式ドメイン一致 ③ レビュー済み `config/cti/kb_curated_links.yaml`** の順で 1 つの `cluster_id`（優先: `wd:<QID>` があればそれ、無ければ最上位 ID）へ束ねる。
  - これにより、`ci:jp_tepco` と `wd:Q333519` が別エンティティに分裂せず、`same_entity("東京電力", "TEPCO")` が層を跨いで成立する。

### 3.2 項目別優先マージ（Per-Field Merge）
同一クラスタに複数ソースが紐づく場合、**行単位ではなく項目（フィールド）ごとに優先順位と出典（`field_sources`）を合成**する：
- `is_critical_infra` / `is_systemic_node` / `nisc_sector`: **`jp_ci_roster` が唯一の権威**（他ソースの `sector_canonical` から `is_critical_infra=True` を自動推定しない）。
- `country_iso` / `sector_canonical`: `local_override` > `jp_ci_roster` > `curated_vendor` > `wikidata`。
- `website_domains` / `hq_lat` / `hq_lon` / 多言語 `aliases` / `nta_corp_number`: Tier A に値が無ければ Tier B（`wikidata`）から継承・和集合マージする（**340 社の日本 CI 事業者が Wikidata の英語名・ドメイン・本社座標を失わない**）。

---

## 4. 解決原則（適合率最優先・棄権・`same_entity` / `related_org` 分離）

1. **全層共通の `homonym_risk` 衝突ガード**:
   - Tier A であっても例外にしない（例: `中国銀行` = 岡山県の地方銀行 vs 中国の Bank of China）。`homonym_risk` に載る名称は、文脈裏付け（ドメイン・都市/都道府県・英語表記）が無い限り **Tier A でも棄権（`ambiguous=True`）** する。
2. **「候補 1 件 = high」の禁止（裏付け要件）**:
   - 疎な KB で偶然 1 件しかヒットしない場合、それは一意性ではなく未収録を意味しうる。`confidence="high"` は **①公式ドメイン一致 ②原文に法人格あり ③都市/都道府県と国が一致 ④特徴的な多語/登録済み一意名（`homonym_risk` 非該当かつ 2 語以上または CJK 4 文字以上の固有名）** のいずれかを満たす場合のみ付与し、それ以外は `medium` に留める。
3. **Cold NTA（Tier C）の厳格化（`country_only` 結果）**:
   - 外資系日本法人（例: `グーグル合同会社`、`インテル株式会社`）の法人格剥ぎ取りで海外企業が `JP` に化けるのを防ぐため、**Tier B で既知の海外エンティティに一致するカタカナ/英字名は Tier C を遮断**する。
   - Tier C は **原文に日本の法人格があるか、記事中に日本の都道府県/都市が共起する場合のみ** 発火し（`feed_is_jp_domestic` 単独は根拠にしない）、返す型は `entity_id=None` の **`country_only` 結果** とする（`same_entity()` には絶対に使わない）。
4. **`same_entity()` と `related_org()` の厳格分離**:
   - `same_entity(a, b)`: 同一 `cluster_id` に帰着する場合のみ `True`（`AliasMap`・`victims_conflict` へ投入可）。
   - `related_org(a, b)`: `subsidiary_of`（政府階層除く）や `renamed_to` で関連する場合のみ `True`。**推移的 `AliasMap` には絶対に入れない**（企業グループ全体の誤統合を防止）。AN-20 の過剰拒否を「未確定（既存 GPU プローブへ回す）」へ格下げする用途にのみ使う。

---

## 5. 段階導入・間接影響管理・戻し方の原則

- **Stage 0（出力不変）**: 束 `KB-0` は既存出力を変えない純粋な SSoT 統一のみとし、主要プロンプトのゴールデン出力スナップショットおよび `kb` 変更前後の間接入力棚卸し表を完了条件とする。
- **Stage 1 の間接入力影響管理（C6）**:
  - Stage 1 で埋める列（`victim_country_iso`・`victim_sector_canonical`・`victim_org` フィルタ結果・`AliasMap`）を下流の S/N プロンプトや固定 ML 特徴量（`pair_model` / `detect_model`）が読む箇所を全件列挙する。
  - 各箇所について「次期再学習まで KB 前値（raw）を渡す」か「旗 ON/OFF 再生比較で事前登録したドリフト上限内に収まることを確認する」かを明示的に決める。
- **書き換えを伴う消費者の戻し方（C5）**:
  - 旗を `0` に戻す操作は **「新規適用を止める」** ものであり、過去の DB 書き込み・統合・配信済み通知を自動では消さない。
  - DB へ書く全消費者（#1 被害国・#2 業種・#5 ドメイン除外記録・#10 STIX）は、書き込んだ由来（`value_source`, `kb_rule`, `kb_snapshot_id`）を記録し、**昇格（`shadow → 1`）前に巻き戻しスクリプトを作成・単体テストで検証**しておく。
- **読取専用コンテナとの一貫性（M7）**:
  - `readonly` コンテナは Tier C（Cold NTA）をマウントしない。解決は書き込み側（`kuebiko`）の取り込み・定期ジョブで実行して DB に保存し、`readonly` は保存済み結果を読む（`kb.nta_missing` 所見は `READ_ONLY=1` 時抑止）。

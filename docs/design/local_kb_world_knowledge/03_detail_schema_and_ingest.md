# 03. 詳細設計 — スキーマ・一次データ取込・スナップショット・更新運用

> 前提: [02_architecture.md](02_architecture.md)。
> 本書は、PostgreSQL Hot KB（Tier B）・Cold NTA SQLite（Tier C）・既存 `geo_*` 表の DDL、不変スナップショット管理、外部一次データの取得・検証・多値属性規則、ライセンス表記、および `config/data_registry.yaml` 登録を定める。

---

## 1. PostgreSQL Hot KB スキーマ（`src/storage/pg_schema.py` & `schema_sql.py`）

SQLite 3.8+ と PostgreSQL 16 はともに partial index (`WHERE ...`) をサポートするため、両者で同一構造を保つ。なお **Tier A（`local_override` / `jp_ci_roster` / `vendors.yaml`）はインメモリ読込のみとし、PG `kb_*` へ複製しない**（二重正本防止・私的上書きの `pg_dump` 非混入）。

### 1.1 `kb_entities`（Tier B 公開エンティティ正本）
```sql
CREATE TABLE IF NOT EXISTS kb_entities (
    entity_id TEXT PRIMARY KEY,          -- 統一 ID 体系: 'wd:Q41187' | 'vendor:<norm_key>' | 'prod:<vendor_key>:<prod_key>'
    cluster_id TEXT NOT NULL,            -- 同一実体クラスタ ID（通常は entity_id。same_as 統合時は代表 wd:QID 等）
    entity_kind TEXT NOT NULL,           -- 'organization' | 'government' | 'vendor' | 'product'
    canonical_name TEXT NOT NULL,
    canonical_name_ja TEXT,
    canonical_name_en TEXT,
    country_iso TEXT,                    -- countries.yaml 244 大文字 ISO2（多値・不明は NULL）
    sector_canonical TEXT,               -- victim_sectors.yaml 21 canonical（多値・汎用は NULL）
    nta_corp_number TEXT,                -- 国税庁 13 桁法人番号（Wikidata P3225 等、判明時のみ）
    hq_lat DOUBLE PRECISION,             -- 本社緯度（旧 geo_orgs.lat 互換）
    hq_lon DOUBLE PRECISION,             -- 本社経度（旧 geo_orgs.lon 互換）
    cve_count INTEGER NOT NULL DEFAULT 0,-- NVD ベンダーの出現 CVE 件数（参考値）
    source TEXT NOT NULL,                -- 'wikidata' | 'nvd_cpe'
    source_priority INTEGER NOT NULL,    -- 40=wikidata, 50=nvd_cpe（Tier A はメモリ側 10/20/30）
    external_ref TEXT,                   -- 元 ID（例 'Q41187', 'cpe:2.3:a:...'）
    updated_at TEXT NOT NULL             -- ISO-8601 UTC
);

CREATE INDEX IF NOT EXISTS idx_kb_entities_cluster ON kb_entities (cluster_id);
CREATE INDEX IF NOT EXISTS idx_kb_entities_kind_country ON kb_entities (entity_kind, country_iso);
CREATE INDEX IF NOT EXISTS idx_kb_entities_nta ON kb_entities (nta_corp_number) WHERE nta_corp_number IS NOT NULL;
```
*(注: `parent_entity_id` 列は `kb_relations.rel_type='subsidiary_of'` との二重正本になるため持たない。`is_critical_infra` / `nisc_sector` も Tier A `jp_ci_roster` が唯一の権威のため PG 側へ複製しない。)*

### 1.2 `kb_aliases`（正規化名・別名・略称の逆引き索引）
```sql
CREATE TABLE IF NOT EXISTS kb_aliases (
    norm_key TEXT NOT NULL,              -- org_match_key(alias_raw)（norm_version に従う）
    entity_id TEXT NOT NULL,             -- kb_entities.entity_id
    alias_raw TEXT NOT NULL,             -- 元表記（複数表記を落とさないため PK に含める）
    alias_kind TEXT NOT NULL,            -- 'canonical' | 'label_ja' | 'label_en' | 'alt_ja' | 'alt_en' | 'acronym'
    lang TEXT NOT NULL DEFAULT '',       -- 'ja' | 'en' | ''
    source_priority INTEGER NOT NULL,
    PRIMARY KEY (norm_key, entity_id, alias_raw)
);

CREATE INDEX IF NOT EXISTS idx_kb_aliases_entity ON kb_aliases (entity_id);
```
- **決定的順序（PG/SQLite 完全互換）**: SQL 側で PostgreSQL 固有の `COLLATE "C"` を使わず（SQLite 単体テストで `no such collation sequence: C` になるため）、取得後の Python 側で `sorted(rows, key=lambda r: (r.source_priority, r.entity_id, r.alias_raw))` の ASCII コードポイント昇順ソートを行う。
- **`entity_kind` 衝突分離**: `kb_aliases` 自体は全種別を格納するため、`resolve_org()` は必ず `e.entity_kind IN ('organization', 'government', 'vendor')` で絞り込み（`prod:*` の一般製品名 `server`/`mail`/`edge`/`box` 等との誤衝突を遮断）、`resolve_product()` は `e.entity_kind = 'product'` のみを対象にする。
- **複数表記の保持**: `(norm_key, entity_id, alias_raw)` を PK にすることで、`alias_raw` の大文字略称判定（`JR` 等）や `aliases_for()` の全表記返却が欠落しない。

### 1.3 `kb_entity_domains`（複数公式ドメイン・完全ホスト保持）
```sql
CREATE TABLE IF NOT EXISTS kb_entity_domains (
    entity_id TEXT NOT NULL,
    full_host TEXT NOT NULL,             -- 小文字・先頭 www. のみ除去（例 'city.osaka.lg.jp', 'sony.co.jp'）
    reg_domain TEXT NOT NULL,            -- 登録ドメイン（例 'osaka.lg.jp', 'sony.co.jp'）
    is_shared_host INTEGER NOT NULL DEFAULT 0, -- 1 = 共有ホスティング/SNS 等（逆引き・IOC 除外に使わない）
    source TEXT NOT NULL,
    PRIMARY KEY (entity_id, full_host)
);

CREATE INDEX IF NOT EXISTS idx_kb_domains_full_host ON kb_entity_domains (full_host) WHERE is_shared_host = 0;
CREATE INDEX IF NOT EXISTS idx_kb_domains_reg_domain ON kb_entity_domains (reg_domain) WHERE is_shared_host = 0;
```
- **安全性（H6）**: `*.lg.jp`・`*.go.jp`・`*.gov.*`・`*.ac.jp`・`*.edu` 等の公的/教育ドメインは `full_host` 完全一致のみ許可し、`reg_domain` での広域一致を禁止する（`city.osaka.lg.jp` と `pref.osaka.lg.jp` の誤結合を防止）。複数エンティティが同一ドメインを共有する場合は逆引きを棄権する。共有ホスティング（`sites.google.com`, `github.io`, `blogspot.com`, `wordpress.com`, `azurewebsites.net`, `cloudfront.net`, `amazonaws.com`, `x.com`, `facebook.com`, `linkedin.com`, `wikipedia.org` 等）は取込時に `is_shared_host=1` または除外する。

### 1.4 `kb_relations`（同一性・親子・製品保有・改称関係）
```sql
CREATE TABLE IF NOT EXISTS kb_relations (
    src_entity_id TEXT NOT NULL,         -- 子会社 / 製品 / 旧社名 / 別ソース ID
    rel_type TEXT NOT NULL,              -- 'same_as' | 'subsidiary_of' | 'product_of' | 'renamed_to'
    dst_entity_id TEXT NOT NULL,         -- 代表 ID / 親会社 / ベンダー / 新社名
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (src_entity_id, rel_type, dst_entity_id)
);

CREATE INDEX IF NOT EXISTS idx_kb_relations_dst ON kb_relations (dst_entity_id, rel_type);
```
- `subsidiary_of`: Wikidata `P749`（終了日 `pq:P582` 無し・かつ親が政府機関 `entity_kind='government'` でない企業親子のみ）。
- `renamed_to`: Wikidata `P1366`（replaced by、後継組織が 1 件一意かつ旧組織が解散/改称済みの場合のみ）。

### 1.5 `kb_meta` & `kb_snapshots`（版・正規化版・再現性保証）
```sql
CREATE TABLE IF NOT EXISTS kb_meta (
    source TEXT PRIMARY KEY,             -- 'wikidata' | 'nvd_cpe' | 'geo_cities' | 'geo_admin1' | 'nta_houjin'
    version_tag TEXT NOT NULL,           -- ISO 日付または sha256 先頭 12 桁
    norm_version TEXT NOT NULL,          -- 例 'org_match_key:v1'（起動時にコード定数と一致検査）
    row_count INTEGER NOT NULL,
    group_counts_json TEXT NOT NULL DEFAULT '{}', -- 型別件数（次回 90% 下限ガード基準）
    ingested_at TEXT NOT NULL,
    license TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS kb_snapshots (
    snapshot_id TEXT PRIMARY KEY,        -- 例 'kb-20261229-<combined_sha12>'
    combined_sha256 TEXT NOT NULL,       -- 全ソース version_tag + norm_version + Tier A yaml sha の結合ハッシュ
    norm_version TEXT NOT NULL,
    sources_json TEXT NOT NULL,          -- 各ソースの version_tag / row_count スナップショット
    created_at TEXT NOT NULL
);
```
- **正規化版整合（H10）**: `src/kb/normalize.py::NORM_VERSION = "org_match_key:v1"` を定義し、解決器起動時に `kb_meta.norm_version` / `nta_meta.norm_version` と不一致なら警告を出して該当ストアを安全無効化する（サイレント不一致を防止）。
- **不変スナップショット（H14）**: 評価・SFT 教師生成時に `kb_snapshots.snapshot_id` と凍結ダンプ（`data/kb/snapshots/<snapshot_id>.sqlite.zst`、git 管理外）をピン留めすることで、後日の再生・SFT パリティー検証を 100% 再現可能にする。

### 1.6 既存 `geo_cities`・`geo_admin1` の DDL 昇格（G-09 解消）
`pg_schema.py` / `schema_sql.py` に `geo_cities`・`geo_admin1` の `CREATE TABLE IF NOT EXISTS` と `name_lower` 逆引き索引（`idx_geo_cities_name_lower`, `idx_geo_admin1_name_lower`）を正式登録する。

### 1.7 ストレージ予算の実測検証要件（M2）
- PG 内 `kb_*` は索引込みで初期見積り **80〜150 MB**（旧 `geo_orgs` 28 MB 廃止後の純増を **120 MB 以下**、`pg_dump -Fc` 増分 **+35 MB 以下** を上限目標とし、`KB-1-06` の初回投入直後に `pg_total_relation_size` と `pg_dump -Fc` 実サイズを計測して確定する）。

---

## 2. Cold ローカル SQLite スキーマ（Tier C: `data/kb/nta_houjin.sqlite`）

レビュー指摘（C4・M2・M6）を反映し、Tier C は **「日本国内に実在する法人名か（`country_only='JP'`）＋都道府県共起確認」** に責務を特化した軽量集計スキーマにする（フリガナや個別閉鎖履歴を省き、サイズを 1 GB 超から **~150〜250 MB** へ圧縮）：

```sql
CREATE TABLE nta_norm_index (
    norm_key TEXT PRIMARY KEY,           -- org_match_key(name)（norm_version 準拠）
    corp_count INTEGER NOT NULL,         -- 生存国内法人数（closed=0 かつ kind != '401'）
    unique_corp_number TEXT,             -- corp_count == 1 のときのみ 13 桁法人番号、複数時は NULL
    pref_codes TEXT NOT NULL,            -- カンマ区切り JIS 都道府県コード集合（例 '13,27'）
    has_gov_or_muni INTEGER NOT NULL DEFAULT 0 -- 1 = 国の機関('101')または地方公共団体('201')を含む
) WITHOUT ROWID;

CREATE TABLE nta_meta (
    key TEXT PRIMARY KEY,                -- 'version_tag', 'norm_version', 'row_count', 'ingested_at', 'license'
    value TEXT NOT NULL
);
```
- **実行インターフェース（オフライン ZIP 明示指定）**: 国税庁サイトは固定直リンクを持たないため、手動ダウンロードした全国版 Unicode CSV ZIP を明示指定して投入する: `uv run python scripts/kb/ingest_nta_houjin.py --zip data/kb/00_zenkoku_all_YYYYMMDD.zip [--apply]`（都道府県分割 ZIP 用の `--from-dir` も併設）。
- **読取安全性・スレッド安全（M6）**: ランタイムは `sqlite3.connect("file:data/kb/nta_houjin.sqlite?mode=ro&immutable=1", uri=True, check_same_thread=False)`（またはスレッドローカル接続）で開き、FastAPI / `asyncio.to_thread` の並列呼び出しでも安全に参照する。更新時は一時ファイルへビルド完了後に `os.replace()` で原子置換する。
- **日本の国の機関・地方公共団体の PG 昇格（漏れ補強）**: Wikidata の型指定クエリでは日本の省庁・警察・都道府県・市区町村（`防衛省`, `厚生労働省`, `警視庁`, `熊本県`, `大阪市` 等）の網羅漏れが起きやすい。国税庁法人番号データの `kind IN ('101', '201')`（国の機関・地方公共団体）は全国で **約 2,000 件（~200 KB）のみ** のため、`ingest_nta_houjin.py` からこの約 2,000 件だけを PG `kb_entities`（`entity_id='nta_gov:<corp_number>'`, `entity_kind='government'`, `country_iso='JP'`, `sector_canonical='government'`, `source='nta_gov'`, `source_priority=35`）へ投入し、公的機関の 100% 網羅を PG 肥大ゼロで実現する。
- **配置とコンテナ境界（M7）**: `kuebiko` のみ `./data:/app/data` 経由で参照。`readonly` コンテナにはマウントせず、`kb.nta_missing` 所見も `READ_ONLY=1` 時は抑止する。

---

## 3. 外部一次データ仕様・QID 検証・多値属性規則・ライセンス

### 3.1 一次データ一覧と正確なライセンス表記（M12）
| ソース | 取得元 | ライセンス / 利用規約 | 更新頻度 / 鮮度閾値（M8） | スクリプト |
|---|---|---|---|---|
| **Tier A Curated** | `config/cti/vendors.yaml` + DB `jp_ci_operators` + `config/local/kb_overrides.yaml` | MIT / Private | メモリ動的読込（mtime/版監視） | `src/kb/store.py`（PG 同期不要） |
| **Wikidata（拡張）** | WDQS SPARQL 一括（型グループ別・個別被害名送信なし） | **CC0 1.0** | 四半期 / 鮮度警告 **120 日** | `scripts/kb/ingest_wikidata.py` |
| **NVD CPE / CVE.org** | 既存 `data/cache/nvd_cache.json`（通信ゼロ） | **NVD: US Govt Public Domain / CVE.org: CVE Program Terms of Use** | 週次（軽量バッチ） / 鮮度警告 **30 日** | `scripts/kb/ingest_nvd_products.py` |
| **GeoNames** | 既存 `geo_cities` / `geo_admin1` | **CC-BY 4.0** | 年次 / 鮮度警告 **400 日** | 既存 `scripts/ingest_geonames_{cities,admin1}.py` |
| **国税庁 法人番号** | 国税庁 法人番号公表サイト 全件データ ZIP | **公共データ利用規約（第 1.0 版、CC-BY 4.0 互換）** | 四半期 / 鮮度警告 **120 日** | `scripts/kb/ingest_nta_houjin.py` |
| **MITRE ATT&CK** *(G-12 参照)* | 既存 `data/cti/attack_techniques.json` | **MITRE ATT&CK Terms of Use (`mitre-attack/attack-stix-data` Apache-2.0)** | 既存週次 `mitre-actor-sync` | 既存 `src/cti/mitre_sync.py` |

### 3.2 Wikidata QID 検証ゲート（C1 対策 — 誤 QID 混入の構造的防止）
- **絶対規則**: 設計書やコードに未検証の QID を直書きしない。`config/cti/kb_wikidata_sector_map.yaml` のすべての型 (`P31`)・業種 (`P452`) エントリは **`qid`・`expected_label_en`・`canonical`（または `null`）の 3 つ組** で定義する。
- **取込前自動アサーション**: `scripts/kb/ingest_wikidata.py` は本取得の前に、登録された全 QID のライブ英語ラベル（`rdfs:label` `lang='en'`）を 1 クエリで取得し、`expected_label_en` と大文字小文字無視で一致しない QID が **1 件でもあれば即座に異常終了（exit 1）** する。
- **業種写像の厳格化（H9）**:
  - 明確に対応する業種（銀行・金融→`finance`、病院・製薬→`healthcare`、政府機関・省庁・自治体→`government`、大学・学校→`education`、電力・ガス・石油→`energy`、電気通信→`telecom`、ソフトウェア/IT/サイバーセキュリティ→`technology`、製造・自動車・半導体→`manufacturing`、小売・EC→`retail`、出版・報道→`media`、防衛産業→`defense`、非営利→`nonprofit`、鉄道・航空・海運などの明確な基幹運輸→`critical_infra`）のみ写像する。
  - **汎用的な輸送（タクシー・トラック運送等を含む上位概念）および汎用 `business enterprise` は `NULL` に落とす**（`critical_infra` や `uncategorized` を汚染しない）。`is_critical_infra` は `sector_canonical` から導出しない。

### 3.3 Wikidata 多値属性の処理規則とクエリ分割（H5）
JOIN 爆発と誤属性付与を防ぐため、WDQS クエリは **①エンティティ基本集合（QID + P31 + P159/P625 + P3225） ②ラベル/別名 ③P17（国） ④P452（業種） ⑤P749（親組織） ⑥P856（公式 URL） ⑦P1366（後継）** に分割し、65 秒間隔で取得してローカルで QID 結合する：
- **`P17`（国）**: 終了修飾子（`pq:P582` end time）付きステートメントを除外。残存する有効 ISO2 が **1 件一意のときのみ採用**、2 件以上なら `NULL`（多国籍組織を単一国に決め打ちしない）。
- **`P452`（業種）**: 有効値を `kb_wikidata_sector_map.yaml` で写像し、非 NULL の canonical が **1 種に一致するときのみ採用**、2 種以上に割れたら `NULL`。
- **`P749`（親組織）**: 終了修飾子付き（`pq:P582`）を除外。さらに親または子が `entity_kind='government'` の行政階層（例: 省庁配下の独立機関同士）は `subsidiary_of` に登録しない。
- **`P856`（公式サイト）**: 複数 URL を許容して `kb_entity_domains` へ登録（SNS・共有ホスティング・短縮 URL は除外）。2 つ以上の異なる `cluster_id` に現れるドメインは逆引き時に自動棄権。
- **`P1366`（後継/改称）**: 対象エンティティが終了日（`P576` dissolved）を持ち、かつ `P1366` が 1 件一意のときのみ `renamed_to` へ登録。

### 3.4 取込安全ガード（M1）
- 全件 50% だけでなく、**型グループ別の最小絶対件数（初回用）＋前回 `kb_meta.group_counts_json` 比 90% 下限（2 回目以降）** の二重ガードを設け、1 グループでも欠損したら `--apply` を中断する。

### 3.5 NVD CPE → ベンダー・製品取込（H7）
- `data/cache/nvd_cache.json` から抽出時、`n/a`・`unknown`・`none`・個人名パターン（スペース区切り一般人名や GitHub 個人ハンドル）・2 文字以下を除外する。
- `vendors.yaml` の `non_actor_orgs`（メディア・研究機関・国際機関等）は `entity_kind='vendor'` に混ぜない。
- 生成する ID は統一体系 `vendor:<norm_key>` と `prod:<vendor_key>:<prod_key>` を用い、`kb_relations(prod, 'product_of', vendor)` で結ぶ。
- **`geo_orgs` 退役条件（M10）**: 新 `kb_entities`（`hq_lat IS NOT NULL`）投入後、旧 `geo_orgs` 233,746 行との **名称単位カバレッジ差分** を出し、直近 90 日 `victim_org` に対する本社座標ヒット数が旧 `geo_orgs` を下回らないことを確認してから退役させる。

### 3.6 `config/data_registry.yaml`・`file_catalog.py`・M3 所見の厳密契約（現行ワークフロー整合）
- **`config/data_registry.yaml`（`src/storage/data_registry.py` 厳密スキーマ準拠）**:
  - `kb_entities` / `kb_aliases` / `kb_entity_domains` / `kb_relations` / `kb_meta` / `kb_snapshots`: `purpose: prod`, `disposition: keep`, `retention: {days: null, column: null, purge: none}`, `linked_flag: null`, `writers: [scripts/kb/ingest_wikidata.py, scripts/kb/ingest_nvd_products.py, scripts/kb/ingest_nta_houjin.py]`, `readers: [src/kb/store.py]`, `reader_scope: src`, `monitors: [kb.stale, kb.empty]`。
  - `article_kb_provenance`: `purpose: prod`, `disposition: keep`, `retention: {days: 180, column: applied_at, purge: registry}`, `linked_flag: KB_VICTIM_COUNTRY_FILL`, `writers: [src/pipeline/briefing.py]`, `readers: [scripts/kb/revert_consumer.py]`, `reader_scope: scripts`。
  - `geo_cities` / `geo_admin1`: 既存登録の `readers` へ `src/kb/store.py` を追記。
- **定期更新のワークフロー統合（新規 APScheduler ジョブを増やさない）**:
  - `ingest_nvd_products` は `data/cache/nvd_cache.json` の読込のみ（< 1 秒・通信ゼロ）のため、39 本目の新規ジョブを作らず、既存の週次 `mitre-actor-sync` 末尾（または `daily-hygiene` で `nvd_cache.json` mtime 変更時のみ実行）へ軽量ステップとして統合する（`job_registry.py`・DB `job_schedules`・`JobOutcome` 契約を肥大させない）。
- **M3 所見（`src/ops/findings.py`）**: `Monitor(name="kb_health", check=_check_kb_health)`（署名 `(RunHistoryRepository, datetime) -> list[Finding] | None`、DB 確認失敗時は `None` を返し既存所見を誤解消しない）を `MONITORS` へ登録する。
- **Web UI `src/ui/services/file_catalog.py`**: 新設する公開辞書 4 ファイル（`config/cti/vendors.yaml`, `kb_wikidata_sector_map.yaml`, `kb_curated_links.yaml`, `kb_homonym_risk.yaml`）を `"CTI 辞書・語彙"` カテゴリへ登録する。

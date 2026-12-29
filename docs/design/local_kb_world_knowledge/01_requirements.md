# 01. 要件定義 — ローカル KB（世界知識基盤）

> 基準: `main` `54ffe2d6`、実測日: 2026-12-29（本番 PostgreSQL 読取専用クエリ + 全コードベース調査）。
> 本書の数値は **[測]**（2026-12-29 実測）と **[推]**（見積り）を区別して記す。

---

## 1. 背景と実測ベースライン（なぜ今ローカル KB が要るか）

`coherence_1227` の検証（V01〜V23）により、記事本文だけを入力とするローカル SFT モデル（S 枠・N 枠）の限界のうち、**構造的に本文から読めない「世界知識の欠落」** が以下の具体的失敗を生んでいることが明らかになった。

### 1.1 本番 DB 実測（直近 30 日: 2026-11-29〜2026-12-29、配信済 `9,841` 記事） **[測]**

| 指標 | 実測値 | 意味 |
|---|---:|---|
| `breach` / `incident` 記事数 | 3,124 件 | 被害組織・被害国・業種が中核となる層 |
| うち `victim_country_iso` が空 | **537 件 (17.2%)** | うち **392 件** は `victim_org` が抽出済み（言及 1,064 件: 日本語表記 92・英字表記 972） |
| うち `victim_sector_canonical` が空 / `uncategorized` | **326 件 (10.4%)** | うち **283 件** は `victim_org` が抽出済み（言及 456 件） |
| `victim_city` あり・`victim_country_iso` 空 | **14 件** | DB に GeoNames `geo_cities` 339,235 行があるのに逆引きしていない |
| 既知の日本 CI 事業者 (`ci_operator_roster`) なのに国/業種が空 | 国空 **15 件** / 業種空 **25 件** | 既存 340 事業者名簿が `victim_country_fill` / 業種補完に未接続 |
| 直近 30 日の固有 `victim_org`（3,772 件）の現行 `geo_orgs` 一致率 | raw **15.4%** (582 件) → `org_match_key` **26.8%** (1,012 件) | 正規化統一だけで一致率が **1.74 倍** に跳ね上がる |
| うち `victim_country_iso` 空の固有 `victim_org`（878 件）の `geo_orgs` 一致 | raw 183 件 → `org_match_key` **248 件 (28.2%)** | 既存 `geo_orgs` が `country_iso` を捨てていなければ即時に約 3 割埋まる |
| `geo_cities` の 1 国一意都市名の割合 | **326,654 / 332,376 (98.3%)** | 都市名→国コードの決定論逆引きは極めて高い一意性を持つ |
| `geo_admin1` の 1 国一意州/県名の割合 | **2,682 / 2,763 (97.1%)** | 州・県名→国コードも同様 |
| 既存 `org_identity_pairs`（GPU 判定キャッシュ） | **50,647 組** (`org_alias_dict` は 0 行) | 既知の日英別名・略称まで毎回 GPU プローブに頼っている |
| 既存 `data/cache/nvd_cache.json` | 12,914 CVE / **518 ベンダー** / **6,775 製品** | 毎時更新されているのに `VENDOR_DENYLIST` (50 社固定) 等に未活用 |
| ホスト空き容量 / PG DB サイズ | 空き **382 GiB** (使用率 80%) / PG **2.84 GB** | 日次 `pg_dump -Fc` (14 日保持) の肥大を防ぐ設計が必須 |

### 1.2 文書・実験で確認済みの代表的な失敗モード
1. **日本判定の欠落・誤削除（V11 / `v8_gate` / `revision_grounding` / `claim_guard`）**:
   - `V11`（`LEDGER_IMPLICATION_GATE`）は `日本|国内|邦人|Japan|JPCERT|IPA|NISC` の狭小正規表現のため、本文に「日本」と書かれない国内企業・自治体事案の正当な日本含意を落とすリスクが判明。
   - `revision_grounding.py::has_japan_link` は `victim_org` に漢字（`_CJK_RE`）があるかで日本判定しており、中国・台湾の漢字組織で偽陽性、ローマ字表記の日本企業（NTT/Sony/NEC 等）で偽陰性を起こす。
   - `v8_gate.py::_JAPAN_MENTION_RE` は 6 語のみ。`claim_guard.py::claim_mentions_subject` も日本組織名だけでは日本主題と認めない。
2. **日英・略称・親子会社の分断（AN-01 / AN-20 / `entity_grounding` / `ioc_victim_filter` / STIX）**:
   - `org_match_key` は法人格接尾辞の除去のみで、`三菱UFJ`↔`MUFG`・`東京電力`↔`TEPCO`・`日本電気`↔`NEC`・親会社↔子会社を同一視できない → 重複抑止の偽食い違い（AN-01）、事象統合の過剰拒否（AN-20: 拒否の 44% が同一事象）、事象ニュース根拠照合の偽不備（`entity_grounding` / `claim_grounding`）、日本語組織名と自社ドメインの照合不能による自社ドメインの IOC 誤抽出（`ioc_victim_filter.py`）、STIX `identity` SDO の二重生成。
3. **ベンダー・製品・重要インフラ知識の不足（CT-05 / CT-06 / `victim_org_filter` / `jp_ci_board`）**:
   - 脆弱性・勧告記事でベンダー名が `victim_org` に混入するのを防ぐ `VENDOR_DENYLIST` が 50 社ハードコード止まり。
   - CVE が無いゼロデイ・SaaS 事案では `affected_vendor` が埋まらない。
   - `jp_ci_board.py` の `SECTOR_TECH` は NISC 16 分野中 8 分野のみ。
4. **現行 SFT モデルへの未学習入力の制約と実測ファースト原則（`coherence_1227` V02/V04/V06/V07/V13/V20/V22 教訓）**:
   - 現行の学習済み S/N 枠モデルへ未学習のプロンプト注意文やスキーマ欄を無検証で後付けすると、効果が出ないだけでなく構造暴走・誇張増加を招く。よって「決定論の下流解決（Stage 1）」と「LLM 入力への事実注入（Stage 2）」を厳格に分離し、Stage 2 は再学習必須と決め打ちせず、**まず現行モデルに対する事前登録パイロット＋独立本実験で可否を実測**し、不合格の step のみを次期 SFT 再学習へ送る。

---

## 2. 現行コードベースの「チグハグ」棚卸し（13 件 — Stage 0 で必ず解消）

新 KB を上に積む前に、既存コード内の矛盾・重複を解消して単一の土台に揃える。

| # | 場所 | 現状のチグハグ | 解消方針（Stage 0） |
|---|---|---|---|
| G-01 | `nisc_sectors.py` vs `victim_sectors.yaml` | `_CANONICAL_TO_NISC` に YAML に存在しない `"transportation"` がある（YAML は 21 canonical、docstring は 22 と誤記） | 死んだキー `"transportation"` を削除し、`victim_sectors.yaml` との整合テストを追加 |
| G-02 | `nisc_sectors.JP_CI_OPERATORS` (42) vs `ci_operators_builtin.py` (340) / DB `jp_ci_operators` | 日本 CI 事業者名簿が 2 系統に分裂 | `ci_operator_roster` (DB + builtin) を唯一の SSoT に統一し、`nisc_sectors.JP_CI_OPERATORS` を委譲/廃止 |
| G-03 | `org_normalizer` / `ci_operator_roster` / `victim_record` / `geocoder` / `victim_org_filter` / `entity_dedup` | 組織名正規化が 4 系統（法人格除去あり/5 種のみ/なし/生 `.lower()`）で相互に一致しない | `src/cti/org_normalizer.py::org_match_key` を唯一の正規化 SSoT とし全箇所を統一 |
| G-04 | `admin1_normalizer.py` vs `ingest_relevance.py` | 47 都道府県リストが 2 か所に重複。米国州和訳も 18/50 州のみ | 47 都道府県・全 50 米国州を 1 か所（`admin1_normalizer.py` または `src/kb/` 共有定数）へ集約 |
| G-05 | `diamond_model.NATION_LABELS_JA` vs `countries.yaml` | 11 か国ハードコードで `actor_aliases.yaml` にある 8 か国（`au, by, ca, de, fr, kz, nz, ua`）が欠落 | `countries.yaml` の `display` を SSoT にして導出（`countries.yaml` 大文字 / actor 小文字の変換境界を明示） |
| G-06 | `overview.py::_REGION_MAP` | 19 か国しか地域マップに載っておらず 200 か国超が地域動向から脱落 | `countries.yaml` に `region` 属性を付与し SSoT 化 |
| G-07 | `jp_ci_board.py::_ALLY_ISOS` | `{"US","TW","KR","GB","AU"}` をハードコード（`countries.yaml` 同盟国 8 か国と乖離） | `alliance.allied_nations()` を参照するよう統一 |
| G-08 | `victim_org_filter.VENDOR_DENYLIST` (50) / `malware_aliases.yaml` `ai_platform_drop` (21) / `actor_candidates._KNOWN_NON_ACTOR_NAMES` (58) | 主要テック・AI 企業 7 社以上が 3 か所で独立保守されドリフト | 共通の「非アクター・ベンダー・AI 基盤」概念を整理し重複定義を削減（KB ベンダー種別へ段階統合） |
| G-09 | `scripts/ingest_geonames_*.py`・`ingest_wikidata_orgs.py` vs `pg_schema.py` | `geo_cities` / `geo_admin1` / `geo_orgs` の DDL が `pg_schema.py` / `schema_sql.py` に無く、新規環境構築時に表が作られない | `pg_schema.py` と `schema_sql.py` に `geo_cities` / `geo_admin1` および新 `kb_*` の DDL を正式登録 |
| G-10 | `src/cti/geocoder.py` vs `src/ui/services/geo_cyber_map.py` | `Geocoder.org()` が実装済みだが `geo_cyber_map.py` から一度も呼ばれていない。`_resolve_db()` も常に `None` | `Geocoder` を `kb_entities`（本社座標）接続に更新し、`geo_cyber_map.py` の `ORG_HQ` フォールバックを配線 |
| G-11 | `v8_gate.py` / `revision_grounding.py` / `claim_guard.py` / `v11_implication.md` | 「日本への言及・根拠があるか」の判定が 4 か所で別々の狭小正規表現 / `_CJK_RE` | 共通モジュール `src/cti/japan_evidence.py` に一本化し、Stage 1 で KB 解決を接続 |
| G-12 | `ioc_extractor.is_plausible_technique_id()` vs `data/cti/attack_techniques.json` | Enterprise+ICS+Mobile 全カタログがあるのに数値範囲 `800..1699` だけで検証 | `attack_techniques.load_technique_catalog()` がある場合は実カタログ照合を優先（未取得時のみ範囲フォールバック） |
| G-13 | `actor_aliases.translated.yaml`・旧旗 docstring（8 モジュール） | 廃止済みの翻訳ファイル・焼き込み済み旧旗名が docstring に残存 | 不要ファイルの整理と docstring の実態同期 |

---

## 3. 機能要件（Functional Requirements）

### Stage 0: 既存 SSoT 整理と土台統一
- **FR-01（SSoT 非重複）**: 既存の 13 件のチグハグ（G-01〜G-13）を解消し、国・業種・都道府県・同盟国・組織名正規化・日本根拠判定のそれぞれに唯一の SSoT を確立する。

### Stage 1: ローカル KB 構築と決定論的エンティティ解決（現行モデルのまま稼働）
- **FR-02（統一エンティティ表現）**: 組織（`organization`）、政府・軍・公的機関（`government`）、IT ベンダー（`vendor`）、ソフトウェア製品（`product`）、地名（既存 `geo_cities` / `geo_admin1`）を、正規 ID・多言語名称（JA/EN）・別名・国コード（ISO2）・標準業種（`victim_sectors.yaml` 21 種）・NISC 重要インフラ分野・親組織 ID・公式ドメイン・本社座標・出典（`source`）・信頼度とともに保持できること。
- **FR-03（3 層ストレージ融合）**:
  - **Tier A（Curated SSoT・最優先・インメモリ専用）**: `config/cti/*.yaml`・DB `jp_ci_operators`・`config/local/kb_overrides.yaml` を常に最上位の正とする（PG `kb_*` へ複製せず、`local_override` は `pg_dump`・公開面・STIX に一切漏らさない）。
  - **Tier B（PG Hot KB）**: `kb_entities` / `kb_aliases` / `kb_entity_domains` / `kb_relations` / `kb_meta` / `kb_snapshots` を PostgreSQL に持ち、Wikidata（分割取得＋QID ライブ英語ラベル検証）および NVD CPE を統一 ID 体系で投入できること。Tier A と Tier B は `same_as` クラスタ統合＋**項目別優先マージ（per-field merge）** を行う。
  - **Tier C（Cold ローカル SQLite）**: 国税庁法人番号公表データを PG 外の読取専用集計 SQLite (`data/kb/nta_houjin.sqlite`, `norm_key` 集計型) に格納し、Tier A/B 未解決かつ日本法人格または日本地名共起がある場合のみ **`country_only`（`JP` 確認専用）** として参照できること。
- **FR-04（高精度・低偽陽性の決定論解決器 `src/kb/resolver.py`）**:
  - 組織名・別名・略称・ドメイン・都市名から正規エンティティを解決する。
  - 一般語・短語・多義語（例: 複数国に同名組織が存在、または `GENERIC_ALIAS_WORDS` 該当）は **推測で 1 つに決めず `ambiguous=True` として棄権（abstain）** する。文脈ヒント（ドメイン・都市・記事言語・法人格）で一意化できる場合のみ解決する。
- **FR-05（Stage 1 下流消費者 10 経路への段階接続）**:
  - すべての新規消費は `KB_*` 旗（`0 | shadow | 1`、`config/runtime_flags.yaml` 登録）で制御し、**設計期間と分離した過去 30 日ホールドアウト DB での事前登録オフライン評価（`KB-V01..V06c`）および人手監査を通過した経路のみ** `1` へ昇格する（7 日間の事前 shadow 待ちは不要）。
  - 対象経路: ①被害国補完（`victim_country_fill`） ②業種補完（`briefing` / `nisc_sectors`） ③日本根拠判定統一（`japan_evidence` → `V11`・`v8_gate`・`revision_grounding`・`claim_guard`） ④組織別名/親子統合（`same_event`・`dedup`・`eventnews` `AliasMap` 事前注入 → AN-01/AN-20） ⑤自社ドメイン IOC 誤抽出抑止（`ioc_victim_filter`） ⑥ベンダー誤混入抑止（`victim_org_filter`） ⑦根拠照合の漢字/略称↔英字対応（`claim_grounding` / `entity_grounding` / `title_translation`） ⑧収集日本安全網（`ingest_relevance`） ⑨脅威地図 `ORG_HQ` 接続（`geo_cyber_map`） ⑩STIX `identity` 正規化（ID 安定性検証後）。
- **FR-06（オフライン更新と健全性監視）**:
  - 外部一次データの取込は手動または月次/四半期のオフラインバッチで行い（原子入替・dry-run 対応）、KB の鮮度・件数異常・ヒット率を M3 所見（`src/ops/findings.py`）および `fill_rate_audit.py` で監視できること。

### Stage 2: LLM 入力への最小事実カード注入と次期 SFT 統合
- **FR-07（最小事実カード `KBContextCard`）**:
  - 記事・事象から高信頼で解決された事実のみを固定フォーマット・厳格な文字数上限（`<= 300` 字、最大 5 件、決定的順序）に整形して返す純粋関数 `render_fact_card()` を提供する。
- **FR-08（2 段実測判定と SFT 教師・推論完全一致）**:
  - まず現行 S/N モデルに対する事前登録パイロット再生（`KB-V07p` / `KB-V08p`、棄却または本実験進行の判定のみ）→ 独立新規標本による採用本実験（`KB-V07m` / `KB-V08m`）で実測判定し、合格した step は再学習なしで導入できる。
  - 不合格となった step のみ次期 SFT サイクルへ送り、`build_sft_teacher` が本番と同一の `render_fact_card()` と固定スナップショットを呼び（`IS-13` / `check_prompt_parity.py` 準拠）、空カード例（30% 以上）と反例を含めて学習したうえで 3 腕対照比較に合格した step のみ有効化する。
- **FR-09（ML 特徴量・プロンプト間接影響の管理）**:
  - 既存 ML モデル（`pair_model` / `detect_model` 等）の列順は変えない。Stage 0 出口で KB が書き換える列を読む全プロンプト・全 ML 特徴量を棚卸しし、未再学習の経路は KB 前値を渡すか統合再生（`KB-V06c`）でドリフト上限内を確認する。新規 KB 特徴列の追加は次期 S 枠再学習（`docs/s_switch_retrain.md`）と組で行う。

---

## 4. 非機能要件（Non-Functional Requirements）

| ID | 区分 | 要件 |
|---|---|---|
| **NFR-01** | **ゼロ外部通信** | ランタイムの解決処理で外部 HTTP/DNS 通信を一切行わない（`tests/unit/gates/test_network_block.py` 準拠）。外部取得はオフライン取込スクリプトのみ（個別被害名を外部送信しない一括取得）。 |
| **NFR-02** | **公開/私的分離** | MIT 公開リポにはコード・スキーマ・公開辞書のみ。運用者固有の組織/ドメイン追加は `config/local/kb_overrides.yaml`（gitignore）、大容量一次データは `data/kb/` に隔離。組織ごとの技術/製品露出情報は持たない。 |
| **NFR-03** | **ディスク・PG 予算** | PG 内 `kb_*` 純増サイズを **120 MB 以下**（日次 `pg_dump -Fc` 増分 **+35 MB 以下**）に収め、初回投入後に実測検証する。国税庁法人番号 SQLite (`data/kb/nta_houjin.sqlite`) は集計型・PG 外・`pg_dump` 対象外とし **300 MB 以下** に収める。 |
| **NFR-04** | **性能（レイテンシ）** | PG Hot KB 単一照会 `< 2 ms`（B-tree 索引 + 実行単位インメモリキャッシュ）、記事 1 件あたりの解決合計 `< 15 ms`、冷 SQLite 照会 `< 5 ms`（主キー/正規化キー索引）。 |
| **NFR-05** | **フェイルオープン** | `kb_*` 表が空・未投入、または `data/kb/nta_houjin.sqlite` 不在でも例外でパイプラインを止めず、従来の挙動（空解決）へ安全にフォールバックする。単体テストは外部ファイルなしで完結する。 |
| **NFR-06** | **読取専用コンテナ互換** | `readonly` コンテナ（`READ_ONLY=1`）は PG 読取のみ。`data/kb/` は必要時のみ `:ro` マウントとし、`readonly` の最小権限（`HO-10`）を壊さない。 |
| **NFR-07** | **公開面・API 境界** | 公開 API のホワイトリスト（`PUBLIC_GET_ALLOWLIST`）と書き出し許可木（`mirror_allow.json` / `public_allow.json`）を厳守し、新規内部管理 API は匿名公開しない。 |
| **NFR-08** | **既存自動関門準拠** | `src/tools/env.py`（生 `os.environ` 禁止）、`config/runtime_flags.yaml`、`config/data_registry.yaml`、`shadow_event_sink.py`、`fill_rate_audit.py`、`test_vocab_sets.py`、`test_size_ratchet.py`（ファイル 400 行目安/800 行上限）、`mypy --strict`、`ruff` をすべて満たす。 |
| **NFR-09** | **ライセンス適合** | 外部一次データは利用規約・帰属表示条件が明確なもの（Wikidata CC0 1.0、GeoNames CC-BY 4.0、国税庁法人番号公表データ 公共データ利用規約/CC-BY 4.0 互換、NVD US Govt Public Domain、CVE.org CVE Program Terms of Use、MITRE ATT&CK / `attack-stix-data` MITRE ATT&CK Terms of Use）のみ採用し、出典を `docs/` に明記する。 |
| **NFR-10** | **決定論・再現性** | 同一入力・同一 KB 版に対して解決結果は 100% 決定的（乱数・非決定順序禁止）。評価・再生時に KB 版（`kb_meta.version`）を記録できること。 |

---

## 5. やらないこと（Out of Scope）
- **ランタイムでの外部 Web 検索 / Wikipedia / 企業サイトへの問い合わせ**: 個別被害組織名の外部漏えい防止とレイテンシ・再現性のため禁止。
- **組織ごとの私的資産・導入製品・脆弱性露出管理**: 公開 CTI 知識（事実）に限定し、特定組織の内部資産台帳は持たない（`ci_operator_roster.py` の既存原則を継承）。
- **外部 LLM や中国系モデルを使った KB 自動拡充**: KB 構築は公的一次データと決定論ルールのみ。
- **稼働中の現行 S/N 枠 SFT モデルへの無検証プロンプト注入**: Stage 2 は必ず事前登録パイロット＋独立本実験（不合格時は次期 SFT 3 腕評価）を通した step のみ有効化する。
- **汎用知識グラフ推論エンジン（Neo4j / RDF トリプルストア等）の導入**: PostgreSQL 16 + 軽量 SQLite で十分であり、運用コンテナ数を増やさない（YAGNI）。

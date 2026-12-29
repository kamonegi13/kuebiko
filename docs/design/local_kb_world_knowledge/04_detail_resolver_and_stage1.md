# 04. 詳細設計 — Stage 0（SSoT 整理）・統一解決器 (`src/kb/`)・Stage 1 下流接続

> 前提: [02_architecture.md](02_architecture.md)・[03_detail_schema_and_ingest.md](03_detail_schema_and_ingest.md)。
> 本書は、Claude Opus Round-1・Round-2 レビュー指摘（C2〜C6・C-A・H1・H6〜H12・H-A〜H-G・M3〜M9・M-a〜M-i）をすべて反映した詳細実装仕様を定める。

---

## 1. Stage 0: 既存 13 件の「チグハグ」解消仕様（束 `KB-0` — 基準固定・2 区分管理、H-A・H-B）

**原則（H1・H-A・H-B）**:
1. **着手前の基準固定（`KB-0-00`）**: `KB-0-01` に着手する**前**に、現行 `main`（`54ffe2d6`）上で主要プロンプトのゴールデン出力スナップショット（`tests/unit/test_kb_stage0_golden.py`）と間接入力棚卸し表（`prompt_feature_inventory.md`）を確定コミットする。`KB-0-08` は変更後との比較検証のみを行う。
2. **2 区分管理（H-A）**: Stage 0 項目を「出力不変リファクタ（区分 A）」と「意図的 SSoT 拡充（区分 B）」へ明確に分離する。
   - **区分 A（出力不変リファクタ）**: `G-01`, `G-08`, `G-09`, `G-10`, `G-11`（`KB_JAPAN_EVIDENCE=0` で現行再現）, `G-13`。
   - **区分 B（意図的 SSoT 拡充・30 日前後差分と承認必須）**: `G-02`（42→340）, `G-03`（5 モジュールの `org_match_key` 統一）, `G-04`（米国州 18→50+DC）, `G-05`（国ラベル +8、既存 11 か国は完全一致固定）, `G-06`（地域 19 か国→全 244 か国）, `G-07`（同盟国 5→8）, `G-12`（ATT&CK 実カタログ＋`replaced_by` 旧 ID 受理）。区分 B は `KB-0-08` で 30 日過去データに対する前後差分を計測・承認し、**S/N プロンプトまたは学習済み ML 特徴量に到達する変更は旗ガードで隔離**する。
3. 挙動が大きく変わる新解決経路（`geo_cyber_map` の `org_hq` 配線・`revision_grounding` の `_CJK_RE` 撤去）は Stage 1 の `KB_*` 旗配下へ移す。

| ID | 区分 | 変更対象ファイル | 具体的な変更 | 確認テスト |
|---|---|---|---|---|
| **G-00（H-B 入口関門）** | 基準 | `docs/design/local_kb_world_knowledge/prompt_feature_inventory.md`, `tests/unit/test_kb_stage0_golden.py` | **着手前に基準 `54ffe2d6` で固定**: (1) 主要プロンプト（summary/judgment/eventnews/ach/synthesis）のゴールデン出力スナップショット (2) KB および Stage 0 区分 B が書き換える全列・全関数を読む下流プロンプトと ML 特徴量の全量棚卸し表。 | `uv run pytest tests/unit/test_kb_stage0_golden.py -q` |
| **G-01** | A(不変) | `src/cti/nisc_sectors.py` | `_CANONICAL_TO_NISC` / `_CANONICAL_ALLOWED` から実在しない `"transportation"` を削除、docstring 訂正。 | `test_nisc_sectors.py::test_canonical_keys_exist_in_victim_sectors_yaml` |
| **G-02** | B(拡充) | `src/cti/nisc_sectors.py`, `src/cti/ci_operator_roster.py` | `nisc_sectors.operator_nisc_sector()` を `ci_operator_roster.classify_org()` へ委譲し、旧 42 社を全件包含することをテストで固定した上で `JP_CI_OPERATORS` を廃止（42→340 事業者への拡充差分を `KB-0-08` で確認）。 | `test_nisc_sectors.py::test_roster_supersets_legacy_42_operators` |
| **G-03** | B(拡充) | `src/cti/org_normalizer.py`, `ci_operator_roster.py`, `victim_org_filter.py`, `victim_country_fill.py`, `entity_dedup.py`, `geocoder.py` | `org_normalizer.py` に `NORM_VERSION = "org_match_key:v1"` と共有定数 `SUBSIDIARY_WORDS`（M9: 循環 import 回避）を定義し、既存 5 モジュールの正規化を `org_match_key` に統一（5 モジュールの一致率拡大差分を `KB-0-08` で確認）。**重要（H10）**: `org_match_key()` 本体の変換規則は変えず、既存 `org_identity_pairs` 50,647 組のキー互換性を 100% 保つ。 | `test_org_normalizer.py::test_norm_key_backward_compatible` |
| **G-04** | B(拡充) | `src/cti/admin1_normalizer.py`, `src/cti/ingest_relevance.py` | 47 都道府県を `admin1_normalizer.JP_PREFECTURES` へ一本化し、米国州和訳を 18→50 州 + DC へ補完。 | `test_admin1_normalizer.py`, `test_ingest_relevance.py` |
| **G-05** | B(拡充) | `src/cti/diamond_model.py` | `NATION_LABELS_JA` を `countries.yaml` 由来 `nation_label_ja(iso)` へ置換。**既存 11 か国の表示文字列が完全一致**することをテストで固定し、新規 8 か国がプロンプトへ与える影響を `KB-0-08` で確認（C6）。 | `test_diamond_model.py::test_legacy_11_nation_labels_unchanged` |
| **G-06** | B(拡充) | `config/cti/countries.yaml`, `src/ui/services/overview.py` | `countries.yaml` に `region` を追加し `overview._REGION_MAP` を導出化（既存 19 か国の region 割当が不変であることを固定）。 | `test_overview.py::test_region_map_covers_all_countries_yaml` |
| **G-07** | B(拡充) | `src/ui/services/jp_ci_board.py` | `_ALLY_ISOS` ハードコードを `alliance.allied_nations()` へ置換（5→8 か国、`TW`・`KR` 維持をテスト固定、M11）。 | `test_jp_ci_board.py::test_allied_nations_include_tw_kr` |
| **G-08** | A(不変) | 新 `config/cti/vendors.yaml`, `victim_org_filter.py`, `actor_candidates.py`, `malware_aliases.yaml` | `vendors`・`ai_platforms`・`non_actor_orgs`（3 カテゴリ厳密分離、H7）を `vendors.yaml` へ集約し、各モジュールの現行集合を完全保存して重複定義を撤去。 | `test_victim_org_filter.py`, `test_actor_candidates.py` |
| **G-09** | A(不変) | `src/storage/pg_schema.py`, `src/storage/schema_sql.py` | `geo_cities`・`geo_admin1` の DDL と `name_lower` 索引を正式登録。 | `test_pg_schema.py` |
| **G-10** | A(不変) | `src/cti/geocoder.py` | `Geocoder._resolve_db()` スタブを実装（`geo_cyber_map.py` からの `org_hq` 呼出し自体は Stage 1 旗 `KB_GEO_ORG_HQ` で制御、H1）。 | `test_geocoder.py` |
| **G-11** | A(不変) | 新 `src/cti/japan_evidence.py`, `v8_gate.py`, `revision_grounding.py`, `claim_guard.py`, `config/runtime_flags.yaml` | 4 か所の日本判定を `japan_evidence.py` へ集約し、`KB_JAPAN_EVIDENCE`（既定 `0`）をこの行で同時登録（H-D）。既定 `0` で**現行動作（`_CJK_RE` 含む）を完全再現**し、Stage 1 で `KB_JAPAN_EVIDENCE=1` 時に KB 解決へ切替える（H1）。 | `test_japan_evidence.py::test_flag_off_matches_legacy_behavior` |
| **G-12** | B(拡充) | `src/cti/ioc_extractor.py`, `src/cti/attack_catalog.py` | `is_plausible_technique_id()` で実カタログ照合を優先しつつ、**`replaced_by` を持つ廃止済み旧 ATT&CK ID も受理**する（30 日過去データとの差分を `KB-0-08` で確認、H1）。 | `test_ioc_extractor.py::test_revoked_attack_id_still_accepted` |
| **G-13** | A(不変) | `actor_aliases.translated.yaml`, `file_catalog.py`, 該当 8 モジュール | 廃止済みファイル整理と焼き込み済み旧旗 docstring の訂正。 | `tests/unit/gates/` |
| **G-14（出口比較関門）** | 検証 | `tests/unit/test_kb_stage0_golden.py` | **Stage 0 出口検証**: `KB-0-00` で固定したゴールデンテストを全通過させ、区分 B（`G-02..07, G-12`）の 30 日前後差分レポートを出力して承認を得る。 | `uv run pytest tests/unit/test_kb_stage0_golden.py -q` |

---

## 2. 統一解決層 `src/kb/` の設計

```text
src/kb/
  __init__.py
  models.py        # KBEntity, MergedEntity, KBResolution, CountryOnlyResult, PlaceResolution, ResolutionContext
  normalize.py     # NORM_VERSION, org_match_key / SUBSIDIARY_WORDS 再エクスポート, host/domain 正規化
  collision.py     # homonym_risk (全層適用), 停止語, 短語下限, 現地法人判定, 共有ホスティング除外
  store.py         # Tier A メモリ読込 (60s TTL) + Tier B PG 読取 (to_regclass 60s TTL 自動復帰) + SnapshotKBStore
  nta_store.py     # Tier C Cold SQLite (mode=ro&immutable=1, norm_version & inode 60s TTL 追従, フェイルオープン)
  nvd_ingest.py    # NVD CPE → vendor/product 投入本体 (mitre-actor-sync 末尾から独立 try/except 呼出)
  provenance.py    # article_kb_provenance 書込・KB 前値読出・楽観ロック巻戻し補助
  resolver.py      # KnowledgeResolver (per-field merge, same_entity, related_org, resolve_place, aliases_for)
  fact_card.py     # Stage 2: render_fact_card()
  cli.py           # 運用診断 CLI: python -m src.kb.cli resolve <name> (読取専用・根拠/棄権理由表示)
```

### 2.1 実行面ごとの依存性注入（DI）・ライフサイクル・PG トランザクション安全（H11・H12・M-a・M-b・M-i）
- **純粋関数と境界の分離（既存 10,890 単体テストと完全互換・M-i）**:
  - 下流の純粋関数（`victim_country_fill.infer_victim_country`, `ioc_victim_filter.is_victim_own_host`, `victim_org_filter.is_vendor_noise`, `same_event.victims_conflict`, `claim_grounding.check_grounding`, `stix/objects.victim_org_object`, `ingest_relevance._japan_reason`, `japan_evidence.has_japan_evidence`）は **すべて任意のキーワード専用引数 `kb: KnowledgeResolver | None = None`** を受け取る（`src/cti/*` 側では循環 import 回避のため `if TYPE_CHECKING: from src.kb.resolver import KnowledgeResolver` とする）。未指定時は従来どおり KB なしで動作するため、既存単体テスト・呼び出し元を一切壊さない。
  - **境界 DI 漏れ防止テスト（M-i）**: `kb=None` の渡し忘れを防ぐため、各実行境界（`briefing.py`, `persistence.py`, `filters.py`, `eventnews/runner.py`, `eventnews_merge_job.py`, `geo_cyber_map.py`, `stix/article.py`）が該当 `KB_*` 旗 ON 時に非 `None` の解決器を渡すことを検証する単体テストを `KB-2-02..04` で必須化する。
  - 単体テストではインメモリ `KBStore` を持つ `KnowledgeResolver` を `kb=...` で直接注入でき、PG・SQLite ファイル・ネットワークなしで完結する（`test_network_block.py` 完全適合）。
  - **プロセス境界での取得（`src/kb/resolver.py::get_default_resolver()`）**: 各実行境界がプロセス単位の遅延シングルトン `get_default_resolver()` を取得し、`kb=resolver` を明示的に渡す。
  - **実行面ごとの振る舞い**:
    - `kuebiko`（常駐 FastAPI + APScheduler + `python -m src.main` 子プロセス）: Tier A（メモリ + 60s TTL）＋ Tier B（PG 独立短命読取接続）＋ Tier C（`data/kb/nta_houjin.sqlite` `mode=ro&immutable=1` + スレッドローカル接続 + 60s TTL inode 監視）。
    - `readonly` コンテナ（`READ_ONLY=1`）: Tier A（`local_override` 除外）＋ Tier B（PG 読取のみ）。Tier C 不在時は自動スキップ、`kb.nta_missing` 抑止。
    - ホスト LaunchAgent（`scripts/export_mirror.py` / `export_public_site.py`）: PG `127.0.0.1:5433` 経由で Tier B を読取（`local_override` は公開面・STIX・`ORG_HQ` から明示除外）。
    - 単体テスト（`DATABASE_URL` 未設定またはソケット遮断環境）: `get_default_resolver()` は Tier A のみの軽量フェイルオープン解決器を返す。
- **トランザクション汚染防止・60 秒 TTL 自動復帰（H11・M-b）**: `KBStore` 初期化時および **60 秒 TTL 経過ごと** に独立した短命読取接続で `SELECT to_regclass('public.kb_entities')` と `kb_meta.norm_version == NORM_VERSION` を検査する（SQLite は `sqlite_master`）。不在または版不一致なら `available=False` として以後 60 秒間は SQL を投げずフェイルオープンし（呼び出し元の PG 書き込みトランザクションを絶対に `aborted` にしない）、DDL 適用や再投入が完了すればプロセス再起動なしで 60 秒以内に自動復帰する。同様に `NTAStore` も 60 秒 TTL でファイル `(st_ino, st_mtime_ns)` を確認し、`os.replace()` 後の新ファイルへ自動再接続する。単体テストに「`kb_*` 表そのものが存在しない DB での解決 + 直後の通常クエリ成功」「表作成後の TTL 自動復帰」「SQLite `os.replace()` 後の自動追従」を必須化する。
- **Tier A キャッシュ鮮度**: `jp_ci_operators`（DB `config_store`）の UI 編集をコンテナ再起動なしで反映するため、Tier A メモリキャッシュは `config_store` 版チェック付き **60 秒 TTL** で自動更新する。
- **私的上書き `config/local/kb_overrides.yaml` の完全隔離（H12・M-a）**:
  - `local_override` は **`KBStore` インメモリ辞書にのみ保持**し、PG への書き込み・`pg_dump`・STIX 出力・公開ミラー書き出し・`KBContextCard`（Stage 2）に一切渡さない。
  - **公開ミラー経由の逆流防止（M-a）**: `local_override` 由来の解決結果は、公開ミラーへ転記される `articles` 列（`victim_country_iso`, `victim_sector_canonical`）にも**書き込まない**（`local_override` はローカル専用運用判定: `japan_evidence`, `ingest_relevance`, `org_alias_merge`, `src.kb.cli` のみに適用）。
  - ログ/shadow イベントでは `entity_id` が `local:` で始まる場合 `"local:<redacted>"` へ自動マスクする。
  - `tests/unit/test_kb_local_isolation.py` で「`local_override` エントリが `articles` 補完・`export_mirror`・`export_public_site`・STIX bundle・`KBContextCard`・shadow payload に 1 バイトも現れない」ことを固定する。

### 2.2 コアデータ型と結果型の分離（C2・C3・C4）
```python
@dataclass(frozen=True)
class MergedEntity:
    """項目別優先マージ済みの統合エンティティ (Tier A + Tier B)。"""
    cluster_id: str                           # ソース横断の代表 ID (例 'wd:Q333519')
    entity_ids: tuple[str, ...]               # 統合された全ソース ID (例 ('ci:jp_tepco', 'wd:Q333519'))
    entity_kind: EntityKind
    canonical_name: str
    canonical_name_ja: str | None
    canonical_name_en: str | None
    country_iso: str | None
    sector_canonical: str | None
    nisc_sector: str | None                   # jp_ci_roster のみ設定
    is_critical_infra: bool                   # jp_ci_roster のみ True (sector から推定しない)
    is_systemic_node: bool
    website_hosts: tuple[str, ...]            # 完全ホスト (lg.jp/go.jp 用)
    website_reg_domains: tuple[str, ...]      # 登録ドメイン (一般企業用)
    aliases: tuple[str, ...]                  # JA/EN/略称の和集合
    hq_lat: float | None
    hq_lon: float | None
    field_sources: Mapping[str, str]          # 項目ごとの由来 (例 {'country_iso': 'jp_ci_roster', 'hq_lat': 'wikidata'})

@dataclass(frozen=True)
class KBResolution:
    query: str
    norm_key: str
    kind: Literal["entity", "country_only", "ambiguous", "miss"]
    entity: MergedEntity | None = None        # kind == 'entity' のみ非 None
    country_only_iso: str | None = None       # kind == 'country_only' (Tier C NTA) のみ 'JP'
    matched_via: str = "none"                 # 'domain'|'exact_alias'|'norm_key'|'nta_country_only'|'none'
    confidence: Literal["high", "medium", "low"] = "low"
    corroboration: tuple[str, ...] = ()       # entity high 昇格根拠: 'domain'|'city_match'|'distinctive_name'|'curated' (legal_form は country_only 専用)
    snapshot_id: str = ""
    is_local_subsidiary: bool = False
    subsidiary_country_iso: str | None = None
```

### 2.3 解決アルゴリズムと厳格な誤爆防止（C4・H6・H8）

#### (A) `resolve_org(raw_name, *, ctx=None) -> KBResolution`
1. **現地法人・法人格法域の前処理（H-C）**:
   - `SUBSIDIARY_WORDS`（`日本〜`, `〜ジャパン`, `〜 Japan`, `〜 UK` 等）を検出し `is_local_subsidiary` / `subsidiary_country_iso` を記録する。
   - 原文の法人格接尾辞から法域（`legal_form_jurisdiction`: 例 `株式会社`/`合同会社`/`一般社団法人`/`独立行政法人` → `{'JP'}`, `GmbH`/`AG` → `{'DE','AT','CH'}`, `Inc.`/`LLC` → `{'US','CA', ...}`）を抽出する。`norm_key = org_match_key(raw_name)` を算出。
2. **短語・停止語遮断**: ASCII ≤ 2 文字・仮名 ≤ 2 文字（Tier A 大文字完全一致例外を除く）および統一停止語（`GENERIC_ALIAS_WORDS` ∪ ニュース一般名詞）は `kind="miss"` で即時棄権。
3. **候補収集（Tier A メモリ + Tier B PG を同一 `norm_key` で並列照合し、`cluster_id` ごとに項目別優先マージ）**:
   - **全層 `homonym_risk` ガード（C4）**: `config/cti/kb_homonym_risk.yaml`（例: `中国銀行`, `大和`, `富士`, `朝日`, `日本橋`, `abc`, `delta`, `metro`, `united`, `national bank`, `first bank` 等）に該当する場合、**Tier A ヒットであっても単独採用を禁止**し、文脈裏付け（ドメイン一致・都市/都道府県一致・原文の明確な英語名または法人番号共起）で 1 クラスタに絞れない限り `kind="ambiguous"` で棄権する。
4. **クラスタ数別の判定（全分岐を網羅、C-A・H-C）**:
   - **クラスタ 1 件**:
     - **日本法人格 × 海外候補の現地法人化（H-C）**: `raw_name` が日本の法人格（`株式会社`/`合同会社` 等）を持ち、かつ候補の `country_iso` が `JP` 以外（例: `グーグル合同会社` → `wd:Q95` US）の場合は、**米国本社として返さず `is_local_subsidiary=True, subsidiary_country_iso="JP"` かつ `kind="country_only", country_only_iso="JP", entity=None, confidence="high"` を返す**（`same_entity`・ドメイン除外・業種補完に使わない）。
     - エンティティ `confidence="high"` の昇格条件（以下のいずれか 1 つ以上が必要、**`legal_form` 単独は不可**、C4・H-C）:
       1. `ctx.domains_in_article` が候補の `website_hosts`/`website_reg_domains` と一致 (`corroboration += ('domain',)`),
       2. `ctx.cities_in_article` の一意国が候補の `country_iso` と一致 (`'city_match'`),
       3. Tier A 登録済みかつ `homonym_risk` 非該当 (`'curated'`),
       4. 特徴的多語名（**法人格および `SUBSIDIARY_WORDS` を除去した後の `norm_key` で計測**し、ASCII 2 語以上かつ合計 8 文字以上、または CJK 4 文字以上で一般名詞でない。生文字列で `"Delta Corp."` や `"大和株式会社"` が誤昇格するのを禁止、H-C）かつ `homonym_risk` 非該当 (`'distinctive_name'`)。
     - 上記のいずれも満たさない単独ヒット（例: `"Apex Inc."` のように単一語＋法人格だけで疎な Wikidata に 1 件ヒットした場合）:
       - `legal_form_jurisdiction` が **1 か国に一意（例 `{'JP'}`）かつ候補の `country_iso` と一致する場合に限り**、`kind="country_only", country_only_iso=cand.country_iso, entity=None, confidence="high"` を返してよい（国確認のみ、エンティティ同一性には使わない）。
       - それ以外は **`confidence="medium"`** に留める（自動補完・自動統合には使わない）。
   - **クラスタ 2 件以上**:
     - 文脈裏付け（①ドメイン一致 ②都市/都道府県の一意国一致 ③原文日本語法人格かつ 1 件のみ `JP` ④原文スクリプト一致かつ 1 件のみ該当国）で **1 クラスタに絞れれば `confidence="medium"`** で採用。
     - **絞れないが、全候補クラスタが同一の非 NULL `country_iso` 1 か国に一致する場合（C-A: 例 `府中市`［東京都/広島県］、`伊達市`［北海道/福島県］）**: `kind="country_only", country_only_iso=<一致国>, entity=None, confidence="high"` を返す（`same_entity()` や業種補完には使わない）。
     - 候補の国が割れる、または `NULL` を含む場合は必ず `kind="ambiguous"` で棄権。
5. **Tier C（Cold NTA SQLite、`KB_NTA_FALLBACK=1` 時のみ、C4・M-d）**:
   - 起動条件（AND 条件）:
     1. Tier A/B で `kind="miss"`（**既知の海外エンティティがカタカナ/英字でヒット済みの場合は絶対に入らない** — `グーグル` / `インテル` 等の誤 JP 化を構造的に遮断）、
     2. かつ以下のいずれかを満たす（`feed_is_jp_domestic` 単独は不可）:
        - **原文に日本の法人格（`株式会社`/`合同会社`/`一般社団法人`/`独立行政法人` 等）がある**、または
        - **記事中に解決された日本の都道府県コードが `nta_norm_index.pref_codes` と交差する（M-d）**（無関係な東京デイトラインで未知の外資企業が JP 化するのを防止）。
   - `nta_norm_index` に一致すれば `kind="country_only", country_only_iso="JP", entity=None, confidence="high"` を返す（`same_entity()` や業種補完には使えない）。
6. **現地法人ルール**: `is_local_subsidiary=True` かつ `subsidiary_country_iso` 判明時は、返却する実効 `country_iso` を `subsidiary_country_iso` に置換する（親会社の国で上書きしない）。

#### (B) `same_entity(a, b)` と `related_org(a, b)` の厳格分離（C3）
- **`same_entity(a, b, *, ctx=None) -> tuple[bool, str]`**:
  - `res_a`・`res_b` がともに `kind="entity"` かつ `confidence="high"` で、`res_a.entity.cluster_id == res_b.entity.cluster_id` のときのみ `(True, "same_cluster")` を返す。
  - `country_only`（NTA）や `medium`/`ambiguous` は必ず `(False, ...)`。
  - **既存 `org_identity_pairs`（50,647 組）との優先規則（H10）**: KB `same_entity=True` は確定事実として優先し、初回投入時に既存 `org_identity_pairs` 全 50,647 組と KB の一致/矛盾を自動監査（無料整合検査）して矛盾組をレビューする。
- **`related_org(a, b, *, ctx=None) -> tuple[bool, str]`**:
  - `res_a`・`res_b` がともに `kind="entity"` かつ `confidence="high"` で、`kb_relations` 上の `subsidiary_of`（1 ホップ直接親子のみ、推移閉包禁止）または `renamed_to` で結ばれるときのみ `(True, rel_type)` を返す。

#### (C) `resolve_place(name, *, country_iso=None, article_countries=()) -> PlaceResolution`（H8）
- `name` が `config/cti/countries.yaml` の任意の国名/別名に一致する場合（例: `Georgia`）は **都市・州名逆引きを禁止（棄権）**。
- `country_iso` 未指定での逆引き（`city -> country` / `admin1 -> country`）は、① `geo_cities` / `geo_admin1` 上で 1 国一意 ② 記事中 `article_countries` に別国が明示されていない ③ 人口 10 万以上または日本市区町村/都道府県、のすべてを満たす場合のみ `confidence="high"` とし、曖昧な地名（`London`, `Paris`, `Springfield`, `Victoria` 等）は必ず棄権する。

---

## 3. Stage 1: 下流消費者 10 経路の接続仕様・由来記録・戻し方（束 `KB-2`〜`KB-3`）

### 3.1 書き込み由来と巻き戻し契約（C5・H-E）
- 「旗を 0 に戻す = 新規適用を止める」と明記する。過去の DB 書き込みを安全に戻せるよう、書き込みを伴う消費者には以下を必須化する：
  - `articles` へ補完書き出しする消費者（#1 被害国・#2 業種）は、**必ず永続表 `article_kb_provenance`（`shadow_events` 代替不可、purge なし）** に `consumer, field, prev_value, new_value, value_source, kb_rule, snapshot_id, applied_at` を記録する（`local_override` 由来は書き込まない、M-a）。
  - `scripts/kb/revert_consumer.py --consumer <name> --since <ISO> [--apply]` は **楽観ロック（`WHERE <field> = provenance.new_value`）** 付きで `prev_value` へ復元し、`reverted_at` を打刻する（後から人手編集や再処理で上書きされた行は変更せずスキップ件数として報告する）。昇格前に単体テストで検証する。
  - フィルタ系消費者（#5 ドメイン除外・#6 ベンダー除外）は削除せず `shadow_events` に除外対象を記録して監査可能にし、必要に応じて再取込可能にする。

### 3.2 下流 10 経路の厳密仕様
| # | 消費者 | 旗（`runtime_flags.yaml`） | 厳密ルールと安全ガード | 巻き戻し / 影響範囲 |
|---|---|---|---|---|
| **1** | `victim_country_fill.py` | `KB_VICTIM_COUNTRY_FILL` (`0\|shadow\|1`) | 既存 5 ルール未ヒット時かつ **`briefing.py` の `should_drop_victim_country`（L1003）が発火していない `breaking` サイバー記事（`FILL_CATEGORIES`）に限り**、記事の `victim_orgs` を解決し、`high`（または `country_only`）の解決結果が 1 件以上あり異国衝突 0 のときのみ補完（`strict_all` vs `resolved_unanimous` は `KB-V02` で事前固定）。`victim_city` 逆引きは `resolve_place` の `high` のみ。`_has_foreign_nation`・`_SUBSIDIARY_WORDS` ガード維持。 | `revert_consumer.py --consumer victim_country` |
| **2** | `briefing.py` + `nisc_sectors.py` | `KB_VICTIM_SECTOR_FILL` (`0\|shadow\|1`) | `victim_sector_canonical` が `None`/`uncategorized` 時、`victim_orgs` の `high` 解決で非 NULL `sector_canonical` が全員一致するときのみ補完。`is_critical_infra` は `jp_ci_roster` 由来のみ。 | `revert_consumer.py --consumer victim_sector` |
| **3** | `japan_evidence.py` → V11 / `v8_gate` / `revision_grounding` / `claim_guard` | `KB_JAPAN_EVIDENCE` (`0\|shadow\|1`) | `is_japan_entity(org)`（`high` または `country_only='JP'`）+ `resolve_place(city)=='JP'` + `victim_country_iso=='JP'` を統合。`KB_JAPAN_EVIDENCE=1` 時に `revision_grounding` の旧 `_CJK_RE` 推定を置換。 | 旗 `0` で新規適用停止 |
| **4** | `same_event.py` / `dedup_v2.py` / `org_identity.py` / `identity/focus.py` | `KB_ORG_ALIAS_MERGE` (`0\|shadow\|1`) | **`same_entity()` のみ** `AliasMap` と `victims_conflict` へ注入（推移統合の安全保証、C3）。**`related_org()`（1 ホップ親子/改称）は `AliasMap` に絶対入れず**、AN-20 拒否判定でハード拒否を「未確定（GPU `org_identity` プローブへ委譲）」へ緩和するのみ。 | 旗 `0` で新規停止（誤統合時は `eventnews_merge_undo.py` 経由のみ） |
| **5** | `ioc_victim_filter.py` | `KB_VICTIM_DOMAIN_FILTER` (`0\|shadow\|1`) | `resolve_org` (`high`) のドメインと照合。**`lg.jp`/`go.jp`/`gov.*`/`ac.jp`/`edu` は `full_host` 完全一致のみ**、`is_shared_host=1` は絶対除外、さらに **記事文脈で攻撃者/悪性インフラ（C2/phishing/hosted on 等）と明示された指標は除外しない**（H6）。 | 旗 `0` で新規停止 |
| **6** | `victim_org_filter.py` | `KB_VENDOR_NOISE_FILTER` (`0\|shadow\|1`) | `category not in {breach, incident}` かつ **その記事自身が抽出済みの CVE (`nvd_client.get_affected`) または `affected_product` の提供元ベンダーと `same_entity` 一致する場合のみ** `victim_org` から除去（NVD に 2 件以上あるだけで一律除去しない、H7）。`breach`/`incident` 保護絶対維持。 | 旗 `0` で新規停止 |
| **7** | `claim_grounding.py` / `entity_grounding.py` / `title_translation.py` | `KB_GROUNDING_ALIASES` (`0\|shadow\|1`) | `resolve_org` (`high`) の `aliases` 和集合により、漢字/略称↔英字の同値性のみ許容（`related_org` 親子は別名扱いにしない）。 | 旗 `0` で新規停止 |
| **8** | `ingest_relevance.py` | `KB_INGEST_JP_HINT` (`0\|shadow\|1`) | 英語フィード見出しに `jp_ci_roster` または高信頼 JP 企業（`homonym_risk` 外）が含まれる場合のみ取り込み安全網で救済。 | 旗 `0` で新規停止 |
| **9** | `geo_cyber_map.py` + `geocoder.py` | `KB_GEO_ORG_HQ` (`0\|shadow\|1`) | `sub_country_points` で `city`/`admin1` 未ヒット時に `kb_entities` (`hq_lat, hq_lon`, `confidence="high"`) を `precision="org_hq"` で表示。`local:` 由来は除外。 | 旗 `0` で即時表示復帰 |
| **10** | `src/cti/stix/objects.py` | `KB_STIX_CANONICAL_ORG` (`0\|shadow\|1`) | `resolve_org` (`high`, `source != 'local_override'`) で同一 `cluster_id` を同一 STIX `identity` UUIDv5 へ統合し、`external_references` に公開 Wikidata QID のみ記載。**ID 安定性テスト（`KB-V06b`）通過後のみ有効化**。 | 旗 `0` で従来 UUID へ復帰 |

### 3.3 間接入力影響の管理・S/N プロンプト既定隔離・M1 旗登録・前方適用方針（C6・H-G）
- `KB-0-00` で固定した `prompt_feature_inventory.md` で、`victim_country_iso`・`victim_sector_canonical`・`victim_org`・`AliasMap` を読む全プロンプトと全 ML 特徴量（`pair_features`・`detect_features`・`deep_dive_features`）を一覧化する。
- **S/N プロンプトへの既定隔離と昇格条件（H-G）**: `KB-V06c`（GPU 0）ではプロンプト文字列差分と ML スコア分布は測れるが、S/N モデルの出力変化自体は測れない。よって、① `victim_country_iso` / `victim_sector_canonical` は **既定で S/N プロンプト構築時に `article_kb_provenance.prev_value`（KB 前値）を渡し**、② `victim_org` フィルタや `AliasMap` 変更を含め **`KB-V06c` で S/N プロンプト入力を依然として変化させる旗は、step ごとの GPU ON/OFF 再生（`KB-2-06`）に合格するまで本番昇格（`KB-3-01`）を保留する**。
- Stage 1 昇格前に、**直近 30 日（`2026-11-29〜2026-12-29`）上で合格した全 `KB_*` 旗を同時 ON にした統合オフライン再生（`KB-V06c`）** を実施し、下流 ML スコア分布（`pair_model` same 率・`detect_model` 日次選抜件数）とプロンプト差分のドリフトが事前登録範囲内であることを確認する（乖離が出る ML 経路は次期再学習まで KB 前値を参照する）。さらに本番昇格前スモークテスト（`KB-2-07`）で NFR-04 レイテンシ・欠損表フェイルオープン・並列アクセスを実測する。
- 全 11 本の `KB_*` 旗は M1 契約（`test_pending_flags_declare_evidence_and_judge`）に従い、**最初に読み込む作業行で** `config/runtime_flags.yaml` へ `evidence_source`・`judge_cmd`・`decide_by`・`doc` を登録し、`scripts/gen_compose_env.py` で同期する。
- **過去記事の扱い**: 旗有効化は新規記事への前方適用のみとし、既存記事の一括バックフィルは自動実行しない（必要なら別承認 `--apply` スクリプト）。

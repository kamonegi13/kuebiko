# ローカル KB（世界知識基盤）設計 — 入口

> 状態: 設計確定版（2026-12-29 作成・Claude Opus Round-1 & Round-2 敵対的レビュー全件反映済、基準 `main` `54ffe2d6`）。
> 本設計は `docs/open_decisions.md` 末尾の次期設計テーマ「世界知識の扱い: ローカル KB による決定論的エンティティ解決と LLM 入力への事実注入・下流ゲート連携」を、現行 kuebiko の全体構成・SSoT・自動関門と矛盾なく融合させるための仕様一式である。

## 目的（3 行要約）
1. 散在・重複している既存の辞書・正規化・地理テーブル（`geo_orgs` 23.4 万件、`geo_cities` 339k、`geo_admin1`、`ci_operator_roster`、`nvd_cache`、`countries.yaml`、`victim_sectors.yaml` 等）の「チグハグ」を、**Stage 0（出力不変リファクタと、30 日差分確認つきの意図的 SSoT 拡充の 2 区分）** で 1 つの整合した土台へ整理する。
2. オフライン一次データ（拡張 Wikidata + NVD CPE + 国税庁法人番号［`--fetch` 自動取得対応、国の機関・自治体約 2,000 件を PG へ、民間全法人は冷 SQLite 集計索引へ］+ GeoNames）を 3 層ストレージ＋ソース横断クラスタ統合（`reconcile_clusters.py`）で融合し、項目別優先マージと厳格な棄権規則を備えた決定論的解決層（**Stage 1**）を構築する。検証は 7 日 shadow 待ちを置かず、**設計期間（11-29〜12-29）と完全分離した過去 30 日ホールドアウト（`2026-10-30〜2026-11-28`）による即時オフライン再生（`KB-V01..V06b`）＋直近 30 日統合ドリフト検証（`KB-V06c`）** で合否判定し、合格経路から本番有効化する。
3. LLM 入力への **最小事実カード（`KBContextCard`）注入（Stage 2）** は再学習必須と決め打ちせず、まず **現行 S/N モデルに対するパイロット再生（`KB-V07p` / `KB-V08p`、棄却または本実験進行のみ判定）→ 独立新規標本による採用本実験（`KB-V07m` / `KB-V08m`）** を実測し、合格すれば現行モデルのまま導入、不合格の場合のみ実測根拠をもって次期 SFT 再学習へ送る（`ARTICLE_SUMMARY` への適用は言及抽出器を別途設計するまで暫定保留）。

## 文書構成（読む順）

| 順 | ファイル | 役割 |
|---|---|---|
| 1 | [01_requirements.md](01_requirements.md) | 実測ベースライン（2026-12-29 本番 DB）・13 件の既存チグハグ・機能要件・非機能要件・対象外 |
| 2 | [02_architecture.md](02_architecture.md) | 全体構成・既存 SSoT との融合方針・3 層ストレージ（Tier A メモリ専用・Tier B PG・Tier C 冷 SQLite）・項目別マージ・Stage 0/1/2 構成 |
| 3 | [03_detail_schema_and_ingest.md](03_detail_schema_and_ingest.md) | PG/SQLite スキーマ DDL（`kb_entities`/`kb_aliases`/`kb_entity_domains`/`kb_relations`/`kb_snapshots`/`kb_meta`/`article_kb_provenance`）・外部一次データ仕様（NTA `--fetch` 自動取得含む）・QID ラベル検証・多値属性規則・ライセンス・`data_registry.yaml` 登録 |
| 4 | [04_detail_resolver_and_stage1.md](04_detail_resolver_and_stage1.md) | Stage 0（基準固定＋出力不変/意図的拡充の 2 区分）・`src/kb/` API（`same_entity` / `related_org` 分離・`country_only` 結果・`legal_form` 法域制限・`homonym_risk`・PG 60s TTL 自動復帰）・Stage 1 全 10 消費者接続・S/N プロンプト前値隔離・楽観ロック戻しスクリプト仕様 |
| 5 | [05_detail_stage2_sft_and_eval.md](05_detail_stage2_sft_and_eval.md) | Stage 2 最小事実カード仕様・現行モデル パイロット（`KB-V07p`/`KB-V08p`）→ 独立採用本実験（`KB-V07m`/`KB-V08m`）→ 不合格時のみ次期 SFT 3 腕評価・ホールドアウト `10-30〜11-28` 即時オフライン検証計画（`KB-V01..KB-V08`） |
| 6 | [06_worklist.md](06_worklist.md) | 束 `KB-0`〜`KB-4` の作業一覧・依存関係・検証コマンド・承認印・戻し方 |

## 設計を貫く絶対制約（AGENTS.md §4・§7・§12 準拠）
- **実行時ネットワーク通信ゼロ**: 記事処理・解決時はローカル DB / ローカル SQLite のみ参照（外部 API 問い合わせ・個別被害名の外部送信を一切行わない）。
- **公開リポジトリ衛生・私的上書き非漏えい（MIT）**: 運用者固有の上書き `config/local/kb_overrides.yaml` は **インメモリ専用（PG へ書き込まない・`pg_dump` に入れない・公開面/STIX に出さない・ログの `local:` ID はマスク）**。組織ごとの技術/製品露出台帳は持たない。
- **ディスク・バックアップ予算保護（HO-02）**: PG 内 `kb_*` と `pg_dump -Fc` の増分を実測で管理し、国税庁法人番号は PG 外の圧縮集計 SQLite（`data/kb/nta_houjin.sqlite`、約 150〜250 MB、`pg_dump` 対象外）へ分離する。
- **Stage 1 の間接入力影響の管理**: テンプレート不変だけでなく、KB が埋めた列を読む下流プロンプトおよび ML 特徴量（`pair_model`/`detect_model`）を全量棚卸しし、未再学習の経路は KB 前値を渡すか事前登録再生で影響上限を検証する。
- **中国系 LLM / Embedding 不使用**: KB 構築・解決・評価のすべてで中国系モデルを使用しない。

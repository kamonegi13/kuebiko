# 06. 作業一覧（Worklist）— ローカル KB（世界知識基盤）

> 使い方: `coherence_1227/05_worklist.md` と同じ規約に従う。前提の行が済んでいない行は始めない。1 行 = コミット 1 つ、または承認つき操作 1 回。
> 記号: `D` = 本番配備 (`scripts/deploy_app.sh`), `W` = DB 書き込み/移行, `F` = 旗/設定変更, `G` = GPU 使用, `O` = 盲検/目視確認。

---

## 束 KB-0 — Stage 0: 既存 13 件の「チグハグ」解消（**100% 出力不変**・GPU 0）

- [ ] KB-0-01 〔G-01, G-02〕`nisc_sectors.py` の死んだ `"transportation"` 削除と `JP_CI_OPERATORS` の `ci_operator_roster` 委譲一本化（旧 42 社包含テスト固定） ／ ファイル: `src/cti/nisc_sectors.py`, `src/cti/ci_operator_roster.py`, `tests/unit/test_nisc_sectors.py` ／ 確認: `uv run pytest tests/unit/test_nisc_sectors.py tests/unit/test_ci_operator_roster.py -q` ／ 印: —
- [ ] KB-0-02 〔G-03〕`org_normalizer.py` に `NORM_VERSION = "org_match_key:v1"` と共有 `SUBSIDIARY_WORDS`（循環 import 回避）を定義し、既存 5 モジュールの正規化を統一（`org_match_key` 互換性維持、`org_identity_pairs` 50,647 組を壊さない） ／ ファイル: `src/cti/org_normalizer.py`, `ci_operator_roster.py`, `victim_org_filter.py`, `victim_country_fill.py`, `entity_dedup.py`, `geocoder.py` ／ 確認: `uv run pytest tests/unit/test_org_normalizer.py tests/unit/test_victim_org_filter.py tests/unit/test_victim_country_fill.py -q` ／ 印: —
- [ ] KB-0-03 〔G-04, G-05, G-06, G-07〕47 都道府県・全 50 米国州を `admin1_normalizer.py` へ集約、`countries.yaml` へ `region` 追加、`diamond_model.NATION_LABELS_JA`（既存 11 か国文字一致固定）・`overview._REGION_MAP`・`jp_ci_board._ALLY_ISOS`（TW/KR 含む 8 か国固定）を SSoT へ置換 ／ ファイル: `config/cti/countries.yaml`, `src/cti/admin1_normalizer.py`, `src/cti/ingest_relevance.py`, `src/cti/diamond_model.py`, `src/ui/services/overview.py`, `src/ui/services/jp_ci_board.py` ／ 確認: `uv run pytest tests/unit/test_admin1_normalizer.py tests/unit/test_diamond_model.py tests/unit/test_overview.py tests/unit/test_jp_ci_board.py -q` ／ 印: —
- [ ] KB-0-04 〔G-08〕`config/cti/vendors.yaml`（`vendors` / `ai_platforms` / `non_actor_orgs` 3 区分厳密分離）を新設し `file_catalog.py` へ登録、3 か所重複を統一 ／ ファイル: `config/cti/vendors.yaml`, `src/ui/services/file_catalog.py`, `src/cti/victim_org_filter.py`, `src/cti/actor_candidates.py`, `config/cti/malware_aliases.yaml` ／ 確認: `uv run pytest tests/unit/test_victim_org_filter.py tests/unit/test_actor_candidates.py tests/unit/test_malware_normalizer.py tests/unit/test_file_catalog.py -q` ／ 印: —
- [ ] KB-0-05 〔G-09, G-10〕`geo_cities` / `geo_admin1` の DDL と `name_lower` 索引を `pg_schema.py` / `schema_sql.py` へ正式登録、`Geocoder._resolve_db()` 実装（`geo_cyber_map` 呼出は Stage 1 旗まで未変更） ／ ファイル: `src/storage/pg_schema.py`, `src/storage/schema_sql.py`, `src/cti/geocoder.py` ／ 確認: `uv run pytest tests/unit/test_geocoder.py tests/unit/test_pg_schema.py -q` ／ 印: —
- [ ] KB-0-06 〔G-11〕共通 `src/cti/japan_evidence.py` を新設し 4 か所を集約（`KB_JAPAN_EVIDENCE=0` 既定で現行 `_CJK_RE` 動作を完全再現・出力不変） ／ ファイル: `src/cti/japan_evidence.py`, `src/eventnews/v8_gate.py`, `src/assessment/revision_grounding.py`, `src/assessment/claim_guard.py`, `tests/unit/test_japan_evidence.py` ／ 確認: `uv run pytest tests/unit/test_japan_evidence.py tests/unit/test_v8_gate.py tests/unit/test_revision_grounding.py -q` ／ 印: —
- [ ] KB-0-07 〔G-12, G-13〕`ioc_extractor.is_plausible_technique_id()` の ATT&CK 実カタログ優先照合（`replaced_by` 旧 ID も受理）、`actor_aliases.translated.yaml` 整理、旧旗 docstring 訂正 ／ ファイル: `src/cti/ioc_extractor.py`, `src/cti/attack_catalog.py`, 該当 docstring ／ 確認: `uv run pytest tests/unit/test_ioc_extractor.py tests/unit/gates/ -q` ／ 印: —
- [ ] KB-0-08 〔G-14 出口関門 (C6)〕主要プロンプトのゴールデン出力テスト（`test_kb_stage0_golden.py`）と、KB 書き換え列を読む全プロンプト・全 ML 特徴量の棚卸し表（`docs/design/local_kb_world_knowledge/prompt_feature_inventory.md`）を作成 ／ 確認: ゴールデンテスト緑・棚卸し表の網羅性確認 ／ 印: —
- [ ] KB-0-09 〔束 KB-0 配備〕全テスト・mypy・pre-push 確認のうえ `scripts/deploy_app.sh` で配備 ／ 確認: `health-status` 正常・`geo_cities`/`geo_admin1` 索引作成確認 ／ 印: D ／ 前提: KB-0-08

---

## 束 KB-1 — Stage 1a: ローカル KB スキーマ・スナップショット・オフライン取込・統一解決器（GPU 0）

- [ ] KB-1-01 〔スキーマ・スナップショット・台帳・監視〕`kb_entities`・`kb_aliases`（3 列 PK）・`kb_entity_domains`・`kb_relations`・`kb_meta`（`norm_version` 付）・`kb_snapshots`・`article_kb_provenance` の DDL を `pg_schema.py` / `schema_sql.py` へ追加し、`config/data_registry.yaml`（`purpose: prod`, `disposition: keep` 等厳密スキーマ準拠）・`file_catalog.py`（新規 3 YAML）・M3 所見 `Monitor(name="kb_health", ...)`（`kb.stale`・`kb.empty`・`kb.nta_missing`［readonly 抑止］）を登録 ／ 確認: `uv run pytest tests/unit/test_data_registry.py tests/unit/test_findings.py tests/unit/test_file_catalog.py -q` ／ 印: — ／ 前提: KB-0-09
- [ ] KB-1-02 〔Wikidata 業種写像・QID ラベル検証・分割取込・Curated リンク生成〕ライブ英語ラベル検証済みの `config/cti/kb_wikidata_sector_map.yaml`（`qid, expected_label_en, canonical`）・`config/cti/kb_homonym_risk.yaml` と `scripts/kb/ingest_wikidata.py`（属性別分割クエリ・ライブ QID ラベルアサーション・多値 P17/P452/P749/P856/P1366 規則・型別 90% 下限＋最小絶対件数ガード・原子入替・スナップショット記録）、および `jp_ci_operators` ↔ `wd:*` 紐づけ候補抽出スクリプト `scripts/kb/build_curated_links.py` → `config/cti/kb_curated_links.yaml` を実装 ／ 確認: dry-run で全 QID ラベル一致 & 件数検証 + 単体テスト緑 ／ 印: —
- [ ] KB-1-03 〔NVD ベンダー/製品取込 & 既存週次ステップ統合〕`scripts/kb/ingest_nvd_products.py`（`n/a`/`unknown`/個人名除外、`vendor:<key>`/`prod:<v>:<p>` 統一 ID、`non_actor_orgs` 非混入）を実装し、新規 APScheduler ジョブを増やさず既存 `mitre-actor-sync` 末尾の軽量ステップ（< 1s・通信ゼロ）として統合 ／ 確認: dry-run 検証 + 単体テスト緑 ／ 印: —
- [ ] KB-1-04 〔Cold NTA 集計 SQLite + 国の機関/自治体 PG 昇格〕`scripts/kb/ingest_nta_houjin.py --zip <zenkoku_all.zip> [--apply]`（民間法人を `nta_norm_index` 集計型 `WITHOUT ROWID`・`norm_version` 記録・原子 `os.replace`、国の機関 `101`・地方公共団体 `201` 約 2,000 件を PG `kb_entities` `source='nta_gov'` へ投入）と `src/kb/nta_store.py`（`mode=ro&immutable=1`・スレッド安全・不在時フェイルオープン）を実装 ／ 確認: ミニ CSV で作成・照会・版不一致拒否・不在時フェイルオープン確認 ／ 印: —
- [ ] KB-1-05 〔統一解決器 `src/kb/`・DI 境界・巻き戻し基盤・診断 CLI〕`src/kb/{models,normalize,collision,store,resolver,cli}.py`（`get_default_resolver()`＋純粋関数向け `kb: KnowledgeResolver | None = None` 注入契約・Tier A メモリ専用＋60s TTL 版同期・`local:` 非漏えい隔離・`to_regclass` PG トランザクション安全・`entity_kind` 衝突分離・Python 側決定的ソート・項目別優先マージ・`homonym_risk` 全層適用・`high` 裏付け要件・`same_entity` / `related_org` 分離・`country_only`・`resolve_place` 国名衝突遮断・診断 CLI `python -m src.kb.cli resolve`）および `scripts/kb/revert_consumer.py` を実装 ／ 確認: `uv run mypy src/kb/ tests/unit/test_kb_*.py && uv run pytest tests/unit/test_kb_*.py -q`（表不在テスト・`local:` 非漏えいテスト・SQLite/PG ソート一致・revert テスト含む） ／ 印: —
- [ ] KB-1-06 〔初回データ投入 & 実サイズ・矛盾監査〕本番 PG へ `ingest_wikidata --apply`・`ingest_nvd_products --apply` を投入し、任意で `ingest_nta_houjin` を `data/kb/nta_houjin.sqlite` へ構築。① PG `kb_*` 実サイズと `pg_dump -Fc` 増分計測 ② 既存 `org_identity_pairs` 50,647 組との無料全件整合突合 ③ 旧 `geo_orgs` との名称単位カバレッジ差分計測を実施 ／ 確認: PG 純増 `<= 120 MB`、NTA SQLite `<= 300 MB`、`kb_snapshots` 初版記録、プローブ 20 社一致 ／ 印: W ／ 前提: KB-1-05
- [ ] KB-1-07 〔KB-V01 事前登録 & 評価〕`docs/replay_prereg/kb_v01_resolver.md` をコミットし、Tier A/B 発火 120 件＋Tier C NTA 発火 60 件（別枠）＋曖昧 40 件＋実 `victim_city` 60 件で二重盲検＋人手監査（割れ全件＋一致 10%）を実施 ／ 確認: `report.json` 全線合格 ／ 印: O ／ 前提: KB-1-06

---

## 束 KB-2 — Stage 1b: 下流 10 経路への shadow 配線とオフライン検証（GPU 0）

- [ ] KB-2-01 〔旗 & shadow & fill_rate 登録〕`KB_NTA_FALLBACK` および下流 10 旗（すべて既定 `shadow` または `0`）を `config/runtime_flags.yaml`・`gen_compose_env.py`・`shadow_event_sink.py`・`fill_rate_audit.py`（`kb_victim_org_resolve_rate`）へ登録 ／ 確認: `uv run pytest tests/unit/test_runtime_flags*.py tests/unit/test_shadow_event_sink.py tests/unit/test_fill_rate_audit.py -q` ／ 印: F ／ 前提: KB-1-07
- [ ] KB-2-02 〔被害国・業種・日本根拠の配線〕消費者 #1（由来記録＋`revert_consumer` 対応）・#2（由来記録＋`revert_consumer` 対応）・#3（`japan_evidence` → V11/`v8_gate`/`revision_grounding`/`claim_guard`）を実装（既定 `shadow`） ／ 確認: 単体テスト緑、既定 `0` でバイト不変 ／ 印: —
- [ ] KB-2-03 〔別名統合・ノイズ除去・根拠照合の配線〕消費者 #4（`same_entity` のみ `AliasMap`、`related_org` は AN-20 拒否緩和のみ）・#5（`full_host` 厳格一致・共有ホスティング除外・悪性文脈保護）・#6（記事内 CVE/製品ベンダー限定）・#7（`claim_grounding`/`entity_grounding`/`title_translation`）を実装（既定 `shadow`） ／ 確認: 単体テスト緑 ／ 印: —
- [ ] KB-2-04 〔収集安全網・脅威地図・STIX の配線〕消費者 #8（`ingest_relevance`）・#9（`geo_cyber_map`/`geocoder` → `kb_entities`、`local:` 非出力）・#10（`stix/objects.py`、STIX validator 適合・`local:` 非出力）を実装（既定 `shadow`） ／ 確認: 単体テスト + `test_stix_exporter.py` + `test_kb_local_isolation.py` 緑 ／ 印: —
- [ ] KB-2-05 〔KB-V02〜KB-V06c 事前登録 & 過去 30 日即時オフライン評価（7 日 shadow 待ち不要）〕各経路の事前登録をコミットし、本番 DB に蓄積済みの直近 30 日データ（`articles`・`triage_rejections`・`event_merge_vetoes`・`org_identity_pairs`）で `KB-V02`・`KB-V03`（新規 80 件＋旧 V11 参考）・`KB-V04`（拒否解除 100 組＋新規統合 60 組）・`KB-V05`・`KB-V06`（地図/収集/STIX 安定性 `KB-V06b`）および **全合格旗同時 ON 統合再生（`KB-V06c` — 相互作用＋ML ドリフト確認）** を即時実施 ／ 確認: 全 `report.json` に合否記録・人手監査済 ／ 印: O ／ 前提: KB-2-04

---

## 束 KB-3 — Stage 1c: 合格経路の即時本番有効化と旧 `geo_orgs` 退役（GPU 0）

- [ ] KB-3-01 〔合格旗の有効化 & 配備〕`KB-V02`〜`KB-V06c` で合格した経路の既定値を `1`（`final`）へ昇格し（`coherence_1227` の 12/31 観測と交絡する旗のみ 12/31 締めと同時に ON）、不合格経路はコードと旗を削除。`docs/changelog_flags.md` 更新のうえ `scripts/deploy_app.sh` 配備 ／ 確認: `uv run pytest tests/unit && uv run mypy src/ tests/`、`health-status` 緑 ／ 印: F D ／ 前提: KB-2-05
- [ ] KB-3-02 〔配備後 7 日監視〕有効化後の `fill_rate_audit`・`alert`/`japan_watch` 件数・`kb_*` 所見・下流 ML 選抜件数を確認し記録 ／ 確認: 誤発火 0・充足率向上を確認 ／ 印: O
- [ ] KB-3-03 〔旧 `geo_orgs` 退役〕`Geocoder.org()` 移行後 2 週間安定および `KB-1-06` の名称単位カバレッジ差分合格を確認し、旧 `geo_orgs` 表をダンプ後 DROP、`scripts/ingest_wikidata_orgs.py` と `data_registry.yaml` 行を削除（AGENTS.md §7 置き換え完了 10 項目） ／ 確認: `git grep geo_orgs src tests scripts config` が 0 件 ／ 印: W D ／ 前提: KB-3-02

---

## 束 KB-4 — Stage 2: 最小事実カード (`KBContextCard`)（現行モデル実測 → 結果で即導入 or 次期 SFT）

- [ ] KB-4-01 〔事実カード実装〕`src/kb/fact_card.py::render_fact_card()`（`<= 300` 字・最大 5 件・単一決定的ソート鍵・高信頼公開事実のみ・`local:` 非出力）と旗 `KB_PROMPT_FACT_CARD_STEPS`（既定 空）を実装 ／ ファイル: `src/kb/fact_card.py`, `tests/unit/test_kb_fact_card.py`, `config/runtime_flags.yaml` ／ 確認: 決定的・300 字超過なし・空解決時空文字をテスト固定 ／ 印: — ／ 前提: KB-1-05
- [ ] KB-4-02 〔KB-V07p / KB-V08p 現行モデル パイロット再生（再学習要否の実測判定）〕事前登録をコミットし、使い捨て読取専用コンテナ（空き時間）で現行 S 枠（`KB-V07p` 各 60 件）および現行 N 枠（`KB-V08p` 30+30 対）に `KBContextCard` を差し込んで A/B 比較 ／ 確認: 合格 step は再学習なしで `KB-4-05` へ即昇格可、不合格 step は実測根拠つきで `KB-4-03`（次期 SFT）へ送る ／ 印: G O ／ 前提: KB-4-01
- [ ] KB-4-03 〔次期 SFT 教師生成への組込み（`KB-V07p`/`V08p` 不合格 step のみ）〕不変スナップショット `snapshot_id` を凍結し、次期 SFT 教師生成から本番同一 `render_fact_card()` を呼ぶ（空カード ≥ 30%・本文優先反例 5〜10%・無関係混入 5〜10%、**KB 補完列を正解ラベルにしない**）。`scripts/check_prompt_parity.py` 登録 ／ 確認: `check_prompt_parity.py` 0 件違反・`sft_manifest.json` に `snapshot_id` 固定 ／ 印: —
- [ ] KB-4-04 〔KB-V07 / KB-V08 3 腕本評価（`KB-4-03` 実施時のみ）〕次期 S/N モデル学習後、**(A) 現行本番 (B) 次期カードなし (C) 次期カードあり** の 3 腕比較を実施 ／ 確認: (C) が (A)(B) 双方を有意改善 + 反例本文優先 `>= 90%` + 幻覚純増 0 ／ 印: G O ／ 前提: KB-4-03
- [ ] KB-4-05 〔Stage 2 本番切替〕`KB-V07p`/`V08p`（現行モデル）または `KB-V07`/`V08`（次期 SFT）に合格した step のみ `KB_PROMPT_FACT_CARD_STEPS` に設定して本番配備 ／ 確認: 配備後 1 週間監視緑 ／ 印: F D

# AGENTS.md — kuebiko

このファイルは、このリポジトリで作業する**すべてのエージェント (Antigravity・Claude Code ほか) の最上位ガイド**です。**変更を加える前に必ず読み、矛盾する指示があった場合はこのファイルを優先**してください。

> **旧 CLAUDE.md** (2026-12-19 移行)。他文書・コードコメントの「CLAUDE.md §N」は本書の §N を指す。
> 変更ログは [docs/changelog_flags.md](docs/changelog_flags.md)、LLM 割当履歴は [docs/llm_stack_history.md](docs/llm_stack_history.md)、再構成前の旧全文は [docs/history/agents_md_1227.md](docs/history/agents_md_1227.md)。
> 複数エージェント開発の決まりは **§14**、未決の判断待ちは [docs/open_decisions.md](docs/open_decisions.md)。

---

## 1. プロジェクト概要

- **名称**: kuebiko (久延毘古。旧称 cti-briefing-pipeline)
- **目的**: 収集と速報は毎時、定時のまとめ (CTI ブリーフィング) は朝夕 (時刻の SSoT は DB の job 定義) に自動生成し、Discord に BLUF 形式で投稿する個人運用のパイプライン。常駐 Web UI で運用管理を行う
- **利用者**: 日本の CTI 担当者 (単独運用)
- **稼働環境**: MacBook Pro M5 Max 128GB 常駐サーバ。Docker コンテナ + ホストネイティブ Ollama のハイブリッド構成
- **公開範囲**: コードは MIT 公開。運用データ・ログ・シークレット・運用者固有の設定はリポジトリ外 (`.env` / `data/` / DB / `CLAUDE.local.md` / `prompts/_persona_local.j2`) に置きコミットしない。**コミットメッセージ・コメントにも運用固有情報 (実ドメイン・組織帰属・実インシデント詳細) を書かない**
- **情報源 3 つ**: (1) Grok レポート (IMAP 受信 + Playwright 取得) (2) 直接 RSS フィード (100+ feed、DB `config_store` key=`feeds` が SSoT、`config/sources/feeds.yaml` は初回 seed) (3) Web scraper / sitemap (DB key=`watchers`/`scrapers` が SSoT、bespoke 系は `config/pipelines.yaml`)
- **主処理パイプライン**: 取得 → 全文抽出 → 重複排除 → ローカル LLM 要約・翻訳・脅威分析 → BLUF 整形 → Discord 投稿 / Web 保存

---

## 2. アーキテクチャ概要

- **現行構成 (Docker Compose 6 service)**: `kuebiko` (`127.0.0.1:8001` full + APScheduler)、`readonly` (`127.0.0.1:8002`, `READ_ONLY=1`)、`postgres` (PostgreSQL 16, named volume `kuebiko_pgdata`, `127.0.0.1:5433`)、`backup` (日次 `pg_dump -Fc`)、`tunnel` (`http://readonly:8000`)、`claude-bridge` (sidecar) + ホストネイティブ Ollama (`:11434`)。UI は **React SPA** (`frontend/` → `frontend/dist`) + FastAPI JSON API (`src/ui/api/`)。
- **パッケージ構成 (1 行要約)**:
  - `src/main.py`: 薄い CLI / `src/config_loader.py`: 設定ロード / `src/logging_config.py`: structlog + 機密マスク / `src/local_overlay.py`: ローカル上書き
  - `src/tools/`: 汎用 I/O (RSS/IMAP/trafilatura/Ollama/Anthropic/embedding/Discord/model_tiers)
  - `src/sources/` / `src/watchers/` / `src/grok/`: 情報源 SSoT (DB seam)・sitemap/HTML scraper・Grok JSONL 取込
  - `src/pipeline/`: 取込オーケストレータ / `src/cti/`: CTI メタデータ (IOC/actor/MITRE/Diamond 軸/STIX 2.1/routing/翻訳)
  - `src/pir/` / `src/spotlight/` / `src/digest/`: PIR 評価・Spotlight・朝夕ブリーフ・週次 recap
  - `src/assessment/` / `src/synthesis/` / `src/forecast/` / `src/eventnews/`: 情勢台帳・ACH・状況総括・予測・事象ニュース
  - `src/assistant/` / `src/search/` / `src/graph/` / `src/taxonomy/` / `src/vocab/` / `src/prompts/` / `src/eval/`: 対話・検索・関係グラフ・分類・語彙・プロンプト合成・評価
  - `src/ops/` / `src/semantic_gates/`: 所見監視 (`findings.py`)・旗整合・構造ゲート
  - `src/storage/` / `src/scheduler/` / `src/ui/`: PostgreSQL (dev/tests は SQLite fallback)・APScheduler・FastAPI API + SPA 配信
- **情報源と運用設定の SSoT**: 運用設定 (`feeds`/`watchers`/`scrapers`/`pir`/`channels`/`routing`/`model_tiers` 等) は DB (`config_store`) に版保存。YAML は初回 seed 専用 (`SOURCES_CONFIG_DB=0` で YAML 直読みへ即時 rollback)。月次状況総括は 2026-09-29 廃止。

### LLM スタックとモデルの切替手順

- **SSoT**: モデル割当の runtime SSoT は DB (`config_store`, key=`model_tiers`)。`.env` の `OLLAMA_*_MODEL` は撤去済。**コード既定 (`BUILTIN_MODEL_TIERS`) は `src/tools/model_registry.py` の `RESIDENT_SLOTS` (fast/reasoning=`RESIDENT_SLOTS["S"]`、narrative=`RESIDENT_SLOTS["N"]`) から導く。モデル名はここに書かない。現値は `GET /api/v1/model-tiers` で確認する。** step → ティアの SSoT は `src/tools/model_tiers.py` の `STEP_REGISTRY`。
- **表示専用 UI**: 「設定 → モデル」タブは表示専用 (接続先のみ編集可)。`POST /api/v1/model-tiers` はローカル full instance 専用 (`REMOTE_WRITE_ALLOWLIST` 外)。
- **切替手順**:
  1. `ollama pull <new-model>` → `ollama list` で確認。
  2. **評価** (使い捨てコンテナまたは空き時間。本番コンテナ内で回さない — §7)。
  3. 合格後、`GET /api/v1/model-tiers` で現値を確認し、`POST /api/v1/model-tiers` に `{"tiers": {...}}` を送る。基本 5 ティア (`fast`/`narrative`/`reasoning`/`dialog`/`embedding`) をすべて送る (`step:` / `fallback:` の族を 1 キーでも送るとその族は全置換されるため、残す上書きを全部送る)。
  4. **緊急の戻し**: `POST /api/v1/config-history/model_tiers/revert` (`{"version": <戻し先>}`)。`MODEL_TIERS_CONFIG_DB=0` で `BUILTIN_MODEL_TIERS` 直行。遠隔からの revert は `READ_ONLY_ALLOW_REMOTE_WRITE=1` (既定 0) のときのみ (既定は遠隔不可)。
  5. `docs/llm_stack_history.md` に履歴を追記し、`uv run pytest tests/unit/test_llm_client.py` と `uv run python -m src.main --dry-run` で確認。
  6. **戻し先より古いモデルは `ollama rm <old-model>` で削除する (必須)**。コード内の既定モデル名を直書きしない。

---

## 3. 開発方針

- **言語・ツール**: Python 3.12+ / **uv** (`pip`・`poetry` 不可) / `ruff format` / `ruff check` / `mypy --strict` (`src/` と `tests/` 両方) / OrbStack (推奨) または Docker Compose 準拠ランタイム
- **コーディング規約**: `snake_case`・`PascalCase`・`UPPER_SNAKE_CASE`。パブリック関数に型ヒント必須、`dataclass(frozen=True)` / `BaseModel(frozen=True)` 優先、関数 50 行以下・ファイル 400 行目安 (800 行上限)、ネスト 4 段以下、マジックナンバー禁止
- **テスト方針**: `pytest` + `pytest-cov` + `pytest-asyncio` (カバレッジ目標 80%+、TDD 推奨)。ディレクトリは **`tests/unit/` のみ** (外部通信・`.env`・`data/` は隔離)。PostgreSQL 結合テストは `KUEBIKO_PG_TESTS=1` (`@pytest.mark.pg`)。`tests/e2e/` は無い
- **自動関門 (M12)**: `scripts/githooks/pre-commit` (ruff + `tests/unit/gates/`)、`scripts/githooks/pre-push` (秘匿語 + ruff + mypy + unit + frontend)、`.github/workflows/ci.yml`
- **ロギング**: `structlog` JSON を stdout 出力 (ファイル書出しなし)、履歴検索は PostgreSQL `run_history`。記事本文・認証情報・メールアドレス・トークンをログに出さない (機密マスク二重防御)

---

## 4. セキュリティ要件

下記は **絶対** の制約。違反する PR は無条件で却下:

- [ ] **中国系 LLM / Embedding を一切使用しない** (`FORBIDDEN_MODEL_PREFIXES`: `qwen`, `deepseek`, `yi:`, `yi-`, `glm`, `chatglm`, `internlm`, `m3e`, `bge-`, `bge_`, `baichuan`, `ernie`, `hunyuan`, `minimax`, `moonshot`, `kimi`, `skywork`, `telechat`, `xverse`)。denylist はコード所有 (config 化しない) で 3 層防御 (dropdown 除外 / 保存時検証 / 構築時 `validate_model_name`)。違反時は `LLMForbiddenModelError`。`tests/unit/test_llm_client.py` で固定
- [ ] **認証情報をコードにハードコードしない** (`.env` または OS キーチェーンのみ、`.env.example` は空値)
- [ ] **ログに機密情報を出さない** (API キー / トークン / パスワード / メール / IMAP / webhook URL / 記事生本文。ID とハッシュのみ)
- [ ] **外部 LLM は利用者の明示割当時のみ**: 既定はローカル (`BUILTIN_MODEL_TIERS`)。利用者が `.env` にキーを設定しローカル API で `anthropic:` / `claudecode:` 等を明示割当した場合のみ使用。キーは DB (`config_store`) に置かない (版履歴・pg_dump 残留防止)。埋込ティアは常にローカルのみ
- [ ] **依存関係は事前に出処を確認** (`uv add` 前に PyPI / GitHub 提供元を確認)
- [ ] **シェル実行・ファイル書込は最小化** (外部入力をシェルに渡さない、`shell=False` + 引数リスト)

---

## 5. ディレクトリ構造

全体構成図とモジュール一覧は [README.md](README.md) を参照。

- `config/`: 初回 seed 用 YAML・bespoke 設定・知識辞書 (`config/cti/`)・旗登録簿 (`config/runtime_flags.yaml`)
- `prompts/`: Jinja2 プロンプト (UI 編集は atomic write + `.bak`、git commit なし)
- `src/`: Python 本体 / `frontend/`: React SPA (Vite) / `cloudflared/`: Tunnel 起動スクリプト / `scripts/`: 運用・評価スクリプト / `tests/unit/`: 単体テストと `gates/`
- `data/`: 永続データ (gitignore default-deny。DB 本体は PG named volume `kuebiko_pgdata`)

---

## 6. 実装フェーズと現在地

Phase 1〜5A (RSS・Web UI・Grok・重複排除・CTI・PostgreSQL 移行・React SPA) は完了済。**現在は統合再設計・整合立て直し (`coherence_1227`) の段階**。過去の Phase 表と完了条件は [docs/history/agents_md_1227.md](docs/history/agents_md_1227.md) を参照。

---

## 7. 開発時の注意事項

- **テスト同梱と緑の維持**: 新規モジュールは必ずテストとセットでコミットする。**main に入れる前に pre-push の検査を通す。失敗するテストを残して commit しない。** (`uv run ruff check src tests` / `uv run ruff format --check src tests` / `uv run mypy src/ tests/` / `uv run pytest tests/unit`)
- **置き換えの完了の定義**: 何かを置き換えた・旗を固定した場合、同じ変更 (同じ PR) で次を消す。
  1. 古い生成側  2. 読み手  3. route  4. client の method  5. prompt ファイル  6. step  7. 文書と運用手順の該当文
  8. 監視項目  9. `config/runtime_flags.yaml` の行と `docker-compose.yml`・`.env.example` の行
  10. その記号を使う test と `scripts/`
  消した名前を `grep -rn "<名前>" src tests scripts config frontend/src docs AGENTS.md` で確かめ、残りが履歴の文書だけであること。残す場合は理由と消す期日を `tests/unit/gates/allow/` に書く。
- **本番 DB とバックアップ**: 本番は PostgreSQL 16 (named volume `kuebiko_pgdata`、`127.0.0.1:5433`、`docker exec postgres psql -U kuebiko -d kuebiko`)。日次 `pg_dump -Fc` は `backup` sidecar → `./data/backups/` (14 日保持)、復元は `scripts/restore_db.sh`、外部の写しは `scripts/offsite_backup.sh`。SQLite は `DATABASE_URL` 未設定時の dev/tests fallback のみ
- **停止とデプロイの規則**: **本番コンテナ (`kuebiko`) を `docker stop` / `docker compose stop` しない。** GPU を空けるときは `scripts/prod_pause.sh` (M4) でジョブだけを止める (期限 `data/maintenance_pause.json` の `until_epoch`、最長 4 時間)。デプロイは **`scripts/deploy_app.sh`** で `kuebiko` と `readonly` のみ更新し `tunnel` を触らない (`GET /api/v1/jobs` と実行中ジョブを確認し、朝夕ブリーフと深夜バッチ帯を避ける)。`PIPELINE_TIMEOUT_SECONDS` 既定 1800s (override: synthesis 2400s, recap 2700s, spotlight 6000s)。コンテナ停止が要る作業は利用者の承認を取り終わりの時刻を先に伝える
- **新しい見張りは heartbeat の文字列を足さない。** `src/ops/findings.py` の Monitor として key・重要度・条件・直し方を書いて登録する
- **事象のメンバー行 (`event_item_members`) と `event_items.merged_into` を書き換える操作は `src/ui/services/eventnews_merge_undo.py` と `scripts/retro_split_events.py` だけを通す** (SQL 直書換えは `event_merge_decisions.undone_at` 不整合で再統合を招く)
- **新しい分析列 / entity_type / タグの必須 3 点セット**: (1) 消費者を 1 つ以上同時実装 (2) `src/ui/services/fill_rate_audit.py` の `METRICS` へ登録 (3) ラベル SSoT 参照 (`diamond_model.py` / `victim_sectors.yaml` / `countries.yaml` / `japan_relevance.py` / `keyword_match.py`)
- **投資継続と重要性の境界**: 継続判定は「出荷した測定済みの利得」で書く。収集量 (日次バースト等) を重要性の代理にしない (`tests/unit/test_burst_boundary.py` が境界を固定)
- **事象時刻の錨**: 時系列集計に DB 書込時刻 (`created_at`) を使わない。錨の SSoT は `src/storage/event_time.py` (`EVENT_TS_EXPR` / `DEDUP_ARTICLES`)、`tests/unit/test_event_time_anchor.py` で固定
- **旗と変更ログ**: 旗の現在値・既定・判定期日の SSoT は [config/runtime_flags.yaml](config/runtime_flags.yaml)、変更と戻し方の履歴は [docs/changelog_flags.md](docs/changelog_flags.md)。挙動や旗を変えるときは両方を更新する
- **評価の隔離と並列スロット**: 評価・実験を本番コンテナの中で回さない (使い捨てコンテナまたは空き時間)。本番 Ollama の `OLLAMA_NUM_PARALLEL` は 1 のまま
- **Discord Webhook**: `DISCORD_WEBHOOK_ALERT` / `_BRIEF` / `_WATCH` / `_OPS` / `_JAPAN_WATCH` の 5 本を `.env` で保持 (`AppConfig.discord_webhooks: dict[str, str]`)
- **ホスト時刻スクリプト**: 先頭に `export TZ=Asia/Tokyo` を置き、LaunchAgent は分指定 + スクリプト側で JST 判定 (`KUEBIKO_SCHEDULED_MIRROR` 等)
- **一般規約**: 依存追加は最小化 (YAGNI)、コミット前に `data/`・`.env` 非混入を確認、日本語コメント可・識別子は英語

---

## 8. 参考資料

- **ランタイム / LLM**: Ollama (`https://ollama.com/`) / Gemma (`https://ai.google.dev/gemma`) / OrbStack (`https://orbstack.dev/`)
- **ライブラリ**: uv / FastAPI / React + Vite / APScheduler / trafilatura / Playwright / structlog
- **CTI 枠組**: MITRE ATT&CK / STIX 2.1 / BLUF

---

## 9. やらないこと (Out of Scope)

- **外部 LLM への無断送信** (利用者が明示割当したティアのみ、既定はローカル — §4)
- **中国系モデル / Embedding の利用** (§4)
- **Discord 以外への配信** (Slack / Teams / メール等) / **マルチテナント化** (個人運用専用)
- **収集記事本文の再配布**: 本文を持つのはローカル (Tier2) のみ。公開面 (Tier0: 標準 `/news` + アドバンスド `/app`) は要約・出典 URL のみで、メモ・購読ソース・実行時フラグ・Grok は写さない (配信チャンネル公開名と順、PIR/SIR・将来予測は出す)。関門は `export_public_site.py` と `export_mirror.py` で独立
- **アプリ本体のクラウドデプロイ**: アプリはローカル常駐。公開サイトの静的配信だけ Cloudflare Pages
- **write 可能 instance (`:8001`) の外部公開**・**ローカル独自認証実装** (公開 `readonly` 面は Cloudflare Access JWT 検証 — §12)
- **launchd のアプリ内スケジューラ代替**: スケジューラは APScheduler。LaunchAgent の例外 = bridge・mirror・公開サイト・週次裁定・watchdog (`scripts/install_*launchagent.sh`)
- **ミリ秒単位の常時ストリーム配信**: 収集と速報は毎時、定時のまとめは朝夕 (時刻の SSoT は DB の job 定義)

---

## 10. 解決済みの方針判断 (記録)

- **Docker 化**: ホストネイティブ Ollama + Docker Compose 6 service (`kuebiko`, `readonly`, `postgres`, `backup`, `tunnel`, `claude-bridge`)。OrbStack 推奨
- **Web UI**: React SPA (`frontend/`) + FastAPI JSON API (初期の HTMX+Jinja2 から移行済)
- **外部 LLM の開放**: 既定ローカルのまま、`anthropic:` / `claudecode:` / 登録接続先をローカル API で明示割当したティアのみ外部送信 (埋込はローカル限定、中華系 denylist 横断)
- **robots.txt の尊重 (保留)**: `content_extractor.py` は個人利用・要約+URL 配信前提で未尊重 (中立 UA 設定あり)。取得先から明示的な禁止連絡があった場合に再評価

---

## 11. ローカル管理画面

- **構成と配置基準**: UI は React SPA (`frontend/`) + FastAPI JSON API + PostgreSQL。**読む面と書く面を分ける** (専用ページは閲覧・実行・再生成・承認キュー・メモのみ、定義の変更は設定カテゴリ)。画面の構成・所属の SSoT は `frontend/src/components/nav.ts` の `NAV_GROUPS` と `frontend/src/pages/ConfigPage.tsx`。移設計画は [docs/settings_consolidation_plan.md](docs/settings_consolidation_plan.md)
- **live_log と保持**: subprocess stdout を `run_logs` に永続化し `RunRegistry` (具象クラス) で SSE 配信 (`Last-Event-ID` 再接続、1 run 上限 5000 行、1 行上限 8KB、起動時に残存 `running` を `failed` 化)。**`run_logs` の保持は `RUN_LOGS_RETENTION_DAYS` (既定 30 日)。日次の衛生バッチで purge**

---

## 12. Web UI セキュリティポリシー

- [ ] **127.0.0.1 のみバインド**: full instance は `127.0.0.1:8001:8000` 固定。外部公開は `readonly` (`127.0.0.1:8002:8000`, `READ_ONLY=1`) を Cloudflare Tunnel (`http://readonly:8000`) 経由のみ (詳細 [docs/mobile-access.md](docs/mobile-access.md))
- [ ] **公開面の鮮度契約と同一オリジン構成**: Tier0 公開面 (Cloudflare Pages) は標準 `/news` (毎時) + アドバンスド `/app` (3 時間ごと、静的資産 `/adv/`、記事・事象詳細は `/adv/data/shards/<kind>/<NNN>.json`、`MirrorBanner` で時点明示、導線 `/news` ⇄ `/app`)。公開ドメインに Access を掛けない (Access は運用画面ドメインの `/auth/*` のみ)
- [ ] **公開 instance の到達境界 (SSoT: `src/ui/read_only_policy.py`)**: **匿名の GET は `PUBLIC_GET_ALLOWLIST` にある path だけ (default-deny)。匿名に出すものだけ allowlist に足す。足さなければ認証が要る。**
  - **Tier0 匿名**: `PUBLIC_GET_ALLOWLIST` の GET と SPA のみ。
  - **Tier1 認証済み (Cloudflare Access JWT、fail-closed)**: 全 GET + 遠隔から書けるのは既定 (`READ_ONLY_ALLOW_REMOTE_WRITE=0`) でジョブ即時実行 (`POST /api/v1/jobs/{id}/run` を full へ proxy)・分析チャット・記事翻訳の 3 つ。`READ_ONLY_ALLOW_REMOTE_WRITE=1` 時は `REMOTE_WRITE_ALLOWLIST` の DB 系 write も full へ転送 (前方一致でまとめない)。資格情報 (`CREDENTIAL_WRITE_PATHS`) は旗に関わらず常に遮断。認証・拒否・遠隔 write はすべて DB `access_audit` (subject SHA-256 先頭 12 桁、email 非保存、保持 180 日) に記録。`nav.ts` の `fullOnly` / `canEditOperationalConfig` は表示上の隠蔽にすぎず遮断の実体はサーバ側
  - **Tier2 ローカル専用**: 上記以外の全 write (モデル割当・資格情報・ファイル編集等)
- [ ] **ファイル編集保護**: allowlist (`prompts/**/*.j2`, `config/**/*.yaml`, `.env`) + `Path.resolve()` path traversal 防止 + pydantic 検証 + `.bak` 生成 + atomic rename。`.env` 表示は「先頭 4 文字 + ***」。運用設定は DB (`config_store`) に版保存 (git auto-commit 廃止)。本番投稿と主要画面は確認ダイアログ (`ConfigPage.tsx` のプロンプト/raw YAML/システム保存は確認なし)
- [ ] **死活通知**: 日次の死活通知は **ops チャンネル** へ送信
- [ ] **非 root & 機密マスク二重防御**: コンテナ `USER 1001:1001`、Web レスポンスと `live_log` 双方で §4 の機密項目をマスク

---

## 13. PIR-driven architecture

詳細は [docs/pir_system.md](docs/pir_system.md)。運用中の PIR 一覧・件数は `GET /api/v1/pir` で確認する (件数・ID 一覧はここに複製しない)。

- **設計原則**: (1) **PIR is canonical intent** (description が意図、structured fields は LLM compile 出力) (2) **役割分離** (PIR=関心の定義と評価 / routing=配信。主経路の triage は平らな基準 `triage_rubric`、PIR 注入は `force_pir` のみ。旧 R0 `target_channel` 撤去済) (3) **Shadow mode** (自動提案等の高度機能は観察後に採否判断)
- **統合**: triage (主経路は平らな基準、`force_pir` で PIR 注入、PIR 空時は legacy fallback) / synthesis (`pir_context` 注入) / Spotlight (DB `spotlight.enabled=true` の PIR に対し毎日・直近 7 日窓で生成し脅威状況・SIR 詳細に表示) / Daily Focus (`morning-brief` に統合、enabled PIR の 24h match >= 1 件を brief ch へ)
- **緊急 rollback**: 環境変数の切り替えはない (2026-12-25 に撤去)。原因ごとに戻す。
  - PIR の編集が原因: `GET /api/v1/config-history/pir` → `POST /api/v1/config-history/pir/revert` (`{"version": <戻し先>}`)
  - triage 指示文の編集が原因: 同じ手順を key `triage_rubric` で行う。層分けそのものを外すときは `.env` に `TRIAGE_COMPOSER=0` を書き kuebiko を再作成する
  - モデルが原因: §2 の「LLM モデルの切替手順」の 4

---

## 14. 複数のエージェント (Antigravity / Claude Code) で開発するときの決まり

- **役割**: 計画・開発・テスト・調査・教師作成・学習・評価の実行は Antigravity。Claude は呼び出される側 (教師生成/判定・設計相談・別視点レビュー)。同じ AGENTS.md・docs・テストを SSoT にする
- **Claude の呼び出しはホストの bridge (`http://127.0.0.1:8010`) だけを使う**: **Antigravity のモデル選択にある Claude は使わない** (サブエージェント継承も不可)。相談は `scripts/ask_claude.py` (1 往復・`--file`/`--stdin` で渡す、`.env`/`CLAUDE.local.md` は渡さない)。大量実行は `ClaudeCodeClient(bridge_url="http://127.0.0.1:8010")` に `CLAUDECODE_USAGE_TAG`・費用上限・途中再開を付け、開始前に `scripts/ask_claude.py --health` を確認し利用者承認後に実行する。拒否されたら再送せず件数を報告する
- **指示ファイルと私的文脈**: **AGENTS.md が SSoT** (`CLAUDE.md` は `@AGENTS.md` の薄いラッパ)。私的文脈は `CLAUDE.local.md`・`.env`・`data/` に置き AGENTS.md・docs・コミットに書かない。設定同期は `bash scripts/sync_agent_config.sh` ([docs/handoff/antigravity_migration_1219.md](docs/handoff/antigravity_migration_1219.md))
- **引き継ぎと使い捨てファイル**: ツール切替時は進捗・次の一手・未決を `docs/handoff/` か `data/eval/` に書く。未決の判断待ちは [docs/open_decisions.md](docs/open_decisions.md) に一本化する。使い捨ての script は `data/scratch/` に置く
- **競合回避とコミット**: 他者の未コミット変更 (`git status` の `M` / `??`) に触らない・`git add` しない。自分が変えたファイルだけ名指しで add する。`<type>: <description>` + 実際のツール/モデル名の `Co-Authored-By` を付ける。秘密・`data/`・`.env` を含めない
- **本番操作・停止・デプロイ**: デプロイ・旗・モデル割当・push・外部送信は利用者の承認後に行う。停止とデプロイの規則は §7
- **検証**: コミット前に `uv run ruff check src tests`・`uv run mypy src/ tests/`・`uv run pytest tests/unit`、フロントは `cd frontend && npx tsc --noEmit && npx vitest run`
- **DB 読み取り**: `docker exec postgres psql -U kuebiko -d kuebiko` は必ず先頭に `SET statement_timeout='20s';` を付ける。依頼がない限り読み取りのみ

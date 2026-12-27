> 状態: 記録 (現行の仕様ではない) — 2026-12-28 の AGENTS.md 再構成 (RP-11) 前の全文アーカイブ。現行の規則は [AGENTS.md](../../AGENTS.md) を参照。

# AGENTS.md — kuebiko

このファイルは、このリポジトリで作業する**すべてのエージェント (Antigravity・Claude Code ほか) の最上位ガイド**です。**変更を加える前に必ず読み、矛盾する指示があった場合はこのファイルを優先**してください。

> **旧 CLAUDE.md** (2026-12-19 に本書へ移行)。他の文書・コードのコメントにある「CLAUDE.md §N」は本書の §N を指す。
> ただし巨大だった **§7 の変更ログの表は [docs/changelog_flags.md](../changelog_flags.md)**、§2 の LLM 割当の**履歴**は [docs/llm_stack_history.md](../llm_stack_history.md) へ移した (本書は常時読み込まれるため、現在の規則だけを残す)。
> 複数のエージェントで開発するときの決まりは **§14**。引き継ぎは [docs/handoff/antigravity_migration_1219.md](../handoff/antigravity_migration_1219.md)。

---

## 1. プロジェクト概要

- **名称**: kuebiko (久延毘古 — 「歩けぬが天下を悉く知る」知識の神。旧称 cti-briefing-pipeline、2026-07-31 改称)
- **目的**: 収集と速報は毎時、定時のまとめ (CTI ブリーフィング) は朝夕 (時刻の SSoT は DB の job 定義) に自動生成し、Discord に BLUF 形式で投稿する個人運用のパイプライン。さらに **常駐 Web UI** で運用管理 (設定編集・ログ可視化・プロンプトチューニング・即時実行・スケジューラ管理) を行う
- **利用者**: 日本の CTI 担当者 (単独運用)
- **稼働環境**: MacBook Pro M5 Max 128GB を常駐サーバとして使用。Docker コンテナ + ホストネイティブ Ollama のハイブリッド構成
- **公開範囲**: コードは MIT で公開。運用データ・ログ・シークレット・運用者固有の設定は
  リポジトリ外 (.env / data/ / DB / CLAUDE.local.md / prompts/_persona_local.j2) に置き、
  コミットに含めない。**コミットメッセージ・コメントにも運用固有情報 (実ドメイン・組織帰属・
  実インシデント詳細) を書かない**

### 情報源

1. **Grok タスクのレポート** — Grok が生成するレポート URL がメールで通知される。IMAP で受信し、Playwright で本文取得 (Phase 2)
2. **直接 RSS フィード** — 100+ feed を httpx 並列 fetch (Phase X-1)。`config/sources/feeds.yaml` は初回起動時の seed 専用、実行時の一覧の SSoT は DB (`config_store`, key=feeds)。旧 Inoreader 経路は Phase Y 完了後 (2026-05-26) に完全撤去
3. **Web scraper (sitemap)** — RSS のない一次ソース (ENISA / ISW 等) を sitemap 経由で監視 (Phase X-2)。`config/sources/watchers.yaml` は初回 seed 専用、実行時の SSoT は DB (`config_store`, key=watchers)

### 主処理パイプライン

```
取得 → 全文抽出 → 重複排除 → ローカル LLM で要約・翻訳・脅威分析 → BLUF 整形 → Discord 投稿
```

収集と速報は毎時 (`hourly-collect`)、定時のまとめ (朝夕ブリーフ) は朝夕 (時刻の SSoT は DB の job 定義) にアプリ内 APScheduler が起動し、Web UI から手動でも即時実行可能。

---

## 2. アーキテクチャ概要

> **現状サマリ (2026-05-30 更新 — 以下の節の古い記述より優先)**
> - **UI は React SPA** (`frontend/`、Vite build → `frontend/dist`)。HTMX+Jinja2 は移行済で
>   `src/ui/routers/*.py` は SPA への redirect stub が中心 (`runs.py` の log/status/SSE と `auth.py` は実 endpoint)、`src/ui/templates/` は base.html のみ残存。
>   実 UI は `frontend/src/pages/*.tsx` + `src/ui/api/*` の JSON API。
> - **メタデータ/ベクトル DB は PostgreSQL** (Phase Y 移行済、SQLite は dev/tests fallback)。
> - **情報源 (source) は transport 透過に統合管理**: feeds.yaml(rss) / watchers.yaml(sitemap) /
>   scrapers.yaml(html_scraper) を `src/ui/api/_source_manager.py` が一元的に list/enable/disable/
>   delete/folder する。**runtime SSoT は DB** (config_store, key=feeds/watchers/scrapers)。yaml は
>   **初回 seed 専用** (起動時に `src/sources/source_store.py:seed_all_if_absent` が未投入 key を取込)、
>   UI 編集は DB に版保存され git/yaml は触らない。`SOURCES_CONFIG_DB=0` で yaml 直読み/直書きの
>   旧挙動に即時 rollback。読み書きの flag 分岐は source_store に集約 (loaders/writers は seam 経由)。
>   `web-scraper-watchers` cluster は scrapers/watchers の enabled 全件を **registry から auto-collect**
>   し、pipelines.yaml には宣言的 yaml で表現できない bespoke scraper (nicter / 38north 等の
>   Playwright/特殊系) のみ列挙する (pipelines.yaml は移行対象外、bespoke 宣言として git 管理のまま)。
> - 全体設計の見直し記録: [docs/source_pipeline_architecture_review.md](../source_pipeline_architecture_review.md)
>   (P0/P1/P5・P2-lite・P3 の stagger は実施済。ingest の merge・P4・P6 は見送り — 同文書 §8-9)。§5 のディレクトリ表に未記載の package (2026-10-10 に `ls src/` と照合):
>   `src/watchers/ src/digest/ src/taxonomy/ src/synthesis/ src/pir/ src/spotlight/ src/assessment/ src/assistant/
>   src/eval/ src/eventnews/ src/forecast/ src/graph/ src/pipeline/ src/search/ src/sources/ src/vocab/ src/prompts/
>   src/ops/ src/semantic_gates/ src/local_overlay.py`。
>   HTMX + Jinja2 前提の記述 (§1・§5・§10・§11) は初期設計の記録で、現行 UI は上記 React SPA。
> - §6 のフェーズ表は 2026-10-10 に完了状態へ更新済。現在は上記の統合再設計フェーズ。
> - 月次の状況総括 (`monthly-status-synthesis`) は 2026-09-29 に廃止 (長期の軌跡は PIR の 30 日推移)。

### 全体構成 (現行 Docker Compose 6 service)

```
[macOS host]
  ├── Ollama (Metal 加速、ホストネイティブ)         ← :11434
  │
  └── Docker Compose services:
        ├─ kuebiko       (127.0.0.1:8001 → :8000, full instance: FastAPI JSON API + React SPA + APScheduler)
        ├─ readonly      (127.0.0.1:8002 → :8000, READ_ONLY=1, 閲覧専用 / Access 認証)
        ├─ postgres      (PostgreSQL 16, named volume kuebiko_pgdata, 127.0.0.1:5433 → :5432)
        ├─ backup        (日次 pg_dump -Fc → ./data/backups/)
        ├─ tunnel        (Cloudflare Tunnel → http://readonly:8000)
        └─ claude-bridge (sidecar HTTP bridge)
        volumes:
          ./data:/app/data:rw       (backups / state / dists 等。DB 本体は PG named volume kuebiko_pgdata)
          ./config:/app/config:rw   (初回 seed 用 YAML、bespoke 設定)
          ./prompts:/app/prompts:rw (Jinja2)
          ./.env:/app/.env:rw       (シークレット)
        network: host.docker.internal:11434 → Ollama
        user: 1001:1001 (非 root)
```

### 責務別パッケージ構成 (Phase 5A 再構成済)

```
src/
├── main.py                  # 薄い CLI エントリポイント (オーケストレーションは src/pipeline/)
├── config_loader.py         # 設定 (.env + config/**/*.yaml) ロード
├── logging_config.py        # structlog 構造化ログ + 機密マスク
├── tools/                   # 汎用 I/O アダプタ (CTI ドメイン非依存)
│   ├── article_model.py     # Article 正規化モデル (source 横断、 Phase X-1)
│   ├── direct_rss_source.py # 自前 RSS fetcher (config/sources/feeds.yaml、 Phase X-1)
│   ├── content_extractor.py # trafilatura
│   ├── llm_client.py        # Ollama (中華系ホワイトリスト)
│   ├── embedding_client.py  # Ollama embedding (Phase 3b)
│   ├── discord_publisher.py # Webhook
│   ├── url_normalizer.py
│   ├── source_router.py     # ArticleSource Protocol
│   ├── article_triage.py    # Phase 3.1 軽量重要度判定
│   └── imap_client.py       # Gmail IMAP (Grok 通知用)
├── grok/                    # Grok レポート取込 (JSONL 経路、2026-06-13 に markdown 経路撤去)
│   ├── fetcher.py           # Playwright 経由 DOM 抽出
│   ├── jsonl_parser.py      # JSONL output → TweetRecord
│   └── jsonl_to_briefings.py # theme→channel routing 込みの BriefingMessage 化
├── cti/                     # CTI ドメイン特化メタデータ (Phase 4)
│   ├── ioc_extractor.py     # CVE/IP/domain/hash 正規表現抽出
│   ├── actor_normalizer.py  # アクター名エイリアス正規化
│   ├── actor_editor.py      # actor_aliases.yaml の構造化編集 (alias 衝突検証が核心)
│   ├── mitre_sync.py        # MITRE ATT&CK 週次逐次同期 (追加系=自動適用+LLM和訳 / 新規actor・alias衝突=レビュー提案)
│   ├── diamond_model.py     # Diamond Model 2 meta-feature 軸 (socio-political intent / technical, Phase Diamond-Axes)
│   └── stix/                # STIX 2.1 書き出し (report 中心・主題にだけ関係・kuebiko 拡張、docs/stix_export.md)
├── storage/                 # PostgreSQL (本番) / SQLite fallback (dev/tests)
├── scheduler/               # APScheduler ラッパ (interval / cron / chain)
└── ui/                      # FastAPI JSON API + React SPA (`frontend/`)
prompts/                     # Jinja2 LLM プロンプト
config/                      # YAML 設定 (pipelines, actor_aliases, 初回 seed 用 YAML)
data/                        # backups, state, dists (gitignore。DB 本体は PG named volume `kuebiko_pgdata`)
```

### Phase 5B (将来検討、保留)

CrewAI 化 (エージェント協調) は現要件で明確な ROI がないため保留。必要が出てから着手。
**2026-08-15: 保留の残骸 (config/agents.yaml + AgentsConfig/load_agents) を削除済**。
値は一切使われず、記載モデル名がティア SSoT (`src/tools/model_tiers.py`) と矛盾して
「ここを編集すればモデルが変わる」誤認を招いていた。着手時はスケルトンから書き直す。
理由: 現プロセスは決定的 (朝ブリーフ実測 10〜13 分、Spotlight 上限 100 分・実測最大 43 分) であり、エージェント化は複雑性増加 / LLM コスト爆発 / 再現性低下のデメリットの方が大きい。

### LLM スタック

> ⚠ **`OLLAMA_*_MODEL` 系の環境変数は 2026-07-08 に撤去済**。`AppConfig` に残るのは
> `ollama_base_url` / `ollama_embed_query_prefix` だけで、`.env` に書いても
> pydantic-settings の `extra="ignore"` が黙って捨てる。**モデル割当の runtime SSoT は
> DB (config_store, key=model_tiers)**、fail-safe は `BUILTIN_MODEL_TIERS`。
> 割当の変更は評価の後に API で行う (下の「切替手順」。UI「設定 → モデル」タブは 2026-10-24 から表示専用、2026-09-04 に本節の記述を実装へ同期)。

> **現在の割当 (runtime の SSoT は DB の `model_tiers`、履歴は [docs/llm_stack_history.md](../llm_stack_history.md))**
> - **2 枠体制**: コード既定は `src/tools/model_registry.py` の `RESIDENT_SLOTS` (S 枠 = fast/reasoning、N 枠 = narrative) から導く。モデル名はここに書かない。現値は `GET /api/v1/model-tiers` (`curl -s http://127.0.0.1:8001/api/v1/model-tiers`) で確認する。
> - dialog は外部割当 + ローカルの受け皿 (`fallback:dialog`)、embedding は `snowflake-arctic-embed2`。
> - 翻訳・MITRE 和訳・非日本語見出し翻訳 (`TITLE_TRANSLATE_VIA_N=all`) は narrative ティア (`local_only`)。
> - 切替に伴う旗: `EVENTNEWS_SUBJECT_SCHEMA=1`・`EVENTNEWS_SPLIT_DISCREPANCY=1` (eventnews-v9-slim)。`discrepancy_check` は LLM 以外も含む別方式への切替まで暫定運用。相違欄の `conflict` の行は関門が落とす (`EVENTNEWS_CONFLICT_ROWS` 既定 0、分離の経路だけ、2026-12-27。検出は次のモデルで測り直すまで出さない — [設計](../design/discrepancy_check_redesign_1226.md) §5.9)。状況総括 `overall_assessment.j2` は定性メモ専用 (`pattern_note` / `entity_note` / `japan_note`) へ分離し `gate_note()` 15/15 通過を確認。
> - 戻し方: 設定の履歴 (key=model_tiers) で前の版へ戻し、`EVENTNEWS_SPLIT_DISCREPANCY=0`・`EVENTNEWS_SUBJECT_SCHEMA=0` を戻す ([§2 切替手順](#llm-モデルの切替手順) の 5)。

- **fast ティア (per-article 要約 / triage / 分類系)**: 速度重視。S 枠 (`RESIDENT_SLOTS["S"]`) が既定 (記事の翻訳は narrative ティア)。
- **narrative ティア (状況総括 / 事象ニュース / Spotlight / 台帳精読 / 記事翻訳)**: 品質重視。N 枠 (`RESIDENT_SLOTS["N"]`) が既定。外部割当時 (`claudecode:` / `anthropic:`) はローカル受け皿が自動フォールバックになる
- **reasoning ティア (ACH 分析)** / **dialog ティア (対話・検索・PIR compile)**: `src/tools/model_tiers.py`
  の `STEP_REGISTRY` が step → ティアの SSoT。step 一覧もそこを見る
- **外部 LLM (任意、2026-07-18 開放)**: ティアに `anthropic:<model>` / `claudecode:<model>` 等を明示割当すると当該処理を
  外部で実行 (`.env` の `ANTHROPIC_API_KEY` 等が必須)。既定はローカルのまま。§4 参照
- **Embedding**: snowflake-arctic-embed2 (Snowflake、多言語 SOTA) — Phase 3b から。代替候補: nomic-embed-text-v2-moe, granite-embedding (いずれも Ollama 公式ライブラリで pull 可)。intfloat/multilingual-e5-* 系は Ollama 公式ライブラリ外のため不採用
- **ベクトル ストア**: PostgreSQL に BYTEA + numpy 全件コサイン — Phase Y で SQLite → PG 移行 (個人運用規模では十分。 ChromaDB / pgvector は不採用)
- **メタデータ DB**: **PostgreSQL 16** (Phase Y で SQLite から完全移行) — Phase 1.5 で SQLite 導入、 Phase Y (2026-05-26) で macOS virtiofs WAL 衝突 corruption の根本対策として PG に移行。 named volume (`kuebiko_pgdata`) で virtiofs 経路を排除
  - SQLite fallback は `DATABASE_URL` 未設定時のみ動作 (tests / dev 用、 production は PG 必須)
  - dialect 翻訳は `src/storage/db_backend.py:translate_sql()` で自動 (?→%s、 datetime('now',?)→NOW()+interval、 INSERT OR IGNORE→ON CONFLICT 等)

### LLM モデルの切替手順

> **2026-10-24: 「設定 → モデル」タブは表示専用になった** (選択のプルダウンと保存ボタンは無い)。
> 画面は ティアの割当 + **処理 (step) ごとに実際に使われるモデル** (step 上書き・継承を解決した値、
> 外部モデルの処理と「ティア割当と別のモデルで動く処理」に印) + 現行の版番号と最終更新を出す。
> 割当の変更は**評価の後に、この手順書どおりローカル (full instance) の API で行う**。
> `POST /api/v1/model-tiers` は `REMOTE_WRITE_ALLOWLIST` から外してあり、readonly の公開面
> (Tier1 の遠隔 write を含む) からは 403。`GET /api/v1/model-tiers` は運用系 read で匿名公開しない。
> 接続先 (Ollama の URL・API キー・Claude Code の認証) の編集は従来どおり画面から行える。

1. `ollama pull <new-model>` で新モデルをローカルに pull
2. `ollama list` で取得を確認
3. **評価** (使い捨てコンテナ / 本番を止めるか空き時間。本番コンテナの中で回さない — §7)
4. 評価に合格したら、割当を **API で**変更する (ローカルから):
   `curl -s http://127.0.0.1:8001/api/v1/model-tiers` で現値 (`tiers` / `step_overrides`) を読み、
   `POST /api/v1/model-tiers` に `{"tiers": {...}}` を送る (ティアは `fast` / `narrative` / `reasoning` /
   `dialog` / `embedding`、処理別の上書きは `step:<step名>` キー、外部主腕のローカル受け皿は
   `fallback:<tier名>`。**基本の 5 ティア (`fast` / `narrative` / `reasoning` / `dialog` / `embedding`) を毎回すべて送る** (`fast`/`reasoning`/`dialog`/`embedding` が欠けると拒否、`narrative` が欠けると `BUILTIN_MODEL_TIERS` に補完される)。**`step:` / `fallback:` の族は含めなければ現値を持ち越す**。⚠ **族を 1 キーでも送ると、その族はまるごと置き換わる** (送らなかった上書きは消える。2026-11-16 に 3 つだけ外すつもりで `step:` を 3 キー送り、他の 11 個が消えた → 版の revert で戻した)。上書きを足す・外すときは、**残す上書きを全部** `step:<名>` で送る (外すものは送らない)。禁止 denylist は保存時にも検証される)。
   保存は DB (config_store, key=model_tiers) に版保存され、次回の実行から反映。
   `.env` にモデル名を書いても効かない (上の警告を参照)
5. **緊急の戻し**: 画面の「版履歴 (緊急の戻し)」リンク (= 設定 → 履歴・監査の key=model_tiers) から
   1 つ前の版へ戻す。API なら `POST /api/v1/config-history/model_tiers/revert` に `{"version": <戻し先>}`。
   戻しは新しい版として残る (履歴は失われない)。遠隔 (Access 認証済み) からの revert は `READ_ONLY_ALLOW_REMOTE_WRITE=1` (既定 0) のときのみ有効。
   ⚠ **`MODEL_TIERS_CONFIG_DB=0` での戻しと DB 未投入のときの経路**:
   コード既定 (`BUILTIN_MODEL_TIERS`) は `src/tools/model_registry.py` の `RESIDENT_SLOTS` (fast/reasoning=`RESIDENT_SLOTS["S"]`、narrative=`RESIDENT_SLOTS["N"]`) から導く。モデル名はここに書かない。現値は `GET /api/v1/model-tiers` で確認する。
   dialog のローカル受け皿と外部ティアの受け皿 (`fallback:<tier>` 未設定時) も `BUILTIN_MODEL_TIERS` に従う。
   緊急の受け皿 (gemma4) が使われると `llm_emergency_fallback` ログ + 計数 + ops 通知 (1 日 1 回)。
   2 枠の終着の状態は `uv run python scripts/check_model_end_state.py` と health-status の
   `model_end_state` で確かめる。**`MODEL_RESIDENT_ENFORCE=1` は例外上書き (SSoT は `model_registry` の `RESIDENT_EXCEPTIONS` / `RESIDENT_STEP_EXCEPTIONS`) を外し、検査が 0 件になってから立てる** (先に立てると保存が拒否される)
6. 変更履歴を `docs/llm_stack_history.md` に記録する (モデル名は AGENTS.md に書かない)
7. `uv run pytest tests/unit/test_llm_client.py` でホワイトリスト検証 (中華系排除) 通過確認
8. **`uv run python -m src.main --dry-run`** で 1 件 dry-run し品質と応答時間を確認
9. 戻し先より古いモデルは `ollama rm <old-model>` で削除する（必須）

**禁止事項**: コード内 (`src/tools/llm_client.py` など) のデフォルトモデル名を直接書き換えない。上記 API (DB の版保存) で割り当てること。

---

## 3. 開発方針

### 言語・ツール

- Python 3.12+
- パッケージ管理: **uv** (`uv add`, `uv run`, `uv sync`)。`pip` / `poetry` は使わない
- フォーマット: `ruff format`
- Lint: `ruff check`
- 型チェック: `mypy --strict` (新規モジュールは strict 必須)
- コンテナランタイム: **OrbStack** (推奨) / Colima / Docker Desktop のいずれか。`docker compose` プロトコル準拠であれば動作する

### コーディング規約

- 命名: `snake_case` 関数・変数, `PascalCase` クラス, `UPPER_SNAKE_CASE` 定数
- **型ヒント必須**: パブリック関数は引数・戻り値すべてに型を付ける
- **イミュータブル優先**: `dataclass(frozen=True)` / `pydantic.BaseModel(frozen=True)` を既定とする
- 関数 50 行以下、ファイル 400 行を目安、800 行を上限
- 早期 return でネスト 4 段以下
- マジックナンバー禁止 → `config/**/*.yaml` か定数モジュールへ

### テスト方針

- フレームワーク: `pytest` + `pytest-cov` + `pytest-asyncio`
- カバレッジ目標: **80% 以上**
- TDD を推奨 (RED → GREEN → REFACTOR)
- ディレクトリ: `tests/unit/` のみ (常時実行、`tests/unit/gates/` に自動関門テスト)。PostgreSQL の結合テストは `KUEBIKO_PG_TESTS=1` を付けて明示実行 (`@pytest.mark.pg`)。`tests/e2e/` は無い
- カテゴリ:
  - **unit**: 純粋ロジック (整形、ID 生成、プロンプト組み立て、マスクフィルタ等)。常時実行 (外部通信・`.env`・`data/` は隔離)
  - **integration**: 実 DB / 復旧等のテスト (`@pytest.mark.integration` / `@pytest.mark.pg`)
- **自動関門 (git hooks / CI)**: `scripts/githooks/pre-commit` (ruff + `tests/unit/gates/`)、`scripts/githooks/pre-push` (秘匿語 + ruff + mypy + unit + frontend)、`.github/workflows/ci.yml`

### ロギング

- `structlog` で **構造化 JSON ログ** を **stdout に出力** (12-Factor App)
- ファイルへの書き出しはしない。ログ転送は Docker / OS 側に任せる
- 履歴の検索性は **PostgreSQL (`run_history` テーブル)** で確保
- ログレベル: `DEBUG/INFO/WARNING/ERROR`
- **ログに記事本文・認証情報・メールアドレス・トークンを出力しない** (機密マスクフィルタで二重防御)

---

## 4. セキュリティ要件

下記は **絶対** の制約。違反する PR は無条件で却下:

- [ ] **中国系 LLM / Embedding を一切使用しない**
  - 禁止対象: Qwen, DeepSeek, Yi, GLM, BAAI 系 (bge-*), m3e, ChatGLM, InternLM 等
  - 理由: 本ツールの CTI 業務では中華系 APT を主要な監視対象とするため、サプライチェーンリスクとして不適切
  - **同一 Ollama インスタンスへの中国系モデル同居は許容するが、コード側で防御を必須**:
    - `src/tools/llm_client.py` の `OllamaClient.__init__` でモデル名ホワイトリスト検証
    - 禁止プレフィクス (`FORBIDDEN_MODEL_PREFIXES`): `qwen`, `deepseek`, `yi:`, `yi-`, `glm`, `chatglm`, `internlm`, `m3e`, `bge-`, `bge_`, `baichuan`, `ernie`, `hunyuan`, `minimax`, `moonshot`, `kimi`, `skywork`, `telechat`, `xverse`
    - 違反時は `LLMForbiddenModelError` で起動を中止
    - テスト: `tests/unit/test_llm_client.py` に「禁止系モデル名で例外が出ること」を必ず含める
    - **denylist はコード所有 (config 化しない)**: UI でモデル選択を編集可能にしても、この denylist が
      3層 (モデル選択 dropdown の除外 / 保存時検証 / 構築時 `validate_model_name`) で弾く。
      モデル割当は能力ティア方式 (`src/tools/model_tiers.py`, 詳細は
      [docs/model_tier_architecture.md](../model_tier_architecture.md)) — ツールが step→ティアを
      決め、ユーザはローカル API (`POST /api/v1/model-tiers`) で ティア→実モデル を割り当てる。禁止 denylist の SSoT は
      `FORBIDDEN_MODEL_PREFIXES` 一つ (dropdown フィルタは `is_model_allowed` が同じ定数を参照)
- [ ] **認証情報をコードにハードコードしない**
  - すべて `.env` (gitignore 済み) または OS キーチェーン経由
  - `.env.example` は値を空にしてコミット可
- [ ] **ログに機密情報を出さない**
  - 出力禁止: API キー, トークン, パスワード, メールアドレス, IMAP 認証情報, Discord webhook URL, 記事本文の生テキスト
  - 必要なら ID とハッシュのみ
- [ ] **外部 LLM は利用者の明示割当時のみ (2026-07-18 改訂)**
  - 既定は **ローカル LLM** (BUILTIN_MODEL_TIERS)。外部 LLM (Anthropic 等) は、利用者が
    API キーを設定し **かつ** 利用者が (評価の後に、ローカルの API で。§2 の切替手順) ティアまたは
    処理に `anthropic:<model>` / `claudecode:<model>` を明示割当した場合のみ、そのティアの処理に使われる (ツールが勝手に外部送信しない)
  - キーの保存先は **.env** (UI「設定 → モデル」の接続先パネルから設定/削除可、即時反映・再起動不要。接続先の編集は表示専用化の対象外)。
    **DB (config_store) には置かない** — 版履歴 + 日次 pg_dump backup に秘密が残留するため
  - どの LLM を使うかは**利用者に委ねる** — ローカルを捨てる判断ではない。埋込ティアは
    ローカルのみ (外部不可、validate_model_tiers が拒否)
  - 旧原則 (2026-07-18 以前):「クラウド LLM API には記事本文を送らない」— 利用者判断で改訂
- [ ] **依存関係は事前に出処を確認**
  - `uv add` 前に PyPI ページ・GitHub リポジトリの提供元を確認
- [ ] **シェル実行・ファイル書き込みを行うコードは最小化**
  - 外部入力をシェルに渡さない。やむを得ない場合は `shlex.quote` + 引数リスト形式 (`shell=False`)

---

## 5. ディレクトリ構造

```
kuebiko/
├── AGENTS.md              # 全エージェント共通の最上位ガイド (CLAUDE.md は @AGENTS.md を読むだけ)
├── README.md
├── .env.example
├── .gitignore
├── pyproject.toml
├── uv.lock
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── config/
│   └── pipelines.yaml
├── prompts/
│   └── briefing/summarizer.j2
├── src/
│   ├── __init__.py
│   ├── main.py                # CLI entry (debug 用)
│   ├── config_loader.py
│   ├── logging_config.py      # structlog → stdout
│   ├── tools/                 # Phase 1 で実装済み (Phase X-1 で RSS 一本化)
│   │   ├── article_model.py
│   │   ├── direct_rss_source.py
│   │   ├── content_extractor.py
│   │   ├── llm_client.py
│   │   └── discord_publisher.py
│   ├── storage/               # PostgreSQL (本番) / SQLite fallback (dev/tests)
│   │   ├── __init__.py
│   │   └── run_history.py     # run_history + DB アクセス層
│   ├── scheduler/             # APScheduler ラッパ
│   │   ├── __init__.py
│   │   └── scheduler.py
│   └── ui/                    # FastAPI JSON API + React SPA
│       ├── __init__.py
│       ├── app.py             # FastAPI app (lifespan で APScheduler 起動)
│       ├── api/               # JSON API
│       ├── routers/           # SPA への redirect stub + /runs (log/SSE) + /auth, /logout
│       ├── templates/         # base.html のみ
│       └── services/          # 運用サービス (ファイル編集は DB 版保存または atomic write + .bak、git commit なし)
├── frontend/                  # React SPA (Vite)
├── cloudflared/               # Cloudflare Tunnel 設定
├── tests/
│   └── unit/                  # 単体テスト + gates/ (PG テストは KUEBIKO_PG_TESTS=1)
├── scripts/
│   └── setup.sh               # OrbStack/Colima/Docker Desktop 検出 + .env 雛形複製
├── data/                      # (gitignore default-deny) backups, state, dists (DB 本体は PG named volume)
├── docs/
│   ├── deployment.md          # Docker 込みの運用ガイド
│   └── archive/
│       └── claude_code_prompts.md   # Phase 1 実装ガイド (役目終了)
└── .github/workflows/ci.yml   # CI workflow
```

各ディレクトリの責務:

- **config/**: 振る舞いを変えうる値の初回 seed 用 YAML と bespoke 設定。**運用設定の SSoT は DB (config_store) に版保存**。ファイル直編集は atomic write + `.bak` (git commit はしない)
- **prompts/**: LLM プロンプト。**Web UI から編集 (atomic write + `.bak`、git commit はしない)**
- **src/tools/**: 汎用 I/O アダプタ (RSS, Discord, Ollama, IMAP, trafilatura, embedding 等。CTI ドメイン非依存)
- **src/grok/**: Grok レポート取込 (DOM 取得、JSONL parser、Briefing 変換)。Grok 情報は通常記事と同様に triage/routing される (専用 ch grok_daily は廃止済)
- **src/cti/**: CTI ドメインメタデータ (IOC 抽出、アクター名正規化、STIX 2.1 export)
- **src/storage/**: PostgreSQL ラッパ (dev/tests は SQLite fallback)。run_history / config_store
- **src/scheduler/**: APScheduler 統合。lifespan で起動・停止
- **src/ui/**: FastAPI JSON API + React SPA (`frontend/`) の管理画面
- **scripts/setup.sh**: 初回セットアップ (Docker ランタイム検出、.env 雛形)
- **data/**: 永続データ。`.gitignore` で default-deny

---

## 6. 実装フェーズと現在地

| Phase | 内容 | 状態 |
|---|---|---|
| Phase 1 | RSS → 要約・翻訳 → Discord の最小ループ + 自動実行 (旧 Inoreader 経路は Phase X-1 で撤去) | **完了** |
| Phase 1.5 | Web UI (FastAPI+HTMX) + Docker 化 + APScheduler + SQLite history + ログ stdout 化 | **完了** |
| Phase 1.5b | SSE + DB 永続な live_log (タブ離脱に強い即時実行 UX) | **完了** |
| Phase 2 | Grok 対応 (IMAP 受信 + Playwright で本文取得) + 複数 source の統一インタフェース | **完了** |
| Phase 2.5 | Grok チャットページの DOM 抽出 (Playwright locator) | **完了** |
| Phase 2.6a | Grok 専用パーサ + LLM スキップ + セクション単位 Discord 投稿 | 完了 (JSONL 経路へ移行済) |
| Phase 3a | URL 正規化 + SHA-256 ハッシュベースの重複排除 (PostgreSQL dedup_seen_urls) | 完了 |
| Phase 3b | Embedding + PostgreSQL BYTEA + numpy コサイン類似度 (embedding ティア割当済) | 完了 |
| Phase 4 | CTI 観点メタデータ付与 (脅威アクター, MITRE ATT&CK, IOC) | 完了 (`src/cti/` で稼働) |
| Phase 5 | 責務別パッケージへの再構成 (完了) / CrewAI 化は保留・残骸撤去済 (2026-08-15) | 一部完了 |

> **翻訳の位置付け**: 本文翻訳・見出し翻訳は独立した step (`narrative` ティア) として実行する (Phase 1 当初は要約と同一プロンプトだった)。

各 Phase の完了条件:

- **Phase 1**: 完了済み (`python -m src.main --dry-run` が通り、実環境で記事取得→要約→投稿が動作)
- **Phase 1.5**:
  - `docker compose up -d` で Web UI が `http://127.0.0.1:8001` (ホスト側) に起動
  - 06:30 JST に APScheduler が cron 起動して実投稿成功 (初日成功で完了)
  - Web UI 経由での編集は DB の版保存または atomic write + `.bak` (git commit はしない)
  - 機密情報がログ・コミット・UI レスポンスに漏れていない
  - 重複投稿防止は URL 正規化 SHA-256 (dedup_seen_urls) + run_history (Phase 3 でベクトル類似度を追加)
- **Phase 2**:
  - `pipelines.yaml` の `source.type: grok_email` で Grok 通知メール経由の取得が動く
  - `scripts/grok_login.py` で初回ログイン → `data/playwright/state.json` が永続化される
  - `ArticleSource` Protocol + `build_source` ファクトリで複数 source が同一パスで処理される
  - `grok_unseen_only: false` で既読メールも対象にできる (テスト・初回キャッチアップ用)
- **Phase 3a**: 同一 URL の再投稿が起きない (UTM 等の揺らぎを正規化して SHA-256 で判定)
- **Phase 3b**:
  - 埋込モデルを設定 (先に `ollama pull`)。現在は model_tiers の embedding ティア (API で割当、画面は表示のみ) (`resolve_embedding_model`)
  - 中国系 embedding モデル (qwen-, bge-, m3e 等) は AGENTS.md §4 と同じホワイトリストで起動段階で弾く
  - 同一インシデントを扱う英語記事と日本語記事のコサイン類似度で重複扱い (hard 0.92、cluster 0.79 / 0.82)
  - embedding は PostgreSQL に float32 BYTEA で保存、numpy で全件コサイン (個人運用規模では十分高速)
  - **ChromaDB は採用しない**: onnxruntime が macOS x86_64 で不在、依存重い、個人運用規模では過剰
- Phase 4: 投稿に「主アクター」「ATT&CK ID」「主要 IOC」が含まれる
- Phase 5: エージェント協調で再現でき、各エージェントの責務がコードに反映される + 責務別パッケージ再構成済み

---

## 7. 開発時の注意事項

- **新規モジュールは必ずテストとセットでコミットする** (TDD 推奨)
- **PR/コミット前のチェック**:
  - `uv run ruff check` / `uv run ruff format --check`
  - `uv run mypy src/ tests/` (strict は既定。**tests/ も型ゲート対象** — 2026-07-21 に
    tests/ を strict clean 化して以降、`src/` だけを見ると tests/ の型ドリフトが再蓄積して
    気付けない。`scripts/` 由来のアドホック import のみ pyproject の override で
    `ignore_missing_imports`。テストの mock 属性は `cast(AsyncMock, …)` 経由で読む /
    production へ渡す fixture の返り値型は実型のまま保つ / 意図的な型不一致のみ
    `# type: ignore[code]` を理由付きで付ける、が確立パターン)
  - `uv run pytest --cov=src`
  - 認証情報・本文がログに出ていないか目視
- **main に入れる前に pre-push の検査を通す。失敗するテストを残して commit しない。**
- **置き換えの完了の定義**: 何かを置き換えた・旗を固定した場合、同じ変更 (同じ PR) で次を消す。
  1. 古い生成側  2. 読み手  3. route  4. client の method  5. prompt ファイル  6. step  7. 文書と運用手順の該当文
  8. 監視項目  9. `config/runtime_flags.yaml` の行と `docker-compose.yml`・`.env.example` の行
  10. その記号を使う test と `scripts/`
  消した名前を `grep -rn "<名前>" src tests scripts config frontend/src docs AGENTS.md` で確かめ、残りが履歴の文書だけであること。
  残す場合は理由と消す期日を `tests/unit/gates/allow/` に書く。
- **production DB は PostgreSQL** (Phase Y 以降):
  - `docker compose` の `postgres` service に named volume (`kuebiko_pgdata`) でデータ永続化
  - 127.0.0.1:5433 で host から `psql` 可能 (5433 は既存 pg と衝突回避)
  - `DATABASE_URL=postgresql://kuebiko:${POSTGRES_PASSWORD}@postgres:5432/kuebiko` env で接続
  - SQLite (旧 `data/run_history.db`) は **legacy**、 dev / tests でのみ動作 (DATABASE_URL 未設定時 fallback)
  - macOS virtiofs WAL 衝突 corruption の根本解決 (2026-05-26 cutover)
  - host から SQL access する場合は `docker exec postgres psql -U kuebiko -d kuebiko` 経由 (2026-07-31 rename 以降 user も kuebiko。旧 `cti` role は nologin)
  - **バックアップ (Phase 0 F1)**: `backup` sidecar (postgres:16-alpine) が日次 `pg_dump -Fc` を
    `./data/backups/` に出力 (14 日 rotation)。`docker compose up -d backup` で起動、
    `docker logs backup` で成否確認。復元は `scripts/restore_db.sh <dump>`。
    named volume は corruption は防ぐが volume 削除/disk 障害は防げないため別 backup が必須
    (外部の写しは `scripts/offsite_backup.sh`)
- **scheduler 起動時刻前後でのコンテナリビルドを避ける**:
  - cron 起動時刻の直前 / 実行中の `docker compose up -d --build` は in-flight
    subprocess を `cancelled by shutdown` で殺す。
  - **実行時刻の SSoT は DB (job_registry の schedule override)** — UI「ジョブ管理」(`/app/schedule`) または
    `curl -s http://127.0.0.1:8001/api/v1/jobs | python3 -m json.tool` で next_run_at と実行中ジョブを確認してからデプロイする (この文書に時刻表を複製しない)。
  - **安全なデプロイ**: `scripts/deploy_app.sh` を使う (`hourly-collect` は毎時 :00 起動で最大 58 分、`hourly-upkeep` は :30 起動で最大 32 分のため、実行中ジョブの有無を確認し朝夕ブリーフと深夜バッチ帯を避ける)。
  - shutdown graceful wait (30s 既定) は実装済だが、長時間 LLM 推論中の救済は限定的
  - 影響時間: `PIPELINE_TIMEOUT_SECONDS` 既定 1800s (override: synthesis 2400s, recap 2700s, spotlight 6000s)
- **新しい分析列 / entity_type / タグを追加する PR の必須 3 点セット** (有機的結合監査
  2026-07-12 の規約、R2/R3 恒久対処):
  1. **消費者を 1 つ以上同時に実装** (表示/フィルタ/KPI のいずれか。write-only 列を作らない)
  2. **fill-rate 週次監査へ登録** (`src/ui/services/fill_rate_audit.py` の METRICS に 1 行)
  3. **ラベルは SSoT を参照** (intent/nation=`src/cti/diamond_model.py`、sector=
     `config/cti/victim_sectors.yaml`、victim 国=`config/cti/countries.yaml`、日本判定=
     `src/cti/japan_relevance.py`、キーワード照合=`src/cti/keyword_match.py`。複製辞書を作らない)
- **投資の継続判定は「出荷した測定済みの利得」で書く。「作った部品の数」で書かない**
  (2026-08-22、較正格子の post-mortem 2R-H7): 「N 週で cutover した部品がゼロなら撤退」型の
  ゲートは、**判定当日に設計論拠だけの cutover を 1 件足せば自己充足する** (実際に起きた)。
  継続の条件は「本番の出力が測定可能に良くなった件数」に置く。
- **収集量を重要性の代理にしない** (第 3 回独立レビュー #4): 言及量の急増 (日次バースト等) は
  **収集網の観測**であって重要性の定義ではない。主経路の triage は平らな基準 (`triage_rubric`) を使い、PIR 注入プロンプトは `force_pir` (geo rescue) のみ。バースト類を配信・重要度・記事選抜へ効かせると収集量が重要度判定を上書きする。
  境界は `tests/unit/test_burst_boundary.py` の import 関門が固定する (表示経路からのみ参照可)。
- **時系列の集計は「事象時刻」で行う。DB へ書いた時刻を事象時刻に使わない** (2026-08-22 根治):
  `article_entities.created_at` は entity 行を書いた時刻であり、バックフィル (再抽出 /
  別名昇格 / intent・axes backfill) は過去記事へ当日の日付で書くため事象時刻にならない。
  実測で言及の 44.3% が 1 日超・34.4% が 7 日超ずれ、週次 FC3 spike の 44% が偽陽性、
  日次バーストは単日最大 42 件の幻を出していた。錨の SSoT は
  `src/storage/event_time.py` (`EVENT_TS_EXPR` / `DEDUP_ARTICLES`: 公開時刻・取込で上限・欠損は取込時刻、articles は同一 article_id が複数行ありうるため fan-out 防止)。
  不変条件は `tests/unit/test_event_time_anchor.py` が固定する。
  **時間尺度を変えてデータ源を再利用するときは、必ず時刻意味論を再検証する** —
  週次 8 週窓では均されて見えない歪みが、日次窓では支配的になる。
- **本番コンテナ (kuebiko) を `docker stop` / `docker compose stop` しない。** GPU を空けるときは `scripts/prod_pause.sh` (M4。`pstop.py` を置き換える) でジョブだけを止める。停止には必ず期限が付く (`data/maintenance_pause.json` の `until_epoch`、最長 4 時間)。デプロイは `scripts/deploy_app.sh`。コンテナの停止が要る作業は利用者の承認を取り、終わりの時刻を先に伝える。
- **新しい見張りは heartbeat の文字列を足さない。** `src/ops/findings.py` の Monitor として key・重要度・条件・直し方を書いて登録する。
- **事象のメンバー行 (`event_item_members`) と `event_items.merged_into` を書き換える操作は `src/ui/services/eventnews_merge_undo.py` と `scripts/retro_split_events.py` だけを通す** (SQL で直接書き換えると `event_merge_decisions.undone_at` に印が付かず、毎時の統合で再び結ばれる)。
- **デプロイは `scripts/deploy_app.sh` で app service 限定で行う**: `docker compose up -d --build` を全 service に
  かけると **tunnel が毎回再作成され quick tunnel の URL が変わる**。app のみ更新するときは
  `scripts/deploy_app.sh` (`kuebiko` と `readonly` のみ) で tunnel を触らない。named tunnel の token は UI (接続タブ → `data/mobile_tunnel/` 配下のファイル) で設定する (`.env` の `CLOUDFLARE_TUNNEL_TOKEN` は移行フォールバック)。手順は
  [docs/mobile-access.md](../mobile-access.md)
- **detect ML と毎時の台帳再評価 (2026-09-17)**: 新規追跡の候補は ML (`config/models/detect_model.json`、
  審判ラベルで学習) が上位 30 件に絞り (09-18 に 15 → 30)、claim の選定は LLM に残す (`DETECT_ML_PREFILTER`、0 で従来)。
  更新すべき台帳が繰り越されないよう、毎時保守チェーンに増分再評価の段 (6 件/時、開設なし、
  `LEDGER_REASSESS_HOURLY`) を置く。**候補数 (30) / 開設上限 (8/run、ML 和集合込みで 12) / 更新上限 (12/run + 毎時 6) /
  報告の幅 (render 側) は別物**で、混同しない。設計と実測は
  [docs/research/llm_training/SYNTHESIS.md](../research/llm_training/SYNTHESIS.md) §47-48
- **旗 (環境変数) の現在値・既定・判定期日の SSoT は [config/runtime_flags.yaml](../../config/runtime_flags.yaml)** (2026-11-27):
  コードの既定 (`code_default`)・compose の既定・本番の現在値 (`prod_expected`)・状態 (final/shadow/off/judging)・
  判定期日 (`decide_by`) を 1 旗 1 項目で持つ。`tests/unit/test_runtime_flags_registry.py` が src/ の走査
  (`src/tools/flag_scan.py`) と docker-compose.yml との整合を検査し、日次ハートビートが本番値のずれと期日超過を知らせる
  (`src/ops/flag_drift.py`)。[docs/changelog_flags.md](../changelog_flags.md) は**変更の履歴 (変更ログ)** で、現在値の記載は registry を優先する。旗を足す・値を変えるときは registry も更新する。
- **挙動の変更と戻し方の履歴 (変更ログ)** は [docs/changelog_flags.md](../changelog_flags.md) (旧 §7 の巨大な表。2026-12-19 に移動)。**旗を足す・値を変える・挙動を変えるときは、その表に 1 行足し、[config/runtime_flags.yaml](../../config/runtime_flags.yaml) も更新する**。現在値は registry が SSoT で、表は変更の履歴。
- **評価 (s20 等) を本番コンテナの中で回さない** (2026-09-27): GPU を取り合って RSS 取得が段の上限を超え、
  後続の段が「実行中」で 0 秒成功扱いになった。評価は使い捨てコンテナで、本番を止めるか空き時間に流す
  (`data/mlx/eval_s20.sh` の型)。Ollama の並列スロット (`OLLAMA_NUM_PARALLEL`) は本番では 1 のまま
  (大記事で利得ゼロ・timeout 悪化、2026-08-17)
- **依存追加は最小化**: 標準ライブラリで足りるものを安易にライブラリ化しない (YAGNI)
- **Discord Webhook の取り回し**: チャンネル別に `DISCORD_WEBHOOK_ALERT` / `_BRIEF` / `_WATCH` / `_OPS` / `_JAPAN_WATCH` の 5 本を `.env` に保持。`AppConfig.discord_webhooks: dict[str, str]` としてロード
- **ホストで時刻を見るスクリプトは `export TZ=Asia/Tokyo` を先頭に置く。LaunchAgent は分だけの指定 + スクリプト側で日本時間を判断する** (利用者が海外に滞在し Mac の時間帯を現地にするため、10-25。mirror の「日本時間 2:50 から 3 時間ごと」は毎時 :50 起動 + `deploy_site.sh` の `KUEBIKO_SCHEDULED_MIRROR` 判定)
- **コミット前に `data/`, `.env` が含まれていないことを確認** (gitignore + `git status` 目視)
- **コーディングは日本語コメント可、識別子は英語**

---

## 8. 参考資料

### モデル / ランタイム
- Ollama: https://ollama.com/
- Gemma 公式: https://ai.google.dev/gemma
- multilingual-e5-large-instruct: https://huggingface.co/intfloat/multilingual-e5-large-instruct
- OrbStack: https://orbstack.dev/

### ライブラリ
- uv (Astral): https://docs.astral.sh/uv/
- FastAPI: https://fastapi.tiangolo.com/
- HTMX: https://htmx.org/
- APScheduler: https://apscheduler.readthedocs.io/
- trafilatura: https://trafilatura.readthedocs.io/
- Playwright for Python: https://playwright.dev/python/
- ChromaDB: https://docs.trychroma.com/
- structlog: https://www.structlog.org/
- CrewAI: https://docs.crewai.com/

### CTI フレームワーク
- MITRE ATT&CK: https://attack.mitre.org/
- STIX 2.1: https://oasis-open.github.io/cti-documentation/stix/intro
- BLUF (Bottom Line Up Front) ライティング: https://en.wikipedia.org/wiki/BLUF_(communication)

---

## 9. やらないこと (Out of Scope)

- **外部 LLM への無断送信**。外部 LLM (Anthropic 等) は利用者がティア割当で明示選択した
  場合のみ使用可 (§4、2026-07-18 改訂)。既定はローカル LLM で完結
- **中国系モデル / Embedding の利用** (§4 参照)
- **Discord 以外への配信** (Slack / Teams / メール等)。必要になった時点で別途検討
- **マルチテナント化 / 他ユーザーへの提供**。本プロジェクトは個人運用専用
- **収集した記事の再配布**。要約と引用 URL に留める — **匿名で読める公開面 (Tier0) の話**
  (2026-08-29 線引きを明確化)。ローカル (Tier2) だけが本文を持つ。**アドバンスド (旧「写し」、
  2026-10-05 に公開サイトと同じドメインの `/app` へ統合) は 2026-10-04 に匿名公開へ変えた
  (利用者判断)** ので本文を持たない (要約・出典 URL のみ)。あわせてメモ・購読ソース・実行時のフラグ・Grok も写さない (配信チャンネルの公開名と順、PIR・SIR・将来予測は出す)。
  関門は面ごとに独立している (標準面は `scripts/export_public_site.py` の
  `_FORBIDDEN_KEYS`、アドバンスドは `scripts/export_mirror.py` の `_final_gate`: 本文・メモの欄や
  外した endpoint が 1 つでも残れば書き出しを失敗させる) ため、片方を緩めても他方は緩まない。
  **同一ドメインへ統合してもこの関門は無関係** — `/app` 配下はあくまで `data/mirror_dist`
  (アドバンスド専用の書き出し) をそのまま置くだけで、標準面の書き出しとは混ざらない
- **アプリ本体のクラウドへのデプロイ** (AWS/GCP/Azure)。アプリはローカル常駐。公開サイトの静的配信だけ Cloudflare Pages
- **Web UI (write 可能 instance) の外部公開**。port 8001 の full instance は 127.0.0.1 のみバインド、LAN/外部からの到達を不可とする (§12)。`readonly` instance (port 8002 + `READ_ONLY=1`、一部 POST と `READ_ONLY_ALLOW_REMOTE_WRITE=1` 時の DB 系 write を除き 403) のみ Cloudflare Tunnel 経由の外部公開を許容する
- **ローカル Web UI 側の独自認証実装** (公開 `readonly` 面は Cloudflare Access の JWT 検証で防御、§12)
- **launchd をアプリ内スケジューラの代わりに使うこと**。スケジューラはアプリ内 APScheduler、コンテナ起動は
  Docker ランタイムの auto-start に任せる。LaunchAgent の例外 = bridge・mirror・公開サイト・週次裁定・watchdog (`scripts/install_*launchagent.sh`)
- **収集と速報は毎時。定時のまとめは朝夕 (時刻の SSoT は DB の job 定義)** (ミリ秒単位の常時ストリーム配信は行わない)

---

## 10. 解決済みの方針判断 (記録)

過去の検討で結論が出た事項。再検討時にコンテキストを失わないよう履歴として残す。

### Docker 化 (採用、Phase 1.5)
- **動機**: 常駐 Web UI のホストとして必要となった
- **構成**: ホストネイティブ Ollama (Metal 加速) + Docker Compose の 6 service (`kuebiko`, `readonly`, `postgres`, `backup`, `tunnel`, `claude-bridge`)
- **launchd 不採用の理由**: cron は APScheduler、起動は `restart: unless-stopped` + Docker auto-start で完結。launchd は冗長
- **コンテナランタイム**: OrbStack 推奨 (Apple Silicon ネイティブ、起動 2 秒、メモリ ~200MB)。Colima / Docker Desktop も可
- **Linux 移植性**: ホストネイティブ Ollama を Linux ネイティブ Ollama に置き換えるだけで `docker compose up -d` がそのまま動く

### Web UI 採用 (採用、Phase 1.5 → React SPA 移行済)
- **動機**: 設定編集 / 動作管理 / ログ可視化 / プロンプトチューニングを長期運用で楽にする
- **スタック**: UI は React SPA (`frontend/`) + FastAPI JSON API (Phase 1.5 初期は HTMX + Jinja2 だったが React SPA に移行済)
- **判断根拠**: 3〜5 年運用、API 再利用性、テスト容易性が決め手

### 外部 LLM の開放 (採用、2026-07-18)
- **動機**: 品質向上余地の大きい処理 (synthesis narrative / 分析チャット) で外部 LLM を選べるようにする
- **原則**: どの LLM を使うかは**利用者が選ぶ**。既定はローカル Ollama のまま
  (ローカルを捨てる判断ではない)。外部はティアに `anthropic:<model>` を明示割当した場合のみ。
  **2026-10-24 改訂: 割当の操作は UI の選択から API (§2 の切替手順、ローカルのみ) へ移った**。
  「設定 → モデル」タブは表示専用で、処理ごとの実際のモデル (外部の処理に印) を一覧するだけ。
  「利用者の明示割当時のみ」の方針は不変 — 割当の入口が変わっただけで、ツールが勝手に外部へ送らない
  (割当の変更を遠隔から受け付けない分、方針はむしろ堅くなった)
- **実装**: `src/tools/anthropic_client.py` (LLMClient 抽象の Messages API 実装、httpx 直・SDK 非依存)。
  factory は `model_tiers.build_llm_for` の prefix dispatch。API キーは `.env` の `ANTHROPIC_API_KEY`
- **不変の制約**: 中華系 denylist はプロバイダ横断で維持 / 埋込ティアはローカルのみ /
  API キー・プロンプト本文をログに出さない

### robots.txt の尊重 (保留)
- **現状**: `src/tools/content_extractor.py` は意図的に無視 (個人利用前提、配信は要約 + 引用 URL のみ)。中立 UA の設定あり。頻度増・公開のトリガーは既に発生済のため、取得先から明示的な禁止連絡があった場合に再評価する

---

## 11. ローカル管理画面

### スコープと配置基準
- **UI は React SPA (`frontend/`)** + FastAPI JSON API。画面の構成・所属は `frontend/src/components/nav.ts` の `NAV_GROUPS` と `frontend/src/pages/ConfigPage.tsx` が SSoT。
- **配置の判断基準 (2026-09-16 改訂) = 読む面と書く面を分ける**:
  **専用ページは閲覧のみ** (状況・生成物・KPI・根拠)、**定義の変更はすべて設定カテゴリ**。
  - 移設対象は「**定義**の変更」= 作成/編集/削除/有効化/しきい値。
    **実行・再生成は閲覧面に残す** (古いと気付いた面でその場で直せることに意味がある)。
    **承認キュー・メモも閲覧面に残す** (判断対象を見ながら行う作業で、定義の変更ではない)。
  - 各編集画面は **①効果 (preview) ②参照関係 ③成績 (KPI)** を揃えて出すこと。閲覧ページからは編集への**リンクを置く**。
  - ファイル編集 (prompts/.env) は atomic write + `.bak` (git commit はしない)。運用設定は DB (`config_store`) に版保存。
  - 移設計画は [docs/settings_consolidation_plan.md](../settings_consolidation_plan.md)。
- **死活監視**: 専用ページ `/health` は 2026-07-24 廃止。疎通状態は各対象画面の疎通ドット + ダッシュボードの死活 widget に統合 (API `/api/v1/health-status` は存続)

### 技術スタック
- UI は React SPA (`frontend/`) + FastAPI (uvicorn) + APScheduler + PostgreSQL
- 複数 Docker service (`kuebiko`, `readonly`, `postgres`, `backup`, `tunnel`, `claude-bridge`) で運用
- 公開 `readonly` 面は Cloudflare Access の JWT 検証で防御 (§12)

### live_log 設計 (Phase 1.5b)

- **DB 永続化**: subprocess の stdout を 1 行ずつ `run_logs(run_id, seq, ts, stream, line)` に書き込む
- **SSE 配信**: 実行中は `RunRegistry` (in-process pub/sub 具象クラス) で接続中のクライアントに増分配信
- **再接続耐性**: HTML5 EventSource の `Last-Event-ID` ヘッダで途中の seq から再開
- **クラッシュ復旧**: 起動時に `status='running'` のまま残った run を `failed` に倒す
- **retention**: `run_logs` の保持は `RUN_LOGS_RETENTION_DAYS` (既定 30 日)。日次の衛生バッチで purge
- **行数上限**: 1 run あたり 5000 行で打ち切り、超過時は `log_truncated=1` を立てる
- **行サイズ上限**: 8KB 超は末尾を切り詰め `... [truncated]` を付与

---

## 12. Web UI セキュリティポリシー (Phase 1.5 必須)

- [ ] **127.0.0.1 のみバインド**: docker-compose の `ports` は `127.0.0.1:8001:8000` 固定 (ホスト 8001 → コンテナ 8000)。LAN/外部公開禁止
  - **例外: readonly mobile 公開 (Phase Diamond verify-mobile)**: 別 service `readonly` を `127.0.0.1:8002:8000` で起動 (full instance とは別 container、`READ_ONLY=1` 環境変数)。FastAPI middleware が例外 (分析チャット・記事翻訳・ジョブ即時実行 proxy・`READ_ONLY_ALLOW_REMOTE_WRITE=1` 時の許可 DB 系 write) を除く POST/PUT/PATCH/DELETE を 403 で block。Cloudflare Tunnel は `http://readonly:8000` を HTTPS で外部公開する (⚠ DB・config ボリュームは full と共有しているため「物理的隔離」ではない — 公開されているプロセス側で関門を掛ける構成)。詳細手順は [docs/mobile-access.md](../mobile-access.md)
  - **層は「鮮度の契約」で分ける (2026-08-29 再定義)**。認証の強さではなく、
    *いつ時点の情報か* が層を決める。アカウントも層ごとに分ける (Access のポリシーは
    ホスト名単位なので、運用画面用と別アカウントを当てられる):
    | 層 | 面 | 鮮度 | 到達 |
    |---|---|---|---|
    | Tier0 | 公開面 (Pages、標準 `/news` + アドバンスド `/app`) | 標準は毎時・アドバンスドは 3 時間ごと | 匿名 |
    | Tier2 | リアルタイム (運用画面) | 常に最新 | 127.0.0.1 / tunnel (運用アカウント) |
    - ⚠ **2026-10-05: アドバンスド (旧「写し」) を公開サイトと同じドメインの `/app`
      配下へ統合した**。旧 Tier1 (別ドメイン `mirror.kuebiko.example` に匿名公開) は
      廃止 — 旧ドメインは `scripts/deploy_mirror_redirect.sh` が配る 301 リダイレクト
      だけが残る (`/app/* → <公開ドメイン>/app/:splat`、それ以外は `/app` へ)。配信は `scripts/deploy_site.sh`
      が標準面 (`data/public_site_dist`) とアドバンスド (`data/mirror_dist`) を 1 つの Pages プロジェクトへまとめて出す。
      **アドバンスドの静的ファイルは `/adv/`、画面の URL は `/app/…`** (`/app/* → /adv/` の
      書き換え)。⚠ `/app/` の下にファイルを置かない — Pages の書き換えは実在のファイルより先に
      当たり、資産まで HTML に化けて真っ白になる (2026-10-05 本番で確認)。`/app/* → /app/index.html`
      は行き先が同じ規則に当たるため「無限ループ」として捨てられる。定期配信の 2 本は
      ロック (`data/.deploy_site.lock`) で 1 本ずつ走る。片方の LaunchAgent
      (標準=毎時 `scripts/install_public_site_launchagent.sh` / アドバンスド=3 時間ごと
      `scripts/install_mirror_launchagent.sh`) が動いても、もう片方の dist は直前のまま
      組み込まれる — いずれかの dist が無ければ配信自体を失敗させる (半分だけの
      配信を防ぐ)
    - **アドバンスドは Mac 不達時の継続**が目的。ライブの代わりではない。画面上部に
      「○○時点の情報」を常時出す (`MirrorBanner`) — **古いことではなく、古いと
      分からないことが危険**。書き出しは `scripts/export_mirror.py`
    - **アドバンスドの記事・事象の詳細は束 (`/adv/data/shards/<kind>/<NNN>.json`) で配る**
      (2026-11-28)。1 件 1 ファイルだとファイル数が件数に比例し Pages の 1 デプロイ
      20,000 ファイルに当たる。束の規則は `export_mirror.shard_index` と
      `frontend/src/api/mirrorShards.ts` の対 (両側のテストが同じ値を固定)
    - tunnel は**層ではなく到達手段**。compose の tunnel は `readonly` コンテナに到達する経路で、
      畳まない (認証済み遠隔操作と、写せない情報 — host-watchdog の
      現在状態など — のために要る)
    - **標準とアドバンスドはヘッダの「標準 / アドバンスド」切替で互いに導線を持つ
      (2026-10-04 導入。2026-10-05 に同一オリジン化したため、導線は常に相対パス
      `/news` ⇄ `/app` で有効 — ビルド時のオリジン注入は不要になった)**。
      id をまたいだ詳細同士の対応付けはできない (標準面は事象ニュース単位の id、
      アドバンスドの `/app/article/{id}` は構成記事単位の別 id 空間で、アドバンスド
      自体も事象ニュース詳細への URL ルートを持たない) ため、常に相手サイトの
      トップへ落とす (`frontend/src/utils/siteSwitch.ts`)。運用画面 (Tier2) への
      導線はここには無い — Tier2 は認証済み運用者専用で、匿名公開面から直接は出さない
    - Access の Path 設定は公開ドメイン側に影響しない — 公開 Pages プロジェクトは
      `/auth` を一切持たず (匿名公開のみ)、Cloudflare Access は運用画面専用ドメイン
      (`ops.kuebiko.example`) の `/auth` にだけ適用する。⚠ 公開ドメインに Access を
      掛けると標準・アドバンスド両方が匿名で読めなくなる (§12 の前提が壊れる)
  - **公開 instance の到達範囲は 3 層 (2026-08-01)**。SSoT は `src/ui/read_only_policy.py` **1 箇所**:
    **匿名の GET は `PUBLIC_GET_ALLOWLIST` にある path だけ (default-deny、`src/ui/read_only_policy.py`)。匿名に出すものだけ allowlist に足す。足さなければ認証が要る。**
    **Tier0 匿名** = `PUBLIC_GET_ALLOWLIST` の GET と SPA / **Tier1 認証済み (Cloudflare Access)** = 全 GET の閲覧 +
    ジョブ即時実行 (`POST /api/v1/jobs/{id}/run`) + 分析チャット・記事翻訳 (`READ_ONLY_ALLOW_REMOTE_WRITE=1` 時は `REMOTE_WRITE_ALLOWLIST` の DB 系 write も開放、既定 0) / **Tier2 ローカル専用** = それ以外の全 write。
    - frontend の `nav.ts` `fullOnly` は**表示上の隠蔽にすぎない** — 遮断の実体は常にサーバ側の
      `PUBLIC_GET_ALLOWLIST` (default-deny)。新しい GET は既定で閉じる。
    - Tier1 の通常 write (既定旗 `READ_ONLY_ALLOW_REMOTE_WRITE=0`) はジョブ即時実行・分析チャット・記事翻訳の 3 つ。readonly は scheduler を起動しないため、
      認証済みの `POST /api/v1/jobs/{id}/run` は full instance (`FULL_INSTANCE_URL`) へ
      narrow proxy する。**write の実行主体は常に full** で §12 の境界は不変。
    - **遠隔 write (2026-08-29 に開放、`READ_ONLY_ALLOW_REMOTE_WRITE=1`)**: 認証済みの
      設定変更を遠隔から行えるようにした。既定値は 0 のままで、`.env` で明示的に開ける。
      開けると防御が「公開プロセスが write を持たない」という構造から「Access の設定が
      正しいこと」へ移る。その移動を、以下の 4 つで受け止めている:
      - **線引きは書き先が DB かファイルか** (利用者判断)。DB 由来の運用設定は
        版履歴が残り revert できる (`config_history._KNOWN_KEYS` がその名簿)。
        ファイル由来 (.env / raw YAML / .j2 直編集 / actor_aliases.yaml /
        Playwright state) は版管理が無く、readonly では :ro マウントで物理的にも
        書けない。許可は `REMOTE_WRITE_ALLOWLIST` に **1 行ずつ明示**し、
        **未登録は拒否** (fail-closed) — 見落としは「遠隔で書けない」に倒れる。
        ⚠ 前方一致でまとめない。`/api/v1/channels` を前方一致で許すと
        `/api/v1/channels/{id}/webhook` (資格情報) まで巻き込む
      - **実行主体は常に full instance へ転送** (`_proxy_write`)。readonly 自身に
        書かせると (a) scheduler 不在でジョブ計画の変更が届かない (b) :ro マウントで
        ファイル書き込みが落ちる (c) §12 の構造が崩れる。転送なら readonly は
        **口を持つだけで能力は持たない**
      - 資格情報 (`CREDENTIAL_WRITE_PATHS`: anthropic-key / claudecode-token /
        endpoint-key / ollama-url / channels の webhook) は **flag に関わらず遮断**。
        webhook URL は URL の形をしているが**それ自体が資格情報**
      - すべての遠隔 write を `access_audit` に記録してから通す。名簿に無い write の
        拒否も記録する。**追えない遠隔 write は開いていないのと同じくらい危険**
      frontend の `canEditOperationalConfig` は**表示上の出し分けにすぎない** —
      遮断の実体は常にサーバ側の名簿 (`fullOnly` と同じ関係)
    - 認証は Cloudflare Access (`/auth/*` にのみ適用) の JWT を JWKS 検証 (`src/ui/services/cf_access.py`)。
      **fail-closed** (署名不正・期限切れ・aud/iss 不一致・鍵取得失敗はすべて未認証)。
      `.env` の `CF_ACCESS_TEAM_DOMAIN` / `CF_ACCESS_AUD` を消せば Tier1 が消えて従来挙動に戻る
    - **認証の監査証跡は DB (`access_audit`) に残す (2026-08-02)**。記録するのは
      `authenticated` (成功) / `rejected` (資格情報を提示したが検証失敗) / `tier1_write`
      (即時実行) の 3 事象。**成功も必ず記録する** — 失敗しか残さないと「認証層が
      使われている」と「一度も使われていない」を区別できない (実際に誤判定した)。
      **stdout だけでは監査にならない** (デプロイのコンテナ再作成とログローテーションで
      消える。同日 40 時間分を実際に失った)。§4 により **email は保存しない**
      (識別は subject の SHA-256 先頭 12 桁)。参照は `GET /api/v1/access-audit`
      (`PUBLIC_GET_ALLOWLIST` 外 = 匿名 403)、retention 180 日
- [ ] **編集対象 allowlist**: `prompts/**/*.j2`, `config/**/*.yaml`, `.env` のみ。それ以外のファイルは Web から編集不可
- [ ] **シークレットマスク**: `.env` 表示時に常に「先頭 4 文字 + ***」(structlog の機密マスクと同形式)
- [ ] **編集前バックアップ**: ファイル編集前に同階層 `*.bak` を必ず生成
- [ ] **入力検証**: pydantic スキーマで検証 → atomic rename で書き出し
- [ ] **危険操作の確認**: 本番投稿や主要編集画面では確認ダイアログを挟む (注: `ConfigPage.tsx` のプロンプト・raw YAML・システム保存は確認なし)
- [ ] **編集履歴は DB / .bak で残す (git auto-commit は廃止)**: 稼働中のアプリが開発 git
      リポジトリにコミットするのは anti-pattern のため廃止。**運用 config (routing / source_quality /
      PIR / channels / match_lists / ソース feeds・watchers・scrapers) は DB (config_store,
      app_config_versions) を SSoT とし保存ごとに版履歴を残す**。yaml は初回 seed 専用 (git 追跡 =
      ツール同梱の既定)。履歴/revert は `/api/v1/config-history/{key}` (whitelist は config_history.py
      `_KNOWN_KEYS`)。その他のファイル編集 (prompts/.env) は atomic write + `.bak` のみ (git 非介在)
- [ ] **死活通知**: 日次の死活通知は ops チャンネルへ送信
- [ ] **コンテナ非 root 実行**: Dockerfile で `USER 1001:1001`
- [ ] **既存 §4 機密マスクを Web UI レスポンス全体にも適用**: 特にログ表示、history 詳細表示で URL 以外の機密値を含めない
- [ ] **path traversal 防止**: 編集対象パスは Path.resolve() してから許可ディレクトリ配下を確認
- [ ] **live_log 機密マスク二重防御** (Phase 1.5b): subprocess 側 structlog の `mask_sensitive_processor` を必ず通すことを前提に、`run_logs` 永続化時にも 8KB 切り詰めで暴走を抑える。CLAUDE.md §4 の禁止項目 (api_key / token / password / secret / authorization / cookie / webhook) は subprocess 経路でも漏れない

---

## 13. PIR-driven architecture (Phase Diamond verify-pir-driven)

CTI doctrine の中心概念 **PIR (Priority Intelligence Requirements)** を tool の
first-class entity として扱う仕組み。詳細は [docs/pir_system.md](../pir_system.md)。

### 設計原則

1. **PIR is canonical intent**: PIR の description が user の意図、
   structured fields (keywords / actors / sectors / countries / feed_titles) は
   LLM compile された中間表現。description 編集で再 compile 可能。
2. **PIR=関心の定義と評価 / routing=配信 (2026-06-13 役割分離)**: PIR は
   「何を集め・何を重要とし・何を語るか」を駆動し、配信チャンネルの決定権は
   routing rules が専属で持つ。主経路の triage は平らな基準 (`triage_rubric`) を使い、
   PIR 注入は `force_pir` (geo rescue) のみ。旧 R0 (PIR `target_channel` に
   よる channel 直接 override) は一度も発動せず、緊急度
   ベースのチャンネル体系と噛み合わないため撤去 (過去データの target_channel
   キーは `loader.strip_legacy_pir_keys` が読み捨てる)。
3. **Shadow mode**: 自動 PIR 提案などの高度機能は観察期間で必要性を判断してから採用。

### 統合 layer

| Layer | PIR 注入 | fallback |
|---|---|---|
| triage | 主経路は平らな基準 (`triage_rubric`)。PIR 注入プロンプトは `force_pir` (geo rescue) のみ | `_build_prompt_legacy_hardcoded()` (有効な PIR が 0 件か、high 基準が空のときだけ) |
| synthesis | `generator.py._render_prompt()` が `pir_context` を Jinja に注入 | 空 list (legacy 挙動) |
| Spotlight | DB の PIR (`spotlight.enabled=true`) から自動生成 | デフォルト無効 |

routing への直接注入は無し (R0 撤去済)。記事 × PIR の対応は post-hoc に
`src/pir/evaluator.py` が計算する (daily focus / KPI / 情報フロー画面)。有効な PIR の一覧・件数は `GET /api/v1/pir` で確認する。

### 緊急 rollback

環境変数の切り替えはない (2026-12-25 に撤去)。原因ごとに戻す。
- PIR の編集が原因: `GET /api/v1/config-history/pir` で版を確かめ、
  `POST /api/v1/config-history/pir/revert` に `{"version": <戻し先>}` を送る。次の実行から反映。
- triage の指示文の編集が原因: 同じ手順を key `triage_rubric` で行う。
- モデルが原因: §2 の「LLM モデルの切替手順」の 5。

### PIR Spotlight (Phase Diamond verify-spotlight)

global synthesis (P+M+E+S+I+T 横断) と棲み分ける **PIR 縦断 narrative**。
DB (`config_store`, key=pir; `config/delivery/pir.yaml` は初回 seed) の `spotlight.enabled=true` な PIR ごとに毎日 (直近 7 日窓で)
narrative を生成し、脅威状況ページおよび SIR 詳細に表示。

- **pipeline**: `pir-spotlight` (毎日、直近 7 日窓。2026-08-29 に週次から変更。時刻は job_registry が SSoT)
- **LLM**: narrative ティア (`Step.PIR_SPOTLIGHT`)
- **構造**: headline (150-280 字、actor+TTP+標的) + key_events (5-8 件) + outlook (600-1000 字、4観点 a/b/c/d)
- **DB**: `pir_spotlight` table (pir_id × period_type × period_start で UPSERT)
- **API**: GET `/api/v1/spotlight`、`POST /api/v1/spotlight/{id}/regenerate`
- **対象 PIR**: `GET /api/v1/pir` で確認 (件数や PIR id の一覧はここに複製しない)

### PIR Daily Focus (Phase Diamond pir-daily-focus)

Spotlight (narrative。現在は毎日・直近 7 日窓) の **daily 版**。全 enabled PIR の直近 24h match を
PIR ごとに section + 上位 3 article + LLM 1-2 文要点 で集約、brief ch に 1 post。

- **pipeline**: `morning-brief` に統合 (時刻の SSoT は DB の job 定義)
- **対象**: enabled な全 PIR (`GET /api/v1/pir` で確認)、24h match (importance ≥ medium) >= 1 件のみ
- **LLM**: per-PIR で 1 call、fast ティア (`Step.PIR_DAILY_FOCUS`)
- **出力先**: brief ch (朝の通読チャンネル)、Discord 4096 字超は auto-split

---

## 14. 複数のエージェント (Antigravity / Claude Code) で開発するときの決まり

**2026-12-24 から、計画・開発・教師の作成・モデルの学習と評価まで、作業環境は Antigravity に一本化する** (12-19 の「設計とセカンドオピニオンは Claude Code の会話で」を改訂)。Claude は bridge 経由で呼び出す。Claude Code の会話を使うときも、**どちらも同じ AGENTS.md・docs・テストを SSoT にする**。

- **役割**: 計画・開発・テスト・調査・教師の作成・学習・評価の実行は Antigravity。Claude は**呼び出される側**で、教師の生成と判定、設計の相談、別視点のレビューを受け持つ。どちらが書いたコードも §3 の規約とテストで同じ基準に通す。
- **Claude の呼び出しはホストの bridge (`http://127.0.0.1:8010`) だけを使う** (2026-12-24 利用者)。**Antigravity のモデル選択にある Claude は使わない** (枠が少なく作業が終わらない)。`run_workflow` などのサブエージェントに Claude を継承させるのも同じ枠なので不可。
  - 相談・レビュー: `scripts/ask_claude.py` (例は [引き継ぎ書](../handoff/antigravity_migration_1219.md) §7)。bridge はツールなしの 1 往復なので、**Claude はリポジトリを読めない**。要るファイル・差分は `--file` か標準入力 (`--stdin`) で渡す。`.env` と `CLAUDE.local.md` は渡さない。
  - 教師の生成・判定 (大量): `src/tools/claude_code_client.py` の `ClaudeCodeClient` に `bridge_url="http://127.0.0.1:8010"` を渡す (`.env` の値はコンテナ内の名前で、ホストからは届かない)。**作業名 (`CLAUDECODE_USAGE_TAG`、英数字と `_ . : / -` だけ)・費用の上限・途中再開**を必ず付ける。クライアントに上限の機能は無い。`usage_recorder` で費用を累計し、**呼び出し側のループで判定して止める** (`usage_recorder` の中の例外は握りつぶされる)。
  - 開始前に `uv run python scripts/ask_claude.py --health` で疎通と使用量を見る。使用量は bridge の自己集計で、**契約の枠の残りは分からない**。大量の実行は利用者の承認の後に行う。
  - 拒否されたら、同じ依頼を送り直し続けない。件数を記録して利用者に報告する。別のモデルに替えると判定の基準も変わるので、替えるときは同じ行で一致率を測ってから。
- **指示ファイル**: **AGENTS.md が SSoT**。`CLAUDE.md` は `@AGENTS.md` を読み込むだけの薄いファイルで、Claude Code 固有の事項しか書かない。**ルールの追加・変更は AGENTS.md に書く** (CLAUDE.md には書かない)。
- **私的な文脈**: 運用者に固有の情報 (所属・実ドメイン・資格情報・実インシデントの詳細) は git 管理外 (`CLAUDE.local.md`・`.env`・`data/`) に置く。**AGENTS.md・docs・コミットメッセージには書かない** (§1 の公開範囲)。
- **設定・記録の共有**: `bash scripts/sync_agent_config.sh` が、利用者の共通ルールと Claude Code 側の記録 (memory) を、Antigravity が読む場所 (`.agents/`、git 管理外) へ同期する。冪等。新しい端末・設定を変えたときに実行する。詳細は [docs/handoff/antigravity_migration_1219.md](../handoff/antigravity_migration_1219.md)。
- **引き継ぎ**: 作業の途中でツールを替えるときは、進捗・次の一手・未決を `docs/handoff/` か `data/eval/` の進捗ファイルに書いてから替える。口頭の合意で済ませない。未決の判断待ちの一覧は [docs/open_decisions.md](../open_decisions.md) に一本化する。
- **競合の回避**: 同じファイルを両方のツールで同時に編集しない。**他者の未コミットの変更 (`git status` の `M` / `??`) は触らない・`git add` しない**。コミットは自分が変えたファイルだけを名指しで add する。
- **コミット**: `<type>: <description>` (feat / fix / refactor / docs / test / chore / perf / ci)。末尾に実際に書いたツールとモデル名の `Co-Authored-By` を付ける。**秘密・`data/`・`.env` を含めない**。
- **本番への操作** (デプロイ・旗の値・モデル割当・push・外部への送信) は、利用者の承認の後に行う。停止とデプロイの規則は §7。
- **検証**: コミット前に `uv run ruff check src tests` / `uv run mypy src/ tests/` / `uv run pytest tests/unit`、フロントは `cd frontend && npx tsc --noEmit && npx vitest run`。
- **DB の読み取り**: `docker exec postgres psql -U kuebiko -d kuebiko` で読むときは**必ず先頭に `SET statement_timeout='20s';`** を付ける (重い SELECT が起動時の DDL と収集を止めた事故あり)。本番の DB・設定は、依頼がない限り読み取りだけにする。

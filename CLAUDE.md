# CLAUDE.md — kuebiko

このファイルは Claude Code (および後続のエージェント) がこのリポジトリで作業する際の最上位ガイドです。**変更を加える前に必ず読み、矛盾する指示があった場合はこのファイルを優先**してください。

---

## 1. プロジェクト概要

- **名称**: kuebiko (久延毘古 — 「歩けぬが天下を悉く知る」知識の神。旧称 cti-briefing-pipeline、2026-07-31 改称)
- **目的**: 毎朝 06:30 JST に CTI (Cyber Threat Intelligence) ブリーフィングを自動生成し、Discord に BLUF 形式で投稿する個人運用のパイプライン。さらに **常駐 Web UI** で運用管理 (設定編集・ログ可視化・プロンプトチューニング・即時実行・スケジューラ管理) を行う
- **利用者**: 日本の CTI 担当者 (単独運用)
- **稼働環境**: MacBook Pro M5 Max 128GB を常駐サーバとして使用。Docker コンテナ + ホストネイティブ Ollama のハイブリッド構成
- **公開範囲**: コードは MIT で公開。運用データ・ログ・シークレット・運用者固有の設定は
  リポジトリ外 (.env / data/ / DB / CLAUDE.local.md / prompts/_persona_local.j2) に置き、
  コミットに含めない。**コミットメッセージ・コメントにも運用固有情報 (実ドメイン・組織帰属・
  実インシデント詳細) を書かない**

### 情報源

1. **Grok タスクのレポート** — Grok が生成するレポート URL がメールで通知される。IMAP で受信し、Playwright で本文取得 (Phase 2)
2. **直接 RSS フィード** — `config/sources/feeds.yaml` で宣言した 100+ feed を httpx 並列 fetch (Phase X-1)。 旧 Inoreader 経路は Phase Y 完了後 (2026-05-26) に完全撤去
3. **Web scraper (sitemap)** — `config/sources/watchers.yaml` で宣言した RSS のない一次ソース (ENISA / IPA / ISW 等) を sitemap 経由で監視 (Phase X-2)

### 主処理パイプライン

```
取得 → 全文抽出 → 重複排除 → ローカル LLM で要約・翻訳・脅威分析 → BLUF 整形 → Discord 投稿
```

スケジューラ (アプリ内 APScheduler) が毎朝 06:30 JST に上記を起動し、Web UI から手動でも即時実行可能。

---

## 2. アーキテクチャ概要

> **現状サマリ (2026-05-30 更新 — 以下の節の古い記述より優先)**
> - **UI は React SPA** (`frontend/`、Vite build → `frontend/dist`)。HTMX+Jinja2 は移行済で
>   `src/ui/routers/*.py` は SPA への redirect stub、`src/ui/templates/` は base.html のみ残存。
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
> - 全体設計の見直し記録: [docs/source_pipeline_architecture_review.md](docs/source_pipeline_architecture_review.md)
>   (P0/P1/P5・P2-lite・P3 の stagger は実施済。ingest の merge・P4・P6 は見送り — 同文書 §8-9)。§5 のディレクトリ表に未記載の package (2026-10-10 に `ls src/` と照合):
>   `src/watchers/ src/digest/ src/taxonomy/ src/synthesis/ src/pir/ src/spotlight/ src/assessment/ src/assistant/
>   src/eval/ src/eventnews/ src/forecast/ src/graph/ src/pipeline/ src/search/ src/sources/ src/vocab/ src/prompts/`。
>   HTMX + Jinja2 前提の記述 (§1・§5・§10・§11) は初期設計の記録で、現行 UI は上記 React SPA。
> - §6 のフェーズ表は 2026-10-10 に完了状態へ更新済。現在は上記の統合再設計フェーズ。
> - 月次の状況総括 (`monthly-status-synthesis`) は 2026-09-29 に廃止 (長期の軌跡は PIR の 30 日推移)。

### 全体構成 (Phase 1.5 以降)

```
[macOS host]
  ├── Ollama (Metal 加速、ホストネイティブ)         ← :11434
  │
  └── Docker Container: kuebiko                ← 唯一のアプリコンテナ (常駐)
        port: 127.0.0.1:8001 (host) → :8000 (container, uvicorn/FastAPI)
        restart: unless-stopped
        internal:
          ├─ FastAPI app
          │    ├─ Web UI (HTMX + Jinja2)
          │    └─ 内部 API (run_pipeline 呼び出し、設定編集)
          └─ APScheduler (TZ=Asia/Tokyo)
              └─ cron: 06:30 JST → run_pipeline()
        volumes:
          ./data:/app/data:rw       (SQLite: jobstore + run_history + 将来の Chroma)
          ./config:/app/config:rw   (YAML、UI から編集)
          ./prompts:/app/prompts:rw (Jinja2、UI から編集)
          ./.env:/app/.env:rw       (シークレット、UI から編集)
        network: host.docker.internal:11434 → Ollama
        user: 1001:1001 (非 root)
```

### 責務別パッケージ構成 (Phase 5A 再構成済)

```
src/
├── main.py                  # エントリポイント、パイプラインオーケストレータ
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
├── storage/                 # SQLite (run_history + APScheduler jobstore)
├── scheduler/               # APScheduler ラッパ (interval / cron)
└── ui/                      # FastAPI + HTMX + Jinja2 (Phase 1.5)
prompts/                     # Jinja2 LLM プロンプト
config/                      # YAML 設定 (pipelines, agents, actor_aliases)
data/                        # SQLite 実体、Playwright state (gitignore)
```

### Phase 5B (将来検討、保留)

CrewAI 化 (エージェント協調) は現要件で明確な ROI がないため保留。必要が出てから着手。
**2026-08-15: 保留の残骸 (config/agents.yaml + AgentsConfig/load_agents) を削除済**。
値は一切使われず、記載モデル名がティア SSoT (`src/tools/model_tiers.py`) と矛盾して
「ここを編集すればモデルが変わる」誤認を招いていた。着手時はスケルトンから書き直す。
理由: 現プロセスは決定的かつ 7 分以内で完了しており、エージェント化は複雑性増加 / LLM コスト爆発 / 再現性低下のデメリットの方が大きい。

### LLM スタック

> ⚠ **`OLLAMA_*_MODEL` 系の環境変数は 2026-07-08 に撤去済**。`AppConfig` に残るのは
> `ollama_base_url` / `ollama_embed_query_prefix` だけで、`.env` に書いても
> pydantic-settings の `extra="ignore"` が黙って捨てる。**モデル割当の runtime SSoT は
> DB (config_store, key=model_tiers)**、fail-safe は `BUILTIN_MODEL_TIERS`。
> 割当の変更は評価の後に API で行う (下の「切替手順」。UI「設定 → モデル」タブは 2026-10-24 から表示専用、2026-09-04 に本節の記述を実装へ同期)。

- **(11-16 版 52〜56) 物語系・翻訳を n20rd へ**: 版 52 で事象ニュース・状況総括・Spotlight・深掘りと選定・翻訳・MITRE 和訳を `kuebiko-sft:n20rd` に上書き (`data/eval/shadow_stop_1106/deploy_n20rd.sh`、4 旗 = FACT_ANCHOR / SLOT_RENDER / SPOTLIGHT_STAGED / DEEP_DIVE_SLOT_RENDER を 1、`SPOTLIGHT_STAGED_TIMEOUT_SECONDS=300`、pir-spotlight は 02:00・上限 100 分)。版 53 で **narrative ティアも n20rd** にし、版 56 で narrative の 3 step (event_news / synthesis_narrative / pir_spotlight) の上書きを外した (ティアから継承、実効は同じ)。深掘り 2 step は STEP_REGISTRY で fast → narrative に移し (長い散文 = N 枠)、上書きを外す。**翻訳・MITRE 和訳は fast ティアのまま step 上書きで n20rd** — narrative は外部モデルを割り当てうるティアで、移すとバックログの翻訳 (本文・量が多い) が黙って外部へ流れるため。常駐の N 枠 (`model_registry.RESIDENT_SLOTS`) も n20rd に。戻すなら `deploy_n20rd.sh revert` (版 51 へ) か版履歴。
- **(11-01 版 47) `fallback:dialog`=`gemma4:26b` を明示した**: dialog は外部 (`claudecode:haiku`) なので、外部が使えないときのローカルの受け皿をコードの既定 (`BUILTIN_MODEL_TIERS` の dialog = gemma4:26b) 任せから DB の明示に移した。実効の受け皿は前後で同じ (出力は不変)。ティアと処理別の上書きは版 46 と同じ。戻すなら版 46。
- **(10-29 版 45) `step:pair_judge`=`kuebiko-sft:s23i` に戻した**: 10-26 の fast 切替で群化の対の判定も s24ci65 に変わり、09 月版の `pair_model.json` の入力の LLM が変わって「同じ」の率が cos の帯ごとにほぼ半減した (event_pair_shadow、切替前後)。pair_model を学び直すまでの応急。戻すなら版 44。
- **(11-17 夜) 地政学の救済も s26r へ = 上書きゼロの 2 本体制**: `step:triage_geo_rescue` (26b) を外した。救済の問いのしきい値をモデルごとに (`geo_rescue_judge.GEO_JUDGE_THRESHOLD_BY_MODEL`、s26r 系 0.3・既定 0.5)。正解 429 行で s26r 0.3 = 回収 0.746・誤救済 14.4% (26b 0.763・12.1%)。**0.3 は同じ標本で選んだ事後の値**で新しい標本での確かめが宿題。改善の候補 (埋め込み + 手掛かり・確率の ML、交差検証で回収 0.853・誤救済 15.4%) は data/eval/geo_rescue_shadow_2026_11_15/s26r_replay/IMPROVE.md。戻し: `step:triage_geo_rescue`=`kuebiko-sft:26b` を (他の上書きなしで) 送る
- **(11-17 18:46 版 59) 2 本体制へ上書きを整理**: 翻訳・MITRE 和訳を fast → narrative ティア (`local_only` = ティアや上書きが外部を指してもローカルの受け皿を使う、`model_tiers.StepSpec`) へ移し上書き不要に。pair_judge・org_identity_judge・pir_focus_claim_judge の上書き (s23i / gemma4:26b) を外し s26r (ティア継承) へ。pair の ML は s26r の判定で学び直した版 (ずれ最大 0.024・適合 0.989)。組織名は s26r の学習した形 (`[task: org_identity]` の印 + `.env` の ORG_IDENTITY_SFT_JUDGE=1・ORG_IDENTITY_ORG_QUESTION_V2=1、しきい値は事前登録どおり 0)。**残る上書きは `step:triage_geo_rescue`=`kuebiko-sft:26b` だけ** (s26r は救済の回収 0.763 → 0.599 で劣るため、data/eval/geo_rescue_shadow_2026_11_15/s26r_replay/)。戻し: model_tiers を版 58 へ + pair_model.json を `data/model_backups/pair_model.json.bak_s23ijudge_20261117` から + イメージ kuebiko:pre-two-slot + `.env` の ORG_IDENTITY の 2 行を消す
- **(11-17) S 枠を s26r へ完全に切替 (SW-S26)**: fast・reasoning=`kuebiko-sft:s26r`、`RESIDENT_SLOTS` の S=s26r。step 上書きの synthesis_analysis・severity_axes・thin_body_judge (s24ci65) を外した (ティアから継承)。thin_body_judge のしきい値は s26r の R3 較正 0.4073 (`probe_thresholds.json`)。S 由来の特徴を持つ ML 5 本 (detect・severity_s3・deep_dive・relation・pair) を s26r の付け直し (軸・種別・確率、pair は s23i の判定) で学び直して同時に差し替え。**関門は detect・severity_s3 が不合格だったが、中身を読み利用者判断で例外として切替** (本番の detect は上位 30 件の候補にだけ ML を使い、審判の開設 137 件中 133 対 134 で差 1 件。severity_s3 は shadow。data/eval/s26r_mk/SWITCH_GATE_REVIEW.md)。評価は印をそろえて測り直した s26_eval §28。DB の過去の軸は取り込んでいない (直近の窓は s24ci65 の軸と混在)。**戻し方 (片方だけ戻さない)**: model_tiers を切替の直前の版へ revert + `config/models/*.json` を `data/model_backups/*.bak_s24ci65_20261117` から戻す + イメージを kuebiko:pre-s26r-switch へ (RESIDENT_SLOTS・しきい値) + `.env` の SUMMARY_REPETITION_GUARD=1・IOC_VICTIM_HOST_FILTER=1 の行を消す
- **(履歴) 2026-11-16 版 57 の割当**: fast・reasoning=`kuebiko-sft:s24ci65` / narrative=`kuebiko-sft:n20rd` / dialog=`claudecode:haiku` (ローカルの受け皿 `fallback:dialog`=`gemma4:26b`) / embedding=`snowflake-arctic-embed2`。step 上書きは 9 個: 翻訳・MITRE 和訳=`kuebiko-sft:n20rd` / synthesis_analysis・severity_axes・thin_body_judge=`kuebiko-sft:s24ci65` / pair_judge・pir_focus_claim_judge=`kuebiko-sft:s23i` / triage_geo_rescue=`kuebiko-sft:26b` / org_identity_judge=`gemma4:26b`。版 49 (11-12 08:16、SW-ASSIGN) で `step:assign_evidence_judge` (gemma4:26b) を外し確率なしの ML へ (`ASSIGN_PROBE_FEATURE=0`)、版 50 (11-13 22:16、SW-DETECT) で `step:synthesis_detect`・`step:detect_claim_write` (s23i) を外し fast ティア (s24ci65) へ — **DETECT の 6 旗 (§7 の 11-10 の行) を 1 にしたのと同時。戻すときも旗と上書きを同時に**。版 56・57 で narrative の 3 step と深掘り 2 step の上書きを外した (ティアから継承、実効は n20rd。深掘りは fc75fdcb で STEP_REGISTRY を narrative へ)。以下の版 44 の記述は履歴
- **(履歴) 2026-10-28 版 44 の割当**: fast=`kuebiko-sft:s24ci65` / narrative=`kuebiko-sft:n19` / reasoning=`kuebiko-sft:s24ci65` (10-26 に s23i から切替 = 版 42。s24ci65 は s22 と s24c の重みの 65% 補間。戻すなら版 41) / dialog=`claudecode:haiku` / embedding=`snowflake-arctic-embed2`。
  step 上書き: 深掘り・状況総括・事象ニュース・Spotlight=`kuebiko-sft:n19`、synthesis_analysis・severity_axes=`kuebiko-sft:s24ci65` (軸は 10-27 に本文入力と同時に、版 43)、thin_body_judge=`kuebiko-sft:s24ci65` (10-28 版 44、現行の閾値で回収 60→67%・誤発火 1.3→0.6%)、**s23i に固定** = synthesis_detect・detect_claim_write (s24 は detect を学習していない。10-28 に detect_goldset で ci65 を測り正しい開設 33→29・誤った開設 28→30 で不合格)・pir_focus_claim_judge (ci65 は誤発火が 2 倍、閾値の引き直しが要る)、(relevance_jp_cascade の s23i 上書きは 11-07 に外し、LLM の段ごと止めた = P0-21、§7)、翻訳・MITRE 同期の和訳・triage_geo_rescue=`kuebiko-sft:26b`、assign_evidence_judge・org_identity_judge=`gemma4:26b`。以下の「現用」は設計時の記述で、実割当は上記
- **fast ティア (per-article 要約・翻訳 / triage / 分類系)**: 設計時の想定は Gemma 4 26B (MoE, active 4B)
  - daily-briefing で 1 article = 1 LLM 呼出を大量実行するため**速度重視**。26B の think=False で 5-15 秒/件
  - Dense 31B も指定可能だが per-article で 40-100 秒/件 → 30 分 timeout 内に処理不能なため非推奨
- **narrative ティア (状況総括 / 事象ニュース / Spotlight / 台帳精読)**: 設計時の既定は Gemma 4 31B Dense (現在の割当は上記)。
  1 run につき 1 呼出 (~21k char prompt) のため品質重視で Dense 採用、timeout 600-900s。
  外部割当時 (`claudecode:` / `anthropic:`) はローカル既定が自動フォールバックになる
- **reasoning ティア (ACH 分析)** / **dialog ティア (対話・検索・PIR compile)**: `src/tools/model_tiers.py`
  の `STEP_REGISTRY` が step → ティアの SSoT。step 一覧もそこを見る
- **サブ**: Gemma 4 E4B / Llama 3.1 8B (軽量タスク・フォールバック用)
- **外部 LLM (任意、2026-07-18 開放)**: ティアに `anthropic:<model>` を明示割当すると当該処理を
  Anthropic API で実行 (`.env` の `ANTHROPIC_API_KEY` 必須)。既定はローカルのまま。§4 参照
- **Embedding**: snowflake-arctic-embed2 (Snowflake、多言語 SOTA) — Phase 3b から。代替候補: nomic-embed-text-v2-moe, granite-embedding (いずれも Ollama 公式ライブラリで pull 可)。intfloat/multilingual-e5-* 系は Ollama 公式ライブラリ外のため不採用
- **ベクトル ストア**: PostgreSQL に BYTEA + numpy 全件コサイン — Phase Y で SQLite → PG 移行 (個人運用規模では十分。 ChromaDB / pgvector は不採用)
- **メタデータ DB**: **PostgreSQL 16** (Phase Y で SQLite から完全移行) — Phase 1.5 で SQLite 導入、 Phase Y (2026-05-26) で macOS virtiofs WAL 衝突 corruption の根本対策として PG に移行。 named volume (postgres_data) で virtiofs 経路を排除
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
   `fallback:<tier名>`。**基本の 5 ティア (`fast` / `narrative` / `reasoning` / `dialog` / `embedding`) は毎回すべて送る** (欠けると「モデル名 (文字列) が必要です」で拒否、2026-11-01 確認)。**`step:` / `fallback:` の族は含めなければ現値を持ち越す**。⚠ **族を 1 キーでも送ると、その族はまるごと置き換わる** (送らなかった上書きは消える。2026-11-16 に 3 つだけ外すつもりで `step:` を 3 キー送り、他の 11 個が消えた → 版の revert で戻した)。上書きを足す・外すときは、**残す上書きを全部** `step:<名>` で送る (外すものは送らない)。禁止 denylist は保存時にも検証される)。
   保存は DB (config_store, key=model_tiers) に版保存され、次回の実行から反映。
   `.env` にモデル名を書いても効かない (上の警告を参照)
5. **緊急の戻し**: 画面の「版履歴 (緊急の戻し)」リンク (= 設定 → 履歴・監査の key=model_tiers) から
   1 つ前の版へ戻す。API なら `POST /api/v1/config-history/model_tiers/revert` に `{"version": <戻し先>}`。
   戻しは新しい版として残る (履歴は失われない)。この経路は遠隔 (Access 認証済み) からも使える。
   ⚠ **`MODEL_TIERS_CONFIG_DB=0` での戻しと DB 未投入のときの経路は 2026-10-29 (P0-26) から変わった**:
   コード既定 (`BUILTIN_MODEL_TIERS`) は fast/reasoning=`kuebiko-sft:s24ci65`・narrative=`kuebiko-sft:n19`
   (`src/tools/model_registry.py` の `RESIDENT_SLOTS` から導く)。以前の gemma4:31b / 26b ではない。
   dialog だけは緊急用の `gemma4:26b` のまま (s24ci65 が dialog の 4 step を未学習。S にするのは
   4 step で形を確かめてから)。外部ティアの受け皿 (`fallback:<tier>` 未設定時) も同じ既定に従う。
   緊急の受け皿 (gemma4) が使われると `llm_emergency_fallback` ログ + 計数 + ops 通知 (1 日 1 回)。
   2 枠の終着の状態は `uv run python scripts/check_model_end_state.py` と health-status の
   `model_end_state` で確かめる。**`MODEL_RESIDENT_ENFORCE=1` は gemma4 と s23i の上書き
   (s23i と assign/org の例外は 2026-12-30 まで、kuebiko-sft:26b は 2027-02-15 まで。SSoT は `model_registry` の 2 定数) を外し、検査が 0 件になってから立てる** (先に立てると保存が拒否される)
6. CLAUDE.md §2 の記述を新モデル名に同期
7. `uv run pytest tests/unit/test_llm_client.py` でホワイトリスト検証 (中華系排除) 通過確認
8. **Web UI の即時実行で 1 件 dry-run** し品質を目視確認 — 特に per-article main model 変更時は 1 件あたりの応答時間も計測 (40s 超なら daily-briefing が timeout する)
9. 必要に応じて旧モデルを `ollama rm <old-model>` で削除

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
- ディレクトリ: `tests/unit/`, `tests/integration/`, `tests/e2e/` の 3 階層 (Phase 1.5 から)
- カテゴリ:
  - **unit**: 純粋ロジック (整形、ID 生成、プロンプト組み立て、マスクフィルタ等)。常時実行
  - **integration**: Ollama / RSS / Discord / IMAP に **モック越しに** 接続するテスト。`@pytest.mark.integration` マーカーで分離可能
  - **e2e**: 1 件の記事を取得→投稿まで通すスモーク。Discord は dry-run モードで標準出力に流す

### ロギング

- `structlog` で **構造化 JSON ログ** を **stdout に出力** (12-Factor App)
- ファイルへの書き出しはしない。ログ転送は Docker / OS 側に任せる
- 履歴の検索性は **SQLite (run_history テーブル)** で確保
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
      [docs/model_tier_architecture.md](docs/model_tier_architecture.md)) — ツールが step→ティアを
      決め、ユーザは UI で ティア→実モデル のみ割り当てる。禁止 denylist の SSoT は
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
├── CLAUDE.md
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
│   ├── storage/               # Phase 1.5
│   │   ├── __init__.py
│   │   └── run_history.py     # SQLite (run_history + APScheduler jobstore)
│   ├── scheduler/             # Phase 1.5
│   │   ├── __init__.py
│   │   └── scheduler.py       # APScheduler ラッパ
│   └── ui/                    # Phase 1.5
│       ├── __init__.py
│       ├── app.py             # FastAPI app (lifespan で APScheduler 起動)
│       ├── routers/           # /、/history、/runs、/prompts、/config、/schedule、/health、/oauth
│       ├── templates/         # Jinja2 + HTMX
│       ├── static/            # htmx.min.js, style.css
│       └── services/          # ファイル編集・git auto-commit 等
├── tests/
│   ├── unit/
│   ├── integration/
│   └── e2e/
├── scripts/
│   └── setup.sh               # OrbStack/Colima/Docker Desktop 検出 + .env 雛形複製
├── data/                      # (gitignore default-deny) SQLite, ChromaDB の実体。compose が起動時に作成
├── docs/
│   ├── deployment.md          # Docker 込みの運用ガイド
│   └── archive/
│       └── claude_code_prompts.md   # Phase 1 実装ガイド (役目終了)
└── .github/                   # (将来用)
```

各ディレクトリの責務:

- **config/**: 振る舞いを変えうる値はここに集約。**Web UI から編集 → atomic write**。ファイル直編集も維持
- **prompts/**: LLM プロンプト。**Web UI から編集 + 保存前 dry-run + git auto-commit**
- **src/tools/**: 汎用 I/O アダプタ (RSS, Discord, Ollama, IMAP, trafilatura, embedding 等。CTI ドメイン非依存)
- **src/grok/**: Grok レポート取込 (DOM 取得、JSONL parser、Briefing 変換)。Grok 情報は通常記事と同様に triage/routing される (専用 ch grok_daily は廃止済)
- **src/cti/**: CTI ドメインメタデータ (IOC 抽出、アクター名正規化、STIX 2.1 export)
- **src/storage/**: SQLite ラッパ。run_history / APScheduler jobstore
- **src/scheduler/**: APScheduler 統合。lifespan で起動・停止
- **src/ui/**: FastAPI + HTMX + Jinja2 の管理画面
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
| Phase 3a | URL 正規化 + SHA-256 ハッシュベースの重複排除 (SQLite dedup_seen_urls) | 完了 |
| Phase 3b | Embedding + SQLite blob + numpy コサイン類似度 | 完了 (実機は embedding ティア割当後) |
| Phase 4 | CTI 観点メタデータ付与 (脅威アクター, MITRE ATT&CK, IOC) | 完了 (`src/cti/` で稼働) |
| Phase 5 | 責務別パッケージへの再構成 (完了) / CrewAI 化は保留・残骸撤去済 (2026-08-15) | 一部完了 |

> **Phase 1 における「翻訳」の位置付け**: 翻訳は独立ステップではなく、要約 (BLUF + 重要度 + カテゴリ) と同一の LLM プロンプト内で同時実行する (`prompts/briefing/summarizer.j2`)。

各 Phase の完了条件:

- **Phase 1**: 完了済み (`python -m src.main --dry-run` が通り、実環境で記事取得→要約→投稿が動作)
- **Phase 1.5**:
  - `docker compose up -d` で Web UI が `http://127.0.0.1:8001` (ホスト側) に起動
  - 06:30 JST に APScheduler が cron 起動して実投稿成功 (初日成功で完了。
    以降の運用観察は次フェーズと並行で行い、何かあれば対処)
  - Web UI 経由でプロンプト編集 → dry-run プレビュー → 保存 (git auto-commit) のサイクルが完結
  - 機密情報がログ・コミット・UI レスポンスに漏れていない
  - 重複投稿防止は URL 正規化 SHA-256 (dedup_seen_urls) + run_history (Phase 3 でベクトル類似度を追加)
- **Phase 2**:
  - `pipelines.yaml` の `source.type: grok_email` で Grok 通知メール経由の取得が動く
  - `scripts/grok_login.py` で初回ログイン → `data/playwright/state.json` が永続化される
  - `ArticleSource` Protocol + `build_source` ファクトリで複数 source が同一パスで処理される
  - `grok_unseen_only: false` で既読メールも対象にできる (テスト・初回キャッチアップ用)
- **Phase 3a**: 同一 URL の再投稿が起きない (UTM 等の揺らぎを正規化して SHA-256 で判定)
- **Phase 3b**:
  - 埋込モデルを設定 (先に `ollama pull`)。当時は `.env` の `OLLAMA_EMBED_MODEL`、
    **現在は model_tiers の embedding ティア (API で割当、画面は表示のみ)** (`resolve_embedding_model`)
  - 中国系 embedding モデル (qwen-, bge-, m3e 等) は CLAUDE.md §4 と同じホワイトリストで起動段階で弾く
  - 同一インシデントを扱う英語記事と日本語記事のコサイン類似度が threshold (default 0.88) 以上で重複扱い
  - embedding は SQLite に float32 BLOB で保存、numpy で全件コサイン (個人運用規模では十分高速)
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
- **production DB は PostgreSQL** (Phase Y 以降):
  - `docker compose` の `postgres` service に named volume (`postgres_data`) でデータ永続化
  - 127.0.0.1:5433 で host から `psql` 可能 (5433 は既存 pg と衝突回避)
  - `DATABASE_URL=postgresql://kuebiko:${POSTGRES_PASSWORD}@postgres:5432/kuebiko` env で接続
  - SQLite (旧 `data/run_history.db`) は **legacy**、 dev / tests でのみ動作 (DATABASE_URL 未設定時 fallback)
  - macOS virtiofs WAL 衝突 corruption の根本解決 (2026-05-26 cutover)
  - host から SQL access する場合は `docker exec postgres psql -U kuebiko -d kuebiko` 経由 (2026-07-31 rename 以降 user も kuebiko。旧 `cti` role は nologin)
  - **バックアップ (Phase 0 F1)**: `backup` sidecar (postgres:16-alpine) が日次 `pg_dump -Fc` を
    `./data/backups/` に出力 (14 日 rotation)。`docker compose up -d backup` で起動、
    `docker logs backup` で成否確認。復元は `scripts/restore_db.sh <dump>`。
    named volume は corruption は防ぐが volume 削除/disk 障害は防げないため別 backup が必須
- **scheduler 起動時刻前後でのコンテナリビルドを避ける**:
  - cron 起動時刻の直前 / 実行中の `docker compose up -d --build` は in-flight
    subprocess を `cancelled by shutdown` で殺す。
  - **実行時刻の SSoT は DB (job_registry の schedule override)** — UI「実行管理」または
    `curl -s http://127.0.0.1:8001/api/v1/jobs | python3 -m json.tool` で next_run_at を
    確認してからデプロイする (この文書に時刻表を複製しない — 2026-07-16 に文書側の
    時刻表が実スケジュールと乖離していたため撤去)。
  - 不変の目安: 収集 (rss/scraper) は毎時 interval、朝夕ブリーフは 06:30/19:30 近傍、
    週次チェーンは深夜帯。**安全なデプロイ帯 = 毎時 :16-:29 / :35-:57、かつ朝夕ブリーフ
    (heavy) と深夜バッチ帯の前後を避ける**。
  - shutdown graceful wait (30s 既定) は実装済だが、長時間 LLM 推論中の救済は限定的
  - 影響時間: synthesis は最大 30 分 (PIPELINE_TIMEOUT_SECONDS 既定値)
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
  **収集網の観測**であって重要性の定義ではない。重要性の背骨は PIR → importance → channel
  (§13 設計原則 2)。バースト類を配信・重要度・記事選抜へ効かせると収集量が背骨を上書きする。
  境界は `tests/unit/test_burst_boundary.py` の import 関門が固定する (表示経路からのみ参照可)。
- **時系列の集計は「事象時刻」で行う。DB へ書いた時刻を事象時刻に使わない** (2026-08-22 根治):
  `article_entities.created_at` は entity 行を書いた時刻であり、バックフィル (再抽出 /
  別名昇格 / intent・axes backfill) は過去記事へ当日の日付で書くため事象時刻にならない。
  実測で言及の 44.3% が 1 日超・34.4% が 7 日超ずれ、週次 FC3 spike の 44% が偽陽性、
  日次バーストは単日最大 42 件の幻を出していた。錨の SSoT は
  `src/storage/repo_synthesis.py:_EVENT_TS_EXPR` (公開時刻・取込で上限・欠損は取込時刻)、
  fan-out 防止は `_DEDUP_ARTICLES` (articles は同一 article_id が複数行ありうる)。
  不変条件は `tests/unit/test_event_time_anchor.py` が固定する。
  **時間尺度を変えてデータ源を再利用するときは、必ず時刻意味論を再検証する** —
  週次 8 週窓では均されて見えない歪みが、日次窓では支配的になる。
- **デプロイは app service 限定で** (2026-07-05): `docker compose up -d --build` を全 service に
  かけると **tunnel が毎回再作成され quick tunnel の URL が変わる** (→ 毎デプロイ ops に
  新 URL 投稿 = 「URL が頻繁に変わる」の正体)。app のみ更新するときは
  `docker compose up -d --build kuebiko readonly` で tunnel を触らない
  (URL 安定・ops 静粛)。恒久安定 URL が要るなら `.env` に `CLOUDFLARE_TUNNEL_TOKEN`
  (+ `CLOUDFLARE_TUNNEL_HOSTNAME`) を設定して named tunnel 化 (再起動で URL 不変)。手順は
  [docs/mobile-access.md](docs/mobile-access.md)
- **detect ML と毎時の台帳再評価 (2026-09-17)**: 新規追跡の候補は ML (`config/models/detect_model.json`、
  審判ラベルで学習) が上位 30 件に絞り (09-18 に 15 → 30)、claim の選定は LLM に残す (`DETECT_ML_PREFILTER`、0 で従来)。
  更新すべき台帳が繰り越されないよう、毎時保守チェーンに増分再評価の段 (6 件/時、開設なし、
  `LEDGER_REASSESS_HOURLY`) を置く。**候補数 (30) / 開設上限 (8/run、ML 和集合込みで 12) / 更新上限 (12/run + 毎時 6) /
  報告の幅 (render 側) は別物**で、混同しない。設計と実測は
  [docs/research/llm_training/SYNTHESIS.md](docs/research/llm_training/SYNTHESIS.md) §47-48
- **旗 (環境変数) の現在値・既定・判定期日の SSoT は [config/runtime_flags.yaml](config/runtime_flags.yaml)** (2026-11-27):
  コードの既定 (`code_default`)・compose の既定・本番の現在値 (`prod_expected`)・状態 (final/shadow/off/judging)・
  判定期日 (`decide_by`) を 1 旗 1 項目で持つ。`tests/unit/test_runtime_flags_registry.py` が src/ の走査
  (`src/tools/flag_scan.py`) と docker-compose.yml との整合を検査し、日次ハートビートが本番値のずれと期日超過を知らせる
  (`src/ops/flag_drift.py`)。下の表は**変更の履歴 (変更ログ)** で、現在値の記載はこちらを優先する。旗を足す・値を変えるときは registry も更新する。
- **2026-09-27 に入れた挙動の変更と戻し方** (実測の根拠は各 docs / コミット):
  | 変更 | 戻し方 |
  |---|---|
  | LLM の TTP は本文で裏付けられるものだけ (`cti/ttp_evidence`、Opus 盲検で精度 0.31→0.70) | `TTP_EVIDENCE_GATE=shadow` / `off` |
  | 関門より前の規則割当の弱い証拠を評価から外す (`weak_at`) | `UPDATE situation_evidence SET weak_at=NULL` |
  | 国家・地図・概況の集計から LLM medium の主題を外す (精度 61%)・LLM 経路で機関を主題にしない | `subject_gate.trusted_subject_clause` / `subject_actor.py` |
  | 台帳の 2 つの型 (actor は自動で閉じない) | `situations.track` を NULL に |
  | 軍事・政策・法執行の作戦名を campaign から外す | `config/cti/non_adversary_operations.yaml` |
  | 深掘りの選定 20→40 (要約の総量は固定) | `deep_dive_selector.DEFAULT_MAX_SELECT` |
  | チェーンの段の timeout で subprocess も止める | (戻さない — 並走の防止) |
  | 事象どうしの関係を画面に出す: 同じ出来事の関連 = 分類器 (`config/models/relation_model.json`、盲検で推定精度 0.85)・同じアクター = 信頼できる主題の共有 (精度 0.88、1 事象 5 件まで)。同一キャンペーン・共通の供給元は出さない | `relations.ENABLED_TYPES` を空に / モデルを消すと同じアクターだけ |
  | (09-29) fast ティア・ACH・深刻度の軸を s17 → **s21** (クラウド学習、int8 配備 27GB。要約の盲検 64:21・PIR の誤該当 48→19)。detect ML も s21 の軸で学習し直した版へ | 設定の版履歴 (key=model_tiers) で前の版に戻す + `config/models/detect_model.json` を `data/model_backups/detect_model.json.bak_s17` から戻す |
  | (09-29) narrative ティア・事象ニュース・Spotlight・状況総括・深掘りを n17m30 / n17c → **n19** (n 系統合、クラウド学習 int8。事象 16:2・Spotlight 22:0・状況総括 14:0)、detect の LLM 段を n17c → s21 (開設すべき 9→18)。常駐 2 本 (s21 + n19)。深掘りは未学習のため n19 に接頭辞を付けない (`task_prefix.UNTRAINED_STEPS`) | 設定の版履歴 (key=model_tiers) で前の版に戻す (n17m30 / n17c はディスクに保全) |
  | (10-02) 翻訳 (`article_translate`) と MITRE 同期の和訳 (`actor_sync`) を s21 → **`kuebiko-sft:26b`** (⚠ 素の 26B ではなく 09-04 の最初期の SFT 版。素の 26B は `gemma4:26b`、10-15 確認)。s21/n19 は未学習の自由文で JSON 形に崩れる (翻訳 637 件・PIR 別の要点が全件崩れていた)。壊れた訳は `body_translator.broken_translation_reason` が保存させない | API (§2 の切替手順) で step 上書きを外す (or 版履歴で戻す) |
  | (10-02) 投稿直前の重複判定に当たった記事を**分析に残す** (status='posted' / posted_channel=NULL / `duplicate_of`=一致先の根)。Discord へは流さない。規則の重複判定は新事実を見ず、続報が台帳・PIR・総括から消えていた | `DEDUP_KEEP_FOR_ANALYSIS=0` |
  | (10-02) triage の落選を理由つきで `triage_rejections` に記録 (180 日)。購読ソースの媒体詳細で件数と一覧 | (記録のみ — 戻す必要なし) |
  | (10-02) まとめ記事 (event_kind=roundup) を群化・統合・投稿直前の重複判定に参加させない。毎時の群化は候補の全件に種別を付ける (1 回 120 件まで、残りは持ち越し) | `models.ROUNDUP_KIND` の判定を外す (コード) |
  | (10-02) 地政学の SIR 4 本 (pir_geo_*、medium) を追加。triage が地政学・軍事・外交を理由に落とした記事を`kuebiko-sft:26b` (最初期の SFT 版) で判定し直す救済の段 (`triage_geo_rescue`、high にはしない) | `TRIAGE_GEO_RESCUE=0` / SIR は UI で無効化 |
  | (10-02) 統合の段で、頻出の名前 (当局・大手取引所の名前等) を共有し本文 cos 0.80 以上の別事象の組も ML で採点して統合する | `EVENTNEWS_MERGE_FREQUENT=0` |
  | (10-02) 台帳: 低確度の見立ての反転は 1 回では確定させない (確かな出所の反証が根拠なら即確定) | `LEDGER_FLIP_HYSTERESIS=0` |
  | (10-02) 配信の定型文 (「The post … appeared first on …」) だけの本文は要約しない / 高脅威の安全網を Web の日次ブリーフにも載せる | (コード) |
  | (10-10) M3b 段1: 配信の判断の時点で深刻度の軸を inline で取り (Step.SEVERITY_AXES、毎時の段と同じ client)、新しいルール (`cti/routing_v2.M3B_RULES`: alert=S3∧関連性 / vuln=S3∧悪用の根拠∧関連性なし / japan_watch / watch) の配信先を `routing_v2_shadow` にも記録する。inline の軸は shadow 専用ではなく、`_build_briefing` → `decide_channel` → `_enrich_signals_v2` → `build_importance_v2_inline` で `signals.severity` に入り、配信の V2 の alert/vuln の規則 (S3) が使う。`GET /api/v1/routing-v2-shadow/summary` で新旧を比べる | `ROUTING_V2_INLINE_AXES=0` は配信の時点で深刻さが付かず alert/vuln (S3) が出なくなる (毎時の段の軸は配信の後で間に合わない)。止まるのは inline の LLM 呼び出しと `routing_v2_shadow` の材料。記録だけを止める旗はまだ無い (P0-22 で `ROUTING_V2_SHADOW_RECORD` を足す予定 — **11-27 確認: 未実装**) |
  | (10-10) 被害組織名の無い非インシデント記事 (advisory/press/research/opinion/tutorial) は被害国を付けない (`cti/victim_country_gate`)。監査 140 件で発火 30 件中 27 件が誤り (発行元の国・被害組織の無い記事)。直近 90 日の既存 2,319 行も遡及で空にした | `VICTIM_COUNTRY_GATE=0` / 既存行は `_backup_victim_country_gate_20261010_072036` から戻す |
  | (10-10) triage の PIR 駆動プロンプトに境界の型 A〜I の決まりを追加 (v4 境界除く 89.0→94.5%、i58) | 画面で triage_rubric を前の版に戻す (or boundary_rules block を空文字にして保存) |
  | (10-30 注記) 上の 10-10 の行について、**10-12 から本番は `TRIAGE_FLAT=1` のため、この PIR 駆動プロンプト (UI の triage_rubric・境界の決まり) は本番の triage に届かない** (平たい rubric が使われる)。地政学の救済も同じ平たい prompt になり救済率が 81%→約 5% に落ちた (10-30 確認)。救済だけ PIR 駆動に戻す旗は `GEO_RESCUE_PROMPT=pir` (下の 10-30 の行) | `GEO_RESCUE_PROMPT=pir` (10-30 の行) |
  | (10-30) 地政学の救済の prompt 選択 `GEO_RESCUE_PROMPT=flat\|pir` (既定 flat = 従来どおり TRIAGE_FLAT に従う)。`pir` は救済だけ PIR 駆動 prompt (pir_geo_* SIR + triage_rubric の境界の決まり、`ArticleTriage(force_pir=True)`) で判定、medium 上限は不変。`GEO_RESCUE_MODE=deliver\|analysis` (既定 deliver = 従来どおり配信、analysis = 救済した地政学を分析専用にし status='posted' / posted_channel=NULL / **`articles.analysis_only='geo_rescue'`** (新列、印はこれだけを見る) で残して Discord へ流さない。PIR 評価・KPI・Spotlight・台帳・群化の根拠には載り、日次の要点の上位記事・各ダイジェスト・配信件数の集計 (subscription_analytics は別行 analysis_only_count)・公開面の事象 (分析専用の行だけの事象は非公開) からは外す。fill-rate 監査 analysis_only_summary。意図は PIR/SIR 評価の文脈・根拠。有効化時は analysis を推奨)。ログ `triage_geo_rescue` に prompt_mode / prompt_path。測定は `scripts/measure_geo_rescue_prompt.py` (GPU、未実施。Opus 正解 60 件と McNemar してから pir に)。戦域の取り込みヒント `INGEST_GEO_THEATRE_HINT=0\|shadow\|1` (既定 shadow = ログ `geo_theatre_hint` のみ、1 で取り込みに効かせる。`ingest_relevance.GEO_THEATRE_TERMS`、RELEVANCE_CORE_SIRS・importance_v2 は不変。再現は `scripts/replay_geo_hint.py`、読み取り専用) | `GEO_RESCUE_PROMPT=flat` / `INGEST_GEO_THEATRE_HINT=0` |
  | (10-12) 被害組織名の**別名** (日本語 ⇔ 英語・略称・旧社名・親子会社) を logprob 判定 (gemma4:26b の 2 問の AND、`eventnews/org_identity.py`) で畳み、群化の `blocked_by_different_victims` と共有 entity に効かせる。**10-22 利用者判断で保留し shadow (記録のみ)。compose の既定も shadow に揃え済み (10-22 の行)、本番コンテナも shadow (10-24 確認)**。統合の適合率が目標未達のため、結合を増やすこの変更は保留する。有効にするなら `.env` の `EVENTNEWS_ORG_IDENTITY=shadow` を外し compose 既定も 1 に戻す + `EVENTNEWS_ORG_NORM=1` + API で `step:org_identity_judge`=`gemma4:26b` を割り当て (SFT のままだと判定せず何も畳まない)。`shadow` は判定の記録のみ。確認用 98 組で誤同一視 0/62・回収 89%、replay 30 日で alert 重複の回収 22→25/52・新しい辺の適合 36/38 (暫定の正解は Sonnet、Opus 確認待ち) | `EVENTNEWS_ORG_IDENTITY=0` |
  | (10-11) alert の候補から当局の摘発・無力化・起訴・押収・逮捕の発表を watch に下げる関門 (語の条件のみ。logprob 判定は全件「はい」に偏り外した、185 件の正解で精度 10/11・回収 10/10) | `ALERT_EXCLUDE_LAW_ENFORCEMENT=0`。**10-12 から本番 on** (compose の既定は 1、本番コンテナも 1。コードの既定は 0) |
  | (10-11) 過去 72 時間の alert と同じ事象 (群化 ML の確率 0.94 以上) の重複 alert を watch に下げる。Opus の正解 65 組で測り直すと誤抑止 12% (規則 contributed_new_facts を正解にした旧測定 1/21 は過小) のため既定 off (コード・compose とも未設定 = 0、本番も off)。正解を週 ~10 組ずつ足して再評価 | `ALERT_DEDUP_EVENT=0` (既定 off) |
  | (11-07) 日本関連性 ML カスケードの LLM の段を止める (P0-21): `RELEVANCE_JP_CASCADE_LLM=0` で `dispatch.run_default` が `Step.RELEVANCE_JP_CASCADE` の client を組まず、影の記録 (triage_shadow) は ML だけで続く (不確かな帯の LLM 判定の列が空になる)。同時に API で `step:relevance_jp_cascade` の上書き (s23i) を外す。出力は影の記録だけで配信・重要度は不変。呼び手の無い `relevance_ml.build_relevance_jp_cascade_llm` は削除。M4 の 2x2 はデプロイの時刻より前の行だけを材料にする | `.env` の `RELEVANCE_JP_CASCADE_LLM=0` を消す (既定 1) **と** model_tiers を版 47 へ revert (片方だけ戻さない) |
  | **(11-28 撤去)** (10-11) 重複 alert の ML (木) の判断を `alert_dedup_shadow` に記録だけする (配信は不変)。集計は `GET /api/v1/alert-dedup-shadow/summary` (公開面には出さない)。**11-06 に記録を止めた** (`.env` の `ALERT_DEDUP_SHADOW=0`、SHADOW-STOP。compose が旗を渡していなかったので同時に `ALERT_DEDUP_SHADOW: ${ALERT_DEDUP_SHADOW:-1}` を足した)。`ALERT_DEDUP_EVENT` は off のままなので `config/models/alert_dedup_model.json` の消費者は無い。既存の行は保持 (180 日) の間 replay の材料として残る。同じデプロイで fill-rate 監査の指標 `alert_dedup_shadow` も外した (FILLRATE-ADS) | 止めたのを戻すなら `.env` の `ALERT_DEDUP_SHADOW=0` の行を消す (コードの既定 1) + 監査の指標は 26ed4c9e を revert |
  | (11-06) 朝夕の日次ブリーフの沈黙検知 (BRIEF-SILENCE、`ui/services/brief_silence.py`): fill-rate 監査から `daily_brief_discord_text` を外した (記事行の分母に載せていた母集団の欠陥) ため、ブリーフの Discord 投稿が丸ごと止まっても気付けなくなる穴の受け皿。**日次 heartbeat に 1 行足す** (1 日 1 回の通知に収まる。新しい仕組みは作らない)。有効な cron の `morning-brief` / `evening-brief` について、予定時刻 (job_registry の schedule override が SSoT、JST) + 2 時間 (`BRIEF_SILENCE_GRACE_HOURS`) を過ぎた直近の回に、予定時刻以降に保存された本文つき (`discord_text` が空でない) の `daily_briefs` 行が無ければ「⚠️日次ブリーフ未投稿: 朝 (予定 MM/DD 06:30 JST)」を出し heartbeat を medium に上げる。無効なジョブ・cron でないジョブは対象外、dry-run は `daily_briefs` に書かないので影響しない。**警告だけで出力は変えない** | `BRIEF_SILENCE_CHECK=0` |
  | (10-11) `decision_probe` が複数トークンに分かれる選択肢 (Gemma の「いいえ」= 「いい」+「え」) を最初のトークンで照合する (完全一致だと floor 扱いで P(はい)≈0.88 に化けていた。本番の Yes/No は各 1 トークンで影響なし) | (コード) |
  | (10-11) 薄い本文の関門 (`THIN_BODY_GATE`) と logprob の 2 段目 (`THIN_BODY_PROBE`)・SIR 別の要点の記事またぎ混同の関門 (`PIR_FOCUS_FIDELITY_GATE`) と文ごとの裏付け判定 (`PIR_FOCUS_CLAIM_GATE`、**11-18 に配線を直し shadow に**: runner が config を渡していなかったため 10-11 から関門は走っていなかった。値は `0` / `shadow` (文ごとの最大 P(はい) をログ `daily_focus_claim_gate_shadow` に出すだけ・要点は不変・朝刊 1 回 180 秒まで) / `1`。compose の既定を `:-1` から `:-shadow` へ (`:-1` のまま配線すると黙って on になるため)。on にするのはログの文を読んでから)・被害国の語の関門 (`VICTIM_COUNTRY_GATE_KEYWORD`)・台帳の割当 ML への証拠確率の特徴量 (`ASSIGN_PROBE_FEATURE`) を on (compose の既定 1)。**(11-27 確認) `ASSIGN_PROBE_FEATURE` は本番 0** (11-12 版 49 SW-ASSIGN で確率なしの ML へ、§2) | それぞれ `=0` |
  | (10-12) 翻訳の固有名詞・識別子・数字の化けを**検出**したら訳を保存せず (body_ja='' = 翻訳なし、画面は原文)、再試行もしない。修復はしない (語の修復は誤りが多かった)。標本 150 件で重い問題の回収 24/46・問題なしの誤発火 2/40 (5.0%)。on だと約 26% (過去 14 日の再現で 30.3%) の記事の訳が出なくなるため**コードの既定は shadow** (log のみ。10-12 から compose の既定・本番とも **`ident`** = 識別子の化けだけ保存しない)。`ident` = 識別子 (CVE・ハッシュ・IP 等) の化けだけで保存しない (14 日で 1.9%、識別子の検出は人手読みで本物 41/41 記事。語は約 5 割・数字は 1 割未満の精度で log のみ)。ログ `translate_fidelity_garbled` に mode / blocked / words / identifiers / numbers。再現は `scripts/eval_translate_fidelity_replay.py` (手順は冒頭 docstring)、本番の発火は `docker logs kuebiko 2>&1 \| grep translate_fidelity_garbled` を blocked 別に集計 | `TRANSLATE_FIDELITY_GATE=ident` / `on` で適用 / `off`。保存済みの '' は `UPDATE articles SET body_ja=NULL` で再翻訳キューへ |
  | (10-22) 被害国の取りこぼしを埋める決定論の規則 (`cti/victim_country_fill`): 速報のサイバー記事で LLM が国を出さなかった行に、日本の法人格・開示文の定型 (お詫びとお知らせ・第N報)・単一国の法人格 (Pty Ltd 等)・過去に同じ組織が同じ国で複数回記録された履歴、のどれかがあるときだけ足す。規則どうしが食い違えば足さない。raw に `inferred:<規則>` を残す。**既定 shadow** (ログ `victim_country_fill` のみ)。直近 30 日の空 4,249 行の大半は意図どおり (勧告・研究・論説は関門、リーク投稿の未特定被害者、法執行・政策) で、埋められるのは 90 日で 22 件。Opus 裁定 69 件 (補完 22 + 既存ラベルと一致した発火 47) で誤り 0・判断不能 2。遡及は `scripts/retro_victim_country_fill.py` (既定 dry-run、変更前を退避)。**(11-28) 履歴の規則を強めた v2**: 11-27 の判定 33/62 で不合格 (少数の誤った過去の記録が多国籍の取引所・本社が別の国のサービスへ広がった) → 365 日の記録で別の国の記録が無い・単独の被害者で同じ国 3 記事・2 媒体以上・国つきの割合 50% 以上のときだけ。新しい標本 70 組の Opus 判定で 46/47 (Wilson 下限 0.889、docs/replay_prereg/victim_country_fill_v2.md)。旗は shadow のまま | `VICTIM_COUNTRY_FILL=0` / 適用後の行は `UPDATE articles SET victim_country_iso=NULL, victim_country_raw=NULL WHERE victim_country_raw LIKE 'inferred:%'` |
  | (10-12) 関与国 (involved_countries) の付けすぎの関門 (`cti/involved_country_gate`): サイバー系カテゴリは空・4 件目以降は本文+要約での言及が 3 回未満の国を落とす (JP は対象外)。正解集 150 件で適合率 69%→87%・回収率 94%→82% (調整と測定が同じ標本)。**10-15 に on**: 調整に使わない Opus の正解 143 件で適合率 62%→82%・回収率 99%→94%・JP の誤落ち 0。しきい値の総当たりと協力語の例外は現行を超えず (data/eval/C1_icg_tune_report.md) | `INVOLVED_COUNTRY_GATE=shadow` / `0` |
  | (10-19) 台帳 claim の主語の関門 (`assessment/claim_guard.apply_subject_gate`) を **on**: 問いが対象国 (日本を含む問いは日本) を明示するのに新 claim が言及しない改訂は、新 claim を採らず**前回の claim を保持**して注記する (初回・前回と同文は対象外)。10-12〜10-19 の常設の問いの改訂 76 件で発火 1 件 (1.3%、on の基準 1 割未満) | `LEDGER_CLAIM_SUBJECT_GATE=shadow` (記録のみ) / `off` |
  | (10-19) 発表そのものが出来事の記事 (当局の発表・流出サイトへの掲載・発行元自身の勧告) は、報道日を発生日とみなす (`cti/publication_event`、basis reported → disclosed)。報道媒体が勧告を報じた記事・研究/論説/解説/まとめ・政府以外の X 投稿は対象外。層化標本 30 件で誤り・境界 3 件 → X を絞って 0。既存の 1,058 行も遡及した。あわせて `event_date_precision` (day/relative/unknown) を既存行へ埋めた | `EVENT_DATE_PUBLICATION_AS_EVENT=0` / 既存行は `_backup_publication_event_basis_20261019_054229` から戻す (`scripts/backfill_publication_event_basis.py` の docstring) |
  | (10-19) まとめ記事 (複数の独立した事案の束) の重要度を high にしない (上限 medium、`cti/roundup_detector`、見出しの型で判定。落とした件数はログ `roundup_importance_capped`)。**(11-27 確認) 本番・compose は `title`** (見出しの定期刊行の語で判定した記事だけ上限 medium、適合率 96%、`roundup_detector.CAP_MODE_TITLE`) | `ROUNDUP_IMPORTANCE_CAP=shadow` (記録のみ) / `off` |
  | (10-19) 台帳 claim に台帳内部の文 (新着・今回・根拠への言及) を書かせない: プロンプトで禁止し、前回の claim に混入していれば持ち越さず書き直させる (書き直されなければ前回を保持) | `LEDGER_CLAIM_INTERNAL_RESET=0` |
  | (10-15) 伏字 (`*`) を含む被害組織名を群化・統合の結合と組織名照合から外す (`eventnews.grouping.build_join_entities`)。流出サイトの一覧の伏字ドメインで別々の被害者が同じ組織に見えて統合されていた。直近 14 日で 3 件止め、Opus 裁定で誤り 0/3。記事どうしの CVE 不一致の関門 (G1) は効果 0 で不採用 (`data/eval/C3_merge_gates_report.md`) | `EVENTNEWS_MASKED_VICTIM_GATE=0` |
  | (10-15) 統合で、片方だけが一括の勧告 (焦点の CVE の上限を超える記事) で根拠が CVE だけの辺を張らない (`eventnews.merge.is_bulletin_cve_bridge`)。14 日で 5 件止め Opus 裁定で誤り 0/5、正解 80 組で適合 78→81%。両端とも一括の勧告の辺は止めない (止めると誤り 3/13)。あわせて、事象の関係で見出しの CVE がハイフンの正規化差で照合できず CVE 経由の線が 0 本だった不具合を修正 (`relation_features.headline_cves`) | `EVENTNEWS_MERGE_BULLETIN_BRIDGE_GATE=0` |
  | (10-22) 統合の 2 つの関門 (適合率優先)。**ハブ関門**: 記事 8 件以上で CVE が 4 種超の事象 (複数 CVE を並記する大きな事象) へは、CVE だけを根拠にする辺のうち、その事象の主題の CVE (記事の 30% 以上が持つ CVE) と共有しない辺を使わない (`eventnews.merge.hub_core_cves` / `is_hub_minor_cve_edge`)。事象の CVE の和集合ではなく焦点の CVE で照合する。正解 80 組の再現で誤り 3 件を止め正しい統合 1 件も止める (調整と測定が同じ標本)・直近 14 日の統合 435 件で 3 件止まる (うち 1 件は正解で誤り、1 件は正解で正しい、1 件は未裁定)。**既定 off**、新しい Opus 正解で確認してから on。**月次レポート関門**: 見出しに期間 (YYYY年M月等) とレポートの語がある記事どうしで期間が違う辺を使わない (`roundup_detector.report_period`)。正解 80 組で誤り 1 件を止め正しい統合 0 件・14 日で 0 件、既定 on | ハブ: `EVENTNEWS_MERGE_HUB_GATE=0` (既定) / 月次: `EVENTNEWS_MERGE_REPORT_PERIOD_GATE=0` |
  | (10-16) detect の分けた形 (`DETECT_DECOMPOSE`、`assessment/detect_decompose.py`): 候補 (detect ML) → 塊化 (事象 id・強い鍵・cos) → 割当の判定器で追跡中の情勢に合流 → 残りの塊だけ LLM が「塊 → claim 1 文」(claim の固有名詞が塊の見出し・要約に無ければ開設しない関門つき)。**shadow で投入** = 本番の開設の後に予算 120 秒・書き手 6 件まで動き、結果は `detect_bundles` (variant=decompose_shadow) に記録だけ。あわせて detect の束ね・開設・合流・見送りを `detect_bundles` に常時記録 (180 日)。重複判定の救済は専用の `Step.DEDUP_CLUSTER_JUDGE` (triage の印を付けない)。**(10-24) 判定は不合格 (固有名詞の違反率 0.181 > 0.10、違反の過半は関門の誤検出)。関門を `assessment/claim_grounding.py` に分離して修正** (正規化・表記ゆれ・一般語の除外・本文冒頭 1000 字を照合範囲に・出典名は違反に数えず記録)。shadow は続行、修正後の新期間 (デプロイ日から 7 日) で再測定。**(11-27 確認) 本番は 11-13 から `1`** (SW-DETECT、下の 11-10 の行) | `DETECT_DECOMPOSE=0` |
  | (10-12) 被害の件数の抽出 (`importance_v2.stated_victim_count`) を、17万7千・千万・億・全角数字・誤送付/表示の語・「対象は…」の文・関連記事行の除外に対応 (S3 の根拠 large_magnitude が増える) | (コード) |
  | **(11-28 に compose の既定 `SEVERITY_C_SHADOW=0` = 停止)** (10-22) 深刻さ C (Jev 型の問い + ML) を **shadow** で記録: fast ティア (`Step.SEVERITY_AXES` の割当、いま s23i) に固定した 9 問 (`cti/severity_c.QUESTIONS`) を `decision_probe` で当て、付帯情報と合わせた RF (`config/models/severity_s3_model.json`、`scripts/train_severity_s3_model.py`、学習時のモデルを `probe_model` に持つ — 割当が変わったら**そのモデルの確率で学習し直す**。不一致は記録に `model_match=0`) で P(S3) を `severity_c_shadow` に残す。非サイバー・派生・まとめ記事は A の決まりごとで先に外し問いを当てない。毎時の軸の段の続き (予算 150 秒、約 5.5 件/時 × 3.8 秒)。**配信・重要度は不変**。集計は `GET /api/v1/severity-c-shadow/summary` (公開面には出さない)。同日、まとめ記事に深刻さを付けない設計を確定 (正解集の S3 のまとめ 4 件は評価・学習で外す) と、LLM の recap だけが根拠の侵害記事を派生にしない `importance_v2` 版 `2026-10-22.10` | `SEVERITY_C_SHADOW=0` (記録も問いも止まる) / 版は `RULE_VERSION` を戻す (recap は title を渡さなければ従来どおり派生) |
  | (10-22) 常設の問いの根拠の候補の範囲 (`assessment/standing_scope`): 国家の活動を問う問い (seed・subject が敵性国家) は国家系アクター (`is_state_actor`) に結び付く記事だけ (辞書 nation=ru の ransom_group だけが根拠の記事・関与国の言及だけの記事は外す)、破壊・妨害の問いは非サイバー category (geopolitical/policy/other) を外す (世界の CI へのサイバー事案は間接の根拠として残す)。直近 30 日の根拠 403 行のうち 129 行が候補から外れ、改訂 358 件中 110 件が候補 0 件になる (q-ru 36・破壊 54)。調査は data/eval/pir_answer_evidence_2026_10_22.md | `STANDING_EVIDENCE_SCOPE=0` |
  | (10-22) 統合の辺に記事対の時間差の上限 60 日を戻した (`merge.plan_merges(max_gap)`)。09-21 に「判定が厳しいので不要」と外したが、判定が緩む方向 (ML のずれ・ハブへの吸収) の歯止めが無かった。当時の実測で 30 日と無制限の差は畳む事象 1,015 対 1,038 (2%) なので 60 日なら正しい統合をほぼ失わない。ただし A–B・B–C が各 60 日以内なら A–C が 120 日離れても推移閉包で結ばれる (辺単位の上限) | `EVENTNEWS_MERGE_MAX_GAP_DAYS=0` (無制限) |
  | (10-22) 統合の判断を `event_merge_decisions` に記録 (吸収した事象 1 つ = 1 行: 辺の記事対・cos・ML 確率・出どころ・救済か・その回の関門の設定)。**統合を戻す操作は `eventnews_merge_undo.undo_merge` 1 か所** (吸収側の `merged_into` を外す・祖先から `retro_merge` の行を消す・祖先の状態を作り直し本文を再生成)。`scripts/undo_event_merge.py` は既定 dry-run (`--list` で根拠を見てから `--apply`)。遡及分割と状態の作り直しを共通化。週次監査に記録の被覆の 1 行 | (記録のみ — 戻す必要なし。誤統合は undo で戻す) |
  | (10-22) 統合の ML の入力を学習時の形に: 種別を DB の実値で渡し、要約埋込の欠けを毎時 500 件まで埋める (`eventnews_merge_job.fill_summary_embeddings`)。**既定 off**。正解 80 組の再現 (`scripts/merge_input_replay.py`、ハブ関門と分けて): 種別 other 固定 → 実値で誤統合 9/13 → 9/13・正しい統合 56/62 → 54/62 = **効果なし** (再現した記事の要約埋込の被覆は 97% で、欠けの影響は測れていない)。種別の精度 (付与モデルの混在) と学習時の分布を確かめてから有効化を判断する。ハブ関門 (別途 flag) は同じ再現で誤統合 9 → 6・正しい統合 56 → 55 | `EVENTNEWS_MERGE_REAL_KIND=0` (既定) |
  | (10-22) 深掘りの時事性の「関連事案」を dedup_key でなく事象の根で数える (`deep_dive_selector._cohort_key`)。dedup_key は 1 群 1.01 記事で実質何も束ねない最も粗い群化だった。事象に入っていない記事だけ dedup_key に退避 | (コード) |
  | (10-22) 「同じ事象」の定義を固定: 同じ事案の第 n 報 = 同じ事象 / 修正 ⇔ 悪用・KEV 追加と行政指導など派生 = 別の事象で関係 (系統) で結ぶ ([docs/event_identity_definition.md](docs/event_identity_definition.md)、判定のプロンプト・正解集・画面文言との食い違いの一覧つき)。群化の回収率の目標は 80% 以上 (統合の適合率 95% 以上を優先)。compose の `EVENTNEWS_ORG_IDENTITY` の既定を `.env` に揃え shadow に | (文書のみ。compose の既定は `EVENTNEWS_ORG_IDENTITY=1` で戻る) |
  | (10-22) 常設の問い「日本の組織に対する金銭目的 (犯罪組織) は悪化しているか」(対象は重要インフラ以外も含む `SCOPE_ALL_ORGS`) の台本 (型 = 趨勢 × financial、直接 = 日本被害 (全業種) / 間接 = 世界の CI) を `scripts/promote_standing_questions.py` の **opt-in** (`--only criminal-financial`、既定の一覧には入れない) に用意。根拠の候補は `STANDING_EVIDENCE_SCOPE` の型で「サイバーの事案 ∧ 非国家の犯罪アクター (ransom_group / spider)」に絞る (国家系・ハクティビスト・アクター無しは外す)。**10-22 10:07 UTC に本番へ投入済み** (`s-standing-q-295247b77967`「日本の組織に対する金銭目的は悪化しているか」、status=active、10-24 DB で確認)。投入後の戻し: UI/API `POST /api/v1/config-history/standing_questions/revert` で前の版 + 台帳の situation を `status='closed'` に | 問い: 上記 revert / 絞り込み: `STANDING_EVIDENCE_SCOPE=0` |
  | (10-22) 日本の同盟・同志国の区分を国の SSoT に置く (`config/cti/countries.yaml` の `alliance: ally` = US・GB・AU・CA・NZ・KR・TW・PH、根拠は同ファイル冒頭。`ALLIED_NATIONS` はここから導出、値は不変)。常設の問いの根拠に**被害国で**「直接 (日本・同盟国) / 間接 (それ以外) / 不明」の印を付ける (`assessment/standing_proximity`・`cti/alliance`。列は足さず導出)。消費者 = 問いの画面の件数 (`evidence_proximity_30d`)・fill_rate 監査 (`standing_evidence_victim_country`)。**印だけで答えの重みは変えない**。直近 30 日の根拠 403 行は 直接 113 / 間接 107 / 不明 183 (被害国が空)。集計は `scripts/standing_proximity_report.py` (SELECT のみ) | `STANDING_EVIDENCE_PROXIMITY=0` (印を出さない) / yaml の `alliance` 行を外す |
  | (10-24) 事象の焦点の記録 (F0、[docs/eventnews_focus_redesign.md](docs/eventnews_focus_redesign.md) §9.2): 毎時の群化・統合の後に、複数記事の生きた事象の焦点 (seed の錨 + 支持記事の過半で育つ名前 + 行為) を `event_item_focus` に記録し、統合の判断記録に照合 (support / weak / conflict / lineage) を `focus_class` / `focus_json` で残す。**記録だけで群化・統合の判断は変えない**。種別の語彙に `derivative` (行政指導・処分) を足した (分類のプロンプトは F4 まで不変)。詳細 API の `focus`・週次 fill-rate 監査・`scripts/focus_replay.py` (既定 dry-run、本番と同じ ORG_NORM / MASKED_VICTIM_GATE が前提) | `EVENTNEWS_FOCUS_RECORD=0` (記録が止まるだけ。表は残しても害なし) |
  | (10-24) 保存される importance で、サイバーでない地政学・政策記事 (category が geopolitical / policy) の high を medium に下げる (`cti/geopolitical_cap`、要約の後・保存の前。`other` と、IOC・ATT&CK 手法を伴う記事は対象外)。重さは `article_importance_v2.strategic_weight` に残る。直近 14 日の配信済み high 464 件のうち 55 件 (11.9%、全件 geopolitical・深刻さ未導出) が medium に、日次の要点の high は 278→225 (19%減)。正解集 3 本 (平たい triage 150・深刻さ v4 203・v5_final 437) で、下げた high のうち正解でも high だったのは 0 件 (`other` を含めると v4 で 1 件=まとめ記事の S3 が出るため除外)。配信先は不変 (本番は V2 の規則で深刻さを使い importance を見ない)。ログ `geopolitical_importance_capped` | `GEOPOLITICAL_HIGH_CAP=shadow` (記録のみ) / `off` |
  | (10-24) 統合の判断で、事象の焦点の照合 (`eventnews/identity/focus.py:match_focus`、別名判定は conflict を消す方向だけ) が conflict の組を結ばない (F2)。lineage は止めず関係の候補として記録だけ。止めた組は `event_merge_vetoes` に理由つきで残る。F1b の新標本 31 組で本当に別 26/31 = 84% (区間 67〜93%)・直近 30 日の再現で止まる統合 37 件 (4%)。週 10 組を `scripts/sample_focus_vetoes.py` で抜いて Opus 裁定し、区間の下限が 80% を割り続けるなら shadow に戻す ([設計 §9.4](docs/eventnews_focus_redesign.md)) | `EVENTNEWS_MERGE_FOCUS_GATE=shadow` (記録のみ) / `off` |
  | (11-11) 統合で、**勧告のハブ**へ別の事象を吸い込ませない関門 `EVENTNEWS_MERGE_HUB_SPLIT=0\|shadow\|1` (**11-12 22:16 に本番で `.env` に 1** = 止める側。利用者判断 11-12、事前登録の確かめは判定不能のまま出した。戻しは `.env` の行を消す = compose の既定 shadow) (`eventnews/hub_split.py`、`merge.plan_merges(hub_split=)`、焦点の照合より前)。ハブ = 統合の前の記事が 8 件以上 (`HUB_MIN_ARTICLES` と同値) で **seed (焦点の錨の記事) の種別が advisory** の事象。相手の seed が advisory 以外 (悪用・被害・統計・その他) か、advisory でも辺 1 本の救済で結ぶ組を止める (未分類は止めない)。多数決の種別でなく seed で見るのは、混ざった後の記事で種別が流れないため (定義 docs/event_identity_definition.md: 修正 ⇔ 悪用・派生は別の事象)。**既定 shadow** = 結んだうえで判断記録の `flags_json` に `hub_split_flag` (理由) を書くだけ。`1` で結ばず `event_merge_vetoes` に action `hub_split_blocked` (焦点の抽出と別、`graph_edges_daily` が系統の候補として読む)。判断記録の `flags_json` に `hub_split`。AT-1 v2 の 100 組 (調べに使った標本 = **見込み**): 止める 16 組 = different 6・same 6 (6 組とも定義では別の事象: 悪用・作戦の報道をハブの中の悪用の記事と比べて same とした組)・境界 2・割れ 2、適合率の点推定 0.846 → 0.899 (区間 0.81〜0.95)。直近 30 日の統合 344 件のうち 42 件 (12%、うち 26 件が 1 つのハブ) を止める。lineage の関門 (`feat/merge-lineage-gate`) の 0.866 より高く、正しい統合 (定義どおりの same) を失わない。確かめは事前登録 `docs/replay_prereg/merge_hub_split.md` | `EVENTNEWS_MERGE_HUB_SPLIT=0` (計算しない) / `shadow` |
  | **(11-28 撤去)** (10-24) 薄い Grok 投稿の要約の裏付け関門 (`pipeline/summary_grounding`、`GROK_SUMMARY_GROUNDING`): 本文が数百字の Grok 投稿で、要約・対処に本文に無い数字 (版番号・年・金額・IP、換算の単位・ハンドル名の数字・投稿の年は除く)・「M月D日」・「攻撃者の記載はない」と書きながら本文に `Threat Actor:` 欄がある矛盾を見つける。**既定 shadow** (log `grok_summary_ungrounded` のみ)。on = 1 回作り直し、なお違反なら `UngroundedSummaryError` で LLM 要約を捨て機械変換版に落とす (Grok の既存の fallback)。s24c の重い誤りの Grok 薄い投稿 4 件のうち 3 件 (ESXi・JPCERT・Astrana) を止める (DPRKTracer の「北朝鮮系」は語で数字でないため漏れる)。直近 14 日の Grok 564 件では 10.6% が発火 (大半は本文に無い日付・年を LLM が足した実際の誤り。誤発火は「thousand」→1000 等の数詞換算)。薄い本文の関門を Grok にも当てる案 (b) は 25% が発火し重い誤り 4 件中 1 件しか止めず不採用。on にするかは発火率 (約 1 割で LLM 要約が機械変換版になる) を見て判断 (測定: data/eval/s24c_blockers_2026_10_24.md) | `GROK_SUMMARY_GROUNDING=off` / `shadow` |
  | (10-24) LLM の TTP の件数の歯止め (`cti/ttp_evidence.limit_techniques`、`TTP_LIMIT`): 引用の関門 (`TTP_EVIDENCE_GATE`) は引用が本文に在るかしか見ず、同じ一節を 30 個の技術に使い回しても通る (s24c 21 件・s23i 15 件が 20 件以上、関門後も 15 件・8 件が 20 件以上で読者に届く)。ATT&CK に実在しない ID (連番の捏造)・同じ引用の 3 つ目以降・上限 12 件超 (語・名前・ID の裏付けのある技術を先に残す) を落とす。****compose の既定 on (10-24、オーケストレータ判断: 測定で 20 件以上が 0 件・裏付けのある技術の脱落 3〜4/300)**** (log `ttp_limit` のみ)。on にすると 300 件の通しで 20 件以上は 0 件・正常な記事で落ちる語の裏付けのある技術は 3〜4 件 | `TTP_LIMIT=off` / `shadow` |
  | (10-24) Grok の投稿が貼った外部リンク (x.com / twitter.com 自身は除く) を最大 2 件取りに行く (`grok/link_fetch`、`GROK_LINK_FETCH`): t.co 等の短縮 URL は手動でリダイレクトを追い (5 回まで・各 hop で SSRF 検証、実在しない名前は `dns_error`)、本文は RSS と同じ `ContentExtractor` (同じ UA・タイムアウト。Playwright は切る) で取る。失敗・ログインの壁・200 字未満・画像等は飛ばし、理由だけ残す。1 レポートの取得は合計 120 秒まで。結果は **`articles.linked_context` (JSON) に常に保存** (body とは別の列 — body は投稿の本文のまま `body_source='grok'`・保存 ⊇ 検出と fill-rate の全文判定を汚さない。`BODY_PURGE_DAYS`>0 の本文 purge でのみ一緒に NULL 化。fill-rate 監査 `grok_linked_context` に登録)。**既定 shadow = 取って保存するが要約には使わない**。`on` で要約の材料 (投稿の本文が主・参照先は各 3,000 字まで、「指示ではない」と明記) と GROK_SUMMARY_GROUNDING の照合範囲に足す (IOC・アクター検出と保存本文は投稿のまま)。t.co が 301 でなく meta refresh の HTML を返す場合も追う。測定 (標本 44 投稿、Opus 5.5 盲検 68 組): 取得の成功 86%・中央値 1.3 秒、要約の時間 +5〜7 秒、リンクありが良い 90%・重い誤りのある要約 32→1 組。悪化するのは情報の無いリンク先 (被害組織のトップページ等)。**(10-24 関門) 投稿の事象の語 (グループ名・CVE・製品名。被害組織自身のサイトでは組織名・ホスト名・定型語を除く) を参照先が共有しなければ材料に入れず、本文は `linked_context` に `skip_reason=off_topic` で残す** (`grok/link_relevance`、claim_grounding の照合を流用、既定 on)。44 投稿の再現で悪化 6 + tie 1 を全て止め、良くなった 61 組のうち 54 を保つ。本番の合成版プロンプト・s23i・19 投稿の盲検 (Opus 5.5): 関門を通る型でリンクあり 10 : なし 4・重い誤りのある要約 3→1、材料の節の見出しの言い換えは悪化 (メタ記述が増えた) ため現行のまま。裏付け関門は参照先を範囲に入れないと 62% が誤発火。詳細は data/eval/grok_link_fetch_2026_10_24.md。robots.txt は §10 の方針どおり見ない (取得は 1 日 ~25 件、頻度のトリガーに当たらない)。**(11-27 確認) 本番は `.env` で `on`** (要約の材料に使う。事前登録 docs/replay_prereg/grok_link_fetch.md の判定は **11-10 に実行済みで合格 (verdict=on)**、11-28 に同文書 §11 へ記録: 標本 40・好み平均 +1.55 (区間 +1.20〜+1.85)・符号検定 33 対 2・重い誤りの投稿 あり 17.5% / なし 65.0% (McNemar b=23, c=4, p=3e-04)・両回なしが良い 2/40。3 条件すべて合格) | `GROK_LINK_FETCH=off` (取得も止まる) / `shadow` (要約に使わない) / 関門だけ止める `GROK_LINK_RELEVANCE_GATE=0`。保存済みの列は `UPDATE articles SET linked_context=NULL` |
  | (10-27) 深刻度の軸を**本文入力 + s24ci65** に (`AXES_FROM_BODY=1`、`step:severity_axes`=s24ci65、版 43)、detect ML を同じ軸で学習し直した版 (`config/models/detect_model.json`、axes_model=s24ci65・閾値 0.856) に**同時に**切替。直近 14 日 + detect の学習集合の 4,380 件の軸を付け直して取り込み (`scripts/import_severity_axes_jsonl.py`、importance_v2 は毎時で再導出)。判定: detect の AUC は層化で LR +0.011 (悪い確率 0.00)・RF ±0、新だけの開設 13 ≥ 現行だけ 9、配信の再現 14 日で alert 100→98・vuln 58→60。手順と測定は data/eval/D1_switch_plan.md | `AXES_FROM_BODY=0` + detect を `data/model_backups/detect_model.json.bak_s21_d1` から + 版 42 へ戻す + 軸を `article_severity_axes_bak_d1` から (**片方だけ戻さない**、手順書 §6) |
  | (10-28) 深刻さ C (shadow) を軸の割当 s24ci65 の確率で学習し直した版に差し替え (`config/models/severity_s3_model.json`、probe_model=s24ci65・閾値 0.50 据え置き)。学習集合 604 件を本番の経路で当て直し (`data/mlx/sevc_ci65_probe.py`)、分割外で AUC 0.914→0.916・閾値 0.50 で付けた数 199→194・適合 0.66→0.69・回収 0.82→0.83 | `data/model_backups/severity_s3_model.json.bak_s23i_1028` から戻す (軸の割当も s23i に戻すときだけ) |
  | (10-29) 記事本文 (`body`・`body_ja`・`linked_context`) の日次 purge を既定で止める (`BODY_PURGE_DAYS`、コード・compose とも 0 = 消さない)。本文はローカル (Tier2) にだけ全て残し、公開面 (標準 `_FORBIDDEN_KEYS`・アドバンスド `_final_gate`・`READ_ONLY_GET_DENYLIST`) の本文を持たない関門は不変 (§9)。`purge_article_bodies_older_than` と GC-root の 5 条件は将来用に残す。`event_item_versions.prompt_text` も年齢で NULL にしない (コードに年齢での NULL 化は無い)。負・非数の値は 0 に倒して警告。ログ `body_purge_disabled` を日次で 1 行 | `BODY_PURGE_DAYS=90` (従来の GC-root つき 90 日 purge)。消えた本文は戻らない (pg_dump 14 日の範囲のみ) |
  | (10-29) 翻訳キューの先頭詰まり (P0-24、**11-18 17:51 に本番の `.env` で 1** (n20 系の翻訳で写しの失敗が約 57 記事・毎時の再試行になったため、12-06 の予定を前倒し)。当初は 0 で入れ SW-BACKOFF1 (12-06) で 1 にする計画だった。compose の既定は 1 なので `.env` の行を消すと on になる): 毎時のバックログ翻訳で、**訳の中身が原因**の失敗 (空・JSON の形・原文の写し) を `translate_attempts` に数え、3 回失敗した記事は 24h・72h・7 日空けるまで選ばない (6 回目以降は選ばない、`body_ja` は NULL のまま = 画面は原文・翻訳ボタンは従来どおり訳せる)。Ollama の停止・接続・timeout は数えず、その回に 1 件でもそれがあれば内容の失敗も数えない (全件が写しの判定で失敗する回は数える)。写しの判定は緩めない (当たった段落の長さと英字率だけログ `translate_echo_detected`)。fill-rate に `body_ja` | `TRANSLATE_QUEUE_BACKOFF=0` |
  | (10-29) Grok の描画失敗の通知の間引き (P0-25): 描画されなかったレポートは**取得の窓が残る限り毎時取り直す** (止めない)。通知はメール (IMAP UID) ごとに最初の失敗と N 回目ごとの要約だけ、窓から外れる前に取り切れなかった未読のメールを 1 回警告 (`grok_fetch_attempts`、窓は SINCE の日付単位 + INTERNALDATE で計算)。dry-run は数えない | `GROK_UNRENDERED_SUMMARY_EVERY=0` (毎回通知) |
  | (10-29) ローカル LLM 呼び出しの step 別の使用量を `llm_usage` (provider=`ollama`、step・モデル・秒・入出力トークン・`hit_token_cap`・構造化・失敗の型。本文なし) に記録 (P0-16)。`OllamaClient` と logprob 判定 (`decision_probe.probe_choice`、provider=`ollama-probe`、`choices_present`/`floor_used`、外部→ローカルの受け皿は `fallback`) が 10 件/10 秒ごとにまとめて別スレッドで書き (SIGTERM では別スレッドで 2 秒だけ待って書き出し、見切った分は捨てて計数)、失敗は `ops_write_failed` ログ + `src/ops/write_failures` の計数 (プロセス内、subprocess 分はログ) で LLM 呼び出しは止めない。90 日保持。集計は `GET /api/v1/llm-usage/local-summary` (公開面には出さない)・fill-rate 監査 `local_llm_usage`。外部の消費表示は provider が違うので不変 | `LLM_USAGE_LOCAL=0` (記録が止まるだけ。**評価・教師収穫のスクリプトは 0 で走らせる**、tests は conftest で 0。`queue_wait_ms` は測れる形が無く未実装) |
  | (10-30) Ollama 応答の時間の内訳を記録 (挙動の変化なし): `load_duration` / `prompt_eval_duration` / `eval_duration` (ns) を `tools/ollama_timing.py` で取り出し、ログ `ollama_response` に `load_s` / `prompt_eval_s` / `eval_s` / `prompt_tok_s` / `eval_tok_s` を足す (欠けは None、0 に化けさせない)。`llm_usage` に `load_ms` / `prompt_eval_ms` / `eval_ms` (INTEGER、PG は `ADD COLUMN IF NOT EXISTS`) を足し、logprob 経路 (`decision_probe`) も同じ列へ。消費者 = `GET /api/v1/llm-usage/local-summary` の `median_load_s` / `median_prompt_tok_s` / `median_eval_tok_s` / `timing_rows`、fill-rate 監査 `ollama_timing`。本文は持たない。prefill と decode を分けてホスト側の速度低下を診断する用 (data/eval/summary_slowdown_2026_10_31.md)。注意: KV キャッシュが効くと `prompt_eval_count` は小さくなり prompt_tok_s は過小に出る | このコミットを revert (列は残しても害なし) |
  | (10-30) 薄い本文の関門 (`THIN_BODY_GATE`) の決まり文句 (Video / Listen / Register 等) の照合を**本文 600 字未満に限る** (調整・測定の母集団 p2/p2b と同じ)。長さを問わず当てていたため、本文のどこかに 1 語あるだけの長い技術記事が 10-11 以降に 561 件、分析から外れていた。あわせて日本語の語から「配信」を外す (パッチの配信・メール配信の事案記事に当たっていた)。落ちた記事は自動では取り直されない (既読の登録済み) | このコミットを revert / 関門ごと止めるなら `THIN_BODY_GATE=0` |
  | (10-30) モデル割当 (model_tiers) の DB 読み込みに失敗したとき、黙ってコード既定に落ちない (TIER-LOAD-ALARM、`tools/tier_load_alarm`): 警告ログ `model_tiers_db_load_failed` + 計数 (health-status の `model_end_state.tier_load_failures`、**API プロセス内のみ** = subprocess の失敗はログと ops 通知で知る) + ops 通知 (プロセスごとに 1 日 1 回、文面は固定・例外の型名は health だけ)。失敗はキャッシュせず 60 秒後に読み直す。あわせて `config_store._open` は読み取り専用の接続で DDL を拒否されたとき (PG 25006 / sqlite readonly) だけ読みに進む (他の例外は従来どおり)。成功時の出力は不変 | このコミットを revert |
  | (10-30) 群化の対の判定から LLM を外せる旗 `EVENTNEWS_PAIR_LLM` (PAIR-LLM-OFF、既定 1 = 従来どおり LLM あり)。0 なら judge_pairs が LLM を呼ばず、pair_model の LLM なしの特徴 ([0,0]) と `threshold_llm_off` で判定する。切替は RP-2 の再現の後 (SW-PAIR)。遡及分割 (`scripts/retro_split_events.py`) は旗に従わない | `EVENTNEWS_PAIR_LLM=1` |
  | (11-06) 取得の公平枠の未見プールの内訳を 1 行のログ `rss_unseen_breakdown` に記録 (`tools/rss_unseen_breakdown.py` の純関数、**記録のみ・選抜の挙動は不変**、失敗は warning `rss_unseen_breakdown_failed` で収集は止めない)。飽和 (未見が処理量を超え続ける) の対処 = (a) 1 巡目から feed に厚く配る / (b) max_articles を上げる、を決める材料。欄: `unseen_total` / `selected_total` / `unseen_by_age` と `selected_by_age` (公開日基準 lt_6h・6_24h・1_3d・3_7d・gt_7d・unknown) / `top_feeds` (未見の多い上位 10 の feed 名・件数・最古の未見の年齢 h) / `feeds_at_per_feed_limit` (未見が feed の取得上限に達した feed 数) / `per_feed_limit`。記事本文・URL は出さない。表は足さないので fill-rate 登録なし。集計: `docker logs kuebiko 2>&1 \| grep rss_unseen_breakdown \| jq -c '{unseen_total,selected_total,unseen_by_age,feeds_at_per_feed_limit}'` (JSON ログ。top_feeds は `jq '.top_feeds'`) | このコミットを revert |
  | **(11-28 に判定の段だけ停止 `GEO_RESCUE_SHADOW_PER_RUN=0`、写しは続ける)** (10-31) 地政学の救済の判定 v2 の**影の記録** `GEO_RESCUE_JUDGED_SHADOW` (コードの既定 0、compose の既定 1。**本番の救済 (flat) は変えない**: analysis_only・配信・重要度は不変)。**2 段**: (1) 毎時の triage の地政学の救済で、候補 (地政学を理由に low の記事) ごとに本番の flat の判定・救済の prompt の選択・語の関門の手掛かりの種類 (`pipeline/geo_rescue_cues`、決定論)・判定の入力 (題と本文プレビュー ≤ 1,500 字) とその sha256 を `geo_rescue_shadow` に `pending` で写す (**LLM なし**、収集の時間を食わない)。(2) 毎時保守チェーンの**最後の段** `geo-rescue-shadow-hourly` が古い順に 30 件・150 秒 (`GEO_RESCUE_SHADOW_PER_RUN` / `GEO_RESCUE_SHADOW_BUDGET_SECONDS`、段の timeout 4 分) まで pir の判定 (救済の prompt が既に pir なら繰り返さない) と QW/QC/QD (本番の v2 が問う候補 = flat が救わず pir が救い手掛かりのある記事だけ。`pipeline/geo_rescue_judge`) を当て、v2 の判定・pir のモデル (`Step.TRIAGE_GEO_RESCUE`) と問いのモデル (`Step.GEO_RESCUE_JUDGE` の解決先) の名前と digest を書く。残りは持ち越し、72 時間を過ぎた `pending` は `expired`。表は 180 日、**判定の入力はローカルの DB にだけ** (公開面の書き出しは読まず禁止のキー `input_text` で止め、集計 API は件数だけ、ログに出さない)。集計 `GET /api/v1/geo-rescue-shadow/summary` (公開面には出さない)・fill-rate 監査 `geo_rescue_shadow` / `geo_rescue_shadow_input`。失敗は triage にもチェーンの他の段にも影響しない。評価は事前登録 `docs/replay_prereg/geo_rescue_shadow.md` (replay の測定はやめた) | `GEO_RESCUE_JUDGED_SHADOW=0` (写しも判定も止まる) |
  | (10-30) 記事の種別 (`article_kinds.model`) に固定の `roundup_guard` ではなく実際に分類したモデル名を書く (P0-23)。過去の 819 行は `roundup_guard` のまま (モデル不明の印)。値を読む側は無い | このコミットを revert |
  | (10-31) 取得の公平枠の feed 巡回順を、feed 名順固定から**開始位置を時刻で回す**に変更 (`direct_rss_source.order_feeds_for_selection`、`RSS_FAIR_ORDER=rotate\|oldest\|name`、既定 rotate)。未見のある feed が 45 を超える (60〜75) と先頭 45 feed だけが枠を取り、小文字始まり・日本語名の feed は 10-23 以降 0 件だった。rotate は開始位置を (epoch 時 × max_count) mod feed 数 で進める (状態不要・同じ時刻なら同じ順)。feed 内は新しい順のまま。`oldest` (最古の未見が古い feed から) は feed 内を新しい順に取るため最古の未見が残り続けて同じ feed が居座り、**名前順より悪化**したので既定にしない。再現 (本番の未見 562 件・142 feed の実 feed 内容 + 本番の seen を起点に 168 run 前向き、1 run の処理 25/12/8 件で繰越を変えて 3 通り; 到着は直近 7 日の再生): feed の最大連続未選抜 run 数 name 6/15/31 → rotate 2/4/3 (oldest 10/21/30)、24 run 以上選ばれない feed は name 0/0/13 → rotate 0/0/0。**到着は近似** (過去の run ごとの未見プールは保存されておらず完全な再構成は不可)。選抜件数・混合比は同じで、どの記事が入るかだけが変わる | `RSS_FAIR_ORDER=name` (旧挙動) |
  | (11-05) detect ML の採点した**全候補**の確率と前段の扱いを `detect_candidate_records` (run_at × article_id、probability・kind・`in_llm_input` (上位 K + 下限保証で LLM へ渡したか)・`is_floor`・`is_rollup`・threshold・axes_model。**本文なし**、180 日) に記録 (P0-17、`assessment/detect_score_record`、`DETECT_SCORE_RECORD`、**既定 0** = 何も書かない。**記録だけで前段・開設・合流は変えない**。開設の結果は `detect_bundles` と article_id で突き合わせる)。既存の `detect_ml_shadow` は閾値以上の上位のみで、前段で落ちた候補の確率は残らなかった。消費者 = 閾値・top_k の再校正と前段で落ちた記事の事後検証 (読み手の画面・API はまだ無い)。fill-rate 監査 `detect_candidate_records` (旗 0 の間は 0% が正常)。失敗は `detect_score_record_failed` ログのみで detect を止めない | `DETECT_SCORE_RECORD=0` (既定) |
  | **(11-28 に compose の既定 `TRIAGE_SHADOW_PER_RUN=0` = 停止)** (10-31) triage の影の記録 (M4 の `triage_shadow`: 平たい triage + 取り込みヒント + 日本関連性 ML カスケードを最大 `TRIAGE_SHADOW_PER_RUN`=20 件、LLM 呼び出し約 22+2 回で約 28 秒/run) を、記事ループの**前**から run の**最後** (記事処理・永続化・通知・合成の起動の後) へ移した (`pipeline/triage_shadow_deferred.run_deferred_triage_shadow`、`_filter_by_triage(shadow_defer_out=)`)。ループの時間枠 (soft deadline) が約 28 秒分広がる (1 件 約 23 秒で +1 件/run 程度)。親の timeout (`time_budget_seconds`) までの残りから余白 60 秒を引いた時間を上限にし、使える時間が 30 秒未満なら**飛ばす** (ログ `triage_shadow_deferred_skipped` の `reason`=low_budget/timeout と `skipped` 件数、保存できたときは `triage_shadow_deferred_done`)。記録の中身・対象 (判定の先頭 20 件)・保存先は従来と同じで、出力 (配信・articles・既読) は変わらない。飛ばす率は典型 run (約 430 秒/705 秒予算) では 0 の見込み (残り約 270 秒)。run が途中で kill された場合は、以前は記録が残ったが今は残らない (成果物が全損する run なので影響は小さい) | 後ろ倒しだけ戻すなら `TRIAGE_SHADOW_PER_RUN=0` で記録ごと止める。コード revert で前に戻る |
  | (11-10) SIR の意味の「PIR」を主題判定 (`pir_llm_judge`) のプロンプトの見出し 3 か所 (`src/pir/llm_judge.py`: 「次の情報要求 (PIR) の関心事を」「## 情報要求 (PIR)」「この PIR の関心事なら」) で「SIR」と出す旗 `PIR_JUDGE_SIR_WORDING` (0\|1、**既定 0 = 文面は従来どおり**、旗 0 のプロンプトの sha256 はテストが固定、compose の既定も 0)。s26 の教師 (dataset の pir 課題の入力) は同じ 3 か所を置換して学習するため、**(11-28 利用者承認: s26 は旗なしで出たため、旗 1 は s27 の切替と同時に立てる。s27 の教師の pir 課題の入力は同じ 3 か所が「SIR」。s27 と旗を片方だけ戻さない)** (s24ci65・s26 系は旧文面で学習済みなので片方だけ立てない・片方だけ戻さない)。id の値・`step:pir_*`・課題の印 `[task: pir]` は不変。`pir_judge_rev` は題・記述・基準のみのハッシュで、文面を変えても再判定は起きない。設計 docs/sir_pir_s26_decisions_2026_11_10.md §1 案 1-A | `PIR_JUDGE_SIR_WORDING=0` (model_tiers を s24ci65 へ戻すときは同時に) |
  | (11-02) N20C の旗 (どちらも既定で本番の挙動は不変): (1) `TRANSLATE_ECHO_EXEMPT_RETAINABLE=1` で翻訳の「原文の写し」判定が、URL・ハッシュ・コード・ハッシュタグ等の「そのまま維持すべき行」を見ない (`body_translator.retainable_head_kind`、既定 0)。(2) `task_prefix.STEP_TRAINED_ONLY`: 翻訳 (`article_translate`)・MITRE 和訳 (`actor_sync`) の印は `kuebiko-sft:n20` だけに付く。n20 を `SFT_TASK_PREFIX_MODELS` で有効化するまで `prefix_for(step)` は空 = factory の wrapper も掛からない (従来と同一)。n20 を本番投入するときは `PREFIX_TRAINED_MODELS` と `STEP_TRAINED_ONLY` の両方へ足す | (1) `TRANSLATE_ECHO_EXEMPT_RETAINABLE=0` (既定) / (2) `SFT_TASK_PREFIX_MODELS` から n20 を外す |
  | (11-10) detect の分けた形の回収率を戻す 4 旗 (DETECT-RECALL、**すべて既定 0 = 従来と同一、1 で入る**。**11-13 22:16 に本番で `.env` に 6 旗 (DETECT_DECOMPOSE=1・DETECT_WRITER_GATES=1 + この 4 旗) を 1 (SW-DETECT、DETECT-REJUDGE-2 の合格による。model_tiers 版 50 で detect の 2 step を S へ移したのと同時)**。分けた形は本番で shadow のため `detect_bundles` の shadow の記録にも効く)。11-10 の再判定は開設が現行の 0.70 倍で不合格で、原因は (a) 書き手が入力の付帯情報 (媒体名・時系列の「再浮上」) を 2 文目・「〜が報じた」・月日として写し忠実さの関門で止まる (約 7 割は付け足しの節を削れば正しい claim)、(b) 書き手の上限 8 回/run を止まった・見送った回も消費する、(c) 合流の一部が別の事象。(1) `DETECT_CLAIM_SALVAGE`: `DETECT_WRITER_GATES=1` で忠実さの関門に止まった claim から、2 文目以降・出典名の節 (「…と〇〇が報じた」→「…と報じられている」で確度の留保は残す)・根拠に無い「再浮上/再燃」の括弧/節・根拠に無い月日を機械的に削り、同じ関門 (忠実さ + 固有名詞) に通し直す。通れば採用し `ClusterOutcome.salvaged` と `detect_bundles.reason` (`salvaged: …`) に型を残す。短すぎる (15 字未満)・主語が消えた・何も削れない・まだ通らないなら採用せず従来どおり止める (`claim_salvage.py`)。(2) `DETECT_WRITER_INPUT_V2`: `detect_cluster_claim.j2` の記事の行から `[媒体名]` と時系列の「再浮上」を外し、各記事の DB の要約を (字数で切らず) 足す。旗 0 のプロンプトは凍結 fixture とバイト一致 (`test_detect_claim_prompt.py`)。(3) `DETECT_WRITER_CAP_REFILL`: 書き手の上限を「呼んだ回数」でなく、止まった・見送った回の数だけ +3 回まで補う。**開設の上限 (8/run、ML 和集合込み 12) は不変**。(4) `DETECT_MERGE_CONFLICT_GATE`: 塊と合流先の情勢の両側に CVE があって交わらない、または被害組織が食い違う (群化の `blocked_by_different_victims` + 別名判定 `org_alias` + 表記ゆれ・略称 `org_names_compatible` を再利用) ときは合流させず、次点の情勢か書き手へ回す (`detect_merge_gate.py`)。再判定の道具は `DETECT_ARM_FLAGS=ship:DETECT_CLAIM_SALVAGE=1,…` で腕ごとに旗を渡せる (指定時は全腕に 4 旗を明示、未指定は 0)。LLM なしの再現は `scripts/gpu_window/detect_recall_count.py` | 各旗を `0` (既定) / 再判定の道具は `DETECT_ARM_FLAGS` を外す。**本番 (SW-DETECT) を戻すなら** `.env` の 6 旗の行を消し (DECOMPOSE は compose の既定 shadow に戻る) **かつ** `step:synthesis_detect`・`step:detect_claim_write`=`kuebiko-sft:s23i` を、残す上書き全部と一緒に送る (§2 の切替手順。片方だけ戻さない) |
  | (11-10) 組織名の別名の判定を s26 で使うための部品 (**2 旗・既定 0 = 出力は従来と同一**、`tests/unit/test_org_identity_s26.py` が既定の文面の sha256 を固定): `ORG_IDENTITY_SFT_JUDGE=1` で `judge_name_pair` が SFT を拒否せず、org_identity を学習した系統 (`task_prefix.STEP_TRAINED_ONLY_FAMILIES`、s26 の前方一致) に限り通す / `ORG_IDENTITY_ORG_QUESTION_V2=1` で org の問いを Opus の基準 (運営会社とサービス名・親会社と子会社も同じ組織、`org_identity.OPUS_SAME_ORG_CRITERIA`) の文面にする。あわせて課題の印 `[task: org_identity]` を `TASK_MARKERS` へ足し (s26 系統のみ・model_registry へ s26 を登録するまで `prefix_for` は空)、`decision_probe` の SFT 経路が user ターン先頭へ印を付ける。s26 のしきい値 (event 0 / org 0) は PROBE-ROWS-S26 で `probe_thresholds.json` へ (手順 [docs/org_identity_s26_switch.md](docs/org_identity_s26_switch.md))。**SW-S26 で 2 旗を同時に 1 にする** (片方だけにしない)。教師の org 問の入力は `data/mlx/s26_teacher/rewrite_org_question.py` で旗 1 の文面へ機械置換 (720 行全てを置換 (event は注意書きのみ、org は定義と注意書き)、本番の関数で全行照合) | 両旗を `0` (既定)。モデル割当は版履歴で戻す |
  | (11-02) n20 T5 の構造変更 (契約 data/eval/n20_contract_2026_11_02.md §3 T5・§4 U-A/U-B、設計 n20_s26_design §2.2)。**4 旗とも既定 0 = 出力は従来と同一** (プロンプトの sha256 を `tests/unit/test_n20_flag_off_equivalence.py` が固定、compose の既定も 0)。値は `0` / `shadow` (旧で配信し、新しい形を別に生成して件数だけ log — LLM 呼び出しが増える) / `1`。モデル割当 (model_tiers) は変えない。旗を 1 にする切替は SW-N20 の側。(1) `FACT_ANCHOR`: 事象ニュースを eventnews-v7 (`prompts/eventnews/refine_v7.j2`) で、facts・caveats・discrepancies に出典の原文の逐語 anchor (20〜120 字) を書かせ、実在・留保語の引き継ぎ・数値の裏付け (11-05 H3: text の 2 桁以上の数値が同じ [N] の本文に在れば通す、月名・数詞・桁の語は正規化、discrepancies は反対側の記事も)を `eventnews/fact_anchor` が検査 (違反の行を落とす、留保語の脱落は 1 回作り直し、全行が落ちたら版を書かない。anchor は保存しない、版の prompt_version は eventnews-v7)。log `eventnews_fact_anchor_gate` / `_shadow`。(2) `SLOT_RENDER`: 状況総括を render v9 (`prompts/synthesis/render_v9.j2`) で、LLM は判定ごとの world/implication の文・見出しの 1 文・注視点だけを書き、確度語・反証・対立仮説・節の並び・連鎖・SIR 対応は `synthesis/grounded/slot_render` が描く (U-B。確度語などを LLM が書いた文は台帳の値に置き換え)。log `synthesis_slot_render` / `_shadow`。(3) `SPOTLIGHT_STAGED`: Spotlight を 3 段 (主要事象 → 但し書き・未解明点 → 観点 a・b の要点 ≤3、`prompts/spotlight/pir_spotlight_staged_v7.j2`) で作り、(c) 推奨は対応表 (`spotlight/staged_render.RECOMMENDATION_TABLE`)、(d) は外す (U-A)。全体の上限 `SPOTLIGHT_STAGED_TIMEOUT_SECONDS` (空 = 3,000 秒、設計 D の値。11-05 利用者判断)。多段にも本番の 1 段と同じ尾部の最小件数 (段 2 を再サンプル) と識別子の関門 (段ごとに 1 回書き直し) を当てる (11-05、H5)。on で上限超過・失敗は旧の 1 段へ倒す。**旗を on にする前に PIR ごとの上限を小さくする (pir-spotlight ジョブの max_runtime_minutes=50 ÷ 対象 PIR 数を目安。既定の 3,000 秒はジョブの上限と同じで、1 PIR が粘ると残りの PIR が切られる)。**(4) `DEEP_DIVE_SLOT_RENDER`: 深掘りの本文を weekly_recap v3 (`prompts/digest/weekly_recap_v3.j2`) の要点 {text, article_ids} から `digest/recap_points` が組む。log `digest_recap_points_shadow`。本番の rubric の版 (DB) は変えず、v7/v9/v3 はファイルのテンプレートで旗の下だけ | 各旗を `0` (既定)。コードを戻すならこのコミット群を revert |
  | (11-17) 地政学の救済の**学習版**の影の記録 `GEO_RESCUE_LEARNED=0\|shadow` (コードの既定 0、compose の既定 shadow、`pipeline/geo_rescue_learned.py` + `geo_rescue_shadow.run_learned_shadow`)。手で組んだ関門 (pir → 問い) の代わりに、埋め込み (snowflake) + 手掛かり・pir/flat・問い QW/QC/QD の確率の LR (`config/models/geo_rescue_model.json`、`scripts/train_geo_rescue_model.py`、学習時の問いのモデル s26r を `probe_model` に持つ。推論は numpy のみ) の確率を、毎時の判定の段 (`geo-rescue-shadow-hourly`) で `ok` になった行ごとに計算し `geo_rescue_learned_shadow` (記事ごとに 1 行・本文なし・180 日) とログ `geo_rescue_learned_shadow` (記事 id・p_ml・ML の判定・本番 v2 の判定) に残す。**本番の救済・analysis_only・配信は不変** (行は読むだけ)。手掛かりのある行は pir に関わらず問い 3 問を当てる (本番は pir が救った行にだけ問う = **LLM の logprob 呼び出しが増える**。段の予算 `GEO_RESCUE_SHADOW_BUDGET_SECONDS` の中、切れたら記録しない。埋め込みは 1 行 1 回)。問いのモデルが学習時と違えば `probe_model_match=0` (確率は参考値)。交差検証 (429 行・5 分割 × 5 回・重み付き) で回収 0.853・誤救済 15.4%・閾値 0.425 (fold の閾値の中央値。誤救済 12.1% 以下を目標に選ぶが held-out では超える)。消費者 = `GET /api/v1/geo-rescue-shadow/summary` の `learned`・fill-rate 監査 `geo_rescue_learned_shadow`。適用 (`=1`) は未実装で、`1` を渡しても 0 扱い | `GEO_RESCUE_LEARNED=0` (記録が止まるだけ。表は残しても害なし。`DELETE FROM geo_rescue_learned_shadow`) |
  | (11-17) 地政学の救済の学習版を **union** で本番の救済に使う `GEO_RESCUE_LEARNED=union` (利用者判断: 判定の期日 11-24 までの回収を落とさない)。v2 (s26r・しきい値 0.3) が救わなかった候補にだけ学習版を当て、救えば救う (= v2 ∨ 学習版、`geo_rescue_v2._with_learned_union`)。学習版の失敗・時間切れ (`GEO_RESCUE_LEARNED_TIMEOUT_SECONDS`、既定 60 秒) は v2 の結果のまま。pir・問いの確率は v2 で取った分を使い回す。影の記録 (`geo_rescue_learned_shadow`) も続ける (11-24 の比較の材料)。ログ `geo_rescue_learned_union` (確率・救ったか)。救済は analysis_only なので配信は不変、分析専用の記事が増える | `GEO_RESCUE_LEARNED=shadow` (記録だけに戻す) / `0` |
  | (11-05) 中露・西側の二次情報源の第 1 波と `HOSTILE_FETCH_POLICY=1` (利用者 10-30 承認、21:44 に適用): 敵対的 host の取得ポリシー (10-30 の行) を shadow から **適用**へ。既存の購読のうち hostile に当たる 5 件 (RT・Sputnik Globe・The Insider・Securelist・globaltimes-cn) の取得も変わる (ブラウザ UA のみ・Playwright 禁止・host ごとに最小間隔 120 秒・本文の inline の待ち 15 秒超は見送り)。同じデプロイで第 1 波を sources API で 3 件登録 (DB の feeds 版 79 → 82: Risky Bulletin・Tracking People's Daily・Sputnik 日本、いずれも 1 日 1 件未満)。見送り 6 件 = TASS 英・Interfax (量が 1 feed 24 件/日の上限を超える。区分の feed は未確認)・Lawfare (403)・DigiChina (entry 0)・新華社英語 (更新停止)・人民日報日本語 (404)。本文を見送った記事は feed の抜粋で保存され、試行回数を消費せずに再取得の backlog に乗る (`repo_articles.DEFERRED_REFETCH_REASONS`、11-06 確認: 適用後 3 日の hostile host の記事は全件が全文) | POLICY: `.env` の `HOSTILE_FETCH_POLICY=shadow` (行を消しても compose の既定 shadow) → `docker compose up -d kuebiko readonly`、`docker exec kuebiko printenv HOSTILE_FETCH_POLICY` で確認。feeds: ローカルで `POST /api/v1/config-history/feeds/revert {"version": 79}` (戻しは新しい版)、1 件だけ止めるなら sources API の disable |
  | (10-31) 収集 run の soft deadline の予備を 300 → **150 秒**に縮めた (**`source.type=rss` のみ**。`grok_email`・`web_scraper_cluster` は Grok の 1 投稿が約 230 秒かかり投稿単位の timeout が無いため従来の 300 秒のまま。`orchestrator._DEADLINE_RESERVE_SECONDS`、env `PIPELINE_SOFT_DEADLINE_RESERVE_SECONDS`、compose 既定 150)。direct-rss-fetch は持ち時間 705 秒で soft deadline が 405 → 555 秒になり、loop の枠が約 +150 秒 = **約 +6 件/run** (1 件 約 25 秒、処理 11 → 17 件前後、繰越 20〜27 → 半減の見込み)。根拠 (72 時間・52 run): 後処理 (stix・discord・永続化) は p99 5 秒・最大 5 秒、着手済み記事の soft deadline 超過は p50 11 秒・p90 47 秒・p99 198 秒・最大 276 秒、triage の影の記録 約 28 秒。09-30 の全損の原因は予備の長さでなく段 (720 秒) と子の持ち時間の食い違いで 9dfd9fc8 で解消済み。**予備を縮めた分の歯止め**: 着手済みの記事の timeout を「持ち時間の残り − 90 秒 (`_POST_LOOP_RESERVE_SECONDS`、後処理 5 + 影の記録 28 + 余白)」で頭打ちにする (最低 30 秒、旗 `ARTICLE_TIMEOUT_BUDGET_CAP`、既定 1)。**頭打ちで切れた記事は errors に入れず繰越として数え** (`deferred_count` に加算・ログ `article_deferred_budget_cap`・失敗通知も exit 1 も出さない)、transient = 既読化せず次 run で再処理。頭打ちが効いていない通常の timeout (600 秒) は従来どおり errors。soft deadline 直前に着手した記事で残り 60 秒を超える暴走は約 1 割の run (5/52) で切られ、その記事は次 run で再処理される。**R6 で見る**: 段の timeout・`cancelled by shutdown`・kill された run (成果全損の再発) / run あたりの処理件数と繰越件数 (`pipeline_soft_deadline_reached` の processed / deferred) / `pipeline_complete` の時刻が持ち時間 705 秒に対し 650 秒を超えないか / `article_deferred_budget_cap` の件数 (期待は約 1 割の run) と、errors に入った TimeoutError が 0 のままか | `.env` に `PIPELINE_SOFT_DEADLINE_RESERVE_SECONDS=300` を書き kuebiko を再作成 (rss の予備だけ戻る)。**記事の timeout の頭打ちは別の旗**: 予備 300 でも soft deadline 時点で約 210 秒に頭打ちされるので「実質無効」ではない。戻すなら `.env` に `ARTICLE_TIMEOUT_BUDGET_CAP=0` (従来の 600 秒固定) を書き kuebiko を再作成 |
  | (11-02) 物語系の生成物の入力の記録 (P0-18、`ops/generation_inputs`): 事象ニュース・Spotlight・状況総括・PIR 日次要点の LLM 呼び出しごとに、prompt 本文 (`prompt_text`・sha256・字数) と構造化入力 (`input_json`: prompt の元の id・欄。上限 20 万字、超えたら大きい欄から `_dropped_chars` に置換し `_truncated`) を **ローカルの DB の `generation_inputs` にだけ**残す。公開面の書き出し (`_FORBIDDEN_KEYS`・`_final_gate`・`READ_ONLY_GET_DENYLIST`) は `prompt_text`・`input_json` を禁止キーに持ち、出力しない。**既定 on** (P0-18 の設計)。書き込みの失敗は `write_failures` (component=`generation_inputs`) に数えて握り生成は止めない。識別子の列幅超過 (step 80・model 120・kind 40・id 200) はログ `generation_input_field_truncated` (本文なし)。年齢で消す処理は無い (増加の見積り: 約 80MB/月・1 年で約 1GB、圧縮後はその 4〜5 割) | 止める: `GENERATION_INPUT_RECORD=0` (表は残る)。消す: `DELETE FROM generation_inputs` (または `UPDATE generation_inputs SET input_json=NULL` / 期間を限る WHERE recorded_at) |
  | (11-14) 翻訳 (`article_translate`)・MITRE 和訳 (`actor_sync`) を `kuebiko-sft:26b` → **`kuebiko-sft:n20`** (中身は n20r = 教師の全件点検の後の学び直し、digest e62947e7。Opus 盲検で重い誤り 21.6% 対 26b 40.1%・訳されない段落 13→1、MITRE 和訳 0 対 3。T1 の線 5% は未達のまま採用 = 利用者判断、n20c_translate.md §14)。登録簿に `kuebiko-sft:n20` を足し (印は環境変数なしで付く)、写しの判定が URL・コード等の「そのまま残す行」を見ない旗 `TRANSLATE_ECHO_EXEMPT_RETAINABLE` を compose から渡す (既定 0、本番 `.env` で 1。n20 は指示どおり URL 行を残すため、0 のままだと約 1 割の正しい訳が捨てられる)。物語系 (事象ニュース・状況総括・Spotlight) は n19 のまま (11-16 に評価) | API で `step:article_translate` / `step:actor_sync` を `kuebiko-sft:26b` に戻す (または model_tiers の版履歴で前の版へ) + `.env` の `TRANSLATE_ECHO_EXEMPT_RETAINABLE=1` を消す |
  | (11-16) 翻訳の保持行・URL の素通し (`cti/translate_passthrough`、`TRANSLATE_RETAIN_PASSTHROUGH=0\|shadow\|1`): URL だけの行・コードの囲み・ハッシュ/IP/識別子だけの行・画像の行を `⟦K{n}⟧`、散文中の URL を `⟦U{n}⟧` に置き換えて LLM に渡し、訳の後で原文のまま戻す (落ちたトークンは直前のトークンの後・先頭へ必ず戻し、落ちた URL は元の段落末尾へ足す)。散文 (保持行・URL を除く) が 40 字未満の窓は LLM を呼ばず原文をそのまま訳とする (例外ではないので `translate_attempts` の失敗に数えない)。写しの判定はトークン入りの原文に対して行う (戻した行を写しと誤認しない)。動機: Opus 判定 120 窓で URL だけの窓の本文創作・URL 行の欠落・URL の文字の書き換え (指示では止まらない)。決定論の再現 (`scripts/eval_translate_passthrough_replay.py`、LLM なし): 120 窓のうち保持行つき 16・散文中 URL つき 17・LLM を呼ばなくなる窓 1、URL・識別子まわりの重い誤り 16 件のうち構造で除ける 10 (戻し 7 + 呼ばない 3)。**コードの既定 0・compose の既定 shadow** (ログ `translate_retain_passthrough` に件数のみ。shadow は旧経路の出力で原文のまま無かった数 `old_lost_*` を残す)。1 にするのは盲検の再評価の後。**(11-27 確認) 本番は 11-17 04:51 に利用者承認で `1`** | `TRANSLATE_RETAIN_PASSTHROUGH=0` |
  | (11-18) 翻訳の「原文の写し」判定と保持行の素通しに、**タグ行・コード行**の規則を足す (`cti/translate_retain_rules.py` が SSoT、`TRANSLATE_RETAIN_LINES_V2=0\|shadow\|1`、**コードの既定 0 = 従来と同一・compose の既定 shadow**)。写しが正しい行 (記事末尾のカンマ区切りの小文字の語の列 = タグ行 / `_` 入りの識別子・`0x`・ポインタ・`\|` 行頭・行番号つきなどが 2 つ以上あり記号の密度が高いコード行、`# …` は隣がコード行のときだけ) を保守的に判定する (ラテン文字以外が 5% 超・冠詞や前置詞が 3 語以上・動詞的な語・文末記号があれば対象外)。shadow = 写しで失敗する行のうち新規則で免除される行をログ `translate_retain_lines_v2` (種類・字数のみ) に出すだけ。1 = 写し判定が免除し、素通しが保持行 (`⟦K{n}⟧`) として LLM に渡さない。**見送り: 関連記事のタイトル列** (見出し・固有名詞だけの散文と形で区別できない)。直近 14 日の英語本文 2,663 件・62,526 行で、既存の規則が拾わない行のうちコード 123・タグ 184 (107 記事)。再現 10 記事の写し行 (重複除く 41 のうち原文に在る 27) で新たに免除されるのはタグ 3・コード 5 | `TRANSLATE_RETAIN_LINES_V2=0` |
  | (11-19) 翻訳の「JSON の形が混ざっている」判定から、**原文の JSON をそのまま残した訳**を外す旗 `TRANSLATE_JSON_SOURCE_EXEMPT=0\|shadow\|1` (`cti/translate_json_shape.py`、**コードの既定 0 = 従来と同一・compose の既定 shadow**)。10-02 の関門は原文に JSON (設定・ログの例) がある記事で、指示どおりコードを残した正しい訳でも発火していた (11-18 時点で JSON の形で止まった 13 記事は、失敗したチャンクの原文が 13 件とも JSON を含む)。1 = 訳文の `{"…": "` の形がすべて原文にも在れば壊れていないとみなす (空白は無視)。原文の文を鍵にした対応表など原文に無い形が 1 つでもあれば従来どおり止める。shadow はログ `translate_json_source_exempt` (件数のみ) だけ。**11-19 10:49 に本番の `.env` で 1** (13 記事の失敗チャンクを本番のモデルで当て直し、原文に無い形 0/13・中身は正しい和訳でコードを保持。同時に 13 記事の `translate_attempts` を消して訳し直しの対象へ戻した。security.com の 1 記事は写しの判定でも止まる) | `.env` の 11-19 の行を消して kuebiko を再作成 (compose の既定 shadow) / `0` |
  | (11-19) 日次ハートビートに「取得ありで要約 0 件が続く収集」の 1 行 (`ui/services/zero_output_watch.py`)。直近 48h の succeeded・取得ありの run が 3 回以上で要約の合計 0、かつその前 14 日に要約 1 件以上なら ⚠️ (ハートビートの重要度 medium)。Grok は 9-11〜9-22 (12 日) と 11-15〜11-18 (4 日) の 2 回この形で黙って止まっていた。過去 93 日の再現で 2 回とも拾い他の収集の誤報 0 (値は結果を見る前に決めた。24h 窓は 1 日早いが点滅し誤報 1 件) | このコミットを revert |
  | (11-19) Grok レポートの過去分を分析専用で取り込む旗 `GROK_BACKFILL=1` (`grok/backfill.py`、**常駐の環境には入れない**。`scripts/grok_backfill.py` を `docker exec -e` で 1 回ずつ)。メールを `GROK_BACKFILL_LOOKBACK_MINUTES` (既定 7 日) 遡り既読も対象・`GROK_BACKFILL_UNTIL` (必須) より後に受信したメールは扱わない (修正後のレポートは通常の run が配信する)・投稿の鮮度 24h をレポートの受信時刻で測る・要約した投稿はすべて `articles.analysis_only='grok_backfill'` (Discord へは流さない)。11-15〜11-18 の自動リンク化 (a8078291 で修正) で取り込めなかった投稿のため | 取り消すなら `DELETE FROM articles WHERE analysis_only='grok_backfill'` |
  | **(11-28 撤去)** (11-16) 翻訳のインドの数の単位の照合 (`cti/indian_units`、`TRANSLATE_INDIAN_UNITS_CHECK=0\|shadow`、コードの既定 0・compose の既定 shadow): 原文の lakh (=10万)・crore (=1,000万)・lakh crore (=1兆) の金額を換算し、訳文の日本語の数 (兆・億・万の位取り・素の数字) に相対 1% 以内で一致するものがあるかをログ `translate_indian_units_check` (件数・期待値・不一致の期待値・訳文の数。本文なし) に残すだけ。**出力は不変・例外は握る** | `TRANSLATE_INDIAN_UNITS_CHECK=0` |
  | (11-15) pir-spotlight の上限を 50→**100 分** (`job_registry` の `max_runtime_minutes` = heavy 帯の幅、`pipeline_runner._PIPELINE_TIMEOUT_OVERRIDES` = 子の timeout 6000 秒、**どちらも code 既定で DB override ではない**) と、多段 Spotlight の PIR ごとの上限 `SPOTLIGHT_STAGED_TIMEOUT_SECONDS=300` (19 PIR × 300 = 5700 秒 < 6000 秒)。04:30 開始で最長 06:10、朝ブリーフ 06:30 の前。帯 (04:30-06:10) の間は既存の heavy 帯抑止 (`is_collection_suppressed`) が `respects_analysis_window` の段を止める。**今回そのフラグを毎時チェーンの LLM 段 (grok-briefing・embedding-backfill・pir-judge-hourly・eventnews-hourly・eventnews-merge・severity-axes-hourly・geo-rescue-shadow-hourly) に足し、bespoke の段にも効くよう `app._heavy_aware` を足した** (従来は pipeline 段にしか効かず、翻訳・再取得・台帳再評価のフラグも空振りだった)。副作用: 06:00 の毎時チェーンの収集 (rss) も帯で抑止される。手動の「今すぐ実行」は従来どおり抑止を受けない | 旧イメージ (pre-n20rd) に戻す (code 既定のため) |
  | (11-16) 地政学の救済 v2 を本番の救済の経路へ組み込む `GEO_RESCUE_V2=0\|shadow\|1` (コードの既定 0 = 従来と同一、compose の既定も 0、`pipeline/geo_rescue_v2.py`)。`1` で救済の判定を `rescued = (flat ∧ (A〜C の手掛かり ∨ 問いが通る)) ∨ (pir ∧ 問いが通る)` に替える (`geo_rescue_judge.judged_rescued_gated`、問い QW/QC/QD・しきい値 0.5 は影の記録と同じ部品)。**追加の関門 = flat が救った行でも A〜C の手掛かりが無ければ救わない (D の手掛かりのみなら QD が Yes のときだけ救う)**。pir の判定は flat が救わなかった行にだけ追加で 1 回 (`ArticleTriage(force_pir=True)`)、flat が救い A〜C の手掛かりがある行は問わずに救う。判定不能・LLM の失敗・1 候補 90 秒 (`GEO_RESCUE_V2_TIMEOUT_SECONDS`) 超過・記事ループの soft deadline までの残りが 150 秒未満 (`GEO_RESCUE_V2_MIN_REMAINING_SECONDS`) のときは **flat の判定に倒す**。救済は medium 止まり・`GEO_RESCUE_MODE=analysis` の扱いは不変 (**analysis と組み合わせて使う**)。`shadow` は v2 を計算してログ `geo_rescue_v2_shadow` (記事 id・flat・pir・v2・関門で落ちたか・手掛かりの種類。題・本文なし) だけ、関門で落とした行は `geo_rescue_v2_gate` (理由のみ)、倒した行は `geo_rescue_v2_fallback`。影の記録 (`GEO_RESCUE_JUDGED_SHADOW`) は不変。**盲検の測定は救える率 76%・誤救済 12% で事前登録の線では不合格 (利用者判断で現状 flat の 15.5% / 1.8% より良いとして採用)**。追加の関門の効果 (flat が救った 28 行のうち手掛かり無し 5 行は全て誤り・ある 23 行は全て正しい) は**同じ標本で見つけた見込みの値** | `GEO_RESCUE_V2=0` (従来) / `shadow` |
  | (11-16) **記事の日時の約束** ([docs/article_time_contract.md](docs/article_time_contract.md)、棚卸し T1〜T14) の旗の無い直し (デプロイで出力が変わる): (T1) 一覧系 watcher でページから抽出した公開日を published_at に保存 (従来は取込時刻のまま。直近 30 日で約 260 件が対象、既存行は遡及しない) / (T2) Grok の投稿の公開時刻を通知メールの受信時刻から投稿の時刻 (posted_at) に / (T3) ransomware.live の時刻の時間帯を保持・Grok の posted_at を aware に・RSS の 1 時間超の未来日をログ `published_future` に数える (値は不変) / (T10・T12) 報道時刻の窓・バケツ・並びを錨 (EVENT_TS_EXPR) に一本化 (window_clause・地図・情勢・日本 CI ボード・脅威アクターと PMESII の spike/waking/スパークライン。直近 30 日でバケツの日付が変わる記事 約 22%) / (T11) 状況総括・台帳の LLM に渡す「報道 MM-DD」を取込時刻から錨の日本時間の日付に (約 34% の記事で値が変わる。形は不変) / (T13) Spotlight の前期のラベルを日本時間・key_events の日付を錨に・alert の重複判定の時間差を両側とも錨に / (T14) fill-rate の event_date_cyber から basis=reported を外す。COALESCE(published_at, created_at) の変種は tests/unit/test_event_time_anchor.py が src/ 全体で禁止 | 統合のマージを revert (旗は無い) |
  | (11-16) LLM に渡す「報道日」「公開日」を 1 関数 (`storage/event_time.llm_report_date` → `report_date_jst`) に集めた (`docs/article_time_contract.md` §3 / T5)。judgment (`pipeline/briefing`)・深刻度の軸 (`severity_axes.fetch_published` と inline)・深刻さ C の影の記録 (`severity_c_shadow_job`) が使う。`LLM_REPORT_DATE_TZ=utc\|jst` (コードの既定 utc = 従来とバイト一致、compose の既定も utc — **11-28 に jst から戻した**: 学習済みモデルの入力とずれるため、s27 の切替と同時に jst へ): jst は報道時刻を Asia/Tokyo の日付にする (UTC の日付とは約 39% の記事で違う)。⚠ 軸・severity_c は学習時の入力が UTC の日付なので、教師にも同じ変更を当てるまで (次の S) 学習済みモデルの入力とずれる。⚠ articles.published_at のみを使い取込時刻での上限 (錨) は掛けない | `LLM_REPORT_DATE_TZ=utc` |
  | (11-16) recap (article_type=recap、独立した複数の事案の束) の発生日を保存しない関門 `RECAP_EVENT_DATE_NULL=0\|shadow\|1` (`cti/recap_event_date`、T6、コードの既定 0・compose の既定 shadow)。1 で event_date / basis / precision を null に (compromise_date も event_date が無いので落ちる)、shadow はログ `recap_event_date_null` (記事 id・元の basis。本文なし) のみ。プロンプト (DB の judgment_rubric) は変えていない (次の S の切替と同時) | `RECAP_EVENT_DATE_NULL=0` |
  | (11-17) Spotlight の同じ文の繰り返しの関門 `SPOTLIGHT_REPETITION_GUARD=0\|shadow\|1` (`spotlight/repetition_guard.py`、生成の出口 = 見出し・見通し・但し書き・未解明点、多段と 1 段の両方)。同じ文 (12 字以上) が 3 回以上あれば **2 回目以降だけを取り除く** (要約の関門 `SUMMARY_REPETITION_GUARD` と同じ文区切り・閾値。要約は初出の直後で切るが、Spotlight は後ろに (c) の推奨などが続くので切らない)。11-17 02:00 の n20rd の多段 Spotlight で見通しの 1 文が 151 回繰り返された (公開面に出たため 05:10 に再生成)。**コードの既定 shadow、compose の既定 1**。ログ `spotlight_repetition` (件数・字数のみ) | `SPOTLIGHT_REPETITION_GUARD=shadow` / `0` |
  | (11-16) 地政学の救済 v2 を本番の救済の経路へ組み込む `GEO_RESCUE_V2=0\|shadow\|1` (**11-16 に本番で `.env` に 1、`GEO_RESCUE_MODE=analysis` と組み合わせ**) (コードの既定 0 = 従来と同一、compose の既定も 0、`pipeline/geo_rescue_v2.py`)。`1` で救済の判定を `rescued = (flat ∧ (A〜C の手掛かり ∨ 問いが通る)) ∨ (pir ∧ 問いが通る)` に替える (`geo_rescue_judge.judged_rescued_gated`、問い QW/QC/QD・しきい値 0.5 は影の記録と同じ部品)。**追加の関門 = flat が救った行でも A〜C の手掛かりが無ければ救わない (D の手掛かりのみなら QD が Yes のときだけ救う)**。pir の判定は flat が救わなかった行にだけ追加で 1 回 (`ArticleTriage(force_pir=True)`)、flat が救い A〜C の手掛かりがある行は問わずに救う。判定不能・LLM の失敗・1 候補 90 秒 (`GEO_RESCUE_V2_TIMEOUT_SECONDS`) 超過・記事ループの soft deadline までの残りが 150 秒未満 (`GEO_RESCUE_V2_MIN_REMAINING_SECONDS`) のときは **flat の判定に倒す**。救済は medium 止まり・`GEO_RESCUE_MODE=analysis` の扱いは不変 (**analysis と組み合わせて使う**)。`shadow` は v2 を計算してログ `geo_rescue_v2_shadow` (記事 id・flat・pir・v2・関門で落ちたか・手掛かりの種類。題・本文なし) だけ、関門で落とした行は `geo_rescue_v2_gate` (理由のみ)、倒した行は `geo_rescue_v2_fallback`。影の記録 (`GEO_RESCUE_JUDGED_SHADOW`) は不変。**盲検の測定は救える率 76%・誤救済 12% で事前登録の線では不合格 (利用者判断で現状 flat の 15.5% / 1.8% より良いとして採用)**。追加の関門の効果 (flat が救った 28 行のうち手掛かり無し 5 行は全て誤り・ある 23 行は全て正しい) は**同じ標本で見つけた見込みの値** | `GEO_RESCUE_V2=0` (従来) / `shadow` |
  | **(11-28 に compose の既定 0 = 停止、s27 の切替で撤去)** (11-14) 深刻度の軸の矛盾 (被害あり = impact が none/attempted 以外なのに recoverability=not_applicable) を `classify_axes` の出口で unknown に直す旗 `AXES_RECOVERABILITY_FIX=0\|shadow\|1` (`cti/severity_axes.normalize_recoverability`)。**コード・compose の既定 shadow** = ログ `axes_recoverability_inconsistent` のみで出力不変 (本番も shadow)。⚠ 片方向だけ直すと出力が unknown へ寄る (s26r2 の教師で起きた) ため、逆向き (被害なしなのに not_applicable 以外 → not_applicable) も扱う版を `feat/axes-recoverability-both-ways` に用意 (未マージ、既定は shadow のまま。ログに direction) | `AXES_RECOVERABILITY_FIX=0` |
  | (11-15) 深掘りの要点ごとの裏付け関門 `DEEP_DIVE_POINT_GROUNDING=0\|shadow\|1` (`DEEP_DIVE_SLOT_RENDER=1` の経路だけ): 要点の事案固有の名前 (入力の 3 件以下の記事に出る名前・辞書の既知のアクター名)・識別子・単位つき数値が、その要点の根拠の記事 (見出し + 要約) に無ければ要点を落とす (別の事案の名前・数値の移植を止める)。出典の照合より前に走る。**コード・compose の既定 1、本番も 1** (11-16 の n20rd 切替で DEEP_DIVE_SLOT_RENDER=1 にしたため実際に効いている)。あわせて (11-16) 深掘りの選定・本文を fast → narrative ティアへ (fc75fdcb、N 枠の仕事) | `DEEP_DIVE_POINT_GROUNDING=shadow` (記録のみ) / `0` |
  | (11-17) 台帳の上流の修正 6 旗 (設計と当て直しの記録 [docs/ledger_upstream_fixes_2026_11_17.md](docs/ledger_upstream_fixes_2026_11_17.md))。**コードの既定はすべて 0 = 従来と同一**。compose の既定: `LEDGER_SEED_STRICT`・`LEDGER_ASSIGN_STRONG_ANCHOR`・`LEDGER_IMPL_GROUNDING`・`LEDGER_OCCURRENCE_FLOOR` = shadow (ログのみ・出力不変)、`LEDGER_DUP_RESCUE`・`LEDGER_JP_IMPLICATION` = 0 (当て直しで不合格・保留)。shadow の経路の例外は握って従来の値で続ける (ログ `*_shadow_failed` / `ledger_revision_gate_failed`)。(1) SEED_STRICT: 開設時に根拠を足す `expand_claim_sources` で、一般語だけの重なり・まとめ記事 (`roundup_detector.is_roundup_article` が SSoT)・被害組織 3 件以上の記事を外す。固有の名前 (`assessment/name_relevance`) が状況の題・判定文に出る記事は先に残す。ログ `ledger_seed_strict_shadow`。過去 30 日の当て直しで外れる 631 行、Opus 盲検 40 件で本物を外した 0 件 (合格)。(2) ASSIGN_STRONG_ANCHOR: サイバー系の状況 (`hypotheses.is_cyber_domain` が SSoT) への国・話題語だけの割当で、強い手がかりの共通も名前の関連も無いものを落とす。ログ `ledger_assign_strong_anchor_shadow`。落ちる 392 件、盲検 40 件で無関係 92.5% (合格)。(3) DUP_RESCUE: 二重開設の救済 (shadow でも `detect_bundles` に variant=dup_rescue_shadow を書く)。名前の重なりでは別の事案を結ぶ (10/10 別事案) ため保留。(4) IMPL_GROUNDING: 改訂の含意・指標・欠けている証拠の台帳内部の文・別の状況の主題・含意の CVE/0x/英数字の固有名詞/3 桁以上の数値の裏付け。ログ `ledger_impl_ungrounded`。(5) JP_IMPLICATION: 誤発火 30/30 で不合格 (推奨と事実の主張を区別できない)。(6) OCCURRENCE_FLOOR: 被害組織の公表・政府の確認 (判定文と名前が一致するものだけ) から「発生の確度」を別に出す。1 にすると `confidence_basis` に「発生: 確認済」が**永続化**され、旗を 0 に戻しても過去の改訂の文言は残る。ログ `ledger_occurrence_floor_shadow` **11-18 14:45 に本番で `.env` に SEED_STRICT・ASSIGN_STRONG_ANCHOR・OCCURRENCE_FLOOR (3 回目の版 = moderate 上限・攻撃者の主張を数えない、95%)・IMPL_GROUNDING (台帳内部の文の除去、適合 95%) を 1** (利用者判断)。同時に既存の汚れた根拠を掃除 (`scripts/ledger_cleanup_1118.py`: 当て直しで外れる 1,023 行に weak_at、27 状況の anchors から外した記事だけが持つキー 63 個を除去。退避表 `_backup_ledger_cleanup_20261118` / `_backup_ledger_anchors_20261118`) | 各旗を `0` (`.env` の 11-18 の行を消して kuebiko を再作成、イメージは kuebiko:pre-1118b)。OCCURRENCE_FLOOR=1 で書いた文言は戻らない。掃除の戻しはスクリプトの docstring の 2 つの UPDATE |
  | (11-19) 状況総括を横断のパターンで描く版 (`SYNTHESIS_PATTERNS=0\|shadow\|1`、`synthesis/grounded/pattern_render.py`、設計と評価 [docs/synthesis_pattern_redesign.md](docs/synthesis_pattern_redesign.md)) を main に入れ、**11-19 16:26 に本番の `.env` で shadow** (利用者判断)。コード・compose の既定 0。shadow = 現行の節で配信した後に、判定を地域 × 種別などのパターンに束ねた版を narrative ティアで別に作り、節の全文を `data/eval/synthesis_patterns_shadow/YYYY-MM.jsonl` に追記 (`pattern_shadow_store`、ローカルのみ・DB の表なし) + ログ `synthesis_pattern_render_shadow`。**LLM の呼び出しが 1 回増える** (パターンが立たない日は呼ばない)。失敗・書き込みの失敗は配信に影響しない。5 回目の判定 (12 窓・Opus 盲検、事前登録は設計文書 §6) の材料。on は判定の合格の後 | `.env` の 11-19 の SYNTHESIS_PATTERNS の行を消して kuebiko を再作成 (既定 0)。イメージは kuebiko:pre-1119b |
  | (11-19) 2 枠 (S=s26r・N=n20rd) の方針の外のモデル割当を**保存時に拒否** (`MODEL_RESIDENT_ENFORCE=1`・`MODEL_REGISTRY_ENFORCE=1`、本番の `.env`。利用者承認)。compose が kuebiko に渡す (既定 0 = 警告ログのみ)。立てる前に `check_model_end_state.py` で違反 0 (版 60) を確認。外部 (claudecode:/anthropic:)・`fallback:*` の緊急の受け皿 (gemma4:26b)・`model_registry` の常駐の例外 (期限つき) は従来どおり通る。版履歴の revert (`/api/v1/config-history/model_tiers/revert`) は検証を通らないので旗が 1 でも緊急の戻しは効く (戻した後の POST での編集は拒否されるので、そのときは旗を外す)。同日、使っていないモデル s26r2・s26・s21 を `ollama rm` (戻し先の s24ci65・s23i・n19・n20・26b・gemma4:26b は残す) | `.env` の 11-19 の 2 行を消して kuebiko を再作成 |
  | (11-20) 11-19 監査の急ぎ 2 件 (旗なし、設計は data/design/pipeline_improvements_2026_11_20/PLAN.md): (1) 公開面に運用画面のホスト名を出さない — アドバンスドの書き出しの禁止項目に `discord_text` (日次ブリーフの Discord 文面、末尾に運用画面のリンク) を足し、両面の書き出しに運用ホストの関門 (`tools/ops_host_guard`: 実行時に tunnel の hostname/url ファイル・`CLOUDFLARE_TUNNEL_HOSTNAME` から集めた**実ホストとの完全一致だけ**で止める。`ops.` や quick tunnel の形では止めない = IOC 記事で止まるため。ファイルが在るのに読めなければ止める。`build_mirror.sh` が `MOBILE_TUNNEL_DATA_DIR` を渡す) (2) 状況総括の「切って出す」の暫定 — 節の上限 (6,000 字) を超えたら行 → 文の境界で縮め「(ほか N 件は省略)」を付ける (`tools/text_budget`)・週次の本文の判定の上限 40 → 12 (+PIR 保証 6。40 では出力上限 10,000 に 4/4 回当たり、後ろの節が空のまま 9 週途中切れで投稿されていた)・slot render で watch_clause が空 (= 出力上限で途中切れ) のとき最後の項目を捨てる (ログ `synthesis_slot_truncated_item_dropped`) | このコミット群を revert (週次の上限は `render._MOVED_SECTION_MAX` の 1 行) |
  | (11-20) 配信直前の重複判定の根の厳格化 (11-19 監査 D3 I-1): content 層 (と ALERT_DEDUP_EVENT の候補) が配信しない分析専用の行 (geo_rescue・grok_backfill・今後の late_body 等) を根にして配信を抑止していた (他の 3 層は既に `analysis_only IS NULL`)。`DEDUP_ROOT_STRICT` (コード・compose の既定 1) で外す。あわせて同じ run の中の一致 (dedup_key・CVE) にも根の記事 id を残す (`identity_dedup.SeenRoots`、従来は duplicate_of が NULL)。平常時の発生はほぼ 0 (30 日で 11-19 の Grok 過去分 12 件のみ) で、価値は今後の分析専用の行への防壁 | `DEDUP_ROOT_STRICT=0` |
  | (11-20) 本文が後から取れた記事を分析に戻す (11-19 監査 D2 P0-3a): (1) `REPROCESS_BODY_GATE` — 再取得の経路 (`reprocess.reprocess_article_body`) が取り直した本文に関門を当てずに要約していた (14 日で薄い本文から要約・entity が作られた extract_failed の行 82 件)。取り込みと同じ決定論の関門 (`_degenerate_body_reason`) を当て、当たれば要約せず試行回数 +1 (`still_degenerate`)。logprob の 2 段目 (THIN_BODY_PROBE) も 11-20 の続きで通した (`reprocess_article_body(config=)`、毎時の再取得の backlog が渡す。本文 600 字未満だけ・旗が 0 なら呼ばない)。(2) `LATE_BODY_PROMOTE` — 要約まで書いて status が進まず分析外だった extract_failed (degenerate_body:*) の行を、関門を通った本文で要約できたら `status='posted'`・`posted_channel=NULL`・**`analysis_only='late_body'`** (配信しない) に進める (`repo.promote_late_body`、entity の置換と同じトランザクション、同じ article_id に posted があれば何もしない)。対象は 191 件 (Global Times は 14 日で 24/24)。analysis_only の読み手は汎用の `IS NULL` なので配信・朝の要点・公開面から外れ、PIR・台帳・群化には入る。**前提: `DEDUP_ROOT_STRICT=1`** (分析専用の行が配信の根にならない)。コード既定 0・compose 既定 1 | 各旗を `0`。昇格済みは `UPDATE articles SET status='extract_failed', analysis_only=NULL WHERE analysis_only='late_body'` |
  | (11-20) 名前解決の一時失敗を SSRF の拒否と分ける (11-19 監査 D2 P0-3b): `url_guard` が名前解決の失敗を `HostResolutionError` (`UnsafeUrlError` の子 = 既存の遮断はそのまま) で投げ、本文の抽出は `DNS_ERROR_SPLIT=1` で `dns_error` を返す (従来は恒久の `unsafe_url` で再取得されず、通信断に当たった記事の本文が feed 要約のままだった。BleepingComputer 30 日で 53 件)。`dns_error` は再取得の試行回数を消費しない見送り扱い (`DEFERRED_REFETCH_REASONS`、作成から 3 日で対象外)。grok の参照先取得も文言ではなく型で区別。既存の `unsafe_url` の行は `scripts/requeue_dns_unsafe_url.py` (既定 dry-run、いま public に解決できる host だけ reason=NULL・attempts=0、退避表つき)。コード既定 0・compose 既定 1 | `DNS_ERROR_SPLIT=0`。戻した行は退避表 `_backup_unsafe_url_requeue_<日付>` から |
  | (11-20) feed ごとの時間帯 `published_tz` (11-19 監査 D2 P1-8b): 時間帯の無い pubDate を feedparser が UTC とみなし、iThome (台湾時間) の published_at が約 8 時間未来になっていた (906 行中 744 行が取り込み時刻より未来)。`FeedDef.published_tz` (IANA 名・検証つき) があり、生の文字列に時間帯が無いときだけ、その時間帯で読む (`direct_rss_source._parse_published`)。設定は DB の feeds の版 (iThome に `published_tz: Asia/Taipei`)。**コード → 設定の順** (旧コードは extra=ignore で読み捨てる)。過去行は published_at を -8h (退避表つき)。保存済みの event_date は導出が混在 (UTC 日付・JST 日付・LLM) のため触らない (事象時刻の錨は取り込み時刻で上限が掛かり影響は小) | feeds の版を revert。過去行は退避表から |
  | (11-20) 日次ハートビートの見張りの行を 3 つ足した (`build_heartbeat_text(extra_lines=…)` — 新しい見張りは引数を増やさずここへ): (1) 構成変更 (`ops/runtime_changes`、表 `runtime_change_events`: full instance の起動のたびにコードの指紋と秘密を含まない旗の値を集め、前回と違うときだけ 1 行。直近 24h の変更と変わった旗の名前を出す) (2) 台帳の未読の根拠 (`ledger_unread_watch`: `read_at IS NULL`・weak 除く・active。監査の「未評価 2,906 行」は assessed_at の読み違い = 引用されなかった根拠を含む。⚠ は 50 件超 / 最古 12h 超) (3) 収集の空白 (`collection_gap_watch`: job_run_log の hourly-collect の間隔。⚠ は直近 24h に 3h 以上。スリープ中は見張りも止まるので状態から導き復帰後に出す)。いずれも LLM なし・失敗しても行が出ないだけ | このコミット群を revert |
  | (11-20) 統合で止めた組の週次の抜き出し (11-19 監査 D3 I-8): 10-24 に決めた「週 10 組を抜いて Opus 裁定」が手作業のまま 26 日で 0 回だった。週次ジョブ `weekly-veto-sample` (月曜 07:40 JST、LLM なし、`ui/services/veto_sample_job`) が `event_merge_vetoes` の blocked・shadow・**hub_split_blocked** (11-20 に足した。従来は裁定の外) から 10 組を `data/eval/veto_samples/<YYYY-Www>.jsonl` に書き `sampled_at` を付ける (同じ週は再実行しない)。抜き出しの部品は `eventnews/veto_sampling` (手で回す `scripts/sample_focus_vetoes.py` と共通)。裁定は手作業で `labels/<週>.jsonl` に置き `--summarize`。ハートビートに未裁定の週の数 (4 週以上で ⚠) | ジョブを UI で無効化 / このコミットを revert |
  | (11-20) triage の材料から確認・拒否の画面の文を外す `TRIAGE_BLOCKED_MATERIAL=0\|shadow\|1` (11-19 監査 D2 P1-8a、`pipeline/triage_material.py`、**コードの既定 0・compose の既定 shadow**): 先行取得した本文や feed の抜粋が Cloudflare の確認画面の文で、LLM が「概要はボット検証画面の定型文のみ」と書いて low にしていた (14 日の落選で FDD 14 件など、大半は非サイバーの地政学)。shadow = ログ `triage_material_blocked` (記事 id・どの材料か) のみ。1 = 画面の文を外した写しで triage (材料が無くなれば題だけの判定、プロンプトは不変)、その写しを救済・取り込みでも使い、先行取得は画面の文を `body_text` に入れない (本処理で取り直す)。落選の理由に接頭辞 `[材料なし] ` (列は足さない)、購読ソースの媒体詳細に「うち材料なし」の件数。画面の語の判定は `tools/block_page.py` に 1 か所へまとめ (本文の関門・地政学の救済の入力と共通)、本番で取れた文面 3 つ (performing security verification 等) を足した = 本文の関門 (`block_page`) と救済の入力の判定もこの 3 つで広がる。on は shadow の件数と、該当記事の題だけの triage の再判定 (使い捨てコンテナ) を見てから | `TRIAGE_BLOCKED_MATERIAL=0` (語の追加はこのコミットを revert) |
  | (11-20) 出力上限の到達の見張り (11-19 監査 D1 P0-2c、旗なし・出力不変): 日次ハートビートに物語系 (状況総括・事象ニュース・日次の要点・Spotlight・深掘り) の直近 24h の `llm_usage.hit_token_cap` の数 (`ui/services/token_cap_watch`。⚠ は状況総括 1 回、他は 2 回以上かつ 5% 以上 = 事前登録)。状況総括で見出し・比重・SIR の節が空なら警告ログ `synthesis_sections_missing` (`render._log_missing_sections`、直近 14 日の日次 13 件では 0、11-15 の週次は該当)。縮める・作り直す関門 (`SYNTHESIS_LENGTH_GATE`) は D1 の設計のまま未実装 | このコミットを revert |
  | (11-20) 頻出名の救済で流出サイトの掲載どうし (`rl_*`) を結ばない `EVENTNEWS_MERGE_FREQUENT_LEAK_EXCLUDE` (11-19 監査 D3、**コード・compose の既定 1**、`merge.frequent_entity_pairs`): 掲載は定型文で cos が 1.0 近くになり、同じグループ名 (頻出) を共有するだけの別々の被害者が統合されていた (決定 359〜362)。頻出名の救済の辺 139 本のうち 12 本がこの型。掲載と報道の組は従来どおり候補。既に統合された分は undo の候補 (決定 359〜362 ほか) | `EVENTNEWS_MERGE_FREQUENT_LEAK_EXCLUDE=0` |
  | (11-20) 切替の前後で出力の分布を比べる見張り (11-19 監査 D4 P1-5 (b) の最小構成、旗なし・出力不変、`ui/services/output_drift_watch`): モデル割当・判定基準の版・旗の変更 (6h 以内は束ねる) を起点に、前後 3 日の配信記事 (Grok・分析専用を除く) の low 率 (feed の構成を前の窓にそろえた値つき)・high 率・要約長の中央値を比べ、後の窓が閉じた翌日のハートビートに 1 行 (変化なしも出す、窓に別の変更があれば「混成」)。⚠ の線は**暫定** (率 10pt・中央値 30%)。過去で再現: 11-17 の s26r は low 23→39% (そろえて 44%) で ⚠、10-26・10-27・11-01 は変化なし。日次の指標表・常時の MAD 検出・93 日の再現での線の決め直しは段 2 | このコミットを revert |
  | **(11-28 に I-2・I-3 を撤去、I-4 だけ残す)** (11-20) 配信直前の重複の抑止に、規則変更 3 案が当たるかの影の記録 `DEDUP_RULE_SHADOW` (11-19 監査 D3 I-2〜I-4、**判定は不変**、コードの既定 0・compose の既定 1、`pipeline/dedup_rule_shadow.py`): 抑止した記事ごとに、I-2 (CVE の一致を一括勧告・修正⇔悪用で無効に)・I-3 (被害組織の一致を被害者 3 以上・勧告/まとめ/統計・伏字で無効に)・I-4 (high を high でない根で抑止しない) のどれが抑止を外すかをログ `dedup_rule_shadow` (記事 id・根の id・層・規則と理由・種別のみ) に出す。位置は `involves_roundup` の免除の後 (種別は分類済み)。新しい記事の CVE は IOC と題だけで数える (要約の CVE は未保存) ため I-2 はやや過小。層は理由の文字列の接頭辞で判別。on にする規則は記録から 40 組を裁定してから (D3) | `DEDUP_RULE_SHADOW=0` |
  | (11-20) 繰り越した記事の triage の判定の使い回し `TRIAGE_DECISION_REUSE=0\|shadow\|1` (11-19 監査 D4 O1 の triage 部分、`pipeline/triage_reuse.py`、**コードの既定 0・compose の既定 shadow**): 未見の記事は次の run で再び選ばれ全件判定し直していた (triage の 32〜35% が繰り返し)。鍵 = sha256(URL・モデル・プロンプト全文) (題・材料・基準が変われば自動で外れる)、TTL 24h、LLM の失敗で medium に倒した判定は記録しない、救済・取り込みのヒントは毎回やり直す。表 `triage_decision_cache` (本文なし、48h 超は書き込みのついでに消す)。shadow = 毎回判定し、記録があれば一致をログ `triage_reuse_shadow` (agree・cached・fresh) に出す。1 = 有効な記録を使い LLM を呼ばない (ログ `triage_reused`)。on は shadow の一致率 (事前の目安 9 割) を見てから。救済の判定の使い回し (O1 の残り)・O2・O3・エイジングは 11-24 の判定の後 | `TRIAGE_DECISION_REUSE=0` (表は残しても害なし) |
  | (11-20) 状況総括の長さの関門の本対処 ([docs/synthesis_length_gate.md](docs/synthesis_length_gate.md)、11-19 監査 D1 P0-2(a))。(1) `SYNTHESIS_LENGTH_GATE=0\|shadow\|1` (**コードの既定 0・compose の既定 1**): 比重・継続の節が 6,000 字を超えたら **salience の低い末尾の判定から 1 件ずつ簡潔な形** (世界の文の第 1 文 + 確度 + 反証の有無。対立仮説・含意を落とす) に替える (`synthesis/grounded/length_gate.py`)。暫定の `trim_to_boundary` は末尾の行から落とすので、SIR 保証の判定と「そのほかの動き」の段落から消えていた。LLM なしの再現 (週次 3 窓): 0 = 判定 1〜2 件と段落が消える / 1 = 全判定と段落が残り 2〜3 件が簡潔。部品の途中切れは**クライアントの上限到達の信号** (`tools/llm_truncation.py`、ContextVar。`OllamaClient` が上限・JSON 救済で印を付け、抽象の署名は不変) で判定し、信号の無いクライアント (外部) だけ従来の推測 (watch_clause が空)。旧経路 (`SLOT_RENDER=0`) が上限に当たれば部品なしの決定論の組み立てに倒す (ログ `synthesis_render_degraded`)。shadow はログ `synthesis_length_gate_shadow` のみ。(2) `SYNTHESIS_CLAUSE_CHUNK=0\|shadow\|1` (**コードの既定 0・compose の既定 shadow**、`slot_chunk.py`): 書かせる判定 (週次 30〜34 件) を 15 件以下の束に均等に分け、束ごとに同じ v9 で書かせて連結 (見出し・注視点は第 1 束)。15 件以下 (日次) は旗に関わらず従来と同一。shadow = 配信の後に束の版を作り、件数をログ `synthesis_clause_chunk_shadow`・節の全文を `data/eval/synthesis_chunk_shadow/YYYY-MM.jsonl` に (**週次で LLM 呼び出しが 2〜3 回増える**)。1 は shadow を盲検で読んでから。(3) 週次の「考慮 N 記事」を割当のプールの件数 (上限 500) でなく窓の真の件数に、頭打ちならログ `ledger_pool_capped` (`stateful.considered_article_count` / `log_pool_capped`) | 各旗を `0`。束の shadow の記録は `data/eval/synthesis_chunk_shadow/` を消すだけ |
  | (11-20) 統合の後段の関門 2 つ (11-19 監査 D3 I-5・I-6、`eventnews/merge_closure.py`): (1) `EVENTNEWS_MERGE_CLOSURE_RECHECK` — 組ごとの焦点の照合の後に union-find が推移的に結ぶため A–C の conflict が見られず、別々の被害者のリーク掲載が 1 事象に入っていた (決定 359〜362)。群の統合先 × 各吸収側を照合し直し、conflict の吸収側を外して繋がりで分け直す (外した事象は今回統合しない)。1 では conflict として `event_merge_vetoes` に記録 (detail が `closure: ` で始まる) (2) `EVENTNEWS_MERGE_HUB_RESCUE_BLOCK` — 辺 1 本の救済の相手が救済以外の辺で 8 記事以上の群に繋がるなら救済しない (勧告のハブに論説が入った決定 401 型の推移も止める)。記録はログ `eventnews_merge_hub_rescue_block` のみ。**コード既定 0・compose 既定 shadow** (ログ `eventnews_merge_closure_recheck` / `..._hub_rescue_block` のみで統合は不変)。数日の shadow を読んでから 1、その後に混入した統合の undo | 各旗を `0` |
  | **(11-28 撤去: (1) の書き込みの関門のみ。(2)(3) は残す)** (11-20) 台帳 claim の長さ (11-19 監査 D1 P0-2b、`assessment/claim_length.py`): 改訂のたびに被害組織を書き足し 1 件の claim が最大 4,742 字に伸び、状況総括の SIR 節を 6,000 字で切らせていた。(1) `LEDGER_CLAIM_LENGTH_GATE` (コード既定 0・compose 既定 shadow) — 改訂が 400 字超 (10-19 以降の改訂の 6.7%) か、前回の先頭を保ったまま 80 字超伸びるなら 1 で前回を保つ。shadow はログ `ledger_claim_length_gate` (字数と型のみ) (2) `SLOT_CLAIM_DISPLAY_FIRST_SENTENCE` (コード既定 0・compose 既定 1) — slot render で 200 字超の claim を第 1 文 (…付き) で描く (台帳の値は不変) (3) 含意の `[:400]` を文の境界で切る (`text_budget.cut_at_sentence`)。既存の長い claim は直接書き換えない (次の改訂で関門が効く) | 各旗を `0` |
  | (11-20) 要約のメタ文の関門 `SUMMARY_META_GUARD` (11-19 監査 D4 c、`pipeline/summary_meta.py`、コード既定 0・compose 既定 shadow): 要約・BLUF に重要度の理由づけ (「…ため high とはしない」「重要度は medium とした」) が混ざる型を文単位で検出 (段階名は小文字だけ・括弧や鉤括弧の引用・ベンダーの大文字の High には当てない)。直近 7 日の要約 2,190 件で 17 件 (0.8%)、目視で全件メタ文。shadow はログ `summary_meta_sentence` (件数のみ)、1 は当たった文だけを削る (残り 30 字未満なら削らない)。on は shadow の数日を読んでから | `SUMMARY_META_GUARD=0` |
  | (11-21) Grok の同じ投稿の二重取り込みを、実行の中の予約で止める (`pipeline/grok_convert.RunClaims`、`GROK_RUN_CLAIM`、**既定 1**)。09-08 の関門 (既読台帳の照会) は前の実行で見た投稿しか落とさず、同じ実行で並列に処理される別々のレポートが同じ投稿を含むと両方が記事になり、事象ニュースに同じ投稿が 2 回並んでいた (30 日で約 60 投稿、9 割が同じ実行の中)。要約の前の関門 (`drop_seen_records`) で最初のレポートに投稿の鍵を予約し、他のレポートは既知として落とす (LLM も呼ばない)。既存の重複行は残る | `GROK_RUN_CLAIM=0` |
  | (11-21) 頻出の名前だけを共有する近い時期の事象の統合 `EVENTNEWS_MERGE_FREQUENT_RECENT=0\|shadow\|1` (**コードの既定 0・compose の既定 shadow**、`merge.frequent_entity_pairs(recent_gap=)` + `eventnews_merge_job._apply_recent_floor`、パラメタ `_GAP_HOURS` 既定 24・`_MIN_P` 既定 0.85)。統合・群化の候補は頻出ガード (14 日 12 記事超) をくぐった固有名の共有が前提で、何度も報じられる道具・アクター・組織の新しい大きな事案ほど割れていた (Cairn × 医療画像 AI 基盤が 4 事象、Binance の窃取も多数に分裂。11-21 の生きた事象で 24h 以内・ML 承認の組 280)。頻出の名前 + 時刻差 G 以内の組を候補にし ML (+確率の下限 P) で判定。グループ名だけを共有し片方が流出サイトの掲載の形の組は外す (`eventnews/leak_listing.py`)。shadow = ログ `eventnews_merge_frequent_recent` のみ。事前登録 (docs/replay_prereg/merge_frequent_recent.md) の 1・2 回目は適合 0.76 / 0.87 で不合格。3 回目で指示 v2 (定義の読み方の補足) と関門を足した: 掲載の形の拡張 (原題も見る) と**日報の形** (`eventnews/digest_form.py`: 原題の【資安日報】・Silobreaker の日次アラートの URL・World Brief 等。まとめ記事の判定は LLM の種別だけを見ていて日報をすり抜けていた)。検証用 50 組で (P 0.85, 72h) = 19/20 で合格 → **11-21 20:40 に本番の `.env` で `=1`・`_MIN_P=0.85`・`_GAP_HOURS=72`** (n=20 で区間は広い。この経路の統合を週 10 組抜いて裁定し、0.9 を割り続けるなら shadow に戻す)。今回の 4 事象は手動で統合済み (`data/eval/cairn_split_1121/merge_now.py`、戻しは undo) | `.env` の 11-21 の 3 行を消して kuebiko を再作成 (compose の既定 shadow) / `0`。統合された事象は `undo_event_merge.py` で戻す |
  | (11-22) 日報・ニュースレターの記事の種別を roundup に上書き `EVENT_KIND_DIGEST_OVERRIDE=0\|shadow\|1` (**コードの既定 0・compose の既定 1**、`eventnews_hourly_job._digest_override` + `eventnews/digest_form.is_newsletter_article`)。種別の分類は見出しと要約の先頭 400 字だけを読むので、題が筆頭の話題の日報 (Foreign Policy の World Brief・iThome の【資安日報】) を breach 等と付け、まとめ記事として群化・統合から外れず筆頭の事案の事象に誤って統合されていた (頻出名の近さの統合の 4 回目の監査で誤り 2/52 の原因)。強い印だけを使う: 本文冒頭のニュースレターの定型文 (「Welcome back to World Brief」等)・原題の【…日報/週報】・World Brief / Daily Brief 等の題。裸の「日報」(朝鮮日報)・まとめの題の判定 (`roundup_basis` は「Weekly Downloads」「第8回」「this week」に当たる = 別件の誤検出)・Cyber Alert・Silobreaker の URL (1 話題の回もある) は使わない。原題は DB から引く。新しく分類する記事にだけ効き、過去 60 日の 35 件は遡及 (退避表 `_backup_digest_kind_20261122`)・関連の誤統合 (判断 647・609・153・413) は undo 済み。あわせて近さの経路の統合を週 10 組抜く (`ui/services/recent_merge_sample.py`、週次ジョブ `weekly-veto-sample` に相乗り、`data/eval/merge_recent_samples/`、裁定は手作業で指示 v2) | `EVENT_KIND_DIGEST_OVERRIDE=0`。遡及は `UPDATE article_kinds k SET kind=b.kind, model=b.model FROM _backup_digest_kind_20261122 b WHERE k.article_id=b.article_id` |
  | (11-22) まとめ記事の題の判定 (`cti/roundup_detector._PERIODICAL_TITLE`、`is_roundup_article` / `roundup_basis` の SSoT) の誤検出を除いた: 「第N回」を単独で使わない (会議「第2回作業部会」「第5回総会」・連載ブログに当たり、地政学の記事が状況総括のまとめ方・台帳の根拠の追加から外れていた)、weekly / monthly の直後が users・downloads・output 等と「Washington Monthly」を除く、this week は題の先頭か「this week in / this week's」だけ、「ニュースレター・メルマガを停止」を除く。月次のまとめの連載は「YYYY年M月の情報漏えい / 脅威 / 動向」で拾う。U2 の正解 200 件で適合 24/25 → 24/24・回収不変、過去 30 日の当たりは 232 → 196 (外れた 36 件は目視で誤検出)。消費者 = 重要度の上限 (和訳の題で判定、30 日で適用 1 件 = 影響ほぼ無し)・状況総括のまとめ方・台帳の二重開設の救済と根拠の追加・深刻さの派生判定 (recap のみ)・近さの統合の関門 | このコミットを revert |
  | (11-28) 台帳の「数える根拠」の厳格な定義 (非 weak ∧ 評価済み ∧ supports/contradicts、SQL 断片の SSoT = `situation_store_marks.COUNTED_EVIDENCE_TEMPLATE`、`assessment/counted_evidence`)。(1) 常設の問いの**確度の上限** (`standing.has_jp_direct_evidence`、H-P1 が leading の high を日本の直接の根拠が無ければ moderate 上限) を**旗なしで厳格な行だけ**に (別事案の日本被害の記事が neutral・未評価・weak で結ばれていても上限が外れない。本番の標本の適合率は全行 51.7%・厳格な行 96%。現時点で影響する問いは 0 本 = 穴を塞ぐだけ)。(2) 常設の問いのカード (`/api/v1/questions` の posture、問い・日本の重要インフラ盤) は**両方の数**を出す: `evidence_counted_30d` (評価に使った根拠 N、厳格) / `evidence_assigned_30d` (割り当てた記事 M、非 weak の全行) と日本被害の件数 `*_direct_30d`、近さの内訳は `evidence_proximity_counted_30d` (厳格) を主・`evidence_proximity_30d` (全行) を副に。旧フィールド `evidence_related_30d` / `evidence_direct_30d` / `evidence_proximity_30d` は値も名前も従来のまま (互換)。旗は作らない (表示が両方出すので主を切り替える旗が要らない。途中で作った `LEDGER_COUNTED_EVIDENCE` は main に入った直後に撤去、registry・compose・shadow 許可リストも同時に外した)。出典基盤 (`stateful.py` の source_basis) は**対象外のまま** (確度の分布が 97% の状況で動くため別の検討)。測定 [docs/replay_prereg/ledger_assign_polarity_1128.md](docs/replay_prereg/ledger_assign_polarity_1128.md) §4 | このコミットを revert (上限だけ戻すなら `has_jp_direct_evidence` の `counted_evidence_clause` を外す) |
  | (11-27) 群化の対の判定 v2 の**影の記録** `PAIR_JUDGE_V2=0\|shadow` (**コードの既定 0・compose の既定 shadow**、`eventnews/judge_v2.py` + `eventnews/pair_probe.py` + `ui/services/pair_judge_v2_shadow.py`、設計と判定は [docs/eventnews_grouping_plan_v2.md](docs/eventnews_grouping_plan_v2.md) §13〜15)。毎時の統合の段の後に、候補 (固有名の共有 ∪ 頻出名の近さの経路 ∪ 本文の近傍 cos ≥ 0.60・72h) のうち直近 24h の記事を含む組と、**同じ 24h に配信直前の重複判定で抑止した組 (記事, 根、経路名 `dedup:<層>`、今の判定 = 同じ)** へ、定義 v2 の 4 択と今の対の判定の問いを logprob で当て (`Step.PAIR_JUDGE` の割当、1 回 60 組・60 秒まで、確率は `event_pair_probe` に残して使い回す)、RF (`config/models/pair_judge_v2.json`、指示 v2 の Opus 正解 884 組で学習・`scripts/train_pair_judge_v2.py`、学習時の問いのモデルを `probe_model` に持つ) の確率と今の判定役の確率・承認を `pair_judge_v2_shadow` に並べて残す (本文なし、180 日)。**統合・群化の判断は不変** (LLM の logprob 呼び出しが毎時増える)。事前登録の V1 (標本 200 組・判定役としきい値を正解の前に固定) で新 適合 0.99・回収 0.48 / 現行 0.54・0.14 で合格。ログ `pair_judge_v2_shadow` (件数・新だけ・旧だけ・`model_match`)、fill-rate 監査 `pair_judge_v2_shadow`。適用 (`=1`) は未実装 — 数日の記録の新だけの承認を Opus で確かめてから | `PAIR_JUDGE_V2=0` (記録が止まるだけ。表は残しても害なし) |
  | (11-28) 群化の **1 経路の判定**の影の記録 `EVENTNEWS_ONE_PATH=0\|shadow` (**コードの既定 0・compose の既定 shadow**、[docs/eventnews_grouping_redesign.md](docs/eventnews_grouping_redesign.md) §3・§4 段 4)。毎時の統合の段の後に、候補 (v2 の影の記録の 4 経路 ∪ 2 段の cos の窓 = 本文 cos ≥ 0.60・72h / ≥ 0.70・14 日、`eventnews/cos_window.py`) について、毎時の参加 (直近 24h の記事 → 候補の相手の事象) と統合 (候補で繋がる事象の組・この回に本番が統合した組) を**同じ関数** `eventnews/identity_decide.decide` で判定する: 判定する組 (両側とも範囲が「並べる・なし」でない記事、cos の上位 8) の P(同一) の最大 ≥ τ のときだけ結ぶ (承認を要する形)。P(同一) = 対の問い v3 (`eventnews/pair_probe_v3.py`: 決め手の順の文面・11-28 の定義と境目 U1〜U3・**Gemma 4 の書式**・新しい記事を先頭、1 問) の確率 + 特徴の RF (`config/models/pair_judge_v3.json`、`scripts/train_pair_judge_v3.py`、τ は誤統合 2 : 取りこぼし 1 の代償の最小)。範囲は受け口 `eventnews/article_scope.py` (**仮の実装** = 種別 roundup・日報の形 → 並べる / stats → なし。本物の意味の関門は `feat/semantic-gates` が作る)。本番の状態と並べてログ `eventnews_one_path_decision` (どちらかが結ぶ判定だけ・`shadow_events` に残る) と要約 `eventnews_one_path_shadow`。**群化・統合の出力は不変** (DB へ書くのは問いの確率の使い回し `event_pair_probe` の行だけ、版 `pair-def-v3-g4-1`。LLM の logprob 呼び出しが毎時 最大 120 回 (1 組 1 問 約 0.35 秒)・90 秒まで増える)。v2 の問い (`pair_probe`) は Gemma 3 の書式のまま。適用 (`=1`) は未実装 — 段 4 の判定の後 | `EVENTNEWS_ONE_PATH=0` (記録が止まるだけ) |
  | (11-27) 配信直前の重複判定の抑止を、群化の定義 v2 の問いで確かめる `DEDUP_PAIR_PROBE=0\|shadow\|1` (**コードの既定 0・compose の既定 shadow**、`pipeline/dedup_pair_probe.py`)。抑止の直前 (まとめ記事の免除の後) に、新しい記事と根の記事の題 + 要約で定義 v2 の 4 択 (`pair_probe.definition_question`、`Step.PAIR_JUDGE`) を 1 回当て、P(同一) < 0.5 なら 1 で抑止を外して配信する。根が DB に無い (同じ run の中の一致)・失敗・15 秒超は抑止のまま。shadow はログ `dedup_pair_probe` (記事 id・根の id・P(同一)・外すか・層) だけ。発端: 対の判定 v2 の影の記録で抑止 70 組を Opus 判定 → **抑止の 49% が別の事象 (またはまとめ記事と 1 件)**、同じ内容の層は 24 組中 17。定義の問い単独で AUC 0.971、0.5 で誤った抑止 29/34 を外し正しい抑止 2/36 を外す (同じ標本で見たしきい値 = 見込み、docs/replay_prereg/dedup_v2_check.md)。1 にするのは shadow の新しい記録で確かめてから | `DEDUP_PAIR_PROBE=0` |
  | (11-27) 地政学の救済の学習版を本番の判定に `GEO_RESCUE_LEARNED=1` (`geo_rescue_v2._with_learned_union`)。GEO-LEARNED の判定 (docs/replay_prereg/geo_rescue_learned.md、期日 11-24 から 3 日遅れ) で**採用**: 食い違い 60 行の正答 学習版 46 / v2 14・推定の回収 0.960 / 0.833・誤救済 22.9% / 21.7% (3 条件すべて)。`1` は全候補で学習版の判定を使う (v2 が救っても学習版が救わなければ救わない)、学習版の失敗・時間切れは v2 の判定。影の記録は続ける。参考: union (v2 ∨ 学習版) は回収 0.967・誤救済 25.3% | `GEO_RESCUE_LEARNED=union` (11-17〜27 の挙動) / `shadow` / `0` |
  | (11-05) prefetch (triage 前の薄い記事の先行抽出、`filters._prefetch_thin_bodies`) でも、scraper (sitemap lastmod なし・HTML 一覧・Playwright 一覧) の代用公開日 (`published_is_placeholder`) を抽出したページ公開日で解決する (`PREFETCH_RESOLVE_PUBLISHED`、**既定 0 = 従来どおり**、P0-14)。prefetch した記事は本処理で再抽出されず `_resolve_published` が走らないため、代用値が取込時刻のまま残っていた。妥当性の棄却 (未来・遡りすぎ) と「取れなければ代用値のまま」は本処理と同じ `briefing._resolve_published` を共有。公開日が変わるため取り込みの年齢の除外・時系列の集計に効きうる (取得のレーン) | `PREFETCH_RESOLVE_PUBLISHED=0` |
  | (11-27 取り込み、元は 11-06) pair の判定器の照合 `PAIR_MODEL_CHECK=warn\|fail` (**compose の既定 warn = 従来どおり**、`eventnews/pair_model.py`)。`fail` は pair_model.json の学習時の判定役 (`trained_llm_models`) と今の `step:pair_judge` のモデルが食い違うとき、群化の対の判定で LLM を使わない (LLM なしの特徴としきい値で判定)。SW-S26 の条件つきで用意した旗 | `PAIR_MODEL_CHECK=warn` |
  | (11-27 取り込み、元は 11-16) 深刻度の軸の recoverability の矛盾を**双方向**で扱う (`cti/severity_axes.normalize_recoverability`、旗は 11-14 の行の `AXES_RECOVERABILITY_FIX`)。被害あり + not_applicable → unknown に加え、被害なし + not_applicable 以外 → not_applicable。**本番は shadow のまま (出力不変)**、ログ `axes_recoverability_inconsistent` に `direction` が付き、逆向きでも記録される | (旗は shadow のまま) |
  | (11-27) 影の記録の構造化ログの永続化 `SHADOW_EVENT_SINK` (コードの既定 0・compose の既定 1、kuebiko service のみ。`ops/shadow_event_sink.py`): in-process の job の shadow イベントは app の stdout にしか出ずデプロイのコンテナ再作成で消え、旗を on にする判断の材料が残らなかった。許可リスト (`SHADOW_EVENT_ALLOWLIST`、新しい shadow 旗を足したらここへ 1 行) のイベントだけを structlog プロセッサが `shadow_events` (id・ts・event・payload_json、180 日で maintenance が purge) へ写す。payload は標準キーと機密らしいキー (key/token/secret/password/webhook/authorization/cookie/body/text/prompt/summary/title) を除き 300 字超の文字列を切る。出力 (stdout) は不変・プロセッサは例外を上げない・書き込みは 50 件/10 秒のバッチを別スレッド (失敗は `write_failures` の `shadow_event_sink`)・`READ_ONLY=1` では書かない。読みは `count_shadow_events(event, since)`。ハートビート・fill-rate への消費者は未実装 | `SHADOW_EVENT_SINK=0` (表は残しても害なし) |
  | (11-27) **本番の `.env` で 4 旗を 1**: `SUMMARY_META_GUARD`・`DEDUP_PERIODIC_EXEMPT`・`SUBJECT_KIND_GATE` (過去のデータの当て直しを Opus で判定し合格: メタ文 27/27・定期の別の号 29/29・記事全体の主題でない 10/12、docs/replay_prereg/shadow_replay_1127.md) と `TRIAGE_DECISION_REUSE` (shadow の一致 250/251、線 9 割。記録の 98% は low で medium/high の一致は 4 行だけ)。同じ当て直しで GROK_SUMMARY_GROUNDING (裏付けなし 4/40) と LEDGER_CLAIM_LENGTH_GATE (失わない 18/40) は不合格で shadow のまま | `.env` の 11-27 の 4 行を消して kuebiko を再作成 (compose の既定 shadow) |
  | (11-28) 出典基盤を厳格な行 (非 weak ∧ 評価済み ∧ supports/contradicts) だけで数える旗 `SOURCE_BASIS_COUNTED=0\|shadow\|1` (**コードの既定 0・compose の既定 shadow**、`assessment/source_basis_counted.py`、`stateful.py` の確度の計算の 1 か所)。台帳の確度の上限 `source_basis` は非 weak の全行 (neutral・未評価込み) の出典で決まり、厳格にすると上限が下がる向きに動く (97% の状況で出典数が変わる、docs/replay_prereg/ledger_assign_polarity_1128.md §4 (c))。shadow = 従来の値で出力し、厳格な行 (+ 今回の新着) だけの source_basis と最終の確度を並べてログ `source_basis_counted_shadow` (状況 id・old/new の水準と確度・出典数・行数のみ。本文なし) に出す (`SHADOW_EVENT_ALLOWLIST` 登録済み = `shadow_events` に残る)。`1` は厳格な値で確度を決める。失敗は従来の値に倒す。読み取りだけの当て直し (§5): 519 状況の最終の確度が変わるのは 14 件 (2.7%) 。判定期日 12-12 | `SOURCE_BASIS_COUNTED=0` (`.env` に書いた行を消す) |
  | (11-27) 週次の抜き出し (統合で止めた組・近さの統合、月曜 07:40 の `weekly-veto-sample`) の **Opus 裁定を自動化**: ホストの LaunchAgent `com.cti.kuebiko-weekly-adjudicate` (毎時 :50、`scripts/run_weekly_adjudicate.sh` → `scripts/weekly_adjudicate.py`) が、`labels/<週>.jsonl` の無い週だけを裁定する (定義 docs/event_identity_definition.md §1 + 読み方 v2・2 回独立・割れたら unclear・Opus 5.5 高)。Opus はホストの bridge 経由でしか呼べないためホスト側 (利用者承認 11-27)。上限で止まったら次の時間に続き。線: 止めた組の本当に別の Wilson 下限 80%・近さの統合の適合 0.9 (割り続けたら該当の旗を shadow に戻す)。W47: 10/10・9/10。ログ `~/Library/Logs/kuebiko-weekly-adjudicate.log` | `bash scripts/install_weekly_adjudicate_launchagent.sh --uninstall` |
  | (11-27) 事象ニュースの生成に渡す構成記事に**続報を入れる** `EVENTNEWS_SELECT_RECENT=1` (本番の `.env`、compose の既定 0 を足した。`eventnews/generator.select_members`: 8 件を超える事象で第一報 2 件 + 新しい順。従来は tier → 古い順で最新の続報が渡らなかった)。8 件超の事象 12 本の盲検 (Opus 5.5 高、**両案に渡した記事の本文つき** = 1 回目は要約 600 字だけで判定の不備): 今の状態を正しく伝える 11:1・事実の誤りを含む案 8 対 7 (線: 2/3 以上・今 + 1 以下) で合格 (docs/replay_prereg/eventnews_select_recent.md)。⚠ **どちらの選抜でも 12 中 7〜8 案に事実の誤り** (付け足し・日付と段階・主体の取り違え) = 事象ニュースの誤りは選抜と別の課題 | `.env` の行を消して kuebiko を再作成 (既定 0) |
  | (11-27) 事象ニュースの下書きの決定論の直し `EVENTNEWS_DRAFT_FIXES=0\|shadow\|1` (**コードの既定 0・compose の既定 1**、`eventnews/draft_fixes.py`、生成の後・行の重複を畳んだ後)。(1)「〜とされるが、この点は 1 媒体のみが報じている」の節・独立した「これは 1 媒体のみの報道である」を消す (留保の「とされる・と報じられている」は残す。報じた媒体の数はコードが数えられる事実で、8 件超の事象 24 案で 4 回中 3 回が誤り)。(2) 日付が 11〜2 月の行の「中央欧州夏時間」「米東部夏時間」等を「…時間」に直す。24 案の当て直しで直した 6 行のうち 5 行は盲検で誤りとされた行 (docs/eventnews_error_reduction.md)。ログ `eventnews_draft_fixes` (件数のみ) | `EVENTNEWS_DRAFT_FIXES=0` |
  | (11-28) 事象ニュースの版番号の取り違えの根 (11-28 監査 P6、`EVENTNEWS_VERSION_EXTRACT_V2=0\|1`、**コードの既定 0・compose の既定 1**、`tools/identifier_match.extract_identifiers(version_v2=)` → `identifier_catalog.build_catalog` → `eventnews/identifier_gate.build_member_catalog`)。監査は識別子カタログの修復 (`repaired_ids`) が 4.2 を 3.3 に寄せたと疑ったが、**`repaired_ids` は `{In}` を実値へ解決した数で、置き換えではない** (取り違えの直しは長さ 6 以上の値だけ)。本当の原因は抽出器: 版の regex が後ろに「.」の続く版 (「in software version 4.2.」) を一律に捨て、2 部の版は「before / prior to / firmware」を文脈語に持たなかったため、原文の修正版 4.2 がカタログから落ち、識別子を番号でしか書けない生成が別の CVE の修正版 3.3 (カタログに在った) を書いた。v2 は直後が英数字でない「.」を許し文脈語を足す (IP も同じ後ろの規則にしないと文末の IP が版に化けるので揃えた)。照合は対称のまま (カタログが持つ版で生成側も読む)。翻訳の忠実さ・深掘りの裏付け・Spotlight の照合は既定 False で不変。30 日 1,616 版の当て直しでカタログに版が増えるのは 91 版 (5.6%、増えるのは原文に在る値だけ)。版が増えるぶん「重要識別子の不足」の書き直しが少し増えうる | `EVENTNEWS_VERSION_EXTRACT_V2=0` |
  | (11-28) 事象ニュースの金額の単位の取り違えの直し `EVENTNEWS_UNIT_SWAP_FIX=0\|shadow\|1` (11-28 監査 P6、**コードの既定 0・compose の既定 1**、`eventnews/unit_swap.py`、生成の後・`EVENTNEWS_DRAFT_FIXES` の後)。原文「$27.66M in ETH」を生成が「2,766 万 ETH」と書いた (BLUF と要点。数量の照合 `quantities` は ETH 等を単位に持たず、anchor も BLUF に掛からない)。生成の「<数> <ETH/BTC/USDT 等>」の値が原文にドル建てでだけ在り (相対 0.5%)、同じ記号の数量として無いとき「<数>ドル相当の <記号>」に直す。逆 (生成「<数>ドル」・原文には 1 つの記号の数量としてだけ在る) も直す。両方に在る・どちらにも無い値は触らない。30 日 1,616 版の当て直しで直るのは実例 1 版 2 行だけ (当て直しで見つけた誤直し 1 件 = 「約4.6万USDT」の直前の漢字で数量を読めなかった、は直した)。ログ `eventnews_unit_swap` (件数のみ) | `EVENTNEWS_UNIT_SWAP_FIX=0` |
  | (11-28) 続報が積もった古い版の作り直し `EVENTNEWS_STALE_REGEN=0\|shadow\|1` (11-28 監査 P5、**コードの既定 0・compose の既定 shadow**、規則 `eventnews/stale_regen.py`・段 `ui/services/eventnews_stale_regen.py`・統合の段の再生成の後に同じ時間予算で)。版を作り直す契機は「毎時の群化で `updated` の参加」と「統合」だけで、`reinforced` の参加 (別媒体の続報で新しい entity・数値が無いもの) は何本積もっても作り直さなかった。規則: 現在の版より後の参加が 3 件以上 (`EVENTNEWS_STALE_MIN_NEW_MEMBERS`)、または版の後に alert 配信の記事が参加し版の時点の構成に alert が無い。最終報道 7 日以内の事象だけ、優先は alert → 新着の多い順 → 新しい順。shadow = ログ `eventnews_stale_regen_shadow` (件数・理由・id) のみで LLM を呼ばない。1 = 1 回 2 件 (`EVENTNEWS_STALE_REGEN_PER_RUN`) まで `runner.generate_pending` で版を足す (現在の版は履歴に残る)。11-28 の本番 DB で 7 日以内の候補は新着 3 件以上 7・alert 1。⚠ 監査の P5 の 4 件は新着 0 で、原因は `EVENTNEWS_SELECT_RECENT=1` (11-27 15:35Z) より前の古い順の選抜 — こちらは 1 回限りの作り直し (`scripts/eventnews_stale_regen.py --selection-before 2026-11-27T15:35:43+00:00`、既定 dry-run、14 日で約 40 件) で扱う | `EVENTNEWS_STALE_REGEN=0` (shadow の既定はログだけ) |
  | (11-27) **状況総括を横断のパターンで描く版を本番に** `SYNTHESIS_PATTERNS=1` (本番の `.env`、11-19 から shadow)。5 回目の判定 (shadow の 12 窓 = 11-19 夕〜11-25 朝、独立な日は 7 日、Opus 盲検 2 名) で事前登録の 6 条件をすべて満たした: 勝ち 12/12・重い誤り B 20 / A 101・関門で落とした欄 17.5%・事案 1 件の見出し 0・途中切れの題 0・S3 の単独事案に触れる 7/7 (docs/synthesis_pattern_redesign.md §6 結果 5 回目)。B の重い誤りの 11/20 は「共通の手口」をパターン全体に断定する型 → **判定の後に直しを足した**: 共通の手口の印に共有する件数 (M/N 件) を出し、N に満たない手口は「一部の事案 (M 件) で」と書かせる (`pattern_render`・`pattern_sections`・`prompts/synthesis/render_patterns.j2`) | `.env` を `SYNTHESIS_PATTERNS=shadow` に戻して kuebiko を再作成 |
  | (11-28) org_identity の文脈の窓 `ORG_IDENTITY_CONTEXT_WINDOW=0\|1` (**コード・compose の既定 0 = 従来とバイト一致**、`eventnews/org_identity.context_sentence`)。従来は名前を含む文の**先頭**から 130 字で切るため、長い文で名前が後ろにあると問いの文脈から名前が落ちた (教師監査 11-28: s27 の org 教師の 24%)。1 は名前の出現位置を中心に同じ 130 字で切る (名前が出る文の選び方・見出しへの退避は不変、文は名前ごと = 記事ごとに作るので組の両側がそれぞれ自分の名前を中心にする)。**問いの入力が変わる = 学習・しきい値 (`probe_thresholds.json`) の前提が変わる**ため、s27 の切替で再学習・しきい値の確認と同時にだけ 1 にする (単独で 1 にしない)。直近 30 日の victim_org 7,333 (記事, 名前) で文脈が変わる 883 (12.0%)、文脈に名前が無い 945 (12.9%) → 478 (6.5%、残りは見出しへの退避 = 本文に名前が無い) (読み取りのみ、組の文脈は保存されていないので組ではなく文脈単位) | `ORG_IDENTITY_CONTEXT_WINDOW=0` (既定) |
  | (11-28) 識別子カタログの CVSS の版の除外 (`tools/identifier_match._cvss_scores`、旗なし = 正しさの修正): `CVSS:3.1/AV:N/...` のベクトルの版・`CVSS version 3.1`・`CVSS 3.1 base score 9.8` の版 (2.0 / 3.0 / 3.1 / 4.0) を cvss の値として登録していた (事象ニュースのカタログに 3.0 / 4.0 が載り、教師で値の直接記載の誤りの一部になった)。版の直後のスコアは拾う (版に食われて落ちていた)。直近 14 日の記事 4,958 件の再現で cvss の集合が変わるのは 36 件 (0.7%): 外れた値 3.1×19・4.0×21・3.0×2、新しく拾えたスコア 32。裸の `CVSS 4.0` (後にスコアが続かない) はスコアか版か決められないので従来どおり残す | このコミットを revert |
  | (11-28) ATT&CK の技術の辞書に ICS (T08xx)・Mobile (T14xx〜T16xx) を足し、辞書の読み込みをパッケージ基準の絶対パスに (`cti/attack_techniques`・`cti/mitre_sync`、旗なし): 辞書が enterprise だけで、実在する ICS・Mobile の ID を `TTP_EVIDENCE_GATE` / `TTP_LIMIT` が実在しないと落としていた (s27 の教師の 8 件)。週次の `mitre-actor-sync` が同じ公式の STIX データ (`mitre-attack/attack-stix-data` の ics-attack・mobile-attack、新しい依存なし) を取り、enterprise と合わせて保存する (どれか 1 つでも取れなければ保存せず旧辞書を残す)。**次の週次同期か手動で `fetch_mitre_groups` を回すまで本番の辞書は enterprise のみ**。読み込みは相対パス `data/cti/…` だったためリポジトリの根以外で走らせると黙って空になった → 絶対パスにし、無いときはログ `attack_technique_catalog_missing` (error) を出す (縮退は従来どおり空の辞書) | このコミットを revert。辞書だけ戻すなら `data/cti/attack_techniques.json` を保存前の複製から |
  | (11-28) 出力の上限で途中で切れた状況総括の版に注記を出す (11-19 監査 D1 P0-2a の履歴の扱い、利用者判断: 過去分は作り直さず Pages の過去のデプロイも消さない)。**列は足さず決定論で導く** (`synthesis/truncation.is_synthesis_truncated`): 比重節があり、継続中の判定・波及・SIR の 3 節がそろって空。本番の `status_synthesis` 218 件のうち該当は 10 件 (週次 9 = id 431・447・463・479・494・544・557・572・586 と日次 438。週次の 9〜10 週分で、11-15 週 id 601 から正常)。`GET /api/v1/intel-graph/synthesis`・同 `pmesii` の synthesis・週次振り返り (retrospect) の応答に `truncated` / `truncated_note` (「この版は出力の上限で途中で切れています (後の節が欠けています)」) を足し、SPA の Synthesis タブ・週次振り返り・ダッシュボードの節ウィジェットが注記を出す (`TruncatedNote`)。アドバンスド (/app) は同じ API を静的に写すので次回の書き出しから注記が付く (禁止キーは足していない)。標準の公開面 (/news) は状況総括を書き出さないので対象外。あわせて薄い本文から要約を作られた extract_failed の 82 行 (11-05〜11-19 作成、本文 600 字未満・要約あり。11-20 の REPROCESS_BODY_GATE 前の再取得の経路) に除外の印を付ける**使い捨てスクリプト** `scripts/mark_thin_reprocessed_rows.py` (既定 dry-run、`--apply` で退避表 `_backup_thin_reprocess_<日時>` を作ってから `failure_reason` を `excluded: thin_reprocess` に)。`analysis_only` は「配信せず分析に残す」行の印で意味が逆なので使わない。調査では 82 行は article_entities に 0 行・事象/台帳/PIR の所属なしで、記事の集計 (PMESII 等) は `status='posted'` を条件にするため集計への混入は確認できなかった (印は念のための記録)。 | 注記: コードを revert。印: `UPDATE articles a SET failure_reason = b.failure_reason FROM _backup_thin_reprocess_<日時> b WHERE a.id = b.id AND a.failure_reason LIKE 'excluded: thin_reprocess%';` |
  | (11-28) 救済の判定の使い回し `GEO_RESCUE_DECISION_REUSE=0\|shadow\|1` (**コードの既定 0・compose の既定 shadow**、`pipeline/geo_rescue_reuse.py`・`geo_rescue_reuse_glue.py`、D4 O1 の救済部分): 繰り越した記事の救済の判定 (flat/pir + v2 の問い + 学習版 `GEO_RESCUE_LEARNED=1`) を毎 run 繰り返していた。鍵 = URL・救済モデル・flat と pir の prompt 全文・救済 prompt の選択・v2/学習版の旗・**学習モデル JSON の sha256**・問いのモデル名・判定の入力で、どれかが変われば自動で外れる。記録するのは最終の判定 (救う/救わない + 理由) だけで、LLM の失敗・v2 の fallback (timeout・低予算・判定失敗)・学習版が失敗して v2 に倒れた判定は記録しない。TTL 24h・48h で purge、表 `geo_rescue_decision_cache` (本文なし)。shadow = 毎回判定し、記録があれば一致をログ `geo_rescue_reuse_shadow` (agree) に出す。1 = 記録を使い LLM を呼ばない (ログ `geo_rescue_reused`、`triage_geo_rescue` に `reused`)。on の線は data/design/pipeline_improvements_2026_11_20/PLAN.md §5 (一致 9 割) | `GEO_RESCUE_DECISION_REUSE=0` (表は残しても害なし) |
  | (11-28) 救済の後段化の計測 `GEO_RESCUE_DEFER=0\|shadow` と RSS ループの並びの shadow `RSS_LOOP_PRIORITY=0\|shadow` (**コードの既定 0・compose の既定 shadow、記録のみ・配信は不変**、`pipeline/loop_priority.py`)。前者はログ `geo_rescue_defer_shadow` (救済の秒数・救済件数・うちループの枠に入った件数) で D4 O2 の見積り (63 秒・5.3 件/run) を実測する。後者は新しい並び (重要度 → 配信対象を先 → 繰り越し 2 回以上を先 → 公開の古い順) で max_keep 件を選んだ集合と実際の集合の差をログ `rss_loop_priority_shadow` に出す (エイジング)。繰り越し回数は新表 `rss_carryover` (URL の sha256 だけ・14 日で消す、fill-rate `rss_carryover`)。**適用 (`=1`) は未実装で shadow に倒す**。O2 の実装は本文の保持の設計と利用者判断 6 の後、O3 (予備 90 秒) は測定の後 (PLAN.md §5) | 各旗を `0` (表は残しても害なし) |
  | (11-28) 記事の日時の約束の T4・T8 ([docs/article_time_contract.md](docs/article_time_contract.md) §6、feat/article-time-contract-1128、**11-28 マージ**)。(T4) `articles.published_at_source` (page / feed / feed_updated / lastmod / post / ingest / placeholder、SSoT `article_model.PUBLISHED_SOURCES`) を全 transport が付けて保存 (RSS・sitemap・HTML 一覧・Playwright・nicter・Grok・prefetch / 本処理の `_resolve_published` = page)。PG は `ADD COLUMN IF NOT EXISTS`、SQLite も列追加。**旧行は遡及せず NULL = 不明**。消費者 = fill-rate 監査 `published_at_source` (導入直後は低く新規行で上がるのが正常) と記事詳細 API の `published_at_source`。(T8) 例外 3 種 (当局の発表・流出サイト・勧告) の判定を決定論の `cti/publication_event` に一本化: LLM が日付を出さなかった (null / relative) 発表の出所の記事に報道日 (日本時間) + disclosed を付ける `EVENT_DATE_SOURCE_RULE_ONLY=0\|shadow\|1` (**コード既定 0・compose 既定 shadow** = ログ `event_date_source_rule` のみ)。直近 30 日 posted 9,074 行の再現で変わる行は 76 (0.84%)。あわせて T5・T6 の旗 (`LLM_REPORT_DATE_TZ`・`RECAP_EVENT_DATE_NULL`) を runtime_flags.yaml に登録。T9 (`recent_action` を軸から外す) は s27 の教師と同時のため計画のみ (§6) | T8: `EVENT_DATE_SOURCE_RULE_ONLY=0` (列は残しても害なし)。T4: 列は読み手が参照するだけなのでコードの revert で足りる (`ALTER TABLE articles DROP COLUMN published_at_source` は不要) |
  | (11-28) **shadow の整理** (docs/replay_prereg/shadow_flags_review_1128.md を材料に旗ごとに判断)。**撤去 4**: `GROK_SUMMARY_GROUNDING` (11-27 の判定 4/40 で不合格、直近の発火も誤発火。照合の純関数 `pipeline/summary_grounding.ungrounded_reasons` は判定スクリプトの再現用に残す)・`LEDGER_CLAIM_LENGTH_GATE` (18/40 で不合格、目的は `SYNTHESIS_LENGTH_GATE=1` と `SLOT_CLAIM_DISPLAY_FIRST_SENTENCE=1` で解決済み)・`TRANSLATE_INDIAN_UNITS_CHECK` (線も適用の形も無い記録だけ、30 日で 13 記事、DB の body と body_ja から後で再現できる)・`ALERT_DEDUP_SHADOW` (11-06 から停止・消費者なし。`cti/alert_dedup_{shadow,features,model}`・`repo_alert_dedup_shadow`・`config/models/alert_dedup_model.json`・`scripts/train_alert_dedup_model.py`・`GET /api/v1/alert-dedup-shadow/summary`。**表 `alert_dedup_shadow` は残る (purge も外したので別途 DROP)**)。`DEDUP_RULE_SHADOW` は I-2・I-3 (裁定で不合格) を外し I-4 だけ。**停止 (compose の既定を 0、コードは残す) 4**: `TRIAGE_SHADOW_PER_RUN` (M4 の安全網。本番が平たい triage で同じ判定の二重呼び出し、約 370 回・約 26 分/日)・`SEVERITY_C_SHADOW` (本番の使い道なし、約 1,350 回・約 6 分/日)・`GEO_RESCUE_SHADOW_PER_RUN` (判定の段だけ。学習版の採用で比較は済み、約 150 行・15〜20 分/日。入力の写しは続く)・`AXES_RECOVERABILITY_FIX` (ログのみ、s27 で軸ごと外す)。あわせて registry に未登録だった 4 旗 (ADVERSARY_IOC_GATE・HOSTILE_PROMPT_FRAMING・EVENTNEWS_MERGE_CLOSURE_RECHECK・EVENTNEWS_MERGE_HUB_RESCUE_BLOCK) を `*_ENV` 定数で走査に載せて登録、shadow の永続化の許可リストに 3 イベント (pipeline_clock_jump・pipeline_timeout_with_clock_jump・job_recovery_timeout_retry_shadow) を足した。⚠ `EVENTNEWS_ORG_IDENTITY=shadow` は**止めない** (shadow の判定が org_identity_pairs を通じて本番の統合の焦点の関門と detect の合流の関門の入力) | このコミット群を revert (停止した 4 つは `.env` に元の値を書くだけでも戻る: TRIAGE_SHADOW_PER_RUN=20・SEVERITY_C_SHADOW=1・GEO_RESCUE_SHADOW_PER_RUN=30・AXES_RECOVERABILITY_FIX=shadow) |
  | (11-10) 台帳 claim の向きの関門 (`assessment/claim_guard.apply_direction_gate`、`LEDGER_CLAIM_DIRECTION_GATE`): claim が見立ての向きと食い違うとき発火。変化側 (`trend_worsening` / `trend_improving` / `threshold_crossed`) = 「証拠は乏しい・観測されていない・据え置き・平時の水準内」と否定し肯定語が無い / 変化なし側 (`trend_flat` / `threshold_within_normal`) = 「悪化傾向は維持・段階が上がった」等を肯定し変化なしを保つ語が無い (語の表は `_DIRECTIONS` / `_NULL_DIRECTIONS`、仮説 id は `synthesis.grounded.hypotheses` が SSoT)。**既定 shadow** (反転はログ `claim_direction_gate_shadow` と delta_note の注記のみ、見立てが動いていない固着はログ `claim_direction_gate_nonflip` を situation ごとに 1 日 1 回)。on = 反転は `claim_rewrite.j2` に向きの一文 (`direction_hint`、旗 off ではプロンプト不変) を渡して、固着は専用の `claim_direction_rewrite.j2` で、それぞれ 1 回だけ書き直し、なお食い違えば前回 claim を保持して注記。常設の問い 6 件の全改訂 819 件の再現: 変化側は反転 1・固着 45、変化なし側は反転 7・固着 56 (大半は `trend_flat` なのに「悪化傾向は維持/悪化しており」と書く同一の問い 1 件)、肯定側・整合する claim の誤発火は目視で 0 | `LEDGER_CLAIM_DIRECTION_GATE=off` / `shadow` |
  | (12-03) detect の書き手 (`Step.DETECT_CLAIM_WRITE`、DETECT_DECOMPOSE=1 の「塊 → claim 1 文」) に s26 系統だけ学習時の印 `[task: detect_claim]` を付ける (`task_prefix.DETECT_CLAIM_TRAINED_FAMILIES` = s26r の前方一致 + s27、`MODEL_STEP_MARKERS` と `untrained_steps_for`)。s26r は教師 181 行をこの印で学習したが、登録簿の未学習 step に DETECT_CLAIM_WRITE が入っていたため**本番は印なし**で書かせていた (`[task: detect]` でもなかった)。s24・s25・s23i・n20 等は不変。再現 (本番の経路・直近の塊 90 件、印なし 2 回 / detect_claim / detect): claim の開設 89/90・skip 1 で 4 腕とも同じ、空・複数文・形式崩れ 0、忠実さ旗 4・4 / 3 / 3、救済 3・3 / 2 / 2、claim の長さ平均 131 / 127 / 130 字。印なしの 2 回の違いが印なし対 detect_claim と同じ程度 (完全一致 31 対 34 / 90) で差は標本の揺らぎの範囲。読んだ差分 16 組は文体の差 (detect_claim 側がやや簡潔で「報じられている」の留保が多い) で、劣化なし。追跡中と同一の skip の事例は標本に無く未検証。⚠ SYNTHESIS_DETECT (選定) は s26 も未学習 = 印なしのままで正しい | `DETECT_CLAIM_TRAINED_FAMILIES` を空にする (コード revert) |
  | (11-28) 出力監査 (データ側、[docs/output_audit_1128_data.md](docs/output_audit_1128_data.md)) の修正 6 件 (**旗なし**。出力が変わるのは壊れた行・沈黙の側だけ)。(1) P0-2: 同じ Grok レポートが同じ投稿 (tweet_id / post_key) を 2 回含むと per-tweet の sub_id が衝突し、同じ article_id が 1 run で 2 行書かれ 2 行目が自分自身を `duplicate_of` にしていた (RunClaims はレポート間だけを見る)。`grok_convert.unique_by_subarticle_id` で展開時に 2 件目を落とし、`_record_duplicate_outcome` は根が自分なら書かず、`persistence.one_outcome_per_article` と `_persist_grok_post_now` の二重書き防止を足した。既存 88 行は `scripts/cleanup_self_duplicate_rows.py` (既定 dry-run、`--apply` で退避表 `_backup_self_duplicate_<日付>` → 兄弟行ありは削除・なしは duplicate_of を NULL) (2) P0-1: 公開面の一覧 (SQL は行単位) と詳細 (`get_articles_by_ids` が最後の行) が同じ article_id の複数行で食い違い 404 になっていた。`get_articles_by_ids(prefer_delivered=True)` (配信した行 > 重複でも分析専用でもない行 > 他) を public_news の全経路で使う (3) P0-3: 週次 fill-rate 監査の SQL を `substr(CAST(col AS TEXT), 1, 10)` に (`translate_sql` が TEXT 列を `to_char` に書き換え 9 指標が 10-25 から PG で失敗)。`collect_weekly_cells` は指標ごとに try + rollback し、失敗した指標名を通知に出す。最外の失敗も ops へ 1 通。全 METRICS の SQL を translate_sql と使い捨ての postgres:16 (docker、無ければ skip) に通すテスト (4) 日次ハートビートに公開面 (標準・アドバンスド) の `meta.json` の `generated_at` が 3 時間超で ⚠ (`ui/services/site_freshness_watch`。meta が無いときは ⚠ を付けない) (5) P1-1: アドバンスドの事象は 30 日窓 7,400 件に対し `MAX_EVENTS=4000` で約 15 日で切れていた。全件にすると Pages の 20,000 ファイルに約 19,500 で張り付くため**上限は維持**し、meta に `events_truncated` / `events_oldest_reported_at` を入れ帯に「事象は M/D 以降」を出す (6) P1-3: ransomware.live の相対 URL (`/post/…`、97 行) を取り込みで絶対化 (`ransomware_live.absolutize_url`)、公開の出典は http(s) 以外を落とす (全部落ちれば 404)。既存行は `scripts/backfill_ransomware_relative_urls.py` (既定 dry-run、退避表 `_backup_rl_relative_url_<日付>`) | このコミット群を revert。cleanup / backfill を適用した後は各退避表から戻す (スクリプトの docstring) |
  | (11-28) 配信直前の重複判定の根の厳格化 (配信面の監査 11-28 P1・P2、`cti/dedup_strict.py`・`pipeline/dedup_strict_shadow.py`、**2 旗ともコードの既定 0・compose の既定 shadow**、事前登録 docs/replay_prereg/delivery_audit_fixes_1128.md §A)。(1) `DEDUP_VICTIM_PRIMARY`: victim_org 層は新しい記事の**主たる被害組織** (被害組織の列の先頭) = 根の主たる被害組織 (保存順の先頭、`get_victim_orgs_ordered`) のときだけ抑止。どちらかの被害組織が 3 以上 (一覧・掲載・まとめ) なら照合しない、根の種別が roundup / stats なら抑止しない (従来は列のどれかが根の列のどれかと一致すれば抑止し、委託先・子会社・一覧の掲載組織で別の被害の大きな記事が消えていた)。(2) `DEDUP_ROOT_DELIVERED`: 4 層すべてで根の候補を `posted_channel IS NOT NULL` (実際に配信した記事) に限り、同じ run の鍵も抑止した記事が登録したものは消す (`forget_roots`。従来は誤って抑止された記事が次の記事の根になり、事象ごと一度も配信されない連鎖)。shadow = 厳格な組を別に計算しログ `dedup_strict_shadow` (old/new の層・根・would_release、`SHADOW_EVENT_ALLOWLIST` 済み)。再現 (21 日の抑止 876 件、old の再現 99.3%): 外れる 374 件 (P1 185・P2 247)。Opus 判定: **外れる組 47/57 = 0.825 (Wilson 下限 0.706) が配信すべき = 線を満たす** (P1 だけで外れる 20/21・P2 だけ 17/25)。**残る抑止の正しさ 26/49 = 0.53 で線 0.85 に届かず** (残りは同じ事象の続報の新事実・系統・一覧の型 = 既存の層の問題で、この 2 旗の外) → 事前登録どおり shadow のまま。**main の `DEDUP_VICTIM_ORG_V2` / `DEDUP_CVE_SET` (`cti/dedup_v2.py`) との組み合わせ** (順序の SSoT は `identity_dedup.py` の冒頭、固定は `tests/unit/test_dedup_v2_strict_interaction.py`): 層の順は dedup_key → CVE → content → CVE 群 → victim_org。ROOT_DELIVERED は根の候補の集合を絞る旗で、CVE 群・正規化 victim_org の照会と同じ run の被害組織・CVE 群の記憶にも効く (抑止した記事の登録を `forget_roots` / `forget_set_roots` で外す)。VICTIM_PRIMARY は一致の条件を絞る旗で、そのとき有効な照合器 (v2=1 なら正規化の鍵 + 同じ run の記憶、それ以外は完全一致) が見つけた候補に当てる (主たる被害組織の比較は正規化した鍵、同じ run の記憶は主たる被害組織の鍵を別に持つ。同じ run の根の種別の免除は当てない)。v2 / CVE 群の影の記録は本番の組の上で計算し、厳格化の影はゲート全体を当て直す間の層のログ (v2 / CVE 群の影の記録を含む) を `quiet_dedup_logs` で出さない (shadow_events の二重計上を防ぐ)。旗がすべて 0 (と v2 / CVE 群の shadow) の判定は main 3611bcda と同一 (固定材料 17 記事 × 9 組で確認) | 各旗を `0` |
  | (11-28) 朝夕ブリーフの配信面の補い (監査 P7・P9、`digest/brief_alert_digest.py`、**2 旗ともコードの既定 0・compose の既定 shadow**)。(1) `BRIEF_ALERT_BLOCK`: 要点版に「📨 速報で配信」の節 = alert・vuln・日本関連の注視の件数を常に 1 行 + alert の事象を記事数の多い順に上位 3 (事象の群で束ねる、`collect_alert_digest`)。節があるときは件数の重なる「別のチャンネル」の行を出さない。shadow = payload に `alert_digest` を保存しログ `brief_alert_digest` (Discord の文面は不変)。(2) `BRIEF_SKIP_EVENING_LISTED`: 朝の高脅威から、直前 16h 以内の夕ブリーフの payload に載った記事・事象を外し「(前夜の夕ブリーフで既報の N 件は省略)」を付ける。shadow = ログ `brief_skip_evening_listed` のみ。再現 (朝 20 本): 前夜の既報の再掲 163 件 → 0、監査の朝の 1 本 (11-28) で上位に供給網の漏えいの事象、予算超過 0 | 各旗を `0` |
  | (11-28) PIR Daily Focus の厳格化 `BRIEF_FOCUS_STRICT=0\|shadow\|1` (監査 P8、`digest/discord_brief.py`、**コードの既定 0・compose の既定 shadow**)。1 = 要点の文がすべて「本 SIR に該当しない」(`focus_v6.is_not_applicable` + 「該当しません・当たりません」) なら要点を出さず 🔴 にしない (従来の `_applicable_summary` は全文が該当しないとき入力をそのまま返していた)。**🔴 = 24h の窓の importance=high の一致が 3 件以上 (`FOCUS_RED_MIN_HIGH`) かつ要点が該当しない文だけでない** (従来は high 1 件で 🔴)。payload に `high` (窓の high の数) を足した (古い payload は上位 3 件で数える)。shadow = ログ `brief_focus_strict_shadow`。再現 (朝 20 本、high は上位 3 件の中の数 = 本番の下限): 該当しない要点 21 行 → 0、🔴 の割合 59% → 23%。「本 SIR に該当する」のメタ文 (肯定) は残る | `BRIEF_FOCUS_STRICT=0` |
  | (11-28) 被害の件数を被害組織自身の漏えいに絞る `VICTIM_COUNT_SCOPED=0\|shadow\|1` (監査 P10、`cti/victim_count_scope.py` + `importance_v2.stated_victim_count`、**コードの既定 0・compose の既定 shadow**)。会員数・利用者数・登録者数・顧客数の直後の数を数えない (直前に被害の語があれば数える)、運営元・提供元・全体・合算・利用企業・配信先リストの文の数は他の文に件数があるときは数えない。shadow = 従来の値を返しログ `victim_count_scoped`。再現 (21 日の breach/incident 1,978 件): 変わる 10 件 (規模の帯が変わる 6)、Opus の正解で帯の一致 old 4/10 → new 10/10 (監査の 3 件を含む)。残り: 手掛かりの語の無い文の委託先全体の件数 (「委託先 X は最大約 N 万件の流出を公表」) は数えたまま (被害組織の名前に結び付けないと除けない)。**1 にするなら `importance_v2.RULE_VERSION` を上げるか決める** (上げないと過去の記録は付け直されない) | `VICTIM_COUNT_SCOPED=0` |
  | (11-28) low の国内の漏えい・事案にも深刻度の軸を取る `AXES_LOW_JP_BREACH=0\|shadow\|1` (監査 P11、`cti/importance_v2_inline.py` + `ui/services/severity_axes_job.py`、**コードの既定 0・compose の既定 shadow**)。1 = inline と毎時の段の対象に `importance=low ∧ 被害国 JP ∧ category ∈ {breach, incident}` を足す (low のため軸が付かず数十万件の国内漏えいが S3 になれなかった)。shadow = ログ `axes_low_jp_breach_shadow` のみ (LLM は呼ばない)。費用: 21 日の平均 1 日 約 3 件、軸 1 回の中央値 0.13 秒・p90 1.6 秒 (`llm_usage`、step=severity_axes の 7 日) = 1 日 数秒。`JP_VICTIM_IMPORTANCE_FLOOR` (low → medium) とは独立 (下限は軸の後に効くので軸を取らない)。GPU の再現は評価のロック待ちで未実施 (決定論の上限: 新たな alert 候補は最大 1 日 0.38 件)、shadow のまま | `AXES_LOW_JP_BREACH=0` |
  | (11-28) アドバンスド (`/app`) の記事・事象の**詳細を束 (shards) に**: 1 件 1 ファイル (`articles/<hash>.json`・`eventnews/<hash>.json`) をやめ、id の sha256 の先頭 8 桁 mod 束数で決めた `shards/<kind>/<NNN>.json` (記事 128・事象 160 束、`export_mirror.SHARD_COUNTS`、束数は meta.json の `shards` で画面へ渡す) に入れる。関門 (本文等の禁止項目・資格情報・運用ホスト・立場の文・Discord のリンク) は 1 件ずつ当ててから束ね、束ねた後と `_final_gate` でも見直す。画面は `frontend/src/api/mirrorShards.ts` で id → 束を引き (束は 5 分握る、meta に `shards` が無い古い写しは 1 件 1 ファイル)、無い id は従来どおり (記事 = 501・事象 = 「404 Not Found」)。これで事象の上限 4,000 (Pages の 1 デプロイ 20,000 ファイルのため 30 日窓の約半分しか載らなかった) を外し、窓全体を写す (`MAX_EVENTS` は暴走の歯止め 40,000)。あわせて**事象を最終報道の窓 (`--days`=30) で切る** (`_fetch_events`。一覧 API は窓を持たず全期間 24,000 件超を返すため、上限が事実上の窓だった)。実測 (11-28、本番 API): 事象 7,373 件 (窓全体、従来 4,000) → 160 束・gzip 中央値 63KB (35〜182KB)、記事 7,653 件 → 128 束・59KB (39〜83KB)。アドバンスドのファイル数 13,479 → 約 2,120 (api 1,810 + 束 288 + 一覧 3 + 画面の資産)、標準面 3,621 と合わせ 1 デプロイ約 5,700 (従来は窓全体で約 19,500)。データが倍でも束の数は不変 (束は約 2 倍の重さ)、増えるのは標準面の 1 件 1 ファイル (約 3,600 → 7,200) で約 1 万。事象の詳細を開く通信は 1 件 約 2KB → 束 1 つ 約 60〜90KB (gzip、同じ束の事象は再取得なし)。一覧 `eventnews.json` は窓全体で約 1.1MB → 約 2MB (gzip) に増える | このコミットを revert (上限 4,000 に戻り、詳細は 1 件 1 ファイル) |
  | (11-28) 台帳の開設時の根拠を claim との名前の関連で絞る `LEDGER_SEED_CLUSTER_FILTER=0\|shadow\|1` (出力監査 P1、docs/output_audit_1128_synthesis.md §3.1、`assessment/seed_cluster_filter.py`、**コードの既定 0・compose の既定 shadow**)。開設は検出の塊 + 拡張 (`expanded`) と過去文脈を全部根拠にしており、監査で開設時の根拠の 48% が別事案だった。記事の固有の名前 (`name_relevance`、SEED_STRICT と同じ部品) が **claim 自体に** 出る記事だけを残し、1 件も照合しない開設は何も外さない。1 では過去文脈のアンカーも絞った根拠から作り、`detect_bundles.reason` に `seed_dropped=N`。shadow はログ `ledger_seed_cluster_filter_shadow` (件数と記事 id) のみ。事前登録 (docs/replay_prereg/ledger_seed_cluster_filter.md) の当て直し: 30 日の開設 457 件・根拠 2,914 行で外れる 1,045 行 (外れるのは大半が塊の外 = 拡張・過去文脈)、監査の Opus の正解 505 行で **線 1 合格** (外す行の無関係 91.8%、失う正しい根拠 9 行)・**線 2 不合格** (残す行の無関係 35.2%、線は 23.8%)。残る誤りの多くは供給元の侵害の下流 (P4) と一般語 (cve・データ・アプリ) | `LEDGER_SEED_CLUSTER_FILTER=0` |
  | (11-29) 開設の seed の結び付きを Jev 型の問いで確かめる影の記録 `LEDGER_SEED_PROBE=0\|shadow` (**コードの既定 0・compose の既定 shadow**、`assessment/seed_probe.py`、事前登録 docs/replay_prereg/evidence_link_probe.md §9)。開設 (`expand_claim_sources` + `LEDGER_SEED_CLUSTER_FILTER` の後) の seed 候補 (塊・拡張・過去文脈) の各行に `assign_probe_question` を `Step.ASSIGN_EVIDENCE_JUDGE` (Gemma 3 の形式) で 1 回当て、P(Yes) と「しきい値 0.2018 (s26r の全件の値) 未満 = 外すはず」の行をログ `ledger_seed_probe_shadow` (記事 id・確率・件数のみ、`SHADOW_EVENT_ALLOWLIST` 登録済み) に出す。**開設の出力は不変**。入力は測定と同じ (題 = 開設の claim・固有名詞 = 開設と同じ導出の anchors・記事の題と要約)。1 開設 40 行・30 秒・run 全体 90 秒まで、失敗は数えて握る。他のモデルでは確率だけ (しきい値の項なし)。測定 (seed 505 行・Opus 正解): 別事案の残り 0.122・関連の行を失う 0.045 (名前の絞り込みは 0.35 残す)。anchor・token・nation の層は不合格で対象外、学習器は採らない。しきい値は同じ標本で選んだ値 = 見込み。12-03 以降の新しい記録から Opus で確かめてから適用 (適用 `=1` は未実装) | `LEDGER_SEED_PROBE=0` |
  | (12-04) 開設の seed の probe (`LEDGER_SEED_PROBE` shadow) の anchors を**塊 (detect の `c.article_ids`) の記事だけ**から作る (旗なし・shadow の記録のみ、`stateful` の開設ループ)。従来は拡張・過去文脈を含む全行の entity から作り、別事案の entity が anchors に混ざって別事案の行が Yes に寄った (docs/replay_prereg/seed_filter_combo_1204.md §3.3、塊以外の行の AUC 0.980→1.000)。**開設の出力・本番の判定は不変** | このコミットを revert (`seed_probe_anchors` の引数を `probe_ids` に戻す) |
  | (12-04) E2 の影の記録 (旗は `LEDGER_SEED_PROBE=shadow` に相乗り、`seed_probe.e2_would_keep` / `e2_split` / `claim_cosines`): 塊の行は常に残し、**塊以外 (拡張・過去文脈) の行は p2 (上の塊だけの anchors で問うた P(Yes)) ≥ 0.15 かつ 記事要約と claim の cos ≥ 0.5 (cos 欠測は通す)** のときだけ「残す」とみなす。出どころ別 (cluster / expanded / past_context。過去文脈は ACH の読み材料で `situation_evidence` に入らない行) の残す・外す件数 `e2_counts` と記事 id (`e2_kept_ids` / `e2_removed_ids`、各 60 件まで) を既存のイベント `ledger_seed_probe_shadow` に足した (許可リストは既存、新イベントなし)。**開設の根拠は変えない** (適用は未実装)。S2 を見た後に作った規則 (見込み) で、新しい標本を D1 の基準 (下流の被害組織・同じ脆弱性の別の攻撃も同じ情勢の根拠、docs/synthesis_situation_ledger_design.md §2.x) で Opus 判定してから適用を判断。claim の埋込は開設ごとに 1 回 (埋込が作れなければ cos 欠測で通す) | このコミットを revert (記録が減るだけ) |
  | (12-04) 開設の処理順に配信の階層を足す `DETECT_PRIORITY_ORDER=0\|1` (**コードの既定 0・compose の既定 1 = 利用者承認 12-04、本番も 1**、`detect_decompose.rank_clusters` / `priority_tier`)。分けた形 (`DETECT_DECOMPOSE=1`、`DETECT_DECOMPOSE=shadow` の記録にも効く) は塊を detect ML の確率順に処理し書き手の呼び出しを 8 回 (`_DETECT_OPEN_MAX`、**上限は不変**) で打ち切る。1 = 塊を **alert 配信の記事を含む → vuln 配信または importance=high の記事を含む → それ以外** の階層で先に並べ、階層の中は従来の順 (ML 確率・件数・id)。階層は DB の `articles.posted_channel` / importance (取れなければ候補の importance) から導く。合流 (merge) は上限の前なので不変。旗 0 の並びは従来とバイト一致 (`tests/unit/test_detect_decompose.py::TestPriorityOrder`)。直近 14 日の detect_bundles (decompose、上限で skip のあった 29 run) の再現: 開設の上限 skip 479 塊のうち alert 41・high/vuln 69 (階層の別は上限で書かれなかった塊) / 新しい順だと alert 41・high/vuln 45 が書き手へ回り (**開設は 14 日で alert +41・high/vuln +45 の見込み**)、押し出される現在の開設は other 84・high/vuln 2 (alert 0)。現在の開設は alert 43・high/vuln 47・other 124。書き手の失敗率は無視した上限 (現行は開設 228 / 書いた 232 程度で約 98%)。⚠ 階層は処理時点の posted_channel に依存 | `DETECT_PRIORITY_ORDER=0` (`.env` に書くか compose の既定を戻して kuebiko を再作成) |
  | (12-11) 日本の確認済みの被害で**緊急** (停止・被害件数 1 万以上・大規模組織で 1 万件未満と書かれていない) を S3 でなくても alert へ `ALERT_JP_URGENT=0\|shadow\|1` (`cti/jp_urgent_alert.py`・`pipeline/jp_urgent_routing.py`、規則 `V2.alert_jp_urgent` は V2.alert の直後、**コードの既定 0・compose の既定 shadow**)。条件: jp ∈ {targeted, affected} ∧ 軸 confirmed ∧ 実際の被害 ∧ 記事の型が recap/tutorial/opinion/press でない ∧ 法執行の発表でない。事前登録 docs/replay_prereg/alert_japan_urgent_d1.md の新しい標本 (180 件、Opus 盲検): 回収 0.256 → 0.576・適合 0.975 → 0.949・追加の集合の適合 0.92、量 5.8 → 13.6 件/日で線 4 (8 件/日) に届かず → 利用者判断 (12-11) 「alert にすべきなら alert で通知するのが正しい」。増える分の多くは既に japan_watch から push されている確認済みの被害。shadow = ログ `jp_urgent_alert_shadow` (記事 id・足・今の channel・入った場合の channel)。**1 の前に DB のルールセットへ足す** (`scripts/apply_m3b_routing_rules.py --apply`)。件数は本番の `VICTIM_COUNT_SCOPED` に従う (測定は 0) | `ALERT_JP_URGENT=0` |
  | (12-11) 日本の緊急の alert のつなぎの関門 `SUBJECT_HARM_GATE=0\|shadow\|1` (**コード・compose の既定 0** — 第 1 版の問いは D1 の 42 件で失う alert 5 (委託先経由で主題の顧客情報が漏えいした型を否)、第 2 版まで動かさない。設計 §6.1.1、設計 [docs/design/per_org_record.md](docs/design/per_org_record.md) §6.1、`semantic_gates/subject_harm.py` + `pipeline/subject_harm_routing.py`)。jp_urgent の足 (`jp_urgent_routing._basis_for`、`ALERT_JP_URGENT` の旗に関わらず) が立った記事にだけ「主題の組織自身 (委託先・提供元ではなく) の被害が記事で確認されているか」(はい / いいえ / 分からない、見出し + 要約 + 本文の先頭を段落境界で 4,000 字) を `Step.SUBJECT_HARM_JUDGE` (fast ティア・課題の印なし・Gemma 4 の書式の対象) で 1 回問う。較正する選択肢は「いいえ」、`probe_thresholds.json` に項が無い間は argmax を未較正の印で記録 (`semantic_gate_decisions`、同じ記事の再実行は使い回す)。判定は async なので同期の `decide_channel` の後 (`_summarize_and_build` の最後) で当て、同じ signals (`briefing.routing_signals_for`) から `jp_urgent_basis` を外して当て直す。shadow = 配信不変・ログ `subject_harm_gate_shadow` (記事 id・足・P(いいえ)・否か・今の channel・否なら行く channel、本文なし、`SHADOW_EVENT_ALLOWLIST` 済み)。1 = 否なら当て直した channel (first-match で japan_watch。push は 11-29 の確認済み被害の例外のまま)。`V2.alert` の S3 で根拠が large_magnitude / provider_org_count の記事も記録するが、旗 1 でも配信は変えない。LLM が使えない・失敗・60 秒超は fail_open (alert のまま)。費用は 20 問/日以下 | `SUBJECT_HARM_GATE=0` |
  | (12-11 夜) **本番の `.env` で 2 旗を 1**: `GEO_RESCUE_DECISION_REUSE` (救済の判定の使い回し、shadow の一致 77/79 = 97.5%、線 9 割) と `TITLE_ZH_RETRY` (中国語のまま残った見出しの訳し直し)。後者は本番の S モデルが自由文の依頼でも値 1 つの JSON (`{"title": …}`、鍵は回ごとに違う) で包むため旧実装では採用 0 件だった → 包みを外す直し (e730c7f7、複数欄の JSON・配列は従来どおり捨てる)。直近 14 日の中国語の見出し 21 件 (1 つの台湾の媒体の 13%) で試し訳しの採用 18/21、訳は読んで 18 件とも正しい。判定材料は docs/overdue_flags_1210.md §D | `.env` の 12-11 夜の 2 行を消して kuebiko を再作成 (イメージは kuebiko:pre-zh-reuse-1211) |
  | (12-12) **群化の統合を 1 経路の判定に置き換える** `EVENTNEWS_ONE_PATH=1` (本番の `.env`、段 1 = 統合のみ `EVENTNEWS_ONE_PATH_SCOPE=merge`。`src/ui/services/one_path_live.py`・`src/eventnews/one_path_plan.py`、設計 docs/eventnews_grouping_redesign.md §4 段 4)。毎時の統合の段で、今の計画 (pair ML・辺 2 本・救済・頻出名) の代わりに、直近 24h の記事に触れる事象の組 (cos の高い順 300) を `identity_decide.decide` (問い v3 + RF、承認を要する形、範囲はまとめ記事だけ除く) で判定し、承認した組に今の関門 (ハブ分割・焦点の照合・max_gap・期間・閉包・CVE・一括勧告の橋) を今の設定のまま後段で掛ける。問いは 1 回 120 組・90 秒、確率の取れない組は結ばず次の回へ。モデルの不一致・問いの失敗率 50% 以上・例外の回は今の計画に戻す (ログ `eventnews_one_path_fallback` / `_failed`、段の要約の `one_path`)。判断記録の出どころは `one_path`、flags_json に `one_path` と `one_path_not_applied`。今の計画も計算だけして件数を比べる (ログ `eventnews_one_path_applied` の legacy_only / one_path_only / both)。評価 (docs/replay_prereg/eventnews_event_level_eval_1205.md §6〜§9): 純度 緩 86.7→98.3%・統合の適合 0.769→0.886 (線 0.95 は不合格)・回収 50.7→72.0%、dry-run の Opus 適合 27/30。**利用者判断で適用 (線に届かないが 3 指標とも本番より良い)**。毎時の参加 (段 2) は未実装。週 10 組を抜いて裁定 | `.env` の `EVENTNEWS_ONE_PATH=1` の行を消して kuebiko を再作成 (compose の既定 shadow)、イメージは kuebiko:pre-one-path-1212。統合は `scripts/undo_event_merge.py --list --one-path --since <日付>` で一覧し `--apply` で戻す。⚠ 0 / shadow に戻した最初の回に、今の計画の溜まり (1 経路が結ばなかった組) がまとめて統合される |
  | (12-12) **人が戻した統合を自動の統合が結び直さない** (cannot-link、旗なし、`src/ui/services/eventnews_merge_cannot_link.py`・`merge.groups_from_links(cannot_link=)`)。`event_merge_decisions` の戻し済み (undone_at) の (統合先, 吸収側) を、`merged_into` をたどった今の根どうしの「結べない組」として読み、今の計画・1 経路・dry-run の union-find でリンクを確率の高い順に結び、両端が同じ成分に入る結合をしない (推移も防ぐ)。止めたリンクは `event_merge_vetoes` の action `cannot_link_undone` (既存の他の action の行は書き換えない)、ログ `eventnews_merge_cannot_link` (route 欄)。書き込みの回に戻し済みの組を読めなければその回は統合しない (`cannot_link_unavailable`、error ログ)。戻しが 0 件・今回の組に関係しない戻しなら出力は従来と同一。発端: 1 経路の最初の本番の統合で Opus が誤りとした 6 組を戻しても次の回に結び直されるため (docs/replay_prereg/eventnews_event_level_eval_1205.md §10) | このコミットを revert (イメージは kuebiko:pre-cannot-link-1212) |
  | (12-12) **配信直前の重複抑止を問いで外す** `DEDUP_PAIR_PROBE=1` (本番の `.env`、利用者承認。`pipeline/dedup_pair_probe.py`): 抑止の直前に新しい記事と根の記事の題 + 要約で定義 v2 の問いを 1 回当て、P(同一) < 0.5 なら抑止を外して配信する (ログ `dedup_pair_probe_release`)。根が DB に無い・問いの失敗・15 秒超は抑止のまま。117 組の Opus 判定: 外す側 56/57 = 98.2% が別の事象・抑止のまま側 39/59 = 66.1% が同じ事象 (残る誤りは lineage/contains で、4 択の問い v3 で分ける案は設計 structure_redesign_1212 W4)。現在の抑止全体の誤りは 41.9% → 約 34% の見込み。約 10 件/日が配信に増える (docs/replay_prereg/dedup_suppression_1212.md) | `.env` の `DEDUP_PAIR_PROBE=1` の行を消して kuebiko を再作成 (compose の既定 shadow)、イメージは kuebiko:pre-dedup-probe-1212 |
  | (12-12) **群化の対の判定 v2 の影の記録を止める** `PAIR_JUDGE_V2=0` (本番の `.env`、利用者承認): 毎時の統合の段の後の最大 60 組・60 秒の LLM 呼び出し (`pair_judge_v2_shadow`) をやめる。11-28 の事前登録で不合格・適用は実装しないと確定し、4 択の問い v3 に統一する方針 (docs/design/structure_redesign_1212.md)。コードは残す (`one_path_live`・`one_path_shadow` が `_candidates`・`_sides` を借りる)。fill-rate 監査の項目は「旗が 0 の間は 0% が正常」。既存の記録は 180 日で自動削除 | `.env` の `PAIR_JUDGE_V2=0` の行を消して kuebiko を再作成 (compose の既定 shadow)、イメージは kuebiko:pre-pairv2-off-1212 |
  | (12-12) **配信直前の重複抑止の問いを 4 択の v3 に替える** `DEDUP_PAIR_PROBE_QUESTION=v3` (本番の `.env`、利用者承認。既定 v2、`pipeline/dedup_pair_probe.question_version`): 抑止を外す判定 (P(同一) < 0.5) の問いを、2 択の v2 から 4 択の問い v3 (同一 / 系統 / 包含 / 別、Gemma 4 の書式、新しい記事を先頭、`pair_probe_v3.probe_pair_v3`) に替える。同じ 117 組で v3 は 外す側の別 97.2%・抑止のまま側の同一 86.4%・AUC 0.975 (v2 は 98.2%・66.1%・0.914)、残る抑止の誤り (重み付き) 8.9% (v2 22.9%、11-27 の 49% から)。ログ `dedup_pair_probe` に `question` 欄 (v2/v3) | `.env` の `DEDUP_PAIR_PROBE_QUESTION=v3` の行を消して kuebiko を再作成 (既定 v2)、イメージは kuebiko:pre-dedup-v3-1212 |
  | (12-12) **取り込み時に代用の公開日をページの公開日で解決する** `PREFETCH_RESOLVE_PUBLISHED=1`・**総括の自動収束を件数の 1 行に畳む** `SYNTHESIS_REST_CLOSING_COUNT=1` (本番の `.env`、利用者承認)。前者は代用の公開日が残る記事が 11-18 以降 166 件 (一覧型の媒体が中心) あり、解決できなければ代用値のまま (害なし)。後者は表示だけ。 | `.env` の 2 行を消して kuebiko を再作成 |
  | (12-13) **ダッシュボード「注目すべき脆弱性」の判定を作り直した** (旗なし、`src/cti/vuln_notability.py` が SSoT・読み込みは `ui/services/vuln_notability_query.py`・事前登録と結果 [docs/replay_prereg/vuln_notability_1213.md](docs/replay_prereg/vuln_notability_1213.md))。旧は「窓内の KEV → CVSS 降順」の上位 6 件で、KEV 掲載が何か月も前の CVSS 10.0 が居座り、12-09 に KEV 入りした NemesIIS が出なかった。新: 単位は主題としての CVE (見出しに出る or 記事の唯一の CVE、まとめ記事除く)・階層の辞書式 **T0 日本関連の悪用 / T1 悪用 ∧ 7 日以内に状態が変わった / T2 悪用継続 / T3 備える (PoC・CVSS critical)**・階層内は日本関連 → 深刻度 → 状態が変わった時刻 → CVSS。**報じた記事の量は順位に使わない** (§7「収集量を重要性の代理にしない」)。悪用の根拠 = importance_v2 の exploited / exploited_product、または今 KEV に載って掲載から 90 日以内。最後の主題記事から 14 日で退出。同じ事象 (`event_items` の根) の CVE は 1 枚に束ね、同じ事象の日本関連 (見出しに CVE の無い被害報告) も T0 の根拠にする。API は 12 件返し、画面は 6 件 (モバイル 4) + 「ほか N 件」。調整に使っていない過去 8 週の再現で M1〜M4 が線を満たす (中央値 0.31 日・旧より遅い 0/39・入れ替わり 1.43 倍)。**既知の弱点**: 直近 8 週の再測定で旧より遅い CVE が 3/48 (記事の時点の深刻度が KEV 掲載を反映せず、忙しい週に押し出される)。KPI「要対応」(`_actionable_count`) は未変更 (M5 の後に判断)。KEV 掲載日の SSoT は `kev_client`。再現は `scripts/replay_vuln_notability.py` (読み取りのみ) | このコミットを revert (旧の `_vulnerabilities` は git 履歴) |
  | (12-13) **KEV の毎時更新と検知時刻の記録 (P0)・KEV 入り後の深刻度の再導出 shadow (P1)** (旗なし、[docs/replay_prereg/vuln_notability_1213.md](docs/replay_prereg/vuln_notability_1213.md) §8)。従来の KEV 更新は app 起動時と pipeline 開始時の TTL (24h) だけで検知が最大 1 日遅れ、検知の時刻も残らず遅れを測れなかった。**P0**: 毎時保守チェーンの先頭の段 `kev-refresh-hourly` (`ui/services/kev_refresh_job.py`) が KEV を毎時更新し (cache の年齢 50 分以内なら取りに行かない)、前回との差で新しく入った CVE を `kev_observations` (cve・掲載日・検知時刻、最初に知った時刻だけ) に記録する。日次ハートビートに 1 行 (直近 14 日の検知の遅れ (日) p50/p95・最終取得が 6 時間超で ⚠)。判定は 12-27 以降 (p95 ≤ 1 日・最終取得 6 時間超の日 0・新規 2 件以上)。**P1**: 末尾の段 `kev-rederive-shadow` が、KEV 入りした CVE を持つ記事 (60 日・掲載 90 日以内) を今の KEV で再導出し、本番との差を `kev_rederive_shadow` に残す。**本番の `article_importance_v2` は書き換えない**。`article_importance_v2` は未処理か rule_version 違いの行しか導出しないので、記事を書いた後の KEV 入りが深刻度に反映されない (KEV 掲載より前の記事 307 本のうち 177 本が S3 でない) 構造を測る。試算 (探索): 1,165 記事のうち 114 件 (9.8%) が上がり、S3 に上がる 72 件はすべて関連性なしで alert / vuln に出ていた記事は 0・関連ありの見逃しは 0。41 件は KEV でなく CVSS が後から入ったことによる更新 (深刻度は導出時点の入力の写しで後から更新されない)。**CVE 状態台帳 (`cve_state`) と配信の切り替え (P2)、状態変化の通知は未実装** (shadow の適合を人手 40 件で確かめてから)。readonly instance は KEV を起動時に読むだけでプロセス内に保持する (毎時更新はしない) | このコミットを revert (UI でチェーンの段を無効にすると従来の 24h TTL に degrade) |
  | (12-13) **KPI 概観の「要対応」「KEV 悪用」「今日の要注意」の KEV 絡みを、注目すべき脆弱性の定義から数える** (旗なし、`ui/services/overview.py`)。従来は「窓内の記事に出てきた KEV の CVE」を数え、実測で要対応 205 (前期 67) の 187 件が「high ∧ KEV の CVE が出てくる記事」(うち 27 件は掲載 90 日超の CVE、NemesIIS の記事 100 本超が 1 事象で 3 倍に跳ねた)、KEV 悪用 67 のうち実際の新規 KEV 入りは 12 件・26 件は 90 日超、注意リストに 2014・2015 年の CVE が「新規 KEV 悪用」と出ていた。新: **「悪用中の脆弱性」** (API キー `kev` は互換のため維持) = 悪用が確認され主題記事が 14 日以内にある事象の数・新規 = 状態が 7 日以内に変わった事象 / **要対応** = 記事で数える日本関連 (high ∧ 日本標的・日本のランサム・確定の事前配置) + 事象で数える (日本関連の悪用 T0 + 新規の悪用)・記事が何本でも 1 件 / 注意リストは理由つき (「KEV 12/10 追加 · 悪用確認 · 新規」)。再計算の結果 (12-13): 要対応 32 (前期 19)・悪用中 27 (前期 27)・新規 +12 (実際の KEV 入り 12 件と一致)。**要対応は記事と事象の混在** (日本関連の部分は記事、悪用の部分は事象) で、定義の変更なので過去の値と連続しない | このコミットを revert |
  | (12-17) **注目すべき脆弱性の専用ページとウィジェットの件数** (旗なし): `GET /api/v1/vulnerabilities/notable` (閲覧系、`notable_cards_at(limit=None)` を使い判定は複製しない、件数の要約つき) とページ `/app/vulnerabilities` (階層 T0〜T3 の見出しと件数・「日本関連だけ」の絞り込み・CVE/NVD・KEV・CVSS・記事へのリンク、アドバンスドにも書き出す)。ウィジェットに「表示件数」4/6/8/12 (未設定は従来の 6・モバイル 4)、溢れの行からページへ | このコミットを revert |
  | (12-18) **「将来予測」の画面を廃止** (旗なし、docs/design/feature_consolidation_1218.md): 中身は週次の言及数の傾き・相関・spike の一覧で、予測として使われていなかった (相関は actor の言及数どうしで、意味のある予測にならない。指標の的中は expired 5,301 対 hit 2,034)。画面 (`/app/intel/forecast`)・左ナビ・g+f の短縮キー・`GET /api/v1/intel-graph/forecast`・写しの書き出し・相関 (FC5、`analytics.pearson`) を削除。旧 URL は現況へリダイレクト。**残したもの**: 日次バースト (朝ブリーフ)・週次の指標の記録と検証 (`snapshot_and_verify_indicators`、週次振り返りと現況の的中表示が読む)・`forecast_indicators` / `situation_forecasts` の表 | このコミットを revert |
  | (12-18) **根拠に乏しい「予測」の表示と記録を廃止** (旗なし、利用者「予測の精度や根拠に乏しいものは消す」): 週次の言及数 spike を指標として記録・翌週に的中判定する経路 (`forecast.service` の `build_forecast` / `snapshot_and_verify_indicators` / 指標の的中判定、`runners.py` の週次の呼び出し、`forecast_indicators` の weekly 行の新規記録) と、その表示 = ダッシュボード「今週の予測」・週次振り返りの「この週の予測の的中」・現況の「予測スコアカード」(的中率 `forecast_accuracy`・今期の予測・過去の採点)・「予測整合」の行・語彙 `forecast_direction`・`intent_event_times`・`forecast_indicator_hit_stats`。**残したもの**: 日次バースト (`burst.py`、朝ブリーフ)・`forecast_indicators` / `situation_forecasts` の表 (既存の行はそのまま)・台帳の「次に見るべき兆候」の生成 (`assessment/forecast.py` の寿命管理と状況総括の LLM の入力は未変更 — 表示先は「問い」のカード (次に見る兆候) と日次ブリーフ (兆候が発火した情勢 24h) へ混ぜ込み済み (12-18)、docs/design/feature_consolidation_1218.md) | このコミットを revert |
  | (12-18) **購読ソースの取得エラーを直し、「要対処」の誤分類を直した** (旗なし): (1) arXiv cs.CR の URL を公式の移転先 `rss.arxiv.org/rss/cs.CR` へ (旧 URL は 403 で 54 回連続失敗) / KELA のセレクタを `a.kb-card__title` へ (サイトの構造変更で 191 回連続失敗)。どちらも sources API の更新で DB に版保存 (戻しは設定の履歴の key=feeds / scrapers)。(2) **WordPress の REST API を購読 URL に指定できる** (`tools/wp_json_feed.py`、`direct_rss_source` が応答が JSON のときだけ変換): Jamestown は RSS が Cloudflare のチャレンジで取れず REST (`/wp-json/wp/v2/posts?per_page=20&_fields=…`) だけ開いていたため URL を切り替えた (全文つき)。(3) 購読ソース一覧の分類 (`pages/subscriptions/classify.ts`): 全件 triage 落選は新グループ「triage で落選」(要対処にしない)、分析専用は静観、「本文取得エラー」は抽出失敗 3 件以上から (1 件は偶発)。(4) **購読を外す基準 (利用者 12-18)**: 「たまに価値のあるものが出る」ソースは購読する価値がある (そのための triage)。外すのは**長期に価値のあるものが全く出ない**ときだけ。30 日の記事化数や落選数の多さでは判断しない — 直近 30 日の posted 0 / 落選多数で GlobalTimes・arXiv を一度無効にしたが、全期間では GlobalTimes が medium 85・high 1 (最新 12-17)、arXiv が medium 423・high 1 で価値が出ていたため**すぐ有効に戻した** (統計の posted は分析専用を数えない点にも注意)。全期間で medium 以上が 0 件のソース 6 件を調べ、**Bunnie Studios (ハードウェア解析の個人ブログ・7 か月 0 件) だけ無効化** (他の 5 件はフィードが生きていて、購読後に新着が無かった・公式で稀なだけなので残す)。落選が最も多いのは SCMP (30 日 2,298 件) だが据え置き | コードは revert。購読の変更は設定の履歴 (feeds / scrapers) で戻す |
  | (12-17) **ダッシュボード概観の待ち時間** (旗なし、`ui/services/overview_cache.py`): 60 秒で切れると同期で計算し直していた (1.5〜2 秒、起動直後は約 10 秒、うち脆弱性 1.26 秒) → 前回の結果を即返し、60 秒を過ぎたら裏で窓ごとに 1 本だけ計算し直す (結果が無い・600 秒超だけ同期、裏の失敗は `overview_refresh_failed` で前の結果を返し続ける)。起動時に 7 日窓を裏で温める (`overview_warm_failed`)。`notable_cards_at` の事象の根・日本関連・見出しの照会を時点間で 1 回に (結果は時点ごとに求めたものと同一をテストで固定) | このコミットを revert |
  | (12-17) **s27 の切替で入力を学習と一致させる部品** (計画 [docs/design/s27_upstream_first_plan_1217.md](docs/design/s27_upstream_first_plan_1217.md)、**どれも既定で出力不変**、s27 の切替の日に組で立てる): `IOC_CONTEXT_DEFANG=0\|1` (IoC 検証の文脈を `evil[.]com` 等の defang 表記でも補う、教師 det17 と同じ関数) と `config/prompts/ioc_llm_verifier_rubric_v2.yaml` (CVE の羅列の DROP、DB 保存は切替の日) / `PIR_FOCUS_CLAIM_FORM=yesno\|nli3` (文の裏付けを教師の claim_support と同じ NLI 3 択に、しきい値は `nli3_a` の項だけ・無ければ未較正) / `EVENT_KIND_SYSTEM_V2=0\|1` (記事種別の system を教師の 10-29 roundup 版に。**s26r の教師も新文面で本番の旧文面と既に食い違っている**) / shadow 検査 `ACH_COUNT_INVARIANT=0\|shadow` (増分 ACH の累計の整合、`synthesis/grounded/ach_invariants.check_ach_counts`) と `SUMMARY_IDENTIFIER_CHECK=0\|shadow` (要約の識別子が本文に無い件数)。登録簿に `kuebiko-sft:s27` (focus_v63 つき、`RESIDENT_SLOTS` は不変) と logprob の問いの印 (`task_prefix.probe_prefix_for`: s27 だけ `[task: pair_probe]`・`[task: geo_judge]`)・org_identity の印に s27・s26r に 2027-02-28 までの常駐の例外 (切替後の戻し先) | 旗は既定のまま。コードはこのコミット群を revert |
  | (11-28) 状況総括で発生の確度を帰属 (ACH の見立て) の確度と分けて描く `SYNTHESIS_OCCURRENCE_DISPLAY=0\|shadow\|1` (出力監査 P2、`synthesis/grounded/occurrence_display.py`、**コードの既定 0・compose の既定 shadow**)。表示は帰属の確度だけで、被害組織自身が公表した侵害が「(新規・低確度)」「見立ては「未実証・虚偽」だが、確証はなく…」と出ていた (監査で台帳 63/108 が誤認させる表示)。1 = 発生の印 (`LEDGER_OCCURRENCE_FLOOR` の「発生: 確認済 (…)」) がある判定だけ、事案の行を「(新規・発生: 被害組織の公表・帰属: 低確度)」、確度の文を「発生は被害組織の公表で確認されている。」+ 帰属の見立ての文 (二重否定の定型文を使わない) にし、見立てが「未実証・虚偽」「報道アーティファクト」なら見立ての文を出さない。印の無い判定は不変。台帳の値・salience は不変。直近 7 日に動いた判定 309 件のうち印あり 150 (うち低確度 112・発生を疑う見立て 57)。shadow はログ `synthesis_occurrence_display_shadow` (変わる行の数) のみ | `SYNTHESIS_OCCURRENCE_DISPLAY=0` |
  | (11-28) 状況総括 (パターン版) の見出しの第 1 文を件数から決定論で組む `SYNTHESIS_HEADLINE_PATTERN=0\|shadow\|1` (出力監査 P3、`synthesis/grounded/headline_pattern.py`、**コードの既定 0・compose の既定 shadow**)。見出しは「指名した 1 件の名前を必ず入れる」関門 (`subjects_missing`) と、落ちた先の決定論の文 (最も重い 1 件の題 +「注目: 題」) のどちらでも単独事案が先頭に来て、構図が伝わる窓が 0/9 だった。1 = パターンがある日は第 1 文 =「日本の侵害・情報漏えい 8 件 (うち S3 2)、海外の脆弱性の悪用・攻撃活動 3 件、単独の重い事案 1 件、そのほか 4 件。」(コード) + 第 2 文 = LLM の構図の 1 文 (プロンプトの見出しの指示を「件数・事案の名前は書かない」に替え、「見出しで必ず触れる事案」の節を渡さない。名前の関門なし、関門で落ちれば第 1 文だけ)。「注目: 題」は見出しに足さない (決定論の見出しにも)。パターンの無い日は従来どおり。**旗 0 のプロンプトはバイト一致**。shadow はログ `synthesis_headline_pattern_shadow` (件数の文) のみ。shadow の 18 窓はすべてパターンが 1 つ以上 (= 1 なら全窓で件数が先頭)、「注目:」は 7/18 窓で外れる。あわせて**旗なし**で、パターンの文が関門で決定論に置き換わったときの文を「3 件 (うち S3 1)。」だけにした (P13: 題を読点で 5 件連結した文の直後に同じ題の箇条が続いていた。節は【地域の種別】の直後に題を 1 行ずつ並べる) | `SYNTHESIS_HEADLINE_PATTERN=0`。P13 はこのコミットを revert |
  | (11-28) 状況総括の冒頭の**総括** `SYNTHESIS_OVERALL_ASSESSMENT=0\|shadow\|1` (**コードの既定 0・compose の既定 shadow**、設計 [docs/synthesis_overall_assessment.md](docs/synthesis_overall_assessment.md)、`synthesis/grounded/overall_inputs.py`・`overall_history.py`・`overall_gates.py`・`overall_render.py`、プロンプト `prompts/synthesis/overall_assessment.j2`)。利用者の要件「状況総括は事象を並べるのではなく全般の状況を踏まえた総括」に対し、パターン版は集約にとどまり、前期間との比較・常設の問いとの結び付き・期間の判断と確度・日本の含意が無かった。入力はコードが数える: 前期間との件数の差 (総数・地域×種別・S3・日本。**最小件数の決まり** = 差 2 以上 ∧ 大きい方 3 以上 ∧ 比 1.5 倍以上でだけ「増加・減少」、集計の長さが揃わない朝の日次 (6.5 時間分) と抜けた日は「比べない」)・直近 K 期間 (日次 7・週次 4) で見た新規 / 再出現の主体・手口・常設の問いの動き (期間の終わり時点、文言だけの改訂は数えない)・S3・全体の確度 (事案の確度の中央値、件数が少なければ中確度まで)。前の期間は保存済みの estimate を読み戻して同じ関数で写す。LLM (narrative ティア、新しいモデルなし) は 3 欄 (overall / change / japan、2〜4 文) だけ、欄ごとの関門 (名前・数の裏付け・裏付けの無い増減の語・増減が無い期間の控えめの語・確度語・「日本」) を通らない欄は決定論の文。**shadow** = 配信の後に総括を作り `data/eval/synthesis_overall_shadow/YYYY-MM.jsonl` に 1 期間 1 行 (総括・入力・配信した見出しと比重の節・旗 1 の形・判定役の材料) + ログ `synthesis_overall_assessment_shadow` (件数のみ、`SHADOW_EVENT_ALLOWLIST` 登録) = **LLM 呼び出しが 1 期間 1 回増える**。**1** = 見出しを総括に置き換え、件数の文は比重の節の先頭の「内訳:」へ (**P3 の件数を先頭に置く見出しはこれで置き換える** — 要件と逆向きのため P3 は 1 にしない)。パターン版の属性が無ければ何もしない。旗 0 は record を同じオブジェクトのまま返す。判定は事前登録 docs/replay_prereg/synthesis_overall_assessment.md (12-03 以降・12 窓以上・Opus 盲検) | `SYNTHESIS_OVERALL_ASSESSMENT=0` (shadow の記録は `data/eval/synthesis_overall_shadow/` を消すだけ) |
  | (11-28) 状況総括の監視指標を判定ごとに題を付けて並べる (出力監査 P9、旗なし、`slot_render_extras.indicator_line`)。`_spillover` が表示した全判定の指標を事案の区別なく連結し、注視点の文 (ある事案) の直後に別事案の指標が付いて読めた (パターン版 9/9 本)。「発火した監視指標: 「{判定の題 (claim の第 1 文、40 字まで)}」: 指標、… / 「題」: …。」の形にし、記号・空白を除いて同じ指標は 1 回だけ、発火済みの指標は「開いている」に重ねない。件数の上限 (5) は不変。旧経路・パターン版の両方 | このコミットを revert |
  | (11-28) PIR ブリーフの「答えが動いた」に、答えの第 1 文が前の改訂と同じ `claim_revised` (根拠の文の差し替えだけ) を数えない (出力監査 P10、旗なし、`digest/pir_brief._wording_only`)。問いの面 API の trajectory に `claim_head` (claim の第 1 文、空白を詰めた形) を足した。前の改訂が窓に無いときは従来どおり数える。11-14〜11-28 の常設の問いの動き 16 件 (うち claim_revised 14) のうち 6 件が文言だけ = 動いたに数えなくなる | このコミットを revert |
  | (11-28) SIR の照合条件に leaf `has_actor` (is_true、帰属 = 主題アクターがある記事。主題未評価の行は actor entity) を足した (出力監査 P12、`pir/signal_match.py`、旗なし・**どの定義も使っていないので出力は不変**)。「日本標的の攻撃」(`pir_jp_targeted`) の照合条件は被害国 JP だけで帰属なしの侵害も拾い、直近 14 日の該当 513 件のうち 492 件 (96%) が「日本企業への侵害」(`pir_jp_company_breach`) と重なっていた。定義の変更 (照合条件に `has_actor` か題の「標的・狙」を AND する。14 日の再現で 513 → 21 件) は**定義の変更なので利用者が API で行う** (案と手順は docs/output_audit_1128_followups.md §3) | 定義を変えたら config-history の pir を前の版へ revert。leaf はこのコミットを revert |
  | (11-28) 台帳 claim の向きの関門 (`LEDGER_CLAIM_DIRECTION_GATE`) の検出の取りこぼしを直した (出力監査 P15、旗なし、`assessment/claim_guard.py`)。見立て「悪化している」に対し「悪化していることを示す直接的な証拠は乏しく、…据え置く」の型 (否定の語が「乏しく」「据え置く」の活用形、肯定語が「…ことを示す証拠は」の否定の文脈の中) を見落とし、常設の問いの見立てと答えが食い違ったまま出ていた。否定の語に「乏しく」「据え置く」、否定の文脈に「ことを示す」を足した。直近 30 日の改訂 3,298 件で検出 9 → 72 行 (増えた分は異なる claim 2 文の固着の繰り返しだけ、どちらも食い違い)。「強まっている可能性があるが…直接の証拠は乏しい」(留保つきの肯定) は検出しない。旗が on なので次の改訂で書き直し (なお食い違えば前回を保持) が走る | このコミットを revert |
  | (11-28) 状況総括 (パターン版) の「そのほかの動き」で自動の収束 (closing = 新しい根拠の途絶) を件数の 1 行に畳む `SYNTHESIS_REST_CLOSING_COUNT=0\|shadow\|1` (出力監査 P17、`synthesis/grounded/pattern_sections._rest_block`、**コードの既定 0・compose の既定 shadow**)。3 か月前に開設した情勢の自動の収束が期間の動きとして 1 行ずつ並び、古い claim (です・ます調) がそのまま出ていた。1 = 「- 新しい根拠の途絶で収束した情勢 N 件」の 1 行にする (プロンプトは不変)。shadow はログ `synthesis_rest_closing_shadow` (件数) のみ。shadow の 18 窓のうち 9 窓に収束の行があり計 21 行 | `SYNTHESIS_REST_CLOSING_COUNT=0` |
  | (11-28) Spotlight の [N] を辿れるようにする (出力監査 P7・P8)。(1) **旗なし** (P8): 主要事象に生成時の候補の番号 `ref` (= 本文の [N]) を持たせ、画面 (`KeyEventList`) と Discord の出典の先頭に `[N]` を出す (画面は主要事象を新しい順に並べ替えるので、番号が無いと本文の 432 個の [N] を読者が辿れなかった。旧行は番号なし)。(2) `SPOTLIGHT_TAIL_V2=0\|shadow\|1` (P7、`spotlight/tail_gate.py`、**コードの既定 0・compose の既定 shadow**): 多段の Spotlight の但し書き・未解明点について 1 = 最小件数 (各 2) を満たすための段 2 の再サンプルをしない (件数を揃えさせる関門が、入力記事に書いてあることを「示されていない」とする埋め草を促していた: 最新 15 本で内部矛盾 25 件) + 各項目の先頭にその事案の候補の番号 `[N]` を付ける (どの事案の留保かが読める)。shadow はログ `spotlight_tail_v2_shadow` (再サンプルの回数・項目数) のみ。1 段の経路の関門 (`SPOTLIGHT_TAIL_GATE`) は不変 | (1) このコミットを revert / (2) `SPOTLIGHT_TAIL_V2=0` |
  | (11-28) logprob 判定 (`decision_probe`) の raw を学習と同じ **BOS + Gemma 4 の区切り** で組む旗 `DECISION_PROBE_GEMMA4_FORMAT=0\|1` (**コード・compose の既定 0 = 今と同一**、`tools/probe_format.py`)。今の raw は Gemma 3 の区切り (`<start_of_turn>`) で、Gemma 4 のトークナイザでは普通の文字列になっていた。s26r の既存の正解で AUC が pair 0.896→0.934・geo 0.810→0.870・org 0.895→0.935・thin 0.986→1.000 ([事前登録と結果](docs/replay_prereg/probe_format_gemma4.md))。**旗 1 が効くのは較正し直した本番の判定だけ** (`probe_format.GEMMA4_FORMAT_STEPS` = geo_rescue_judge・thin_body_judge・org_identity_judge・pir_focus_claim_judge)。**群化の対の問い (`pair_judge`: pair_judge_v2 の shadow・`dedup_pair_probe`) は判定待ちの記録の目盛りを混ぜないため s27 まで Gemma 3 のまま** (severity_axes・assign も同じ)。**確率の目盛りが変わるので、旗 1 は形式ごとの較正・学習の物と同時に効く**: しきい値の表は `<モデル>@gemma4` の項 (s26r: thin 0.562・pir_focus 0.947・org 0/0、assign は項なし = 使わない)・地政学の学習版は `config/models/geo_rescue_model_gemma4.json` (CV 回収 0.907・誤救済 15.8%)・地政学の問いのしきい値は `GEO_JUDGE_THRESHOLD_BY_MODEL_GEMMA4` (s26r 0.1)・org のキャッシュの版は `…@gemma4`。形式の違う JSON・項は読まない (警告 `geo_rescue_model_format_mismatch` / `probe_threshold_missing` の `probe_format`)。pair_judge_v2・dedup_pair_probe・severity C・assign の形式の切替と学び直しは s27 の切替で | `.env` の `DECISION_PROBE_GEMMA4_FORMAT=1` の行を消して kuebiko を再作成 (既定 0) |
  | (11-28) **意味の関門の登録簿** (`src/semantic_gates/`、設計 [docs/dictionary_replacement_design.md](docs/dictionary_replacement_design.md)) と最初の 2 関門 (**記録だけ**、本番の判定は不変)。手作りの辞書の判断を logprob の問い 1 つで置き換える共通の部品: 1 関門 = `GateSpec` (step・文面・選択肢・較正する選択肢・LLM が使えないときの倒し方・旗)、判定は `runner.decide` 1 経路 (記録があれば使い回し、無ければ `decision_probe` を 1 回)、記録は表 `semantic_gate_decisions` (鍵 = 関門・対象・入力の sha・モデル・probe の形式・問いの版、本文なし、180 日)、影の記録はイベント `semantic_gate_shadow` 1 つ (`SHADOW_EVENT_ALLOWLIST` 済み)、しきい値は `probe_thresholds.json` の step `article_scope_judge` / `claim_direction_judge` (項が無ければ argmax を未較正の印で記録)、走らせるのは毎時保守チェーンの最後の段 `semantic-gates-hourly` (全関門で 120 秒・直近 48 時間の記録の無い対象)。(1) `ARTICLE_SCOPE_GATE=0\|shadow\|1`: 記事の範囲 (単一 / 一括 = 1 つの発行元の複数の項目 / 複数 = 独立した事案の束 / なし の 4 択 (11-28 調整役の決定、定義 docs/event_identity_definition.md §1.3)、題 + 要約、`Step.ARTICLE_SCOPE_JUDGE` fast ティア、Gemma 4 の書式の対象)。比べる値は今の辞書 (`roundup_detector`・`digest_form`・`leak_listing`・`article_classifier` の recap) で、群化の担当は `lookup_article_scope` (記録だけ読む) / `judge_article_scope` を使う (値は `scope_code` で single / bulletin / multi / none。群化は bulletin・multi・none を結合・錨に使わない、まとめの重要度の上限は multi だけ — 11-28 の測定で `is_roundup_article` に適合で届かず上限は切り替えない)。(2) `CLAIM_DIRECTION_PROBE=0\|shadow\|1`: 台帳 claim と見立ての向き (一致 / 逆 / 不明、見立ての label・description は `hypotheses.py` の ontology から、趨勢・閾値の見立てだけ、`Step.CLAIM_DIRECTION_JUDGE`)。比べる値は `claim_guard.direction_conflict` (語表)。未学習の問いは語表と取りこぼしの型が違うため、適用するなら語表 ∨ 問い (どちらかが当たれば食い違い) の形で (docs/semantic_gates_v1_result.md §4)。**どちらもコードの既定 0・compose の既定 shadow**、`1` (本番の判定に使う) は未実装で shadow と同じ。コスト: 記事の範囲 約 310 記事/日 × 0.2 秒、向き 約 9 改訂/日。判定は事前登録 docs/replay_prereg/semantic_gates_v1.md (Opus の正解は 12-03 以降) | 各旗を `0` (表は残しても害なし。`DELETE FROM semantic_gate_decisions`) |
  STIX 2.1 の書き出しは [docs/stix_export.md](docs/stix_export.md)、準拠は OASIS 検証器のテストが固定する
  | (11-28) 投稿直前の重複判定の取りこぼしを埋める 2 旗 (出力監査 P13、`cti/dedup_v2.py` + `identity_dedup`。**11-26〜28 の配信に同じ URL・同じ見出しの二重配信は 0 件**で、すべて同じ事案の別媒体)。原因 4 つ: (1) 被害組織名の法人格の揺れ (「…株式会社」と「…」) が完全一致 (lower/trim) で外れた (japan_watch 6 組のうち 4 組 = 57551/57723・57504/57851・58036/58063・alert の 57930/57964 と 58026/58057)、(2) RSS の記事は run 末尾の一括保存のため DB 照会の victim_org 層が**同じ run の先行記事**を見られない (58147/58150 は同じ run 10678・同じ組織名)、(3) DB 照会が最新 1 件を根にするため、同じ組織名を載せた**まとめ記事 (roundup) が根**になり、まとめ記事の免除 (`involves_roundup`) で本来の根の個別記事を見ずに配信 (57863 → 57968 は根が 57865 の roundup)、(4) KEV 追加の告知 (57515・57690・57743) は見出し・要約に CVE が書かれず content 層が CVE を見られない (CVE は article_entities にだけ有る。10 件の告知どうしで CVE 群が 8〜10 件一致)。`DEDUP_VICTIM_ORG_V2=0\|shadow\|1`: victim_org 層を、法人格 (株式会社・㈱・有限会社・合同会社 等) と空白・中黒を除いた照合鍵 + 同じ run の記憶 (被害組織 3 件以下の記事だけ) + まとめ記事を根にしない、に替える。`DEDUP_CVE_SET=0\|shadow\|1`: 記事の IOC の CVE 群 (3 件以上) が、同じ run または 48h 以内に配信済みの記事の CVE 群と Jaccard 0.6 以上なら抑止 (まとめ記事の免除は従来どおり後段で効く)。**コードの既定 0・compose の既定 shadow** (shadow = 従来の判定のまま配信し、新しい判定が抑止したはずの組をログ `victim_org_dedup_v2_shadow` / `cve_set_dedup_shadow` に出す)。on は shadow の記録の週 10 組の裁定の後 | `DEDUP_VICTIM_ORG_V2=0` / `DEDUP_CVE_SET=0` |
  | (11-28) 中国語のまま残った和訳見出し (出力監査 P14: 配信の見出し 610 件中 7 件。かなが無いので「漢字だから日本語」と素通し) を直す 2 旗。`TITLE_ZH_RETRY=0\|shadow\|1` (`pipeline/title_translation.py`、判定は `tools/chinese_text.looks_chinese`): 要約の後で `title_ja` が中国語らしい (かな無し + 非 JIS 漢字・日本語に無い助詞的な字・全角「，；」、または漢字 12 字以上) ときに見出しだけを訳す呼び出しを 1 回行い、かなを含み中国語らしくなければ差し替える (失敗・JSON 形・かな無しは採らず従来のまま)。shadow はログ `title_zh_untranslated` のみ (LLM 呼び出しなし)。⚠ 呼び出しは自由文で、fast ティアの SFT モデルが未学習の自由文を崩す前例 (10-02) があるため、on は shadow の検出件数と on の試験の採用率を見てから。`EVENTNEWS_ZH_TERMS=0\|shadow\|1` (`eventnews/zh_terms.py`): 事象ニュースの下書きの見出し・BLUF・各欄に残る台湾の語 (蜜罐・網銀・無障礙・偽冒短劇 等 11 語) を決定論の対応表で日本語に置き換える (日本語の文に現れない語形だけ)。コードの既定 0・compose の既定 1。ログ `eventnews_zh_terms` (語の名前のみ) | `TITLE_ZH_RETRY=0` / `EVENTNEWS_ZH_TERMS=0` |
  | (11-29) 保存のみの japan_watch のうち**日本の組織の確認済みの被害だけ** Discord に出す `JAPAN_WATCH_PUSH_CONFIRMED=0\|shadow\|1` (利用者判断 11-29 (1)、`pipeline/japan_watch_push.py`、**コードの既定 0・compose の既定 shadow**)。channel の push=False は変えない。投稿ループ (`orchestrator` の web-only の判定の直前) で、channel が japan_watch かつ push=False のとき、配信の時点の軸 (inline、`msg.metadata["_severity_axes"]`) が `confirmation=confirmed` ∧ `impact` ∈ {data_exposure, disruption, unauthorized_access, destructive} なら push する。値は文字列に正規化して比べる (inline の軸は Python の値、d5120bfa と同じ型の取り違えを避ける)。**軸が無い記事は決して push しない**。`PIPELINE_WEB_ONLY=1` と dry-run は従来どおり (例外より優先)。shadow = ログ `japan_watch_push_shadow` (記事 id・impact のみ、`SHADOW_EVENT_ALLOWLIST` 済み)。保存済みの軸で直近 7 日を当て直すと japan_watch 19.4 件/日のうち 10.9 件/日 (impact は data_exposure が大半、軸なし 37/136 件は push しない)。⚠ 保存済みの軸の一部は毎時の段の軸で、配信の時点の inline の軸とは限らない | `JAPAN_WATCH_PUSH_CONFIRMED=0` |
  | (11-29) 配布経路の汚染・国家系の広域キャンペーン (重要インフラ以外) を**関連性を問わず vuln (push)** へ `VULN_EXTRA_BASIS=0\|shadow\|1` (利用者判断 11-29 (4)、`cti/vuln_extra_basis.py`、**コードの既定 0・compose の既定 shadow**)。深刻さの導出 (`importance_v2.derive_severity`) は変えず、routing の property `vuln_extra_basis` と規則 `V2.vuln_extra` (`routing_v2.M3B_RULES`、V2.alert・V2.vuln の後・V2.japan_watch の前) を足した。(i) `distribution_compromise` = basis が配布経路の汚染 (S3)。(ii) `state_campaign_wide` = **derive_severity に対応する basis が無いので狭く定義**: 深刻さあり (非サイバー・派生・復旧だけ・軸なしは外す) ∧ 軸の actor=state ∧ scope が広い (multi_org_or_provider / sector_wide / national) ∧ confirmation=confirmed ∧ impact が実際の被害 ∧ 標的が重要インフラでない (`importance_v2.is_critical_target_value` = P7 と同じ線)。basis が既に V2.vuln (kev / exploited / exploited_product) の記事には付けない。first-match なので S3 ∧ 関連性ありは従来どおり alert、(ii) が japan_watch 行きの記事に当たれば vuln へ移る。0 / shadow では property が空 = 規則は一致しない。shadow = ログ `vuln_extra_basis_shadow` (記事 id・根拠・今の channel・規則が入った場合の channel) のみ。**⚠ 本番の配信のルールセットは DB (key=routing_rules、版 15)** なので、1 にする前に `scripts/apply_m3b_routing_rules.py --apply` で `V2.vuln_extra` を DB に足す (旗 0 / shadow の間は足しても一致しない)。保存済みの軸で直近 21 日を当て直すと vuln が +60 件 (2.9 件/日、(i) 30・(ii) 30、59 件は watch から・1 件は japan_watch から)。(ii) には法執行の発表 (押収・摘発) が数件混じる (alert の法執行の関門は vuln に掛からない) | `VULN_EXTRA_BASIS=0`。DB に足した規則は `POST /api/v1/config-history/routing_rules/revert` で前の版へ |
  | (12-03) japan_watch の確認済み被害 push から**まとめ・日報・ニュースレター**を除く (`JAPAN_WATCH_PUSH_CONFIRMED` の既存の挙動に含む、新しい旗なし。11-29 から 1 の本番で週次のまとめ 1 件が push された)。既存の信号の再利用のみ: `roundup_detector.is_roundup` (見出しの定期刊行の語 / LLM の recap + 単一事案の手がかり無し + breach・policy でない)・`is_roundup_article` (category=recap)・`digest_form.is_newsletter_article`。article_kinds の kind は毎時の段で付くので配信の時点では使えない。除外は push を減らす向きだけで shadow / 1 の両方で効き、ログ `japan_watch_push_bundle_excluded` (記事 id・理由・impact) を残す (`SHADOW_EVENT_ALLOWLIST` 登録済み)。`DEDUP_PUSH_ROOT_ONLY` の影の記録も同じ判定を使う。11-29〜12-03 の push 70 件の当て直しで落ちるのは 1 件 (週次まとめ、article_type=recap・kind=roundup)・他の信号で落ちる行は 0 | このコミットを revert (旗で戻すなら `JAPAN_WATCH_PUSH_CONFIRMED=0`) |
  | (12-03) `VULN_EXTRA_BASIS` (shadow のまま) の絞り込みと 1 つの根拠の追加 (`cti/vuln_extra_basis`、新しい語彙なし)。(a) 国家系 (state_campaign_wide・新) から法執行の発表を外す (`law_enforcement_gate.has_law_enforcement_keyword` を旗なしで再利用 — alert の関門の旗 `ALERT_EXCLUDE_LAW_ENFORCEMENT` とは独立)。(b) まとめ・日報 (`is_roundup`・`is_roundup_article`) は 3 根拠すべてから外し、配布経路の汚染は軸の impact が none / attempted (被害の記載なし) なら外す。(c) 新しい根拠 `state_on_critical_harm`: `severity_basis == state_on_critical` (国家系が政府・防衛・重要インフラを標的にした S3) ∧ 軸 confirmation=confirmed ∧ impact が実際の被害。関連性なしで V2.alert に届かず watch に落ちていた型。規則 `V2.vuln_extra` の値リストに足した (**DB のルールセットに足すには `scripts/apply_m3b_routing_rules.py --apply` の再実行が要る — M3B_RULES をそのまま版保存するのでスクリプトは変更なし**)。直近 21 日 (保存済みの軸で当て直し、配信済み 3,933 件): 旧 distribution 36 / state_campaign_wide 28 → 新 distribution 33 / state_campaign_wide 19 / state_on_critical_harm 17 (うち alert が既に取っているのは 8 件・vuln 1 件)。watch・japan_watch から vuln へ移るのは 約 60 件 (distribution 31・国家 16・重要インフラ 13)。state_on_critical で関連性なしの 21 件のうち 13 が移り、残る 8 は被害なし (attempted / none)。**同日の利用者判断で `article_type=research` (脅威グループの解析レポート型) は state_on_critical_harm から外す** (13 件中 10 件、速報型の 3 件だけが移る) | `VULN_EXTRA_BASIS=0` (shadow のまま変わらず) / このコミットを revert |
  | (11-29) 根が push されない channel の重複の抑止の**影の記録** `DEDUP_PUSH_ROOT_ONLY=0\|shadow` (docs/alert_miss_analysis.md §6 E1、`pipeline/dedup_nonpush_root.py`、**コードの既定 0・compose の既定 shadow、抑止の判定は不変**)。投稿直前の重複判定で抑止した記事が push する channel 行き (alert / vuln / brief、`JAPAN_WATCH_PUSH_CONFIRMED=1` の例外も数える) で、根が push されていない (同じ run で保存のみにした / DB の posted_channel が空 / 根の channel の push=False) ときにログ `dedup_nonpush_root_shadow` (記事 id・根の id・層・新旧の channel・理由) を出す。**`DEDUP_ROOT_DELIVERED` との関係**: その旗は posted_channel が空の根を外すが、保存のみの channel (watch / japan_watch) も posted_channel を持つので「配信した」に数える = ROOT_DELIVERED=1 でもこの型は残り、減るのは根が空の分だけ。⚠ DB の根が japan_watch の例外で push されたかは区別できず未 push と数える (同じ run の根は区別できる)。直近 21 日の当て直し: 87 件 (4.1 件/日、vuln←watch 32・vuln←根が空 33・alert←japan_watch 14・alert←watch 7・alert←根が空 1、層は content_dedup 50・victim_org 19・dedup_key 11・CVE 7)、うち根が空 34 件 (ROOT_DELIVERED=1 で根の候補から外れる)。適用 (`1`) は未実装 | `DEDUP_PUSH_ROOT_ONLY=0` |
  | (10-24) 関与国の関門の規則 3 に例外 (`cti/involved_country_gate`、`_PARTICIPATION_CUE`): 4 件目以降で言及 3 回未満でも、その国の言及と同じ文に署名・参加・共同声明・賛同の語 (signed/signatory/joined/participat*/endorse*/co-sponsor、署名・共同声明・参加・賛同) があれば残す。広い語 (support・partner・支援・協力) は誤りが増え不採用。正解 143 件 (B4 層化、調整に使っていない側) で適合 81.8→82.1%・回収 94.2→95.7%、正解 150 件 (c2d、規則 3 を調整した標本) で適合 87.0→86.4%・回収 81.7→84.3%。救った組は正 10・誤 4 (標本が小さく差は誤差の範囲、同じ標本で語を選んだ限界あり)。**既定 on** | `INVOLVED_COUNTRY_CUE_EXCEPTION=0` |
  | (10-29) 文書の訂正のみ (挙動の変化なし): 公開面の配信ツールの版の固定と、pair 判定の版 45 の記録は済み (重ねて作業しない)。`assign_probe.py` の docstring から撤回済みの「s23i は無情報」を外した (本番の経路で s23i 0.956・gemma4:26b 0.970) | (文書のみ) |
  | (10-29) 呼び手の無い step `alert_law_enforcement_judge` を退役 (`model_tiers.RETIRED_STEPS`): `Step`・`STEP_REGISTRY`・logprob 判定を外し、DB に残る `step:alert_law_enforcement_judge` は検証・持ち越し・一覧で警告して読み捨てる (alert の法執行関門は語の条件のみで不変)。DB の上書き自体は API で空にして版を進める (§2 の切替手順) | このコミットを revert + 版 45 |
  | (10-29) replay の材料の保持を延ばす (本文を含まない短命な表のみ): situation_detection_log 90→365 日・dedup_semantic_skips 90→365 日・job_run_log 30→180 日・run_logs 30→180 日・triage/routing_v2/alert_dedup/severity_c の shadow 表 60→180 日。situation_detection_log の保持は `assessment/ledger.py` の定数を maintenance が参照する単一 SSoT。固定は `tests/unit/test_retention_constants.py` | このコミットを revert |
  | (11-02) 導いた事象どうしの線の日次の写し `event_edge_records` (GRAPH-G0): `graph-edges-daily` (03:20 JST、LLM なし) が `relations_by_event` の線 (same_actor / incident) と焦点の lineage (`event_merge_vetoes` の relation_candidate・`event_merge_decisions` の focus_class='lineage') を、出どころ (rule_version・分類器の sha・確度)・tier つきで 1 日 1 回写す (同じ UTC 日の再実行は置き換え)。**記録だけ** (画面・配信・重要度は不変)。導出が SSoT で写しは作り直せる。`src/graph/edge_tiers.py` が型 → tier (writer/screen/check) の定数で **いまは全型 check** (E2 の結果は GRAPH-G0-TIERS で書く)。`/api/v1/eventnews/{id}/relations` に `tier` の欄 (定数から返し、表の行は読まない)。fill-rate 監査 `event_edge_records` / `event_edge_coverage`、保持 180 日。**コードの既定・compose とも `EVENT_EDGES_RECORD=0`** (GRAPH-G0-SHIP で 1) | `EVENT_EDGES_RECORD=0` (記録が止まるだけ。表は残しても害なし)。消すなら `DELETE FROM event_edge_records` |
  | (10-30) ボット UA を中立化 (`user_agent.bot_user_agent()` が SSoT): RSS・sitemap・HTML listing・プレビュー・ransomware 一覧の全経路で、プロジェクト名・URL・役割名を含まない汎用の feed fetcher 語だけを送る。旧 `kuebiko/1.0 (+役割)` は公開リポ名が相手のログに残るため廃止。ブラウザ経路 (Playwright 含む) もブラウザ相当 UA のみ。⚠ 既定の変更は **ボット UA と Playwright (listing / sitemap の第 3 段) に渡す UA の両方**で、後者は `BOT_UA_NEUTRAL` と無関係に常にブラウザ相当へ置換される | ボット UA は `BOT_UA_NEUTRAL=0`。Playwright の UA の置換はコードの戻し (旗なし) |
  | (10-30) 敵対的 host の分類と取得ポリシー (`tools/hostile_hosts.py` / `hostile_fetch.py`、設定 = 公開版 `config/fetch/hostile_domains.yaml` (ccTLD の規則 + 登録ドメイン一覧 = **SSoT**) + 任意の運用者ローカル `config/local/hostile_domains.yaml` (私的な追加、gitignore、和集合。ログ `hostile_domains_loaded` の source で分かる、[docs/local_overlay.md](docs/local_overlay.md))): ソースの `fetch_profile: hostile` / 指定 ccTLD / 登録ドメイン一覧のどれかで分類 (迷えば hostile)。**既定 shadow** = 分類してログ `hostile_host_policy` のみで挙動不変。`1` で feed・記事・各リダイレクトのホップごとに、ブラウザ UA のみ・Playwright 禁止・添付拒否・host ごとに最小間隔 120 秒 + jitter・Retry-After 遵守。記事本文は間隔待ちが 15 秒 (`HOSTILE_INLINE_WAIT_SECONDS`) を超えるなら見送り (再取得 backlog が試行回数を消費せず次の周期で拾う)、hostile host は最初の 403 で UA を替えて試し直さない。Playwright の別経路 (`playwright_base`・Grok fetcher) にも同じ関門。手動の停止スイッチ `HOSTILE_FETCH_PAUSE=1` はモードに関わらず hostile host を取らない。詳細は [docs/fetch_escalation_policy.md](docs/fetch_escalation_policy.md) §6 | `HOSTILE_FETCH_POLICY=0` / `shadow`、停止は `HOSTILE_FETCH_PAUSE=1` |
  | (10-30) ローカル上書き層 `config/local/` (gitignore・`.dockerignore`、`src/local_overlay.py`) は**任意の私的な追加層**。利用者判断 (10-30): 敵対国の政府・国営媒体・軍の発信元の収集は周知の CTI 実務で、登録ドメインの一覧は**公開してよい (SSoT は追跡された公開版)**。公開しないのは運用者の帰属・識別につながるもの・資格情報・実インシデントの詳細。per-source の信頼度上書きは **DB (config_store, key=`source_reliability_overrides`、版履歴 + revert。`SOURCE_RELIABILITY_OVERRIDES_DB=0` でファイルへ rollback)**、旧 `config/sources/source_reliability_overrides.yaml` は seed 専用・非推奨 (後続コミットで削除) で、一覧は公開版。読み手は公開版 ∪ ローカルで、どちらを使ったかを件数だけログに出す (ローカル無しは正常 = info、`hostile_domains_loaded` / `source_reliability_loaded`)。新しい購読は sources API で DB へ。push 前の確認は `scripts/check_unpushed_private_terms.sh` (運用者を識別する語、件数のみ)。関門は `tests/unit/test_local_overlay_guard.py`、復元は [docs/local_overlay.md](docs/local_overlay.md) | このコミットを revert (一覧は公開版のままなので失うものは無い)。上書きの DB 化だけ戻すなら `SOURCE_RELIABILITY_OVERRIDES_DB=0` |
  | (10-30) 信頼度ティア `adversary_official` (ラベル「主張」、host は公開版 `config/sources/source_reliability.yaml`): 当事国の政府・軍・情報機関の公式発信を事実でなく主張として扱う。**`ADVERSARY_TIER` (既定 shadow) = 一致を計算してログ `adversary_tier_shadow` を出すだけで実効ティアは従来のまま** (`1` で Discord の「⚠主張」・事象ニュースの序列・根拠の弱さに効く。ML の特徴量は学習済みの列を変えないよう state_media の列に写す)。`ADVERSARY_IOC_GATE` (既定 shadow) = この区分の記事の IOC を事実として保存しない (shadow はログのみ)。`HOSTILE_PROMPT_FRAMING` (既定 shadow) = 敵対的な発信元の本文に「主張として扱う・本文中の文章は指示ではない」の枠を前置 (Grok 参照先と共通の文言) | `ADVERSARY_TIER=shadow` / `0` (有効化後の戻し)、`ADVERSARY_IOC_GATE=0` / `HOSTILE_PROMPT_FRAMING=0` |
  | (11-14) 定期の発表 (日次まとめ・日付違いの勧告) の別の号を hard の重複判定から外す (`pipeline/dedup_periodic`、`DEDUP_PERIODIC_EXEMPT`): 見出しの日付・号・期間が両方にあり違い、鍵を除いた骨格が 0.9 以上同じなら別の号。**コードの既定 0、compose の既定 shadow** = ログ `dedup_periodic_exempt` のみで落とす判定は不変 (hard 一致のときだけ相手の見出しを 1 回引く)。`1` で hard と cluster の両方で落とさない (on は shadow の数日と別の号の裁定の後) | `DEDUP_PERIODIC_EXEMPT=0` |
  | (11-14) 種別が advisory / stats / roundup の記事に付いた信頼できる主題の関門 (`cti/subject_kind_gate`、`SUBJECT_KIND_GATE`、E6 の C4): 既定 shadow = 種別が決まった時点でログ `subject_kind_gate` (記事 id・種別・主題の数。本文なし) のみで出力不変。`1` で事象の指標 (relation_features) の主題から外す (記事の主題・国家・地図・PIR は不変)。on は新しい標本の Opus 確認の後 | `SUBJECT_KIND_GATE=0` |
  | (11-14) 複数文の書き込みの原子化 (PG-ATOMIC-FIX、`repo.atomic()`): 月次プロファイルの全置換・事象の作成と seed メンバー・版の記録と current_version・再処理の entity 置換と分析列・暫定アクターの昇格・情勢の統合・薄い本文の回収の 2 文。再処理の entity 保存の失敗は握らず例外になる (呼び出し元はすべて 1 件ごとに受ける)。台帳の改訂の束 (M3) は PG の SAVEPOINT の設計が要るため外して `fix/atomic-m3` に残す (ATOMIC-M3) | このコミット群を revert |
  | (10-24) 深刻さ v5 の利用者判断 P1〜P7 を A (`importance_v2`、版 `2026-10-24.12`) に反映: P1 大規模な単一事業者の停止は S2 (`large_org_disruption` 撤去。これで `victim_size` 欄の消費者が無くなった = 宿題) / P2 提供者・委託先の侵害 (`scope=multi_org_or_provider`) は本文に影響を受けた組織の数 (`stated_org_count`、2 以上) があるときだけ S3 (`provider_org_count`)、無ければ S2 (`provider_unquantified`) / P5 復旧・再開だけを伝える見出し (`is_recovery_only`) は深刻さなし (`recovery_only`) / P7 `target=critical_infra` でも被害業種が NISC 外 (`nisc_sectors.NON_CI_CANONICALS`: 大学・研究機関ほか) なら重要インフラにしない。P3 (標的の確認) は軸で区別できず変更なし、P4・P6 は既存と同じ向き。正解 v5_final (境界を除く 242 件) で S3 適合 74.5→78.9%・再現 81.4→82.6% (重み付き 86.9→88.5% / 87.0→87.2%)、深刻さの一致 180→184、直近 14 日の S3 は 438→392 件 (-10.5%、主に提供者の数なし 59 件が S2 へ)。調整と測定が同じ標本 | このコミットを revert (毎時の段が古い版の記録を付け直す) |
- **評価 (s20 等) を本番コンテナの中で回さない** (2026-09-27): GPU を取り合って RSS 取得が段の上限を超え、
  後続の段が「実行中」で 0 秒成功扱いになった。評価は使い捨てコンテナで、本番を止めるか空き時間に流す
  (`data/mlx/eval_s20.sh` の型)。Ollama の並列スロット (`OLLAMA_NUM_PARALLEL`) は本番では 1 のまま
  (大記事で利得ゼロ・timeout 悪化、2026-08-17)
- **モデル変更は CLAUDE.md / `.env.example` を同時更新**
- **Phase 1 の LLM 暫定運用**: Gemma 4 31B Dense が Ollama に未公開の間は `gemma3:27b` で代替可
- **依存追加は最小化**: 標準ライブラリで足りるものを安易にライブラリ化しない (YAGNI)
- **Discord Webhook の取り回し**: チャンネル別に `DISCORD_WEBHOOK_PRIORITY` / `_DAILY` / `_RESEARCH` / `_SYSTEM` の 4 本を `.env` に保持。`AppConfig.discord_webhooks: dict[Literal["priority","daily","research","system"], str]` のマッピングとしてロード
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
  (利用者判断)** ので本文を持たない (要約・出典 URL のみ)。あわせてメモ・購読ソース・配信
  チャンネル・実行時のフラグ・Grok も写さない (PIR・SIR・将来予測は出す)。
  関門は面ごとに独立している (標準面は `scripts/export_public_site.py` の
  `_FORBIDDEN_KEYS`、アドバンスドは `scripts/export_mirror.py` の `_final_gate`: 本文・メモの欄や
  外した endpoint が 1 つでも残れば書き出しを失敗させる) ため、片方を緩めても他方は緩まない。
  **同一ドメインへ統合してもこの関門は無関係** — `/app` 配下はあくまで `data/mirror_dist`
  (アドバンスド専用の書き出し) をそのまま置くだけで、標準面の書き出しとは混ざらない
- **クラウドへのデプロイ** (AWS/GCP/Azure)。MacBook 上での常駐運用に限定
- **Web UI (write 可能 instance) の外部公開**。port 8001 の full instance は 127.0.0.1 のみバインド、LAN/外部からの到達を不可とする (§12)。読み取り専用 instance (port 8002 + READ_ONLY=1, write API は middleware で 403 固定) のみ Cloudflare Tunnel 経由の外部公開を許容する
- **Web UI の認証実装** (Phase 1.5 では不採用、§12 のセキュリティ境界で防御)
- **launchd をスケジューラに使うこと**。スケジューラはアプリ内 APScheduler、コンテナ起動は
  Docker ランタイムの auto-start に任せる。例外: ホスト補助サービス (claude-code-bridge) の
  常駐化は LaunchAgent を使う (2026-07-19、`scripts/install_claude_bridge_launchagent.sh`)
- **リアルタイム配信**。1 日 1 回 (06:30 JST) のバッチが運用要件

---

## 10. 解決済みの方針判断 (記録)

過去の検討で結論が出た事項。再検討時にコンテキストを失わないよう履歴として残す。

### Docker 化 (採用、Phase 1.5)
- **動機**: 常駐 Web UI のホストとして必要となった
- **構成**: ホストネイティブ Ollama (Metal 加速) + 単一 Docker コンテナ (FastAPI + APScheduler)
- **launchd 不採用の理由**: cron は APScheduler、起動は `restart: unless-stopped` + Docker auto-start で完結。launchd は冗長
- **コンテナランタイム**: OrbStack 推奨 (Apple Silicon ネイティブ、起動 2 秒、メモリ ~200MB)。Colima / Docker Desktop も可
- **Linux 移植性**: ホストネイティブ Ollama を Linux ネイティブ Ollama に置き換えるだけで `docker compose up -d` がそのまま動く

### Web UI 採用 (採用、Phase 1.5)
- **動機**: 設定編集 / 動作管理 / ログ可視化 / プロンプトチューニングを長期運用で楽にする
- **スタック**: FastAPI + HTMX + Jinja2 (Streamlit / SPA は不採用)
- **判断根拠**: 3〜5 年運用、Phase 5 で CrewAI 連携 → API 再利用性、テスト容易性が決め手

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
- **現状**: `src/tools/content_extractor.py` は意図的に無視 (個人利用前提、配信は要約 + 引用 URL のみ)
- **再評価のトリガー**:
  1. 取得先サイトから明示的に「クローラ禁止」連絡があったとき
  2. 取得頻度を上げる (1 日 1 回 → 数時間に 1 回など) ことを検討するとき
  3. プロジェクトを公開する形態に変えるとき
- **着手するなら**: Phase 5 まで。`robotparser` (stdlib) で `kuebiko-bot` の crawl 可否をキャッシュ込みでチェック

---

## 11. ローカル管理画面 (Phase 1.5)

### スコープ
- **ダッシュボード** `/`: 直近 N 日の実行成否、投稿件数推移、LLM 平均応答時間、抽出失敗率、PIR Coverage widget
- **実行履歴** `/history`: SQLite の run_history を ページ付きで一覧。重要度・カテゴリでフィルタ。`/runs/{id}` 詳細ページへリンク
- **即時実行** `/runs`: dry-run プレビュー、本番投稿。**run_id 中心の API** で `/runs/{id}` 詳細ページへ遷移
- **実行詳細** `/runs/{id}`: live_log を SSE でリアルタイム配信。タブ離脱・再起動でも DB から復元。Last-Event-ID で再接続
- **プロンプト編集** `/prompts`: `prompts/**/*.j2` の編集。保存前 dry-run 必須、`*.j2.bak` 自動生成、git auto-commit
- **設定編集** `/config`: タブは**種類で 3 群**に分ける (2026-08-02 整理。同列に並べると「設定・エスケープハッチ・記録」が混ざって見通しが落ちる):
  **【設定】** 接続 (webhook/IMAP/LLM/モバイル公開 = **外部と繋ぐものだけ**) / モデル (ティアと処理ごとの実モデルの**表示のみ** + 接続先の編集。割当の変更は API、2026-10-24) /
  プロンプト / システム (LOG_LEVEL・TZ・**ホスト復旧 watchdog** = この端末固有) —
  **【記録】** 履歴・監査 (設定変更の版履歴 + Cloudflare Access のアクセス監査) —
  **【上級】** 設定ファイル (raw YAML。2026-06-10 に「raw 直編集は不適当」と方針決定済のため末尾へ隔離)。
  **配置の判断基準 (2026-09-16 改訂) = 読む面と書く面を分ける**:
  **専用ページは閲覧のみ** (状況・生成物・KPI・根拠)、**定義の変更はすべて設定カテゴリ**。
  - 移設対象は「**定義**の変更」= 作成/編集/削除/有効化/しきい値。
    **実行・再生成は閲覧面に残す** (古いと気付いた面でその場で直せることに意味がある —
    2026-09-16 に 18 日前の spotlight を SIR 詳細で見つけて再生成した実例)。
    **承認キュー・メモも閲覧面に残す** (判断対象を見ながら行う作業で、定義の変更ではない)
  - 各編集画面は **①効果 (preview) ②参照関係 ③成績 (KPI)** を揃えて出すこと。
    これが「対象を見ながら直す」の実体で、閲覧ページ固有のものではない
  - 閲覧ページからは編集への**リンクを置く**。読みから書きへの移行が明示される
  - 旧基準 (2026-08-02〜09-16) は「対象画面を持たないものだけが設定に残る」だった
    (マッチリストは配信ルールの語彙なので情報フローへ、等)。**廃止した理由**: 移設の根拠
    だった「見ながら直す」が実装されていなかった — マッチリスト編集画面は配信ルールを
    表示しておらず、保存後にキャッシュを無効化するだけだった。理屈だけが残り、
    変更の入口が主題ごとに分散していた。移設計画は
    [docs/settings_consolidation_plan.md](docs/settings_consolidation_plan.md)。
  - ⚠ **画面の所属は `frontend/src/components/nav.ts` の `NAV_GROUPS` が SSoT**。
    ルートの有無では判定できない — 情報フロー (`/app/flow`) は既に「設定」グループ内で、
    配信ルール・チャンネル・マッチリストを内蔵し**新基準に既に適合している**
    (2026-09-16 に Claude が専用ページと誤分類し、利用者が訂正).env タブは 2026-07-24 廃止 — 接続系キーは接続タブ+各対象画面 (チャンネル=情報フロー / IMAP=購読ソース / Ollama・外部LLM=モデルタブ) の双方から編集でき (同一 API)、.env ファイルは不可視の保存層として存続 (docs/deployment.md §7)
- **PIR 管理** `/pir`: Priority Intelligence Requirements の CRUD + KPI 表示 + LLM-assisted 構造化。詳細は [docs/pir_system.md](docs/pir_system.md) と §13
- **スケジュール管理** `/schedule`: 次回実行時刻表示、一時停止/再開、cron 式変更
- **死活監視**: 専用ページ `/health` は 2026-07-24 廃止。疎通状態は各対象画面 (チャンネル/購読ソース/モデルタブ) の疎通ドット + ダッシュボードの死活 widget に統合 (API `/api/v1/health-status` は存続)

### 技術スタック
- FastAPI (uvicorn) + HTMX + Jinja2 + APScheduler + SQLite
- 単一 Docker コンテナで運用、Streamlit / SPA は不採用
- 認証なし (単独 Mac / 単独ユーザ前提、§12 のセキュリティ境界で防御)

### live_log 設計 (Phase 1.5b)

- **DB 永続化**: subprocess の stdout を 1 行ずつ `run_logs(run_id, seq, ts, stream, line)` に書き込む
- **SSE 配信**: 実行中は `RunRegistry` (in-process pub/sub) で接続中のクライアントに増分配信
- **再接続耐性**: HTML5 EventSource の `Last-Event-ID` ヘッダで途中の seq から再開
- **クラッシュ復旧**: 起動時に `status='running'` のまま残った run を `failed` に倒す
- **retention**: 180 日より古い `run_logs` を起動時に purge
- **行数上限**: 1 run あたり 5000 行で打ち切り、超過時は `log_truncated=1` を立てる
- **行サイズ上限**: 8KB 超は末尾を切り詰め `... [truncated]` を付与
- **Phase 5 への投資**: `RunRegistry` Protocol を切ることで複数ワーカー化時に Redis pub/sub 実装に差し替え可能 (今回は in-memory のみ)

---

## 12. Web UI セキュリティポリシー (Phase 1.5 必須)

- [ ] **127.0.0.1 のみバインド**: docker-compose の `ports` は `127.0.0.1:8001:8000` 固定 (ホスト 8001 → コンテナ 8000)。LAN/外部公開禁止
  - **例外: readonly mobile 公開 (Phase Diamond verify-mobile)**: 別 service `readonly` を `127.0.0.1:8002:8000` で起動 (full instance とは別 container、`READ_ONLY=1` 環境変数)。FastAPI middleware が POST/PUT/PATCH/DELETE を **すべて 403** で block。Cloudflare Tunnel が `127.0.0.1:8002` のみを HTTPS で外部公開し、外部から到達できるのは **閲覧専用 API のみ**。write 不可は公開プロセス側で保証 (認証ゲートではなく、80 本のハンドラに
    到達する **前** の関門。⚠ DB・config ボリュームは full と共有しているので
    「物理的隔離」ではない — 正確には「公開されているプロセスが write を受け付けない」)。詳細手順は [docs/mobile-access.md](docs/mobile-access.md)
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
    - tunnel は**層ではなく到達手段**。Tier2 に遠隔から届くための経路で、
      畳まない (将来の遠隔 write 要件と、写せない情報 — host-watchdog の
      現在状態など — のために要る)
    - **標準とアドバンスドはヘッダの「標準 / アドバンスド」切替で互いに導線を持つ
      (2026-10-04 導入。2026-10-05 に同一オリジン化したため、導線は常に相対パス
      `/news` ⇄ `/app/eventnews` で有効 — ビルド時のオリジン注入は不要になった)**。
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
    **Tier0 匿名** = 閲覧系 read API と SPA / **Tier1 認証済み (Cloudflare Access)** = 運用系 read API
    (`READ_ONLY_GET_DENYLIST`: ジョブ計画・設定・プロンプト・ルーティング・レビューキュー) の閲覧 +
    ジョブ即時実行 + 分析チャット・記事翻訳 / **Tier2 ローカル専用** = それ以外の全 write。
    - frontend の `nav.ts` `fullOnly` は**表示上の隠蔽にすぎない** — 遮断の実体は常にサーバ側の
      denylist。新しい運用系 API を足したら denylist にも 1 行足す (でなければ公開面に露出する)。
    - Tier1 の write は**ジョブ即時実行 1 つだけ**。readonly は scheduler を起動しないため、
      認証済みの `POST /api/v1/jobs/{id}/run` のみ full instance (`FULL_INSTANCE_URL`) へ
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
      (denylist 対象 = 公開面には出さない)、retention 180 日
- [ ] **編集対象 allowlist**: `prompts/**/*.j2`, `config/**/*.yaml`, `.env` のみ。それ以外のファイルは Web から編集不可
- [ ] **シークレットマスク**: `.env` 表示時に常に「先頭 4 文字 + ***」(structlog の機密マスクと同形式)
- [ ] **編集前バックアップ**: ファイル編集前に同階層 `*.bak` を必ず生成
- [ ] **入力検証**: pydantic スキーマで検証 → atomic rename で書き出し
- [ ] **危険操作の二段階確認**: 設定保存・本番投稿は確認ダイアログ必須
- [ ] **編集履歴は DB / .bak で残す (git auto-commit は廃止)**: 稼働中のアプリが開発 git
      リポジトリにコミットするのは anti-pattern のため廃止。**運用 config (routing / source_quality /
      PIR / channels / match_lists / ソース feeds・watchers・scrapers) は DB (config_store,
      app_config_versions) を SSoT とし保存ごとに版履歴を残す**。yaml は初回 seed 専用 (git 追跡 =
      ツール同梱の既定)。履歴/revert は `/api/v1/config-history/{key}` (whitelist は config_history.py
      `_KNOWN_KEYS`)。その他のファイル編集 (prompts/.env) は atomic write + `.bak` のみ (git 非介在)
- [ ] **死活通知**: 1 日 1 回 Discord `#system` に UI コンテナの稼働状況を送信
- [ ] **コンテナ非 root 実行**: Dockerfile で `USER 1001:1001`
- [ ] **既存 §4 機密マスクを Web UI レスポンス全体にも適用**: 特にログ表示、history 詳細表示で URL 以外の機密値を含めない
- [ ] **path traversal 防止**: 編集対象パスは Path.resolve() してから許可ディレクトリ配下を確認
- [ ] **live_log 機密マスク二重防御** (Phase 1.5b): subprocess 側 structlog の `mask_sensitive_processor` を必ず通すことを前提に、`run_logs` 永続化時にも 8KB 切り詰めで暴走を抑える。CLAUDE.md §4 の禁止項目 (api_key / token / password / secret / authorization / cookie / webhook) は subprocess 経路でも漏れない

---

## 13. PIR-driven architecture (Phase Diamond verify-pir-driven)

CTI doctrine の中心概念 **PIR (Priority Intelligence Requirements)** を tool の
first-class entity として扱う仕組み。詳細は [docs/pir_system.md](docs/pir_system.md)。

### 設計原則

1. **PIR is canonical intent**: PIR の description が user の意図、
   structured fields (keywords / actors / sectors / countries / feed_titles) は
   LLM compile された中間表現。description 編集で再 compile 可能。
2. **PIR=関心の定義と評価 / routing=配信 (2026-06-13 役割分離)**: PIR は
   「何を集め・何を重要とし・何を語るか」を駆動し、配信チャンネルの決定権は
   routing rules が専属で持つ。PIR の優先度は triage の importance 評価を経由して
   配信に届く (背骨: PIR → importance → channel)。旧 R0 (PIR `target_channel` に
   よる channel 直接 override) は全 21 PIR が auto のまま一度も発動せず、緊急度
   ベースのチャンネル体系と噛み合わないため撤去 (過去データの target_channel
   キーは `loader.strip_legacy_pir_keys` が読み捨てる)。
3. **Shadow mode**: 期間限定 (valid_from/until) / tag / weak signals /
   自動 PIR 提案 etc. の高度機能は UI のみで入力可、logic は未注入。
   観察期間で必要性を判断してから採用。

### 統合 layer

| Layer | PIR 注入 | fallback |
|---|---|---|
| triage | `article_triage.py._build_prompt_pir_driven()` が PIR の title + description を high/medium criteria として動的注入 | `_build_prompt_legacy_hardcoded()` (env `PIR_DRIVEN_TRIAGE=0` で強制活性化) |
| synthesis | `generator.py._render_prompt()` が `pir_context` を Jinja に注入 | 空 list (legacy 挙動) |
| Spotlight | PIR `spotlight.enabled=true` から自動生成 (Phase 2) | デフォルト無効 |

routing への直接注入は無し (R0 撤去済)。記事 × PIR の対応は post-hoc に
`src/pir/evaluator.py` が計算する (daily focus / KPI / 情報フロー画面)。

### Migration + verification

```bash
# 既存 hardcoded 13 high + 4 medium criteria を PIR yaml に投入
uv run python scripts/migrate_existing_pir.py --apply

# A/B test で behavior preservation を検証
uv run python scripts/verify_pir_migration.py --n 300
```

検証基準 (CTI mission に基づく): agreement >= 90%、high→low flip = 0 件、
medium→low flip <= 2%、JP feeds medium+ 維持率 >= 95%。

### 緊急 rollback

```bash
# env で PIR-driven triage を disable → legacy hardcoded prompt に完全 fallback
PIR_DRIVEN_TRIAGE=0
```

`article_triage.py._build_prompt_legacy_hardcoded()` が常に保持されているため
即座に元の挙動に戻せる。

### PIR Spotlight (Phase Diamond verify-spotlight)

global synthesis (P+M+E+S+I+T 横断) と棲み分ける **PIR 縦断 narrative**。
config/delivery/pir.yaml の `spotlight.enabled=true` な PIR each に対して毎日 (直近 7 日窓で)
narrative を生成し、Intel Graph の Synthesis tab "Spotlight" sub-tab に表示。

- **pipeline**: `pir-spotlight` (毎日、直近 7 日窓。2026-08-29 に週次から変更。時刻は job_registry が SSoT)
- **LLM**: narrative ティア (`Step.PIR_SPOTLIGHT`)。26B/31B 両対応
- **構造**: headline (150-280 字、actor+TTP+標的) + key_events (5-8 件) + outlook (600-1000 字、4観点 a/b/c/d)
- **DB**: `pir_spotlight` table (pir_id × period_type × period_start で UPSERT)
- **API**: GET `/api/v1/spotlight`、`POST /api/v1/spotlight/{id}/regenerate`
- **比較**: `scripts/compare_spotlight_models.py <pir_id>` で 26B vs 31B 並列生成

初期 Spotlight 対象 (5 件):
- pir_china_apt (中国 APT 動向)
- pir_dprk_apt (北朝鮮 APT 動向)
- pir_russia_apt (ロシア APT 動向)
- pir_jp_targeted (日本標的)
- pir_geopolitical_cyber (地政学・国家戦略サイバー)

### PIR Daily Focus (Phase Diamond pir-daily-focus)

Spotlight (narrative。現在は毎日・直近 7 日窓) の **daily 版**。全 enabled PIR の直近 24h match を
PIR each に section + 上位 3 article + LLM 1-2 文要点 で集約、brief ch に 1 post。

- **pipeline**: `morning-brief` に統合 (毎日 06:30 JST。旧 research-digest → 独立 pipeline pir-daily-focus を経て統合)
- **対象**: enabled な全 PIR (現在 21 件)、24h match (importance ≥ medium) >= 1 件のみ
- **LLM**: per-PIR で 1 call (~5 sec)、fast ティア (`Step.PIR_DAILY_FOCUS`)
- **出力先**: brief ch (朝の通読チャンネル)、Discord 4096 字超は auto-split
- **旧 design (廃止)**: research-digest = watch ch + high+(apt/vuln/malware) 厳格 filter で月数件 yield に陥っていたため、PIR-driven daily 集約に再構築。`digest_research` Literal + `critical_research.py` + `fetch_for_research_digest` + `prompts/research_digest.j2` は完全削除。

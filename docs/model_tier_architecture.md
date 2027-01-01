# モデル能力ティア アーキテクチャ (model tier)

作成: 2026-07-08 / 対象: `src/tools/model_tiers.py` を中心とした LLM モデル設定の本質再設計

## 1. 本質 (これが要点)

**ツールが「step → 能力ティア」を決め (code 所有)、ユーザは「ティア → 実モデル」を決める (config)。**

旧設計は逆に近く、コードが step ごとに生スロット (`ollama_main_model` / `ollama_synthesis_model` /
`ollama_spotlight_model` / `ollama_extract_model`) を直接ハードコード参照し、割当が 17 箇所に散在して
いた。2026-07-08 の「detect-new を 26B に手配線」(`fast_llm` plumb) はこの再設計の前触れだった。

本再設計で:
- step → ティアの写像を **1 レジストリ** (`STEP_REGISTRY`) に集約 (散在参照を撲滅)。
- ティア → 実モデルは **DB (config_store) を SSoT** としローカル API (`POST /api/v1/model-tiers`) で編集 (再起動不要。UI「設定 → モデル」タブは 2026-10-24 から表示専用)。
- 必要時の step 別上書き (`step:<step名>`) も API で指定でき、`GET /api/v1/model-tiers` と画面で処理ごとの解決済みモデルを表示する。

## 2. ティアは 5 つ (reasoning / narrative / fast / dialog / embedding)

| ティア | 既定 (BUILTIN) | 担う step | 根拠 |
|---|---|---|---|
| `reasoning` | S 枠 (`RESIDENT_SLOTS["S"]`、公開モデル例: `gemma4:31b` / `gemma4:26b`) | 台帳 ACH / adversarial 等の推論 | 構造化推論 |
| `narrative` | N 枠 (`RESIDENT_SLOTS["N"]`、公開モデル例: `gemma4:31b` / `gemma4:26b`) | 状況総括 / 事象ニュース / PIR spotlight / 本文・見出し翻訳 | 長文・日本語品質律速 |
| `fast` | S 枠 (`RESIDENT_SLOTS["S"]`、公開モデル例: `gemma4:26b`) | 記事要約, triage, detect-new, 抽出, PIR focus | 高スループット・大量入力 |
| `dialog` | `gemma4:26b` (任意で外部モデル割当可) | PIR compile, selector 提案, 精密検索, 分析チャット | 対話・低頻度 |
| `embedding` | `snowflake-arctic-embed2` | 意味的重複排除・検索 (`EMBED`) | 別モダリティ |

### (歴史記録) 導入時の 3 ティア検討 (2026-07-08)

初期導入時は 3 ティア (`reasoning` / `fast` / `embedding`) で開始し、その後の運用需要により `dialog` (2026-07-19) と `narrative` を分離して現行の 5 ティアへ拡張した。以下は当時の検討記録:

- (a) 現状 triage も要約も同じ 26B で運用され、**分離要求の実シグナルが無い**。
- (b) detect-new を極小モデル (8B 等) に落とすと本プロジェクトの核心 **Recall** を毀損する。
- (c) 同一モデルを 2 ティアに割ると UX 混乱 (設定は同じ値になる)。

→ **3 ティアが正**。ただし潜在的 footgun (`fast` が「要約品質」と「triage 速度」を兼任) を残すため、
`STEP_REGISTRY` は **enum 1 行 + step 再マップ数行**で 4 ティア化できる構造にしてある (拡張点は
「② 拡張のしかた」)。

## 3. timeout は「ティア属性」でなく「step 属性」

実データが示す通り、同じ `fast` (26B) でも入力量で per-call timeout が変わる:

| step | timeout | 理由 |
|---|---|---|
| PIR daily focus | 120s | 1 PIR あたり ~5-10s の小入力 |
| PIR compile / precise search | 180s | 対話・単発 |
| 記事要約 / 抽出 / selector / actor訳 | 300s | 標準 |
| PIR spotlight | 600s | narrative 生成 |
| detect-new / digest deep-dive | 900s | 大量入力 (未割当 500 件) / rubric+12k tokens |

よって **timeout は `STEP_REGISTRY` (step) が所有**し、**ティアが所有するのは `{model, num_ctx}`** のみ。
散在していた 120/180/300/600/900 の magic number はこの 1 レジストリに集約された。

- `num_ctx` は現状全ティア `None` (Ollama 既定 ~262144 に委譲 = 現挙動維持)。我々の prompt (~21k
  char) は非律速のため設定しない。将来絞る必要が出たら `TIER_NUM_CTX` に値を入れれば
  `OllamaClient` 経由で反映される (seam のみ用意、値は YAGNI で未設定)。
- pipeline wallclock timeout (`pipeline_runner._PIPELINE_TIMEOUT_OVERRIDES`) は別レイヤ (env override
  済) — 本再設計のスコープ外。

## 4. 中華系 denylist の位置づけ (コード所有のセキュリティ基盤 + 3層防御)

denylist (`FORBIDDEN_MODEL_PREFIXES`) は **config 化しない**。UI でモデル選択を編集可能にしても、
§4 が義務化する防御自体を無効化できないようにするため、denylist は **コード所有** (JobDef のメタが
コード所有なのと同じ思想)。ユーザが編集できるのは **per-tier のモデル選択のみ**で、選択は許可集合に
制約される。

3 層防御 (すべて同一定数 `FORBIDDEN_MODEL_PREFIXES` を参照 = drift 不能):

1. **UI dropdown 生成** — `/api/tags` は qwen 等も返すため `is_model_allowed()` (非 raising) で除外。
2. **保存時検証** — `validate_model_tiers()` が中華系を弾き 400 (API 直叩き対策)。
3. **構築時** — `OllamaClient.__init__` / `OllamaEmbeddingClient.__init__` の `validate_model_name()`
   (最終防御・不変)。

denylist は 2026-07-08 に主要中華系ファミリ (baichuan/ernie/hunyuan/minimax/moonshot/kimi/skywork/
telechat/xverse) を追加して網羅性を上げた (より制限的な方向の安全な強化)。

## 5. 永続化・移行・後方互換

- config key `model_tiers` (config_store DB、版履歴)。`channels` / `product_routing` と同型
  (BUILTIN を base に DB で上書き、`.env`/yaml を runtime の正にしない)。
- **bootstrap 既定 = コードの `BUILTIN_MODEL_TIERS`** (`src/tools/model_registry.py` の `RESIDENT_SLOTS` から導出: S 枠 [fast/reasoning]、N 枠 [narrative]、`dialog=gemma4:26b`、`embedding=snowflake-arctic-embed2`。現行の具体値は `GET /api/v1/model-tiers` と `src/tools/model_registry.py` が SSoT。公開モデルのみの環境では起動後に `POST /api/v1/model-tiers` で各ティアを割り当てる)。**`.env` はモデル選択に一切関与しない** (2026-07-08 に
  旧スロット env を完全撤去)。
- **起動時 seed** (`seed_model_tiers_if_absent`): DB 未投入なら `BUILTIN_MODEL_TIERS` を version 1 に。
- **解決順** (`resolve_tier_model`): DB → `BUILTIN_MODEL_TIERS`。DB に当該ティアが無くても BUILTIN に
  fallback するため seed 前でも壊れない。
- **rollback flag** `MODEL_TIERS_CONFIG_DB=0`: DB を無視し BUILTIN 直行 (UI 編集が壊れた時の安全弁)。
- UI 編集後は DB が正 (BUILTIN より DB 値が勝つ = SSoT 性)。

### なぜ `.env` からモデルを外したか (2026-07-08)

初版は `.env` を bootstrap 源にしていたが、モデル設定が `.env` と「モデル」タブの **2 箇所**に分裂して
いた (ユーザ指摘)。既存の運用 config (`channels` / `product_routing` / `routing_rules`) は全て
「コード BUILTIN + DB 上書き」で `.env`/yaml を経由しない。model_tiers もこれに揃え、**モデル設定の
編集面を「モデル」タブ (DB) 一本に統一**した。

| env | 役割 | 残す? |
|---|---|---|
| `OLLAMA_BASE_URL` | Ollama 接続 URL (直接参照 live) | **必須** |
| `OLLAMA_EMBED_QUERY_PREFIX` | 埋込 query prefix (直接参照 live、UI 非露出) | **残す** |
| `OLLAMA_*_MODEL` (main/synthesis/embed/extract/spotlight) | ティア方式へ移行、bootstrap はコード BUILTIN | **全撤去** |

運用中に `.env` を編集する必要は無い。モデル変更は評価の後にローカル API (`POST /api/v1/model-tiers`) および `config-history` の revert で行う (UI「設定 → モデル」タブは表示専用、接続先のみ画面編集可)。

## 6. 主要ファイル

| 役割 | ファイル |
|---|---|
| ティア/step 定義・レジストリ・解決・factory | `src/tools/model_tiers.py` |
| denylist SSoT (`FORBIDDEN_MODEL_PREFIXES` / `validate_model_name` / `is_model_allowed`) | `src/tools/llm_client.py` |
| Ollama モデル列挙 (`list_ollama_models`) | `src/ui/services/health.py` |
| API (GET/POST, dropdown フィルタ) | `src/ui/api/model_tiers.py` |
| config 履歴登録 (`_KNOWN_KEYS` / `_invalidate`) | `src/ui/api/config_history.py` |
| 起動時 seed | `src/ui/app.py` (lifespan) |
| UI (モデルタブ) | `frontend/src/pages/ConfigPage.tsx` (`ModelTiersEditor`) |
| テスト | `tests/unit/test_model_tiers.py` |

## ② 拡張のしかた

- **新しい LLM step を足す**: `Step` enum に 1 行 + `STEP_REGISTRY` に `{tier, timeout}` を 1 行。
  呼び出し側は `build_llm_for(Step.X, config)`。(`test_every_step_registered` が漏れを検出)

## やらないこと (確定)

- **UI からモデル割当を直接編集させない** (2026-10-24 に表示専用化。変更は評価の後にローカル API で行い、step 上書きを含む解決済みの値は画面に表示する)。
- **step→tier を散在させない** (`STEP_REGISTRY` 1 箇所集約)。
- **中華系 denylist を config 化しない / 外さない** (§4 セキュリティ)。
- **timeout をティア属性にしない** (step の入力量で変わるため step 属性が正)。

## ⑦ 外部 LLM プロバイダ (2026-07-18 開放)

AGENTS.md §4 改訂により、ティア割当に **`anthropic:<model>`** / **`claudecode:<model>`** / 登録接続先 を指定すると当該ティアの処理を外部プロバイダで
実行できる。原則は次の通り:

- **既定はローカル Ollama のまま** (`BUILTIN_MODEL_TIERS` は変更しない)。外部送信は
  利用者が `.env` に `ANTHROPIC_API_KEY` 等を設定し、かつローカル API (`POST /api/v1/model-tiers`) で明示割当した
  ティアのみで発生する (ツールが勝手に外部へ送らない)。
- **dispatch は `build_llm_for` の prefix 判定 1 箇所** — `anthropic:` なら
  `src/tools/anthropic_client.py` の `AnthropicClient` (httpx 直・SDK 非依存、構造化出力は
  tool use 強制)、それ以外は従来の `OllamaClient`。step→tier→timeout の機構は不変。
- **中華系 denylist はプロバイダ横断** — `validate_model_name` は `anthropic:qwen-*` の
  ような prefix 越しの禁止系も弾く (3層防御は従来通り)。
- **埋込ティアは外部不可** (`validate_model_tiers` が拒否。Anthropic に embedding API が
  無く、埋込は大量呼出でローカル前提)。
- 外部選択肢は Anthropic Models API から動的取得する (`ANTHROPIC_MODEL_CHOICES` は取得失敗時の fallback 定数)。
  API キー未設定時は選択肢に出ない = 従来のローカルのみ画面。

### API キーの UI 完結管理 (2026-07-19)

`ANTHROPIC_API_KEY` は UI「設定 → モデル」タブから設定/削除できる
(`POST /api/v1/model-tiers/anthropic-key`)。保存先は **`.env`** — config_store (DB) は
版履歴 (app_config_versions) と日次 pg_dump backup に値が残り続けるため**秘密情報を置かない**
(§4 の「認証情報は .env」を維持)。compose は env_file 注入をしておらず `.env` は
ファイルマウント + `AppConfig()` が request ごとに再読込するため、**保存は即時反映
(再起動不要)**。キー削除は `anthropic:*` 割当ティアが残っている間は 400 で拒否
(06:30 run で初めて壊れる事故を設定時に防ぐ)。API レスポンスにキー平文は返さない
(マスクのみ、readonly instance 対策)。

## ⑧ dialog / narrative ティア拡張 (現行 5 ティア体制)

外部 LLM 開放 (⑦) により「**対話系だけ外部 (Claude)、収集系バッチはローカルのまま**」という
割当が実需になったため `dialog` を分離し、さらに長文生成・翻訳を `narrative` として分離して現行の **5 ティア** (`reasoning` / `narrative` / `fast` / `dialog` / `embedding`) となった:

- ``dialog`` = PIR_COMPILE / SELECTOR_PROPOSAL / PRECISE_SEARCH / ASSISTANT_CHAT
  (user-facing・低頻度。timeout は従来値を踏襲)
- BUILTIN は ``gemma4:26b``。既存 DB 設定に
  dialog キーが無くても resolve が BUILTIN に fallback するため **migration 不要**

## ⑨ Claude Code サブスク経由 (2026-07-19、2026-07-24 sidecar 化)

API クレジットでなく **Claude サブスクリプション (Pro/Max)** の枠で外部推論する第 3 の経路。
既定は docker compose の `claude-bridge` sidecar (`http://claude-bridge:8010`) が `claude -p` を HTTP 化する (ホスト側 bridge `127.0.0.1:8010` + `host.docker.internal` は旧方式 / rollback 経路)。

- ティア割当: `claudecode:sonnet` / `claudecode:haiku` / `claudecode:opus`
  (bridge 疎通時のみ利用可。opus は Max プランのみ)
- 旧方式 (ホスト側 CLI + `uv run python scripts/claude_code_bridge.py`) は sidecar が使えないときの rollback 手順として維持。
- **サブスクのレート上限 (5h 窓) を共有** — dialog 向け。fast は不成立
- 構造化出力は schema 同梱プロンプト + pydantic 検証 + リトライ (tool 強制なし)
- bridge は model 引数許可リスト・空 cwd・--max-turns 1 で純テキスト生成に限定。denylist はここでもプロバイダ横断

### bridge の使用状況可視化 + rollback 手順

- 使用状況の UI 表示元は DB (`llm_usage`)。bridge の `/health` も 5h 窓 / 今日 / 7 日の集計を返す
- 旧ホスト方式へ戻す場合 (rollback 手順): `bash scripts/install_claude_bridge_launchagent.sh` で LaunchAgent 化
  (ログイン時自動起動 + KeepAlive、log は ~/Library/Logs/claude-bridge.log)

## ⑩ 外部 → ローカル自動フォールバック (2026-07-19)

外部経路 (anthropic:/claudecode:) はレート制限・残高不足・bridge 停止・認証切れで
**利用できない瞬間がある**。`build_llm_for` は外部 ref を `FallbackLLMClient`
(src/tools/llm_fallback.py) で包み、可用性系の失敗時に**`fallback:<tier>` 上書き → `BUILTIN_MODEL_TIERS` のローカル受け皿へ自動切替**して step を継続する。

- 発動対象 = LLMError 系全般。**LLMForbiddenModelError (中華系ゲート) だけは絶対に
  迂回しない** (そのまま raise)
- **cooldown 10 分**: 到達不能は即 cooldown に入り、個別失敗は 1 回再試行して 3 回連続失敗で cooldown に入る (primary モデル別に process 内共有)
- **記録の正直さ**: fallback が実際に発動した呼出のみ `"<primary>→<local_fallback>"` 表記になる (発動時は WARNING `llm_fallback_engaged`)
- 構築段階の失敗 (API キー未設定等) もローカルで継続
- rollback: `LLM_LOCAL_FALLBACK=0` で旧挙動 (外部失敗 = step 失敗)

## ⑪ 学習モデルの命名規則 (2026-10-10)

基本形は `kuebiko-sft:s<世代><種別>` (例: `s21` / `n19`) だが、検証・派生タグとして `s27det28c` / `n20rd` / `n21b_sft` のような規則外の具体タグも運用する。世代は学習の系統、種別は派生の仕方。

| 名前 | 意味 |
|---|---|
| `s21` `s22` `s23` | (歴史) 初期学習で得た素のモデル (fast 系)。`n19` は narrative 系 |
| `s23i` | (歴史) s22 と s23 の LoRA 差分 (ΔW) 補間版 (例外期限 2026-12-30)。現行の本番 S 枠は `kuebiko-sft:s27det28c` (`RESIDENT_SLOTS["S"]`) |
| `s27det28c` / `n21b_sft` | 現行の本番 2 枠 (`src/tools/model_registry.py` の `RESIDENT_SLOTS` が SSoT) |

- 補間の係数 t は名前に入れない (評価で決める調整値で、変えるたびに名前が変わるため)。
  元の 2 つと t は評価記録とこの表に残す。係数違いの試行は `i25` `i50` のような一時タグで評価し、
  採用したものだけを改名する。
- ΔW の再現元は `data/cloud-runs/<世代>/out/adapter`。**これを消すと補間を作り直せない**。
- 新しい学習を補間する目的は、新モデルの退行を実績ある側へ引き戻すこと。
- 学習済みモデルの登録先 SSoT は `src/tools/model_registry.py` (タスク印・根拠形式・常駐枠・例外期限を一元管理する)。

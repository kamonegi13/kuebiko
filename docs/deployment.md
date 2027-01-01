# Deployment Guide (Kuebiko)

Kuebiko (久延毘古) の Docker Compose + ホストネイティブ Ollama ベース運用ガイド。

> スケジューリングはコンテナ内の APScheduler が担当し、コンテナの自動起動は Docker ランタイムの
> auto-start 機能 + `restart: unless-stopped` で完結する。

---

## 1. 前提条件とハードウェア目安

- **OS / ハードウェア**:
  - **macOS (Apple Silicon 推奨)**: ホストネイティブの Ollama で Metal GPU 加速を使うため、Ollama はコンテナ化しない。
  - **メモリ目安**: 26B〜31B 級の量子化モデルを扱う場合は統合メモリ **32 GB 以上** を推奨（32 GB 環境では全生成ティアに同一モデル 1 本を割り当てて同時常駐を避ける運用が安定。より小規模な環境では 8B〜14B 級の公開モデルに縮小して動作可能）。
  - **Linux / 非 Apple Silicon 環境**: Docker Compose 構成自体は同様に稼働するが、CPU 推論は処理時間が大幅に伸びるため CUDA / ROCm 対応 GPU または外部 LLM の明示割当を推奨。
- **Ollama がホストネイティブで稼働** (`brew services start ollama`)
  - 公開モデルでの初回導入例: `ollama pull gemma4:31b` / `gemma4:26b` / `snowflake-arctic-embed2`（常駐枠の既定は `src/tools/model_registry.py` の `RESIDENT_SLOTS` が SSoT。自製 SFT モデルを持たない環境では起動直後にローカル API で公開モデルを割り当てる）
- **Docker ランタイム** のいずれか:
  - **OrbStack** (推奨): Apple Silicon ネイティブ、起動が速く軽量
  - **Colima**: `brew install colima && colima start`
  - **Docker Desktop**: 商用ライセンス条件に注意
- `.env` が記入済み (`.env.example` からコピー。Discord webhook + `POSTGRES_PASSWORD` を設定)

### サービス構成とネットワーク分離 (`docker-compose.yml`)

管理面 (`kuebiko`) と外部公開面 (`readonly` / `tunnel`) はネットワーク・DB 権限・マウントを分離している。

| サービス | 役割 | 所属ネットワーク | バインド / 備考 |
|---|---|---|---|
| `postgres` | PostgreSQL 16 (`kuebiko_pgdata` named volume) | `core`, `db_ro` | `127.0.0.1:5433:5432` |
| `backup` | 日次 `pg_dump -Fc`（14 日保持、`./data/backups`） | `core` | 復元は `scripts/restore_db.sh` |
| `kuebiko` | 管理 UI + JSON API + APScheduler (full instance) | `core`, `relay_out` | `127.0.0.1:8001:8000`、`USER 1001:1001` |
| `write-relay` | `readonly` → `kuebiko` 間の狭域中継サイドカー | `relay_in`, `relay_out` | `read_only: true`、`cap_drop: ALL`、許可経路のみ転送 |
| `readonly` | 外部閲覧用インスタンス (`READ_ONLY=1`) | `edge`, `db_ro`, `relay_in` | `127.0.0.1:8002:8000`、`.env` 非マウント、`cap_drop: ALL` |
| `claude-bridge` | 任意の外部 LLM (Claude Code CLI) HTTP サイドカー | `core` | ポート非公開、`cap_drop: ALL` |
| `tunnel` | Cloudflare Tunnel サイドカー (`http://readonly:8000`) | `edge` | `./data/mobile_tunnel` のみマウント、`cap_drop: ALL` |

#### PostgreSQL 最小権限ロール (`kuebiko_ro`)

`readonly` コンテナは `.env` の `POSTGRES_RO_USER` / `POSTGRES_RO_PASSWORD` が設定されている場合、読み取り専用の `kuebiko_ro` ロールで `postgres` へ接続する（未設定時は初回導入の簡便さのため `kuebiko` ロールへフォールバックする）。外部公開 (`tunnel`) を使う運用では `kuebiko_ro` を作成し、`readonly` から DB 書込権限を物理的に剥奪することを推奨する（権限の同期は `tests/unit/gates/test_ro_role_sync.py` が担保）。

### Claude Code サブスク連携 (任意、2026-07-24 sidecar 化)

外部 LLM をサブスク枠 (Pro/Max) で使う場合。**ホストへの CLI 導入や LaunchAgent は不要**
(旧方式から移行済み — ホスト前提は上記 Ollama のみ):

1. `docker compose up -d claude-bridge` — sidecar が claude CLI を永続 volume
   (`./data/claude-bridge`) へ自己インストール/更新する (イメージ再ビルド不要。
   版固定したい場合は `.env` に `CLAUDE_BRIDGE_AUTOUPDATE=0`)
2. 長期トークンを発行し **UI「設定 → モデル」の Claude Code カードに貼付**
   (→ `.env` の `CLAUDE_CODE_OAUTH_TOKEN`。保存は bridge 再起動なしで即時反映)。
   発行はホストに claude が無くても sidecar 内で完結できる:
   ```bash
   docker exec -it -e HOME=/data/claude-home claude-bridge \
     /data/claude-home/.local/bin/claude setup-token
   # 表示された URL をブラウザで開き認可 → コード貼付 → トークンが出力される
   ```
3. `.env` に `CLAUDE_CODE_BRIDGE_URL=http://claude-bridge:8010`

**役割分担 (HO-17)**: ホスト版の bridge (`http://127.0.0.1:8010`) は AGENTS.md §14 の開発用 (設計相談・教師生成等) として残す。アプリ本体 (`kuebiko`) はコンテナ版 sidecar (`http://claude-bridge:8010`) を使う。

**rollback (旧ホスト方式)**: `.env` の `CLAUDE_CODE_BRIDGE_URL` 行を削除し、ホストで
`bash scripts/install_claude_bridge_launchagent.sh` を再実行 (CLI 導入 +
`claude login` が必要)。bridge スクリプトは両方式共通。

---

## 2. 初回セットアップ

```bash
bash scripts/setup.sh
```

スクリプトは以下を実行:
1. Docker ランタイム検出 (OrbStack / Colima / Docker Desktop)
2. `docker compose` プラグインの確認
3. `.env` 雛形のコピー (存在しない場合)
4. `data/` `logs/` ディレクトリ作成
5. ホスト Ollama の疎通確認

---

## 3. ビルド・起動・初回モデル割当

```bash
# 管理面・中継・閲覧専用・DB をビルドして起動 (tunnel を触らない)
docker compose up -d --build kuebiko readonly
```

`depends_on` により `postgres` → `kuebiko`（スキーマ初期化・seed）→ `write-relay` → `readonly` の順に健全性を待ちながら起動する。

初回導入で自製 SFT モデルを持たない環境では、起動直後に公開モデルを各能力ティアへ割り当てる（DB `config_store` へ版保存・再起動不要）:

```bash
curl -fsS -X POST http://127.0.0.1:8001/api/v1/model-tiers \
  -H 'Content-Type: application/json' \
  -d '{"tiers":{"reasoning":"gemma4:26b","narrative":"gemma4:26b","fast":"gemma4:26b","dialog":"gemma4:26b","embedding":"snowflake-arctic-embed2"}}'
```

> 統合メモリ 32 GB 級の環境では、上例のように生成 4 ティアへ同一モデル (`gemma4:26b` 等) を割り当てると同時常駐によるメモリ圧迫を避けられる。

コンテナは `restart: unless-stopped` ポリシーにより:
- クラッシュ時に自動再起動
- Mac 再起動時に Docker ランタイム auto-start に追従して自動復活
- ユーザが `docker compose down` した場合のみ停止状態を保持

ブラウザで管理画面を開く:

```bash
open http://127.0.0.1:8001/
```

---

## 4. Mac 起動時の自動立ち上げ

### OrbStack (推奨)
1. OrbStack を起動 → 設定 → "Start at login" を ON
2. 一度 `docker compose up -d` を実行しておけば、Mac 再起動後にコンテナが自動復活

### Colima
```bash
brew services start colima
```
で常駐化。起動後は `docker compose up -d` で OK。

### Docker Desktop
設定 → General → "Start Docker Desktop when you sign in" を ON。

---

## 5. 動作確認

### 5.1 コンテナ状態

```bash
docker compose ps
docker compose logs -f kuebiko
```

### 5.2 死活エンドポイント (機械可読)

```bash
curl -s http://127.0.0.1:8001/api/health | jq
```

### 5.3 即時実行 (UI から)

ブラウザで `/app/schedule` (ジョブ管理) → 対象ジョブの「今すぐ実行」を押す。
ライブログがそのまま画面に流れる。dry-run で内容を確認したい場合は下の CLI を使う。

### 5.4 即時実行 (CLI から、コンテナ外で開発時)

```bash
uv run python -m src.main --dry-run --max-articles 1
```

---

## 6. ログの見方

structlog の出力は **stdout (JSON Lines)** に流れる (12-Factor App)。
`docker compose logs` で取得できる。

```bash
# 末尾追跡
docker compose logs -f kuebiko

# JSON フィルタ (jq)
docker compose logs kuebiko | jq 'select(.level=="error")'
docker compose logs kuebiko | jq 'select(.event=="pipeline_complete")'
docker compose logs kuebiko | jq 'select(.event=="ollama_response") | {duration: .duration_seconds, tokens: .output_tokens}'
```

履歴の検索性は **PostgreSQL (`postgres` コンテナ、named volume `kuebiko_pgdata`)** で確保。Web UI の `/app/history` から閲覧。

---

## 7. 設定変更

### 7.1 `.env` (シークレット) — 不可視の保存層 (2026-07-24 画面統合)
UI の「.env タブ」は廃止。**接続を持つ設定は対象画面で設定+死活+状態を一体管理**する。
さらに初期設定・復旧のワンストップとして **設定 → 接続タブ (既定タブ)** に同じカードを
集約している (同一コンポーネント・同一 API の再掲 — どちらで編集しても同じ):

| 設定 | 編集画面 | 死活表示 |
|---|---|---|
| Discord webhook (チャンネル別) | 情報フロー → チャンネル編集 Drawer | チャンネルカードの疎通ドット (GET 検証) |
| IMAP (Grok メール受信) | 購読ソース → 「Grok メール受信」カード | 同カードの接続テスト (ログイン試行) |
| Ollama 接続 URL | 設定 → モデルタブの ollama 行 | 同行の稼働ドット |
| 外部 LLM キー (Anthropic / 接続先) | 設定 → モデルタブの接続先パネル | 同パネル |
| LOG_LEVEL / TIMEZONE | 設定 → システムタブ | 不要 |
| モバイル公開 tunnel | ジョブ管理 → 「モバイル公開」カード | 同カード (URL 検出) |

**`.env` ファイル自体は保存層として存続** (書込は従来どおり allowlist + `.bak` + atomic
rename、シークレットは常にマスク表示)。UI が使えない障害時はホストで `.env` を直接
編集してよい — AppConfig は request ごとに再読込するため多くのキーは再起動不要で反映
される (例外は §7.4)。ただし **ホスト側で `.env` を別ファイルへ置き換えた (mv / エディタの
atomic save 等で inode が変わった) ときは、1 ファイル bind mount が切れるため
`kuebiko`・`readonly`・`claude-bridge` を作り直す** (`scripts/deploy_app.sh --with-bridge`)。

### 7.2 `config/*.yaml`
Web UI の `/app/config` (設定ファイルタブ) から編集。なお主要な運用 config (routing / channels / PIR / sources / model_tiers 等) は **DB (`config_store`) が SSoT** で、YAML は初回 seed 専用 (初回 seed 後の YAML 直編集は対象キーに反映されない)。

### 7.3 `prompts/*.j2`
Web UI の `/app/config#prompts` から編集。保存時は atomic write + `.bak` が作られる。

### 7.4 反映タイミング
- `.env`: **原則 即時反映** (AppConfig が request ごとに再読込)。例外:
  `LOG_LEVEL` はアプリ本体のログ出力にはコンテナ再起動まで反映されない (保存後に
  起動するパイプライン subprocess には反映される)。`TIMEZONE` は表示系のみ即時、
  スケジューラの cron 解釈は Asia/Tokyo 固定
- `config/*.yaml`: DB SSoT 以外のファイル (bespoke 設定等) は次回実行時に再ロード。DB SSoT の対象キーは初回 seed 専用のため UI / API 経由で変更する
- `prompts/*.j2`: 次回実行時に再ロード
- スケジュール (実行時刻): UI の `/app/schedule` から即時反映

---

## 8. スリープと自動実行

**Mac が完全にスリープしている時刻は Docker コンテナも停止する**
(Docker Desktop / OrbStack / Colima の VM が一緒にスリープするため)。

APScheduler は `coalesce=True` + `misfire_grace_time=3600` で **1 時間以内のずれを
キャッチアップ実行** する設計。

### 再起動・停電後の注意 (FileVault / HO-04)

- **OS の更新や停電の後はログインする**: FileVault 有効環境では macOS 再起動後に手動ログインするまで LaunchAgent・OrbStack・Ollama が起動しない。外部の死活監視 (`HEALTH_PING_URL`、猶予 3 時間) を併用すると不在に気付ける。
- `pmset repeat wake` は AC 接続で常時通電している環境では不要（持ち出しやスリープ運用で定時起床させたい場合のみ任意で設定）。

```bash
# (任意: スリープ運用時のみ) 毎日 06:25 に Mac を Wake させる例 (朝ブリーフ 06:30 前、毎時収集あり。要 sudo)
sudo pmset repeat wake MTWRFSU 06:25:00
pmset -g sched   # 確認
```

---

## 9. アップデートとメンテナンス一時停止

```bash
git pull
bash scripts/deploy_app.sh
```

- `scripts/deploy_app.sh` は実行中ジョブおよび直近予定ジョブとの衝突を検査し、`kuebiko`・`write-relay`・`readonly` のみ更新して `tunnel` を再作成しない。
- 評価や保守で GPU / Ollama を一時的に空けたい場合は、コンテナを `docker stop` せず **`scripts/prod_pause.sh`** でジョブ実行だけを期限付き一時停止する（最長 4 時間、期限切れで自動再開）。

---

## 10. トラブルシューティング

### 10.1 コンテナが起動しない
```bash
docker compose logs kuebiko | tail -50
```
よくある原因:
- `.env` の必須項目が空 (Discord webhook 5 本 / `POSTGRES_PASSWORD`)
- `data/` への書き込み権限が UID 1001 にない
  → ホストで `chown -R 1001:1001 data logs` (Linux) もしくは
    Docker 側で USER 1001 マウントの調整

### 10.2 Ollama に接続できない (`Ollama サーバに接続できません`)
- `ollama list` でモデルが見えるか確認
- `curl http://localhost:11434/api/tags` でホストから疎通確認
- コンテナから: `docker compose exec kuebiko curl http://host.docker.internal:11434/api/tags`

### 10.3 RSS フィードが取得できない (`購読ソース` が赤)
- 購読ソース画面の疎通ドットで層別に切り分ける (取得成功 / 本文抽出失敗)
- 403 が続く場合は `src/tools/fetch_policy.py` の UA エスカレーションを確認
- feed URL 自体の廃止は `uv run python scripts/verify_feed_urls.py` で一括検査

### 10.4 Discord 投稿が `webhook 投稿失敗: HTTP 401`
- webhook URL が再生成された可能性
- Discord チャンネル設定 → 連携サービス → ウェブフックで URL を確認
- Web UI の「情報フロー」または「設定 → 接続」タブで webhook URL を更新

### 10.5 文字化け (CJK)
- compose の `LANG=ja_JP.UTF-8` が有効か `docker compose exec kuebiko locale` で確認

### 10.7 Phase 2: Grok pipeline で「matched: 0」になる
- IMAP 認証は通っているが該当メールが見つからない場合:
  1. Gmail の対象メールが INBOX に届いているか (アーカイブされていないか)
  2. 既読 (Seen) になっていないか — 既定では UNSEEN のみ取得する
  3. 既読も拾いたい場合は `config/pipelines.yaml` の grok-briefing で
     `grok_unseen_only: false` に変更
  4. `grok_lookback_minutes` の窓を広げる (例: 7 日 = 10080)
- Playwright セッション state が無い場合、Grok の URL 取得時に
  `session_expired` で skip される。下記の初回ログイン手順を実行:

```bash
# ホスト側の Python で headed Chromium を立ち上げる (Mac の GUI 必須)
uv run python scripts/grok_login.py

# 開いた Chromium で grok.com / x.com にログイン →
# ターミナルで Enter → data/playwright/state.json が保存される

# 確認: コンテナ内から実行
docker compose exec kuebiko python -m src.main \
  --pipeline grok-briefing --dry-run --max-articles 1
```

### 10.8 grok_login.py で x.com にユーザ名/パスワードを入力できない

x.com (Twitter) のログインフォームは Playwright/Chromium の自動化を検知すると
JavaScript レベルでフォーム入力を遮断する。本リポジトリの `scripts/grok_login.py`
は以下の対策を入れている:

- `--disable-blink-features=AutomationControlled` で `navigator.webdriver` を抑制
- `ignore_default_args=["--enable-automation"]` で自動化フラグを除去
- `add_init_script` で `navigator.webdriver / plugins / languages` をパッチ
- `launch_persistent_context` (`--user-data-dir data/playwright/profile`) で
  実 Chrome に近いプロファイルを永続化

それでも入力できないときの代替手段:

1. **Grok 直接ログイン**: x.com を経由せず `https://grok.com` の
   "Continue with Google" / "Continue with Apple" SSO を使う:
   ```bash
   uv run python scripts/grok_login.py --start-url https://grok.com
   ```

2. **Chromium URL バーで手動入力**: スクリプトが起動したブラウザの
   URL バーは生きている。URL を直接入力して別ページから x.com に戻ると
   入力できることがある。

### 10.8.1 ログインボタン押下時に "Unexpected token '<' ... is not valid JSON" エラー

これは **TLS/HTTP fingerprint** レベルでサーバ側ボット管理 (Arkose,
Akamai, Cloudflare 等) に検知されている兆候。クライアント側の
`navigator.webdriver` パッチでは突破できない。bundled Chromium の TLS
handshake が実 Chrome と微妙に異なるためフィルタされる。

**対策**: 実 Chrome を使う (default)。

```bash
# 実 Chrome で起動 (default)
uv run python scripts/grok_login.py
# 明示指定
uv run python scripts/grok_login.py --channel chrome
# bundled Chromium に戻す (デバッグ用)
uv run python scripts/grok_login.py --channel ''
```

実 Chrome は `/Applications/Google Chrome.app` (macOS) を Playwright が
そのまま起動するので、TLS/HTTP/2 fingerprint が実ブラウザのものになる。

### 10.8.2 "Sorry, you have been blocked" / "You are unable to access x.ai"

これは Cloudflare による IP / 振る舞いベースのフルブロック。実 Chrome
を使っても通らない場合は以下の選択肢がある:

#### A. Google SSO を使う (一番簡単)

x.ai (xAI) のログインフォームを直接たたかず、Grok の "Continue with
Google" / "Continue with Apple" を使う。Google 側の auth flow なので
x.ai の Cloudflare を経由しない:

```bash
uv run python scripts/grok_login.py --start-url https://grok.com
# Grok のページで "Continue with Google" を押す
```

#### B. 普段使い Chrome から cookie だけ抜き出す (推奨)

Playwright で Chrome を起動するアプローチは Cloudflare 検知を通すのが
難しく、実プロファイルへ接続すると Chrome の自動ログアウト保護機構が
発動して **拡張機能やセッションが消える** 不具合があった。Playwright の
プロセスに一切触れず、Chrome の SQLite cookie ファイルを read-only で
読み取る方式に切り替える:

```bash
# 1. 普段使いの Chrome で grok.com にログイン (Google SSO / 通常ログイン)
# 2. Chrome は **起動したまま** で良い (read-only でアクセスする)
uv run python scripts/grok_extract_cookies.py
# → macOS キーチェーンのダイアログが出たら "Allow" を押す
# → data/playwright/state.json に cookie が書き出される

# 3. 結果確認 (auth cookie が含まれているはず)
docker compose exec kuebiko python -m src.main \
    --pipeline grok-briefing --dry-run --max-articles 1
```

依存: `browser-cookie3` (既に pyproject.toml に追加済み)。
macOS Chrome の AES 暗号化 cookie をキーチェーン連携でデコードする。

#### C. ネットワーク (IP) を変える

Cloudflare の Block は ASN/IP reputation に基づくことが多い:

- 別ネットワーク (テザリング、別 Wi-Fi) で実行
- VPN は逆に弾かれることが多いので注意

3. **既ログインの Chrome プロファイルをコピー** (上級者向け):
   既に手元の Chrome で x.com にログイン済みなら、
   `~/Library/Application Support/Google/Chrome/Default/Cookies` を
   `data/playwright/profile/Default/Cookies` に複製してから
   `scripts/grok_login.py` を起動する。
   profile 単位の Cookie 流用なので、その後 Enter を押せば state.json が出来る。

---

## 11. アンインストール

```bash
docker compose down
docker rmi kuebiko:latest kuebiko-claude-bridge:latest kuebiko-tunnel:latest
rm -rf data/ logs/  # 履歴も全削除する場合のみ
```

`.env` と `config/` は手動で残すか削除するか選択。

---

## 12. 注意

- **周期ジョブの復旧**: 失敗・取りこぼし時は `job-recovery-watchdog` による自動再実行 (上限あり) が働く。単発の誤投稿リスク回避は URL/本文重複排除と dedup ゲートで担保する
- **構造化ログは stdout のみ**。ファイルに書かない (12-Factor、Docker logs に流れる)
- **編集 allowlist**: `prompts/*.j2`, `config/*.yaml`, `.env` 以外は Web UI から編集不可 (AGENTS.md §12)
- **127.0.0.1 のみバインド**。LAN/外部公開は `docker-compose.yml` の `ports` を変更しない限り発生しない

## OrbStack 無応答の自動復旧 watchdog (2026-08-02)

本機はサーバではなくノート PC で、持ち出し中はスリープする。**スリープ自体は前提条件**で、
収集は wake 後の APScheduler misfire 追い付きで自己回復する (実測: スリープを挟んでも
記事の取りこぼしゼロ。遅れるのは配信時刻のみ)。

問題は **VM が wake に失敗して固まるケース** (2026-07-10 実績) で、これだけは人が
気づくまで完全停止する。それを「数十分の遅延」に格下げするのがこの watchdog。

**制御の分担** (モバイル公開トンネルと同じ作法):

| 操作 | どこから |
|---|---|
| 導入 / 削除 | ターミナル (UI はコンテナ内なので launchctl を操作できない) |
| 有効 / 無効 | **Web UI のジョブ管理 → ホスト復旧 watchdog** のトグル (フラグファイル経由) |
| 状態 / 復旧履歴 | 同カードに表示 (state.json と watchdog.log は `data/host_watchdog/`) |

```bash
bash scripts/install_orbstack_watchdog_launchagent.sh            # 導入 / 更新
bash scripts/install_orbstack_watchdog_launchagent.sh --uninstall # 削除
tail -f data/host_watchdog/watchdog.log                           # ログ
```

**Linux サーバへ移す場合は何もしなくてよい**: スクリプトは macOS + orbctl のある環境
でのみ動き、それ以外では痕跡も残さず即終了する。導入しなければ実行時フットプリントは
ゼロ (Docker イメージにも compose にもジョブレジストリにも入っていない)。

5 分間隔で `docker ps` の応答性を見る。誤爆すると in-flight のパイプラインを殺すため、
安全弁を 6 つ持つ:

| 安全弁 | 目的 |
|---|---|
| macOS + orbctl がある環境でのみ動く | Linux サーバでは即 no-op (痕跡も残さない) |
| UI で有効化されているときだけ動く | 使わない期間は完全に停止できる |
| OrbStack が `Running` のときだけ介入 | 意図的な停止を尊重する |
| wake 後 180 秒は判定しない | VM の復帰待ち。DarkWake (約 45 秒) での誤爆を構造的に防ぐ |
| 連続 3 回失敗して初めて復旧 (≒15 分) | 一過性のブリップで再起動しない |
| 復旧は 1 時間 3 回まで | 再起動ループの防止。超過は Discord ops に通知して停止 |

復旧は `orbctl restart` → 効かなければ `vmgr` helper 再生成 + `orbctl start` の順
(2026-07-10 に唯一効いた手順)。**docker が無応答 = パイプラインも動いていない**ので、
復旧によって失う in-flight 処理は無い。正常時は完全に無音 (ログも書かない)。

---

## 13. 内蔵ディスクが壊れたときの復旧手順 (M5)

内蔵ディスクの故障や新しい Mac への載せ替え時は、以下の 13 ステップを上から順に実施する。

1. 新しい Mac に OrbStack、Ollama、uv、git、age を入れる。OrbStack のメモリを 16 GB、ログイン時起動を有効にする。
2. Time Machine または外部の保存先から `Backups/kuebiko` を取り出す。秘密鍵をパスワード管理ツールから取り出す。
3. `git clone` を同じパスへ作成する。`daily/<日付>/manifest.json` の `git_head` を確認する。
4. `age -d -i <鍵> secrets.tar.age | tar -x -C <repo>` を実行する。`small.tar.age` も同様に展開する。
5. モデルを復元する: `DEST/models` を `<home>/.ollama/models` へ写す。`ollama list` で常駐 2 本と埋め込みモデルを確認する。無ければ週次の Modelfile と学習成果から作り直す。
6. `scripts/install_ollama_env_launchagent.sh` を実行して Ollama の環境設定を固定する。
7. `docker compose up -d postgres` だけを起動する (アプリを先に起動すると空の DB に初期値が入るため)。
8. `scripts/restore_db.sh <復号した dump> --no-safety-dump` を実行して DB を復元する。
9. 週次の `data.tar.gz.age` を復号して `<repo>` 配下へ展開する。
10. `scripts/deploy_app.sh --ignore-window` でアプリをビルド・起動する。
11. すべての `scripts/install_*_launchagent.sh` を実行する。
12. Grok の再ログイン、Cloudflare の tunnel と Access の確認、Claude の token の確認を行う。
13. `scripts/deploy_app.sh --check`、`scripts/restore_rehearsal.sh`、`scripts/offsite_backup.sh --force` がすべて終了コード 0 であることを確認する。

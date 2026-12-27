# ホストと運用の詳細設計 (HO-01〜HO-20、M4・M5)

> [全体の整合の立て直し](../README.md) の詳細設計 — ホストと運用。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

1. 項目は 20 件。HIGH 4、MEDIUM 10、LOW 6 (第 5 回で HO-18〜20 を追加)。
2. M4 (ホスト側の運用) と M5 (外部バックアップと復元の訓練) を全部指定した。
3. 評価のときは本番のコンテナを止めない。ジョブの一時停止と、必ず戻す仕組みを使う。
4. 監視はホスト側の Python (`scripts/host_checks.py`) に置く。アプリが落ちても通知する。
5. 外部バックアップはホストの新しいスクリプト。復元は月 1 回、使い捨てのコンテナで確かめる。
6. 第 2 回の修正案を 6 点直した (各項目の「第 2 回からの訂正」)。
7. 利用者の判断 13 件 (末尾の一覧) は、2026-12-27 にすべて推奨を採用した ([04_decisions.md](../04_decisions.md) §1)。実行の承認は別に取る。
8. M3 (health_findings) と M1 (check_flags) の本体は他の台帳が持つ。ここではキー・条件・呼び方だけを固定する。
9. 本番のデプロイ、ホストの設定、削除は利用者の承認の後に行う。
10. 前提は main = e04164b4、確認日は 2026-12-27。本文の `<repo>` は本番の作業ツリー、`<home>` はホーム。

---

## M4 ホスト側の運用の仕様

目的: アプリが止まっても人に届くこと。停止とデプロイに期限と記録があること。必ず戻ること。

### 構成
| ファイル | 役割 |
|---|---|
| `scripts/host_checks.py` (新) | 点検・通知・自動起動。標準ライブラリだけ。`/usr/bin/python3` (3.9) で動く構文にする |
| `scripts/orbstack_watchdog.sh` (変更) | 冒頭で host_checks.py を呼ぶ。OrbStack の復旧の処理は変えない |
| `scripts/prod_pause.sh` (新) | 期限付きの本番の一時停止 |
| `scripts/gpu_window/pause_jobs.py` (新) | ジョブの停止と復帰 (pstop.py を置き換える) |
| `scripts/deploy_app.sh` (新) | 事前確認・ログの保存・タグ・デプロイ・事後確認・戻し |
| `scripts/install_ollama_env_launchagent.sh` (新) | Ollama の設定の固定 |
| `src/ops/host_findings.py` (新) | ホストの状態ファイルを読み、M3 の所見にする |
| `data/maintenance_pause.json` | 保守の印 (全スクリプト共通) |
| `data/host_watchdog/checks.json` | 点検の状態 (既存の state.json は変えない。`src/tools/host_watchdog_files.py` の契約を保つ) |

### 保守の印 `data/maintenance_pause.json`
```json
{"version":1,"mode":"jobs","since_epoch":0,"until_epoch":0,"reason":"","token":"","stopped_jobs":[]}
```
- `mode` は `jobs` か `container`。
- 有効の条件は `now < until_epoch` かつ `until_epoch - since_epoch <= 14400` (4 時間)。超える値は `since_epoch + 14400` とみなす。
- 書き込みは一時ファイル + `os.replace` (bash では `mv`)。
- `container` の印だけが自動起動と「アプリ停止」の通知を止める。`jobs` の印は止めない。理由: ジョブの一時停止中もアプリは動いているべきだから。
- 壊れた JSON は「印なし」とみなし、点検の detail に `marker_unreadable` を残す。

### host_checks.py

引数: `--repo PATH` (必須) `--env-file PATH` (既定 `<repo>/.env`) `--dry-run` (通知・起動・書き込みをせず、結果の JSON を標準出力へ)。
環境変数 (テスト用の差し替え): `KUEBIKO_DOCKER_BIN` `KUEBIKO_APP_URL` (既定 `http://127.0.0.1:8001`) `KUEBIKO_OLLAMA_URL` (既定 `http://127.0.0.1:11434`)。
終了コード: 0 = 点検を完了 (異常があっても 0)。2 = 引数か設定の誤り。3 = 別の実行がロックを持っている。
ロック: `data/host_watchdog/checks.lock` を `fcntl.flock(LOCK_EX|LOCK_NB)`。
冒頭で `os.environ["TZ"]="Asia/Tokyo"; time.tzset()`。
起床の直後: `sysctl -n kern.waketime` から 180 秒未満なら、何も数えずに 0 で終わる。

点検の順と条件:

| 順 | 名前 | 条件 (fail) | 通知までの連続回数 (5 分間隔) | ホストが通知 |
|---|---|---|---|---|
| 1 | `docker` | `docker ps` が 15 秒で失敗 | 3 | する |
| 2 | `container_app` | `docker inspect -f '{{.State.Running}}' kuebiko` が true でない | 3 | する |
| 3 | `container_readonly` | 同 readonly | 3 | する |
| 4 | `container_postgres` | 同 postgres | 2 | する |
| 5 | `app_http` | `GET /api/health` が 10 秒で 200 でない | 3 | する |
| 5b | `webhooks` | `GET /api/v1/health-status` の `webhooks_missing` (jobs JB-18) が空でない。欄が無い、または `app_http` が fail の回は `unknown` | 1 | する (ホストが `.env` の ops webhook へ直接送る。チャンネル名だけを書き、URL は出さない) |
| 6 | `collect_age` | 最後に成功した毎時収集が 240 分より古い (重い帯の見送りは rss で最長 3 時間、jobs JB-19) | 2 | する |
| 7 | `ollama` | `GET /api/tags` が 10 秒で失敗 | 3 | する |
| 8 | `ollama_settings` | 下記の期待値と違う | 1 | しない (M3 が表示) |
| 9 | `disk` | 空き < 80 GB = fail、< 150 GB = warn | 1 | fail だけする |
| 10 | `backup` | 最新の dump が 54 時間より古い = fail、30 時間より古い = warn。`last_fail.json` が `last_ok.json` より新しい = fail | 1 | fail だけする |
| 11 | `offsite` | `data/offsite_backup_ok.json` が 36 時間より古い = warn、96 時間 = fail | 1 | fail だけする |
| 12 | `deploy_stamp` | public の印が 3 時間、mirror の印が 7 時間より古い = warn | 2 | しない |
| 13 | `checkout` | `<repo>` が main でない、または追跡ファイルに変更がある = warn | 3 | しない |

- docker が fail の回は 2〜5 を `unknown` にする (数えない)。
- `container_app` が fail の回は `app_http` と `collect_age` を `unknown` にする。
- `collect_age`: `GET /api/v1/health-status` (タイムアウト 30 秒) の `collection.age_minutes` (jobs JB-01 が追加する整数か null。direct-rss-fetch の最新成功 run から)。欄が無ければ `GET /api/v1/jobs` の `id="hourly-collect"` の `last_run` を使う。`status=="succeeded"` のときだけ `last_run_at` から分を出す。それ以外は `unknown`。
- `ollama_settings`: `~/.ollama/logs/server.log` の先頭 200 行から `msg="server config"` の行を読む。`OLLAMA_NUM_PARALLEL:1` でなければ warn。`OLLAMA_CONTEXT_LENGTH` は `.env` の `OLLAMA_CONTEXT_LENGTH_EXPECTED` があるときだけ照合する。行が無ければ `unknown`。
- `disk` は `shutil.disk_usage(repo)`。
- dump の年齢は `data/backups/kuebiko_*.dump` の最新の mtime。

`checks.json`:
```json
{"version":1,"checked_at_epoch":0,
 "checks":{"container_app":{"status":"ok","streak":0,"since_epoch":0,"notified":false,"detail":""}},
 "autostart":{"window_start_epoch":0,"count":0},
 "ollama_restart":{"window_start_epoch":0,"count":0},
 "last_ping_epoch":0}
```
`status` は `ok|warn|fail|unknown`。

通知の規則:
- `fail` が続いて `streak` が回数に達し `notified=false` なら 1 回だけ送り `notified=true`。
- `notified=true` の点検が `ok` に戻ったら復旧を 1 回送る。止まっていた分数を入れる。
- 1 回の実行で複数あれば 1 通にまとめる。
- 送り先は `.env` の `DISCORD_WEBHOOK_OPS`。ファイルを行ごとに読み、`urllib.request` で POST する。URL を引数・ログ・状態ファイルに書かない。例外は型の名前だけ記録する。
- 未設定なら状態の detail に `webhook_missing` を残す。
- 送信に失敗したら `notified` を false のままにして次回送る。
- 本文は「kuebiko ホスト監視: <点検名> <状態> (<N> 分)」。記事の内容やホスト名を入れない。

自動起動:
- 条件: `data/host_watchdog/.orbstack_watchdog_enabled` がある、かつ有効な `container` の印が無い、かつ `container_app` の `streak >= 6` (約 30 分)、かつ直近 1 時間の起動が 3 回未満。
- 動作: `docker start kuebiko`。readonly も同じ条件で `docker start readonly`。postgres は起動しない (通知だけ)。
- `running` だが healthy でない場合は再起動しない。
- 起動したら結果を通知する。
- Ollama: `ollama` の `streak >= 3` かつ直近 1 時間の再起動が 2 回未満なら `open -g -a Ollama`。

印の後始末: `mode=jobs` で `now > until_epoch + 120` かつ `app_http` が ok なら `scripts/prod_pause.sh --restore --force` を呼ぶ。`mode=container` で期限切れなら印を消す。

外部の死活 (HO-04): `.env` の `HEALTH_PING_URL` があり、`app_http` と `collect_age` が ok で、前回の ping から 55 分以上なら GET する。本文もパラメータも付けない。

ログの切り詰め (HO-13): 1 日 1 回、`~/Library/Logs/kuebiko-*.log` `~/Library/Logs/claude-bridge.log` `~/.ollama/logs/server.log` が 20 MB (server.log は 100 MB) を超えたら末尾 5 MB を残す。同じ inode に書き戻す (`open(..,"r+b")` → 末尾を読む → 先頭へ書く → `truncate`)。

### orbstack_watchdog.sh の変更
`DATA_DIR` `ENV_FILE` を定義した直後、有効化フラグの判定より前に追加する。
```bash
/usr/bin/python3 "$REPO/scripts/host_checks.py" --repo "$REPO" --env-file "$ENV_FILE" >>"$DATA_DIR/watchdog.log" 2>&1 || true
```
フラグが無いときは点検と通知だけ動く。自動起動はしない。

### LaunchAgent と導入スクリプト
plist のキーは今のまま: `Label=io.kuebiko.orbstack-watchdog` `ProgramArguments=[/bin/bash, <repo>/scripts/orbstack_watchdog.sh]` `EnvironmentVariables={PATH, KUEBIKO_REPO, KUEBIKO_ENV_FILE}` `StartInterval=300` `RunAtLoad=false` `StandardOutPath/StandardErrorPath=<repo>/data/host_watchdog/launchd.log` `ProcessType=Background`。

`scripts/install_orbstack_watchdog_launchagent.sh`:
1. plist を出す部分を `render_plist()` にする。
2. `--verify` を足す。`diff <(render_plist) "$PLIST"`。終了 0 = 一致、1 = 差あり、2 = 未導入。続けて `launchctl print "gui/$(id -u)/$LABEL" >/dev/null` が失敗なら 3。
3. 導入の最後に `--verify` を自分で呼ぶ。

### prod_pause.sh

```
prod_pause.sh [--max-minutes N] [--reason TEXT] [--allow-skip JOB_ID]... [--dry-run] -- CMD [ARGS...]
prod_pause.sh --begin [--max-minutes N] [--reason TEXT]     # 止めるだけ。期限で自動復帰
prod_pause.sh --restore [--token T] [--force]
prod_pause.sh --status
```
- N の既定は 120、上限は 240。
- 冒頭 `export TZ=Asia/Tokyo`、`set -uo pipefail`。bash 3.2 で動くこと。
- ロックは `scripts/lib/deploy_lock.sh` の `acquire_lock data/maintenance_pause.lock 0 1`。`DEPLOY_LOCK_OWNER_PATTERN=prod_pause.sh`。停止と復帰の操作の間だけ持つ。

停止の順:
1. 有効な印があれば終了 4。
2. `/usr/bin/python3 scripts/gpu_window/pause_jobs.py stop --api http://127.0.0.1:8001 --marker data/maintenance_pause.json --max-minutes N --reason "$R" --token "$T"`。
3. 失敗ならその終了コードで終わる (helper が自分で戻す)。
4. 切り離した期限のタイマー: `nohup /bin/bash "$0" --timer "$((N*60))" "$T" >/dev/null 2>&1 &` と `disown`。`--timer` は内部用で、`sleep` の後に `--restore --token T` を呼ぶ。
5. CMD ありの場合: `trap 'restore' EXIT INT TERM HUP`。CMD を背景で起動し、N 分を超えたら子から順に止める (`deploy_lock.sh` の `_dl_kill_tree`)。
6. CMD の終了コードを返す。時間切れは 124。

復帰: `pause_jobs.py restore --marker ... --token T`。token が印と違えば何もせず 0 (古いタイマーが新しい停止を戻さない)。`--force` は token を見ない。失敗は終了 5 で、手動のコマンドを表示し、ops へ通知する。

終了コード: 0 成功 / 2 引数・API の誤り / 3 実行中のジョブが 30 分で終わらない / 4 既に停止中 / 5 戻せない / 6 予定が近いので拒否 / 124 時間切れ / 他は CMD の値。

API に届かない (Docker 停止・アプリ停止) 場合は、何もせず終了 2。コンテナは操作しない。復帰が届かない場合は印を残す。監視が次の回に戻す。

### pause_jobs.py
`scripts/gpu_window/pstop.py` の次の関数を移す: `manual_restore_commands` `restore_all` `restore_order` `_stop_all` `verify_stopped` `is_not_found` `make_toggle`。`api_busy_jobs` `http_json` は `gpu_window_common.py` から import する (import 部が 3.9 で通ることをテストする)。

今の pstop.py に足りないもの (この設計で足す):
- 呼び手が SIGKILL された・端末が閉じた場合に戻らない → 切り離したタイマーと監視。
- 止めるのは 5 つの id だけ → 有効なジョブを全部止める。
- ブリーフの直前でも止まる → 拒否を入れる。
- 上限の時間が無い → 240 分。
- 印が監視と共有されない → `data/maintenance_pause.json`。

`stop` の手順:
1. `GET /api/v1/jobs`。
2. 予定の確認: `kind=="pipeline"` の有効なジョブの `next_run_at` が `[now, now + N分 + 30分]` に入れば終了 6 (`--allow-skip` の id は除く)。morning-brief と evening-brief は `--allow-skip` でも除けない。
3. 対象: `enabled` かつ `kind != "reactive"` かつ `chain_id` が空の全ジョブ。順は API の順。`job-recovery-watchdog` は最後。
4. 印を書く (`stopped_jobs` は停止の意図を先に追記する。`_stop_all` の作法のまま)。
5. `POST /api/v1/jobs/{id}/toggle {"enabled":false,"confirm":true}`。`critical` のときだけ confirm を付ける。
6. `verify_stopped` が空でなければ戻して終了 2。
7. 30 秒ごとに `api_busy_jobs` を見る。30 分で空にならなければ戻して終了 3。

`restore` は逆順に `enabled:true`。全部戻れば印を消す。戻らない id は印の `stopped_jobs` に残す。

jobs の設計に一時停止の API は無い (印と `POST /api/v1/jobs/{id}/toggle` で行う)。アプリ側は JB-01 がこの印を読み、期限内の定時起動を見送る。

toggle は DB に残る。復帰に失敗したままだとジョブが無効のままになる。監視の後始末と `disabled_important` の表示が受け皿になる。

### deploy_app.sh

```
deploy_app.sh [--check] [--with-bridge] [--with-backup] [--with-tunnel] [--allow-dirty] [--allow-overdue NAME]... [--ignore-window]
deploy_app.sh --rollback IMAGE_TAG
```
終了コード: 0 成功 / 2 引数・環境 / 3 時間帯 / 4 実行中の run / 5 長い取引 / 6 旗の期限超過 / 7 保守の印が有効 / 8 ビルド失敗 / 9 事後確認の失敗 / 10 作業ツリー。

事前確認 (この順。`--check` はここまで):
1. `docker info` が通る。`<repo>` が main で、`git status --porcelain --untracked-files=no` が空。`.env` が通常ファイルで `DISCORD_WEBHOOK_*` のキーが 1 つ以上ある (値は表示しない。jobs JB-18。満たさなければ終了 2)。
2. 有効な印が無い。
3. JST の分が 16〜29 か 35〜57。
4. `GET /api/v1/jobs`: `running_since` か `last_run.status=="running"` が無い。`kind=="pipeline"` の `next_run_at` が 20 分以内に無い。アプリに届かなければ警告して 5 へ (落ちたアプリの復旧のデプロイを止めない)。
5. 長い取引:
```bash
docker exec -i postgres psql -U kuebiko -d kuebiko -At -v ON_ERROR_STOP=1 <<'SQL'
SET statement_timeout='10s';
SELECT pid, application_name, state, date_trunc('second', now()-xact_start)
FROM pg_stat_activity
WHERE datname='kuebiko' AND pid<>pg_backend_pid()
  AND xact_start IS NOT NULL AND now()-xact_start > interval '60 seconds';
SQL
```
1 行でもあれば終了 5 (pg_dump も含む。起動時の DDL が待たされる)。問い合わせの本文は出さない。
6. `scripts/check_flags.py` があれば `uv run python scripts/check_flags.py --strict` (受けた `--allow-overdue NAME` をそのまま渡す)。0 以外は終了 6。ファイルが無ければ警告 (flags 台帳の実装まで)。

実行:
7. ログの保存: `docker compose logs --no-color kuebiko readonly claude-bridge | gzip > data/logs/deploy/<YYYYmmdd-HHMM>.log.gz`。`umask 077`。新しい 30 個を残す。
8. タグ: `docker tag kuebiko:latest kuebiko:pre-<YYYYmmdd-HHMM>-<git short sha>`。
9. 印を `mode=container`、15 分で書く。`trap` で必ず消す。
10. `docker compose up -d --build kuebiko readonly`。`--with-bridge` は `docker compose up -d --build --force-recreate claude-bridge`、`--with-backup` は `--force-recreate backup`、`--with-tunnel` は `--build tunnel`。引数なしの `docker compose up` は使わない。

事後確認:
11. `docker inspect -f '{{.State.Health.Status}}'` が kuebiko と readonly で healthy (180 秒まで)。
12. `GET 8001/api/health` = 200。`GET 8001/api/v1/health-status` の checks に `status=="error"` が無い。
13. `uv run python scripts/check_model_end_state.py` (失敗は警告)。
14. `check_flags.py --strict` をもう一度 (失敗は警告)。
15. スモーク: `GET 8002/api/v1/public/news` = 200。`GET 8001/api/v1/jobs` の `scheduler_available` = true。
16. 11・12・15 の失敗は終了 9。戻しのコマンド (`--rollback <直前のタグ>`) を表示する。自動では戻さない。
17. 成功したら `pre-*` タグを作成日の新しい 10 個だけ残す。`docker image rm` は `^kuebiko:pre-` に一致するものだけ。
18. `data/deploy_app_last.json` `{"ts_epoch":0,"sha":"","tag_prev":"","result":"ok"}`。

`deploy_app.sh` ができる前 (束 0-6、1-2) は、本書の `deploy_app.sh --with-X` を次の手の命令に読み替える。承認の後、03_procedure.md §1.5 の事前確認をしてから実行する: `--with-bridge` は `docker compose up -d --build --force-recreate claude-bridge`、`--with-backup` は `docker compose up -d --force-recreate backup`、引数なしは `docker compose up -d --build kuebiko readonly`。

`--rollback TAG`: タグの存在を確認 → 3・4・5 → `docker tag TAG kuebiko:latest` → `docker compose up -d --no-build kuebiko readonly` → 11〜15。

### Ollama の設定 (HO-09)
`scripts/install_ollama_env_launchagent.sh [--uninstall|--verify]`。Label `io.kuebiko.ollama-env`、`RunAtLoad=true`。実行する内容は同梱の `scripts/ollama_env.sh`:
1. `launchctl setenv OLLAMA_NUM_PARALLEL 1`。`.env` に `OLLAMA_CONTEXT_LENGTH_EXPECTED` があれば `launchctl setenv OLLAMA_CONTEXT_LENGTH <値>`。
2. Ollama が既に動いていて、server config が期待と違うときは `osascript -e 'quit app "Ollama"'` → 10 秒待つ → `open -g -a Ollama`。
有効になった確認は host_checks の `ollama_settings`。

### M3 への所見
`src/ops/host_findings.py` は jobs M3 の型を使う:
```python
def check_host(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None: ...
# Monitor(name="host", check=check_host) を MONITORS に登録する。
# Finding(key, severity, title (日本語 1 行), detail: Mapping)。
```
解決は `run_monitors` が行う (戻り値に無い key は resolved)。状態ファイルが読めないときは None を返す (解決させない)。M3 が入るまでは登録しない。登録は M3 の移行 3 (型と監視の登録) の後で、M3 の残り (画面・文面・旧い行の削除) は待たず、同じ配備に載せる (束 1-5)。

| key | severity | 条件 |
|---|---|---|
| `host.watchdog_stale` | warn | checks.json が無いか 30 分より古い |
| `host.ollama_down` | critical | ollama が fail |
| `host.ollama_settings` | warn | ollama_settings が warn |
| `host.disk_low` | warn / critical | disk が warn / fail |
| `host.checkout_drift` | warn | checkout が warn |
| `host.maintenance_long` | warn | 有効な印が 3 時間を超えた |
| `backup.stale` / `backup.failed` | warn / critical | backup の状態 |
| `backup.offsite_stale` | warn / critical | offsite の状態 |
| `backup.rehearsal_stale` | warn | `rehearsal_ok.json` が 40 日より古い |
| `backup.rehearsal_failed` | critical | `rehearsal_fail.json` が ok より新しい |
| `bridge.token_unavailable` | warn | HO-05 の条件 (health.py が出す) |
| `site.deploy_stale` | warn | HO-12 の条件 |

`host.*` と `backup.*` はホストが通知する。M3 は `host.webhook_missing` を除くこの 2 系統を heartbeat の本文・重要度の判定・段上げに含めず、画面と API に出すだけにする (jobs M3 と同じ決まり)。
`webhooks` の点検は `check_host` の所見にしない。所見 `host.webhook_missing` はアプリ側の monitor (jobs JB-18) だけが出す (2 つの monitor が同じ key を出すと互いに解消し合う)。

M3 が入るまでの間は、`src/ui/services/source_health.py` の `extra_lines` に `build_host_line()` (所見を 1 行にする) を足す。

### 既存からの移行の順
1. `feat: add host checks to watchdog` (host_checks.py、watchdog の 1 行、テスト)
2. `feat: add verify mode to watchdog installer`
3. `feat: add prod_pause with guaranteed restore` (prod_pause.sh、pause_jobs.py)
4. `refactor: remove pstop` (pstop.py と `tests/unit/test_gpu_window_tools.py` の pstop 関係のテストだけを削除し、同じ内容を test_pause_jobs.py へ移す (ファイル内の pstop の言及は 27 行)。参照は `pyproject.toml` の mypy の module の一覧 (`"pstop"` を `"pause_jobs"` に替える) と `docs/replay_prereg/` の 2 文書 (過去の記録なので変えない)。確認した grep: `pstop` を py/md/sh/yaml 全体)
5. `feat: add deploy_app script`
6. `feat: pin ollama settings with launch agent`
7. `feat: surface host findings in heartbeat`
8. `docs: require prod_pause and deploy_app in AGENTS` — §7 と §14 に「エージェントは `docker stop kuebiko` / `docker compose stop` をしない。評価は `scripts/prod_pause.sh`、デプロイは `scripts/deploy_app.sh`」。文章の置き場は JB-01 と同じ 1 か所 (repo M12 の「他の文書が求める文言」)。

`data/mlx/*.sh` 162 本のうち 65 本が `docker stop` を含む (57 本は `trap` あり)。12-25/26 の停止はこのスクリプトではなく手打ちの命令だった。git 管理外の使い捨てなので書き換えない。実行すると監視が 30 分で起動し直す。利用者が不要なら消す。

### テスト
- `tests/unit/test_host_checks.py::test_notifies_once_per_streak_and_on_recovery` — 連続失敗で 1 通、復旧で 1 通。
- `::test_stopped_app_is_started_after_six_failures` — 偽の docker で 6 回目に start。
- `::test_container_marker_suppresses_start_and_notice`
- `::test_jobs_marker_does_not_suppress_start`
- `::test_expired_jobs_marker_triggers_restore`
- `::test_docker_down_marks_container_checks_unknown`
- `::test_disk_and_backup_thresholds`
- `::test_webhook_url_never_written_to_state_or_log`
- `::test_ping_only_when_app_and_collect_ok`
- `::test_log_trim_keeps_inode`
- `tests/unit/test_pause_jobs.py::test_refuses_when_brief_within_window`
- `::test_stops_all_enabled_non_reactive_jobs_watchdog_last`
- `::test_restore_ignores_stale_token`
- `::test_stop_failure_restores_what_was_stopped`
- `tests/unit/test_prod_pause_sh.py::test_restores_when_command_fails`
- `::test_timer_restores_after_parent_killed` — 親を SIGKILL。偽の API に enabled:true が届く。
- `::test_time_limit_returns_124_and_restores`
- `tests/unit/test_deploy_app_sh.py::test_refuses_outside_minute_window` / `::test_refuses_long_transaction` / `::test_refuses_running_job` / `::test_retention_keeps_ten_pre_tags`
- `tests/unit/test_host_findings.py::test_maps_checks_to_keys`

確認: `uv run pytest tests/unit -k "host_checks or pause_jobs or prod_pause or deploy_app or host_findings"` が全部 pass。`/usr/bin/python3 scripts/host_checks.py --repo <repo> --dry-run` が JSON を出す。`scripts/deploy_app.sh --check` が 0。`scripts/prod_pause.sh --dry-run -- true` が停止の計画を出す。

### 戻し方
コミットを revert し、`install_orbstack_watchdog_launchagent.sh` を再実行する。自動起動だけ止めるなら UI の watchdog の切替を無効にする。

### 構造的に解決する項目
HO-02 (空き容量の監視)、HO-03、HO-04、HO-06 (鮮度の監視)、HO-09、HO-12 (印の監視)、HO-13、HO-14、HO-15、HO-16。

---

## M5 外部バックアップと復元の訓練の仕様

目的: この Mac の内蔵ディスクが壊れても、DB・設定・正解データ・常駐モデルが戻ること。

本節のスクリプトが `psql` を呼ぶときは `PGOPTIONS='-c statement_timeout=60s'` を付ける (`pg_dump`・`pg_restore` には付けない)。

### 構成
| ファイル | 役割 |
|---|---|
| `scripts/backup_loop.sh` (変更) | 検証してから世代を消す。結果を JSON にする |
| `scripts/offsite_backup.sh` (新) | 外部への写し |
| `scripts/restore_db.sh` (書き直し) | 安全な復元 |
| `scripts/restore_rehearsal.sh` (新) | 使い捨てコンテナでの月次の訓練 |
| `scripts/install_offsite_backup_launchagent.sh` (新) | `io.kuebiko.offsite-backup` と `io.kuebiko.restore-rehearsal` |
| `<home>/.config/kuebiko/offsite.conf` | `DEST=` `AGE_RECIPIENT=` `KEEP_DAILY=7` `KEEP_WEEKLY=4` `TM_REQUIRED=1`。source せず行で読む |

### backup_loop.sh
1. 起動時、最新の dump が 24 時間以内なら次の時刻まで眠る。古ければすぐ取る。
2. 次の時刻は 18:00 UTC (日本時間 3:00) に固定する: `now=$(date -u +%s); t=$((now - now % 86400 + 64800)); [ "$t" -le "$now" ] && t=$((t + 86400))` (HO-08)。
3. `umask 077`。`pg_dump -Fc -f kuebiko_<UTC>.dump.part`。
4. 検証: 終了 0、`pg_restore -l` が 0、`TABLE DATA` の行数 ≥ `psql -At -c "select count(*) from information_schema.tables where table_schema='public' and table_type='BASE TABLE'"`、サイズ ≥ 直前の dump の 50% (直前が無ければ省く)。
5. 合格: `.part` を `.dump` に rename。`last_ok.json`:
```json
{"ts_epoch":0,"file":"","bytes":0,"sha256":"","table_data":0,"tables":0,"rows":{"articles":0,"article_entities":0,"app_config_versions":0}}
```
6. 不合格: `.bad` に rename。`last_fail.json` `{"ts_epoch":0,"reason":""}`。世代は消さない。1 時間後にやり直す。
7. 世代: 合格の後だけ。新しい順に 7 個は年齢に関係なく残す。8 個目以降で 14 日を超えたものを消す。`.bad` は 2 個残す。

### offsite_backup.sh
```
offsite_backup.sh [--dry-run] [--force] [--weekly] [--models] [--conf PATH]
```
冒頭 `export TZ=Asia/Tokyo`、`set -uo pipefail`、`umask 077`。bash 3.2。
終了コード: 0 (対象なしも 0) / 2 設定 / 3 新しい dump が無い / 4 検証の失敗 / 5 保存先が使えない / 6 暗号化の失敗 / 7 ロック。

手順:
1. 設定を読む。`DEST` が `<home>/git` の下か `<repo>` の下なら 2。
2. ロック (`deploy_lock.sh`、`data/offsite_backup.lock`、pattern `offsite_backup.sh`)。
3. `last_ok.json` の `file` が前回の成功と同じで `--force` が無ければ 0。`ts_epoch` が 54 時間より古ければ 3。
4. `DEST` が書けること、空きが dump の 3 倍以上。違えば 5。`TM_REQUIRED=1` なら `tmutil isexcluded "$DEST"` が `[Included]` でなければ 5。
5. 元の dump の sha256 が `last_ok.json` と一致。違えば 4。
6. `DEST/daily/<YYYYmmdd>.tmp/` に作る:
   - `db.dump.age` = `age -r "$AGE_RECIPIENT" -o ... <dump>`
   - `secrets.tar.age` = 次のパスの tar を age へパイプ (平文をディスクに置かない): `.env`、`CLAUDE.local.md`、`prompts/_persona_local.j2`、`config/local/`、`data/mobile_tunnel/.mobile_tunnel_*`、`data/playwright/state.json`
   - `small.tar.age` = `data/*_seen.json`、`data/backups/eval_assets_*.tar.gz` の最新 1 個、`data/mlx/jp_org_gazetteer_v1.json`、`<home>/Library/LaunchAgents/com.cti.*.plist`、`io.kuebiko.*.plist`
   - 無いパスは飛ばして `manifest.json` の `missing` に入れる。
7. 検証: 各 `.age` が 0 バイトでない。先頭行が `age-encryption.org/v1`。`db.dump.age` のサイズ ≥ dump のサイズ。
8. `manifest.json` (各ファイルの sha256・サイズ、元の dump の名前と sha256、git の HEAD、常駐モデル名)。`.tmp` を rename。
9. 週次 (`--weekly`、または `weekly/` の最新が 7 日より古い): `DEST/weekly/<YYYY-Www>/data.tar.gz.age` = `data/eval/` と `data/mlx/` (除外: `adapters/` `base-*/` `venv/` `llama.cpp/`) と `data/cloud-merged/Modelfile.*`。約 17 GB (圧縮前。mlx の残り 13.5 GB と eval 3.4 GB)。
10. モデル (`--models`、または常駐 2 本の manifest が前回と違う): `ollama` の常駐 2 本と埋め込みの manifest が指す blob だけを `DEST/models/blobs/` に写す (同名があれば飛ばす)。manifest は `DEST/models/manifests/` `manifests-v2/` に同じ相対パスで写す (symlink は symlink のまま `cp -R`)。写した後に各 blob の sha256 がファイル名と一致することを確かめる。約 55 GB。モデル名は `src/tools/model_registry.py` の `RESIDENT_SLOTS` の行を grep で読み、埋め込みは `snowflake-arctic-embed2`。重みは秘密ではないので暗号化しない (保存先がクラウドなら `--models` を使わない)。
11. 世代: daily は 7、weekly は 4。`DEST/daily` `DEST/weekly` の下の、名前が日付の形のディレクトリだけを消す。
12. `data/offsite_backup_ok.json` `{"ts_epoch":0,"source_file":"","source_sha256":"","dest_free_gb":0,"tm_latest_epoch":null}`。`tm_latest_epoch` は `tmutil latestbackup` の名前から取る (失敗は null)。失敗時は `data/offsite_backup_fail.json` に終了コードと理由。

LaunchAgent `io.kuebiko.offsite-backup`: `StartCalendarInterval={Minute:20}` (毎時)。同じ dump なら何もしないので時刻の指定は要らない。
訓練は `{Minute:25}` で、日本時間 2〜5 時、かつ `rehearsal_ok.json` が 28 日より古いときだけ実行する。

### 暗号化と鍵 (利用者の判断)
推奨: `age` (`brew install age`。今は未導入)。公開鍵だけを `offsite.conf` に置く。秘密鍵はパスワード管理ツールと紙に置き、この Mac には置かない。
他の案: openssl の共通鍵 (鍵がホストに要る。非推奨)。暗号化なしで TM の暗号化に任せる (手順 6 が tar のコピーになる。保存先が TM 以外になった瞬間に平文が出る)。

### 保存先 (利用者の判断)
推奨: `<home>/Backups/kuebiko`。Time Machine が NAS へ運ぶ。追加の機器が要らない。弱点は、Mac が NAS に届かない間は外へ出ないこと (`tm_latest_epoch` を M3 が見られる)。
他の案: 外付け USB か NAS のマウント点 (`TM_REQUIRED=0`。同じ場所にあれば災害に弱い)。クラウド (`--models` なし)。

### Time Machine の除外 (利用者の判断)
推奨: `<home>/git` の除外は変えない。必要なものは `<home>/Backups` で運ぶ。
他の案: 除外を `data/mlx` `data/cloud-*` `.claude/worktrees` に絞る。作業ツリー全体が TM に入るが、稼働中の dump と大量の小ファイルが入り、除外の一覧の維持が要る。

### 応急処置 (利用者、1 行。2026-12-27 に利用者が先送り)
```bash
cp "$(ls -t <repo>/data/backups/kuebiko_*.dump | head -1)" <外部の保存先>/
```
`<外部の保存先>` は USB か NAS。平文なので自分の管理下の場所だけにする。

### restore_db.sh の書き直し
`restore_db.sh <file.dump|file.dump.age> [--yes] [--no-safety-dump]`。age の場合は `AGE_IDENTITY=<鍵ファイル>` が要る。
終了コード: 0 / 2 引数・ファイル / 3 検証 / 4 安全 dump の失敗 / 5 復元の失敗 (元の DB は無傷) / 6 切替の失敗 / 7 起動の確認の失敗。
1. ファイルを確かめる。`.age` は `mktemp` に復号し `trap` で消す。
2. `docker exec -i postgres pg_restore -l < file` が 0。
3. 確認の入力 (`yes`)。
4. 印を `mode=container`、120 分。
5. `docker compose stop kuebiko readonly backup` (人が実行する復元の手順。エージェントは使わない)。
6. 安全 dump: `docker exec postgres pg_dump -U kuebiko -Fc kuebiko > data/backups/pre_restore_<UTC>.dump`。`pg_restore -l` で確認。`--no-safety-dump` は DB が壊れているときだけ。
7. `dropdb --if-exists kuebiko_restore` → `createdb -O kuebiko kuebiko_restore`。
8. `pg_restore -U kuebiko -d kuebiko_restore --no-owner --no-acl --single-transaction --exit-on-error`。所有者 `cti` の表は `--no-owner` で `kuebiko` になる。
9. 照合: 表の数 = TOC の TABLE DATA の数。`articles` と `app_config_versions` の行数 > 0。
10. `-d postgres` で: 対象 DB の接続を `pg_terminate_backend` → `ALTER DATABASE kuebiko RENAME TO kuebiko_old_<日付>` → `ALTER DATABASE kuebiko_restore RENAME TO kuebiko`。
11. `docker compose up -d kuebiko readonly backup`。healthy を待つ。印を消す。
12. 戻し方 (名前を戻す 2 文) と、古い DB を消すコマンドを表示する。自動では消さない。

### restore_rehearsal.sh
終了コード: 0 合格 / 2 環境 / 3 対象なし / 4 復元の失敗 / 5 照合の失敗。
1. 対象は `data/backups` の最新の `kuebiko_*.dump`。その sha256 を記録し、`offsite_backup_ok.json` の `source_sha256` と一致するかも記録する。
2. `docker run -d --rm --name kuebiko-restore-rehearsal --memory 2g -e POSTGRES_USER=kuebiko -e POSTGRES_DB=kuebiko -e POSTGRES_PASSWORD=<乱数> postgres:16-alpine`。ポートは公開しない。`trap 'docker rm -f -v kuebiko-restore-rehearsal'`。
3. `pg_isready` を 60 秒まで待つ。
4. `pg_restore --no-owner --no-acl --single-transaction --exit-on-error`。
5. 合格の条件 (全部):
   - 表の数 = TOC の TABLE DATA の数
   - `last_ok.json` の `rows` があれば、各表の行数が記録の 95〜105%
   - `select count(*) from app_config_versions where config_key='model_tiers'` > 0
   - `select max(created_at) from articles` が dump の時刻の 24 時間前より新しい
6. `data/backups/rehearsal_ok.json` `{"ts_epoch":0,"file":"","sha256":"","tables":0,"duration_s":0}`。不合格は `rehearsal_fail.json`。
秘密鍵がホストに無いので、訓練は暗号化前の同じ内容を使う。暗号の復号の確認は利用者が 3 か月に 1 回、別の端末で行う (runbook の 2 と 4)。

### 「内蔵ディスクが壊れた」手順 (docs/deployment.md に新しい節)
1. 新しい Mac に OrbStack、Ollama、uv、git、age を入れる。OrbStack のメモリを 16 GB、ログイン時起動を有効にする。
2. TM か外部の保存先から `Backups/kuebiko` を取り出す。秘密鍵をパスワード管理ツールから取り出す。
3. `git clone` を同じ場所にする。`manifest.json` の HEAD を確かめる。
4. `age -d -i <鍵> secrets.tar.age | tar -x -C <repo>`。`small.tar.age` も同じ。
5. モデル: `DEST/models` を `<home>/.ollama/models` へ写す。`ollama list` で常駐 2 本と埋め込みを確かめる。無ければ週次の Modelfile と学習の成果から作り直す。
6. `scripts/install_ollama_env_launchagent.sh`。
7. `docker compose up -d postgres` だけを起動する (アプリを先に起動すると空の DB に初期値が入る)。
8. `scripts/restore_db.sh <復号した dump> --no-safety-dump`。
9. 週次の `data.tar.gz.age` を復号して展開する。
10. `scripts/deploy_app.sh --ignore-window`。
11. 全ての `scripts/install_*_launchagent.sh` を実行する。
12. Grok の再ログイン、Cloudflare の tunnel と Access の確認、Claude の token の確認。
13. `scripts/deploy_app.sh --check`、`scripts/restore_rehearsal.sh`、`scripts/offsite_backup.sh --force` が 0。

### 移行の順
1. `fix: verify dumps before rotating` (backup_loop.sh。反映は `deploy_app.sh --with-backup`。束 1-2 では M4 の読み替えの手の命令)
2. `feat: add off-host backup script and agent`
3. `feat: add monthly restore rehearsal`
4. `fix: restore into a new database and swap`
5. `docs: add disk loss runbook` (deployment.md §6 の「履歴は SQLite」も PostgreSQL に直す)

### テスト
- `tests/unit/test_backup_loop.py::test_bad_dump_keeps_old_generations` / `::test_rotation_keeps_seven_newest` / `::test_next_run_is_18utc` (偽の pg_dump・pg_restore)
- `tests/unit/test_offsite_backup.py::test_refuses_destination_inside_repo` / `::test_no_plaintext_written_to_destination` / `::test_prunes_only_dated_dirs` / `::test_copies_only_resident_model_blobs`
- `tests/unit/test_restore_scripts.py::test_restore_failure_leaves_original_db_name` / `::test_rehearsal_fails_on_row_shortfall` (偽の docker)

確認: `offsite_backup.sh --dry-run` が対象を出す。実行後に `DEST/daily/<日付>/manifest.json` がある。`restore_rehearsal.sh` が 0 で `rehearsal_ok.json` ができる。
戻し方: 2 つの LaunchAgent を `--uninstall`。保存先は残してよい。スクリプトは revert。
構造的に解決する項目: HO-01、HO-06、HO-07、HO-08。

---

## HO-01 DB の控えが DB と同じディスクにしかない
- 重大度・規模: HIGH・M　依存: M5
- 現状: TM の SkipPaths が `<home>/git`。`data/backups`・`.env`・正解データが除外 (12-27 確認)。`scripts/backup_local_files.sh` は手動で DB を含まない。
- 原因: 除外のフォルダに控えを置いた。控えの置き場所を確かめる点検が無い。
- 変更:
  1. M5 の offsite_backup.sh と LaunchAgent。
  2. `scripts/backup_local_files.sh` を削除する (対象は M5 の `secrets.tar.age` に含まれる。`grep -rn backup_local_files` で参照を消す)。
  3. `AGENTS.md` §7 の「volume 削除/disk 障害は防げないため別 backup が必須」に「外部の写しは scripts/offsite_backup.sh」を足す。
- データの移行: なし
- テスト: M5 の `test_offsite_backup.py`
- 確認: `cat data/offsite_backup_ok.json` の時刻が新しい。`tmutil isexcluded <DEST>` が `[Included]`。
- 戻し方: agent を `--uninstall`。
- 完了の条件: 外部に 2 日分あり、訓練が 1 回合格し、利用者が別端末で 1 回復号できた。
- 利用者の判断: 保存先・鍵・TM の除外 (M5 の推奨を採用)。手での応急の写し (M5) は先送り。
- コミット: `feat: add off-host backup script and agent` / `chore: remove manual local-file backup script`

## HO-02 ディスクが 2027 年 1 月下旬から 3 月中旬に尽きる
- 重大度・規模: HIGH・M　依存: M4
- 現状 (12-27 にボリューム全体を走査): 使用 1,737 GB、空き 219 GB (89%)。走査で読めたのは 1,416 GB。残り約 321 GB は権限で読めない場所 (OrbStack の VM ディスク、写真ライブラリ、ゴミ箱、コンテナ) とスナップショット 4 個。`docker system df` は images 135・build cache 48・volumes 11・containers 2 GB。
  - Ollama 395.5 GB、`<repo>/data/mlx` 161.8 (adapters 132.9、base 14.2)、`data/cloud-runs` 85.0、`data/cloud-base-hf` 51.6、`data/backups` 14.4、`data/eval` 3.4、作業ツリー 10.5、uv cache 28.0、huggingface cache 27.5、`<home>/.claude` 34.1 (bridge の記録 16.6、作業の一時領域 16.2)。
  - リポジトリに関係しない個人のファイルと OS・アプリが残り (走査の約半分弱)。増えていない。
  - 増加 (残っているファイルの作成時刻、直近 13 週の各週 GB): 177, 41, 10, 9, 8, 20, 119, 6, 7, 47, 6, 78, 169。
  - 尽きる日: 直近 4 週の平均 (59 GB/週) で 1/22、12 週の平均 (44 GB/週) で 1/31、13 週の中央値 (20 GB/週) で 3/14。削除済みのファイルと OrbStack の増加は含まない。
- 原因: モデル・学習の成果・イメージに保持の規則が無い。監視も無い。
- 第 2 回からの訂正: コンテナ内の `disk_watch.py` はやめる。ホストの `host_checks.py` が測る。コード既定の受け皿は `RESIDENT_SLOTS` (s27det28c / n21b_sft) なので、s24ci65 と n19 は参照されない (AGENTS.md §2 の記述が古い)。
- 変更:
  1. M4 の `disk` 点検。空き 150 GB 未満で `host.disk_low` warn、80 GB 未満で critical と通知。
  2. `scripts/deploy_app.sh` の `pre-*` タグの保持 10。
  3. `AGENTS.md` §2 の切替手順 9 を「戻し先より古いモデルは `ollama rm` する (必須)」にする。
  4. 次の片付けを 1 回行う。自動化しない。
- データの移行 (片付け。上から順。各段の後に `df -h /System/Volumes/Data` で確かめる):

| # | 対象 | 目安 | 戻し方 | 承認 |
|---|---|---|---|---|
| 1 | `docker builder prune --filter until=168h` | 36 GB | 次のビルドで作り直る | 要 (束 0-7。危険は小) |
| 2 | `kuebiko:pre-*` を新しい 10 個にする (`docker image rm`。現在 72 タグ)（12-27 再計算） | 最大約 100 GB (回収可能 121 GB の内数) | git の過去の版から再ビルド | 要 (束 0-7) |
| 2b | `uv cache prune` | 最大 28 GB | 次の `uv sync` で再取得 | 要 (束 0-7) |
| 3 | `<home>/.ollama/logs/server-[0-9].log` | 0.8 GB | 戻せない (ログ) | 要 (束 0-7) |
| 4 | 7 月の `cti_briefing_*.dump` 15 個と `pre_purge_20260914` | 2.7 GB | 先に USB へ移す | 要 |
| 5 | 使っていないモデル `kuebiko-sft:{s23i,s24ci65,i58,n19,n20,n20r,n21a11,n21b_v2}` を `ollama rm` (最後の読み込みは 11-15〜12-26、i58 は記録なし) | 約 134 GB | 先に M5 と同じ方法で manifest と blob を USB へ写す | 要 |
| 6 | `gpt-oss:120b` 65.4・`Swallow-8B` 16.1・`nomic` 1.0・`embeddinggemma` 0.6 (読み込みの記録は無いか 11-21 の 2〜10 回) | 約 83 GB | 再 pull | 要 |
| 6b | `gpt-oss:20b` 13.8・`granite` 0.6 は別プロジェクト (Noroshi) のコードが参照する。消さない | 0 | — | — |
| 7 | `data/mlx/adapters/` の mix*・o0*・n17*・s19*・s20・scale10 (adapters 全体 132.9 GB) | 約 110 GB | 先に USB へ移す (`mv`) | 要 |
| 8 | `data/cloud-base-hf` | 48 GB | 再ダウンロード | 要 |
| 9 | `data/cloud-runs/*/out` のうち s27det28c・n21b_sft・n20r・s26r 以外 | 約 50 GB | 先に USB へ移す | 要 |
| 10 | 停止中のコンテナ 3 個と dangling volume 96 個 | 約 7 GB | volume は戻せない。中身を確かめる | 要 |
| 11 | `<home>/.cache/huggingface` | 27.5 GB | 再ダウンロード | 要 |
| 12 | `<home>/.claude/jobs/*/tmp` (終わった作業の分) | 最大 16 GB | 戻せない | 要 |
| 13 | bridge の呼び出し記録 (HO-20 の後) | 16.6 GB (30 日で自動削除もされる) | 戻せない | 要 |

  残すモデル: `s27det28c` `n21b_sft` `n20rd` `s26r` `gemma4:26b` (dialog の受け皿。Noroshi も参照) `snowflake-arctic-embed2` `kuebiko-sft:26b` (登録簿の期限 2027-02-15 まで。最後の呼び出し 11-17)。`config/models/probe_thresholds.json` と登録簿に s23i・s24ci65 の名前が残るが、現行の割当 (model_tiers 版 62) には無い。blob は手で消さない (過去に manifests-v2 の取り違えの事故がある)。
- テスト: `test_host_checks.py::test_disk_and_backup_thresholds`、`test_deploy_app_sh.py::test_retention_keeps_ten_pre_tags`
- 確認: 1〜3 の後に空きが 300 GB 以上。`ollama list` に残すモデルがある。`check_model_end_state.py` が 0。
- 戻し方: 表の「戻し方」。
- 完了の条件: 空き 400 GB 以上。監視が動いている。
- 利用者の判断: 表の 4〜13 の行 (1〜3 は実行の承認だけ)。推奨は 4・5・7・9 を USB へ移してから消す。承認しない場合に空くのは約 170 GB (1〜3) に留まり、合計の空き約 390 GB は週 20〜59 GB の増加で 7〜20 週で尽きる。
- コミット: `docs: require removing retired models on switch`

## HO-03 本番が止まったまま気付かない
- 重大度・規模: HIGH・M　依存: M4、JB-01/02
- 現状: 12-25/26 に 10.7 時間と 12.5 時間の停止。監視は docker の応答だけを見る (`scripts/orbstack_watchdog.sh`)。
  - 別の開発ツールの操作記録で確定した。停止は 12-25 19:35:01 と 12-26 10:29:17 の `docker stop kuebiko`。起動の指示は 12-26 00:35 と 22:33。
  - 00:35 の 1 回目は sandbox の失敗で終了 1。2 回目は sandbox を外す指定 (`BypassSandbox`) で、利用者の承認を待ち、実行は 06:02:50。復帰を操作者の次の命令に頼ると、承認待ちでも止まり続ける。
  - 12-09 の 88 分の欠けは停止ではない (runs と llm_usage がある)。
  - 欠けの影響の推定: 停止の時間帯に公開された記事の取込は 75 件と 54 件。前の 4 週の同じ時間帯は 117〜245 件と 47〜108 件。平均との差は約 100 件と約 20 件 (n=4、幅は大きい)。
- 原因: GPU の評価のためにコンテナを止めた。期限も印も戻す仕組みも無い。
- 第 2 回からの訂正: コンテナを止める wrapper ではなく、ジョブの一時停止にする。
- 停止の決まり: 窓を開く前にジョブ表 (`/api/v1/jobs` の next_run_at) を確かめ、止めない重いジョブ (朝夕のブリーフ、深夜のバッチ、週次) が窓に入らないこと。`prod_pause.sh` は期限と独立した戻しを持つ。それができるまでは `pstop.py` (`--hard-stop` と別プロセスの戻しの時計) だけを使い、`docker stop` はしない (`verification.md` 3.2)。
- 変更:
  1. M4 の prod_pause.sh と pause_jobs.py。
  2. M4 の host_checks.py (停止の通知と 30 分後の自動起動)。
  3. AGENTS.md の規則 (JB-01 と共通の 1 か所)。
- データの移行: なし
- テスト: M4 の `test_prod_pause_sh.py`、`test_host_checks.py`
- 確認: `--dry-run` の点検で全項目が ok。承認を得て `prod_pause.sh --max-minutes 10 -- sleep 60` を実行し、後でジョブが全部 enabled に戻る。
- 戻し方: revert と再導入。自動起動は UI で無効。
- 完了の条件: 上の実地の 1 回と、監視の通知の 1 回の確認。
- 利用者の判断: 自動起動をするか。推奨はする (30 分後)。しない場合は `AUTOSTART` の処理を通知だけにする。一時停止の上限は 4 時間を推奨。
- コミット: M4 の 1・3・4・8

## HO-04 ホストの外から死活を見ていない
- 重大度・規模: MEDIUM・S　依存: M4
- 現状: 通知は全てホストから出る。FileVault のため再起動後は手動ログインまで何も動かない。Ollama は落ちても誰も起動しない。
- 原因: アプリが自分の不在を報告できる前提。
- 第 2 回からの訂正: ping はアプリの毎時保守ではなく監視から送る。アプリの状態も条件に入る。
- 変更:
  1. host_checks.py の ping (`HEALTH_PING_URL`) と Ollama の再起動。
  2. `.env.example` に `HEALTH_PING_URL=` と 1 行の説明。
  3. `docs/deployment.md` §8: 「OS の更新や停電の後はログインする」。`pmset repeat wake` の案内は、AC 接続では不要と直す。
- データの移行: なし
- テスト: `test_host_checks.py::test_ping_only_when_app_and_collect_ok`
- 確認: 外部の監視の画面で 1 時間ごとの受信。
- 戻し方: URL を消す。
- 完了の条件: ping が 24 時間続き、止めたときの警告の設定 (猶予 3 時間) がある。
- 利用者の判断: 外部の監視サービスを使うか。推奨は使う (送る情報は無い)。使わない場合、ホスト全体の停止は人が気付くまで分からない。
- コミット: `feat: add external dead-man ping to host checks`

## HO-05 claude-bridge が .env を読めないまま「稼働」と出る
- 重大度・規模: HIGH・M　依存: M4 (deploy_app)、M1
- 現状: `claude-bridge` の `/app/.env` が無い (12-25 から)。bridge の `/health` は `token_set:false`。コンテナに保存済みのログインも無い (`.credentials.json` はどこにも無く、`.claude.json` に `oauthAccount` が無い)。つまり今は認証の手段が無く、claudecode の呼び出しは失敗して受け皿 (`gemma4:26b`) に落ちる。llm_usage の最後の haiku の成功は 10-16 で、切れてから呼ばれていない。`src/ui/services/health.py:_check_claude_code_bridge` (l.189) は `ok` だけを見る。`scripts/claude_code_bridge.py:resolve_oauth_token` (l.104) は失敗すると環境変数へ落ちる。
- 原因: 1 ファイルの bind mount。`env_editor.update_env` の置き換えで inode が変わる。
- 変更:
  1. 新 `src/tools/claude_token_file.py`: `sync_token_file(token: str, path: Path = Path("data/claude-bridge/oauth_token")) -> None`。親を作り、一時ファイル (0600) を `os.replace`。空文字なら空のファイルを書く。
  2. `src/ui/services/env_editor.py:update_env` — `updates` に `CLAUDE_CODE_OAUTH_TOKEN` があれば、書き込みの成功後に `sync_token_file` を呼ぶ。同期の失敗は `EnvEditError`。
  3. `src/ui/app.py:lifespan` — full instance だけ、起動時に `.env` の `CLAUDE_CODE_OAUTH_TOKEN` の行 (env_editor の読み取りを使う。M1 の `secret()` は呼べる module が限られるので使わない) の値で `sync_token_file` を呼ぶ。失敗は warning。
  4. `scripts/claude_code_bridge.py:resolve_oauth_token` — 環境変数 `BRIDGE_TOKEN_FILE` があれば、そのファイルを読む。内容があれば返す。空なら `""`。読めなければ `_TOKEN_ERROR["reason"]` を入れて `""`。`BRIDGE_TOKEN_FILE` が無ければ今の `BRIDGE_ENV_FILE` の経路 (ホスト版の bridge 用)。
  5. 同 `health` (l.346〜) — `auth` に `token_file_error` を足す。`ok` は変えない。
  6. `health.py:_check_claude_code_bridge` — `auth.env_file_error` か `auth.token_file_error` がある、または app 側に token があるのに `token_set` が false なら `status="warning"`、detail は `"{ref}: 橋渡し側が認証の token を読めません"`。あわせて M3 の `bridge.token_unavailable` を出す。
  7. `docker-compose.yml` の claude-bridge: volumes から `./.env:/app/.env:ro` を消す。environment の `BRIDGE_ENV_FILE=/app/.env` を `BRIDGE_TOKEN_FILE=/data/oauth_token` に変える。`/data` のディレクトリ mount は今のまま。
  8. 再作成 (承認の後): `scripts/deploy_app.sh --with-bridge`。先に直すだけなら `docker compose up -d --force-recreate claude-bridge` (今日できる応急処置)。
- データの移行: なし (起動時の同期が作る)
- テスト:
  - `tests/unit/test_claude_token_file.py::test_replace_is_visible_and_0600`
  - `tests/unit/test_claude_bridge.py::test_token_file_takes_precedence_over_env_file` (既存のファイル名が違えばそこに足す)
  - `tests/unit/test_health_tier_checks.py::test_bridge_warns_when_token_unreadable`
  - `tests/unit/test_env_editor.py::test_update_token_syncs_file`
- 確認: `docker exec claude-bridge ls -l /data/oauth_token` が 0600。bridge の `/health` の `token_set` が true。health-status の `llm_dialog` が ok。`docker inspect claude-bridge` の Mounts に `.env` が無い。
- 戻し方: compose と 4 を revert して再作成。
- 完了の条件: UI で token を保存し直した後、再作成なしで `token_set` が true。
- 利用者の判断: なし (再作成は本番の操作として承認)。CLI の独自ログインは無いので、token が要る。
- コミット: `fix: warn when bridge cannot read its token` / `fix: pass bridge token through a directory mount`

## HO-06 控えを誰も確かめていない
- 重大度・規模: MEDIUM・S　依存: M5
- 現状: `scripts/backup_loop.sh` は終了コードだけを見て 14 日で消す。`data/backups` を読むコードは無い。
- 原因: 作りっぱなしの補助コンテナ。
- 変更: M5 の backup_loop.sh、restore_rehearsal.sh。M4 の `backup` 点検と所見。
- データの移行: なし
- テスト: `test_backup_loop.py`、`test_restore_scripts.py::test_rehearsal_fails_on_row_shortfall`
- 確認: `cat data/backups/last_ok.json`。`docker logs backup` に検証の結果。
- 戻し方: revert して `deploy_app.sh --with-backup` (束 1-2 では M4 の読み替えの手の命令)。
- 完了の条件: `last_ok.json` が 2 日続けて更新され、訓練が 1 回合格。
- 利用者の判断: なし
- コミット: M5 の 1・3

## HO-07 restore_db.sh が危ない
- 重大度・規模: MEDIUM・S　依存: HO-06
- 現状: 書き手を止めない。取引にしない。安全 dump が無い。
- 原因: 移行のときの一度きりの道具。訓練していない。
- 変更: M5 の「restore_db.sh の書き直し」の 1〜12。
- データの移行: なし
- テスト: `test_restore_scripts.py::test_restore_failure_leaves_original_db_name`
- 確認: 訓練が同じ pg_restore の指定で合格する。本番への復元は試さない。
- 戻し方: revert。
- 完了の条件: テストと訓練が通る。
- 利用者の判断: なし
- コミット: `fix: restore into a new database and swap`

## HO-08 古い名前の dump が残り、控えの時刻がずれる
- 重大度・規模: LOW・S　依存: M5
- 現状: `cti_briefing_*` 15 個 (2.5 GB)、`pre_purge` 1 個 (0.3 GB)。全 32 個の dump は `pg_restore -l` が通る (12-27)。時刻は 1 日 45 秒ずつ後ろへ。
- 原因: 名前の変更。`sleep 86400` の繰り返し。
- 変更: `scripts/backup_loop.sh` を 18:00 UTC 固定にする (M5 の手順 2)。古い dump は HO-02 の表の 4。
- データの移行: USB へ移して消す (承認後)。
- テスト: `test_backup_loop.py::test_next_run_is_18utc`
- 確認: `docker logs backup` の次の実行が 18:00Z。
- 戻し方: revert。
- 完了の条件: 2 日続けて 18:00Z 台。
- 利用者の判断: 7 月の dump を消すか。推奨は消す。残すなら 2.7 GB を使い続けるだけ。
- コミット: M5 の 1 に含める

## HO-09 Ollama の設定が再起動で消える
- 重大度・規模: MEDIUM・M　依存: M4
- 現状: 11-21 の起動から `OLLAMA_NUM_PARALLEL:0` (既定。実効は 1)。context は 262,144。30 日の最大は入力+出力で 42,544 token (llm_usage、12-27)。
- 原因: 画面の session だけの設定。確かめる点検が無い。
- 第 2 回からの訂正: `TIER_NUM_CTX` (`src/tools/model_tiers.py:323`) ではなく、サーバ側の `OLLAMA_CONTEXT_LENGTH` を使う。呼び手ごとに num_ctx が違うと再読み込みが起きるため。
- 変更:
  1. M4 の ollama_env.sh と導入スクリプト。`NUM_PARALLEL=1` は先に入れる。
  2. num_ctx の測定 (承認の後、`prod_pause.sh` の中で):
     a. 上の最大値を 30 日で取り直す (SQL: `SET statement_timeout='20s'; select max(input_tokens+coalesce(max_tokens,0)) from llm_usage where provider='ollama' and ts::timestamptz > now()-interval '30 days';`)。
     b. 最大値が 52,000 以下なら候補は 65536。超えるなら変更しない。
     c. 変更前に `curl -s 127.0.0.1:11434/api/ps` の `size` と `context_length` を常駐 2 本について記録。
     d. `OLLAMA_CONTEXT_LENGTH_EXPECTED=65536` を `.env` に入れて導入スクリプトを実行し、各モデルに短い生成を 1 回投げて `/api/ps` を再記録。
     e. `context_length` が 65536 で、2 本の合計が 10 GB 以上減れば採用。そうでなければ戻す。
     f. 翌日 `grep -c -i truncat <home>/.ollama/logs/server.log` が 0。
- データの移行: なし
- テスト: `tests/unit/test_host_checks.py::test_ollama_settings_parsed_from_server_config`
- 確認: 点検の `ollama_settings` が ok。再起動の後も ok。
- 戻し方: agent を `--uninstall`、`launchctl unsetenv` 2 つ、Ollama を再起動。
- 完了の条件: 再起動を 1 回挟んで値が保たれる。
- 利用者の判断: context を絞るか。推奨は測定の条件を満たせば 65536。同じ Ollama を使う別の仕組みにも効くので先に確認する。絞らない場合は NUM_PARALLEL だけ固定し、メモリは今のまま。
- コミット: `feat: pin ollama settings with launch agent`

## HO-10 公開側の readonly が data/ 全部を書き込み可能で持つ
- 重大度・規模: MEDIUM・M　依存: M4 (deploy_app)
- 現状: compose の readonly は `./data:/app/data:rw`。session の cookie、DB の控え、`.env` の写し 5 個が見える。
- 原因: full の mount の写し。SQLite 時代の理由。
- 変更:
  1. `docker-compose.yml` の readonly の volumes を次の 7 行にする: `./data/mobile_tunnel:/app/data/mobile_tunnel:ro`、`./data/host_watchdog:/app/data/host_watchdog:ro`、`./data/cti:/app/data/cti:ro`、`./data/cache:/app/data/cache:ro`、`./config:/app/config:ro`、`./prompts:/app/prompts:ro`、`./.env:/app/.env:ro`。
  2. `src/tools/kev_client.py` と `src/tools/nvd_client.py` の `_CACHE_PATH` を `data/cache/kev_cache.json` `data/cache/nvd_cache.json` にする。`scripts`・`tests` を `grep -rn "kev_cache\|nvd_cache"` して直す。
  3. `src/ui/app.py:lifespan` — `refresh_kev_catalog()` と `_maybe_vacuum(...)` を `if not READ_ONLY_FLAG:` の中へ入れる。
  4. `src/ui/api/grok_session.py:_state_summary` — `_STATE_PATH.parent` が無ければ `{"exists": False, "unavailable": True}`。
  5. `frontend/src/api/grok.ts` の `GrokSessionStatus.state` に `unavailable?: boolean`。`frontend/src/components/GrokSessionCard.tsx` と `GrokHubCard.tsx` は true のとき「この面では確認できません」を表示し、未取得の警告を出さない。
- データの移行: デプロイの前に `mkdir -p data/cache && cp -p data/kev_cache.json data/nvd_cache.json data/cache/`。`data/.env.bak_pre_*` 5 個は承認後に削除する。
- テスト:
  - `tests/unit/test_compose_hardening.py::test_readonly_mounts_are_read_only_and_allowlisted` (compose の yaml を読み、上の 7 行と一致)
  - `tests/unit/test_grok_session_api.py::test_reports_unavailable_without_state_dir`
  - `tests/unit/test_kev_client.py::test_cache_path_under_data_cache`
- 確認: `docker exec readonly ls /app/data` が `cache cti host_watchdog mobile_tunnel` だけ。8002 の公開の GET が 200。認証ありの画面 (情報フロー・ジョブ・設定) を 1 回開き、`docker logs readonly` に `PermissionError` `FileNotFoundError` が無い。
- 戻し方: compose を戻して再作成。
- 完了の条件: 上の確認と 24 時間の無エラー。
- 利用者の判断: `.env` の写しを消すか。推奨は消す。残す場合は `data/` の外へ移す。
- コミット: `refactor: move KEV and NVD caches under data/cache` / `fix: mount only needed data into readonly`

## HO-11 tunnel が書き込み可能な instance と同じ network にいる
- 重大度・規模: MEDIUM・S　依存: HO-10、HO-18 (network を分けても host 経由の到達は残る)
- 現状: 全サービスが default の network。公開先は Cloudflare の画面の 1 欄で決まる。
- 原因: compose の既定。
- 変更:
  1. `docker-compose.yml` の末尾に `networks: {edge: {}, core: {}}`。`tunnel` は `[edge]`、`readonly` は `[edge, core]`、`postgres` `backup` `kuebiko` `claude-bridge` は `[core]`。どちらも `internal: true` にしない (外向きの通信が要る)。
  2. `cloudflared/Dockerfile` に `RUN adduser -D -u 1001 cf` と `USER 1001`。`data/mobile_tunnel` に書けることを確かめる。
  3. 同ファイルの `CLOUDFLARED_VERSION` を `2026.12.2` にする (tunnel のログの警告が示す版、12-27)。
- データの移行: なし
- テスト: `test_compose_hardening.py::test_tunnel_shares_no_network_with_full_app_or_db`、`::test_tunnel_runs_as_non_root`
- 確認: `docker exec tunnel curl -s -m5 http://kuebiko:8000/api/health` が名前解決で失敗。`http://readonly:8000/api/health` は 200。公開のホスト名が 200。FULL_INSTANCE_URL の転送 (認証ありのジョブ即時実行) が通る。
- 戻し方: compose と Dockerfile を revert、`deploy_app.sh --with-tunnel`。
- 完了の条件: 上の確認。
- 利用者の判断: なし (tunnel の再作成は quick tunnel の URL を変える。named tunnel の確認の後に行う)。
- コミット: `fix: isolate tunnel on its own network` / `fix: run tunnel as non-root and update cloudflared`

## HO-12 配信の失敗が見えない
- 重大度・規模: MEDIUM・S　依存: M3、M4 (JB-21 はここを参照)
- 現状: `src/ui/services/site_freshness_watch.py` は build の `meta.json` だけを見る。`data/deploy_site_last_ok.json` は誰も読まない。
- 原因: 印を書いたが読み手を作らなかった。
- 変更:
  1. `scripts/deploy_site.sh` — l.125 と l.144 の `write_success_stamp` の後に、`data/deploy_site_last_ok.$SIDE.json` にも同じ内容を書く。`echo` の行頭に `$(date '+%F %T')` を付ける。`export TZ=Asia/Tokyo` が無ければ冒頭に足す。
  2. `site_freshness_watch.py` — `STAMP_STALE_HOURS = {"public": 3, "mirror": 7}`。`stamp_age_hours(data_dir: Path, side: str, now: datetime) -> float | None` を足す。行に「配信 public N h 前」を足し、超過は ⚠️。`data/deploy_site_last_ok.json` だけがある移行中は null とみなす。
  3. 同じ条件で M3 の `site.deploy_stale` を出す。
- データの移行: なし
- テスト: `tests/unit/test_site_freshness_watch.py::test_old_stamp_warns_even_with_fresh_meta`、`::test_stamp_is_checked_per_side`
- 確認: 次の配信の後に `ls data/deploy_site_last_ok.*.json` が 2 個。
- 戻し方: revert。
- 完了の条件: 両方の印が読まれ、heartbeat の行に出る。
- 利用者の判断: なし
- コミット: `fix: warn when site upload stops succeeding`

## HO-13 ホストのログが回らない
- 重大度・規模: LOW・S　依存: M4
- 現状: Ollama の server.log 712 MB。配信のログは無期限。
- 原因: 追記だけで規則が無い。
- 変更: host_checks.py の 1 日 1 回の切り詰め (M4)。Ollama の現行の `server.log` も対象にする (`lsof +fg` で追記モード `AP` を確認した。2026-12-27)。`ollama_settings` の点検が読む起動行は切り詰めで消えるので、行が無いときは前回の値を `checks.json` から引き継ぐ。`scripts/ollama_env.sh` はログイン時に `server-[2-9].log` を消す。
- データの移行: なし
- テスト: `test_host_checks.py::test_log_trim_keeps_inode`
- 確認: 翌日 `ls -l <home>/Library/Logs/kuebiko-*.log` が 20 MB 以下。
- 戻し方: revert。
- 完了の条件: 上の確認。
- 利用者の判断: なし
- コミット: `feat: trim host agent logs from host checks`

## HO-14 デプロイの時間帯が守られていない
- 重大度・規模: LOW・S　依存: M4
- 現状: 11-27 以降のイメージのビルド 50 件のうち 10 件が安全な分 (:16-:29、:35-:57) の外、3 件が夕方のブリーフの時間帯。デプロイで止まった run は 0 件 (停止で 1 件)。
- 原因: 手打ちの compose。
- 変更: M4 の deploy_app.sh。AGENTS.md §7 の手順をこれに置き換える。
- データの移行: なし
- テスト: `test_deploy_app_sh.py`
- 確認: `scripts/deploy_app.sh --check` が時間帯の外で 3。
- 戻し方: revert。手打ちは今も使える。
- 完了の条件: 次の 1 回のデプロイがこのスクリプトで成功。
- 利用者の判断: なし
- コミット: `feat: add deploy_app script`

## HO-15 コンテナのログがデプロイで消える
- 重大度・規模: LOW・S　依存: HO-14
- 現状: 再作成で json-file のログが消える。
- 原因: 保存の段が無い。
- 変更: deploy_app.sh の手順 7。restore_db.sh の手順 5 の前にも同じ保存をする。
- データの移行: なし
- テスト: `test_deploy_app_sh.py::test_captures_logs_before_up`
- 確認: `ls data/logs/deploy/` に gzip がある。
- 戻し方: revert。
- 完了の条件: 1 回のデプロイで保存できた。
- 利用者の判断: なし
- コミット: HO-14 に含める

## HO-16 watchdog の plist が導入スクリプトと違う。colima の残骸
- 重大度・規模: LOW・S　依存: M4
- 現状: 導入済みの plist は古い版 (ログの場所が違い `KUEBIKO_REPO` が無い)。監視は動いている。`homebrew.mxcl.colima.plist` は無い実行ファイルを指す。
- 原因: 導入し直していない。確かめる手段が無い。
- 変更: M4 の `--verify`。承認の後に導入スクリプトを再実行。`brew services stop colima` か plist の削除。
- データの移行: なし
- テスト: `tests/unit/test_watchdog_installer.py::test_verify_returns_1_on_difference` (HOME を一時ディレクトリにし、偽の launchctl)
- 確認: `scripts/install_orbstack_watchdog_launchagent.sh --verify; echo $?` が 0。
- 戻し方: 古い plist を退避しておき、戻して `launchctl bootstrap`。
- 完了の条件: `--verify` が 0。
- 利用者の判断: colima の plist を消すか。推奨は消す。
- コミット: `feat: add verify mode to watchdog installer`

## HO-17 小さな残り物
- 重大度・規模: LOW・S　依存: M4
- 現状: `data/data` は `data/` 自身への symlink。停止中のコンテナ 3、dangling volume 96。LaunchAgent は作業ツリーを直接実行。ホスト版の bridge (8010) は動いているが `docs/deployment.md` は置き換え済みと書く。認証は無く、全コンテナから `host.docker.internal:8010` で届く (HO-18)。
- 原因: 手作業の残り。
- 変更:
  1. (承認の後) `rm data/data` (symlink だけを消す。`-r` と末尾の `/` は付けない)。先に `test -L data/data`。
  2. コンテナと volume は HO-02 の表の 10。
  3. 作業ツリーの実行は変えない。`checkout` 点検で知らせる。
  4. `docs/deployment.md` に「ホスト版の bridge は AGENTS.md §14 の開発用として残す。アプリはコンテナ版を使う」と書く。
- データの移行: なし
- テスト: `test_host_checks.py::test_checkout_drift_warns_off_main`
- 確認: `test ! -e data/data && echo ok`。
- 戻し方: `ln -s . data/data` (戻す理由は無い)。
- 完了の条件: symlink が無い。文書が現状と一致。
- 利用者の判断: ホスト版の bridge を残すか。推奨は残す。止める場合は §14 の呼び出し先の記述も直す。
- コミット: `docs: describe host and sidecar bridge roles`

## HO-18 どのコンテナからも、ホストの 127.0.0.1 のサービスに届く
- 重大度・規模: MEDIUM・S　依存: HO-11
- 現状 (12-27 に GET だけで確認): `tunnel` `readonly` `claude-bridge` `backup` `postgres` `kuebiko` の 6 個すべてから、`host.docker.internal` の 8001 (書き込み可能な instance、認証なし)、11434 (Ollama)、8010 (ホスト版 bridge、認証なし)、8765 (別の用途の Python サーバ) が 200 を返す。`tunnel` からは 5433 (DB) の TCP もつながる。
- 原因: OrbStack は `host.docker.internal` でホストの loopback へ中継する。「127.0.0.1 だけに bind すれば外から届かない」という前提はコンテナには当てはまらない。full は Host ヘッダを確かめない。
- 影響: Cloudflare の ingress を 1 欄間違えて `host.docker.internal:8001` にすると書き込み画面が公開される。公開側のコンテナが乗っ取られると書き込みに届く。network の分離 (HO-11) では防げない。
- 変更:
  1. `src/ui/app.py:create_app` (middleware を足す l.789 の近く) — `READ_ONLY_FLAG` でないときだけ `app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(FULL_ALLOWED_HOSTS))`。定数 `FULL_ALLOWED_HOSTS = ("127.0.0.1", "localhost", "kuebiko", "testserver")`。`kuebiko` は readonly の転送 (`FULL_INSTANCE_URL`)、`testserver` は TestClient。
  2. 同じ判定をホスト版 bridge にも入れる (`app` はモジュールの先頭で作るので、`main()` の `--host` を読んだ後に middleware を足す。これでコンテナから `host.docker.internal:8010` は使えなくなる。app の接続先をホスト版へ戻す手順は使えない): `scripts/claude_code_bridge.py` で `--host` が 127.0.0.1 のときだけ `allowed_hosts=["127.0.0.1","localhost","testserver"]`。サイドカー (`--host 0.0.0.0`) は `["claude-bridge","127.0.0.1","localhost"]`。
  3. 8765 は別の用途なので利用者に知らせるだけ。
- データの移行: なし
- テスト: `tests/unit/test_trusted_hosts.py::test_full_rejects_docker_internal_host` (Host: `host.docker.internal` が 400) / `::test_full_accepts_proxy_host` / `::test_readonly_has_no_host_filter`
- 確認: `docker exec tunnel curl -s -o /dev/null -w '%{http_code}' http://host.docker.internal:8001/api/health` が 400。ホストの画面 (`http://127.0.0.1:8001`) と readonly のジョブ即時実行が今まで通り動く。
- 戻し方: revert して再デプロイ。
- 完了の条件: 上の確認。
- 利用者の判断: コンテナ内で任意の命令を実行できる攻撃者は Host を偽れる。そこまで防ぐには full の書き込みに共有の秘密のヘッダが要る (§9 の認証なしと衝突)。推奨は今は入れない。入れる場合は readonly の転送とホストのスクリプトがその値を送る必要がある。
- コミット: `fix: reject unexpected Host headers on the write instance`

## HO-19 本番の DB のパスワードが公開リポの既定値のまま
- 重大度・規模: MEDIUM・S　依存: M5 (控えを先に取る)
- 現状: `postgres` の `POSTGRES_PASSWORD` は `docker-compose.yml` の既定値と一致する (値を出さずに比較、12-27)。このリポは公開。DB は 127.0.0.1:5433 と compose の network に開いている。`pg_hba` は network 越しに scram-sha-256。
- 原因: compose の `:-` の既定値。`.env` に無くても黙って起動する。
- 影響: tunnel や readonly が乗っ取られた場合、DB 全体を読み書きできる。
- 変更:
  1. `docker-compose.yml` の `POSTGRES_PASSWORD` `PGPASSWORD` `DATABASE_URL` の 3 種の `:-…` を `${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}` にする。
  2. `scripts/setup.sh` — `.env` に `POSTGRES_PASSWORD` が無ければ `openssl rand -hex 24` を追記する (URL に使える文字だけ)。
- データの移行 (承認の後、安全な分):
  1. 新しい値を `.env` に `POSTGRES_PASSWORD=` で入れる (画面に出さない: `printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env`)。
  2. `docker exec -i postgres psql -U kuebiko -d kuebiko` に `SET statement_timeout='10s'; ALTER ROLE kuebiko PASSWORD '<値>';` を標準入力で渡す (`log_statement` は none)。
  3. すぐに `scripts/deploy_app.sh --with-backup` (束 1-2 ではまだ無いので、`docker compose up -d --force-recreate backup` と `docker compose up -d --build kuebiko readonly`。postgres も環境変数の変化で再作成される。volume は残る)。
  4. ホストの測定スクリプトは、実行時に `.env` の値を環境変数で渡す (今も `${POSTGRES_PASSWORD}` を参照している)。
- テスト: `tests/unit/test_compose_hardening.py::test_db_password_has_no_default`
- 確認: health が healthy。`docker logs backup` に認証の失敗が無い。古い値での接続が失敗する。
- 戻し方: `ALTER ROLE` で元の値に戻し、compose を revert。
- 完了の条件: 既定値の比較が「不一致」。
- 利用者の判断: 実施の時刻。推奨は M5 の控えの直後。しない場合は HO-18 が主な防御になる。
- コミット: `fix: require a database password instead of a public default`

## HO-20 bridge が呼び出しのたびに本文入りの記録を残す
- 重大度・規模: MEDIUM・S　依存: なし
- 現状 (12-27): ホストの `<home>/.claude/projects/*claude-bridge*` に記録 105,052 件、16.6 GB。直近 1 週で 8.3 GB。31 日より古いものは 0 件 (CLI の自動削除)。`<home>/.claude` は Time Machine の対象なので NAS へ写る。サイドカーの volume にも 12,606 件、0.85 GB。`scripts/claude_code_bridge.py` の引数 (l.434-445) に保存を止める指定が無い。
- 原因: `claude -p` は既定で会話を保存する。
- 影響: 記事の本文と教師データの入力が、意図していない場所に残る。ディスクを使う。
- 変更:
  1. `scripts/claude_code_bridge.py:174` の `CLI_ISOLATION_ARGS` を `["--strict-mcp-config", "--no-session-persistence"]` にする (ホストとサイドカーの CLI の `--help` にこの指定があることを確認した)。
  2. 反映: ホスト版は LaunchAgent の再起動、サイドカーは `deploy_app.sh --with-bridge`。
- データの移行: 既存の記録の削除は利用者の承認の後 (`*claude-bridge*` の 2 ディレクトリと `data/claude-bridge/claude-home/.claude/projects`)。
- テスト: `tests/unit/test_claude_bridge.py::test_cli_args_disable_session_persistence` (既存のテストファイル名が違えばそこに足す)
- 確認: 反映後の 1 日で新しい `.jsonl` が増えない。bridge の応答は成功する。
- 戻し方: 指定を外す。
- 完了の条件: 上の確認。
- 利用者の判断: 記録を調査に使うか。推奨は使わない (usage の記録は別にある)。使う場合は `<home>/.claude/settings.json` の `cleanupPeriodDays` を短くするだけにする。
- コミット: `fix: stop persisting bridge CLI sessions`

---

## 利用者の判断の一覧
2026-12-27、すべて推奨を採用した (04_decisions.md §1)。各項目の「利用者の判断」の欄は採用の理由として読む。デプロイ・DB の書き込み・ホストの変更の承認は実行のときに別に取る。

1. 外部の保存先 (推奨: `<home>/Backups/kuebiko` → Time Machine)
2. 暗号化と鍵 (推奨: age。秘密鍵は Mac の外)
3. Time Machine の除外 (推奨: 変えない)
4. 自動起動 (推奨: 30 分後にする。一時停止の上限 4 時間)
5. 外部の死活監視 (推奨: 使う)
6. 片付けの承認 (HO-02 の表の 4〜13)（12-27 再計算）
7. context を 65536 にするか (推奨: 測定の条件を満たせば)
8. `.env` の写しの削除 (推奨: 消す)
9. colima の plist の削除 (推奨: 消す)
10. ホスト版 bridge (推奨: 残す)
11. 書き込み側に共有の秘密を足すか (HO-18。推奨: 今は足さない)
12. DB のパスワードの変更の実施 (HO-19。推奨: 控えの直後)
13. bridge の記録の削除 (HO-20。推奨: 消す)

## 実装の深さに達していないもの
- M3 の登録先と health-status の欄は jobs の設計が正。一時停止の API は作らない (印と `POST /api/v1/jobs/{id}/toggle` で行う)。欄がまだ無い間は `/api/v1/jobs` で代える。
- `check_flags.py` の中身は flags の設計が持つ。
- コンテナ内の非 root の tunnel が `data/mobile_tunnel` に書けるかは、実機で確かめる必要がある。
- age の導入、訓練、readonly の mount の変更は実行していない (読み取りだけの作業のため)。

## 作業の順
印: [配]=本番のデプロイか再作成、[DB]=DB への書き込み、[承]=旗・設定の承認、[ホ]=ホストの変更。どの印も実行の前に利用者の承認を取る。束の順は [05_worklist.md](../05_worklist.md) (03_procedure.md と一致) が正で、下は本書の中の依存の順。

1. M5 の応急処置 (dump を 1 回写す、束 0-1) — 利用者が 2026-12-27 に先送りした。後の作業の前提にしない。[ホ][承]
2. HO-02 の片付け 1〜3 — 承認が軽く、時間を稼げる。[ホ]
3. HO-05 の再作成 (応急) — 2 日以上の認証切れ。[配]
4. HO-20 — 小さく、記録の増加がすぐ止まる。[配][ホ]
5. HO-18 — 次のデプロイに載せる。HO-11 より先。[配]
6. M5 の backup_loop (HO-06, HO-08) — 外へ写す元を確かにする。[配]
7. M5 の offsite (HO-01) と保存先・鍵の決定 — 6 の `last_ok.json` を使う。[ホ][承]
8. M5 の訓練と restore_db (HO-06, HO-07) — 写しが戻せることを確かめる。[ホ]
9. HO-19 — 7 の控えと 8 の後。[配][DB][承]
10. M4 の host_checks と installer (HO-03, HO-04, HO-13, HO-16) — 停止の検知。[ホ][承]
11. M4 の prod_pause (HO-03) — 10 の後。監視が後始末を受け持つ。[ホ]
12. M4 の deploy_app (HO-14, HO-15) — 以後の配る作業の道具。
13. HO-05 の恒久の修正 — 12 の deploy_app で再作成する。[配]
14. HO-12 — 配信の印。[配][ホ]
15. HO-10 → HO-11 — mount の後に network。[配][承]
16. HO-09 — 11 の一時停止の中で測る。[ホ][承]
17. M4 の所見 (M3 の移行 3 の後) と文書 (AGENTS.md、deployment.md) — 名前が固まってから。[配]
18. HO-02 の片付け 4〜13 と HO-17 — 外部の保存先ができてから消す。[ホ][承]
DB への書き込みは 9 (パスワードの変更) だけ (一時停止の toggle は設定の版を書く。[承])。

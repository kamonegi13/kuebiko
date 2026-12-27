#!/usr/bin/env bash
# 本番アプリの安全なデプロイ・ロールバック (M4 / HO-14 / HO-15 / HO-02)。macOS bash 3.2 互換。
#
# 使い方:
#   scripts/deploy_app.sh [--check] [--with-bridge] [--with-backup] [--with-tunnel] \
#                         [--allow-dirty] [--allow-overdue NAME]... [--ignore-window]
#   scripts/deploy_app.sh --rollback IMAGE_TAG
#
# 終了コード:
#   0 = 成功
#   2 = 引数 / 環境エラー
#   3 = 安全な時間帯 (:16-:29 / :35-:57 JST) の外
#   4 = 実行中のジョブまたは 20 分以内の pipeline 予定あり
#   5 = 長い PG トランザクション (>60s) あり
#   6 = 旗の期限超過 (check_flags.py --strict)
#   7 = 保守の印 (maintenance_pause.json) が有効
#   8 = ビルド / compose up 失敗
#   9 = 事後確認失敗 (ロールバック手順を表示、自動では戻さない)
#  10 = 作業ツリーが main でない、または追跡ファイルに未コミット変更あり
export TZ=Asia/Tokyo
set -uo pipefail
umask 077

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
DOCKER="${KUEBIKO_DOCKER_BIN:-docker}"
PYTHON="${KUEBIKO_PYTHON_BIN:-/usr/bin/python3}"
APP_URL="${KUEBIKO_APP_URL:-http://127.0.0.1:8001}"
READONLY_URL="${KUEBIKO_READONLY_URL:-http://127.0.0.1:8002}"
PG_CONTAINER="${PG_CONTAINER:-postgres}"
MARKER="${REPO}/data/maintenance_pause.json"
LOG_DIR="${REPO}/data/logs/deploy"
LAST_JSON="${REPO}/data/deploy_app_last.json"

CHECK_ONLY=0
WITH_BRIDGE=0
WITH_BACKUP=0
WITH_TUNNEL=0
ALLOW_DIRTY=0
IGNORE_WINDOW=0
ROLLBACK_TAG=""
ALLOW_OVERDUE=()

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK_ONLY=1; shift ;;
    --with-bridge) WITH_BRIDGE=1; shift ;;
    --with-backup) WITH_BACKUP=1; shift ;;
    --with-tunnel) WITH_TUNNEL=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    --ignore-window) IGNORE_WINDOW=1; shift ;;
    --allow-overdue)
      [ $# -ge 2 ] || { echo "missing value for --allow-overdue" >&2; exit 2; }
      ALLOW_OVERDUE+=("$2"); shift 2 ;;
    --rollback)
      [ $# -ge 2 ] || { echo "missing tag for --rollback" >&2; exit 2; }
      ROLLBACK_TAG="$2"; shift 2 ;;
    *)
      echo "unknown option: $1" >&2
      exit 2 ;;
  esac
done

check_window() {
  if [ "$IGNORE_WINDOW" = "1" ]; then
    return 0
  fi
  local min="${DEPLOY_NOW_MINUTE:-$(date +%M | sed 's/^0//')}"
  [ -n "$min" ] || min=0
  if { [ "$min" -ge 16 ] && [ "$min" -le 29 ]; } || { [ "$min" -ge 35 ] && [ "$min" -le 57 ]; }; then
    return 0
  fi
  echo "[deploy] refused: JST minute :$(printf '%02d' "$min") is outside safe windows (:16-:29, :35-:57)" >&2
  return 3
}

check_running_jobs() {
  local rc=0
  "$PYTHON" - "$APP_URL" <<'PY' || rc=$?
import json, re, sys, urllib.request
from datetime import datetime, timedelta, timezone

base = sys.argv[1].rstrip("/")
try:
    with urllib.request.urlopen(f"{base}/api/v1/jobs", timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
except Exception as exc:
    print(f"[deploy] WARN: app jobs API unreachable ({type(exc).__name__}); continuing", file=sys.stderr)
    sys.exit(0)

jobs = data.get("jobs") if isinstance(data, dict) else data
if not isinstance(jobs, list):
    sys.exit(0)

now = datetime.now(timezone.utc)
horizon = now + timedelta(minutes=20)
for j in jobs:
    if not isinstance(j, dict):
        continue
    jid = j.get("id", "?")
    lr = j.get("last_run") or {}
    if j.get("running_since") or lr.get("status") == "running":
        print(f"[deploy] refused: job is running: {jid}", file=sys.stderr)
        sys.exit(4)
    if j.get("enabled") and j.get("kind") == "pipeline":
        raw_next = j.get("next_run_at") or j.get("next_run_time")
        if raw_next:
            s = re.sub(r"([+-]\d{2})$", r"\1:00", str(raw_next).replace("Z", "+00:00"))
            s = re.sub(r"\.(\d+)", lambda m: "." + m.group(1).ljust(6, "0")[:6], s)
            try:
                nxt = datetime.fromisoformat(s)
                if nxt.tzinfo is None:
                    nxt = nxt.replace(tzinfo=timezone.utc)
                if now <= nxt.astimezone(timezone.utc) <= horizon:
                    print(f"[deploy] refused: pipeline {jid} scheduled within 20m ({raw_next})", file=sys.stderr)
                    sys.exit(4)
            except Exception:
                pass
sys.exit(0)
PY
  return "$rc"
}

check_long_transactions() {
  local out
  out="$("$DOCKER" exec -i "$PG_CONTAINER" psql -U kuebiko -d kuebiko -At -v ON_ERROR_STOP=1 <<'SQL' 2>/dev/null
SET statement_timeout='10s';
SELECT pid, application_name, state, date_trunc('second', now()-xact_start)
FROM pg_stat_activity
WHERE datname='kuebiko' AND pid<>pg_backend_pid()
  AND xact_start IS NOT NULL AND now()-xact_start > interval '60 seconds';
SQL
)" || {
    echo "[deploy] WARN: could not query pg_stat_activity; continuing" >&2
    return 0
  }
  local rows
  rows="$(printf '%s\n' "$out" | grep -v '^SET$' | grep -v '^[[:space:]]*$' || true)"
  if [ -n "$rows" ]; then
    echo "[deploy] refused: long-running PG transaction (>60s):" >&2
    printf '%s\n' "$rows" >&2
    return 5
  fi
  return 0
}

capture_logs() {
  mkdir -p "$LOG_DIR"
  local ts out
  ts="$(date +%Y%m%d-%H%M)"
  out="${LOG_DIR}/${ts}.log.gz"
  "$DOCKER" compose -f "${REPO}/docker-compose.yml" logs --no-color kuebiko readonly claude-bridge 2>&1 \
    | gzip > "$out" || true
  # Keep newest 30 deploy log archives
  local idx=0
  for f in $(ls -t "${LOG_DIR}"/*.log.gz 2>/dev/null || true); do
    [ -f "$f" ] || continue
    idx=$((idx + 1))
    if [ "$idx" -gt 30 ]; then
      rm -f "$f" 2>/dev/null || true
    fi
  done
  echo "[deploy] saved pre-deploy logs -> $out"
}

post_verify() {
  local prev_tag="$1"
  local max_wait="${DEPLOY_HEALTH_TIMEOUT_S:-180}"
  local waited=0 ok_both=0
  while [ "$waited" -lt "$max_wait" ]; do
    local st_app st_ro
    st_app="$("$DOCKER" inspect -f '{{.State.Health.Status}}' kuebiko 2>/dev/null || echo starting)"
    st_ro="$("$DOCKER" inspect -f '{{.State.Health.Status}}' readonly 2>/dev/null || echo starting)"
    if [ "$st_app" = "healthy" ] && [ "$st_ro" = "healthy" ]; then
      ok_both=1
      break
    fi
    sleep 2
    waited=$((waited + 2))
  done
  if [ "$ok_both" != "1" ]; then
    echo "[deploy] FAILED: kuebiko/readonly did not become healthy within ${max_wait}s" >&2
    [ -n "$prev_tag" ] && echo "[deploy] rollback: scripts/deploy_app.sh --rollback $prev_tag" >&2
    return 9
  fi

  # 12 & 15: HTTP health, health-status (no error), public/news, scheduler_available
  if ! "$PYTHON" - "$APP_URL" "$READONLY_URL" <<'PY'
import json, sys, urllib.request

app, ro = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/")

def get_json(url, timeout=15):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        if r.status != 200:
            raise RuntimeError(f"{url} -> HTTP {r.status}")
        return json.loads(r.read().decode("utf-8"))

get_json(f"{app}/api/health")
hs = get_json(f"{app}/api/v1/health-status", timeout=30)
errs = [c for c in (hs.get("checks") or []) if isinstance(c, dict) and c.get("status") == "error"]
if errs:
    raise RuntimeError(f"health-status error checks: {errs}")
get_json(f"{ro}/api/v1/public/news", timeout=15)
jobs = get_json(f"{app}/api/v1/jobs", timeout=15)
if isinstance(jobs, dict) and jobs.get("scheduler_available") is False:
    raise RuntimeError("scheduler_available is false")
PY
  then
    echo "[deploy] FAILED: post-deploy HTTP smoke checks failed" >&2
    [ -n "$prev_tag" ] && echo "[deploy] rollback: scripts/deploy_app.sh --rollback $prev_tag" >&2
    return 9
  fi

  # 13 & 14: advisory checks (warn only)
  if [ -f "${REPO}/scripts/check_model_end_state.py" ] && [ "${DEPLOY_SKIP_UV_CHECKS:-0}" != "1" ]; then
    (cd "$REPO" && uv run python scripts/check_model_end_state.py) || echo "[deploy] WARN: check_model_end_state failed" >&2
  fi
  if [ -f "${REPO}/scripts/check_flags.py" ] && [ "${DEPLOY_SKIP_UV_CHECKS:-0}" != "1" ]; then
    (cd "$REPO" && uv run python scripts/check_flags.py --strict) || echo "[deploy] WARN: post-deploy check_flags failed" >&2
  fi
  return 0
}

prune_pre_tags() {
  local tags
  tags="$("$DOCKER" images --format '{{.CreatedAt}}\t{{.Repository}}:{{.Tag}}' kuebiko 2>/dev/null \
    | awk -F'\t' '$2 ~ /^kuebiko:pre-/' \
    | sort -r \
    | cut -f2 || true)"
  local idx=0
  for tag in $tags; do
    case "$tag" in
      kuebiko:pre-*) ;;
      *) continue ;;
    esac
    idx=$((idx + 1))
    if [ "$idx" -gt 10 ]; then
      "$DOCKER" image rm "$tag" >/dev/null 2>&1 || true
    fi
  done
}

# --- Rollback mode ---
if [ -n "$ROLLBACK_TAG" ]; then
  if ! "$DOCKER" image inspect "$ROLLBACK_TAG" >/dev/null 2>&1; then
    echo "[deploy] rollback tag not found: $ROLLBACK_TAG" >&2
    exit 2
  fi
  check_window || exit $?
  check_running_jobs || exit $?
  check_long_transactions || exit $?
  capture_logs
  "$DOCKER" tag "$ROLLBACK_TAG" kuebiko:latest || exit 8
  if ! "$DOCKER" compose -f "${REPO}/docker-compose.yml" up -d --no-build kuebiko readonly; then
    exit 8
  fi
  post_verify "" || exit $?
  echo "[deploy] rollback ok -> $ROLLBACK_TAG"
  exit 0
fi

# --- Preflight (steps 1-6) ---
# 1. docker info, worktree 拒否, git branch/clean, .env (JB-18)
if ! "$DOCKER" info >/dev/null 2>&1; then
  echo "[deploy] docker info failed" >&2
  exit 2
fi

if [ -f "${REPO}/.git" ]; then
  echo "[deploy] refused: deploying from a git worktree is not allowed" >&2
  exit 10
fi

if [ ! -f "${REPO}/.env" ] || [ -L "${REPO}/.env" ]; then
  echo "[deploy] refused: .env must be a regular file in repo root" >&2
  exit 2
fi
if ! grep -qE '^[[:space:]]*DISCORD_WEBHOOK_[A-Z0-9_]+=.+' "${REPO}/.env" 2>/dev/null; then
  echo "[deploy] refused: .env has no DISCORD_WEBHOOK_* key configured" >&2
  exit 2
fi

if [ "$ALLOW_DIRTY" != "1" ]; then
  cur_branch="$(git -C "$REPO" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
  if [ "$cur_branch" != "main" ]; then
    echo "[deploy] refused: current branch is '$cur_branch' (must be main, or pass --allow-dirty)" >&2
    exit 10
  fi
  dirty="$(git -C "$REPO" status --porcelain --untracked-files=no 2>/dev/null || true)"
  if [ -n "$dirty" ]; then
    echo "[deploy] refused: tracked files have uncommitted changes (or pass --allow-dirty)" >&2
    exit 10
  fi
fi

# 2. active maintenance_pause.json
if [ -f "$MARKER" ]; then
  active="$("$PYTHON" - "$MARKER" <<'PY'
import json, sys, time
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    s, u = int(d["since_epoch"]), int(d["until_epoch"])
    print("1" if int(time.time()) < min(u, s + 14400) else "0")
except Exception:
    print("0")
PY
)"
  if [ "$active" = "1" ]; then
    echo "[deploy] refused: maintenance_pause.json is active" >&2
    exit 7
  fi
fi

# 3. safe minute window
check_window || exit $?

# 4. running jobs & upcoming pipelines
check_running_jobs || exit $?

# 5. long PG transactions
check_long_transactions || exit $?

# 6. check_flags.py --strict
if [ -f "${REPO}/scripts/check_flags.py" ] && [ "${DEPLOY_SKIP_UV_CHECKS:-0}" != "1" ]; then
  FLAG_ARGS=(--strict)
  if [ ${#ALLOW_OVERDUE[@]} -gt 0 ]; then
    for nm in "${ALLOW_OVERDUE[@]}"; do
      FLAG_ARGS+=(--allow-overdue "$nm")
    done
  fi
  if ! (cd "$REPO" && uv run python scripts/check_flags.py "${FLAG_ARGS[@]}"); then
    echo "[deploy] refused: check_flags.py --strict failed" >&2
    exit 6
  fi
else
  echo "[deploy] WARN: scripts/check_flags.py not found (skipping flag check)" >&2
fi

if [ "$CHECK_ONLY" = "1" ]; then
  echo "[deploy] preflight check passed"
  exit 0
fi

# --- Execution (steps 7-10) ---
# 7. save logs before compose up
capture_logs

# 8. tag previous image
GIT_SHA="$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo nosha)"
PREV_TAG="kuebiko:pre-$(date +%Y%m%d-%H%M)-${GIT_SHA}"
if "$DOCKER" image inspect kuebiko:latest >/dev/null 2>&1; then
  "$DOCKER" tag kuebiko:latest "$PREV_TAG" || true
else
  PREV_TAG=""
fi

# 9. write container pause marker (15m) with guaranteed cleanup
mkdir -p "${REPO}/data"
NOW_S="$(date +%s)"
TMP_M="${MARKER}.tmp.$$"
printf '{"version":1,"mode":"container","since_epoch":%s,"until_epoch":%s,"reason":"deploy_app","token":"deploy-%s","stopped_jobs":[]}\n' \
  "$NOW_S" "$((NOW_S + 900))" "$$" > "$TMP_M"
mv "$TMP_M" "$MARKER"
trap 'rm -f "$MARKER"' EXIT

# 10. docker compose up (explicit service list only, never bare up)
if ! "$DOCKER" compose -f "${REPO}/docker-compose.yml" up -d --build kuebiko readonly; then
  echo "[deploy] FAILED: docker compose up kuebiko readonly failed" >&2
  exit 8
fi
if [ "$WITH_BRIDGE" = "1" ]; then
  "$DOCKER" compose -f "${REPO}/docker-compose.yml" up -d --build --force-recreate claude-bridge || exit 8
fi
if [ "$WITH_BACKUP" = "1" ]; then
  "$DOCKER" compose -f "${REPO}/docker-compose.yml" up -d --force-recreate backup || exit 8
fi
if [ "$WITH_TUNNEL" = "1" ]; then
  "$DOCKER" compose -f "${REPO}/docker-compose.yml" up -d --build tunnel || exit 8
fi

# --- Post-verify (steps 11-18) ---
post_verify "$PREV_TAG" || exit $?
prune_pre_tags

TMP_LAST="${LAST_JSON}.tmp.$$"
"$PYTHON" - "$TMP_LAST" "$(date +%s)" "$GIT_SHA" "$PREV_TAG" <<'PY'
import json, sys
tmp, ts, sha, prev = sys.argv[1:5]
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"ts_epoch": int(ts), "sha": sha, "tag_prev": prev, "result": "ok"}, f)
    f.write("\n")
PY
mv "$TMP_LAST" "$LAST_JSON"
echo "[deploy] ok (sha=$GIT_SHA prev=$PREV_TAG)"

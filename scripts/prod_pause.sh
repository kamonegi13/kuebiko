#!/usr/bin/env bash
# 期限付きの本番ジョブ一時停止ラッパ (M4 / HO-03)。macOS bash 3.2 互換。
# コンテナを docker stop せず、API 経由でジョブを止め、切り離したタイマー + trap +
# host_checks.py の三重の安全網で必ず復帰する。
#
# 使い方:
#   scripts/prod_pause.sh [--max-minutes N] [--reason TEXT] [--allow-skip JOB_ID]... [--dry-run] -- CMD [ARGS...]
#   scripts/prod_pause.sh --begin [--max-minutes N] [--reason TEXT] [--allow-skip JOB_ID]...
#   scripts/prod_pause.sh --restore [--token T] [--force]
#   scripts/prod_pause.sh --status
export TZ=Asia/Tokyo
set -uo pipefail

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
API_URL="${KUEBIKO_API_URL:-http://127.0.0.1:8001}"
MARKER="${KUEBIKO_MARKER_PATH:-${REPO}/data/maintenance_pause.json}"
LOCK_DIR="${REPO}/data/maintenance_pause.lock"
ENV_FILE="${KUEBIKO_ENV_FILE:-${REPO}/.env}"
HELPER="${REPO}/scripts/gpu_window/pause_jobs.py"
PYTHON="${KUEBIKO_PYTHON_BIN:-/usr/bin/python3}"

# shellcheck source=scripts/lib/deploy_lock.sh
. "${REPO}/scripts/lib/deploy_lock.sh"
DEPLOY_LOCK_OWNER_PATTERN="prod_pause.sh"

MODE="run"
MAX_MINUTES=120
REASON=""
DRY_RUN=0
FORCE=0
TOKEN=""
TIMER_SECS=0
ALLOW_SKIPS=()
CMD=()

while [ $# -gt 0 ]; do
  case "$1" in
    --begin) MODE="begin"; shift ;;
    --restore) MODE="restore"; shift ;;
    --status) MODE="status"; shift ;;
    --timer)
      MODE="timer"
      [ $# -ge 3 ] || { echo "missing args for --timer" >&2; exit 2; }
      TIMER_SECS="$2"
      TOKEN="$3"
      shift 3
      ;;
    --max-minutes)
      [ $# -ge 2 ] || { echo "missing value for --max-minutes" >&2; exit 2; }
      MAX_MINUTES="$2"; shift 2 ;;
    --reason)
      [ $# -ge 2 ] || { echo "missing value for --reason" >&2; exit 2; }
      REASON="$2"; shift 2 ;;
    --allow-skip)
      [ $# -ge 2 ] || { echo "missing value for --allow-skip" >&2; exit 2; }
      ALLOW_SKIPS+=("$2"); shift 2 ;;
    --token)
      [ $# -ge 2 ] || { echo "missing value for --token" >&2; exit 2; }
      TOKEN="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --force) FORCE=1; shift ;;
    --)
      shift
      CMD=("$@")
      break
      ;;
    *)
      echo "unknown option: $1" >&2
      exit 2
      ;;
  esac
done

do_restore_locked() {
  local tok="$1" frc="$2" rc=0
  mkdir -p "${REPO}/data"
  if ! acquire_lock "$LOCK_DIR" 30 1; then
    echo "[prod_pause] could not acquire lock for restore" >&2
    return 5
  fi
  local rargs=(restore --api "$API_URL" --marker "$MARKER" --env-file "$ENV_FILE")
  [ -n "$tok" ] && rargs+=(--token "$tok")
  [ "$frc" = "1" ] && rargs+=(--force)
  "$PYTHON" "$HELPER" "${rargs[@]}" || rc=$?
  release_lock "$LOCK_DIR"
  return "$rc"
}

if [ "$MODE" = "timer" ]; then
  sleep "$TIMER_SECS"
  do_restore_locked "$TOKEN" 0
  exit $?
fi

if [ "$MODE" = "status" ]; then
  "$PYTHON" "$HELPER" status --marker "$MARKER"
  exit $?
fi

if [ "$MODE" = "restore" ]; then
  do_restore_locked "$TOKEN" "$FORCE"
  exit $?
fi

# Validate MAX_MINUTES
case "$MAX_MINUTES" in
  ''|*[!0-9]*)
    echo "[prod_pause] invalid --max-minutes: $MAX_MINUTES" >&2
    exit 2
    ;;
esac
if [ "$MAX_MINUTES" -lt 1 ] || [ "$MAX_MINUTES" -gt 240 ]; then
  echo "[prod_pause] --max-minutes must be 1..240 (got $MAX_MINUTES)" >&2
  exit 2
fi

if [ "$MODE" = "run" ] && [ ${#CMD[@]} -eq 0 ]; then
  echo "[prod_pause] missing command after -- (or use --begin / --restore / --status)" >&2
  exit 2
fi

TOKEN="pause-$(date +%s)-$$-${RANDOM:-0}"

STOP_ARGS=(stop --api "$API_URL" --marker "$MARKER" --max-minutes "$MAX_MINUTES" --reason "$REASON" --token "$TOKEN")
if [ ${#ALLOW_SKIPS[@]} -gt 0 ]; then
  for sk in "${ALLOW_SKIPS[@]}"; do
    STOP_ARGS+=(--allow-skip "$sk")
  done
fi
[ "$DRY_RUN" = "1" ] && STOP_ARGS+=(--dry-run)

if [ "$DRY_RUN" = "1" ]; then
  "$PYTHON" "$HELPER" "${STOP_ARGS[@]}"
  exit $?
fi

# 1-3. ロックを取って停止を実行 (ロックは停止操作の間だけ持つ)
mkdir -p "${REPO}/data"
if ! acquire_lock "$LOCK_DIR" 0 1; then
  echo "[prod_pause] another pause/restore operation holds lock" >&2
  exit 4
fi
rc=0
"$PYTHON" "$HELPER" "${STOP_ARGS[@]}" || rc=$?
release_lock "$LOCK_DIR"
if [ "$rc" -ne 0 ]; then
  exit "$rc"
fi

# 4. 切り離した期限タイマーを起動 (親が SIGKILL されても必ず戻る)
TIMER_DELAY="${PROD_PAUSE_TIMER_SECONDS:-$((MAX_MINUTES * 60))}"
nohup /bin/bash "$0" --timer "$TIMER_DELAY" "$TOKEN" >/dev/null 2>&1 </dev/null &
disown 2>/dev/null || true

if [ "$MODE" = "begin" ]; then
  echo "[prod_pause] paused for up to ${MAX_MINUTES}m (token=${TOKEN})"
  exit 0
fi

# 5-6. CMD 実行 + trap で必ず復帰 + 時間切れは 124
RESTORED=0
cleanup_cmd() {
  if [ "$RESTORED" = "0" ]; then
    RESTORED=1
    do_restore_locked "$TOKEN" 0 || true
  fi
}
trap cleanup_cmd EXIT INT TERM HUP

LIMIT_SECS="${PROD_PAUSE_LIMIT_SECONDS:-$((MAX_MINUTES * 60))}"
"${CMD[@]}" &
CMD_PID=$!

ELAPSED=0
TIMED_OUT=0
while kill -0 "$CMD_PID" 2>/dev/null; do
  if [ "$ELAPSED" -ge "$LIMIT_SECS" ]; then
    TIMED_OUT=1
    _dl_kill_tree "$CMD_PID"
    break
  fi
  sleep 1
  ELAPSED=$((ELAPSED + 1))
done

CMD_RC=0
wait "$CMD_PID" 2>/dev/null || CMD_RC=$?
if [ "$TIMED_OUT" = "1" ]; then
  CMD_RC=124
fi

cleanup_cmd
exit "$CMD_RC"

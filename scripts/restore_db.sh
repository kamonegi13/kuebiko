#!/usr/bin/env bash
# PostgreSQL バックアップからの安全な復元 (M5 / HO-07)。
# 新しい DB (kuebiko_restore) へ復元・照合してから RENAME で切り替えるため、
# 復元が途中で失敗しても元の kuebiko DB は無傷のまま残る。
#
# 使い方:
#   scripts/restore_db.sh <file.dump|file.dump.age> [--yes] [--no-safety-dump]
#   (.age の場合は環境変数 AGE_IDENTITY=<秘密鍵ファイル> が必要)
#
# 終了コード:
#   0 = 成功
#   2 = 引数 / ファイル不正
#   3 = dump 検証の失敗
#   4 = 安全 dump の失敗
#   5 = 復元または照合の失敗 (元の DB は無傷)
#   6 = DB 切替 (RENAME) の失敗
#   7 = 起動確認の失敗
export TZ=Asia/Tokyo
set -uo pipefail
umask 077

DUMP_ARG=""
AUTO_YES=0
NO_SAFETY_DUMP=0

while [ $# -gt 0 ]; do
  case "$1" in
    --yes) AUTO_YES=1; shift ;;
    --no-safety-dump) NO_SAFETY_DUMP=1; shift ;;
    -*)
      echo "usage: $0 <file.dump|file.dump.age> [--yes] [--no-safety-dump]" >&2
      exit 2
      ;;
    *)
      if [ -z "$DUMP_ARG" ]; then
        DUMP_ARG="$1"
      else
        echo "unexpected argument: $1" >&2
        exit 2
      fi
      shift
      ;;
  esac
done

if [ -z "$DUMP_ARG" ]; then
  echo "usage: $0 <file.dump|file.dump.age> [--yes] [--no-safety-dump]" >&2
  exit 2
fi

if [ ! -f "$DUMP_ARG" ] || [ ! -r "$DUMP_ARG" ]; then
  echo "[restore] dump ファイルが読めません: $DUMP_ARG" >&2
  exit 2
fi

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DOCKER="${KUEBIKO_DOCKER_BIN:-docker}"
CONTAINER="${PG_CONTAINER:-postgres}"
PGUSER="${PGUSER:-kuebiko}"
PGDATABASE="${PGDATABASE:-kuebiko}"
RESTORE_DB="${PGDATABASE}_restore"
MARKER="${REPO}/data/maintenance_pause.json"
BACKUPS_DIR="${REPO}/data/backups"

TMP_DECRYPT=""
CONTAINERS_STOPPED=0
MARKER_CREATED=0
cleanup() {
  rc=$?
  if [ -n "$TMP_DECRYPT" ] && [ -f "$TMP_DECRYPT" ]; then
    rm -f "$TMP_DECRYPT"
  fi
  # Step 2D-Local: 途中失敗時に停止中コンテナを再起動して放置を防ぐ
  if [ "$rc" -ne 0 ] && [ "$CONTAINERS_STOPPED" = "1" ]; then
    echo "[restore] 異常終了 (exit=${rc}) を検知 — 停止済みコンテナの再起動を試みます" >&2
    "$DOCKER" compose -f "${REPO}/docker-compose.yml" up -d kuebiko readonly backup >/dev/null 2>&1 || true
    if [ "$MARKER_CREATED" = "1" ] && [ "$rc" -ne 6 ]; then
      rm -f "$MARKER"
    fi
  fi
}
trap cleanup EXIT

# 1. .age の場合は一時ファイルへ復号
DUMP_FILE="$DUMP_ARG"
case "$DUMP_ARG" in
  *.age)
    if [ -z "${AGE_IDENTITY:-}" ] || [ ! -r "${AGE_IDENTITY}" ]; then
      echo "[restore] .age の復号には AGE_IDENTITY=<鍵ファイル> が必要です" >&2
      exit 2
    fi
    TMP_DECRYPT="$(mktemp "${TMPDIR:-/tmp}/kuebiko_restore.XXXXXX")"
    if ! age -d -i "$AGE_IDENTITY" -o "$TMP_DECRYPT" "$DUMP_ARG"; then
      echo "[restore] age 復号に失敗しました" >&2
      exit 2
    fi
    DUMP_FILE="$TMP_DECRYPT"
    ;;
esac

# 2. pg_restore -l で TOC を検証
TOC_OUT="$("$DOCKER" exec -i "$CONTAINER" pg_restore -l < "$DUMP_FILE" 2>/dev/null)" || {
  echo "[restore] pg_restore -l が失敗しました (壊れた dump): $DUMP_ARG" >&2
  exit 3
}
TOC_TABLES="$(printf '%s\n' "$TOC_OUT" | grep -c 'TABLE DATA' || true)"
[ -n "$TOC_TABLES" ] || TOC_TABLES=0

# 3. 確認入力
if [ "$AUTO_YES" != "1" ]; then
  echo "[restore] WARNING: '${PGDATABASE}' を新しい DB ('${RESTORE_DB}') へ復元してから切り替えます:"
  echo "          dump      = $DUMP_ARG"
  echo "          container = $CONTAINER  db = $PGDATABASE  tables = $TOC_TABLES"
  printf "続行しますか? 'yes' と入力: "
  read -r ans
  if [ "$ans" != "yes" ]; then
    echo "[restore] 中止しました。"
    exit 2
  fi
fi

# 4. 保守の印 (mode=container, 120 分)
mkdir -p "${REPO}/data" "$BACKUPS_DIR"
NOW_S="$(date +%s)"
UNTIL_S=$((NOW_S + 7200))
TMP_M="${MARKER}.tmp.$$"
printf '{"version":1,"mode":"container","since_epoch":%s,"until_epoch":%s,"reason":"restore_db","token":"restore-%s","stopped_jobs":[]}\n' \
  "$NOW_S" "$UNTIL_S" "$$" > "$TMP_M"
mv "$TMP_M" "$MARKER"
MARKER_CREATED=1

# 4b. 停止前にコンテナログを保存 (HO-15)
DEPLOY_LOG_DIR="${REPO}/data/logs/deploy"
mkdir -p "$DEPLOY_LOG_DIR"
PRE_RESTORE_LOG="${DEPLOY_LOG_DIR}/$(date +%Y%m%d-%H%M)-pre-restore.log.gz"
"$DOCKER" compose -f "${REPO}/docker-compose.yml" logs --no-color kuebiko readonly claude-bridge 2>&1 \
  | gzip > "$PRE_RESTORE_LOG" || true

# 5. 書き手コンテナを停止 (人が実行する復元手順)
"$DOCKER" compose -f "${REPO}/docker-compose.yml" stop kuebiko readonly backup
CONTAINERS_STOPPED=1

# 6. 安全 dump
if [ "$NO_SAFETY_DUMP" != "1" ]; then
  SAFETY_TS="$(date -u +%Y%m%d_%H%M%S)"
  SAFETY_DUMP="${BACKUPS_DIR}/pre_restore_${SAFETY_TS}.dump"
  if ! "$DOCKER" exec "$CONTAINER" pg_dump -U "$PGUSER" -Fc "$PGDATABASE" > "$SAFETY_DUMP"; then
    echo "[restore] 安全 dump に失敗しました: $SAFETY_DUMP" >&2
    exit 4
  fi
  if ! "$DOCKER" exec -i "$CONTAINER" pg_restore -l < "$SAFETY_DUMP" >/dev/null 2>&1; then
    echo "[restore] 安全 dump の検証 (pg_restore -l) に失敗しました" >&2
    exit 4
  fi
  echo "[restore] 安全 dump を保存しました: $SAFETY_DUMP"
fi

# 7. kuebiko_restore を作り直す
if ! "$DOCKER" exec -e "PGOPTIONS=-c statement_timeout=60s" "$CONTAINER" \
  dropdb --if-exists -U "$PGUSER" "$RESTORE_DB"; then
  echo "[restore] dropdb ${RESTORE_DB} に失敗しました" >&2
  exit 5
fi
if ! "$DOCKER" exec -e "PGOPTIONS=-c statement_timeout=60s" "$CONTAINER" \
  createdb -U "$PGUSER" -O "$PGUSER" "$RESTORE_DB"; then
  echo "[restore] createdb ${RESTORE_DB} に失敗しました" >&2
  exit 5
fi

# 8. kuebiko_restore へ復元 (元の DB は一切触らない)
if ! "$DOCKER" exec -i "$CONTAINER" \
  pg_restore -U "$PGUSER" -d "$RESTORE_DB" --no-owner --no-acl --single-transaction --exit-on-error \
  < "$DUMP_FILE"; then
  echo "[restore] pg_restore が失敗しました。元の DB '${PGDATABASE}' は無傷です。" >&2
  exit 5
fi

psql_restore() {
  "$DOCKER" exec -e "PGOPTIONS=-c statement_timeout=60s" "$CONTAINER" \
    psql -U "$PGUSER" -d "$RESTORE_DB" -At -c "$1" 2>/dev/null | tr -d '[:space:]'
}

# 9. 照合
RESTORED_TABLES="$(psql_restore "select count(*) from information_schema.tables where table_schema='public' and table_type='BASE TABLE'")"
ARTICLES_CNT="$(psql_restore "select count(*) from articles")"
CFG_CNT="$(psql_restore "select count(*) from app_config_versions")"

case "$RESTORED_TABLES" in ''|*[!0-9]*) RESTORED_TABLES=-1 ;; esac
case "$ARTICLES_CNT" in ''|*[!0-9]*) ARTICLES_CNT=0 ;; esac
case "$CFG_CNT" in ''|*[!0-9]*) CFG_CNT=0 ;; esac

if [ "$RESTORED_TABLES" -ne "$TOC_TABLES" ] || [ "$ARTICLES_CNT" -le 0 ] || [ "$CFG_CNT" -le 0 ]; then
  echo "[restore] 照合失敗 (tables=${RESTORED_TABLES}/${TOC_TABLES} articles=${ARTICLES_CNT} config=${CFG_CNT})。元の DB '${PGDATABASE}' は無傷です。" >&2
  exit 5
fi

# 10. 切替 (RENAME)
OLD_DB="${PGDATABASE}_old_$(date -u +%Y%m%d_%H%M%S)"
SWAP_SQL="SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('${PGDATABASE}', '${RESTORE_DB}') AND pid <> pg_backend_pid();
ALTER DATABASE \"${PGDATABASE}\" RENAME TO \"${OLD_DB}\";
ALTER DATABASE \"${RESTORE_DB}\" RENAME TO \"${PGDATABASE}\";"

if ! printf '%s\n' "$SWAP_SQL" | "$DOCKER" exec -i -e "PGOPTIONS=-c statement_timeout=60s" "$CONTAINER" \
  psql -U "$PGUSER" -d postgres -v ON_ERROR_STOP=1 >/dev/null; then
  echo "[restore] DB 切替 (RENAME) に失敗しました" >&2
  exit 6
fi

# 10b. Step B2b: 復元後の新 DB へ最小権限ロール kuebiko_ro の権限を再付与 (設定時のみ)
if [ -x "${SCRIPT_DIR}/ensure_ro_role.sh" ] && { [ -n "${POSTGRES_RO_PASSWORD:-}" ] || grep -q '^POSTGRES_RO_PASSWORD=.\+' "${REPO}/.env" 2>/dev/null; }; then
  if ! KUEBIKO_REPO="$REPO" KUEBIKO_DOCKER_BIN="$DOCKER" PG_CONTAINER="$CONTAINER" \
    PGUSER="$PGUSER" PGDATABASE="$PGDATABASE" "${SCRIPT_DIR}/ensure_ro_role.sh"; then
    echo "[restore] WARNING: ensure_ro_role.sh が失敗しました (readonly 起動前に手動再実行してください)" >&2
  fi
fi

# 11. コンテナ起動と healthy 待機
if ! "$DOCKER" compose -f "${REPO}/docker-compose.yml" up -d kuebiko readonly backup; then
  echo "[restore] コンテナ再起動に失敗しました" >&2
  exit 7
fi
CONTAINERS_STOPPED=0

healthy=0
waited=0
while [ "$waited" -lt 180 ]; do
  st="$("$DOCKER" inspect -f '{{.State.Health.Status}}' kuebiko 2>/dev/null || echo starting)"
  if [ "$st" = "healthy" ]; then
    healthy=1
    break
  fi
  sleep 2
  waited=$((waited + 2))
done

if [ "$healthy" != "1" ]; then
  echo "[restore] kuebiko が 180 秒以内に healthy になりませんでした" >&2
  exit 7
fi

rm -f "$MARKER"
MARKER_CREATED=0

# 12. 戻し方と旧 DB の削除手順を表示 (自動では消さない)
echo "[restore] 復元が完了しました (${PGDATABASE} ← ${DUMP_ARG})"
echo "[restore] 元に戻す場合:"
echo "  docker exec postgres psql -U ${PGUSER} -d postgres -c 'ALTER DATABASE \"${PGDATABASE}\" RENAME TO \"${PGDATABASE}_failed\";'"
echo "  docker exec postgres psql -U ${PGUSER} -d postgres -c 'ALTER DATABASE \"${OLD_DB}\" RENAME TO \"${PGDATABASE}\";'"
echo "[restore] 問題ないことを確認したら旧 DB を手動で削除してください:"
echo "  docker exec postgres psql -U ${PGUSER} -d postgres -c 'DROP DATABASE \"${OLD_DB}\";'"

#!/bin/sh
# PostgreSQL 日次バックアップ ループ (M5 / HO-06 / HO-08)。
#
# decoupled な compose sidecar (backup, postgres:16-alpine) で実行する。
# 動作:
#   - 毎日 18:00 UTC (03:00 JST) 固定で pg_dump (custom format -Fc) を実行。
#   - 起動時、最新の kuebiko_*.dump が 24 時間以内なら次の 18:00 UTC まで待機。
#     古いか無ければ即座に 1 回取得する。
#   - .part に出力し、pg_restore -l / TABLE DATA 行数 / サイズ (>= 前回の 50%) を
#     検証して合格したときだけ .dump へ rename、last_ok.json を更新、世代整理を行う。
#   - 不合格時は .bad へ rename、last_fail.json を更新し、既存世代は一切消さず 1 時間後再試行。
#   - 世代保持: 新しい順に 7 個は年齢に関係なく残し、8 個目以降で RETENTION_DAYS 超を削除。
#     .bad は新しい 2 個を残す。
set -u
umask 077

BACKUP_DIR="${BACKUP_DIR:-/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
KEEP_MIN_GENERATIONS="${BACKUP_KEEP_MIN_GENERATIONS:-7}"
KEEP_BAD_GENERATIONS="${BACKUP_KEEP_BAD_GENERATIONS:-2}"
RETRY_SECONDS="${BACKUP_RETRY_SECONDS:-3600}"
PGHOST="${PGHOST:-postgres}"
PGUSER="${PGUSER:-kuebiko}"
PGDATABASE="${PGDATABASE:-kuebiko}"

next_18utc_epoch() {
  now="${1:-$(date -u +%s)}"
  t=$((now - now % 86400 + 64800))
  if [ "$t" -le "$now" ]; then
    t=$((t + 86400))
  fi
  echo "$t"
}

if [ "${BACKUP_PRINT_NEXT_ONLY:-0}" = "1" ]; then
  next_18utc_epoch "${BACKUP_NOW_EPOCH:-$(date -u +%s)}"
  exit 0
fi

file_mtime() {
  stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null || echo 0
}

file_bytes() {
  wc -c < "$1" 2>/dev/null | tr -d '[:space:]'
}

file_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

format_utc() {
  epoch="$1"
  date -u -d "@$epoch" +%FT%TZ 2>/dev/null \
    || date -u -r "$epoch" +%FT%TZ 2>/dev/null \
    || echo "$epoch"
}

latest_dump_path() {
  # shellcheck disable=SC2012
  ls -t "$BACKUP_DIR"/kuebiko_*.dump 2>/dev/null | head -n 1 || true
}

psql_scalar() {
  sql="$1"
  PGOPTIONS='-c statement_timeout=60s' \
    psql -h "$PGHOST" -U "$PGUSER" -d "$PGDATABASE" -At -c "$sql" 2>/dev/null \
    | tr -d '[:space:]'
}

write_json_atomic() {
  target="$1"
  body="$2"
  tmp="${target}.tmp.$$"
  printf '%s\n' "$body" > "$tmp" && mv "$tmp" "$target"
}

json_escape() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr '\n' ' '
}

record_fail() {
  ts_epoch="$1"
  reason="$2"
  esc="$(json_escape "$reason")"
  write_json_atomic "$BACKUP_DIR/last_fail.json" \
    "{\"ts_epoch\":${ts_epoch},\"reason\":\"${esc}\"}"
}

prune_bad() {
  idx=0
  # shellcheck disable=SC2012
  for f in $(ls -t "$BACKUP_DIR"/kuebiko_*.dump.bad 2>/dev/null || true); do
    [ -f "$f" ] || continue
    idx=$((idx + 1))
    if [ "$idx" -gt "$KEEP_BAD_GENERATIONS" ]; then
      rm -f "$f" 2>/dev/null || true
    fi
  done
}

rotate_dumps() {
  now_epoch="$1"
  cutoff=$((now_epoch - RETENTION_DAYS * 86400))
  idx=0
  # shellcheck disable=SC2012
  for f in $(ls -t "$BACKUP_DIR"/kuebiko_*.dump 2>/dev/null || true); do
    [ -f "$f" ] || continue
    idx=$((idx + 1))
    if [ "$idx" -le "$KEEP_MIN_GENERATIONS" ]; then
      continue
    fi
    mt="$(file_mtime "$f")"
    if [ "$mt" -lt "$cutoff" ]; then
      rm -f "$f" 2>/dev/null || true
    fi
  done
  prune_bad
}

run_one_backup() {
  now_epoch="$(date -u +%s)"
  ts="$(date -u +%Y%m%d_%H%M%S)"
  base="kuebiko_${ts}.dump"
  part="$BACKUP_DIR/${base}.part"
  out="$BACKUP_DIR/${base}"
  bad="$BACKUP_DIR/${base}.bad"

  prev_dump="$(latest_dump_path)"
  prev_bytes=0
  if [ -n "$prev_dump" ] && [ -f "$prev_dump" ]; then
    prev_bytes="$(file_bytes "$prev_dump")"
    [ -n "$prev_bytes" ] || prev_bytes=0
  fi

  if ! pg_dump -h "$PGHOST" -U "$PGUSER" -d "$PGDATABASE" -Fc -f "$part"; then
    rc=$?
    [ -f "$part" ] && mv "$part" "$bad" 2>/dev/null || true
    prune_bad
    record_fail "$now_epoch" "pg_dump exit=$rc"
    echo "[backup] FAILED $(format_utc "$now_epoch") (pg_dump exit=$rc)" >&2
    return 1
  fi

  toc_file="$BACKUP_DIR/.toc.$$"
  if ! pg_restore -l "$part" > "$toc_file" 2>/dev/null; then
    rm -f "$toc_file" 2>/dev/null || true
    mv "$part" "$bad" 2>/dev/null || true
    prune_bad
    record_fail "$now_epoch" "pg_restore -l failed"
    echo "[backup] FAILED $(format_utc "$now_epoch") (pg_restore -l failed)" >&2
    return 1
  fi

  table_data="$(grep -c 'TABLE DATA' "$toc_file" 2>/dev/null || true)"
  rm -f "$toc_file" 2>/dev/null || true
  [ -n "$table_data" ] || table_data=0

  db_tables="$(psql_scalar "select count(*) from information_schema.tables where table_schema='public' and table_type='BASE TABLE'")"
  case "$db_tables" in
    ''|*[!0-9]*)
      mv "$part" "$bad" 2>/dev/null || true
      prune_bad
      record_fail "$now_epoch" "psql table count failed"
      echo "[backup] FAILED $(format_utc "$now_epoch") (psql table count failed)" >&2
      return 1
      ;;
  esac

  if [ "$table_data" -lt "$db_tables" ]; then
    mv "$part" "$bad" 2>/dev/null || true
    prune_bad
    record_fail "$now_epoch" "table_data($table_data) < tables($db_tables)"
    echo "[backup] FAILED $(format_utc "$now_epoch") (table_data=$table_data < tables=$db_tables)" >&2
    return 1
  fi

  bytes="$(file_bytes "$part")"
  [ -n "$bytes" ] || bytes=0
  if [ "$prev_bytes" -gt 0 ] && [ $((bytes * 2)) -lt "$prev_bytes" ]; then
    mv "$part" "$bad" 2>/dev/null || true
    prune_bad
    record_fail "$now_epoch" "size($bytes) < 50% of previous($prev_bytes)"
    echo "[backup] FAILED $(format_utc "$now_epoch") (size=$bytes < 50% of prev=$prev_bytes)" >&2
    return 1
  fi

  if ! mv "$part" "$out"; then
    record_fail "$now_epoch" "rename part to dump failed"
    echo "[backup] FAILED $(format_utc "$now_epoch") (rename failed)" >&2
    return 1
  fi

  sha="$(file_sha256 "$out")"
  r_articles="$(psql_scalar "select count(*) from articles")"
  r_entities="$(psql_scalar "select count(*) from article_entities")"
  r_cfg="$(psql_scalar "select count(*) from app_config_versions")"
  case "$r_articles" in ''|*[!0-9]*) r_articles=0 ;; esac
  case "$r_entities" in ''|*[!0-9]*) r_entities=0 ;; esac
  case "$r_cfg" in ''|*[!0-9]*) r_cfg=0 ;; esac

  done_epoch="$(date -u +%s)"
  write_json_atomic "$BACKUP_DIR/last_ok.json" \
    "{\"ts_epoch\":${done_epoch},\"file\":\"${base}\",\"bytes\":${bytes},\"sha256\":\"${sha}\",\"table_data\":${table_data},\"tables\":${db_tables},\"rows\":{\"articles\":${r_articles},\"article_entities\":${r_entities},\"app_config_versions\":${r_cfg}}}"

  rotate_dumps "$done_epoch"
  echo "[backup] ok $(format_utc "$done_epoch") -> $out (bytes=$bytes tables=$table_data/$db_tables sha=${sha%"${sha#????????????}"})"
  return 0
}

mkdir -p "$BACKUP_DIR"
echo "[backup] sidecar started: dir=$BACKUP_DIR retention=${RETENTION_DAYS}d keep_min=${KEEP_MIN_GENERATIONS} schedule=18:00Z host=$PGHOST db=$PGDATABASE"

# 起動時判定: 最新 dump が 24h 以内なら次の 18:00 UTC まで待機
if [ "${BACKUP_SKIP_INITIAL_SLEEP:-0}" != "1" ]; then
  latest="$(latest_dump_path)"
  if [ -n "$latest" ] && [ -f "$latest" ]; then
    now_s="$(date -u +%s)"
    mt_s="$(file_mtime "$latest")"
    age_s=$((now_s - mt_s))
    if [ "$age_s" -le 86400 ]; then
      nxt="$(next_18utc_epoch "$now_s")"
      wait_s=$((nxt - now_s))
      echo "[backup] latest dump is ${age_s}s old (<=86400s); next=$(format_utc "$nxt") (sleep ${wait_s}s)"
      sleep "$wait_s"
    fi
  fi
fi

while true; do
  if run_one_backup; then
    [ "${BACKUP_RUN_ONCE:-0}" = "1" ] && exit 0
    now_s="$(date -u +%s)"
    nxt="$(next_18utc_epoch "$now_s")"
    wait_s=$((nxt - now_s))
    echo "[backup] next=$(format_utc "$nxt") (sleep ${wait_s}s)"
    sleep "$wait_s"
  else
    [ "${BACKUP_RUN_ONCE:-0}" = "1" ] && exit 0
    echo "[backup] retrying in ${RETRY_SECONDS}s" >&2
    sleep "$RETRY_SECONDS"
  fi
done

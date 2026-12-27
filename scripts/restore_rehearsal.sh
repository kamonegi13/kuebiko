#!/usr/bin/env bash
# 月次の復元訓練 (M5 / HO-06)。使い捨てコンテナ (ポート非公開) へ最新 dump を復元して検証する。
#
# 使い方:
#   scripts/restore_rehearsal.sh             # 即時実行
#   scripts/restore_rehearsal.sh --scheduled # LaunchAgent 用 (JST 2〜5 時 かつ 28 日超のときのみ実行)
#
# 終了コード:
#   0 = 合格 (または --scheduled の条件外でスキップ)
#   2 = 環境エラー
#   3 = 対象 dump なし
#   4 = 復元の失敗
#   5 = 照合の失敗
export TZ=Asia/Tokyo
set -uo pipefail
umask 077

SCHEDULED=0
while [ $# -gt 0 ]; do
  case "$1" in
    --scheduled) SCHEDULED=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
DOCKER="${KUEBIKO_DOCKER_BIN:-docker}"
BACKUPS_DIR="${REPO}/data/backups"
OK_FILE="${BACKUPS_DIR}/rehearsal_ok.json"
FAIL_FILE="${BACKUPS_DIR}/rehearsal_fail.json"
CONTAINER="kuebiko-restore-rehearsal"

if [ "$SCHEDULED" = "1" ]; then
  hour="$(date +%H | sed 's/^0//')"
  if [ "$hour" -lt 2 ] || [ "$hour" -gt 5 ]; then
    exit 0
  fi
  if [ -r "$OK_FILE" ]; then
    age_s="$(/usr/bin/python3 - "$OK_FILE" <<'PY'
import json, sys, time
try:
    ts = int(json.load(open(sys.argv[1], encoding="utf-8")).get("ts_epoch", 0))
    print(int(time.time()) - ts)
except Exception:
    print(99999999)
PY
)"
    if [ "$age_s" -le $((28 * 86400)) ]; then
      exit 0
    fi
  fi
fi

START_EPOCH="$(date +%s)"

write_fail() {
  local code="$1" reason="$2" tmp
  mkdir -p "$BACKUPS_DIR"
  tmp="${FAIL_FILE}.tmp.$$"
  /usr/bin/python3 - "$tmp" "$(date +%s)" "$code" "$reason" <<'PY'
import json, sys
tmp, ts, code, reason = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"ts_epoch": ts, "exit_code": code, "reason": reason}, f, ensure_ascii=False)
    f.write("\n")
PY
  mv "$tmp" "$FAIL_FILE"
  echo "[rehearsal] FAILED (exit=$code): $reason" >&2
}

if ! command -v "$DOCKER" >/dev/null 2>&1 && [ ! -x "$DOCKER" ]; then
  write_fail 2 "docker binary not found: $DOCKER"
  exit 2
fi

# 1. 最新の kuebiko_*.dump を選ぶ
LATEST_DUMP="$(ls -t "${BACKUPS_DIR}"/kuebiko_*.dump 2>/dev/null | head -n 1 || true)"
if [ -z "$LATEST_DUMP" ] || [ ! -r "$LATEST_DUMP" ]; then
  write_fail 3 "no kuebiko_*.dump found in $BACKUPS_DIR"
  exit 3
fi
DUMP_NAME="$(basename "$LATEST_DUMP")"

if command -v sha256sum >/dev/null 2>&1; then
  DUMP_SHA="$(sha256sum "$LATEST_DUMP" | awk '{print $1}')"
else
  DUMP_SHA="$(shasum -a 256 "$LATEST_DUMP" | awk '{print $1}')"
fi

DUMP_MTIME="$(stat -f %m "$LATEST_DUMP" 2>/dev/null || stat -c %Y "$LATEST_DUMP" 2>/dev/null || date +%s)"

OFFSITE_SHA_MATCH="null"
if [ -r "${REPO}/data/offsite_backup_ok.json" ]; then
  OFFSITE_SHA_MATCH="$(/usr/bin/python3 - "${REPO}/data/offsite_backup_ok.json" "$DUMP_SHA" <<'PY'
import json, sys
try:
    s = json.load(open(sys.argv[1], encoding="utf-8")).get("source_sha256", "")
    print("true" if s and s == sys.argv[2] else "false")
except Exception:
    print("null")
PY
)"
fi

# 2. 使い捨てコンテナ起動 (ポート非公開)
RAND_PW="$(openssl rand -hex 16 2>/dev/null || echo "rehearsal_pw_$$")"
"$DOCKER" rm -f -v "$CONTAINER" >/dev/null 2>&1 || true
trap '"$DOCKER" rm -f -v "$CONTAINER" >/dev/null 2>&1 || true' EXIT

if ! "$DOCKER" run -d --rm \
  --name "$CONTAINER" \
  --memory 2g \
  -e POSTGRES_USER=kuebiko \
  -e POSTGRES_DB=kuebiko \
  -e "POSTGRES_PASSWORD=${RAND_PW}" \
  postgres:16-alpine >/dev/null; then
  write_fail 2 "failed to start rehearsal postgres container"
  exit 2
fi

# 3. pg_isready を 60 秒まで待つ
ready=0
waited=0
while [ "$waited" -lt 60 ]; do
  if "$DOCKER" exec "$CONTAINER" pg_isready -U kuebiko -d kuebiko >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
  waited=$((waited + 1))
done
if [ "$ready" != "1" ]; then
  write_fail 2 "postgres container did not become ready within 60s"
  exit 2
fi

# 4. TOC の TABLE DATA 行数と pg_restore 実行
TOC_TABLES="$("$DOCKER" exec -i "$CONTAINER" pg_restore -l < "$LATEST_DUMP" 2>/dev/null | grep -c 'TABLE DATA' || true)"
[ -n "$TOC_TABLES" ] || TOC_TABLES=0

if ! "$DOCKER" exec -i -e "PGPASSWORD=${RAND_PW}" "$CONTAINER" \
  pg_restore -U kuebiko -d kuebiko --no-owner --no-acl --single-transaction --exit-on-error \
  < "$LATEST_DUMP" >/dev/null 2>&1; then
  write_fail 4 "pg_restore failed for $DUMP_NAME"
  exit 4
fi

psql_q() {
  "$DOCKER" exec -e "PGPASSWORD=${RAND_PW}" -e "PGOPTIONS=-c statement_timeout=60s" \
    "$CONTAINER" psql -U kuebiko -d kuebiko -At -c "$1" 2>/dev/null \
    | tr -d '\r\n' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//'
}

# 5. 照合
DB_TABLES="$(psql_q "select count(*) from information_schema.tables where table_schema='public' and table_type='BASE TABLE'")"
MODEL_TIERS_CNT="$(psql_q "select count(*) from app_config_versions where config_key='model_tiers'")"
MAX_CREATED="$(psql_q "select max(created_at) from articles")"
ROW_ARTICLES="$(psql_q "select count(*) from articles")"
ROW_ENTITIES="$(psql_q "select count(*) from article_entities")"
ROW_CFG="$(psql_q "select count(*) from app_config_versions")"

ERR_MSG="$(/usr/bin/python3 - \
  "$TOC_TABLES" "$DB_TABLES" "$MODEL_TIERS_CNT" "$MAX_CREATED" "$DUMP_MTIME" \
  "$ROW_ARTICLES" "$ROW_ENTITIES" "$ROW_CFG" \
  "${BACKUPS_DIR}/last_ok.json" "$DUMP_NAME" <<'PY'
import json, re, sys
from datetime import datetime, timezone

toc_t, db_t, mt_c = int(sys.argv[1] or 0), int(sys.argv[2] or -1), int(sys.argv[3] or 0)
max_created = sys.argv[4].strip()
dump_mtime = int(sys.argv[5])
actual_rows = {
    "articles": int(sys.argv[6] or 0),
    "article_entities": int(sys.argv[7] or 0),
    "app_config_versions": int(sys.argv[8] or 0),
}
last_ok_path, dump_name = sys.argv[9], sys.argv[10]

errors = []
if db_t != toc_t:
    errors.append(f"table count mismatch: db={db_t} toc={toc_t}")
if mt_c <= 0:
    errors.append("app_config_versions has 0 model_tiers rows")
if not max_created:
    errors.append("articles max(created_at) is empty")
else:
    try:
        iso = re.sub(r"([+-]\d{2})$", r"\1:00", max_created.replace("Z", "+00:00"))
        iso = re.sub(r"\.(\d+)", lambda m: "." + m.group(1).ljust(6, "0")[:6], iso)
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt.timestamp() < dump_mtime - 86400:
            errors.append(f"max(created_at) too old: {max_created}")
    except Exception as e:
        errors.append(f"invalid max(created_at) {max_created!r}: {e}")

try:
    lo = json.load(open(last_ok_path, encoding="utf-8"))
    if lo.get("file") == dump_name and isinstance(lo.get("rows"), dict):
        for tbl, rec in lo["rows"].items():
            rec_i = int(rec)
            act_i = actual_rows.get(tbl, 0)
            if rec_i == 0:
                if act_i != 0:
                    errors.append(f"rows {tbl}: actual={act_i} expected=0")
            else:
                lo_b, hi_b = rec_i * 0.95, rec_i * 1.05
                if not (lo_b <= act_i <= hi_b):
                    errors.append(f"rows {tbl}: actual={act_i} outside 95-105% of {rec_i}")
except FileNotFoundError:
    pass
except Exception as e:
    errors.append(f"failed reading last_ok.json: {e}")

print("; ".join(errors))
PY
)"

if [ -n "$ERR_MSG" ]; then
  write_fail 5 "$ERR_MSG"
  exit 5
fi

# 6. 合格記録
END_EPOCH="$(date +%s)"
DUR=$((END_EPOCH - START_EPOCH))
TMP_OK="${OK_FILE}.tmp.$$"
/usr/bin/python3 - "$TMP_OK" "$END_EPOCH" "$DUMP_NAME" "$DUMP_SHA" "$DB_TABLES" "$DUR" "$OFFSITE_SHA_MATCH" <<'PY'
import json, sys
tmp, ts, fname, sha, tables, dur, match_s = sys.argv[1:8]
match = None if match_s == "null" else (match_s == "true")
doc = {
    "ts_epoch": int(ts),
    "file": fname,
    "sha256": sha,
    "tables": int(tables),
    "duration_s": int(dur),
    "offsite_sha_match": match,
}
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(doc, f, ensure_ascii=False)
    f.write("\n")
PY
mv "$TMP_OK" "$OK_FILE"
echo "[rehearsal] ok: $DUMP_NAME tables=$DB_TABLES duration=${DUR}s"

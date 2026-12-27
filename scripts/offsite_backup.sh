#!/usr/bin/env bash
# 外部バックアップ (M5 / HO-01)。macOS bash 3.2 互換。
#
# 使い方:
#   scripts/offsite_backup.sh [--dry-run] [--force] [--weekly] [--models] [--conf PATH]
#
# 終了コード:
#   0 = 成功 (対象なし no-op を含む)
#   2 = 設定エラー (DEST が <home>/git や <repo> 配下等)
#   3 = 新しい dump が無い (54 時間超)
#   4 = dump 検証の失敗 (sha256 不一致)
#   5 = 保存先が使えない (書込不可 / 空き不足 / TM 除外)
#   6 = 暗号化の失敗
#   7 = ロック取得失敗
export TZ=Asia/Tokyo
set -uo pipefail
umask 077

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
CONF_PATH="${HOME}/.config/kuebiko/offsite.conf"
DRY_RUN=0
FORCE=0
DO_WEEKLY=0
DO_MODELS=0

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --force) FORCE=1; shift ;;
    --weekly) DO_WEEKLY=1; shift ;;
    --models) DO_MODELS=1; shift ;;
    --conf)
      [ $# -ge 2 ] || { echo "missing value for --conf" >&2; exit 2; }
      CONF_PATH="$2"; shift 2 ;;
    *)
      echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

DATA_DIR="${REPO}/data"
BACKUPS_DIR="${DATA_DIR}/backups"
OK_STAMP="${DATA_DIR}/offsite_backup_ok.json"
FAIL_STAMP="${DATA_DIR}/offsite_backup_fail.json"
LOCK_DIR="${DATA_DIR}/offsite_backup.lock"
OLLAMA_MODELS_DIR="${OLLAMA_MODELS_DIR:-${HOME}/.ollama/models}"

write_fail() {
  local code="$1" reason="$2" now_s tmp
  now_s="$(date +%s)"
  mkdir -p "$DATA_DIR"
  tmp="${FAIL_STAMP}.tmp.$$"
  /usr/bin/python3 - "$tmp" "$now_s" "$code" "$reason" <<'PY'
import json, sys
tmp, now_s, code, reason = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"ts_epoch": now_s, "exit_code": code, "reason": reason}, f, ensure_ascii=False)
    f.write("\n")
PY
  mv "$tmp" "$FAIL_STAMP"
  echo "[offsite] FAILED (exit=$code): $reason" >&2
}

# 1. 設定を読む (source せず行で読む)
if [ ! -r "$CONF_PATH" ]; then
  write_fail 2 "config not readable: $CONF_PATH"
  exit 2
fi

DEST=""
AGE_RECIPIENT=""
KEEP_DAILY=7
KEEP_WEEKLY=4
TM_REQUIRED=1

while IFS= read -r line || [ -n "$line" ]; do
  line="${line%%#*}"
  # trim leading/trailing whitespace
  line="$(printf '%s' "$line" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
  [ -n "$line" ] || continue
  key="${line%%=*}"
  val="${line#*=}"
  case "$key" in
    DEST) DEST="$val" ;;
    AGE_RECIPIENT) AGE_RECIPIENT="$val" ;;
    KEEP_DAILY) KEEP_DAILY="$val" ;;
    KEEP_WEEKLY) KEEP_WEEKLY="$val" ;;
    TM_REQUIRED) TM_REQUIRED="$val" ;;
  esac
done < "$CONF_PATH"

if [ -z "$DEST" ] || [ -z "$AGE_RECIPIENT" ]; then
  write_fail 2 "DEST and AGE_RECIPIENT are required in $CONF_PATH"
  exit 2
fi

# DEST が <home>/git の下か <repo> の下なら 2
norm_path() {
  /usr/bin/python3 -c 'import os,sys; print(os.path.realpath(os.path.expanduser(sys.argv[1])))' "$1"
}
DEST_REAL="$(norm_path "$DEST")"
REPO_REAL="$(norm_path "$REPO")"
GIT_HOME_REAL="$(norm_path "${HOME}/git")"

case "$DEST_REAL" in
  "$REPO_REAL"|"$REPO_REAL"/*|"$GIT_HOME_REAL"|"$GIT_HOME_REAL"/*)
    write_fail 2 "DEST must not be inside repo or ~/git: $DEST_REAL"
    exit 2
    ;;
esac

if [ "$DRY_RUN" = "1" ]; then
  echo "[offsite] dry-run:"
  echo "  repo=$REPO_REAL"
  echo "  dest=$DEST_REAL"
  echo "  keep_daily=$KEEP_DAILY keep_weekly=$KEEP_WEEKLY tm_required=$TM_REQUIRED"
  echo "  last_ok=${BACKUPS_DIR}/last_ok.json"
  echo "  weekly=$DO_WEEKLY models=$DO_MODELS"
  exit 0
fi

# 2. ロック
# shellcheck source=scripts/lib/deploy_lock.sh
. "${REPO}/scripts/lib/deploy_lock.sh"
DEPLOY_LOCK_OWNER_PATTERN="offsite_backup.sh"
mkdir -p "$DATA_DIR"
if ! acquire_lock "$LOCK_DIR" 0 1; then
  write_fail 7 "another offsite_backup.sh holds lock"
  exit 7
fi
trap 'release_lock "$LOCK_DIR"' EXIT

# 3. last_ok.json を確認
LAST_OK="${BACKUPS_DIR}/last_ok.json"
if [ ! -r "$LAST_OK" ]; then
  write_fail 3 "last_ok.json missing: $LAST_OK"
  exit 3
fi

eval "$(/usr/bin/python3 - "$LAST_OK" "$OK_STAMP" <<'PY'
import json, shlex, sys
last_ok = json.load(open(sys.argv[1], encoding="utf-8"))
prev = {}
try:
    prev = json.load(open(sys.argv[2], encoding="utf-8"))
except Exception:
    prev = {}
print("DUMP_FILE=" + shlex.quote(str(last_ok.get("file", ""))))
print("DUMP_TS=" + shlex.quote(str(int(last_ok.get("ts_epoch", 0)))))
print("DUMP_SHA=" + shlex.quote(str(last_ok.get("sha256", ""))))
print("DUMP_BYTES=" + shlex.quote(str(int(last_ok.get("bytes", 0)))))
print("PREV_SOURCE_FILE=" + shlex.quote(str(prev.get("source_file", ""))))
PY
)"

if [ -z "$DUMP_FILE" ]; then
  write_fail 3 "last_ok.json has empty file"
  exit 3
fi

if [ "$FORCE" != "1" ] && [ "$DUMP_FILE" = "$PREV_SOURCE_FILE" ]; then
  echo "[offsite] already backed up $DUMP_FILE (use --force to re-run)"
  exit 0
fi

NOW_EPOCH="$(date +%s)"
if [ $((NOW_EPOCH - DUMP_TS)) -gt $((54 * 3600)) ]; then
  write_fail 3 "latest dump is older than 54h ($DUMP_FILE)"
  exit 3
fi

DUMP_PATH="${BACKUPS_DIR}/${DUMP_FILE}"
if [ ! -r "$DUMP_PATH" ]; then
  write_fail 3 "dump file missing: $DUMP_PATH"
  exit 3
fi

# 4. 保存先の確認 (書込可 / 空き >= 3x / TM_REQUIRED)
if ! mkdir -p "$DEST_REAL/daily" "$DEST_REAL/weekly" 2>/dev/null; then
  write_fail 5 "cannot create destination dirs under $DEST_REAL"
  exit 5
fi
if [ ! -w "$DEST_REAL" ]; then
  write_fail 5 "destination not writable: $DEST_REAL"
  exit 5
fi

FREE_BYTES="$(/usr/bin/python3 -c 'import shutil,sys; print(shutil.disk_usage(sys.argv[1]).free)' "$DEST_REAL")"
ACTUAL_DUMP_BYTES="$(wc -c < "$DUMP_PATH" | tr -d '[:space:]')"
if [ "$FREE_BYTES" -lt $((ACTUAL_DUMP_BYTES * 3)) ]; then
  write_fail 5 "insufficient free space at $DEST_REAL (free=$FREE_BYTES need=$((ACTUAL_DUMP_BYTES * 3)))"
  exit 5
fi

if [ "$TM_REQUIRED" = "1" ]; then
  tm_out="$(tmutil isexcluded "$DEST_REAL" 2>&1 || true)"
  case "$tm_out" in
    *"[Included]"*) ;;
    *)
      write_fail 5 "destination is not included in Time Machine: $tm_out"
      exit 5
      ;;
  esac
fi

# 5. 元 dump の sha256 検証
sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

ACTUAL_SHA="$(sha256_of "$DUMP_PATH")"
if [ -n "$DUMP_SHA" ] && [ "$ACTUAL_SHA" != "$DUMP_SHA" ]; then
  write_fail 4 "dump sha256 mismatch: expected=$DUMP_SHA actual=$ACTUAL_SHA"
  exit 4
fi

if ! command -v age >/dev/null 2>&1; then
  write_fail 6 "age command not found"
  exit 6
fi

# 6. DEST/daily/<YYYYmmdd>.tmp/ に暗号化して書き出す (平文はディスクに置かない)
TODAY="$(date +%Y%m%d)"
TMP_DAY="${DEST_REAL}/daily/${TODAY}.tmp.$$"
FINAL_DAY="${DEST_REAL}/daily/${TODAY}"
rm -rf "$TMP_DAY"
mkdir -p "$TMP_DAY"

cleanup_tmp() {
  rm -rf "$TMP_DAY"
  release_lock "$LOCK_DIR"
}
trap cleanup_tmp EXIT

if ! age -r "$AGE_RECIPIENT" -o "${TMP_DAY}/db.dump.age" "$DUMP_PATH"; then
  write_fail 6 "age encryption failed for db.dump"
  exit 6
fi

MISSING_JSON_ITEMS=""
add_missing() {
  if [ -n "$MISSING_JSON_ITEMS" ]; then
    MISSING_JSON_ITEMS="${MISSING_JSON_ITEMS},$1"
  else
    MISSING_JSON_ITEMS="$1"
  fi
}

# secrets.tar.age (pipe tar -> age directly, no plaintext on disk)
SECRETS_LIST=()
for rel in ".env" "CLAUDE.local.md" "prompts/_persona_local.j2" "config/local" "data/playwright/state.json"; do
  if [ -e "${REPO}/${rel}" ]; then
    SECRETS_LIST+=("$rel")
  else
    add_missing "$rel"
  fi
done
mt_found=0
for f in "${REPO}"/data/mobile_tunnel/.mobile_tunnel_*; do
  if [ -e "$f" ]; then
    SECRETS_LIST+=("${f#"${REPO}"/}")
    mt_found=1
  fi
done
[ "$mt_found" = "1" ] || add_missing "data/mobile_tunnel/.mobile_tunnel_*"

if [ ${#SECRETS_LIST[@]} -gt 0 ]; then
  if ! tar -cf - -C "$REPO" "${SECRETS_LIST[@]}" | age -r "$AGE_RECIPIENT" -o "${TMP_DAY}/secrets.tar.age"; then
    write_fail 6 "age encryption failed for secrets.tar"
    exit 6
  fi
else
  if ! printf '' | age -r "$AGE_RECIPIENT" -o "${TMP_DAY}/secrets.tar.age"; then
    write_fail 6 "age encryption failed for empty secrets.tar"
    exit 6
  fi
fi

# small.tar.age
SMALL_REPO=()
seen_found=0
for f in "${REPO}"/data/*_seen.json; do
  if [ -e "$f" ]; then
    SMALL_REPO+=("${f#"${REPO}"/}")
    seen_found=1
  fi
done
[ "$seen_found" = "1" ] || add_missing "data/*_seen.json"

latest_eval_assets="$(ls -t "${BACKUPS_DIR}"/eval_assets_*.tar.gz 2>/dev/null | head -n 1 || true)"
if [ -n "$latest_eval_assets" ] && [ -e "$latest_eval_assets" ]; then
  SMALL_REPO+=("${latest_eval_assets#"${REPO}"/}")
else
  add_missing "data/backups/eval_assets_*.tar.gz"
fi

if [ -e "${REPO}/data/mlx/jp_org_gazetteer_v1.json" ]; then
  SMALL_REPO+=("data/mlx/jp_org_gazetteer_v1.json")
else
  add_missing "data/mlx/jp_org_gazetteer_v1.json"
fi

SMALL_HOME=()
plist_found=0
for f in "${HOME}"/Library/LaunchAgents/com.cti.*.plist "${HOME}"/Library/LaunchAgents/io.kuebiko.*.plist; do
  if [ -e "$f" ]; then
    SMALL_HOME+=("${f#"${HOME}"/}")
    plist_found=1
  fi
done
[ "$plist_found" = "1" ] || add_missing "Library/LaunchAgents/*.plist"

if [ ${#SMALL_REPO[@]} -gt 0 ] || [ ${#SMALL_HOME[@]} -gt 0 ]; then
  TAR_ARGS=()
  if [ ${#SMALL_REPO[@]} -gt 0 ]; then
    TAR_ARGS+=(-C "$REPO" "${SMALL_REPO[@]}")
  fi
  if [ ${#SMALL_HOME[@]} -gt 0 ]; then
    TAR_ARGS+=(-C "$HOME" "${SMALL_HOME[@]}")
  fi
  if ! tar -cf - "${TAR_ARGS[@]}" | age -r "$AGE_RECIPIENT" -o "${TMP_DAY}/small.tar.age"; then
    write_fail 6 "age encryption failed for small.tar"
    exit 6
  fi
else
  if ! printf '' | age -r "$AGE_RECIPIENT" -o "${TMP_DAY}/small.tar.age"; then
    write_fail 6 "age encryption failed for empty small.tar"
    exit 6
  fi
fi

# 7. 検証
verify_age_file() {
  local f="$1" sz hdr
  [ -s "$f" ] || return 1
  hdr="$(head -n 1 "$f" 2>/dev/null || true)"
  [ "$hdr" = "age-encryption.org/v1" ] || return 1
  return 0
}

for af in "${TMP_DAY}/db.dump.age" "${TMP_DAY}/secrets.tar.age" "${TMP_DAY}/small.tar.age"; do
  if ! verify_age_file "$af"; then
    write_fail 6 "age verification failed: $(basename "$af")"
    exit 6
  fi
done

DB_AGE_BYTES="$(wc -c < "${TMP_DAY}/db.dump.age" | tr -d '[:space:]')"
if [ "$DB_AGE_BYTES" -lt "$ACTUAL_DUMP_BYTES" ]; then
  write_fail 6 "db.dump.age smaller than source dump ($DB_AGE_BYTES < $ACTUAL_DUMP_BYTES)"
  exit 6
fi

# 8. manifest.json + atomic rename
GIT_HEAD="$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)"
RESIDENT_MODELS="$(/usr/bin/python3 - "${REPO}/src/tools/model_registry.py" <<'PY'
import re, sys
try:
    text = open(sys.argv[1], encoding="utf-8").read()
    m = re.search(r"RESIDENT_SLOTS[^=]*=\s*\{([^}]+)\}", text)
    vals = re.findall(r':\s*"([^"]+)"', m.group(1)) if m else []
    print(",".join(vals))
except Exception:
    print("")
PY
)"

/usr/bin/python3 - "${TMP_DAY}" "$DUMP_FILE" "$ACTUAL_SHA" "$GIT_HEAD" "$RESIDENT_MODELS" "$MISSING_JSON_ITEMS" <<'PY'
import hashlib, json, os, sys
from pathlib import Path
tmp_day, dump_file, dump_sha, git_head, models_csv, missing_csv = sys.argv[1:7]
files = {}
for name in ("db.dump.age", "secrets.tar.age", "small.tar.age"):
    p = Path(tmp_day) / name
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    files[name] = {"bytes": p.stat().st_size, "sha256": h.hexdigest()}
manifest = {
    "source_file": dump_file,
    "source_sha256": dump_sha,
    "git_head": git_head,
    "resident_models": [x for x in models_csv.split(",") if x],
    "files": files,
    "missing": [x for x in missing_csv.split(",") if x],
}
with open(Path(tmp_day) / "manifest.json", "w", encoding="utf-8") as f:
    json.dump(manifest, f, ensure_ascii=False, indent=2)
    f.write("\n")
PY

rm -rf "$FINAL_DAY"
mv "$TMP_DAY" "$FINAL_DAY"

# 9. 週次 (--weekly または weekly/ 最新が 7 日超)
NEED_WEEKLY="$DO_WEEKLY"
if [ "$NEED_WEEKLY" != "1" ]; then
  latest_weekly="$(ls -dt "${DEST_REAL}"/weekly/[0-9][0-9][0-9][0-9]-W[0-9][0-9] 2>/dev/null | head -n 1 || true)"
  if [ -n "$latest_weekly" ]; then
    w_mtime="$(_dl_mtime "$latest_weekly")"
    if [ $((NOW_EPOCH - w_mtime)) -gt $((7 * 86400)) ]; then
      NEED_WEEKLY=1
    fi
  fi
fi

if [ "$NEED_WEEKLY" = "1" ]; then
  WEEK_TAG="$(date +%G-W%V)"
  W_TMP="${DEST_REAL}/weekly/${WEEK_TAG}.tmp.$$"
  W_FINAL="${DEST_REAL}/weekly/${WEEK_TAG}"
  rm -rf "$W_TMP"
  mkdir -p "$W_TMP"
  W_PATHS=()
  [ -d "${REPO}/data/eval" ] && W_PATHS+=("data/eval")
  [ -d "${REPO}/data/mlx" ] && W_PATHS+=("data/mlx")
  for mf in "${REPO}"/data/cloud-merged/Modelfile.*; do
    [ -e "$mf" ] && W_PATHS+=("${mf#"${REPO}"/}")
  done
  if [ ${#W_PATHS[@]} -gt 0 ]; then
    if ! tar -czf - \
      --exclude='data/mlx/adapters' \
      --exclude='data/mlx/base-*' \
      --exclude='data/mlx/venv' \
      --exclude='data/mlx/llama.cpp' \
      -C "$REPO" "${W_PATHS[@]}" \
      | age -r "$AGE_RECIPIENT" -o "${W_TMP}/data.tar.gz.age"; then
      rm -rf "$W_TMP"
      write_fail 6 "weekly archive encryption failed"
      exit 6
    fi
    if ! verify_age_file "${W_TMP}/data.tar.gz.age"; then
      rm -rf "$W_TMP"
      write_fail 6 "weekly archive verification failed"
      exit 6
    fi
    rm -rf "$W_FINAL"
    mv "$W_TMP" "$W_FINAL"
  else
    rm -rf "$W_TMP"
  fi
fi

# 10. モデル (--models または常駐 2 本の manifest 変化)
if [ -d "$OLLAMA_MODELS_DIR" ]; then
  /usr/bin/python3 - "$OLLAMA_MODELS_DIR" "$DEST_REAL/models" "$RESIDENT_MODELS" "$DO_MODELS" <<'PY'
import hashlib, json, os, shutil, sys
from pathlib import Path

src_root = Path(sys.argv[1])
dst_root = Path(sys.argv[2])
resident = [m.strip() for m in sys.argv[3].split(",") if m.strip()]
force_models = sys.argv[4] == "1"

targets = list(dict.fromkeys([*resident, "snowflake-arctic-embed2"]))

def manifest_rel(model: str) -> Path:
    name, tag = (model.split(":", 1) + ["latest"])[:2]
    if "/" not in name:
        name = f"library/{name}"
    return Path("manifests") / "registry.ollama.ai" / name / tag

found_manifests: list[tuple[Path, Path]] = []
sig = hashlib.sha256()
for m in targets:
    rel = manifest_rel(m)
    src_m = src_root / rel
    if src_m.is_file():
        data = src_m.read_bytes()
        sig.update(str(rel).encode())
        sig.update(data)
        found_manifests.append((rel, src_m))

if not found_manifests:
    sys.exit(0)

sig_hex = sig.hexdigest()
sig_file = dst_root / ".last_manifests_sha"
if not force_models and sig_file.is_file() and sig_file.read_text(encoding="utf-8").strip() == sig_hex:
    sys.exit(0)

blobs_dst = dst_root / "blobs"
blobs_dst.mkdir(parents=True, exist_ok=True)
digests: set[str] = set()
for rel, src_m in found_manifests:
    dst_m = dst_root / rel
    dst_m.parent.mkdir(parents=True, exist_ok=True)
    if src_m.is_symlink():
        if dst_m.exists() or dst_m.is_symlink():
            dst_m.unlink()
        os.symlink(os.readlink(src_m), dst_m)
    else:
        shutil.copy2(src_m, dst_m)
    try:
        doc = json.loads(src_m.read_text(encoding="utf-8"))
    except Exception:
        continue
    cfg = doc.get("config") or {}
    if cfg.get("digest"):
        digests.add(str(cfg["digest"]))
    for layer in doc.get("layers") or []:
        if isinstance(layer, dict) and layer.get("digest"):
            digests.add(str(layer["digest"]))

# manifests-v2 もあれば symlink を保って写す
mv2 = src_root / "manifests-v2"
if mv2.is_dir():
    dst_mv2 = dst_root / "manifests-v2"
    if dst_mv2.exists():
        shutil.rmtree(dst_mv2)
    shutil.copytree(mv2, dst_mv2, symlinks=True)

for d in sorted(digests):
    fname = d.replace(":", "-")
    expected_hex = d.split(":", 1)[1] if ":" in d else ""
    src_b = src_root / "blobs" / fname
    dst_b = blobs_dst / fname
    if not src_b.is_file():
        continue
    if not dst_b.exists() or dst_b.stat().st_size != src_b.stat().st_size:
        tmp_b = blobs_dst / f"{fname}.tmp"
        shutil.copy2(src_b, tmp_b)
        os.replace(tmp_b, dst_b)
    h = hashlib.sha256()
    with open(dst_b, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    if expected_hex and h.hexdigest() != expected_hex:
        dst_b.unlink(missing_ok=True)
        print(f"blob sha256 mismatch: {fname}", file=sys.stderr)
        sys.exit(4)

sig_file.write_text(sig_hex + "\n", encoding="utf-8")
PY
  rc=$?
  if [ "$rc" -ne 0 ]; then
    write_fail 4 "model blob copy/verification failed"
    exit 4
  fi
fi

# 11. 世代管理 (日付形式のディレクトリだけ消す)
prune_dated() {
  local dir="$1" regex="$2" keep="$3"
  /usr/bin/python3 - "$dir" "$regex" "$keep" <<'PY'
import re, shutil, sys
from pathlib import Path
root, pat, keep = Path(sys.argv[1]), re.compile(sys.argv[2]), int(sys.argv[3])
if not root.is_dir():
    sys.exit(0)
dirs = sorted(
    [p for p in root.iterdir() if p.is_dir() and pat.match(p.name)],
    key=lambda p: p.name,
    reverse=True,
)
for old in dirs[keep:]:
    shutil.rmtree(old)
PY
}

prune_dated "${DEST_REAL}/daily" '^[0-9]{8}$' "$KEEP_DAILY"
prune_dated "${DEST_REAL}/weekly" '^[0-9]{4}-W[0-9]{2}$' "$KEEP_WEEKLY"

# 12. offsite_backup_ok.json を更新
TM_LATEST_RAW="$(tmutil latestbackup 2>/dev/null || true)"
FREE_GB="$(/usr/bin/python3 -c 'import shutil,sys; print(round(shutil.disk_usage(sys.argv[1]).free / (1024**3), 1))' "$DEST_REAL")"
TMP_OK="${OK_STAMP}.tmp.$$"
/usr/bin/python3 - "$TMP_OK" "$(date +%s)" "$DUMP_FILE" "$ACTUAL_SHA" "$FREE_GB" "$TM_LATEST_RAW" <<'PY'
import json, re, sys
from datetime import datetime
tmp_ok, ts, src_file, src_sha, free_gb, tm_raw = sys.argv[1:7]
tm_epoch = None
m = re.search(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})(\d{2})", tm_raw or "")
if m:
    try:
        dt = datetime(*(int(x) for x in m.groups()))
        tm_epoch = int(dt.timestamp())
    except Exception:
        tm_epoch = None
payload = {
    "ts_epoch": int(ts),
    "source_file": src_file,
    "source_sha256": src_sha,
    "dest_free_gb": float(free_gb),
    "tm_latest_epoch": tm_epoch,
}
with open(tmp_ok, "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False)
    f.write("\n")
PY
mv "$TMP_OK" "$OK_STAMP"
echo "[offsite] ok: $DUMP_FILE -> $FINAL_DAY (free=${FREE_GB}GB)"

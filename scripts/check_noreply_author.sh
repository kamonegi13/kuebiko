#!/usr/bin/env bash
# RP-25: push する未送信コミットの author / committer が GitHub noreply か検査する。
set -euo pipefail

BASE_REF="${NOREPLY_BASE_REF:-origin/main}"
if git rev-parse --verify "$BASE_REF" >/dev/null 2>&1; then
  RANGE="${BASE_REF}..HEAD"
else
  RANGE="HEAD"
fi

bad="$(git log --format='%h %ae %ce' "$RANGE" | awk '$2 !~ /@users\.noreply\.github\.com$/ || $3 !~ /@users\.noreply\.github\.com$/ { print $1 }')"
if [ -n "$bad" ]; then
  echo "NG: GitHub noreply でない author/committer を含む commit があります (RP-25): $bad" >&2
  echo "    git config user.email '<id>+<login>@users.noreply.github.com' を設定してください。" >&2
  exit 1
fi
echo "OK: push 対象の全 commit が @users.noreply.github.com です ($RANGE)"

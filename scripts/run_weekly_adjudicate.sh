#!/usr/bin/env bash
# 週次の抜き出し (統合で止めた組・近さの統合) のうち、まだ裁定していない週を Opus で裁定する (2026-11-27)。
# LaunchAgent (scripts/install_weekly_adjudicate_launchagent.sh) が毎時 :50 に呼ぶ。裁定済みの週は何もしない。
# Opus の上限で止まったら次の時間に続き (キャッシュに当たる組は呼ばない)。
export TZ=Asia/Tokyo
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1
LOCK="$REPO/data/.weekly_adjudicate.lock"
mkdir "$LOCK" 2>/dev/null || { echo "$(date '+%F %T') 実行中のため見送り"; exit 0; }
trap 'rmdir "$LOCK"' EXIT
weeks=""
for d in data/eval/veto_samples data/eval/merge_recent_samples; do
  for f in "$d"/20*-W*.jsonl; do
    [ -e "$f" ] || continue
    w="$(basename "$f" .jsonl)"
    [ -e "$d/labels/$w.jsonl" ] || weeks="$weeks $w"
  done
done
weeks="$(echo "$weeks" | tr ' ' '\n' | sort -u | grep -v '^$' || true)"
[ -z "$weeks" ] && exit 0
for w in $weeks; do
  echo "$(date '+%F %T') 裁定 $w"
  uv run python scripts/weekly_adjudicate.py --week "$w" 2>&1 | grep -v '"event"' | tail -3
done

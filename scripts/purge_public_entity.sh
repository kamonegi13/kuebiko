#!/usr/bin/env bash
# Phase 1-04: Tier0 公開面の緊急パージスクリプト。
#
# 指定された記事・事象・組織に DB 側で public_suppressed=1 を設定し、
# 次サイクルを待たずに公開サイト (/news) と写し (/app) を即時再ビルド・再配備する。
#
# Usage:
#   scripts/purge_public_entity.sh --article-id <id> [--reason <text>] [--dry-run]
#   scripts/purge_public_entity.sh --event-id <id> [--reason <text>] [--dry-run]
#   scripts/purge_public_entity.sh --org <name> [--reason <text>] [--dry-run]
export TZ=Asia/Tokyo
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ARTICLE_ID=""
EVENT_ID=""
ORG_NAME=""
REASON="emergency_purge"
DRY_RUN=0
SKIP_DEPLOY=0

while [ $# -gt 0 ]; do
  case "$1" in
    --article-id) ARTICLE_ID="$2"; shift 2 ;;
    --event-id) EVENT_ID="$2"; shift 2 ;;
    --org) ORG_NAME="$2"; shift 2 ;;
    --reason) REASON="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --skip-deploy) SKIP_DEPLOY=1; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ -z "$ARTICLE_ID" ] && [ -z "$EVENT_ID" ] && [ -z "$ORG_NAME" ]; then
  echo "ERROR: specify at least one of --article-id, --event-id, or --org" >&2
  exit 2
fi

if [ "$DRY_RUN" = "1" ]; then
  echo "[DRY-RUN] Would suppress: article_id='${ARTICLE_ID}' event_id='${EVENT_ID}' org='${ORG_NAME}' reason='${REASON}'"
  exit 0
fi

# SQL injection を防ぐため psql 変数 (-v) 経由でリテラルエスケープする
if [ -n "$ARTICLE_ID" ]; then
  docker exec postgres psql -U kuebiko -d kuebiko -v ON_ERROR_STOP=1 \
    -v aid="$ARTICLE_ID" -v rsn="$REASON" \
    -c "UPDATE articles SET public_suppressed = 1, public_suppressed_reason = :'rsn' WHERE article_id = :'aid';" \
    -c "UPDATE event_items SET public_suppressed = 1 WHERE id IN (SELECT item_id FROM event_item_members WHERE article_id = :'aid');"
fi

if [ -n "$EVENT_ID" ]; then
  docker exec postgres psql -U kuebiko -d kuebiko -v ON_ERROR_STOP=1 \
    -v eid="$EVENT_ID" \
    -c "UPDATE event_items SET public_suppressed = 1 WHERE id = :'eid';"
fi

if [ -n "$ORG_NAME" ]; then
  docker exec postgres psql -U kuebiko -d kuebiko -v ON_ERROR_STOP=1 \
    -v org="$ORG_NAME" -v rsn="$REASON" \
    -c "UPDATE articles SET public_suppressed = 1, public_suppressed_reason = :'rsn' WHERE article_id IN (SELECT article_id FROM article_entities WHERE entity_type = 'victim_org' AND LOWER(value) = LOWER(:'org'));" \
    -c "UPDATE event_items SET public_suppressed = 1 WHERE id IN (SELECT m.item_id FROM event_item_members m JOIN article_entities e ON e.article_id = m.article_id WHERE e.entity_type = 'victim_org' AND LOWER(e.value) = LOWER(:'org'));"
fi

# C3: SWR キャッシュ即時無効化 (public_purge_epoch を本番 PG 上で +1 し :8001/:8002 双方を失効)
echo "[purge] Bumping public_purge_epoch to invalidate SWR caches..."
if docker inspect -f '{{.State.Running}}' kuebiko 2>/dev/null | grep -qx true; then
  docker exec kuebiko python -c "from src.export.public_safety_query import bump_public_purge_epoch; print('epoch=', bump_public_purge_epoch())"
else
  (cd "$REPO" && uv run python -c "from src.export.public_safety_query import bump_public_purge_epoch; print('epoch=', bump_public_purge_epoch())")
fi

if [ "$SKIP_DEPLOY" = "0" ] && [ -x "${REPO}/scripts/deploy_site.sh" ]; then
  echo "[purge] Rebuilding and deploying Tier0 public site + mirror..."
  "${REPO}/scripts/deploy_site.sh" public --force
  "${REPO}/scripts/deploy_site.sh" mirror --force

  # C3: 外形確認 (再生成済み静的成果物に抑止対象が残っていないことを検証)
  for needle in "$ARTICLE_ID" "$EVENT_ID" "$ORG_NAME"; do
    [ -z "$needle" ] && continue
    for dist_dir in "${REPO}/data/public_site_dist" "${REPO}/data/mirror_dist"; do
      [ -d "$dist_dir" ] || continue
      if grep -rFq -- "$needle" "$dist_dir"; then
        echo "[purge] ERROR: suppressed token '${needle}' still found in ${dist_dir}" >&2
        exit 9
      fi
    done
  done
  echo "[purge] External artifact verification passed (0 residual matches)."
fi
echo "[purge] Complete."

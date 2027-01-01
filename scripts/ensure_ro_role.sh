#!/usr/bin/env bash
# Step B2b (H10): PostgreSQL の表単位最小権限ロール kuebiko_ro を冪等に作成・再付与する。
#
# 特徴:
#   - 全表 SELECT や ALTER DEFAULT PRIVILEGES は一切付与しない (明示的な許可リスト表のみ)
#   - schema public 上の CREATE を禁止し、書込は access_audit の INSERT (append-only) のみ許可
#   - 新クラスタへの復元 (scripts/restore_db.sh) 後にも自動実行できる完全冪等設計
#
# 使い方:
#   scripts/ensure_ro_role.sh [--generate-password]
#   (POSTGRES_RO_PASSWORD は環境変数または .env から取得)
export TZ=Asia/Tokyo
set -euo pipefail
umask 077

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
DOCKER="${KUEBIKO_DOCKER_BIN:-docker}"
CONTAINER="${PG_CONTAINER:-postgres}"
PGUSER="${PGUSER:-kuebiko}"
PGDATABASE="${PGDATABASE:-kuebiko}"
RO_ROLE="${POSTGRES_RO_USER:-kuebiko_ro}"
ENV_FILE="${REPO}/.env"

GENERATE_PW=0
for arg in "$@"; do
  case "$arg" in
    --generate-password) GENERATE_PW=1 ;;
    *)
      echo "usage: $0 [--generate-password]" >&2
      exit 2
      ;;
  esac
done

# 1. POSTGRES_RO_PASSWORD を環境変数または .env から解決
RO_PASSWORD="${POSTGRES_RO_PASSWORD:-}"
if [ -z "$RO_PASSWORD" ] && [ -r "$ENV_FILE" ]; then
  RO_PASSWORD="$(grep -E '^POSTGRES_RO_PASSWORD=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
fi

if [ -z "$RO_PASSWORD" ]; then
  if [ "$GENERATE_PW" = "1" ] && [ -w "$ENV_FILE" ]; then
    RO_PASSWORD="$(openssl rand -hex 24)"
    if grep -q '^POSTGRES_RO_PASSWORD=' "$ENV_FILE"; then
      sed -i.bak "s|^POSTGRES_RO_PASSWORD=.*|POSTGRES_RO_PASSWORD=${RO_PASSWORD}|" "$ENV_FILE" && rm -f "${ENV_FILE}.bak"
    else
      printf '\nPOSTGRES_RO_PASSWORD=%s\n' "$RO_PASSWORD" >> "$ENV_FILE"
    fi
    if ! grep -q '^POSTGRES_RO_USER=' "$ENV_FILE"; then
      printf 'POSTGRES_RO_USER=%s\n' "$RO_ROLE" >> "$ENV_FILE"
    fi
    echo "[ensure_ro_role] .env へランダムな POSTGRES_RO_PASSWORD を設定しました"
  else
    echo "[ensure_ro_role] POSTGRES_RO_PASSWORD が未設定です (--generate-password で .env へ生成可)" >&2
    exit 2
  fi
fi

# パスワードにシングルクォート等が含まれる場合のエスケープ (SQL literal 安全化)
RO_PASSWORD_ESCAPED="$(printf '%s' "$RO_PASSWORD" | sed "s/'/''/g")"

# 2. ロール作成/更新 + 明示的表許可リストのみ SELECT + access_audit へ append-only INSERT
"$DOCKER" exec -i -e "PGOPTIONS=-c statement_timeout=60s" "$CONTAINER" \
  psql -U "$PGUSER" -d "$PGDATABASE" -v ON_ERROR_STOP=1 <<SQL
DO \$\$
DECLARE
    t TEXT;
    allow_tables TEXT[] := ARRAY[
        'access_audit',
        'actor_alias_usage',
        'actor_observed_profile',
        'actor_update_proposals',
        'app_config_versions',
        'article_embeddings',
        'article_entities',
        'article_importance_v2',
        'article_kb_provenance',
        'article_kinds',
        'article_notes',
        'article_severity_axes',
        'article_victims',
        'articles',
        'body_ja_chunks',
        'cve_epss',
        'daily_briefs',
        'dedup_seen_urls',
        'dedup_semantic_skips',
        'detect_candidate_records',
        'editorial_stance_reviews',
        'event_draft_rejects',
        'event_edge_records',
        'event_item_focus',
        'event_item_focus_log',
        'event_item_members',
        'event_item_notes',
        'event_item_versions',
        'event_items',
        'event_merge_decisions',
        'event_merge_vetoes',
        'event_pair_shadow',
        'f1_selections',
        'forecast_indicators',
        'generation_inputs',
        'grok_fetch_attempts',
        'health_findings',
        'job_last_run',
        'job_run_log',
        'kb_aliases',
        'kb_entities',
        'kb_entity_domains',
        'kb_meta',
        'kb_relations',
        'kb_snapshots',
        'kev_observations',
        'kev_rederive_shadow',
        'llm_usage',
        'ops_notices',
        'ops_notify_log',
        'org_alias_dict',
        'org_identity_pairs',
        'pir_llm_judgments',
        'pir_spotlight',
        'prompt_budget_log',
        'routing_v2_shadow',
        'run_logs',
        'runs',
        'runtime_change_events',
        'semantic_gate_decisions',
        'shadow_events',
        'situation_detection_log',
        'situation_evidence',
        'situation_forecasts',
        'situation_relations',
        'situation_revisions',
        'situations',
        'source_fetch_health',
        'status_synthesis',
        'summary_embeddings',
        'taxonomy_review_proposals',
        'translate_attempts',
        'triage_rejections',
        'tuning_evals',
        'tuning_labels',
        'weekly_recaps',
        'geo_admin1',
        'geo_cities',
        'geo_orgs'
    ];
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${RO_ROLE}') THEN
        EXECUTE format(
            'CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD %L',
            '${RO_ROLE}',
            '${RO_PASSWORD_ESCAPED}'
        );
    ELSE
        EXECUTE format(
            'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD %L',
            '${RO_ROLE}',
            '${RO_PASSWORD_ESCAPED}'
        );
    END IF;

    EXECUTE format('REVOKE ALL ON DATABASE %I FROM %I', current_database(), '${RO_ROLE}');
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), '${RO_ROLE}');
    EXECUTE format('REVOKE ALL ON SCHEMA public FROM %I', '${RO_ROLE}');
    EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', '${RO_ROLE}');
    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', '${RO_ROLE}');
    EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', '${RO_ROLE}');

    FOREACH t IN ARRAY allow_tables LOOP
        IF to_regclass(format('public.%I', t)) IS NOT NULL THEN
            EXECUTE format('GRANT SELECT ON TABLE public.%I TO %I', t, '${RO_ROLE}');
        END IF;
    END LOOP;

    IF to_regclass('public.access_audit') IS NOT NULL THEN
        EXECUTE format('GRANT INSERT ON TABLE public.access_audit TO %I', '${RO_ROLE}');
        EXECUTE format('REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.access_audit FROM %I', '${RO_ROLE}');
    END IF;
    IF to_regclass('public.access_audit_id_seq') IS NOT NULL THEN
        EXECUTE format('GRANT USAGE, SELECT ON SEQUENCE public.access_audit_id_seq TO %I', '${RO_ROLE}');
    END IF;
END
\$\$;
SQL

echo "[ensure_ro_role] ロール '${RO_ROLE}' の表単位最小権限を適用しました (db=${PGDATABASE})"

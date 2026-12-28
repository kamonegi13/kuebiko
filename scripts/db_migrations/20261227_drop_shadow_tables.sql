-- DA-05: 停止した shadow / backfill 表 9 個の削除 (束 5-1 W-5-1-01)
-- 実行前に必ず 9 表を pg_dump -Fc で退避し pg_restore -l で確認すること:
--   docker exec postgres pg_dump -U kuebiko -d kuebiko -Fc \
--     -t triage_shadow -t severity_c_shadow -t pair_judge_v2_shadow -t detect_ml_shadow \
--     -t geo_rescue_shadow -t geo_rescue_learned_shadow -t rss_carryover \
--     -t intent_backfill_log -t axes_backfill_log > data/backups/dropped_shadow_20261227.dump
-- 前提: 束 2-2 (DA-05 コード削除) が本番に出て 1 週間以上経過 + 束 1-2 (外部バックアップ) 完了後。

SET lock_timeout = '3s';
SET statement_timeout = '30s';

DROP TABLE IF EXISTS
    triage_shadow,
    severity_c_shadow,
    pair_judge_v2_shadow,
    detect_ml_shadow,
    geo_rescue_shadow,
    geo_rescue_learned_shadow,
    rss_carryover,
    intent_backfill_log,
    axes_backfill_log;

SELECT count(*) AS remaining_retired_shadow_tables
  FROM pg_stat_user_tables
 WHERE relname IN (
     'triage_shadow',
     'severity_c_shadow',
     'pair_judge_v2_shadow',
     'detect_ml_shadow',
     'geo_rescue_shadow',
     'geo_rescue_learned_shadow',
     'rss_carryover',
     'intent_backfill_log',
     'axes_backfill_log'
 );

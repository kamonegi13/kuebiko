-- DA-16: 使われない 3 列 (articles.pmesii_t, articles.duration_seconds, runs.marked_read) を削除する
-- 前提: 起動時 DDL から 3 列と idx_articles_pmesii_t を除いたコードが配備済みであること
-- 事前退避:
--   data/backups/dropped_columns_articles_20261227.csv
--   data/backups/dropped_columns_runs_20261227.csv

SET lock_timeout='3s';
SET statement_timeout='30s';

DROP INDEX IF EXISTS idx_articles_pmesii_t;
ALTER TABLE articles
  DROP COLUMN IF EXISTS pmesii_t,
  DROP COLUMN IF EXISTS duration_seconds;
ALTER TABLE runs
  DROP COLUMN IF EXISTS marked_read;

-- 確認: 0 件になること
SELECT count(*) AS remaining_dead_columns
FROM information_schema.columns
WHERE table_name IN ('articles', 'runs')
  AND column_name IN ('pmesii_t', 'duration_seconds', 'marked_read');

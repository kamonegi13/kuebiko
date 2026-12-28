-- DA-12: generation_inputs.input_json の eventnews prompt_version を event_item_versions に合わせる
-- 退避表: _backup_gi_prompt_version_20261227
-- 戻し方:
--   UPDATE generation_inputs g SET input_json=b.input_json
--   FROM _backup_gi_prompt_version_20261227 b WHERE b.id=g.id;

SET statement_timeout='20s';
SET lock_timeout='3s';

CREATE TABLE _backup_gi_prompt_version_20261227 AS
SELECT g.id, g.input_json
FROM generation_inputs g
JOIN event_item_versions v
  ON v.item_id = g.input_json::jsonb->>'item_id'
 AND v.version = (g.input_json::jsonb->>'version')::int
WHERE g.product_kind = 'eventnews'
  AND abs(extract(epoch FROM (g.recorded_at::timestamptz - v.generated_at::timestamptz))) <= 3600
  AND v.prompt_version IS DISTINCT FROM g.input_json::jsonb->>'prompt_version';

UPDATE generation_inputs g
SET input_json = jsonb_set(g.input_json::jsonb, '{prompt_version}', to_jsonb(v.prompt_version))::text
FROM event_item_versions v, _backup_gi_prompt_version_20261227 b
WHERE b.id = g.id
  AND v.item_id = g.input_json::jsonb->>'item_id'
  AND v.version = (g.input_json::jsonb->>'version')::int;

-- 確認: 0 件になること
SELECT count(*) AS remaining_mismatches
FROM generation_inputs g
JOIN event_item_versions v
  ON v.item_id = g.input_json::jsonb->>'item_id'
 AND v.version = (g.input_json::jsonb->>'version')::int
WHERE g.product_kind = 'eventnews'
  AND abs(extract(epoch FROM (g.recorded_at::timestamptz - v.generated_at::timestamptz))) <= 3600
  AND v.prompt_version IS DISTINCT FROM g.input_json::jsonb->>'prompt_version';

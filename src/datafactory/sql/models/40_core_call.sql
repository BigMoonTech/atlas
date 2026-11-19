-- One row per real phone call, however many exports recorded it.

CREATE OR REPLACE TABLE core.call AS
WITH obs AS (
    SELECT *, CAST(floor(epoch(started_at)) AS BIGINT) AS epoch_s
    FROM stg.call_obs
)
SELECT
    md5(concat_ws('|', coalesce(handle, ''), epoch_s, direction, duration_s)) AS call_id,
    handle,
    direction,
    min(started_at)                           AS started_at,
    duration_s,
    list_sort(list_distinct(list(device_id))) AS seen_on,
    count(*)                                  AS n_observations
FROM obs
GROUP BY handle, epoch_s, direction, duration_s;

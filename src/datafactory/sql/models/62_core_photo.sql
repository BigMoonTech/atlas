-- The photo library: one row per asset, from the most recent snapshot that has it.

CREATE OR REPLACE TABLE core.photo AS
SELECT snapshot_id, device_id, asset_id, taken_at, kind, path, latitude, longitude,
       width, height, duration_s, favorite, hidden, extra
FROM (
    SELECT p.*,
           row_number() OVER (
               PARTITION BY p.device_id, p.asset_id ORDER BY s.registered_at DESC, p.snapshot_id
           ) AS rn
    FROM stg.photo_obs p
    JOIN meta.snapshot s ON s.snapshot_id = p.snapshot_id
)
WHERE rn = 1;

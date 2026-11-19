-- The file catalogue: every file held in the vault's folder snapshots, as of
-- the most recent snapshot that contains it. The bytes stay in the vault at
-- vault/<device>/<snapshot folder>/tree/<path>; this table is the index.

CREATE OR REPLACE TABLE core.file AS
SELECT snapshot_id, device_id, source_type, path, size, modified_at, created_at, kind, extra
FROM (
    SELECT f.*,
           row_number() OVER (
               PARTITION BY f.device_id, f.path ORDER BY s.registered_at DESC, f.snapshot_id
           ) AS rn
    FROM stg.file_obs f
    JOIN meta.snapshot s ON s.snapshot_id = f.snapshot_id
)
WHERE rn = 1;

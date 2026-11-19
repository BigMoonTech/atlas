-- Files sent or received inside messages, tied to their deduplicated message.
-- When several snapshots saw the same attachment, prefer one whose bytes are held locally.

CREATE OR REPLACE TABLE core.attachment AS
SELECT message_id, seq, device_id, mime, name, size, home_path,
       CASE WHEN mime LIKE 'image/%' THEN 'image'
            WHEN mime LIKE 'video/%' THEN 'video'
            WHEN mime LIKE 'audio/%' THEN 'audio'
            ELSE 'other' END AS kind
FROM (
    SELECT ms.message_id, a.*,
           row_number() OVER (
               PARTITION BY ms.message_id, a.seq
               ORDER BY (a.home_path IS NULL), a.snapshot_id
           ) AS rn
    FROM stg.attachment_obs a
    JOIN core.message_source ms
      ON ms.snapshot_id = a.snapshot_id AND ms.source_pk = a.message_pk
)
WHERE rn = 1;

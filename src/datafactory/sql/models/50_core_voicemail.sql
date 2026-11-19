-- One row per voicemail. `audio_snapshot_id` + `audio_path` locate the audio
-- file inside the vault: vault/<device>/<snapshot folder>/tree/<audio_path>.

CREATE OR REPLACE TABLE core.voicemail AS
WITH obs AS (
    SELECT *, CAST(floor(epoch(received_at)) AS BIGINT) AS epoch_s
    FROM stg.voicemail_obs
)
SELECT
    md5(concat_ws('|', coalesce(sender, ''), epoch_s))             AS voicemail_id,
    sender,
    min(received_at)                                               AS received_at,
    max(duration_s)                                                AS duration_s,
    arg_max(snapshot_id, audio_path IS NOT NULL)                   AS audio_snapshot_id,
    arg_max(audio_path, audio_path IS NOT NULL)                    AS audio_path,
    arg_max(transcript, transcript IS NOT NULL)                    AS transcript,
    bool_or(trashed)                                               AS trashed,
    list_sort(list_distinct(list(device_id)))                      AS seen_on,
    count(*)                                                       AS n_observations
FROM obs
GROUP BY sender, epoch_s;

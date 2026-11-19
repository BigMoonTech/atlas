-- One row per real-world message, no matter how many devices or snapshots saw it.
--
-- Two observations are the same message when they share conversation,
-- direction, second-of-send and body. `occ` keeps genuine repeats apart
-- ("ok" sent twice in the same second stays two messages), while the same
-- export ingested twice, or history that migrated from one phone to the
-- next, collapses to one.
--
-- core.message_source is the bridge from an observation in one snapshot to
-- the message it became; attachments use it to find their message.

-- What each phone saw, read as the owner's. A phone leaves its own number out of
-- a thread but does not know the owner's other numbers: on the iPhone, a thread
-- with one person and the owner's Android number looks like a group of two, and
-- what the Android sent looks like someone else's words. core.own_handle lists
-- every handle that is the owner's. Here those are taken out of the participants
-- (unless nobody else is left: a note to oneself stays a thread with oneself),
-- and what one of them sent, the owner sent. With no own handles known, this is
-- stg.message_obs unchanged, keys included.
CREATE OR REPLACE VIEW core.message_seen AS
WITH mine AS (
    SELECT coalesce(list(handle), CAST([] AS VARCHAR[])) AS own FROM core.own_handle
),
told AS (
    SELECT o.*, m.own,
           [x FOR x IN o.participants IF NOT list_contains(m.own, x)] AS others
    FROM stg.message_obs o, mine m
)
SELECT snapshot_id, device_id, source_type, source_pk, sent_at,
       CASE WHEN list_contains(own, sender) THEN 'out' ELSE direction END AS direction,
       service, kind,
       CASE WHEN list_contains(own, sender) THEN NULL ELSE sender END AS sender,
       CASE WHEN len(others) > 0 THEN others ELSE participants END AS participants,
       CASE WHEN len(others) > 0 AND len(others) < len(participants)
            THEN md5(array_to_string(list_sort(list_distinct(others)), ','))
            ELSE conversation_key END AS conversation_key,
       body, n_attachments, extra
FROM told;

CREATE OR REPLACE TABLE core.message_source AS
WITH obs AS (
    SELECT *,
           CAST(floor(epoch(sent_at)) AS BIGINT) AS epoch_s,
           md5(coalesce(trim(body), ''))         AS body_hash
    FROM core.message_seen
),
numbered AS (
    SELECT *,
           row_number() OVER (
               PARTITION BY snapshot_id, conversation_key, direction, epoch_s, body_hash
               ORDER BY source_pk
           ) AS occ
    FROM obs
)
SELECT md5(concat_ws('|', conversation_key, direction, epoch_s, body_hash, occ)) AS message_id,
       snapshot_id, device_id, source_pk, conversation_key, direction, sent_at,
       kind, sender, body, n_attachments, service
FROM numbered;

CREATE OR REPLACE TABLE core.message AS
SELECT
    message_id,
    any_value(conversation_key)                    AS conversation_key,
    any_value(direction)                           AS direction,
    min(sent_at)                                   AS sent_at,
    any_value(kind)                                AS kind,
    any_value(sender)                              AS sender,
    any_value(body)                                AS body,
    max(n_attachments)                             AS n_attachments,
    list_sort(list_distinct(list(service)))        AS services,
    list_sort(list_distinct(list(device_id)))      AS seen_on,
    count(*)                                       AS n_observations
FROM core.message_source
GROUP BY message_id;

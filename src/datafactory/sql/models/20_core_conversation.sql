-- A conversation is a set of participants (excluding me, on whichever of my numbers). The same people
-- talking on a different phone, or over a different service, are the same
-- conversation.

CREATE OR REPLACE TABLE core.conversation_participant AS
SELECT DISTINCT conversation_key, unnest(participants) AS handle
FROM core.message_seen;

CREATE OR REPLACE TABLE core.conversation AS
WITH named AS (
    SELECT cp.conversation_key,
           cp.handle,
           coalesce(p.display_name, cp.handle) AS label
    FROM core.conversation_participant cp
    LEFT JOIN core.person_handle ph ON ph.handle = cp.handle
    LEFT JOIN core.person p ON p.person_id = ph.person_id
),
keys AS (
    SELECT conversation_key, min(sent_at) AS first_at, max(sent_at) AS last_at, count(*) AS n_messages
    FROM core.message
    GROUP BY conversation_key
)
SELECT
    k.conversation_key,
    count(n.handle) AS n_participants,
    CASE count(n.handle) WHEN 0 THEN 'unknown' WHEN 1 THEN 'direct' ELSE 'group' END AS kind,
    coalesce(string_agg(DISTINCT n.label, ', ' ORDER BY n.label), '(unknown)') AS title,
    any_value(k.first_at)   AS first_at,
    any_value(k.last_at)    AS last_at,
    any_value(k.n_messages) AS n_messages
FROM keys k
LEFT JOIN named n ON n.conversation_key = k.conversation_key
GROUP BY k.conversation_key;

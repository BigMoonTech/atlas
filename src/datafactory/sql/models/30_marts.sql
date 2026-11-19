-- Friendly, query-ready views. Start here when asking questions.

-- Every message with names filled in.
CREATE OR REPLACE VIEW mart.message AS
SELECT
    m.message_id,
    m.sent_at,
    m.direction,
    m.kind,
    c.kind  AS conversation_kind,
    c.title AS conversation,
    CASE WHEN m.direction = 'out' THEN 'me'
         ELSE coalesce(sp.display_name, m.sender, '(unknown)') END AS sender_name,
    m.body,
    m.n_attachments,
    m.services,
    m.seen_on,
    m.n_observations,
    m.conversation_key
FROM core.message m
JOIN core.conversation c ON c.conversation_key = m.conversation_key
LEFT JOIN core.person_handle sph ON sph.handle = m.sender
LEFT JOIN core.person sp ON sp.person_id = sph.person_id;

-- Who is in each conversation, resolved to a person where the contacts allow.
CREATE OR REPLACE VIEW mart.conversation_party AS
SELECT
    cp.conversation_key,
    cp.handle,
    ph.person_id,
    coalesce(p.display_name, cp.handle) AS party_name
FROM core.conversation_participant cp
LEFT JOIN core.person_handle ph ON ph.handle = cp.handle
LEFT JOIN core.person p ON p.person_id = ph.person_id;

-- Daily activity per person across all of their numbers and emails
-- (one-to-one conversations only).
CREATE OR REPLACE VIEW mart.person_day AS
SELECT
    cp.party_name                                   AS person,
    CAST(date_trunc('day', m.sent_at) AS DATE)      AS day,
    count(*) FILTER (WHERE m.direction = 'in')      AS received,
    count(*) FILTER (WHERE m.direction = 'out')     AS sent,
    min(m.sent_at)                                  AS first_at,
    max(m.sent_at)                                  AS last_at
FROM mart.message m
JOIN mart.conversation_party cp ON cp.conversation_key = m.conversation_key
WHERE m.conversation_kind = 'direct' AND m.kind = 'message'
GROUP BY ALL;

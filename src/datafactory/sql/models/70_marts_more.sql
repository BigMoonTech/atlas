-- Calls and voicemails with names filled in, a media view, and one unified
-- stream of contact events for timeline questions.

CREATE OR REPLACE VIEW mart.call AS
SELECT c.call_id, c.started_at, c.direction, c.duration_s,
       coalesce(p.display_name, c.handle, '(unknown)') AS party_name,
       c.handle, ph.person_id, c.seen_on
FROM core.call c
LEFT JOIN core.person_handle ph ON ph.handle = c.handle
LEFT JOIN core.person p ON p.person_id = ph.person_id;

CREATE OR REPLACE VIEW mart.voicemail AS
SELECT v.voicemail_id, v.received_at, v.duration_s,
       coalesce(p.display_name, v.sender, '(unknown)') AS party_name,
       v.sender AS handle, ph.person_id, v.transcript, v.trashed,
       v.audio_path,
       CASE WHEN v.audio_path IS NOT NULL THEN s.home_path || '/' || v.audio_path END AS audio_home_path,
       v.seen_on
FROM core.voicemail v
LEFT JOIN meta.snapshot s ON s.snapshot_id = v.audio_snapshot_id
LEFT JOIN core.person_handle ph ON ph.handle = v.sender
LEFT JOIN core.person p ON p.person_id = ph.person_id;

-- Any catalogued image or video file (includes thumbnails and derivatives).
-- For the real photo library with capture dates and GPS, use mart.photo.
CREATE OR REPLACE VIEW mart.media AS
SELECT f.device_id, f.kind, f.path, f.size, coalesce(f.created_at, f.modified_at) AS taken_or_saved_at,
       f.snapshot_id, s.home_path || '/' || f.path AS home_path
FROM core.file f JOIN meta.snapshot s ON s.snapshot_id = f.snapshot_id
WHERE f.kind IN ('image', 'video');

-- The photo library. home_path locates the original under FACTORY_HOME.
CREATE OR REPLACE VIEW mart.photo AS
SELECT p.device_id, p.asset_id, p.taken_at, p.kind, p.latitude, p.longitude,
       p.latitude IS NOT NULL AS has_gps, p.width, p.height, p.duration_s, p.favorite, p.hidden,
       CASE WHEN p.path IS NOT NULL THEN s.home_path || '/' || p.path END AS home_path
FROM core.photo p JOIN meta.snapshot s ON s.snapshot_id = p.snapshot_id;

-- Message attachments with the message they belong to.
CREATE OR REPLACE VIEW mart.attachment AS
SELECT a.message_id, a.seq, a.kind, a.mime, a.name, a.size, a.home_path,
       a.home_path IS NOT NULL AS held_locally,
       m.sent_at, m.direction, m.conversation, m.sender_name, m.conversation_key
FROM core.attachment a JOIN mart.message m ON m.message_id = a.message_id;

-- Every dated interaction with another party, in one place.
CREATE OR REPLACE VIEW mart.event AS
SELECT sent_at AS at, 'message' AS event, direction, conversation AS party,
       conversation_kind AS detail, message_id AS id
FROM mart.message WHERE kind = 'message'
UNION ALL
SELECT started_at, 'call', direction, party_name, CAST(duration_s AS VARCHAR) || ' s', call_id
FROM mart.call
UNION ALL
SELECT received_at, 'voicemail', 'in', party_name, CAST(round(duration_s) AS VARCHAR) || ' s', voicemail_id
FROM mart.voicemail;

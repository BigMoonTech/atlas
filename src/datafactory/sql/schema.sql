-- Layers:
--   meta   bookkeeping about what has been loaded
--   stg    one row per observation, per snapshot, straight from a parser
--   core   deduplicated, source-agnostic entities (built by sql/models)
--   mart   friendly views for questions and analytics (built by sql/models)

CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS mart;

CREATE TABLE IF NOT EXISTS meta.snapshot (
    snapshot_id   VARCHAR PRIMARY KEY,
    device_id     VARCHAR NOT NULL,
    source_type   VARCHAR NOT NULL,
    sha256        VARCHAR NOT NULL,
    original_name VARCHAR,
    registered_at TIMESTAMPTZ,
    loaded_at     TIMESTAMPTZ,
    n_messages    BIGINT,
    n_contacts    BIGINT,
    n_calls       BIGINT,
    n_voicemails  BIGINT,
    n_files       BIGINT,
    n_photos      BIGINT,
    n_attachments BIGINT,
    home_path     VARCHAR             -- the snapshot's file or tree, relative to FACTORY_HOME
);

ALTER TABLE meta.snapshot ADD COLUMN IF NOT EXISTS n_locations BIGINT;

CREATE TABLE IF NOT EXISTS stg.message_obs (
    snapshot_id      VARCHAR NOT NULL,
    device_id        VARCHAR NOT NULL,
    source_type      VARCHAR NOT NULL,
    source_pk        VARCHAR NOT NULL,
    sent_at          TIMESTAMPTZ NOT NULL,
    direction        VARCHAR NOT NULL,   -- 'in' | 'out'
    service          VARCHAR,            -- sms | mms | imessage | rcs
    kind             VARCHAR,            -- message | reaction | system
    sender           VARCHAR,            -- normalised handle, NULL when I sent it
    participants     VARCHAR[],          -- normalised handles, excluding me
    conversation_key VARCHAR NOT NULL,   -- md5 of the sorted participant set
    body             VARCHAR,
    n_attachments    INTEGER,
    extra            JSON
);

CREATE TABLE IF NOT EXISTS stg.contact_obs (
    snapshot_id  VARCHAR NOT NULL,
    device_id    VARCHAR NOT NULL,
    source_type  VARCHAR NOT NULL,
    display_name VARCHAR NOT NULL,
    handles      VARCHAR[]
);

CREATE TABLE IF NOT EXISTS stg.call_obs (
    snapshot_id VARCHAR NOT NULL,
    device_id   VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    source_pk   VARCHAR NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL,
    direction   VARCHAR NOT NULL,   -- in | out | missed | rejected | blocked | voicemail | unknown
    handle      VARCHAR,
    duration_s  INTEGER,
    extra       JSON
);

CREATE TABLE IF NOT EXISTS stg.voicemail_obs (
    snapshot_id VARCHAR NOT NULL,
    device_id   VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    source_pk   VARCHAR NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    sender      VARCHAR,
    duration_s  DOUBLE,
    audio_path  VARCHAR,            -- relative to the snapshot's tree in the vault
    transcript  VARCHAR,
    trashed     BOOLEAN,
    extra       JSON
);

CREATE TABLE IF NOT EXISTS stg.file_obs (
    snapshot_id VARCHAR NOT NULL,
    device_id   VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    path        VARCHAR NOT NULL,   -- relative to the snapshot's tree in the vault
    size        BIGINT,
    modified_at TIMESTAMPTZ,
    created_at  TIMESTAMPTZ,
    kind        VARCHAR,            -- image | video | audio | document | database | other
    extra       JSON
);

CREATE TABLE IF NOT EXISTS stg.photo_obs (
    snapshot_id VARCHAR NOT NULL,
    device_id   VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    asset_id    VARCHAR NOT NULL,
    taken_at    TIMESTAMPTZ,
    kind        VARCHAR,            -- image | video
    path        VARCHAR,            -- relative to the snapshot's tree; NULL if only in the cloud
    latitude    DOUBLE,
    longitude   DOUBLE,
    width       INTEGER,
    height      INTEGER,
    duration_s  DOUBLE,
    favorite    BOOLEAN,
    hidden      BOOLEAN,
    extra       JSON
);

CREATE TABLE IF NOT EXISTS stg.attachment_obs (
    snapshot_id VARCHAR NOT NULL,
    device_id   VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    message_pk  VARCHAR NOT NULL,   -- source_pk of the owning message in the same snapshot
    seq         INTEGER NOT NULL,
    mime        VARCHAR,
    name        VARCHAR,
    size        BIGINT,
    home_path   VARCHAR,            -- relative to FACTORY_HOME; NULL if not held locally
    extra       JSON
);

CREATE TABLE IF NOT EXISTS stg.location_obs (
    snapshot_id VARCHAR NOT NULL,
    device_id   VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    source_pk   VARCHAR NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL,
    ended_at    TIMESTAMPTZ,        -- visits and moves cover a span
    latitude    DOUBLE NOT NULL,
    longitude   DOUBLE NOT NULL,
    kind        VARCHAR NOT NULL,   -- visit | move | path | workout
    accuracy_m  DOUBLE,
    label       VARCHAR,
    extra       JSON
);

-- Reference data, not personal: towns and cities for naming a coordinate.
-- Empty until `factory places install` is run; everything works without it.
CREATE SCHEMA IF NOT EXISTS ref;
CREATE TABLE IF NOT EXISTS ref.city (
    name       VARCHAR NOT NULL,
    region     VARCHAR,            -- state or province
    country    VARCHAR,            -- ISO code
    latitude   DOUBLE NOT NULL,
    longitude  DOUBLE NOT NULL,
    population BIGINT
);

CREATE TABLE IF NOT EXISTS core.person (
    person_id    VARCHAR PRIMARY KEY,
    display_name VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS core.person_handle (
    handle    VARCHAR PRIMARY KEY,
    person_id VARCHAR NOT NULL
);

-- The owner's own numbers and addresses on any phone (datafactory/me.py). Rewritten by every build.
CREATE TABLE IF NOT EXISTS core.own_handle (
    handle VARCHAR PRIMARY KEY
);

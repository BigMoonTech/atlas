"""The warehouse: a single DuckDB file, fully derived from the vault."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

import duckdb

from . import me
from .config import Config
from .models import (
    AttachmentObs, CallObs, ContactObs, FileObs, LocationObs, MessageObs, PhotoObs, VoicemailObs,
)
from .vault import Snapshot

SQL_DIR = Path(__file__).parent / "sql"

# How each observation type lands in staging: table, the JSON columns the
# parser emits, and the SELECT list that shapes them into the table's columns.
_SPECS = {
    MessageObs: (
        "messages", "stg.message_obs",
        {"source_pk": "VARCHAR", "sent_ms": "BIGINT", "direction": "VARCHAR", "service": "VARCHAR",
         "kind": "VARCHAR", "sender": "VARCHAR", "participants": "VARCHAR[]", "body": "VARCHAR",
         "n_attachments": "INTEGER", "extra": "JSON"},
        """source_pk, to_timestamp(sent_ms / 1000.0), direction, service, kind, sender, participants,
           md5(array_to_string(list_sort(list_distinct(participants)), ',')), body, n_attachments, extra""",
    ),
    ContactObs: (
        "contacts", "stg.contact_obs",
        {"display_name": "VARCHAR", "handles": "VARCHAR[]"},
        "display_name, handles",
    ),
    CallObs: (
        "calls", "stg.call_obs",
        {"source_pk": "VARCHAR", "started_ms": "BIGINT", "direction": "VARCHAR", "handle": "VARCHAR",
         "duration_s": "INTEGER", "extra": "JSON"},
        "source_pk, to_timestamp(started_ms / 1000.0), direction, handle, duration_s, extra",
    ),
    VoicemailObs: (
        "voicemails", "stg.voicemail_obs",
        {"source_pk": "VARCHAR", "received_ms": "BIGINT", "sender": "VARCHAR", "duration_s": "DOUBLE",
         "audio_path": "VARCHAR", "transcript": "VARCHAR", "trashed": "BOOLEAN", "extra": "JSON"},
        """source_pk, to_timestamp(received_ms / 1000.0), sender, duration_s, audio_path, transcript,
           trashed, extra""",
    ),
    PhotoObs: (
        "photos", "stg.photo_obs",
        {"asset_id": "VARCHAR", "taken_ms": "BIGINT", "kind": "VARCHAR", "path": "VARCHAR",
         "latitude": "DOUBLE", "longitude": "DOUBLE", "width": "INTEGER", "height": "INTEGER",
         "duration_s": "DOUBLE", "favorite": "BOOLEAN", "hidden": "BOOLEAN", "extra": "JSON"},
        """asset_id, to_timestamp(taken_ms / 1000.0), kind, path, latitude, longitude, width, height,
           duration_s, favorite, hidden, extra""",
    ),
    AttachmentObs: (
        "attachments", "stg.attachment_obs",
        {"message_pk": "VARCHAR", "seq": "INTEGER", "mime": "VARCHAR", "name": "VARCHAR",
         "size": "BIGINT", "home_path": "VARCHAR", "extra": "JSON"},
        "message_pk, seq, mime, name, size, home_path, extra",
    ),
    LocationObs: (
        "locations", "stg.location_obs",
        {"source_pk": "VARCHAR", "at_ms": "BIGINT", "end_ms": "BIGINT", "latitude": "DOUBLE",
         "longitude": "DOUBLE", "kind": "VARCHAR", "accuracy_m": "DOUBLE", "label": "VARCHAR", "extra": "JSON"},
        """source_pk, to_timestamp(at_ms / 1000.0), to_timestamp(end_ms / 1000.0), latitude, longitude,
           kind, accuracy_m, label, extra""",
    ),
    FileObs: (
        "files", "stg.file_obs",
        {"path": "VARCHAR", "size": "BIGINT", "modified_ms": "BIGINT", "created_ms": "BIGINT",
         "kind": "VARCHAR", "extra": "JSON"},
        "path, size, to_timestamp(modified_ms / 1000.0), to_timestamp(created_ms / 1000.0), kind, extra",
    ),
}


def connect(cfg: Config) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(cfg.db_path))
    os.chmod(cfg.db_path, 0o600)
    con.execute(f"SET TimeZone = '{cfg.timezone}'")
    con.execute((SQL_DIR / "schema.sql").read_text())
    return con


def load_snapshot(
    con: duckdb.DuckDBPyConnection,
    cfg: Config,
    snap: Snapshot,
    observations: Iterable,
) -> dict[str, int]:
    """Replace everything staged for this snapshot with `observations`."""
    counts = {label: 0 for label, *_ in _SPECS.values()}
    tmp_root = cfg.home / "tmp"
    tmp_root.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmp_root) as tmp:
        handles = {kind: open(Path(tmp) / f"{spec[0]}.ndjson", "w") for kind, spec in _SPECS.items()}
        try:
            for obs in observations:
                kind = type(obs)
                handles[kind].write(json.dumps(asdict(obs), ensure_ascii=False) + "\n")
                counts[_SPECS[kind][0]] += 1
        finally:
            for fh in handles.values():
                fh.close()

        ident = [snap.snapshot_id, snap.device_id, snap.source_type]
        con.execute("BEGIN")
        try:
            for label, table, columns, select in _SPECS.values():
                con.execute(f"DELETE FROM {table} WHERE snapshot_id = ?", [snap.snapshot_id])
                if counts[label]:
                    cols = "{" + ", ".join(f"'{k}': '{v}'" for k, v in columns.items()) + "}"
                    source = Path(tmp) / f"{label}.ndjson"
                    con.execute(
                        f"""INSERT INTO {table} SELECT ?, ?, ?, {select}
                            FROM read_json('{source}', format = 'newline_delimited', columns = {cols})""",
                        ident,
                    )
            con.execute("DELETE FROM meta.snapshot WHERE snapshot_id = ?", [snap.snapshot_id])
            con.execute(
                """INSERT INTO meta.snapshot (snapshot_id, device_id, source_type, sha256, original_name,
                       registered_at, loaded_at, n_messages, n_contacts, n_calls, n_voicemails, n_files,
                       n_photos, n_attachments, home_path, n_locations)
                   VALUES (?, ?, ?, ?, ?, ?, now(), ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [*ident, snap.sha256, snap.original_name, snap.registered_at,
                 counts["messages"], counts["contacts"], counts["calls"], counts["voicemails"],
                 counts["files"], counts["photos"], counts["attachments"],
                 snap.file.relative_to(cfg.home).as_posix(), counts["locations"]],
            )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    return counts


def _resolve_people(con: duckdb.DuckDBPyConnection) -> None:
    """Merge contact cards that share any handle into one person (union-find).

    A person reachable at a phone number on one device and an email on another
    becomes a single row as long as one contact card somewhere lists both.
    Cards are never merged on name alone: two different people can share a name.
    """
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    cards = con.execute("SELECT display_name, handles FROM stg.contact_obs").fetchall()
    for _, handles in cards:
        for handle in handles[1:]:
            parent[find(handle)] = find(handles[0])
        if handles:
            find(handles[0])

    names: dict[str, Counter] = defaultdict(Counter)
    for name, handles in cards:
        if handles:
            names[find(handles[0])][name] += 1
    members: dict[str, list[str]] = defaultdict(list)
    for handle in parent:
        members[find(handle)].append(handle)

    people, links = [], []
    for root, handles in members.items():
        person_id = "p_" + hashlib.md5(min(handles).encode()).hexdigest()[:12]
        best = max(names[root].items(), key=lambda kv: (kv[1], len(kv[0]), kv[0]))[0]
        people.append((person_id, best))
        links.extend((handle, person_id) for handle in handles)

    con.execute("DELETE FROM core.person_handle")
    con.execute("DELETE FROM core.person")
    if people:
        con.executemany("INSERT INTO core.person VALUES (?, ?)", people)
        con.executemany("INSERT INTO core.person_handle VALUES (?, ?)", links)


def build(con: duckdb.DuckDBPyConnection, cfg: Config | None = None) -> None:
    """Rebuild core and mart from whatever is staged. `cfg` says which numbers are the owner's own
    (datafactory/me.py); without it nobody's are, and every phone's account of a thread stands as it is."""
    _resolve_people(con)
    me.bake(con, cfg)
    for model in sorted((SQL_DIR / "models").glob("*.sql")):
        con.execute(model.read_text())

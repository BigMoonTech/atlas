"""iPhone: the Messages database (`Library/SMS/sms.db`) from a local backup.

One file holds iMessage, SMS and RCS. Newer iOS versions leave `message.text`
NULL and keep the body in `attributedBody`, a typedstream blob, so that is
decoded here as a fallback.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Iterator

from ..models import AttachmentObs, ContactObs, MessageObs
from ..normalize import normalize_handle, normalize_handles

_APPLE_EPOCH = 978_307_200  # 2001-01-01T00:00:00Z as unix seconds
_OPTIONAL = ("attributedBody", "associated_message_type", "item_type", "cache_has_attachments")


def decode_attributed_body(blob: bytes | None) -> str | None:
    """Pull the plain text out of an NSAttributedString typedstream.

    Heuristic: the text is the first NSString payload, length-prefixed with a
    1-byte length, or 0x81 + 2 bytes, or 0x82 + 4 bytes (little endian).
    Validate against a real backup before trusting it for edge cases.
    """
    if not blob:
        return None
    marker = blob.find(b"NSString")
    if marker < 0:
        return None
    rest = blob[marker + len(b"NSString") + 5 :]
    if not rest:
        return None
    if rest[0] == 0x81:
        length, start = int.from_bytes(rest[1:3], "little"), 3
    elif rest[0] == 0x82:
        length, start = int.from_bytes(rest[1:5], "little"), 5
    else:
        length, start = rest[0], 1
    return rest[start : start + length].decode("utf-8", errors="replace") or None


def _unix_ms(apple_date: int | None) -> int | None:
    if apple_date is None:
        return None
    seconds = apple_date / 1e9 if abs(apple_date) > 10**11 else apple_date
    return int((seconds + _APPLE_EPOCH) * 1000)


def parse(
    path: Path, device: dict, region: str, scratch: Path | None = None
) -> Iterator[MessageObs | ContactObs]:
    own = set(device.get("own_handles", []))
    # Work on a scratch copy so the vault copy (and any WAL) is never modified.
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        for src in path.parent.glob(path.name + "*"):
            copy = Path(tmp) / src.name
            shutil.copyfile(src, copy)
            os.chmod(copy, 0o600)
        con = sqlite3.connect(Path(tmp) / path.name)
        try:
            yield from _read(con, own, region, device.get("locate_attachment"))
        finally:
            con.close()


def _read(
    con: sqlite3.Connection, own: set[str], region: str, locate=None
) -> Iterator[MessageObs | AttachmentObs]:
    present = {row[1] for row in con.execute("PRAGMA table_info(message)")}
    optional = ", ".join(f"m.{c}" if c in present else f"NULL AS {c}" for c in _OPTIONAL)

    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    attachments = (
        "(SELECT count(*) FROM message_attachment_join WHERE message_id = m.ROWID)"
        if "message_attachment_join" in tables
        else "NULL"
    )

    chat_members: dict[int, list[str]] = {}
    for chat_id, handle in con.execute(
        "SELECT chj.chat_id, h.id FROM chat_handle_join chj JOIN handle h ON h.ROWID = chj.handle_id"
    ):
        chat_members.setdefault(chat_id, []).append(handle)

    rows = con.execute(
        f"""
        SELECT m.ROWID, m.guid, m.text, m.date, m.is_from_me, m.service, h.id,
               (SELECT MIN(chat_id) FROM chat_message_join WHERE message_id = m.ROWID),
               {optional}, {attachments}
        FROM message m LEFT JOIN handle h ON h.ROWID = m.handle_id
        ORDER BY m.ROWID
        """
    )
    for rowid, guid, text, date, from_me, service, handle, chat_id, blob, assoc, item, has_att, n_att in rows:
        sent_ms = _unix_ms(date)
        if sent_ms is None:
            continue
        if assoc and 2000 <= assoc < 4000:
            kind = "reaction"
        elif item:
            kind = "system"
        else:
            kind = "message"
        raw_members = chat_members.get(chat_id) or ([handle] if handle else [])
        yield MessageObs(
            source_pk=guid or f"rowid:{rowid}",
            sent_ms=sent_ms,
            direction="out" if from_me else "in",
            service=(service or "unknown").lower(),
            participants=normalize_handles(raw_members, region, exclude=own),
            sender=None if from_me else normalize_handle(handle, region),
            body=text or decode_attributed_body(blob),
            kind=kind,
            n_attachments=n_att if n_att is not None else (1 if has_att else 0),
        )

    if {"attachment", "message_attachment_join"} <= tables:
        seq: dict[str, int] = {}
        rows = con.execute(
            """SELECT m.ROWID, m.guid, a.filename, a.mime_type, a.transfer_name, a.total_bytes
               FROM message_attachment_join j
               JOIN message m ON m.ROWID = j.message_id
               JOIN attachment a ON a.ROWID = j.attachment_id
               ORDER BY m.ROWID, a.ROWID"""
        )
        for rowid, guid, filename, mime, name, size in rows:
            pk = guid or f"rowid:{rowid}"
            seq[pk] = seq.get(pk, -1) + 1
            yield AttachmentObs(
                message_pk=pk,
                seq=seq[pk],
                mime=mime,
                name=name,
                size=size or None,
                home_path=locate(filename) if locate else None,
            )

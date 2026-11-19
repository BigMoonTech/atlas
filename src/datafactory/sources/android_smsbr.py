"""Android: "SMS Backup & Restore" XML export (SMS + MMS).

The XML mirrors Android's telephony provider, which is the only message store
an unrooted phone exposes. Known blind spot: Google Messages keeps RCS chats
in private storage, and sent RCS messages in particular may be absent. The
`factory audit` command exists to surface that.
"""

from __future__ import annotations

import binascii
import hashlib
import mimetypes
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterator

from ..models import AttachmentObs, CallObs, ContactObs, MessageObs
from ..normalize import normalize_handle, normalize_handles

# Telephony provider constants.
_SMS_IN, _SMS_DRAFT = "1", "3"
_MMS_IN, _MMS_DRAFT = "1", "3"
_ADDR_FROM = "137"
_NON_ATTACHMENT_TYPES = {"text/plain", "application/smil"}


def _mms_service(content_type: str | None, transaction_id: str | None, incoming: bool) -> str:
    """Tell RCS chats apart from true MMS, as far as the export allows.

    Google Messages mirrors RCS chats into the MMS store (its rows carry a
    `proto:` transaction id). Learned from a real export, which has no RCS flag:
      - received chat messages keep their bare content type (text/plain, image/jpeg, ...)
      - received true MMS arrive as a WAP multipart container
      - everything it sent is written as a multipart container, chat or not,
        so sent messages cannot be told apart: 'rcs_or_mms'.
    """
    multipart = content_type in (None, "", "null") or content_type.startswith("application/vnd.wap.multipart")
    if not multipart:
        return "rcs"
    if not incoming and (transaction_id or "").startswith("proto:"):
        return "rcs_or_mms"
    return "mms"


_NOT_BASE64 = bytes(set(range(256)) - set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="))


class _AttachmentStripper:
    """Read-only stream that swaps every `data="<base64>"` for `data_len="<n>"`.

    Exports with media embed each attachment as one base64 attribute. A single
    video can exceed a gigabyte, which is more than the XML parser can hold in
    one token ("out of memory"). So the payload never reaches the parser: only
    its length does. Base64 never contains a double quote, and a literal quote
    inside any other attribute is escaped as &quot;, so the marker cannot
    match by accident.

    With `sink` set, each payload is decoded straight to `<sink>/<n>.part`
    (n = 1 for the first payload in the file, and so on) unless `skip`
    already contains n.
    """

    _MARK = b' data="'

    def __init__(self, raw, chunk_size: int = 1 << 20, sink: Path | None = None, skip=()):
        self._raw, self._chunk = raw, chunk_size
        self._held = b""  # tail that might be the start of a marker
        self._skipping, self._skipped = False, 0
        self._sink, self._skip, self._index = sink, set(skip), 0
        self._out, self._rem = None, b""

    def _begin(self) -> None:
        self._index += 1
        self._rem = b""
        if self._sink is not None and self._index not in self._skip:
            self._out = open(self._sink / f"{self._index:06d}.part", "wb")

    def _feed(self, payload: bytes) -> None:
        if self._out is not None:
            data = self._rem + payload.translate(None, _NOT_BASE64)
            cut = len(data) - len(data) % 4
            self._out.write(binascii.a2b_base64(data[:cut]))
            self._rem = data[cut:]

    def _end(self) -> None:
        if self._out is not None:
            if self._rem:
                self._out.write(binascii.a2b_base64(self._rem + b"=" * (-len(self._rem) % 4)))
            self._out.close()
            self._out = None

    def read(self, _size: int = -1) -> bytes:
        out: list[bytes] = []
        while not any(out):
            chunk = self._raw.read(self._chunk)
            if not chunk:
                self._end()
                out.append(self._held)
                self._held = b""
                break
            data, pos = self._held + chunk, 0
            self._held = b""
            while pos < len(data):
                if self._skipping:
                    end = data.find(b'"', pos)
                    stop = len(data) if end < 0 else end
                    self._feed(data[pos:stop])
                    self._skipped += stop - pos
                    if end < 0:
                        pos = len(data)
                    else:
                        self._end()
                        out.append(b'%d"' % self._skipped)
                        self._skipping, self._skipped, pos = False, 0, end + 1
                    continue
                start = data.find(self._MARK, pos)
                if start < 0:
                    keep = max(pos, len(data) - len(self._MARK) + 1)
                    out.append(data[pos:keep])
                    self._held, pos = data[keep:], len(data)
                else:
                    out.append(data[pos:start] + b' data_len="')
                    self._begin()
                    self._skipping, pos = True, start + len(self._MARK)
        return b"".join(out)


def _elements(path: Path, sink: Path | None = None, skip=()):
    with open(path, "rb") as raw:
        yield from ET.iterparse(_AttachmentStripper(raw, sink=sink, skip=skip), events=("end",))


def _extension(content_type: str | None, name: str | None) -> str:
    suffix = Path(name).suffix.lower() if name else ""
    if re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
        return suffix
    return mimetypes.guess_extension(content_type or "") or ".bin"


def _text(value: str | None) -> str | None:
    return None if value in (None, "", "null") else value


def _millis(value: str | None) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n * 1000 if n < 10**11 else n  # some MMS rows are in seconds


def _digest(*parts: str | None) -> str:
    return hashlib.md5("|".join(p or "" for p in parts).encode()).hexdigest()[:10]


def parse(path: Path, device: dict, region: str, scratch: Path | None = None) -> Iterator[MessageObs | ContactObs]:
    own = set(device.get("own_handles", []))
    names: dict[str, str] = {}

    def remember(addresses: list[str], contact_name: str | None) -> None:
        name = _text(contact_name)
        if not name or name == "(Unknown)":
            return
        labels = [n.strip() for n in name.split(",")] if len(addresses) > 1 else [name]
        if len(labels) != len(addresses):
            return
        for address, label in zip(addresses, labels):
            handle = normalize_handle(address, region)
            if handle and handle not in own and label != "(Unknown)":
                names.setdefault(handle, label)

    # Attachments are unpacked to `extract_dir` as they stream past. Files from
    # an earlier run are kept, so reloading the same export does not rewrite them.
    home, sink = device.get("home"), device.get("extract_dir")
    have: dict[int, Path] = {}
    if sink is not None:
        sink.mkdir(parents=True, exist_ok=True)
        for old in sink.glob("*.part"):
            old.unlink()  # left behind by an interrupted run
        have = {int(p.stem): p for p in sink.iterdir() if p.stem.isdigit()}
    payload_index = 0

    for _, el in _elements(path, sink=sink, skip=have):
        if el.tag == "sms":
            box, sent_ms = el.get("type"), _millis(el.get("date"))
            address = el.get("address")
            if box != _SMS_DRAFT and sent_ms is not None:
                handle = normalize_handle(address, region)
                body = _text(el.get("body"))
                incoming = box == _SMS_IN
                remember([address or ""], el.get("contact_name"))
                yield MessageObs(
                    source_pk=f"sms:{sent_ms}:{box}:{_digest(address, body)}",
                    sent_ms=sent_ms,
                    direction="in" if incoming else "out",
                    service="sms",
                    participants=[handle] if handle and handle not in own else [],
                    sender=handle if incoming else None,
                    body=body,
                    extra={"failed": True} if box == "5" else {},
                )
            el.clear()
        elif el.tag == "mms":
            box, sent_ms = el.get("msg_box"), _millis(el.get("date"))
            # Every payload in the file is numbered in order, so count them all,
            # including those on messages that are skipped below.
            files: list[tuple[int, int, object]] = []
            for seq, part in enumerate(el.iter("part")):
                if part.get("data_len") is not None:
                    payload_index += 1
                    files.append((seq, payload_index, part))
            if box != _MMS_DRAFT and sent_ms is not None:
                addrs = [(a.get("address"), a.get("type")) for a in el.iter("addr")]
                raw_all = [a for a, _ in addrs] or (el.get("address") or "").split("~")
                incoming = box == _MMS_IN
                sender = None
                if incoming:
                    froms = [a for a, t in addrs if t == _ADDR_FROM]
                    sender = normalize_handle(froms[0], region) if froms else None
                parts = list(el.iter("part"))
                texts = [_text(p.get("text")) for p in parts if p.get("ct") == "text/plain"]
                body = "\n".join(t for t in texts if t) or None
                n_att = sum(1 for p in parts if p.get("ct") not in _NON_ATTACHMENT_TYPES)
                remember((el.get("address") or "").split("~"), el.get("contact_name"))
                extra = {"subject": s} if (s := _text(el.get("sub"))) else {}
                source_pk = f"mms:{sent_ms}:{box}:{_digest(el.get('m_id'), el.get('tr_id'), body)}"
                yield MessageObs(
                    source_pk=source_pk,
                    sent_ms=sent_ms,
                    direction="in" if incoming else "out",
                    service=_mms_service(el.get("ct_t"), el.get("tr_id"), incoming),
                    participants=normalize_handles(raw_all, region, exclude=own),
                    sender=sender,
                    body=body,
                    n_attachments=n_att,
                    extra=extra,
                )
                for seq, index, part in files:
                    name = _text(part.get("cl")) or _text(part.get("name")) or _text(part.get("fn"))
                    stored = have.get(index)
                    fresh = sink / f"{index:06d}.part" if sink is not None else None
                    if fresh is not None and fresh.exists():
                        stored = fresh.with_suffix(_extension(part.get("ct"), name))
                        fresh.rename(stored)
                    located = stored is not None and home is not None and stored.is_relative_to(home)
                    yield AttachmentObs(
                        message_pk=source_pk,
                        seq=seq,
                        mime=part.get("ct"),
                        name=name,
                        size=stored.stat().st_size if stored is not None
                        else int(part.get("data_len")) * 3 // 4,  # estimate, ignores padding
                        home_path=stored.relative_to(home).as_posix() if located else None,
                    )
            el.clear()

    for handle, name in names.items():
        yield ContactObs(display_name=name, handles=[handle])


_CALL_DIRECTIONS = {"1": "in", "2": "out", "3": "missed", "4": "voicemail", "5": "rejected", "6": "blocked"}


def parse_calls(
    path: Path, device: dict, region: str, scratch: Path | None = None
) -> Iterator[CallObs | ContactObs]:
    """The companion call-log export (`calls-*.xml`)."""
    names: dict[str, str] = {}
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag != "call":
            continue
        started_ms = _millis(el.get("date"))
        if started_ms is not None:
            number, kind = el.get("number"), el.get("type")
            handle = normalize_handle(number, region)
            name = _text(el.get("contact_name"))
            if handle and name and name != "(Unknown)":
                names.setdefault(handle, name)
            try:
                duration = int(el.get("duration") or 0)
            except ValueError:
                duration = 0
            yield CallObs(
                source_pk=f"call:{started_ms}:{kind}:{_digest(number)}",
                started_ms=started_ms,
                direction=_CALL_DIRECTIONS.get(kind, "unknown"),
                handle=handle,
                duration_s=duration,
            )
        el.clear()
    for handle, name in names.items():
        yield ContactObs(display_name=name, handles=[handle])

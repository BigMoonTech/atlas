"""The common shape every source parser emits.

A parser's whole job is to turn one device export into a stream of these
observations. Everything after that (dedup, people, conversations, marts) is
source-agnostic.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class MessageObs:
    source_pk: str  # stable id within the source export
    sent_ms: int  # unix epoch milliseconds, UTC
    direction: str  # 'in' | 'out'
    service: str  # 'sms' | 'mms' | 'imessage' | 'rcs' | ...
    participants: list[str]  # normalised handles of everyone except the device owner
    sender: str | None = None  # normalised handle; None when the owner sent it
    body: str | None = None
    kind: str = "message"  # 'message' | 'reaction' | 'system'
    n_attachments: int = 0
    extra: dict = field(default_factory=dict)


@dataclass
class ContactObs:
    display_name: str
    handles: list[str]  # normalised


@dataclass
class CallObs:
    source_pk: str
    started_ms: int
    direction: str  # 'in' | 'out' | 'missed' | 'rejected' | 'blocked' | 'voicemail' | 'unknown'
    handle: str | None
    duration_s: int = 0
    extra: dict = field(default_factory=dict)


@dataclass
class VoicemailObs:
    source_pk: str
    received_ms: int
    sender: str | None
    duration_s: float | None = None
    audio_path: str | None = None  # relative to the snapshot's tree
    transcript: str | None = None
    trashed: bool = False
    extra: dict = field(default_factory=dict)


@dataclass
class FileObs:
    path: str  # logical path, relative to the snapshot's tree
    size: int
    modified_ms: int | None = None
    created_ms: int | None = None
    kind: str = "other"
    extra: dict = field(default_factory=dict)


@dataclass
class PhotoObs:
    """One asset in a phone's photo library (not a thumbnail or derivative)."""

    asset_id: str
    taken_ms: int | None
    kind: str  # 'image' | 'video'
    path: str | None = None  # original file, relative to the snapshot's tree; None if only in the cloud
    latitude: float | None = None
    longitude: float | None = None
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
    favorite: bool = False
    hidden: bool = False
    extra: dict = field(default_factory=dict)


@dataclass
class AttachmentObs:
    """A file sent or received inside a message."""

    message_pk: str  # source_pk of the message it belongs to
    seq: int  # position within that message
    mime: str | None = None
    name: str | None = None
    size: int | None = None
    home_path: str | None = None  # relative to FACTORY_HOME; None if the bytes are not held locally
    extra: dict = field(default_factory=dict)


@dataclass
class LocationObs:
    """Where the device was. A `visit` and a `move` cover a span (end_ms); the rest are instants."""

    source_pk: str
    at_ms: int  # unix epoch milliseconds, UTC
    latitude: float
    longitude: float
    kind: str  # 'visit' | 'move' | 'path' | 'workout'
    end_ms: int | None = None
    accuracy_m: float | None = None
    label: str | None = None  # e.g. HOME, WORK, or how a move was made (WALKING, IN_PASSENGER_VEHICLE)
    extra: dict = field(default_factory=dict)


_KINDS = {
    "image": "jpg jpeg heic heif png gif webp dng tif tiff bmp raw",
    "video": "mov mp4 m4v 3gp avi mkv webm",
    "audio": "amr m4a mp3 wav aac caf ogg flac awb opus",
    "document": "pdf doc docx xls xlsx ppt pptx txt rtf csv md pages numbers key epub vcf ics eml",
    "database": "db sqlite sqlite3 sqlitedb storedata",
}
_KIND_BY_EXT = {ext: kind for kind, exts in _KINDS.items() for ext in exts.split()}


def file_kind(path: str) -> str:
    return _KIND_BY_EXT.get(path.rsplit(".", 1)[-1].lower() if "." in path else "", "other")

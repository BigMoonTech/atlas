"""Plain folders of files: recordings, downloads, documents, saved voicemails.

`folder` catalogues every file. `android-visualvoicemail` does the same and
also reads voicemails out of the Samsung/Google Visual Voicemail archive
folder, where each file is named `<caller>_<YYYYMMDDHHMMSS>_<n>.amr`.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

from ..models import FileObs, PhotoObs, VoicemailObs, file_kind
from ..normalize import normalize_handle

_VVM_NAME = re.compile(r"^(?P<caller>\+?\d{3,15})_(?P<stamp>\d{14})_\d+\.amr$")
# Bytes per 20 ms frame (including the 1-byte header), indexed by frame type.
_AMR_NB = [13, 14, 16, 18, 20, 21, 27, 32, 6, 1, 1, 1, 1, 1, 1, 1]
_AMR_WB = [18, 24, 33, 37, 41, 47, 51, 59, 61, 6, 1, 1, 1, 1, 1, 1]


def entries(src: Path) -> Iterator[tuple[Path, str]]:
    """(file, logical path) for everything under `src`, keeping the folder's own name."""
    for path in sorted(src.rglob("*")):
        if path.is_file() and not path.is_symlink():
            yield path, f"{src.name}/{path.relative_to(src).as_posix()}"


def amr_duration(path: Path) -> float | None:
    data = path.read_bytes()
    for magic, sizes in ((b"#!AMR-WB\n", _AMR_WB), (b"#!AMR\n", _AMR_NB)):
        if data.startswith(magic):
            pos, frames = len(magic), 0
            while pos < len(data):
                pos += sizes[(data[pos] >> 3) & 15]
                frames += 1
            return round(frames * 0.02, 2)
    return None


def _files(tree: Path) -> Iterator[FileObs]:
    for path in sorted(tree.rglob("*")):
        if path.is_file():
            stat = path.stat()
            rel = path.relative_to(tree).as_posix()
            yield FileObs(path=rel, size=stat.st_size, modified_ms=int(stat.st_mtime * 1000), kind=file_kind(rel))


_CAMERA_NAME = re.compile(r"(?:^|[_-])(?P<stamp>(?:19|20)\d{6}_\d{6})(?:\D|$)")


def _degrees(value, ref) -> float | None:
    try:
        d, m, s = (float(x) for x in value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return round((d + m / 60 + s / 3600) * (-1 if str(ref).upper() in ("S", "W") else 1), 6)


def read_exif(path: Path, tz: ZoneInfo) -> dict:
    """Capture time, GPS and size from an image's own metadata. Empty if unreadable."""
    try:
        from PIL import ExifTags, Image
    except ImportError:  # the 'dashboard' extra is not installed: catalogue files only
        return {}
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        with Image.open(path) as image:
            exif, out = image.getexif(), {"width": image.width, "height": image.height}
            detail, gps = exif.get_ifd(ExifTags.IFD.Exif), exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:  # not an image Pillow can open
        return {}
    stamp = detail.get(36867) or detail.get(36868) or exif.get(306)  # DateTimeOriginal, Digitized, DateTime
    if stamp:
        try:
            when = datetime.strptime(str(stamp)[:19], "%Y:%m:%d %H:%M:%S")
            offset = str(detail.get(36881) or "")  # OffsetTimeOriginal, e.g. -06:00
            if re.fullmatch(r"[+-]\d\d:\d\d", offset):
                when = datetime.fromisoformat(when.isoformat() + offset)
            else:
                when = when.replace(tzinfo=tz)
            out["taken_ms"] = int(when.timestamp() * 1000)
        except ValueError:
            pass
    lat, lon = _degrees(gps.get(2), gps.get(1)), _degrees(gps.get(4), gps.get(3))
    if lat is not None and lon is not None and not (lat == 0 and lon == 0):
        out["latitude"], out["longitude"] = lat, lon
    return out


def _photos(tree: Path, tz: ZoneInfo) -> Iterator[PhotoObs]:
    """Camera photos and videos: anything with a capture time in its metadata or its name."""
    for path in sorted(tree.rglob("*")):
        rel = path.relative_to(tree).as_posix()
        kind = file_kind(rel)
        if kind not in ("image", "video") or not path.is_file() or "/." in f"/{rel}":
            continue
        meta = read_exif(path, tz) if kind == "image" else {}
        if "taken_ms" not in meta and (named := _CAMERA_NAME.search(path.name)):
            try:
                when = datetime.strptime(named["stamp"], "%Y%m%d_%H%M%S").replace(tzinfo=tz)
                meta["taken_ms"] = int(when.timestamp() * 1000)
                meta["time_from"] = "filename, assumed local time"
            except ValueError:
                pass
        if "taken_ms" not in meta:
            continue  # a download or a screenshot with no capture time: stays a plain file
        yield PhotoObs(
            asset_id=rel, taken_ms=meta["taken_ms"], kind=kind, path=rel,
            latitude=meta.get("latitude"), longitude=meta.get("longitude"),
            width=meta.get("width"), height=meta.get("height"),
            extra={"time_from": meta["time_from"]} if "time_from" in meta else {},
        )


def parse(tree: Path, device: dict, region: str, scratch: Path | None = None) -> Iterator[FileObs | PhotoObs]:
    yield from _files(tree)
    yield from _photos(tree, ZoneInfo(device.get("timezone", "UTC")))


def parse_visualvoicemail(
    tree: Path, device: dict, region: str, scratch: Path | None = None
) -> Iterator[FileObs | VoicemailObs]:
    yield from _files(tree)
    tz = ZoneInfo(device.get("timezone", "UTC"))
    for path in sorted(tree.glob("*/*.amr")):  # archive files sit directly in the folder
        match = _VVM_NAME.match(path.name)
        if not match:
            continue
        when = datetime.strptime(match["stamp"], "%Y%m%d%H%M%S").replace(tzinfo=tz)
        yield VoicemailObs(
            source_pk=f"vvm:{path.name}",
            received_ms=int(when.timestamp() * 1000),
            sender=normalize_handle(match["caller"], region),
            duration_s=amr_duration(path),
            audio_path=path.relative_to(tree).as_posix(),
            extra={"time_from": "filename, assumed local time"},
        )

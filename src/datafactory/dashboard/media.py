"""Files for the browser: originals from the vault, cached thumbnails, playable audio.

The only places a file may be served from are `vault/`, `extracted/` and
`cache/` under the factory home. Paths are resolved (symlinks followed) before
the check, so a link inside the vault that points elsewhere is refused.

Optional helpers, each of which may be absent:
  Pillow        JPEG thumbnails and screen-size previews
  pillow-heif   the same for .heic / .heif photos
  ffmpeg        voicemail audio (.amr and friends) to WAV, and video poster frames
Nothing here ever writes outside `<home>/cache/dashboard`.
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path, PurePosixPath

from ..config import Config

ROOTS = ("vault", "extracted", "cache")
THUMB_SIZES = (160, 320, 640, 1600)

_TYPES = {
    ".heic": "image/heic", ".heif": "image/heif", ".avif": "image/avif", ".webp": "image/webp",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
    ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff", ".dng": "image/x-adobe-dng",
    ".amr": "audio/amr", ".awb": "audio/amr-wb", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".oga": "audio/ogg",
    ".opus": "audio/ogg", ".flac": "audio/flac", ".caf": "audio/x-caf", ".3ga": "audio/3gpp",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
    ".3gp": "video/3gpp", ".3g2": "video/3gpp2", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".pdf": "application/pdf", ".vcf": "text/vcard", ".txt": "text/plain", ".csv": "text/csv",
}
# What a browser can show or play without help.
BROWSER_IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif"}
BROWSER_AUDIO = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac"}
BROWSER_VIDEO = {".mp4", ".m4v", ".webm", ".mov"}

_convert_slots = threading.BoundedSemaphore(4)  # image decoding is CPU-heavy; do not stampede
_heif_lock = threading.Lock()
_heif_state: bool | None = None


class MediaError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ------------------------------------------------------------ confinement --

def resolve(cfg: Config, home_path: str | None) -> Path:
    """Turn a path relative to the factory home into a real file, or raise 404."""
    missing = MediaError(404, "No such file.")
    if not home_path or "\x00" in home_path or "\\" in home_path:
        raise missing
    rel = PurePosixPath(home_path)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] not in ROOTS:
        raise missing
    try:
        home = cfg.home.resolve()
        target = (home / rel).resolve(strict=True)
    except (OSError, RuntimeError):
        raise missing from None
    for name in ROOTS:
        root = (home / name).resolve()
        if target != root and target.is_relative_to(root) and target.is_file():
            return target
    raise missing


def content_type(path: Path) -> str:
    ext = path.suffix.lower()
    return _TYPES.get(ext) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def is_inline_safe(ctype: str) -> bool:
    """Types a browser may render in place. Everything else is offered as a download."""
    if ctype in ("image/svg+xml",):
        return False
    return ctype.startswith(("image/", "audio/", "video/")) or ctype == "application/pdf"


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """One `bytes=` range as (first, last) inclusive.

    Returns None when the header is absent or not understood (serve the whole
    file) and raises 416 when it is understood but cannot be satisfied.
    """
    if not header:
        return None
    match = re.fullmatch(r"\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*", header)
    if not match or not (match[1] or match[2]):
        return None
    if not match[1]:  # suffix form: the last N bytes
        length = int(match[2])
        if length == 0 or size == 0:
            raise MediaError(416, "Requested range not satisfiable.")
        return max(size - length, 0), size - 1
    first = int(match[1])
    last = min(int(match[2]), size - 1) if match[2] else size - 1
    if first >= size or first > last:
        raise MediaError(416, "Requested range not satisfiable.")
    return first, last


# -------------------------------------------------------------- features --

def pillow_available() -> bool:
    try:
        import PIL.Image  # noqa: F401
    except Exception:
        return False
    return True


def heif_available() -> bool:
    """Register the HEIF opener with Pillow once; False if either library is missing."""
    global _heif_state
    if _heif_state is None:
        with _heif_lock:
            if _heif_state is None:
                try:
                    import pillow_heif

                    pillow_heif.register_heif_opener()
                    _heif_state = pillow_available()
                except Exception:
                    _heif_state = False
    return _heif_state


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def features() -> dict:
    return {"thumbnails": pillow_available(), "heic": heif_available(), "ffmpeg": ffmpeg_path() is not None}


def audio_mode(home_path: str | None) -> str:
    """How the browser can play this recording: 'direct', 'transcode' or 'download'."""
    if not home_path:
        return "none"
    if PurePosixPath(home_path).suffix.lower() in BROWSER_AUDIO:
        return "direct"
    return "transcode" if ffmpeg_path() else "download"


# ----------------------------------------------------------------- cache --

def cache_dir(cfg: Config, kind: str) -> Path:
    base = cfg.home / "cache"
    for folder in (base, base / "dashboard", base / "dashboard" / kind):
        folder.mkdir(mode=0o700, exist_ok=True)
    return base / "dashboard" / kind


def _cache_file(cfg: Config, kind: str, source: Path, variant: str, suffix: str) -> Path:
    stat = source.stat()
    key = hashlib.sha256(f"{source}|{stat.st_mtime_ns}|{stat.st_size}|{variant}".encode()).hexdigest()[:40]
    folder = cache_dir(cfg, kind) / key[:2]
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder / (key + suffix)


def _publish(tmp: str, dest: Path) -> None:
    os.chmod(tmp, 0o600)
    os.replace(tmp, dest)


def _run_ffmpeg(args: list[str], timeout: float) -> bool:
    binary = ffmpeg_path()
    if not binary:
        return False
    try:
        done = subprocess.run(
            [binary, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


# ------------------------------------------------------------ thumbnails --

def thumb_size(requested: int) -> int:
    return next((s for s in THUMB_SIZES if s >= requested), THUMB_SIZES[-1])


def _image_thumbnail(source: Path, size: int, tmp: str) -> bool:
    if not pillow_available():
        return False
    if source.suffix.lower() in (".heic", ".heif", ".avif"):
        heif_available()
    from PIL import Image, ImageOps

    try:
        with Image.open(source) as image:
            image.draft("RGB", (size, size))  # lets the JPEG decoder downscale early
            image = ImageOps.exif_transpose(image)
            image.thumbnail((size, size))
            if image.mode in ("RGBA", "LA", "P"):
                rgba = image.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                image = flat
            elif image.mode != "RGB":
                image = image.convert("RGB")
            image.save(tmp, "JPEG", quality=82, optimize=True)
    except Exception:  # unreadable, truncated, unsupported or absurdly large: no preview
        return False
    return True


def _video_thumbnail(source: Path, size: int, tmp: str) -> bool:
    scale = f"scale='min({size},iw)':-2"
    return _run_ffmpeg(["-i", str(source), "-frames:v", "1", "-vf", scale, "-f", "image2", "-c:v", "mjpeg", tmp], 45)


def thumbnail(cfg: Config, source: Path, requested: int) -> Path:
    """A cached JPEG no larger than the requested box. Raises 404 if none can be made."""
    size = thumb_size(requested)
    ctype = content_type(source)
    if not ctype.startswith(("image/", "video/")):
        raise MediaError(404, "No preview for this kind of file.")
    ext = source.suffix.lower()
    video = ctype.startswith("video/")
    if video:
        capable = ffmpeg_path() is not None
    else:
        capable = pillow_available() and (ext not in (".heic", ".heif") or heif_available())
    dest = _cache_file(cfg, "thumbs", source, str(size), ".jpg")
    failed = dest.with_suffix(".none")  # remembered so a broken file is not retried on every view
    if dest.exists():
        return dest
    if capable and not failed.exists():
        with _convert_slots:
            if dest.exists():
                return dest
            fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".part.jpg")
            os.close(fd)
            try:
                maker = _video_thumbnail if video else _image_thumbnail
                if maker(source, size, tmp) and os.path.getsize(tmp) > 0:
                    _publish(tmp, dest)
                    return dest
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            failed.touch(mode=0o600)
    if not video and ext in BROWSER_IMAGES:
        return source  # no Pillow, or it could not read it: the browser can still try the original
    raise MediaError(404, "No preview could be made for this file.")


# ----------------------------------------------------------------- audio --

def playable_audio(cfg: Config, source: Path) -> Path:
    """The recording as something a browser plays: itself, or a cached WAV made by ffmpeg."""
    if source.suffix.lower() in BROWSER_AUDIO:
        return source
    if not ffmpeg_path():
        raise MediaError(501, "Install ffmpeg to play this recording in the browser.")
    dest = _cache_file(cfg, "audio", source, "wav", ".wav")
    if dest.exists():
        return dest
    with _convert_slots:
        if dest.exists():
            return dest
        fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".part.wav")
        os.close(fd)
        try:
            if _run_ffmpeg(["-i", str(source), "-vn", "-ac", "1", "-c:a", "pcm_s16le", "-f", "wav", tmp], 120) \
                    and os.path.getsize(tmp) > 44:
                _publish(tmp, dest)
                return dest
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    raise MediaError(502, "ffmpeg could not convert this recording.")

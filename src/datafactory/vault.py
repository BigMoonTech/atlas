"""The vault: an append-only store of every raw export, exactly as it arrived.

The warehouse is derived from the vault and can be thrown away and rebuilt.
The vault cannot. Each ingested file becomes one snapshot:

    vault/<device>/<utc-stamp>_<sha12>/
        manifest.json
        <original file> [+ SQLite -wal / -shm sidecars]
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .config import Config

_SIDECARS = ("-wal", "-shm")


@dataclass
class Snapshot:
    snapshot_id: str
    device_id: str
    source_type: str
    sha256: str
    original_name: str
    registered_at: str
    directory: str

    @property
    def file(self) -> Path:
        return Path(self.directory) / self.original_name


def _sha256(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _with_sidecars(src: Path) -> list[Path]:
    extras = [src.with_name(src.name + s) for s in _SIDECARS]
    return [src, *(p for p in extras if p.exists())]


def iter_snapshots(cfg: Config) -> list[Snapshot]:
    snaps = [
        Snapshot(**json.loads(manifest.read_text()) | {"directory": str(manifest.parent)})
        for manifest in cfg.vault.glob("*/*/manifest.json")
    ]
    return sorted(snaps, key=lambda s: (s.registered_at, s.snapshot_id))


def register(cfg: Config, device_id: str, source_type: str, src: Path) -> tuple[Snapshot, bool]:
    """Copy `src` into the vault. Returns (snapshot, is_new)."""
    src = src.expanduser().resolve()
    if not src.is_file():
        raise SystemExit(f"Not a file: {src}")
    files = _with_sidecars(src)
    sha = _sha256(files)
    snapshot_id = f"{device_id}:{source_type}:{sha[:16]}"

    for existing in iter_snapshots(cfg):
        if existing.snapshot_id == snapshot_id:
            return existing, False

    now = datetime.now(timezone.utc)
    directory = cfg.vault / device_id / f"{now:%Y%m%dT%H%M%SZ}_{sha[:12]}"
    directory.mkdir(parents=True, mode=0o700)
    os.chmod(directory.parent, 0o700)
    for path in files:
        dest = directory / path.name
        shutil.copy2(path, dest)
        os.chmod(dest, 0o400)
    snap = Snapshot(
        snapshot_id=snapshot_id,
        device_id=device_id,
        source_type=source_type,
        sha256=sha,
        original_name=src.name,
        registered_at=now.isoformat(timespec="seconds"),
        directory=str(directory),
    )
    manifest = {k: v for k, v in asdict(snap).items() if k != "directory"}
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    os.chmod(manifest_path, 0o600)
    return snap, True


def register_tree(
    cfg: Config, device_id: str, source_type: str, entries, fingerprint: str | None = None
) -> tuple[Snapshot, bool]:
    """Vault a whole folder. `entries` yields (source_file, logical_path).

    Files are hard-linked into `<snapshot>/tree/<logical_path>`, so vaulting a
    200 GB backup costs no extra disk and leaves the original in place. Across
    filesystems it falls back to copying. Because links share their bytes with
    the original, the original must not be edited afterwards (deleting it is fine).
    """
    items = sorted((str(logical), Path(src)) for src, logical in entries)
    items = [(logical, src) for logical, src in items
             if not logical.startswith("/") and ".." not in Path(logical).parts]
    if not items:
        raise SystemExit("Nothing to ingest: no files found.")
    digest = hashlib.sha256()
    for logical, src in items:
        stat = src.stat()
        digest.update(f"{logical}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
    sha = fingerprint or digest.hexdigest()
    snapshot_id = f"{device_id}:{source_type}:{sha[:16]}"
    for existing in iter_snapshots(cfg):
        if existing.snapshot_id == snapshot_id:
            return existing, False

    now = datetime.now(timezone.utc)
    directory = cfg.vault / device_id / f"{now:%Y%m%dT%H%M%SZ}_{sha[:12]}"
    tree = directory / "tree"
    tree.mkdir(parents=True, mode=0o700)
    os.chmod(directory.parent, 0o700)
    skipped = 0
    for logical, src in items:
        dest = tree / logical
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(src, dest)
            except OSError:
                shutil.copy2(src, dest)
        except OSError:
            skipped += 1  # e.g. a name too long for this filesystem
    for folder, _, _ in os.walk(directory):
        os.chmod(folder, 0o700)
    if skipped:
        print(f"warning: {skipped} file(s) could not be placed in the vault and were skipped")
    snap = Snapshot(
        snapshot_id=snapshot_id,
        device_id=device_id,
        source_type=source_type,
        sha256=sha,
        original_name="tree",
        registered_at=now.isoformat(timespec="seconds"),
        directory=str(directory),
    )
    manifest = {k: v for k, v in asdict(snap).items() if k != "directory"}
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    os.chmod(manifest_path, 0o600)
    return snap, True

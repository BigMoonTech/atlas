"""iPhone: a whole local backup (as made by idevicebackup2, Finder or iTunes).

A backup stores every file under a hashed name, with `Manifest.db` mapping
each one back to `<domain>/<relativePath>`. `entries` lays the backup out
under those real names so the vault copy is browsable; `parse` then reads the
pieces the warehouse understands and catalogues the rest.
"""

from __future__ import annotations

import hashlib
import plistlib
import shutil
import sqlite3
from pathlib import Path
from typing import Iterator
from urllib.parse import quote

from ..models import CallObs, ContactObs, FileObs, LocationObs, MessageObs, PhotoObs, VoicemailObs, file_kind
from ..normalize import normalize_handle, normalize_handles
from . import ios_smsdb

_META = ("Manifest.db", "Manifest.plist", "Info.plist", "Status.plist")
_APPLE_EPOCH = 978_307_200
_PHONE, _EMAIL = 3, 4  # ABMultiValue.property


# Owner's rule (2026-11-10): browser data and Wi-Fi data never enter the vault.
# Safari bookmarks are the one thing kept.
_BROWSERS = ("safari", "chrome", "firefox", "com.brave.", "duckduckgo", "msedge", "com.opera")
_KEPT = "HomeDomain/Library/Safari/Bookmarks.db"
# System areas where a browser or Wi-Fi name in the path means settings or history.
# Messages, photos and other apps' own files are never matched by name.
_SYSTEM_DOMAINS = (
    "HomeDomain", "RootDomain", "SystemPreferencesDomain", "WirelessDomain", "NetworkDomain",
    "ManagedPreferencesDomain", "SysContainerDomain-", "SysSharedContainerDomain-",
)
_USER_FILES = ("HomeDomain/Library/SMS/", "HomeDomain/Library/Voicemail/")


def excluded(logical: str) -> bool:
    """True for a `<domain>/<relativePath>` that must not be vaulted."""
    if logical.startswith(_KEPT):
        return False
    domain, _, rel = logical.partition("/")
    if domain.startswith("AppDomain"):  # an app's own container: judge the app, not its file names
        return any(b in domain.lower() for b in _BROWSERS)
    if not domain.startswith(_SYSTEM_DOMAINS) or logical.startswith(_USER_FILES):
        return False
    rel = rel.lower()
    return "wifi" in rel or any(b in rel for b in _BROWSERS)


def _ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{quote(str(path))}?mode=ro&immutable=1", uri=True)


def _backup_root(src: Path) -> Path:
    if (src / "Manifest.db").exists():
        return src
    roots = [p for p in src.iterdir() if (p / "Manifest.db").exists()]
    if len(roots) != 1:
        raise SystemExit(f"Expected one backup (a folder with Manifest.db) in {src}, found {len(roots)}.")
    return roots[0]


def entries(src: Path) -> Iterator[tuple[Path, str]]:
    root = _backup_root(src)
    for name in _META:
        if (root / name).exists():
            yield root / name, f"_backup/{name}"
    con = _ro(root / "Manifest.db")
    try:
        for file_id, domain, rel in con.execute(
            "SELECT fileID, domain, relativePath FROM Files WHERE flags = 1"
        ):
            path = root / file_id[:2] / file_id
            if rel and not excluded(f"{domain}/{rel}") and path.is_file():
                yield path, f"{domain}/{rel}"
    finally:
        con.close()


def is_encrypted(src: Path) -> bool:
    manifest = _backup_root(src) / "Manifest.plist"
    return bool(plistlib.loads(manifest.read_bytes()).get("IsEncrypted")) if manifest.exists() else False


def fingerprint(src: Path) -> str:
    """Identifies one backup run, so decrypting it twice yields the same snapshot."""
    return hashlib.sha256((_backup_root(src) / "Manifest.db").read_bytes()).hexdigest()


def decrypt(src: Path, passphrase: str, out: Path, include_photos: bool = False) -> int:
    """Decrypt an encrypted backup into `out`, laid out as <domain>/<relativePath>.

    The keychain is always left out: it holds saved passwords and has no place
    in a data warehouse. So are browser and Wi-Fi data (see `excluded`). The
    photo library is left out unless asked for, because an unencrypted backup
    already supplies it without the copy cost.
    """
    try:
        from iphone_backup_decrypt import EncryptedBackup
        from iphone_backup_decrypt.exceptions import IncorrectPassphraseError
    except ImportError:
        raise SystemExit("Encrypted backups need an extra package: pip install -e '.[ios-encrypted]'") from None
    root = _backup_root(src)
    backup = EncryptedBackup(backup_directory=str(root), passphrase=passphrase)
    try:
        backup.test_decryption()
    except IncorrectPassphraseError:
        raise SystemExit("That backup password is not correct.") from None
    meta = out / "_backup"
    meta.mkdir(parents=True, exist_ok=True)
    backup.save_manifest_file(str(meta / "Manifest.db"))
    for name in _META[1:]:
        if (root / name).exists():
            shutil.copy2(root / name, meta / name)
    skip = {"KeychainDomain"} | (set() if include_photos else {"CameraRollDomain"})

    def keep(*, domain, relative_path, n, total_files, **_):
        if n and n % 5000 == 0:
            print(f"  decrypting... {n} of {total_files} files checked", flush=True)
        return domain not in skip and not excluded(f"{domain}/{relative_path}")

    return backup.extract_files(
        domain_like="%", output_folder=str(out), preserve_folders=True,
        domain_subfolders=True, filter_callback=keep,
    )


def plain_entries(tree: Path) -> Iterator[tuple[Path, str]]:
    """Entries for a backup that is already laid out as <domain>/<relativePath>."""
    for path in sorted(tree.rglob("*")):
        if path.is_file() and not path.is_symlink():
            yield path, path.relative_to(tree).as_posix()


def _own_number(tree: Path, region: str) -> str | None:
    try:
        info = plistlib.loads((tree / "_backup/Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException):
        return None
    return normalize_handle(info.get("Phone Number"), region)


def _contacts(db: Path, region: str) -> Iterator[ContactObs]:
    if not db.exists():
        return
    con = _ro(db)
    people: dict[int, tuple[str, list[str]]] = {}
    try:
        rows = con.execute(
            """SELECT p.ROWID, p.First, p.Last, p.Organization, p.Nickname, v.value
               FROM ABPerson p JOIN ABMultiValue v ON v.record_id = p.ROWID
               WHERE v.property IN (?, ?) AND v.value IS NOT NULL""",
            (_PHONE, _EMAIL),
        )
        for rowid, first, last, org, nick, value in rows:
            name = " ".join(x for x in (first, last) if x) or org or nick
            if name:
                people.setdefault(rowid, (name, []))[1].append(value)
    finally:
        con.close()
    for name, raws in people.values():
        if handles := normalize_handles(raws, region):
            yield ContactObs(display_name=name, handles=handles)


def _transcript(path: Path) -> str | None:
    """Best effort: the transcript is the longest plain string in the archive.
    Not validated against the format's definition; treat as approximate."""
    try:
        data = plistlib.loads(path.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None
    objects = data.get("$objects", []) if isinstance(data, dict) else []
    class_names = {n for o in objects if isinstance(o, dict) for n in o.get("$classes", [])}
    texts = [o for o in objects if isinstance(o, str) and o != "$null" and o not in class_names]
    return max(texts, key=len).strip() or None if texts else None


def _voicemails(tree: Path, region: str) -> Iterator[VoicemailObs]:
    folder = "HomeDomain/Library/Voicemail"
    db = tree / folder / "voicemail.db"
    if not db.exists():
        return
    con = _ro(db)
    try:
        rows = con.execute(
            "SELECT ROWID, date, sender, callback_num, duration, trashed_date FROM voicemail"
        ).fetchall()
    finally:
        con.close()
    for rowid, date, sender, callback, duration, trashed in rows:
        if date is None:
            continue
        audio = f"{folder}/{rowid}.amr"
        yield VoicemailObs(
            source_pk=f"vm:{rowid}",
            received_ms=int(date * 1000),
            sender=normalize_handle(sender or callback, region),
            duration_s=duration,
            audio_path=audio if (tree / audio).exists() else None,
            transcript=_transcript(tree / folder / f"{rowid}.transcript"),
            trashed=bool(trashed),
        )


def _text(value) -> str | None:
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return value or None


def _calls(db: Path, region: str) -> Iterator[CallObs]:
    """Call history (only present in encrypted backups).

    Older iOS keeps the other party's number on the call row (ZADDRESS).
    Newer iOS moves it to a ZHANDLE table reached through a join table whose
    name carries version-specific numbers, so that table is found by pattern.
    """
    if not db.exists():
        return
    con = _ro(db)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "ZCALLRECORD" not in tables:
            return
        columns = {r[1] for r in con.execute("PRAGMA table_info(ZCALLRECORD)")}
        pick = lambda name: name if name in columns else "NULL"
        handles: dict[int, str] = {}
        join = next((t for t in sorted(tables) if t.startswith("Z_") and t.endswith("REMOTEPARTICIPANTHANDLES")), None)
        if join and "ZHANDLE" in tables:
            jcols = [r[1] for r in con.execute(f"PRAGMA table_info({join})")]
            call_fk = next((c for c in jcols if "CALLS" in c), None)
            handle_fk = next((c for c in jcols if "HANDLES" in c), None)
            if call_fk and handle_fk:
                for call_pk, value in con.execute(
                    f"SELECT j.{call_fk}, coalesce(h.ZNORMALIZEDVALUE, h.ZVALUE) "
                    f"FROM {join} j JOIN ZHANDLE h ON h.Z_PK = j.{handle_fk}"
                ):
                    handles.setdefault(call_pk, value)
        rows = con.execute(
            f"""SELECT Z_PK, ZDATE, ZDURATION, {pick('ZORIGINATED')}, {pick('ZANSWERED')},
                       {pick('ZADDRESS')}, {pick('ZCALLTYPE')}, {pick('ZUNIQUE_ID')}
                FROM ZCALLRECORD"""
        )
        for pk, date, duration, originated, answered, address, call_type, unique_id in rows:
            if date is None:
                continue
            direction = "out" if originated else "in" if answered else "missed"
            yield CallObs(
                source_pk=f"call:{_text(unique_id) or pk}",
                started_ms=int((date + _APPLE_EPOCH) * 1000),
                direction=direction,
                handle=normalize_handle(_text(address) or handles.get(pk), region),
                duration_s=int(duration or 0),
                extra={"call_type": call_type} if call_type is not None else {},
            )
    finally:
        con.close()


def _files(tree: Path) -> Iterator[FileObs]:
    manifest = tree / "_backup/Manifest.db"
    if not manifest.exists():
        return
    con = _ro(manifest)
    try:
        for domain, rel, blob in con.execute(
            "SELECT domain, relativePath, file FROM Files WHERE flags = 1"
        ):
            if not rel or not (tree / domain / rel).is_file():
                continue
            size = modified = created = None
            try:
                archive = plistlib.loads(blob)
                meta = archive["$objects"][archive["$top"]["root"].data]
                size, modified, created = meta.get("Size"), meta.get("LastModified"), meta.get("Birth")
            except Exception:  # metadata is a convenience; the file itself is what matters
                pass
            yield FileObs(
                path=f"{domain}/{rel}",
                size=size if size is not None else (tree / domain / rel).stat().st_size,
                modified_ms=modified * 1000 if modified else None,
                created_ms=created * 1000 if created else None,
                kind=file_kind(rel),
                extra={"domain": domain},
            )
    finally:
        con.close()


def _workout_routes(tree: Path) -> Iterator[LocationObs]:
    """GPS tracks recorded during workouts (Health). Only an encrypted backup carries them."""
    db = tree / "HealthDomain/Health/healthdb_secure.sqlite"
    if not db.exists():
        return
    con = _ro(db)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'location_series_data'").fetchone():
            return
        for series, stamp, lat, lon, accuracy in con.execute(
            "SELECT series_identifier, timestamp, latitude, longitude, horizontal_accuracy FROM location_series_data"
        ):
            if stamp is None or lat is None or lon is None or (lat == 0 and lon == 0):
                continue
            yield LocationObs(
                source_pk=f"workout:{series}:{stamp}", at_ms=int((stamp + _APPLE_EPOCH) * 1000),
                latitude=lat, longitude=lon, kind="workout",
                accuracy_m=accuracy if accuracy and accuracy > 0 else None,
            )
    finally:
        con.close()


def _photos(tree: Path) -> Iterator[PhotoObs]:
    """The photo library proper: capture time, GPS and the original file.

    Photos.sqlite is the Photos app's own index. Timestamps are seconds since
    2001; a latitude of -180 means "no location".
    """
    media = "CameraRollDomain/Media"
    db = tree / media / "PhotoData/Photos.sqlite"
    if not db.exists():
        return
    con = _ro(db)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'ZASSET'").fetchone():
            return
        rows = con.execute(
            """SELECT ZUUID, ZDATECREATED, ZKIND, ZDIRECTORY, ZFILENAME, ZLATITUDE, ZLONGITUDE,
                      ZWIDTH, ZHEIGHT, ZDURATION, ZFAVORITE, ZHIDDEN, ZTRASHEDSTATE
               FROM ZASSET"""
        )
        for uuid, created, kind, folder, name, lat, lon, width, height, duration, fav, hidden, trashed in rows:
            if trashed:
                continue
            rel = f"{media}/{folder}/{name}" if folder and name else None
            located = lat is not None and lon is not None and lat > -180 and not (lat == 0 and lon == 0)
            yield PhotoObs(
                asset_id=uuid,
                taken_ms=int((created + _APPLE_EPOCH) * 1000) if created is not None else None,
                kind="video" if kind == 1 else "image",
                path=rel if rel and (tree / rel).is_file() else None,
                latitude=lat if located else None,
                longitude=lon if located else None,
                width=width,
                height=height,
                duration_s=duration or None,
                favorite=bool(fav),
                hidden=bool(hidden),
            )
    finally:
        con.close()


def parse(
    tree: Path, device: dict, region: str, scratch: Path | None = None
) -> Iterator[MessageObs | ContactObs | VoicemailObs | FileObs | PhotoObs | LocationObs]:
    own = set(device.get("own_handles", []))
    if number := _own_number(tree, region):
        own.add(number)
    home = device.get("home")
    prefix = tree.relative_to(home).as_posix() if home and tree.is_relative_to(home) else None

    def locate_attachment(filename: str | None) -> str | None:
        """Messages stores `~/Library/SMS/Attachments/...`; that lives in MediaDomain."""
        if not prefix or not filename or not filename.startswith("~/"):
            return None
        rel = f"MediaDomain/{filename[2:]}"
        return f"{prefix}/{rel}" if (tree / rel).is_file() else None

    device = {**device, "own_handles": sorted(own), "locate_attachment": locate_attachment}

    smsdb = tree / "HomeDomain/Library/SMS/sms.db"
    if smsdb.exists():
        yield from ios_smsdb.parse(smsdb, device, region, scratch)
    yield from _contacts(tree / "HomeDomain/Library/AddressBook/AddressBook.sqlitedb", region)
    yield from _voicemails(tree, region)
    yield from _calls(tree / "HomeDomain/Library/CallHistoryDB/CallHistory.storedata", region)
    yield from _photos(tree)
    yield from _workout_routes(tree)
    yield from _files(tree)

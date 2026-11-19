"""Whole iPhone backup, Android call log, voicemail folder and plain folders.

All names and numbers are fictional (555-01xx range, example.com).
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
from test_pipeline import JESSE, KELLY, KELLY_EMAIL, make_smsdb, ms, query

from datafactory.cli import main
from datafactory.config import Config
from datafactory.models import file_kind

AMR_SECOND = b"#!AMR\n" + (b"\x3c" + bytes(31)) * 50  # 50 frames of 20 ms


def keyed_archive(*objects) -> bytes:
    return plistlib.dumps(
        {"$archiver": "NSKeyedArchiver", "$top": {"root": plistlib.UID(1)}, "$objects": ["$null", *objects]},
        fmt=plistlib.FMT_BINARY,
    )


def make_ios_backup(root: Path) -> Path:
    backup = root / "00000000-000000000000000A"
    backup.mkdir(parents=True)
    staging = root / "_staging"
    staging.mkdir()

    make_smsdb(staging / "sms.db")

    ab = sqlite3.connect(staging / "ab.db")
    ab.executescript(
        """
        CREATE TABLE ABPerson (ROWID INTEGER PRIMARY KEY, First TEXT, Last TEXT, Organization TEXT, Nickname TEXT);
        CREATE TABLE ABMultiValue (UID INTEGER PRIMARY KEY, record_id INTEGER, property INTEGER, value TEXT);
        INSERT INTO ABPerson VALUES (1, 'Kelly', 'Example', NULL, NULL), (2, NULL, NULL, 'Example Supply Co', NULL);
        INSERT INTO ABMultiValue VALUES (1, 1, 3, '(202) 555-0177'), (2, 1, 4, 'Kelly@Example.com'),
                                        (3, 1, 5, '1 Example Street'), (4, 2, 3, '202-555-0190');
        """
    )
    ab.commit()
    ab.close()

    vm = sqlite3.connect(staging / "vm.db")
    vm.executescript(
        """
        CREATE TABLE voicemail (ROWID INTEGER PRIMARY KEY, remote_uid INTEGER, date INTEGER, token TEXT,
            sender TEXT, callback_num TEXT, duration INTEGER, expiration INTEGER, trashed_date INTEGER, flags INTEGER);
        """
    )
    received = ms(2026, 2, 3, 15, 0, 0) // 1000
    vm.execute("INSERT INTO voicemail VALUES (7, 1, ?, 'x', '+12025550177', NULL, 12, 0, 0, 0)", (received,))
    vm.commit()
    vm.close()

    calls = sqlite3.connect(staging / "calls.db")
    calls.executescript(
        """
        CREATE TABLE ZCALLRECORD (Z_PK INTEGER PRIMARY KEY, ZDATE REAL, ZDURATION REAL, ZORIGINATED INTEGER,
            ZANSWERED INTEGER, ZCALLTYPE INTEGER, ZUNIQUE_ID TEXT);
        CREATE TABLE ZHANDLE (Z_PK INTEGER PRIMARY KEY, ZVALUE TEXT, ZNORMALIZEDVALUE TEXT);
        CREATE TABLE Z_2REMOTEPARTICIPANTHANDLES (Z_2REMOTEPARTICIPANTCALLS INTEGER, Z_4REMOTEPARTICIPANTHANDLES INTEGER);
        INSERT INTO ZHANDLE VALUES (1, '(202) 555-0177', '+12025550177');
        INSERT INTO Z_2REMOTEPARTICIPANTHANDLES VALUES (1, 1), (2, 1);
        """
    )
    rang = ms(2024, 6, 1, 14, 0, 0) / 1000 - 978_307_200
    calls.executemany("INSERT INTO ZCALLRECORD VALUES (?,?,?,?,?,?,?)",
                      [(1, rang, 95.4, 1, 1, 1, "U1"), (2, rang + 3600, 0, 0, 0, 1, "U2")])
    calls.commit()
    calls.close()

    (staging / "7.amr").write_bytes(AMR_SECOND)
    (staging / "7.transcript").write_bytes(
        keyed_archive({"$class": plistlib.UID(3)}, "Call me back about the printer", {"$classes": ["VMTranscript", "NSObject"]})
    )
    (staging / "IMG_0001.HEIC").write_bytes(b"not really a photo")

    photos = sqlite3.connect(staging / "Photos.sqlite")
    photos.executescript(
        """
        CREATE TABLE ZASSET (Z_PK INTEGER PRIMARY KEY, ZUUID TEXT, ZDATECREATED REAL, ZKIND INTEGER,
            ZDIRECTORY TEXT, ZFILENAME TEXT, ZLATITUDE REAL, ZLONGITUDE REAL, ZWIDTH INTEGER, ZHEIGHT INTEGER,
            ZDURATION REAL, ZFAVORITE INTEGER, ZHIDDEN INTEGER, ZTRASHEDSTATE INTEGER);
        """
    )
    shot = ms(2023, 7, 4, 18, 30, 0) / 1000 - 978_307_200
    photos.executemany(
        "INSERT INTO ZASSET VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (1, "ASSET-1", shot, 0, "DCIM/100APPLE", "IMG_0001.HEIC", 38.8977, -77.0365, 4032, 3024, 0, 1, 0, 0),
            (2, "ASSET-2", shot + 60, 1, "PhotoData/CPLAssets/group1", "CLOUD.MOV", -180.0, -180.0, 1920, 1080, 12.5, 0, 0, 0),
            (3, "ASSET-3", shot, 0, "DCIM/100APPLE", "GONE.JPG", 1.0, 1.0, 1, 1, 0, 0, 0, 1),
        ],
    )
    photos.commit()
    photos.close()

    files = [
        ("HomeDomain", "Library/SMS/sms.db", staging / "sms.db"),
        ("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb", staging / "ab.db"),
        ("HomeDomain", "Library/Voicemail/voicemail.db", staging / "vm.db"),
        ("HomeDomain", "Library/CallHistoryDB/CallHistory.storedata", staging / "calls.db"),
        ("HomeDomain", "Library/Voicemail/7.amr", staging / "7.amr"),
        ("HomeDomain", "Library/Voicemail/7.transcript", staging / "7.transcript"),
        ("CameraRollDomain", "Media/DCIM/100APPLE/IMG_0001.HEIC", staging / "IMG_0001.HEIC"),
        ("CameraRollDomain", "Media/PhotoData/Photos.sqlite", staging / "Photos.sqlite"),
    ]
    manifest = sqlite3.connect(backup / "Manifest.db")
    manifest.execute("CREATE TABLE Files (fileID TEXT PRIMARY KEY, domain TEXT, relativePath TEXT, flags INTEGER, file BLOB)")
    taken = ms(2025, 12, 25, 9, 0, 0) // 1000
    for domain, rel, src in files:
        file_id = hashlib.sha1(f"{domain}-{rel}".encode()).hexdigest()
        dest = backup / file_id[:2] / file_id
        dest.parent.mkdir(exist_ok=True)
        os.replace(src, dest)
        blob = keyed_archive({"Size": dest.stat().st_size, "LastModified": taken, "Birth": taken, "RelativePath": plistlib.UID(2)}, rel)
        manifest.execute("INSERT INTO Files VALUES (?, ?, ?, 1, ?)", (file_id, domain, rel, blob))
    manifest.execute("INSERT INTO Files VALUES ('d1', 'HomeDomain', 'Library', 2, NULL)")
    manifest.commit()
    manifest.close()
    (backup / "Info.plist").write_bytes(plistlib.dumps({"Phone Number": "+1 (202) 555-0100"}))
    return root


CALLS_XML = f"""<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<calls count="3">
  <call number="+12025550143" duration="125" date="{ms(2026, 3, 2, 16, 0, 0)}" type="1" contact_name="Jesse Example" />
  <call number="(202) 555-0143" duration="0" date="{ms(2026, 3, 3, 9, 0, 0)}" type="3" contact_name="Jesse Example" />
  <call number="2025550199" duration="30" date="{ms(2026, 3, 4, 9, 0, 0)}" type="2" contact_name="(Unknown)" />
</calls>
"""


@pytest.fixture()
def factory(tmp_path):
    home, src = tmp_path / "home", tmp_path / "exports"
    src.mkdir()
    make_ios_backup(src / "iphone-backup")
    (src / "calls.xml").write_text(CALLS_XML)
    vvm = src / "VisualVoiceMail"
    (vvm / "share").mkdir(parents=True)
    (vvm / "2025550143_20260501120000_1.amr").write_bytes(AMR_SECOND)
    (vvm / "share" / "VoiceMail_2026-05-02_10-00-00.amr").write_bytes(AMR_SECOND)
    docs = src / "Documents"
    docs.mkdir()
    (docs / "invoice.pdf").write_bytes(b"%PDF-1.4")

    def run(*argv: str) -> None:
        main(["--home", str(home), *argv])

    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"
    cfg.save()
    run("device", "add", "iphone", "--platform", "ios")
    run("device", "add", "galaxy", "--platform", "android", "--number", "+12025550100")
    run("ingest", "ios-backup", str(src / "iphone-backup"), "--device", "iphone")
    run("ingest", "android-smsbr-calls", str(src / "calls.xml"), "--device", "galaxy")
    run("ingest", "android-visualvoicemail", str(vvm), "--device", "galaxy")
    run("ingest", "folder", str(docs), "--device", "galaxy")
    return home, src, run


def test_file_kind():
    assert file_kind("Media/DCIM/100APPLE/IMG_0001.HEIC") == "image"
    assert file_kind("a/b.MOV") == "video" and file_kind("x.amr") == "audio"
    assert file_kind("Library/SMS/sms.db") == "database" and file_kind("noext") == "other"


def test_ios_backup_loads_messages_contacts_voicemail_and_files(factory):
    home, _, _ = factory
    assert query(home, "SELECT count(*) FROM core.message WHERE list_contains(seen_on, 'iphone')")[0][0] == 4
    people = dict(query(home, "SELECT handle, display_name FROM core.person_handle JOIN core.person USING (person_id)"))
    assert people[KELLY] == people[KELLY_EMAIL] == "Kelly Example"
    assert people["+12025550190"] == "Example Supply Co"

    vm = query(home, "SELECT party_name, duration_s, transcript, audio_path, received_at AT TIME ZONE 'UTC' FROM mart.voicemail WHERE list_contains(seen_on, 'iphone')")
    assert vm == [("Kelly Example", 12.0, "Call me back about the printer", "HomeDomain/Library/Voicemail/7.amr", datetime(2026, 2, 3, 15, 0, 0))]

    media = query(home, "SELECT kind, path, taken_or_saved_at AT TIME ZONE 'UTC' FROM mart.media")
    assert media == [("image", "CameraRollDomain/Media/DCIM/100APPLE/IMG_0001.HEIC", datetime(2025, 12, 25, 9, 0, 0))]
    audio = query(home, "SELECT audio_home_path FROM mart.voicemail WHERE list_contains(seen_on, 'iphone')")[0][0]
    assert (home / audio).read_bytes() == AMR_SECOND


def test_vault_tree_is_browsable_and_costs_no_extra_space(factory):
    home, src, _ = factory
    photo = next((home / "vault" / "iphone").glob("*/tree/CameraRollDomain/Media/DCIM/100APPLE/IMG_0001.HEIC"))
    assert photo.read_bytes() == b"not really a photo"
    assert photo.stat().st_nlink == 2  # hard link to the original backup file
    assert next((home / "vault" / "iphone").glob("*/tree/_backup/Manifest.db")).exists()
    # The original backup is untouched and still in its hashed layout.
    original = hashlib.sha1(b"CameraRollDomain-Media/DCIM/100APPLE/IMG_0001.HEIC").hexdigest()
    assert (src / "iphone-backup" / "00000000-000000000000000A" / original[:2] / original).exists()


def test_photo_library_has_capture_time_and_gps(factory):
    home, _, _ = factory
    rows = query(home, "SELECT asset_id, kind, has_gps, latitude, longitude, duration_s, favorite, home_path IS NOT NULL, taken_at AT TIME ZONE 'UTC' FROM mart.photo ORDER BY asset_id")
    assert rows == [
        ("ASSET-1", "image", True, 38.8977, -77.0365, None, True, True, datetime(2023, 7, 4, 18, 30, 0)),
        ("ASSET-2", "video", False, None, None, 12.5, False, False, datetime(2023, 7, 4, 18, 31, 0)),
    ]  # the trashed asset is left out; the cloud-only video has no local file
    path = query(home, "SELECT home_path FROM mart.photo WHERE asset_id = 'ASSET-1'")[0][0]
    assert (home / path).read_bytes() == b"not really a photo"


def test_calls(factory):
    home, _, _ = factory
    rows = query(home, "SELECT party_name, direction, duration_s FROM mart.call WHERE list_contains(seen_on, 'galaxy') ORDER BY started_at")
    assert rows == [("Jesse Example", "in", 125), ("Jesse Example", "missed", 0), ("+12025550199", "out", 30)]
    # iPhone call history, where the number sits in a handle table behind a versioned join table.
    rows = query(home, "SELECT party_name, direction, duration_s, started_at AT TIME ZONE 'UTC' FROM mart.call WHERE list_contains(seen_on, 'iphone') ORDER BY started_at")
    assert rows == [("Kelly Example", "out", 95, datetime(2024, 6, 1, 14, 0, 0)), ("Kelly Example", "missed", 0, datetime(2024, 6, 1, 15, 0, 0))]


def test_android_voicemail_folder(factory):
    home, _, _ = factory
    rows = query(home, "SELECT handle, party_name, duration_s, audio_path, received_at AT TIME ZONE 'UTC' FROM mart.voicemail WHERE list_contains(seen_on, 'galaxy')")
    assert rows == [(JESSE, "Jesse Example", 1.0, "VisualVoiceMail/2025550143_20260501120000_1.amr", datetime(2026, 5, 1, 12, 0, 0))]
    kinds = dict(query(home, "SELECT path, kind FROM core.file WHERE device_id = 'galaxy'"))
    assert kinds == {
        "VisualVoiceMail/2025550143_20260501120000_1.amr": "audio",
        "VisualVoiceMail/share/VoiceMail_2026-05-02_10-00-00.amr": "audio",
        "Documents/invoice.pdf": "document",
    }


def test_event_stream_and_idempotence(factory, capsys):
    home, src, run = factory
    events = dict(query(home, "SELECT event, count(*) FROM mart.event GROUP BY ALL"))
    assert events == {"message": 3, "call": 5, "voicemail": 2}
    before = query(home, "SELECT (SELECT count(*) FROM core.message), (SELECT count(*) FROM core.call), (SELECT count(*) FROM core.voicemail), (SELECT count(*) FROM core.file)")
    run("ingest", "ios-backup", str(src / "iphone-backup"), "--device", "iphone")
    assert "already in vault" in capsys.readouterr().out
    run("rebuild")
    after = query(home, "SELECT (SELECT count(*) FROM core.message), (SELECT count(*) FROM core.call), (SELECT count(*) FROM core.voicemail), (SELECT count(*) FROM core.file)")
    assert before == after
    run("audit")
    assert "voicemails" in capsys.readouterr().out


def test_encrypted_backup_needs_the_owner_at_a_terminal(factory, monkeypatch):
    home, src, run = factory
    root = src / "iphone-backup" / "00000000-000000000000000A"
    (root / "Manifest.plist").write_bytes(plistlib.dumps({"IsEncrypted": True}))
    (root / "Manifest.db").write_bytes(b"changed, so this is a different backup run")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit, match="own terminal"):
        run("ingest", "ios-backup", str(src / "iphone-backup"), "--device", "iphone")


def test_browser_and_wifi_data_never_enter_the_vault(tmp_path):
    from datafactory.sources import ios_backup

    backup = make_ios_backup(tmp_path / "phone") / "00000000-000000000000000A"
    extra = [
        ("HomeDomain", "Library/Safari/History.db", False),
        ("HomeDomain", "Library/Safari/SafariTabs.db", False),
        ("HomeDomain", "Library/Safari/Bookmarks.db", True),  # the one browser file that is kept
        ("HomeDomain", "Library/Preferences/com.apple.mobilesafarishared.plist", False),
        ("SystemPreferencesDomain", "com.apple.wifi.known-networks.plist", False),
        ("RootDomain", "Library/Preferences/com.apple.wifid.plist", False),
        ("AppDomain-com.apple.mobilesafari", "Library/Cookies/Cookies.binarycookies", False),
        ("AppDomain-com.google.chrome.ios", "Library/Application Support/Google/Chrome/Default/History", False),
        ("SysContainerDomain-com.apple.linkd", "ActionTranscript/com.apple.mobilesafari/metadata", False),
        # Names alone never hide the owner's own files or another app's data.
        ("MediaDomain", "Library/SMS/Attachments/aa/01/wifi-password-safari.txt", True),
        ("CameraRollDomain", "Media/DCIM/100APPLE/chrome_wifi.JPG", True),
        ("AppDomain-com.example.drone", "Library/Resources/wifi_setup_guide.mp4", True),
        ("HomeDomain", "Library/SMS/Attachments/bb/02/safari.txt", True),
    ]
    manifest = sqlite3.connect(backup / "Manifest.db")
    for domain, rel, _ in extra:
        file_id = hashlib.sha1(f"{domain}-{rel}".encode()).hexdigest()
        (backup / file_id[:2]).mkdir(exist_ok=True)
        (backup / file_id[:2] / file_id).write_bytes(b"x")
        manifest.execute("INSERT INTO Files VALUES (?, ?, ?, 1, NULL)", (file_id, domain, rel))
    manifest.commit()
    manifest.close()

    vaulted = {logical for _, logical in ios_backup.entries(backup)}
    for domain, rel, kept in extra:
        assert (f"{domain}/{rel}" in vaulted) is kept, f"{domain}/{rel}"
        assert ios_backup.excluded(f"{domain}/{rel}") is not kept
    assert "HomeDomain/Library/SMS/sms.db" in vaulted and "_backup/Manifest.db" in vaulted

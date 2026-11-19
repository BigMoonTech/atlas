"""End-to-end test on synthetic exports from one iPhone and two Androids.

All names and numbers are fictional (555-01xx range, example.com).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from datafactory import warehouse
from datafactory.cli import main
from datafactory.config import Config
from datafactory.normalize import normalize_handle
from datafactory.sources.ios_smsdb import decode_attributed_body

JESSE = "+12025550143"
KELLY = "+12025550177"
KELLY_EMAIL = "kelly@example.com"
ME_ANDROID = "+12025550100"


def ms(*ymdhms: int) -> int:
    return int(datetime(*ymdhms, tzinfo=timezone.utc).timestamp() * 1000)


def apple_ns(*ymdhms: int) -> int:
    return (ms(*ymdhms) // 1000 - 978_307_200) * 10**9


def typedstream(text: str) -> bytes:
    raw = text.encode()
    return b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + bytes([len(raw)]) + raw + b"\x86\x84\x02iI\x01"


PIXEL_XML = f"""<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="5">
  <sms address="(202) 555-0143" date="{ms(2026, 3, 2, 15, 0, 0)}" type="1" body="Server is down again, can you look?" contact_name="Jesse Example" />
  <sms address="+12025550143" date="{ms(2026, 3, 2, 15, 5, 0)}" type="2" body="On it. Swapping the drive tonight." contact_name="Jesse Example" />
  <sms address="+12025550143" date="{ms(2026, 3, 2, 15, 5, 0)}" type="2" body="On it. Swapping the drive tonight." contact_name="Jesse Example" />
  <sms address="+12025550143" date="{ms(2026, 3, 9, 18, 0, 0)}" type="3" body="unsent draft" contact_name="Jesse Example" />
  <mms date="{ms(2026, 4, 1, 12, 0, 0) // 1000}" msg_box="1" address="+12025550143~+12025550177" m_id="abc" contact_name="Jesse Example, Kelly Example">
    <parts>
      <part seq="-1" ct="application/smil" text="null" />
      <part seq="0" ct="text/plain" text="Photo of the new rack" />
      <part seq="1" ct="image/jpeg" cl="rack.jpg" data="AAAA" />
    </parts>
    <addrs>
      <addr address="+12025550143" type="137" charset="106" />
      <addr address="+12025550100" type="151" charset="106" />
      <addr address="+12025550177" type="151" charset="106" />
    </addrs>
  </mms>
</smses>
"""

# The Galaxy carries migrated history: the first exchange again, plus one new message.
GALAXY_XML = f"""<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="3">
  <sms address="2025550143" date="{ms(2026, 3, 2, 15, 0, 0)}" type="1" body="Server is down again, can you look?" contact_name="(Unknown)" />
  <sms address="+12025550143" date="{ms(2026, 3, 2, 15, 5, 0)}" type="2" body="On it. Swapping the drive tonight." contact_name="(Unknown)" />
  <sms address="+12025550143" date="{ms(2026, 6, 20, 9, 30, 0)}" type="1" body="Website changes look great" contact_name="(Unknown)" />
</smses>
"""

VCF = """BEGIN:VCARD
VERSION:3.0
FN:Kelly Example
item1.TEL;type=CELL;type=pref:(202) 555-0177
EMAIL;type=INTERNET:Kelly@Example.com
END:VCARD
"""


def make_smsdb(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT, service TEXT);
        CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, guid TEXT, chat_identifier TEXT, style INTEGER);
        CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        CREATE TABLE message (ROWID INTEGER PRIMARY KEY, guid TEXT, text TEXT, attributedBody BLOB,
            handle_id INTEGER, service TEXT, date INTEGER, is_from_me INTEGER,
            cache_has_attachments INTEGER, associated_message_type INTEGER, item_type INTEGER);
        INSERT INTO handle VALUES (1, 'Kelly@example.com', 'iMessage'), (2, '+12025550177', 'SMS');
        INSERT INTO chat VALUES (1, 'iMessage;-;kelly@example.com', 'kelly@example.com', 45),
                                (2, 'SMS;-;+12025550177', '+12025550177', 45);
        INSERT INTO chat_handle_join VALUES (1, 1), (2, 2);
        """
    )
    rows = [
        (1, "g1", "Can you set up the new printer Friday?", None, 1, "iMessage", apple_ns(2026, 5, 4, 14, 0, 0), 0, 0, 0, 0),
        (2, "g2", None, typedstream("Yes, Friday at 10 works"), 1, "iMessage", apple_ns(2026, 5, 4, 14, 2, 0), 1, 0, 0, 0),
        (3, "g3", "Loved “Yes, Friday at 10 works”", None, 1, "iMessage", apple_ns(2026, 5, 4, 14, 3, 0), 0, 0, 2000, 0),
        (4, "g4", "Printer is installed", None, 2, "SMS", apple_ns(2026, 5, 8, 16, 0, 0), 1, 0, 0, 0),
    ]
    con.executemany("INSERT INTO message VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO chat_message_join VALUES (?, ?)", [(1, 1), (1, 2), (1, 3), (2, 4)])
    con.commit()
    con.close()


@pytest.fixture()
def factory(tmp_path):
    home, src = tmp_path / "home", tmp_path / "exports"
    src.mkdir()
    (src / "pixel.xml").write_text(PIXEL_XML)
    (src / "galaxy.xml").write_text(GALAXY_XML)
    (src / "contacts.vcf").write_text(VCF)
    make_smsdb(src / "sms.db")

    def run(*argv: str) -> None:
        main(["--home", str(home), *argv])

    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"  # keep day boundaries deterministic
    cfg.save()
    run("device", "add", "pixel", "--platform", "android", "--number", ME_ANDROID)
    run("device", "add", "galaxy", "--platform", "android", "--number", ME_ANDROID)
    run("device", "add", "iphone", "--platform", "ios", "--number", "me@example.com")
    run("ingest", "android-smsbr-xml", str(src / "pixel.xml"), "--device", "pixel")
    run("ingest", "android-smsbr-xml", str(src / "galaxy.xml"), "--device", "galaxy")
    run("ingest", "ios-smsdb", str(src / "sms.db"), "--device", "iphone")
    run("ingest", "vcard", str(src / "contacts.vcf"), "--device", "iphone")
    return home, src, run


def query(home: Path, sql: str):
    con = warehouse.connect(Config.load(home))
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_normalize_handle():
    assert normalize_handle("(202) 555-0143") == JESSE
    assert normalize_handle("+1 202-555-0143") == JESSE
    assert normalize_handle("2025550143") == JESSE
    assert normalize_handle("Kelly@Example.com") == KELLY_EMAIL
    assert normalize_handle("22000") == "22000"
    assert normalize_handle("VERIZON") == "verizon"
    assert normalize_handle("insert-address-token") is None
    assert normalize_handle("null") is None


def test_decode_attributed_body():
    assert decode_attributed_body(typedstream("Yes, Friday at 10 works")) == "Yes, Friday at 10 works"
    long = "x" * 300
    blob = typedstream("").replace(b"\x01+\x00", b"\x01+\x81" + (300).to_bytes(2, "little") + long.encode())
    assert decode_attributed_body(blob) == long
    assert decode_attributed_body(None) is None
    assert decode_attributed_body(b"no string here") is None


def test_attachment_payloads_are_stripped_before_parsing():
    import io
    import xml.etree.ElementTree as ET

    from datafactory.sources.android_smsbr import _AttachmentStripper

    payload = b"QUJD" * 5000
    xml = (
        b'<smses><mms date="1"><parts>'
        b'<part ct="text/plain" text="a &quot; data=&quot; b" />'
        b'<part ct="video/mp4" cl="clip.mp4" data="' + payload + b'" />'
        b'<part ct="image/jpeg" data="" />'
        b"</parts></mms></smses>"
    )
    for chunk_size in (1, 3, 7, 64, 1 << 20):  # markers and payloads split at every offset
        stream = _AttachmentStripper(io.BytesIO(xml), chunk_size=chunk_size)
        parts = ET.parse(stream).getroot().findall(".//part")
        assert parts[0].get("text") == 'a " data=" b'
        assert parts[1].get("data") is None and parts[1].get("data_len") == str(len(payload))
        assert parts[1].get("cl") == "clip.mp4"
        assert parts[2].get("data_len") == "0"


def test_android_attachments_are_unpacked_and_linked(factory, capsys):
    import base64

    home, src, run = factory
    photo, clip = b"\xff\xd8 fake jpeg bytes " * 40, bytes(range(256)) * 9
    b64 = lambda raw: base64.b64encode(raw).decode()
    (src / "media.xml").write_text(f"""<?xml version='1.0' encoding='UTF-8'?>
<smses count="3">
  <mms date="{ms(2026, 4, 2, 9, 0, 0)}" msg_box="3" address="+12025550143"><parts>
    <part seq="0" ct="image/png" cl="draft.png" data="{b64(b'draft payload still counts')}" /></parts></mms>
  <mms date="{ms(2026, 4, 2, 10, 0, 0)}" msg_box="1" address="+12025550143" m_id="m1"><parts>
    <part seq="0" ct="text/plain" text="Two files for you" />
    <part seq="1" ct="image/jpeg" cl="rack.jpg" data="{b64(photo)}" />
    <part seq="2" ct="video/mp4" name="walkthrough" data="{b64(clip)}" /></parts>
    <addrs><addr address="+12025550143" type="137" /><addr address="+12025550100" type="151" /></addrs></mms>
</smses>""")
    run("ingest", "android-smsbr-xml", str(src / "media.xml"), "--device", "pixel")
    rows = query(home, "SELECT seq, kind, mime, name, size, home_path FROM mart.attachment WHERE conversation = 'Jesse Example' ORDER BY seq")
    assert [r[:5] for r in rows] == [(1, "image", "image/jpeg", "rack.jpg", len(photo)), (2, "video", "video/mp4", "walkthrough", len(clip))]
    assert (home / rows[0][5]).read_bytes() == photo and rows[0][5].endswith("000002.jpg")
    assert (home / rows[1][5]).read_bytes() == clip and rows[1][5].endswith("000003.mp4")
    # Reloading keeps the unpacked files instead of rewriting them.
    stamp = (home / rows[0][5]).stat().st_mtime_ns
    run("rebuild")
    again = query(home, "SELECT home_path FROM mart.attachment WHERE conversation = 'Jesse Example' ORDER BY seq")
    assert [r[0] for r in again] == [r[5] for r in rows] and (home / rows[0][5]).stat().st_mtime_ns == stamp


def test_messages_are_deduplicated_across_devices(factory):
    home, _, _ = factory
    # pixel: 3 sms (draft skipped) + 1 mms; galaxy: 3 sms; iphone: 4.
    assert query(home, "SELECT count(*) FROM stg.message_obs")[0][0] == 11
    # Two migrated messages collapse; the genuine same-second repeat on the pixel does not.
    assert query(home, "SELECT count(*) FROM core.message")[0][0] == 9
    seen = query(home, "SELECT seen_on FROM core.message WHERE body LIKE 'Server is down%'")
    assert seen == [(["galaxy", "pixel"],)]
    repeats = query(home, "SELECT count(*) FROM core.message WHERE body LIKE 'On it.%'")
    assert repeats[0][0] == 2


def test_people_and_conversations_resolve(factory):
    home, _, _ = factory
    people = dict(query(home, "SELECT handle, display_name FROM core.person_handle JOIN core.person USING (person_id)"))
    assert people == {JESSE: "Jesse Example", KELLY: "Kelly Example", KELLY_EMAIL: "Kelly Example"}
    kinds = dict(query(home, "SELECT title, kind FROM core.conversation GROUP BY ALL"))
    assert kinds == {"Jesse Example": "direct", "Kelly Example": "direct", "Jesse Example, Kelly Example": "group"}
    # Kelly's email thread and phone thread roll up to one person.
    days = query(home, "SELECT day, received, sent FROM mart.person_day WHERE person = 'Kelly Example' ORDER BY day")
    assert [(str(d), r, s) for d, r, s in days] == [("2026-05-04", 1, 1), ("2026-05-08", 0, 1)]


def test_ios_details(factory):
    home, _, _ = factory
    rows = dict(query(home, "SELECT body, kind FROM mart.message WHERE 'iphone' = ANY(seen_on)"))
    assert rows["Yes, Friday at 10 works"] == "message"  # decoded from attributedBody
    assert rows["Loved “Yes, Friday at 10 works”"] == "reaction"
    sent_at = query(home, "SELECT sent_at AT TIME ZONE 'UTC' FROM core.message WHERE body = 'Printer is installed'")
    assert sent_at[0][0] == datetime(2026, 5, 8, 16, 0, 0)


def test_rcs_is_told_apart_from_mms():
    from datafactory.sources.android_smsbr import _mms_service

    multipart = "application/vnd.wap.multipart.related"
    assert _mms_service("text/plain", "proto:abc", incoming=True) == "rcs"
    assert _mms_service("image/jpeg", "proto:abc", incoming=True) == "rcs"
    assert _mms_service(multipart, "proto:abc", incoming=True) == "mms"
    assert _mms_service(multipart, "proto:abc", incoming=False) == "rcs_or_mms"
    assert _mms_service(multipart, "T18a2b", incoming=False) == "mms"
    assert _mms_service(None, None, incoming=True) == "mms"


def test_mms_group(factory):
    home, _, _ = factory
    row = query(home, "SELECT sender_name, conversation_kind, n_attachments, sent_at AT TIME ZONE 'UTC' FROM mart.message WHERE body = 'Photo of the new rack'")
    assert row == [("Jesse Example", "group", 1, datetime(2026, 4, 1, 12, 0, 0))]


def test_reingest_is_idempotent_and_rebuild_matches(factory, capsys):
    home, src, run = factory
    before = query(home, "SELECT count(*), count(DISTINCT message_id) FROM core.message")
    run("ingest", "android-smsbr-xml", str(src / "pixel.xml"), "--device", "pixel")
    assert "already in vault" in capsys.readouterr().out
    assert query(home, "SELECT count(*) FROM meta.snapshot")[0][0] == 4
    assert query(home, "SELECT count(*), count(DISTINCT message_id) FROM core.message") == before
    run("rebuild")
    assert query(home, "SELECT count(*), count(DISTINCT message_id) FROM core.message") == before


def test_cli_reports_run(factory, capsys):
    _, _, run = factory
    run("timeline", "--who", "jesse", "--grain", "month")
    out = capsys.readouterr().out
    assert "2026-03-01" in out and "2026-06-01" in out and "Kelly" not in out
    run("search", "printer", "--who", "kelly")
    assert "(2 rows)" in capsys.readouterr().out
    run("audit", "--min-received", "1")
    assert "One-sided months" in capsys.readouterr().out


def test_refuses_data_dir_inside_a_git_repo(tmp_path):
    (tmp_path / ".git").mkdir()
    with pytest.raises(SystemExit):
        main(["--home", str(tmp_path / "data"), "init"])

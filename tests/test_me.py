"""Who is the owner: their own numbers on other phones, and their own contact card.

An iPhone that shares a thread with one friend and the owner's Android number
sees a group of two. The warehouse has to read that as the thread with the
friend, and what the Android sent as the owner's words.

All names and numbers are fictional (555-01xx range, example.com).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from test_pipeline import apple_ns, ms

from datafactory import cases, me, storybuilder, warehouse
from datafactory.cli import main
from datafactory.config import Config
from datafactory.dashboard import server

ME_ANDROID, ME_IPHONE, ME_MAIL, ME_OLD = "+12025550100", "+12025550101", "me@example.com", "old@example.com"
ROWAN = "+12025550155"

PIXEL_XML = f"""<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="2">
  <sms address="{ROWAN}" date="{ms(2026, 4, 1, 9, 0, 0)}" type="1" body="Morning! Coffee later?" contact_name="Rowan Partner" />
  <sms address="{ROWAN}" date="{ms(2026, 4, 1, 9, 5, 0)}" type="2" body="Yes, at ten." contact_name="Rowan Partner" />
</smses>
"""

VCF = f"""BEGIN:VCARD
VERSION:3.0
FN:Rowan Partner
TEL;type=CELL:{ROWAN}
END:VCARD
BEGIN:VCARD
VERSION:3.0
FN:Morgan Owner
TEL;type=CELL:{ME_ANDROID}
TEL;type=IPHONE:{ME_IPHONE}
EMAIL;type=INTERNET:{ME_MAIL}
END:VCARD
"""


def make_smsdb(path: Path) -> None:
    """The iPhone's view: a thread with Rowan AND the owner's Android number, a thread with the
    Android number alone (notes to self), and one with an old address of the owner's."""
    con = sqlite3.connect(path)
    con.executescript(
        f"""
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT, service TEXT);
        CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, guid TEXT, chat_identifier TEXT, style INTEGER);
        CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        CREATE TABLE message (ROWID INTEGER PRIMARY KEY, guid TEXT, text TEXT, attributedBody BLOB,
            handle_id INTEGER, service TEXT, date INTEGER, is_from_me INTEGER,
            cache_has_attachments INTEGER, associated_message_type INTEGER, item_type INTEGER);
        INSERT INTO handle VALUES (1, '{ROWAN}', 'SMS'), (2, '{ME_ANDROID}', 'SMS'), (3, '{ME_OLD}', 'iMessage');
        INSERT INTO chat VALUES (1, 'SMS;+;chat100', 'chat100', 43), (2, 'SMS;-;{ME_ANDROID}', '{ME_ANDROID}', 45),
                                (3, 'iMessage;-;{ME_OLD}', '{ME_OLD}', 45);
        INSERT INTO chat_handle_join VALUES (1, 1), (1, 2), (2, 2), (3, 3);
        """
    )
    rows = [
        (1, "g1", "Dinner at seven?", None, 1, "SMS", apple_ns(2026, 4, 2, 17, 0, 0), 0, 0, 0, 0),
        (2, "g2", "Yes, see you there.", None, 2, "SMS", apple_ns(2026, 4, 2, 17, 2, 0), 0, 0, 0, 0),   # sent from the Android
        (3, "g3", "Leaving now.", None, 0, "SMS", apple_ns(2026, 4, 2, 18, 30, 0), 1, 0, 0, 0),          # sent from the iPhone
        (4, "g4", "Note to self: buy stamps.", None, 2, "SMS", apple_ns(2026, 4, 3, 8, 0, 0), 0, 0, 0, 0),
        (5, "g5", "Forwarding this to my new address.", None, 3, "iMessage", apple_ns(2026, 4, 4, 8, 0, 0), 0, 0, 0, 0),
    ]
    con.executemany("INSERT INTO message VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO chat_message_join VALUES (?, ?)", [(1, 1), (1, 2), (1, 3), (2, 4), (3, 5)])
    con.commit()
    con.close()


@pytest.fixture()
def phones(tmp_path):
    home, src = tmp_path / "home", tmp_path / "exports"
    src.mkdir()
    (src / "pixel.xml").write_text(PIXEL_XML)
    (src / "contacts.vcf").write_text(VCF)
    make_smsdb(src / "sms.db")
    run = lambda *argv: main(["--home", str(home), *argv])  # noqa: E731
    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"
    cfg.save()
    run("device", "add", "pixel", "--platform", "android", "--number", ME_ANDROID)
    run("device", "add", "iphone", "--platform", "ios")     # the iPhone was never told the owner's numbers
    run("ingest", "android-smsbr-xml", str(src / "pixel.xml"), "--device", "pixel")
    run("ingest", "ios-smsdb", str(src / "sms.db"), "--device", "iphone")
    run("ingest", "vcard", str(src / "contacts.vcf"), "--device", "iphone")
    return home, run


def ask(home: Path, sql: str, params=()):
    con = warehouse.connect(Config.load(home))
    try:
        return con.execute(sql, list(params)).fetchall()
    finally:
        con.close()


def card(home: Path, name: str) -> str:
    return ask(home, "SELECT person_id FROM core.person WHERE display_name = ?", [name])[0][0]


def test_my_other_number_is_me_not_one_more_person(phones):
    home, _ = phones
    # The number given for the Android, and with it the rest of the card it sits on.
    assert {r[0] for r in ask(home, "SELECT handle FROM core.own_handle")} == {ME_ANDROID, ME_IPHONE, ME_MAIL}
    # One thread with Rowan, holding what both phones saw; no group of "Rowan and me".
    threads = ask(home, "SELECT title, kind, n_messages FROM core.conversation ORDER BY title")
    assert ("Rowan Partner", "direct", 5) in threads
    assert not [t for t in threads if t[1] == "group"]
    # What my Android sent into that thread, I sent.
    said = dict(ask(home, "SELECT body, sender_name || '/' || direction FROM mart.message"))
    assert said["Yes, see you there."] == "me/out"
    assert said["Leaving now."] == "me/out"
    assert said["Dinner at seven?"] == "Rowan Partner/in"
    # A note to myself stays a thread with myself, and is mine.
    assert ("Morgan Owner", "direct", 1) in threads
    assert said["Note to self: buy stamps."] == "me/out"
    # An address nobody has said is mine is still somebody else.
    assert said["Forwarding this to my new address."] == f"{ME_OLD}/in"


def test_without_knowing_who_i_am_nothing_is_regrouped(phones):
    home, _ = phones
    con = warehouse.connect(Config.load(home))
    try:
        warehouse.build(con)     # no config: nobody's numbers are the owner's
        assert con.execute("SELECT count(*) FROM core.own_handle").fetchone()[0] == 0
        assert con.execute("""SELECT count(*) FROM core.message_seen s JOIN stg.message_obs o USING (snapshot_id, source_pk)
                              WHERE s.conversation_key != o.conversation_key OR s.direction != o.direction
                                 OR s.sender IS DISTINCT FROM o.sender""").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM core.conversation WHERE kind = 'group'").fetchone()[0] == 1
        who = con.execute("SELECT sender_name FROM mart.message WHERE body = 'Yes, see you there.'").fetchone()[0]
        assert who == "Morgan Owner"     # the mistake this module exists to undo
    finally:
        con.close()


def test_the_app_shows_me_as_me(phones):
    home, _ = phones
    cfg = Config.load(home)
    mine = card(home, "Morgan Owner")
    listed = {p["name"]: p for p in server.api_people(cfg, server.Params({}))["items"]}
    assert listed["Morgan Owner"]["you"] and not listed["Rowan Partner"]["you"]
    assert server.api_person(cfg, server.Params({"id": mine}))["you"] == "phone"
    assert server.api_person(cfg, server.Params({"id": card(home, "Rowan Partner")}))["you"] is None
    you = server.api_settings(cfg, server.Params({}))["you"]
    assert [(p["name"], p["handles"], p["why"]) for p in you["people"]] == [("Morgan Owner", 3, "phone")] and not you["regroup"]


def test_i_cannot_be_one_of_the_people_in_a_story(phones):
    home, _ = phones
    cfg = Config.load(home)
    mine, rowan = {"id": card(home, "Morgan Owner")}, {"id": card(home, "Rowan Partner")}
    # Picked alone: the question stays open, and the page is told why.
    draft = storybuilder.draft(cfg, {"kind": "relationships", "people": [mine]})
    assert draft["next"] == "who" and draft["you"] == [mine] and not draft["people"]
    # Picked along with somebody: left out, the story is about the somebody.
    draft = storybuilder.draft(cfg, {"kind": "relationships", "people": [rowan, mine]})
    assert [p["name"] for p in draft["people"]] == ["Rowan Partner"] and draft["title"] == "Rowan and me"
    with pytest.raises(storybuilder.Problem, match="That is you"):
        storybuilder.create(cfg, {"kind": "relationships", "people": [mine], "about": "x", "period": "all"})
    # The same from a terminal, where people are named by a search term.
    con = cases._open(cfg)
    try:
        with pytest.raises(SystemExit, match="is you"):
            cases.people(con, cfg, {"names": ["Morgan Owner"]})
        who = cases.people(con, cfg, {"names": ["Morgan Owner", "Rowan Partner"]})
        assert set(who["handles"]) == {ROWAN} and len(who["conversations"]) == 1
    finally:
        con.close()


def test_saying_this_is_me_and_this_is_not_me(phones, capsys):
    home, run = phones
    cfg = Config.load(home)
    old = "h:" + ME_OLD
    assert not {p["id"]: p for p in server.api_people(cfg, server.Params({"q": "old@"}))["items"]}[old]["you"]
    # In the app: shown at once, and the app says the threads wait for a build (it may not write the warehouse).
    out = server.save_me(cfg, {"id": old, "mine": True})
    assert out["you"] == "marked" and out["regroup"]
    assert {p["id"]: p for p in server.api_people(cfg, server.Params({"q": "old@"}))["items"]}[old]["you"]
    assert ask(home, "SELECT sender_name FROM mart.message WHERE body LIKE 'Forwarding%'") == [(ME_OLD,)]
    run("build")
    assert ask(home, "SELECT sender_name, direction FROM mart.message WHERE body LIKE 'Forwarding%'") == [("me", "out")]
    assert not server.api_me(cfg, server.Params({}))["regroup"]
    # "This is not me" outranks a number given for a phone and the card it sits on.
    mine = card(home, "Morgan Owner")
    out = server.save_me(cfg, {"id": mine, "mine": False})
    assert out["you"] is None and out["regroup"] and [p["id"] for p in out["people"]] == [old]
    con = cases._open(cfg)
    try:
        assert me.handles(con, cfg) == {ME_OLD}
        assert set(cases.people(con, cfg, {"names": ["Morgan Owner"]})["handles"]) == {ME_ANDROID, ME_IPHONE, ME_MAIL}
    finally:
        con.close()
    with pytest.raises(server.ApiError):
        server.save_me(cfg, {"id": "p_nobody", "mine": True})
    # From a terminal: said and rebuilt in one step, and nothing personal is printed unless asked for.
    capsys.readouterr()
    run("me", "add", "morgan")
    run("me")
    printed = capsys.readouterr().out
    assert "marked as yours" in printed and "4 numbers and addresses, 1 contact card among them" in printed
    assert "Morgan" not in printed and "555" not in printed and "example.com" not in printed
    assert ask(home, "SELECT count(*) FROM core.conversation WHERE kind = 'group'") == [(0,)]
    run("me", "--show")
    assert "Morgan Owner" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="contacts match"):
        run("me", "add", "an")       # Rowan and Morgan both: never a guess

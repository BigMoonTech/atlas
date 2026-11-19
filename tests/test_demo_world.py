"""The big fictional factory: the frozen plan, the written corpus and every export format, end to end.

Everything in it is invented (555-01xx numbers, example.com, made-up people
and town names); one test checks exactly that.
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from datafactory import warehouse
from datafactory.config import Config

pytest.importorskip("PIL")   # the stand-in photos are drawn with Pillow

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_world.py"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("demo_world", SCRIPT)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    home = tmp_path_factory.mktemp("world") / "home"
    demo.build(home)
    plan = json.loads((demo.CORPUS / "plan.json").read_text(encoding="utf-8"))
    con = warehouse.connect(Config.load(home))
    yield demo, plan, home, con
    con.close()


def column(con, sql: str, *args) -> set:
    return {row[0] for row in con.execute(sql, list(args)).fetchall()}


def test_the_frozen_plan_is_what_the_planner_makes(world):
    """The corpus was written against plan.json. If the planner drifts, the text no longer fits the calendar."""
    demo, plan, *_ = world
    assert demo.planner.make() == plan


def test_every_scene_is_written_and_nothing_real_is_in_it(world):
    demo, plan, *_ = world
    _, corpus, problems = demo.load()
    assert problems == []
    assert len(corpus) == len(plan["scenes"])


def test_a_client_never_asks_for_the_same_job_twice(world):
    """So a question like "when was the router replaced there" has one answer."""
    _, plan, *_ = world
    asked = [(job["client"], job["problem"]) for job in plan["jobs"]]
    assert len(asked) == len(set(asked))


def test_every_kind_of_record_arrives(world):
    _, plan, _, con = world
    assert column(con, "SELECT source_type FROM meta.snapshot") == {
        "android-smsbr-xml", "android-smsbr-calls", "android-visualvoicemail", "folder", "google-timeline", "ios-backup", "vcard"}
    assert column(con, "SELECT unnest(services) FROM core.message") == {"sms", "mms", "rcs", "rcs_or_mms", "imessage"}
    assert column(con, "SELECT kind FROM core.message") == {"message", "reaction", "system"}
    assert column(con, "SELECT kind FROM core.conversation") == {"direct", "group"}
    assert column(con, "SELECT kind FROM core.location") == {"visit", "move", "path", "workout", "photo"}
    assert column(con, "SELECT label FROM core.location WHERE kind = 'move'") == {"IN_PASSENGER_VEHICLE", "WALKING", "RUNNING", "FLYING"}
    assert column(con, "SELECT direction FROM core.call") == {"in", "out", "missed", "rejected", "blocked"}
    messages, calls, voicemails, read, photos, located, held, missing = con.execute(
        """SELECT (SELECT count(*) FROM core.message), (SELECT count(*) FROM core.call), (SELECT count(*) FROM core.voicemail),
                  (SELECT count(transcript) FROM core.voicemail), (SELECT count(*) FROM core.photo),
                  (SELECT count(latitude) FROM core.photo), (SELECT count(home_path) FROM core.attachment),
                  (SELECT count(*) FROM core.attachment WHERE home_path IS NULL)""").fetchone()
    assert messages > 19_000
    assert calls == len(plan["calls"]) and voicemails == len(plan["voicemails"])
    assert 0 < read < voicemails          # only the iPhone transcribes
    assert photos > 1_200 and 0 < located < photos
    assert held > 200 and missing > 0     # some attachments were cleared off the phone


def test_history_exported_twice_is_one_message(world):
    *_, con = world
    seen, unique, twice = con.execute(
        "SELECT (SELECT count(*) FROM stg.message_obs), count(*), count(*) FILTER (WHERE n_observations = 2) FROM core.message").fetchone()
    assert twice > 5_000 and seen == unique + twice


def test_both_phones_are_the_owner_and_people_join_across_them(world):
    _, plan, _, con = world
    assert column(con, "SELECT handle FROM core.own_handle") >= {plan["meta"]["iphone_number"], plan["meta"]["android_number"]}
    both = column(con, "SELECT c.title FROM core.conversation c JOIN core.message m USING (conversation_key) "
                       "GROUP BY c.title HAVING count(DISTINCT m.seen_on) > 1")
    assert {"Mom", "Sam Castellanos"} <= both       # the same thread, carried from the Android to the iPhone
    assert con.execute("SELECT count(*) FROM core.person_handle h JOIN core.person p USING (person_id) WHERE p.display_name = 'Tess Avery'").fetchone()[0] == 2


def test_only_fictional_numbers_and_addresses(world):
    *_, con = world
    handles = column(con, "SELECT handle FROM core.conversation_participant") | column(con, "SELECT handle FROM core.call WHERE handle IS NOT NULL")
    fictional = re.compile(r"\+1\d{3}55501\d\d|[\w.]+@example\.com|\d{5,6}|vote-info")
    assert [h for h in handles if not fictional.fullmatch(h)] == []


def test_browser_and_wifi_data_stay_out_of_the_vault(world):
    _, _, home, _ = world
    kept = [p.as_posix() for p in (home / "vault" / "iphone").rglob("*") if p.is_file()]
    assert any(p.endswith("Library/Safari/Bookmarks.db") for p in kept)
    assert any(p.endswith("AppDomain-com.example.notes/Documents/notes.txt") for p in kept)
    assert not [p for p in kept if "Safari/History" in p or "wifi" in p.lower() or "chrome" in p.lower()]


def test_the_records_say_what_the_plan_says(world):
    """The plan is the answer key: a trip puts the phone in that town, and a job on site puts it at the client's door."""
    _, plan, _, con = world
    zone = ZoneInfo(plan["meta"]["timezone"])
    towns = {t["id"]: t["name"] for t in plan["towns"]}
    for trip in plan["trips"]:
        first, last = datetime.fromisoformat(trip["first"]), datetime.fromisoformat(trip["last"])
        middle = (first + (last - first) / 2).date()
        assert towns[trip["town"]] in column(con, "SELECT city FROM mart.day_place WHERE day = ?", middle), trip["title"]
    sites = {c["id"]: plan["places"][c["site"]] for c in plan["clients"]}
    onsite = [j for j in plan["jobs"] if j["status"] == "done" and j["mode"] == "onsite"]
    assert len(onsite) > 40
    for job in onsite:
        begin, end = (datetime.fromisoformat(job[k]).replace(tzinfo=zone) for k in ("work_from", "work_to"))
        site = sites[job["client"]]
        there = con.execute(
            """SELECT count(*) FROM core.location WHERE kind = 'visit' AND abs(latitude - ?) < 0.001 AND abs(longitude - ?) < 0.001
               AND started_at <= ? AND ended_at >= ?""", [site["lat"], site["lon"], begin + (end - begin) / 2, begin + (end - begin) / 2]).fetchone()[0]
        assert there, job["id"]

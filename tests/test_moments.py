"""Moments: storylines picked by how a conversation felt ("every positive conversation").

A Moments storyline is read once a day and nothing after: every moment the reader finds is its own
event, graded by a fixed rubric. It can take in everybody the owner writes with.

No model server is contacted: the reader is scripted. All names and numbers are fictional
(555-01xx range, example.com).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from datafactory import cases, localai, storybuilder
from datafactory.cli import main
from datafactory.config import Config
from datafactory.dashboard import server

ME, ME_OLD = "+12025550100", "+12025550111"
AVERY, BOSS, RILEY, PROMO = "+12025550121", "+12025550122", "+12025550123", "+12025550126"


def at(day: int, hour: int, minute: int = 0) -> int:
    return int(datetime(2026, 5, day, hour, minute, tzinfo=timezone.utc).timestamp() * 1000)


TEXTS = [  # (day, hour, minute, number, name, incoming, body)
    (4, 9, 0, AVERY, "Avery Pal", True, "I GOT THE JOB! They called this morning"),
    (4, 9, 2, AVERY, "Avery Pal", False, "Congratulations, I knew you would. Dinner on me Friday."),
    (4, 9, 5, AVERY, "Avery Pal", True, "You are the best. Those pep talks got me through."),
    (4, 14, 0, BOSS, "Jordan Boss", True, "Can you send the report by 5"),
    (4, 14, 1, BOSS, "Jordan Boss", False, "Sure"),
    (5, 8, 0, RILEY, "Riley Sibling", True, "Oh great, you forgot the birthday AGAIN."),
    (5, 8, 3, RILEY, "Riley Sibling", False, "I know, I feel terrible. Calling now."),
    (5, 8, 20, RILEY, "Riley Sibling", True, "Just teasing a little. Love you, dummy."),
    (5, 8, 22, RILEY, "Riley Sibling", False, "Love you too. Thanks for covering for me."),
    (5, 21, 0, ME_OLD, "Morgan Owner", True, "Note to self: buy stamps."),
    (6, 11, 0, AVERY, "Avery Pal", False, "The results came back. All clear."),
    (6, 11, 1, AVERY, "Avery Pal", True, "Oh thank goodness. So relieved for you."),
    (6, 15, 0, BOSS, "Jordan Boss", True, "Great work on the presentation today."),
    (6, 15, 4, BOSS, "Jordan Boss", False, "Thank you, that means a lot!"),
    (7, 18, 0, RILEY, "Riley Sibling", True, "what time is dinner"),
    (7, 18, 1, RILEY, "Riley Sibling", False, "7"),
    (8, 7, 30, RILEY, "Riley Sibling", True, "Proud of you."),
    (9, 10, 0, PROMO, "(Unknown)", True, "Congratulations! You have been pre-approved. Reply STOP to opt out."),
    (10, 23, 50, AVERY, "Avery Pal", True, "Lunch was fun today"),            # a conversation that runs past midnight
    (11, 0, 10, AVERY, "Avery Pal", False, "It was. Same time next week?"),
]

# What a sensible reader finds: (a text of the day, title, category, the texts cited, confidence, what it assumed, strength).
FOUND = [
    ("I GOT THE JOB", "Avery got the job", "good news or celebration", ["I GOT THE JOB", "Congratulations", "You are the best"], "high", "", "milestone"),
    ("Just teasing", "Riley teasing about the birthday", "affection or closeness",
     ["Oh great", "I know, I feel", "Just teasing", "Love you too"], "medium", "The teasing was friendly.", "nice"),
    ("All clear", "Relief with Avery over the results", "support or comfort", ["All clear", "thank goodness"], "high", "", "high point"),
    ("Great work", "Praise from Jordan", "thanks or praise", ["Great work", "means a lot"], "high", "", "high point"),
    ("Proud of you", "Riley is proud", "affection or closeness", ["Proud of you"], "low", "It may be about something else.", "nice"),
    ("Lunch was fun", "Lunch with Avery", "laughter or fun", ["Lunch was fun"], "medium", "", "nice"),
    ("Same time next week", "Avery wants to do it again", "something to look forward to", ["Same time next week"], "medium", "", "nice"),
]
TITLES = [title for _, title, *_ in FOUND if title != "Avery wants to do it again"]      # that one is joined to the lunch


class Reader:
    """Stands in for the model on the two prompts a Moments storyline sends (a day, and a moment read a
    second time), and refuses every other."""

    def __init__(self):
        self.calls, self.days = [], []

    def __call__(self, cfg, messages, schema, max_tokens=2000, think=False, endpoint=None):
        system, user = messages[0]["content"], messages[1]["content"]
        if system == cases.CHECK_RULES:
            self.calls.append("check")
            assert "* (2026-05-" in user        # the lines the first reader pointed to are marked
            return {"holds": "no" if "Riley is proud" in user else "yes", "feeling": "affection or closeness", "why": "scripted"}
        assert system.startswith(cases.TONE_FINDING_RULES), "a Moments storyline groups nothing and reviews nothing"
        assert {"title", "strength"} <= set(schema["properties"]["events"]["items"]["required"])
        assert "List at most 8." in user
        self.calls.append("find")
        self.days.append(user.split("DAY UNDER REVIEW: ")[1].split()[1])
        day = user.split("RECORDS FOR THIS DAY")[1].split("LATER MESSAGES")[0]
        line = lambda text: next((ln.split()[0] for ln in day.splitlines() if text in ln), None)  # noqa: E731
        events = [{"title": title, "what": f"{title}.", "category": category, "stage": "asked", "where": "unknown",
                   "evidence": [line(text) for text in cited] + (["E99"] if trigger == "Great work" else []),
                   "observed": "As the lines say.", "inferred": assumed, "confidence": confidence, "strength": strength}
                  for trigger, title, category, cited, confidence, assumed, strength in FOUND if line(trigger)]
        if line("what time is dinner"):
            events.append({"title": "Dinner time", "what": "Logistics.", "category": "nothing notable", "stage": "asked",
                           "where": "remote", "evidence": [line("what time is dinner")], "observed": "", "inferred": "",
                           "confidence": "high", "strength": "nice"})
        return {"day_summary": "scripted", "work_related": False, "events": events}


@pytest.fixture()
def talk(tmp_path, capsys, monkeypatch):
    home, src = tmp_path / "home", tmp_path / "exports"
    src.mkdir()
    (src / "sms.xml").write_text("<?xml version='1.0' encoding='UTF-8' ?>\n<smses>\n" + "".join(
        f'  <sms address="{number}" date="{at(day, hour, minute)}" type="{1 if incoming else 2}" body="{body}" '
        f'contact_name="{name}" />\n' for day, hour, minute, number, name, incoming, body in TEXTS) + "</smses>\n")

    def run(*argv: str) -> str:
        main(["--home", str(home), *argv])
        return capsys.readouterr().out

    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"
    cfg.save()
    run("device", "add", "phone", "--platform", "android", "--number", ME)
    run("device", "add", "old-phone", "--platform", "android", "--number", ME_OLD)
    run("ingest", "android-smsbr-xml", str(src / "sms.xml"), "--device", "phone")
    reader = Reader()
    monkeypatch.setattr(localai, "chat_json", reader)
    monkeypatch.setattr(localai, "model_name", lambda cfg, endpoint=None: "scripted")
    monkeypatch.setattr(localai, "models", lambda cfg, endpoint=None: [{"id": "scripted"}])
    return home, run, reader


EVERYONE = {"kind": "moments", "everyone": True, "period": "all"}


def test_the_builder_asks_which_moments_and_takes_everyone(talk):
    home, run, reader = talk
    cfg = Config.load(home)
    keys = lambda answers: [s["key"] for s in storybuilder.steps(answers)]  # noqa: E731
    assert keys({"kind": "moments"}) == ["kind", "who", "about", "want", "when", "title"]
    assert keys({"kind": "moments", "everyone": True}) == ["kind", "who", "want", "when", "title"]   # nobody to describe
    who = storybuilder.steps({"kind": "moments"})[1]
    assert who["everyone"] and not who["solo"] and not who["done"]
    assert not storybuilder.steps({"kind": "travel", "everyone": True})[1]["done"]      # only this kind takes everybody
    # The default answer is "every positive conversation"; the hard ones are asked for.
    bright, hard = storybuilder.focus("moments", {}), storybuilder.focus("moments", {"want": ["hard"]})
    assert "good news" in bright and "laughter" in bright and "disagreement" not in bright
    assert "disagreement" in hard and "good news" not in hard
    draft = storybuilder.draft(cfg, {"kind": "moments", "everyone": True})
    assert draft["everyone"] and draft["read_once"] and draft["title"] == "Every positive conversation" and draft["next"] == "want"
    assert storybuilder.draft(cfg, {**EVERYONE, "want": ["hard"]})["title"] == "The hard conversations"
    assert storybuilder.draft(cfg, {**EVERYONE, "want": ["good", "hard"]})["title"] == "Moments that mattered"
    # One request per day at a pace of its own, then a second reading of about one moment in four. No grouping.
    sized = storybuilder.draft(cfg, {**EVERYONE, "want": ["good"]})["estimate"]
    assert sized["active_days"] == 7 and sized["events_expected"] == 14 and sized["second_readings"] == 4
    assert sized["requests"] == 7 + 4 and not sized["measured"]
    assert sized["seconds"] == {"days": round(7 * cases.RATES["day"] * cases.PACES["moments-all"]["day"]),
                                "grouping": 0, "reviews": round(4 * cases.RATES["check"]), "matching": 0}
    assert reader.calls == []


def test_everyone_is_every_thread_i_have_written_in(talk):
    home, run, reader = talk
    cfg = Config.load(home)
    con = cases._open(cfg)
    try:
        who = cases.people(con, cfg, {"lens": "tone", "everyone": True})
        titles = {r[0] for r in con.execute(
            "SELECT title FROM core.conversation WHERE conversation_key IN (SELECT unnest(?))", [who["conversations"]]).fetchall()}
        # Not the advertisement nobody answered, and not the notes to myself.
        assert titles == {"Avery Pal", "Jordan Boss", "Riley Sibling"} and who["handles"] == {} and who["everyone"]
        days = cases.active_days(con, who, cases.Geo(con), None, None)
        assert days == ["2026-05-04", "2026-05-05", "2026-05-06", "2026-05-07", "2026-05-08", "2026-05-10", "2026-05-11"]
        text = cases.bundle_text(cases.bundle(con, who, cases.Geo(con), "2026-05-05"))
        assert "Just teasing" in text and "buy stamps" not in text
        assert "everyone the owner exchanges messages with" in cases._briefing(cfg, {"lens": "tone"}, who)
    finally:
        con.close()


def test_a_moments_story_is_read_once_a_day_and_graded_by_rubric(talk):
    home, run, reader = talk
    cfg = Config.load(home)
    made = storybuilder.create(cfg, EVERYONE)
    assert made["id"] == "every-positive-conversation" and made["case"]["lens"] == "tone" and made["case"]["everyone"]
    result = cases.run(cfg, made["id"])
    by_title = {e["title"]: e for e in result["episodes"]}
    assert set(by_title) == set(TITLES)                      # "nothing notable" is not a moment
    twice = {title for title, e in by_title.items() if cases.second_reading(e)}
    # One request per day, then a second reading of the moments that call for one. No grouping, no review.
    assert reader.calls.count("find") == 7 and reader.calls.count("check") == len(twice) and len(reader.calls) == 7 + len(twice)
    assert result["read_once"] and result["everyone"] and not result["partial"] and result["lens"] == "tone"
    job = by_title["Avery got the job"]
    assert (job["start"], job["end"], job["work_dates"], job["mode"]) == ("2026-05-04", "2026-05-04", ["2026-05-04"], "remote")
    assert job["reviews"] == [] and job["story"] == "Avery got the job. As the lines say." and job["movements"] == []
    assert [line["kind"] for line in job["evidence"]] == ["message"] * 3 and {line["from"] for line in job["evidence"]} == {"Avery Pal", "me"}
    # A conversation that ran past midnight was found in two halves and is one moment.
    lunch = by_title["Lunch with Avery"]
    assert lunch["findings"] == ["F2026-05-10.1", "F2026-05-11.1"] and (lunch["start"], lunch["end"]) == ("2026-05-10", "2026-05-11")
    assert lunch["summary"] == "Lunch with Avery. Avery wants to do it again." and len(lunch["evidence"]) == 2
    # Which ones are read twice: every one the reader was unsure of, every milestone, one in eight of the rest.
    assert {"Riley teasing about the birthday", "Riley is proud", "Lunch with Avery", "Avery got the job"} <= twice
    assert (job["strength"], job["second"]["because"]) == ("milestone", "milestone")
    assert by_title["Riley is proud"]["second"] == {"holds": "no", "feeling": "affection or closeness", "why": "scripted", "because": "unsure"}
    grade = lambda title: (by_title[title]["confidence"]["likelihood"], by_title[title]["confidence"]["score"],  # noqa: E731
                           by_title[title]["confidence"]["evidence_grade"])
    assert grade("Avery got the job") == ("Very likely", 93, "B")                   # plain words, both of us; a second reading agreed
    assert grade("Riley teasing about the birthday") == ("Likely", 77, "A")         # the natural reading, four lines, agreed
    assert grade("Lunch with Avery") == ("Likely", 73, "B")
    assert grade("Riley is proud") == ("Unlikely", 28, "C")                         # a guess on one line, and the second reading said no
    assert by_title["Riley is proud"]["alternatives"] == ["It may be about something else."]
    assert by_title["Riley teasing about the birthday"]["alternatives"] == []      # what was assumed is another reading only for a guess
    praise, sampled = by_title["Praise from Jordan"]["confidence"], "Praise from Jordan" in twice
    assert praise["score"] == 83 + (5 if sampled else 0) and any("do not exist" in reason for reason in praise["reasons"])
    assert all(e["confidence"]["likelihood"] != "Almost certain" for e in result["episodes"])
    tally = result["second_reading"]
    assert (tally["moments"], tally["checked"], tally["no"], tally["yes"]) == (6, len(twice), 1, len(twice) - 1)
    assert tally["sample"]["checked"] == len(twice) - 4
    # The owner's yes still settles one, and a regrade changes nothing a rerun would not.
    cases.confirm(cfg, made["id"], job["id"], "yes", "the Friday dinner was great")
    assert cases.load(cfg, made["id"])["episodes"][0]["owner"]["verdict"] == "yes"
    assert cases.regrade(cfg, made["id"]) == {}
    # Reading it again asks the model nothing.
    asked = len(reader.calls)
    cases.run(cfg, made["id"])
    assert len(reader.calls) == asked
    # Its own pace is kept apart from the one work and life storylines are timed by.
    kept = json.loads((home / "analysis" / "rates.json").read_text())
    assert "day" in kept["by"]["moments-all"] and "day" not in kept
    (home / "analysis" / "rates.json").write_text(json.dumps({"model": "scripted", "day": 5.0, "by": {"moments-all": {"day": 21.0}}}))
    assert (cases.rates(cfg)["day"], cases.rates(cfg)["measured"]) == (5.0, True)
    assert (cases.rates(cfg, "moments-all")["day"], cases.rates(cfg, "moments-all")["measured"]) == (21.0, True)
    assert (cases.rates(cfg, "moments")["day"], cases.rates(cfg, "moments")["measured"]) == (5.0, False)   # not timed yet: the usual day
    listed = {c["id"]: c for c in server.api_cases(cfg, server.Params({}))["cases"]}[made["id"]]
    assert listed["everyone"] and listed["kind"] == "moments" and listed["episodes"] == 6 and not listed["partial"]
    # Chapters and months come with every storyline that has been read; nothing here is tied to anything else.
    loaded = cases.load(cfg, made["id"])
    assert loaded["chapters"] == [] and [m["month"] for m in loaded["months"]] == ["2026-05"] and loaded["months"][0]["standouts"] == 3


def test_a_story_about_named_people_reads_only_their_threads(talk):
    home, run, reader = talk
    cfg = Config.load(home)
    con = cases._open(cfg)
    avery = {"id": con.execute("SELECT person_id FROM core.person WHERE display_name = 'Avery Pal'").fetchone()[0]}
    con.close()
    made = storybuilder.create(cfg, {"kind": "moments", "people": [avery], "about": "My oldest friend.", "period": "all"})
    assert made["case"]["title"] == "Good moments with Avery" and "everyone" not in made["case"]
    result = cases.run(cfg, made["id"])
    assert sorted(reader.days) == ["2026-05-04", "2026-05-06", "2026-05-10", "2026-05-11"]
    assert [e["title"] for e in result["episodes"]] == ["Avery got the job", "Relief with Avery over the results", "Lunch with Avery"]
    assert not result["everyone"] and result["people"] == ["Avery Pal"]


def test_at_most_eight_moments_a_day(talk, monkeypatch):
    home, run, reader = talk
    cfg = Config.load(home)
    con = cases._open(cfg)
    try:
        who = cases.people(con, cfg, {"lens": "tone", "everyone": True})
        day = cases.bundle(con, who, cases.Geo(con), "2026-05-04")
    finally:
        con.close()
    many = [{"title": f"Moment {n}", "what": "x", "category": "laughter or fun", "stage": "payment", "where": "client_site",
             "evidence": ["E1"], "observed": "", "inferred": "", "confidence": "high"} for n in range(12)]
    monkeypatch.setattr(localai, "chat_json", lambda *a, **k: {"day_summary": "", "work_related": False, "events": many})
    found = cases.find(cfg, "briefing", day, cases.lens_of({"lens": "tone"}))["events"]
    assert len(found) == cases.MOMENTS_A_DAY
    assert {(e["stage"], e["where"], e["strength"]) for e in found} == {("done_remote", "remote", "nice")}   # it took place, in the records
    busy = {"items": [{"kind": "message"}] * 200 + [{"kind": "location"}] * 50}
    assert cases.most_moments(busy) == 13 and cases.most_moments({"items": [{"kind": "message"}] * 900}) == 16   # a big day is allowed more


def test_stopping_keeps_the_story_so_far(talk):
    home, run, reader = talk
    cfg = Config.load(home)
    cfg.data["local_ai"] = {"parallel": 1}      # one day at a time, so "after two days" means two days
    cfg.save()
    made = storybuilder.create(cfg, EVERYONE)
    with pytest.raises(cases.Stopped):
        cases.run(cfg, made["id"], halt=lambda: len(reader.calls) >= 2)
    so_far = cases.load(cfg, made["id"])
    assert so_far["partial"] and (so_far["days_read"], so_far["days_total"]) == (2, 7)
    assert [e["title"] for e in so_far["episodes"]] == ["Avery got the job", "Riley teasing about the birthday"]
    assert reader.calls == ["find", "find"] and not any(e.get("second") for e in so_far["episodes"])     # no second readings yet
    state = server.api_run(cfg, server.Params({"id": made["id"]}))
    assert state["state"] == "idle" and state["ready"] and state["so_far"] and state["days"] == {"done": 2, "total": 7}
    # Stopped again while moments are being read a second time: every day is read, and the story says it is not finished.
    with pytest.raises(cases.Stopped):
        cases.run(cfg, made["id"], halt=lambda: "check" in reader.calls)
    nearly = cases.load(cfg, made["id"])
    assert nearly["partial"] and nearly["days_read"] == 7 and len(nearly["episodes"]) == 6 and reader.calls.count("find") == 7
    # Carrying on reads only what is left, and the story is then whole.
    whole = cases.run(cfg, made["id"])
    assert reader.calls.count("find") == 7 and not whole["partial"] and len(whole["episodes"]) == 6
    assert reader.calls.count("check") == whole["second_reading"]["checked"]        # none of them asked twice
    assert not server.api_run(cfg, server.Params({"id": made["id"]}))["so_far"]
    # A storyline that is grouped and reviewed has no story until those are done: stopping it leaves none.
    run("case", "add", "office", "--lens", "life", "--who", "avery")
    cfg = Config.load(home)
    with pytest.raises(cases.Stopped):
        cases.run(cfg, "office", halt=lambda: True)
    assert cases.load(cfg, "office") is None and cases.so_far(cfg, "office") is None


def test_a_story_can_be_looked_at_while_it_is_being_read(talk):
    home, run, reader = talk
    cfg = Config.load(home)
    cfg.data["local_ai"] = {"parallel": 1}
    cfg.save()
    made = storybuilder.create(cfg, EVERYONE)
    assert cases.so_far(cfg, made["id"]) is None            # nothing read yet
    with pytest.raises(cases.Stopped):
        cases.run(cfg, made["id"], halt=lambda: len(reader.calls) >= 3)
    asked = len(reader.calls)
    live = cases.so_far(cfg, made["id"])                    # put together from the days on disk
    assert live["live"] and live["partial"] and live["days_read"] == 3 and len(live["episodes"]) == 4 and len(reader.calls) == asked
    assert live["chapters"] == [] and live["months"][0]["events"] == 4
    # While a reading is going on, the app shows that; afterwards, what the reading wrote.
    server._RUNS[made["id"]] = {"state": "working"}
    try:
        assert server.api_case(cfg, server.Params({"id": made["id"]}))["live"]
    finally:
        server._RUNS.pop(made["id"], None)
    assert "live" not in server.api_case(cfg, server.Params({"id": made["id"]}))


def test_from_a_terminal(talk):
    home, run, reader = talk
    out = run("case", "add", "bright", "--kind", "moments", "--everyone", "--title", "Bright days")
    assert "saved" in out and "7 active days" in out
    case = cases.get(Config.load(home), "bright")
    assert case["lens"] == "tone" and case["everyone"] and "good news" in case["focus"]
    with pytest.raises(SystemExit, match="moments"):
        run("case", "add", "wrong", "--kind", "work", "--everyone", "--who", "avery")

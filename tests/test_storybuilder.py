"""The story builder: its fixed questions, what the answers become, and reading from the app.

No model server is contacted: the model is the scripted stand-in from test_cases.
All names and numbers are fictional (555-01xx range, example.com).
"""

from __future__ import annotations

import json
import time

import pytest
from test_cases import ScriptedModel  # noqa: F401  (the `case` fixture below is built on it)
from test_cases import case  # noqa: F401

from datafactory import cases, localai, storybuilder
from datafactory.config import Config
from datafactory.dashboard import server


def person(cfg, name: str) -> dict:
    con = cases._open(cfg)
    try:
        return {"id": con.execute("SELECT person_id FROM core.person WHERE display_name = ?", [name]).fetchone()[0]}
    finally:
        con.close()


def test_the_questions_depend_only_on_the_answers():
    keys = lambda answers: [s["key"] for s in storybuilder.steps(answers)]  # noqa: E731
    assert keys({}) == ["kind"]
    assert keys({"kind": "nonsense"}) == ["kind"]
    assert keys({"kind": "work"}) == ["kind", "who", "about", "remembered", "when", "title"]
    assert keys({"kind": "life"}) == ["kind", "who", "about", "when", "title"]
    assert keys({"kind": "travel"}) == ["kind", "who", "about", "want", "when", "title"]
    assert keys({"kind": "travel", "solo": True}) == ["kind", "who", "want", "when", "title"]     # nobody to describe
    assert keys({"kind": "health", "solo": True}) == ["kind", "who", "about", "want", "when", "title"]  # needs people
    assert storybuilder.steps({"kind": "travel", "solo": True}) == storybuilder.steps({"kind": "travel", "solo": True})
    who = storybuilder.steps({"kind": "relationships", "people": [{"id": "p1"}]})[1]
    assert who["done"] and not who["solo"]
    assert [card["key"] for card in storybuilder.cards()] == ["work", "life", "travel", "relationships", "health", "exploration", "moments"]


def test_the_focus_is_built_from_fixed_sentences():
    assert storybuilder.focus("work", {}) == "" and storybuilder.focus("life", {}) == ""
    assert "at least one night away" in storybuilder.focus("travel", {"want": "nights"})
    assert "A day trip counts" in storybuilder.focus("travel", {})                       # the default answer
    assert "A day trip counts" in storybuilder.focus("travel", {"want": ["bogus"]})      # an unknown answer is the default
    hard = storybuilder.focus("relationships", {"want": ["hard", "together"]})
    assert "time spent together in person and disagreements" in hard and "help given" not in hard
    assert storybuilder.focus("health", {"want": ["mine", "theirs"]}).endswith("Only the owner's own health counts.")


def test_a_draft_sizes_every_period_and_saves_nothing(case):  # noqa: F811
    home, run, model = case
    cfg = Config.load(home)
    answers = {"kind": "life", "people": [person(cfg, "Dana Client")]}
    draft = storybuilder.draft(cfg, answers)
    assert draft["next"] == "about" and not draft["ready"]
    assert draft["title"] == "Life with Dana" and draft["people"][0]["name"] == "Dana Client"
    assert [p["key"] for p in draft["periods"]] == ["3m", "year", "ytd", "all"]
    everything = draft["periods"][-1]
    # Three days of messages with Dana. The number she passed along is somebody else's thread in a story
    # about her; in a story about work for her it is followed, which adds the day that number wrote back.
    assert everything["active_days"] == 3 and everything["to_read"] == 3 and everything["takes"] and everything["weight"] == 0
    assert everything["requests"] >= 3                       # one request per day, then grouping and reviews
    assert storybuilder.draft(cfg, {**answers, "kind": "work"})["periods"][-1]["active_days"] == 4
    assert model.calls == [] and not (home / "settings" / "storylines").exists()
    done = storybuilder.draft(cfg, {**answers, "about": "", "period": "all", "title": "Dana"})
    assert done["next"] is None and done["ready"] and done["estimate"]["key"] == "all" and done["id"] == "dana"
    custom = storybuilder.draft(cfg, {**answers, "period": "custom", "since": "2026-03-02", "until": "2026-03-02"})
    assert custom["estimate"]["active_days"] == 1
    assert "after the last" in storybuilder.draft(cfg, {**answers, "period": "custom", "since": "2026-04-01", "until": "2026-03-01"})["problem"]
    assert storybuilder.draft(cfg, {"kind": "life", "people": [{"id": "no-such-person"}]}).get("periods") is None


def test_a_long_read_is_called_long():
    assert [storybuilder._weight(s) for s in (60, 19 * 60, 20 * 60, 7199, 7200, 16560)] == [0, 0, 1, 1, 2, 2]


def test_creating_saves_beside_the_owners_settings_and_never_touches_the_config(case):  # noqa: F811
    home, run, model = case
    cfg = Config.load(home)
    before = (home / "config.json").read_text()
    answers = {"kind": "relationships", "people": [person(cfg, "Dana Client")], "about": "An old friend.",
               "want": ["talks"], "period": "all", "title": "Dana and me"}
    made = storybuilder.create(cfg, answers)
    assert made["id"] == "dana-and-me" and (home / "config.json").read_text() == before
    saved = json.loads((home / "settings" / "storylines" / "dana-and-me.json").read_text())
    assert saved["lens"] == "life" and saved["kind"] == "relationships" and saved["names"] == ["Dana Client"]
    assert "conversations that mattered" in saved["focus"] and "since" not in saved
    assert set(cases.known(cfg)) == {"office", "dana-and-me"} and cases.get(cfg, "dana-and-me") == saved
    assert storybuilder.create(cfg, answers)["id"] == "dana-and-me-2"            # a second one never replaces the first
    for bad, why in (({"kind": "life"}, "still open"), ({**answers, "people": [{"id": "nobody"}]}, "in the records"),
                     ({**answers, "period": "custom", "since": "2031-01-01"}, "anything to read"),
                     ({**answers, "period": None}, "still open")):
        with pytest.raises(storybuilder.Problem, match=why):
            storybuilder.create(cfg, bad)
    # The terminal sees it too, and changes it where it lives.
    assert "dana-and-me" in run("story", "add", "dana-and-me", "--since", "2026-03-01")
    assert json.loads((home / "settings" / "storylines" / "dana-and-me.json").read_text())["since"] == "2026-03-01"
    assert "dana-and-me" not in json.loads((home / "config.json").read_text())["cases"]


def test_the_focus_reaches_the_model_and_only_exact_names_are_read(case):  # noqa: F811
    home, run, model = case
    cfg = Config.load(home)
    made = storybuilder.create(cfg, {"kind": "health", "people": [person(cfg, "Dana Client")], "want": "mine",
                                     "about": "", "period": "all"})
    con = cases._open(cfg)
    try:
        who = cases.people(con, cfg, made["case"])
        briefing = cases._briefing(cfg, made["case"], who)
    finally:
        con.close()
    assert set(who["terms"]) == {"Dana Client"} and "+12025550166" not in who["handles"]
    assert "What this storyline is for: This storyline is about HEALTH" in briefing
    assert "Only the owner's own health counts." in briefing and "leave it out" in briefing
    office = cases._briefing(cfg, cases.get(cfg, "office"), who)
    assert "What this storyline is for" not in office              # storylines made before kinds read as they did


def test_a_story_about_the_owner_alone_goes_by_where_they_went(case):  # noqa: F811
    home, run, model = case
    cfg = Config.load(home)
    draft = storybuilder.draft(cfg, {"kind": "travel", "solo": True, "period": "all"})
    assert draft["solo"] and draft["title"] == "My travels" and draft["estimate"]["active_days"] == 1
    made = storybuilder.create(cfg, {"kind": "travel", "solo": True, "period": "all"})
    assert made["case"]["solo"] and made["case"]["away_days"] and "names" not in made["case"]
    con = cases._open(cfg)
    try:
        who = cases.people(con, cfg, made["case"])
        geo = cases.Geo(con)
        assert cases.active_days(con, who, geo, None, None, True) == ["2026-03-02"]       # the day 39 km from home
        assert cases.active_days(con, who, geo, None, None) == []
        day = cases.bundle(con, who, geo, "2026-03-02")
        assert {item["kind"] for item in day["items"]} == {"location"}                     # nobody's messages
        assert "the owner alone" in cases._briefing(cfg, made["case"], who)
    finally:
        con.close()
    with pytest.raises(storybuilder.Problem):                       # a kind that needs people does not take "just me"
        storybuilder.create(cfg, {"kind": "health", "solo": True, "period": "all"})
    with pytest.raises(SystemExit):
        con = cases._open(cfg)
        try:
            cases.people(con, cfg, {"lens": "life"})
        finally:
            con.close()


def test_in_a_travel_story_a_trip_on_record_is_not_held_down_for_being_unspoken(case):  # noqa: F811
    home, run, model = case
    run("case", "run", "office")
    result = cases.load(Config.load(home), "office")
    days = {p.stem: json.loads(p.read_text()) for p in (home / "analysis" / "cases" / "office" / "days").glob("*.json")}
    episode = next(e for e in result["episodes"] if "2026-03-02" in e["work_dates"])
    silent = {**episode, "mode": "onsite", "evidence": [{"kind": "location", "id": "S1", "text": ""}] * 3}
    yes = [{"did_work_happen": "yes", "claims": [{"verdict": "supported"}]}]
    held = cases.grade(silent, yes, days, {}, "life")
    assert held["likelihood"] == "Very unlikely" and held["evidence_grade"] == "C"
    led = cases.grade(silent, yes, days, {}, "life", location_led=True)
    assert led["score"] >= 80 and led["kinds"] == ["location"]
    assert any("who came along" in gap for gap in led["gaps"])
    no_trip = {**silent, "work_dates": ["2026-03-01"], "start": "2026-03-01"}          # at home that day
    assert cases.grade(no_trip, yes, days, {}, "life", location_led=True)["likelihood"] == "Very unlikely"
    doubted = cases.grade(silent, [{"did_work_happen": "no", "claims": []}], days, {}, "life", location_led=True)
    assert doubted["score"] <= 12                                   # a reviewer's doubt still holds it down


@pytest.fixture()
def app(case, monkeypatch):  # noqa: F811
    home, run, model = case
    cfg = Config.load(home)
    monkeypatch.setattr(localai, "model_name", lambda cfg, endpoint=None: "scripted")
    server._RUNS.clear()
    yield home, cfg, model
    server._RUNS.clear()


def wait(cfg, case_id: str, states=("done", "stopped", "failed")) -> dict:
    for _ in range(400):
        state = server._run_state(cfg, case_id)
        if state["state"] in states:
            return state
        time.sleep(0.02)
    raise AssertionError(f"still {state['state']}")


def test_the_app_creates_a_storyline_reads_it_and_reports_only_counts(app):
    home, cfg, model = app
    cards = server.api_story_kinds(cfg, server.Params({}))
    assert len(cards["kinds"]) == 7 and cards["model"] == {"available": True, "name": "scripted"}
    answers = {"kind": "work", "people": [person(cfg, "Dana Client")], "about": "Dana runs the office I do IT jobs for.",
               "remembered": "set up a new office computer\n\nrewired the phone system", "period": "all", "title": "Work for Dana"}
    assert server.save_story_draft(cfg, {"answers": answers})["ready"]
    made = server.save_story_create(cfg, {"answers": answers})
    assert made == {"id": "work-for-dana", "title": "Work for Dana", "started": True}
    state = wait(cfg, "work-for-dana")
    assert state["state"] == "done" and state["ready"] and state["days"] == {"done": 4, "total": 4, "fresh": 4}
    assert sorted(light[0] for light in state["lights"]) == ["2026-03-01", "2026-03-02", "2026-03-05", "2026-03-10"]
    assert state["found"] == sum(light[1] for light in state["lights"]) > 0 and state["events"] == state["reviews"]["total"]
    assert server._run_state(cfg, "work-for-dana", seen=2)["lights"] == state["lights"][2:]
    text = json.dumps(state)
    assert "Dana" not in text.replace("Work for Dana", "") and "office computer" not in text      # counts and dates only
    result = server.api_case(cfg, server.Params({"id": "work-for-dana"}))
    assert result["kind"] == "work" and result["episodes"] and len(result["remembered"]) == 2
    listed = {c["id"]: c for c in server.api_cases(cfg, server.Params({}))["cases"]}
    assert listed["work-for-dana"]["ready"] and not listed["work-for-dana"]["reading"] and not listed["office"]["ready"]
    assert server.api_case_estimate(cfg, server.Params({"id": "work-for-dana"}))["to_read"] == 0


def test_a_reading_can_be_stopped_and_picks_up_where_it_left_off(app, monkeypatch):
    home, cfg, model = app
    slow = localai.chat_json

    def slowly(*args, **more):
        time.sleep(0.15)
        return slow(*args, **more)

    monkeypatch.setattr(localai, "chat_json", slowly)
    cfg.data["local_ai"] = {"parallel": 1}
    cfg.save()
    server.save_run(cfg, {"id": "office", "action": "start"})
    with pytest.raises(server.ApiError) as busy:
        server.save_story_create(cfg, {"answers": {"kind": "nonsense"}})
    assert busy.value.status == 400
    made = server.save_story_create(cfg, {"answers": {"kind": "life", "people": [person(cfg, "Dana Client")], "period": "all"}})
    assert not made["started"] and "being read right now" in made["waiting"]          # saved, and told why it waits
    for _ in range(200):                                                              # let it read a day first
        if server._run_state(cfg, "office")["days"]["done"]:
            break
        time.sleep(0.02)
    assert server.save_run(cfg, {"id": "office", "action": "stop"})["state"] in ("stopping", "stopped")
    stopped = wait(cfg, "office")
    assert stopped["state"] == "stopped" and 0 < stopped["days"]["done"] < 4 and cases.load(cfg, "office") is None
    read_before = len(model.calls)
    server.save_run(cfg, {"id": "office", "action": "start"})
    again = wait(cfg, "office")
    assert again["state"] == "done" and cases.load(cfg, "office")["episodes"]
    assert again["days"]["fresh"] == 4 - stopped["days"]["fresh"]                     # finished days are not read twice
    assert model.calls[read_before:].count("find") == again["days"]["fresh"]


def test_reading_is_refused_without_a_model_or_with_a_different_one(app, monkeypatch):
    home, cfg, model = app
    server.save_run(cfg, {"id": "office", "action": "start"})
    assert wait(cfg, "office")["state"] == "done"
    monkeypatch.setattr(localai, "model_name", lambda cfg, endpoint=None: "another-model")
    with pytest.raises(server.ApiError) as other:
        server.save_run(cfg, {"id": "office", "action": "start"})
    assert other.value.status == 409 and "write every story anew" in other.value.message

    def down(cfg, endpoint=None):
        raise localai.LocalAIError("not reachable")

    monkeypatch.setattr(localai, "model_name", down)
    with pytest.raises(server.ApiError) as none:
        server.save_run(cfg, {"id": "office", "action": "start"})
    assert none.value.status == 502
    with pytest.raises(server.ApiError):
        server.save_run(cfg, {"id": "no-such-story", "action": "start"})
    with pytest.raises(server.ApiError):
        server.save_run(cfg, {"id": "../etc", "action": "start"})

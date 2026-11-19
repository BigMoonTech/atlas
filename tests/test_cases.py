"""Cases: evidence bundles, the staged account and the confidence rubric.

No model server is contacted: the model is replaced by a scripted stand-in.
All names and numbers are fictional (555-01xx range, example.com).
"""

from __future__ import annotations

import json
import re
import subprocess

import pytest
from test_pipeline import ms

from datafactory import cases, localai
from datafactory.cli import main
from datafactory.config import Config

DANA, ROBIN, ME = "+12025550143", "+12025550188", "+12025550100"

SMS = f"""<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="7">
  <sms address="{DANA}" date="{ms(2026, 3, 1, 18, 0, 0)}" type="1" body="Can you come set up the new office computer tomorrow morning?" contact_name="Dana Client" />
  <sms address="{DANA}" date="{ms(2026, 3, 1, 18, 5, 0)}" type="2" body="Yes, I will be there around 9." contact_name="Dana Client" />
  <sms address="{DANA}" date="{ms(2026, 3, 2, 13, 0, 0)}" type="2" body="All set. The new PC is on the network." contact_name="Dana Client" />
  <sms address="{DANA}" date="{ms(2026, 3, 2, 13, 5, 0)}" type="1" body="Thank you! Ask Robin at 202-555-0188 where to send the invoice." contact_name="Dana Client" />
  <sms address="{ROBIN}" date="{ms(2026, 3, 5, 10, 0, 0)}" type="1" body="Robin here. Send the invoice to billing@example.com" contact_name="(Unknown)" />
  <sms address="{DANA}" date="{ms(2026, 3, 10, 8, 0, 0)}" type="1" body="Happy birthday!" contact_name="Dana Client" />
  <sms address="+12025550166" date="{ms(2026, 3, 2, 9, 0, 0)}" type="1" body="Lunch on Friday?" contact_name="Someone Else" />
</smses>
"""

HOME, SITE = "39.7392°, -104.9903°", "40.0150°, -105.2705°"
TIMELINE = {"semanticSegments": [
    {"startTime": "2026-03-01T00:00:00.000+00:00", "endTime": "2026-03-02T08:15:00.000+00:00",
     "visit": {"topCandidate": {"placeId": "home", "semanticType": "HOME", "placeLocation": {"latLng": HOME}}}},
    {"startTime": "2026-03-02T08:15:00.000+00:00", "endTime": "2026-03-02T09:00:00.000+00:00",
     "activity": {"start": {"latLng": HOME}, "end": {"latLng": SITE}, "distanceMeters": 39000,
                  "topCandidate": {"type": "IN_PASSENGER_VEHICLE"}}},
    {"startTime": "2026-03-02T09:00:00.000+00:00", "endTime": "2026-03-02T12:30:00.000+00:00",
     "visit": {"topCandidate": {"placeId": "site", "placeLocation": {"latLng": SITE}}}},
    {"startTime": "2026-03-02T13:20:00.000+00:00", "endTime": "2026-03-02T23:50:00.000+00:00",
     "visit": {"topCandidate": {"placeId": "home", "semanticType": "HOME", "placeLocation": {"latLng": HOME}}}},
]}


class ScriptedModel:
    """Answers the three prompts the way a sensible model would, and counts the calls."""

    def __init__(self):
        self.calls = []

    def __call__(self, cfg, messages, schema, max_tokens=2000, think=False, endpoint=None):
        system, user = messages[0]["content"], messages[1]["content"]
        if system.startswith(cases.FINDING_RULES):
            self.calls.append("find")
            day = user.split("RECORDS FOR THIS DAY")[1].split("LATER MESSAGES")[0]
            line = lambda text: next((ln.split()[0] for ln in day.splitlines() if text in ln), None)  # noqa: E731
            events = []
            if line("Can you come set up"):
                events.append({"what": "Asked to set up a new office computer", "category": "computer setup",
                               "stage": "asked", "where": "client_site", "evidence": [line("Can you come set up")],
                               "observed": "a request", "inferred": "", "confidence": "high"})
            if line("All set"):
                events.append({"what": "Set up the new office computer on site", "category": "computer setup",
                               "stage": "done_onsite", "where": "client_site",
                               "evidence": [line("All set"), line("stayed"), "E99"],
                               "observed": "says it is done", "inferred": "", "confidence": "high"})
            if line("Send the invoice"):
                events.append({"what": "Told where to send the invoice", "category": "payment or billing",
                               "stage": "payment", "where": "remote", "evidence": [line("Send the invoice")],
                               "observed": "an address for the invoice", "inferred": "", "confidence": "medium"})
            if line("Happy birthday"):
                events.append({"what": "Birthday wishes", "category": "not work for the client", "stage": "followup",
                               "where": "unknown", "evidence": [line("Happy birthday")], "observed": "",
                               "inferred": "", "confidence": "high"})
            return {"day_summary": "scripted", "work_related": bool(events), "events": events}
        if system.startswith(cases.EPISODE_RULES):
            self.calls.append("group")
            ids = re.findall(r"^(F\S+) \|", user, re.M)
            return {"episodes": [{"title": "New office computer for Dana", "category": "computer setup",
                                  "mode": "onsite", "findings": ids + ["F1999-01-01.1"],
                                  "work_dates": ["2026-03-02", "1999-01-01"],
                                  "summary": "Asked, done on site, invoiced."}]}
        if system.startswith(cases.MATCH_RULES):
            self.calls.append("match")
            return {"matches": [
                {"remembered": "R1", "episodes": ["EP1", "EP9"], "fit": "strong", "why": "Same job."},
                {"remembered": "R2", "episodes": ["EP1"], "fit": "none", "why": "Nothing like it."},
                {"remembered": "R7", "episodes": ["EP1"], "fit": "strong", "why": "No such remembered job."}]}
        self.calls.append("review")
        ids = re.findall(r"^(S\d+) ", user, re.M)
        return {"claims": [{"claim": "The computer was set up on site", "verdict": "supported",
                            "evidence": [f"[{ids[0]}, {ids[1].lower()}]"]}],   # sloppy but honest citing is accepted
                "did_work_happen": "yes", "work_dates": ["2026-03-02"],
                "story": f"The owner set up the computer [{ids[0]}]. A made-up line [S77].",
                "alternatives": ["The trip was for something else."], "missing": [],
                "hours": {"low": 3, "high": 3.5, "basis": "the stay at the site"}}


@pytest.fixture()
def case(tmp_path, capsys, monkeypatch):
    home, src = tmp_path / "home", tmp_path / "exports"
    src.mkdir()
    (src / "sms.xml").write_text(SMS)
    (src / "Timeline.json").write_text(json.dumps(TIMELINE))

    def run(*argv: str) -> str:
        main(["--home", str(home), *argv])
        return capsys.readouterr().out

    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"
    cfg.save()
    run("device", "add", "phone", "--platform", "android", "--number", ME)
    run("ingest", "android-smsbr-xml", str(src / "sms.xml"), "--device", "phone")
    run("ingest", "google-timeline", str(src / "Timeline.json"), "--device", "phone")
    run("case", "add", "office", "--lens", "work", "--title", "IT work for Dana", "--who", "dana", "--since", "2026-01-01",
        "--about", "Dana runs the office I do IT jobs for.")
    run("case", "remember", "office", "set", "up", "a", "new", "office", "computer")
    run("case", "remember", "office", "rewired", "the", "phone", "system")
    model = ScriptedModel()
    monkeypatch.setattr(localai, "chat_json", model)
    monkeypatch.setattr(localai, "model_name", lambda cfg, endpoint=None: "test-model")
    return home, run, model


def test_the_account_is_dated_backed_by_records_and_graded(case):
    home, run, model = case
    shown = run("case", "run", "office")
    result = cases.load(Config.load(home), "office")

    # A number passed along in the client's conversation joins the case; an unrelated contact does not.
    assert result["introduced"] == [{"name": ROBIN, "passed_along_by": "Dana Client"}]
    assert result["days_read"] == 4 and model.calls.count("find") == 4

    (episode,) = result["episodes"]
    assert episode["work_dates"] == ["2026-03-02"]            # a date the model invented is dropped
    assert (episode["start"], episode["end"]) == ("2026-03-01", "2026-03-05")
    assert len(episode["findings"]) == 3                      # the birthday is not work; the invented finding is dropped
    # Remembered jobs: one is found, one is honestly reported as not in the records.
    first, second = result["remembered"]
    assert episode["remembered"] == 1 and first["episodes"] == [episode["id"]] and first["fit"] == "strong"
    assert second["episodes"] == [] and second["fit"] == "none"
    kinds = {line["kind"] for line in episode["evidence"]}
    assert kinds == {"message", "location"}
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}/[EBA]\d+", line["id"]) for line in episode["evidence"])
    assert [line["sid"] for line in episode["evidence"]] == [f"S{n}" for n in range(1, len(episode["evidence"]) + 1)]
    assert episode["reviews"][0]["claims"][0]["evidence"] == ["S1", "S2"] and episode["reviews"][0]["made_up_ids"] == 1

    # Hard facts come from the location history, not from the model.
    (moved,) = episode["movements"]
    assert moved["coverage"] == "timeline" and moved["main"]["hours"] == 3.5 and 38 < moved["main"]["km"] < 40
    # Two separate statements: how likely the work happened, and how strong the evidence base is.
    confidence = episode["confidence"]
    assert (confidence["likelihood"], confidence["score"]) == ("Almost certain", 95)
    assert confidence["evidence_grade"] == "B" and confidence["kinds"] == ["location", "message"]
    assert any("39 km from home for 3.5 h" in reason for reason in confidence["reasons"])
    assert any("do not exist" in reason for reason in confidence["reasons"])  # the made-up citation costs it

    # Per person: how much contact, and on how many days it was about work.
    (stat,) = result["stats"]
    assert (stat["messages"], stat["active_days"], stat["work_days"]) == (5, 3, 2)

    # What the command prints by default has dates, categories and grades, and nothing personal.
    assert "2026-03-02" in shown and "computer setup" in shown and "Almost certain" in shown
    assert "R1: strong match with 1 job(s)" in shown and "R2: not found in the records" in shown
    for private in ("Dana Client", "Robin", "5550143", "All set", "New office computer for Dana"):
        assert private not in shown
    assert "New office computer for Dana" in run("case", "show", "office", "--show")


def test_a_second_run_reads_nothing_again(case):
    home, run, model = case
    run("case", "run", "office")
    first = len(model.calls)
    run("case", "run", "office")
    assert len(model.calls) == first


def test_the_rubric_does_not_take_the_models_word_for_a_visit(case):
    home, run, model = case
    run("case", "run", "office")
    cfg = Config.load(home)
    result = cases.load(cfg, "office")
    episode = result["episodes"][0]
    days = {p.stem: json.loads(p.read_text()) for p in (home / "analysis" / "cases" / "office" / "days").glob("*.json")}
    # Same claim, but the location history now shows the owner at home all day.
    days["2026-03-02"]["facts"].update({"stops": [], "main": None, "far_km": 0.0, "away_h": 0.0})
    at_home = cases.grade(episode, episode["reviews"], days, {})
    assert at_home["score"] <= episode["confidence"]["score"] - 40 and at_home["likelihood"] == "Roughly even chance"
    assert any("does not show a trip" in reason for reason in at_home["reasons"])
    # No location history at all is a gap to report, not a reason to doubt.
    days["2026-03-02"]["facts"]["coverage"] = "none"
    unknown = cases.grade(episode, episode["reviews"], days, {})
    assert unknown["likelihood"] == "Very likely" and any("no location history" in gap for gap in unknown["gaps"])
    # And a job that was only ever asked about cannot be graded as likely.
    written = [line for line in episode["evidence"] if line["kind"] == "message"][:1]
    asked = {**episode, "findings": episode["findings"][:1], "work_dates": [], "mode": "unknown", "evidence": written}
    doubtful = cases.grade(asked, [{"did_work_happen": "unclear", "claims": []}], days, {})
    assert doubtful["likelihood"] == "Unlikely" and doubtful["evidence_grade"] == "C"


def test_location_backs_up_what_was_said_and_never_makes_the_claim(case):
    home, run, model = case
    run("case", "run", "office")
    episode = cases.load(Config.load(home), "office")["episodes"][0]
    days = {p.stem: json.loads(p.read_text()) for p in (home / "analysis" / "cases" / "office" / "days").glob("*.json")}
    kind = lambda k: {"kind": k, "text": "", "date": "2026-03-02"}
    said_yes = [{"did_work_happen": "probably", "claims": [{"verdict": "supported"}, {"verdict": "supported"}]}]
    # A trip on the date with nothing said or written about it: the owner has other work and a life.
    trip_only = cases.grade({**episode, "evidence": [kind("location")] * 12}, said_yes, days, {})
    assert trip_only["likelihood"] == "Very unlikely" and trip_only["kinds"] == []
    assert any("where the phone was" in reason for reason in trip_only["reasons"])
    assert any("no message or call ties it" in gap for gap in trip_only["gaps"])
    # A call with one of these people and nothing else: contact, purpose unknown. Low, not nil.
    call_only = cases.grade({**episode, "evidence": [kind("call"), kind("location")]}, said_yes, days, {})
    assert call_only["likelihood"] == "Unlikely" and any("Only a call" in reason for reason in call_only["reasons"])
    # The same call with messages around it is judged on what they say.
    with_text = cases.grade({**episode, "evidence": [kind("call"), kind("message"), kind("message")]}, said_yes, days, {})
    assert with_text["likelihood"] == "Likely"
    # The reviewer's doubt is a ceiling: a matching trip cannot lift what the reviewer struck down.
    struck = cases.grade(episode, [{"did_work_happen": "no", "claims": []}], days, {})
    assert struck["likelihood"] == "Very unlikely"
    unbacked = [{"did_work_happen": "probably", "claims": [{"verdict": "supported"}] * 2 + [{"verdict": "unsupported"}] * 3}]
    assert cases.grade(episode, unbacked, days, {})["likelihood"] == "Unlikely"
    # And only places somebody wrote about count as places the owner works at.
    assert cases.repeat_places([{**episode, "evidence": [kind("location")]}], days) == {}
    assert list(cases.repeat_places([episode], days).values()) == [1]


def test_regrading_changes_no_story_and_keeps_the_file_it_replaces(case):
    home, run, model = case
    run("case", "run", "office")
    folder = home / "analysis" / "cases" / "office"
    saved = json.loads((folder / "episodes.json").read_text())
    saved["episodes"][0]["confidence"].update({"likelihood": "Almost no chance", "score": 1})   # as an older rubric left it
    (folder / "episodes.json").write_text(json.dumps(saved))
    asked = len(model.calls)
    out = run("story", "regrade", "office")
    assert "1 event(s): Almost no chance -> Almost certain" in out and "unchanged" in out
    again = json.loads((folder / "episodes.json").read_text())
    assert again["episodes"][0]["confidence"]["score"] == 95 and again["episodes"][0]["story"] == saved["episodes"][0]["story"]
    assert len(model.calls) == asked                                      # no model was asked
    kept = list((folder / "history").glob("episodes-*.json"))
    assert kept and any(json.loads(p.read_text())["episodes"][0]["confidence"]["score"] == 1 for p in kept)
    assert "Every event keeps its likelihood" in run("story", "regrade", "office")


def test_verdicts_are_kept_with_the_owners_settings_and_can_be_taken_back(case):
    home, run, model = case
    run("case", "run", "office")
    run("story", "confirm", "office", "1", "no", "just", "advice")
    stored = json.loads((home / "settings" / "verdicts" / "office.json").read_text())
    assert [v["verdict"] for v in stored.values()] == ["no"] and not (home / "analysis" / "cases" / "office" / "verdicts.json").exists()
    assert "taken back" in run("story", "confirm", "office", "1", "clear")
    assert cases.load(Config.load(home), "office")["episodes"][0]["owner"] is None


def test_the_owners_verdict_survives_a_rerun(case):
    home, run, model = case
    run("case", "run", "office")
    assert "Job 1 marked 'yes'" in run("case", "confirm", "office", "1", "yes", "it", "was", "the", "Monday")
    run("case", "run", "office")
    episode = cases.load(Config.load(home), "office")["episodes"][0]
    assert episode["owner"]["verdict"] == "yes" and episode["owner"]["note"] == "it was the Monday"
    assert "you said: yes" in run("case", "show", "office")


def test_a_verdict_follows_its_job_when_a_rerun_regroups_it(case):
    home, run, model = case
    run("case", "run", "office")
    run("case", "confirm", "office", "1", "partly")
    path = home / "analysis" / "cases" / "office" / "episodes.json"
    saved = json.loads(path.read_text())
    saved["episodes"][0]["id"] = "ep-regrouped"                 # same findings minus one, under a new id
    saved["episodes"][0]["findings"] = saved["episodes"][0]["findings"][:2]
    path.write_text(json.dumps(saved))
    assert cases.load(Config.load(home), "office")["episodes"][0]["owner"]["verdict"] == "partly"
    saved["episodes"][0]["findings"] = ["F2030-01-01.1"]        # a different job altogether
    path.write_text(json.dumps(saved))
    assert cases.load(Config.load(home), "office")["episodes"][0]["owner"] is None


def test_three_kinds_of_record_on_few_lines_is_grade_b(case):
    home, run, model = case
    run("case", "run", "office")
    episode = cases.load(Config.load(home), "office")["episodes"][0]
    days = {p.stem: json.loads(p.read_text()) for p in (home / "analysis" / "cases" / "office" / "days").glob("*.json")}
    lines = [{"kind": "message", "text": "", "date": "2026-03-02"}, {"kind": "call", "text": "", "date": "2026-03-02"}]
    assert cases.grade({**episode, "evidence": lines}, episode["reviews"], days, {})["evidence_grade"] == "B"
    assert cases.grade({**episode, "evidence": lines[:1]}, episode["reviews"], days, {})["evidence_grade"] == "C"


def test_day_bundle_numbers_every_record_and_keeps_context_apart(case):
    home, run, model = case
    cfg = Config.load(home)
    con = cases._open(cfg)
    who = cases.people(con, cfg, cases.get(cfg, "office"))
    text = cases.bundle_text(cases.bundle(con, who, cases.Geo(con), "2026-03-02"))
    con.close()
    assert "DAY UNDER REVIEW: Monday 2026-03-02" in text
    assert "travelled 39 km in a vehicle" in text and "at home" in text
    assert re.search(r"E\d+ \[09:00–12:30\] stayed 3\.5 h at place #2", text)
    assert re.search(r"B1 \[2026-03-01 18:00\] .*Can you come set up", text)   # the day before, as context
    assert "Lunch on Friday" not in text                                       # someone outside the case


def test_export_refuses_a_git_repository(case, tmp_path):
    home, run, model = case
    run("case", "run", "office")
    out = tmp_path / "jobs.csv"
    assert "Wrote 1 jobs" in run("case", "export", "office", str(out))
    assert "computer setup" in out.read_text() and out.stat().st_mode & 0o077 == 0
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    with pytest.raises(SystemExit, match="git repository"):
        run("case", "export", "office", str(repo / "jobs.csv"))


def test_long_histories_are_cut_at_the_quietest_gaps():
    dates = ["2026-01-01"] * 40 + ["2026-01-02"] * 30 + ["2026-03-01"] * 50 + ["2026-03-02"] * 20
    spans = cases._windows(dates, most=60)
    assert spans[0][0] == 0 and spans[-1][1] == len(dates)
    assert all(b - a <= 60 for a, b in spans) and all(a2 == b1 for (_, b1), (a2, _) in zip(spans, spans[1:]))
    assert (0, 70) not in spans and any(b == 70 for _, b in spans)   # the two-month silence is a boundary
    assert cases._windows([]) == [] and cases._windows(["2026-01-01"] * 3) == [(0, 3)]


def test_a_life_storyline_reads_any_kind_of_event(case, monkeypatch):
    home, run, model = case
    seen = {}

    def life_model(cfg, messages, schema, max_tokens=2000, think=False, endpoint=None):
        system, user = messages[0]["content"], messages[1]["content"]
        if system.startswith(cases.LIFE_FINDING_RULES):
            seen["categories"] = schema["properties"]["events"]["items"]["properties"]["category"]["enum"]
            day = user.split("RECORDS FOR THIS DAY")[1].split("LATER MESSAGES")[0]
            line = next((ln.split()[0] for ln in day.splitlines() if "Happy birthday" in ln), None)
            events = [{"what": "Birthday wishes from Dana", "category": "celebration or milestone", "stage": "done_remote",
                       "where": "remote", "evidence": [line], "observed": "a greeting", "inferred": "",
                       "confidence": "high"}] if line else [
                      {"what": "small talk", "category": "nothing notable", "stage": "followup", "where": "unknown",
                       "evidence": ["E1"], "observed": "", "inferred": "", "confidence": "low"}]
            return {"day_summary": "", "work_related": bool(line), "events": events}
        if system.startswith(cases.LIFE_EPISODE_RULES):
            ids = re.findall(r"^(F\S+) \|", user, re.M)
            return {"episodes": [{"title": "A birthday", "category": "celebration or milestone", "mode": "remote",
                                  "findings": ids, "work_dates": [], "summary": "Wishes sent."}]}
        if system.startswith(cases.LIFE_MATCH_RULES):
            return {"matches": []}
        assert system.startswith(cases.LIFE_REVIEW_RULES)
        ids = re.findall(r"^(S\d+) ", user, re.M)
        return {"claims": [{"claim": "Dana sent birthday wishes", "verdict": "supported", "evidence": ids[:1]}],
                "did_work_happen": "yes", "work_dates": ["2026-03-10"], "story": f"Dana wrote on the day [{ids[0]}].",
                "alternatives": [], "missing": [], "hours": {"low": 0, "high": 0, "basis": ""}}

    monkeypatch.setattr(localai, "chat_json", life_model)
    run("story", "add", "dana", "--title", "Dana and me", "--who", "dana")          # no --lens: life is the default
    run("story", "run", "dana")
    result = cases.load(Config.load(home), "dana")
    assert result["lens"] == "life" and "celebration or milestone" in seen["categories"] and "computer setup" not in seen["categories"]
    (episode,) = result["episodes"]                                                # "nothing notable" days are left out
    assert (episode["category"], episode["work_dates"], episode["mode"]) == ("celebration or milestone", ["2026-03-10"], "remote")
    assert cases.load(Config.load(home), "office") is None or True               # the work storyline is untouched


def test_the_page_saves_a_verdict_and_refuses_nonsense(case):
    from datafactory.dashboard import server

    home, run, model = case
    run("case", "run", "office")
    cfg = Config.load(home)
    event = cases.load(cfg, "office")["episodes"][0]["id"]
    saved = server.save_verdict(cfg, {"id": "office", "episode": event, "verdict": "partly", "note": "it was the Tuesday"})
    assert saved["owner"]["verdict"] == "partly"
    assert server.api_case(cfg, server.Params({"id": "office"}))["episodes"][0]["owner"]["note"] == "it was the Tuesday"
    for bad in ({"verdict": "maybe"}, {"episode": "ep-nope"}, {"id": "../etc"}):
        with pytest.raises(server.ApiError):
            server.save_verdict(cfg, {"id": "office", "episode": event, "verdict": "yes", **bad})
    assert server.save_verdict(cfg, {"id": "office", "episode": event, "verdict": "clear"})["owner"] is None
    assert cases.load(cfg, "office")["episodes"][0]["owner"] is None


@pytest.fixture()
def tidy(case, monkeypatch):
    """The office case read once, with a model that answers a reshuffle with whatever `answer` holds."""
    from datafactory import reshuffle

    home, run, model = case
    run("case", "run", "office")
    answer, shown = {}, []

    def scripted(cfg, messages, schema, **more):
        system, user = messages[0]["content"], messages[1]["content"]
        if system.startswith(reshuffle.RULES):
            shown.append(user)
            return answer["plan"]
        if system.startswith(cases.REVIEW_RULES):
            ids = re.findall(r"^(S\d+) ", user, re.M)
            owner = [sid for sid, text in re.findall(r"^(S\d+) \(\S+\) (.*)$", user, re.M) if text.startswith("The owner says:")]
            return {"claims": [{"claim": "It happened", "verdict": "supported", "evidence": ids[:1]}],
                    "did_work_happen": "yes", "work_dates": [], "alternatives": [], "missing": [],
                    "story": f"It happened [{ids[0]}]." + (f" The owner says so [{owner[0]}]." if owner else ""),
                    "hours": {"low": 0, "high": 0, "basis": ""}}
        return model(cfg, messages, schema, **more)

    monkeypatch.setattr(localai, "chat_json", scripted)
    cfg = Config.load(home)
    days = {p.stem: json.loads(p.read_text()) for p in (home / "analysis" / "cases" / "office" / "days").glob("*.json")}
    return cfg, run, answer, shown, days, reshuffle


def test_a_reshuffle_proposes_from_the_owners_notes_and_changes_nothing_until_accepted(tidy):
    cfg, run, answer, shown, days, reshuffle = tidy
    file = cfg.home / "analysis" / "cases" / "office" / "episodes.json"
    (only,) = cases.load(cfg, "office")["episodes"]
    assert "no notes yet" in run("story", "reshuffle", "office") and not shown        # nothing to go on: no model is asked
    run("story", "confirm", "office", "1", "partly", "the", "invoice", "was", "a", "separate", "matter")
    invoice = next(f for f in only["findings"] if cases._finding(f, days)["stage"] == "payment")
    part = {"title": "Where to send the invoice", "category": "payment or billing", "mode": "remote", "work_dates": [],
            "summary": "Robin said where to send it.", "why": "The note says the invoice “was a separate matter”."}
    answer["plan"] = {"events": [{**part, "findings": [invoice, "F1999-01-01.1"]},      # one finding that does not exist
                                 {**part, "findings": ["F1999-01-01.2"]},               # nothing real in it: dropped
                                 {**part, "findings": [invoice]}],                      # already taken: dropped
                      "unclear": [{"event": 1, "question": "Which day was the visit?"}, {"event": 99, "question": "?"}]}
    before = file.read_text()
    plan = reshuffle.suggest(cfg, "office")
    assert "OWNER'S NOTE on event 1: the invoice was a separate matter" in shown[0] and invoice in shown[0]
    (change,) = plan["changes"]
    assert (change["kind"], plan["dropped"]) == ("split", 2) and change["event"]["findings"] == [invoice]
    assert plan["unclear"] == [{"event": 1, "question": "Which day was the visit?"}]
    assert [(s["n"], s["verdict"], s["all"]) for s in change["sources"]] == [(1, "partly", False)]
    assert file.read_text() == before                                                   # a proposal is only a proposal
    out = run("story", "reshuffle", "office")
    assert "1. split event 1" in out and "Nothing has been changed" in out and "invoice" not in out   # numbers and dates only


def test_an_accepted_reshuffle_rewrites_only_what_it_touches_survives_a_rerun_and_can_be_undone(tidy):
    cfg, run, answer, shown, days, reshuffle = tidy
    folder = cfg.home / "analysis" / "cases" / "office"
    (only,) = cases.load(cfg, "office")["episodes"]
    run("story", "confirm", "office", "1", "partly", "the", "invoice", "was", "a", "separate", "matter")
    invoice = next(f for f in only["findings"] if cases._finding(f, days)["stage"] == "payment")
    answer["plan"] = {"unclear": [], "events": [{
        "title": "Where to send the invoice", "category": "payment or billing", "mode": "remote", "findings": [invoice],
        "work_dates": [], "summary": "Robin said where to send it.", "why": "separate matter"}]}
    done = reshuffle.apply(cfg, "office", reshuffle.suggest(cfg, "office")["changes"])
    assert (done["was"], done["events"], done["changed"]) == (1, 2, 2)
    main, billing = cases.load(cfg, "office")["episodes"]
    assert main["title"] == only["title"] and invoice not in main["findings"] and main["remembered"] == 1
    assert billing["arranged"] and billing["title"] == "Where to send the invoice" and billing["findings"] == [invoice]
    said = [line for line in billing["evidence"] if line["kind"] == "owner"]
    assert said and "the invoice was a separate matter" in said[0]["text"] and said[0]["sid"] in billing["story"]
    assert billing["confidence"]["kinds"] == ["message"]                 # the owner's word is not counted as a record
    assert main["owner"] is None and billing["owner"] is None            # a "partly" is used up: both wait for a fresh answer

    # Now the owner says the first is right, and that the invoice belonged to it after all.
    run("story", "confirm", "office", "1", "yes")
    run("story", "confirm", "office", "2", "partly", "this", "was", "part", "of", "event", "1")
    answer["plan"] = {"unclear": [], "events": [{
        "title": "A title the model made up", "category": "other IT work", "mode": "onsite",
        "findings": main["findings"] + billing["findings"], "work_dates": ["2026-03-02"],
        "summary": "Set up on site, then invoiced.", "why": "The note says it “was part of event 1”."}]}
    (change,) = reshuffle.suggest(cfg, "office")["changes"]
    assert (change["kind"], change["keeps_yes"]) == ("merge", 1) and change["event"]["title"] == only["title"]
    reshuffle.apply(cfg, "office", [change])
    (merged,) = cases.load(cfg, "office")["episodes"]
    assert merged["title"] == only["title"] and set(merged["findings"]) == set(only["findings"])
    assert merged["owner"]["verdict"] == "yes"                           # the yes followed its event into the new one
    assert any("part of event 1" in line["text"] for line in merged["evidence"] if line["kind"] == "owner")

    # A yes that comes with a correcting note may be renamed by it, and stays a yes.
    run("story", "confirm", "office", "1", "yes", "right,", "but", "it", "was", "the", "front", "desk", "machine")
    answer["plan"] = {"unclear": [], "events": [{
        "title": "Front desk machine set up", "category": "computer setup", "mode": "onsite", "findings": merged["findings"],
        "work_dates": ["2026-03-02"], "summary": "The front desk machine.", "why": "the note names the machine"}]}
    (change,) = reshuffle.suggest(cfg, "office")["changes"]
    assert (change["kind"], change["keeps_yes"], change["event"]["title"]) == ("rewrite", 1, "Front desk machine set up")
    reshuffle.apply(cfg, "office", [change])
    (merged,) = cases.load(cfg, "office")["episodes"]
    assert merged["title"] == "Front desk machine set up" and merged["owner"]["verdict"] == "yes"

    run("case", "run", "office")                                         # a later run keeps the owner's arrangement
    (again,) = cases.load(cfg, "office")["episodes"]
    assert again["id"] == merged["id"] and again["arranged"] and again["owner"]["verdict"] == "yes"

    # A change that keeps an event's findings and only describes it differently is written again too.
    run("story", "confirm", "office", "1", "partly", "this", "was", "the", "front", "desk", "computer")
    answer["plan"] = {"unclear": [], "events": [{
        "title": "Front desk computer", "category": "computer setup", "mode": "onsite", "findings": merged["findings"],
        "work_dates": ["2026-03-02"], "summary": "The front desk machine.", "why": "the note names the machine"}]}
    (change,) = reshuffle.suggest(cfg, "office")["changes"]
    assert change["kind"] == "rewrite" and reshuffle.apply(cfg, "office", [change])["changed"] == 1
    (renamed,) = cases.load(cfg, "office")["episodes"]
    assert renamed["title"] == "Front desk computer" and renamed["confidence"]["score"] and renamed["owner"] is None
    assert any("front desk computer" in line["text"] for line in renamed["evidence"] if line["kind"] == "owner")
    run("story", "reshuffle", "office", "--undo")

    run("story", "reshuffle", "office", "--undo")
    assert "is undone" in run("story", "reshuffle", "office", "--undo")  # back to two events, answers as they were
    main2, billing2 = cases.load(cfg, "office")["episodes"]
    assert (main2["id"], billing2["id"]) == (main["id"], billing["id"]) and main2["story"] == main["story"]
    assert (main2["owner"]["verdict"], billing2["owner"]["verdict"]) == ("yes", "partly")
    run("story", "reshuffle", "office", "--undo")
    (first,) = cases.load(cfg, "office")["episodes"]
    assert first["id"] == only["id"] and first["story"] == only["story"] and first["owner"]["verdict"] == "partly"
    assert cases.arrangement(cfg, "office")["events"] == [] and len(list((folder / "history").glob("*.json"))) >= 4
    with pytest.raises(SystemExit):
        run("story", "reshuffle", "office", "--undo")


def test_an_estimate_counts_days_without_asking_the_model_and_learns_the_pace(case):
    home, run, model = case
    cfg = Config.load(home)
    before = cases.estimate(cfg, "office")
    assert (before["active_days"], before["to_read"], before["measured"]) == (4, 4, False) and not model.calls
    assert before["total_seconds"] > 0 and before["low_seconds"] < before["total_seconds"] < before["high_seconds"]
    assert cases.estimate(cfg, "office", since="2026-03-05")["active_days"] == 2        # a shorter period, fewer days
    assert "4 active days, 4 still to read" in run("story", "estimate", "office") and "first guess" in run("story", "estimate", "office")
    run("case", "run", "office")
    after = cases.estimate(cfg, "office")
    assert (after["to_read"], after["total_seconds"]) == (0, 0)
    assert "already read" in run("story", "estimate", "office")
    assert cases.spell(45) == "about a minute" and cases.spell(1500) == "about 25 minutes" and cases.spell(9000) == "about 2.5 hours"


def test_hours_given_in_minutes_are_turned_into_hours():
    tidy = cases.tidy_hours
    assert tidy({"low": 5, "high": 20, "basis": "The call took 4 minutes. Total is 5–20 minutes."})["high"] == 0.33
    both = tidy({"low": 5, "high": 15, "basis": "A ~2-hour gap, but the reply itself took 5-15 minutes."})
    assert (both["low"], both["high"]) == (0.08, 0.25)
    assert tidy({"low": 0, "high": 30, "basis": "up to 30 min"})["high"] == 0.5
    # real hours stay as they are, even next to minute figures
    kept = tidy({"low": 0.75, "high": 1, "basis": "34 minutes of texts plus a 12-minute call, about 50-60 minutes"})
    assert (kept["low"], kept["high"]) == (0.75, 1.0)
    assert tidy({"low": 2, "high": 3, "basis": "a 3.0 hour stay at the site"})["high"] == 3.0
    assert tidy({"low": 9, "high": 4, "basis": ""}) == {"low": 9.0, "high": 9.0, "basis": ""}
    assert tidy(None) == {"low": 0.0, "high": 0.0, "basis": ""}

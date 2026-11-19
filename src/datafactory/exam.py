"""A known-answer exam for the model that reads the records.

The storyline engine trusts a local model to read one day of records and say
what happened. This module measures whether a given model deserves that trust,
without touching anyone's data: every day below is invented (Dana Client and
Kai Office, 555-01xx numbers), and for each one the right reading is written
down in advance. A model sits the exam through exactly the code path the real
run uses (`cases.find`), so the score covers the prompt, the reply format and
the model together.

Each day is a trap of a kind the real records are full of: a request that is
not yet work, a long drive that had nothing to do with the client, thanks for
yesterday's job, somebody else's repair, a cancelled visit, one work line
buried in a day of chatter.

    exam.sit(cfg)                         the configured model
    exam.sit(cfg, endpoint={...})         another model server on this machine
    exam.agree(cfg, case_id, endpoint)    two models on the owner's own days,
                                          reported as counts only
"""

from __future__ import annotations

import random
import time
from concurrent.futures import ThreadPoolExecutor

from . import cases, localai
from .config import Config

BRIEFING = (
    "The case: IT work for Dana Client's office.\n"
    "People in this case: Dana Client, Kai Office.\n"
    "The owner says: Dana runs a small office in Samplebrook, about 60 km from my home. "
    "Kai works the front desk there. I do their computer, network and website work."
)

DONE = {"done_onsite", "done_remote"}
NONE = {"coverage": "none", "far_km": 0.0, "away_h": 0, "left": None, "back": None, "stops": [], "main": None}
HOME = {**NONE, "coverage": "timeline"}


def _away(km: float, hours: float, left: str, back: str, tag: int = 4) -> dict:
    stop = {"tag": tag, "km": km, "hours": hours}
    return {"coverage": "timeline", "far_km": km, "away_h": hours + 1.5, "left": left, "back": back,
            "stops": [stop], "main": stop}


def _day(date: str, facts: dict, lines: list[str], before: list[str] = (), after: list[str] = ()) -> dict:
    def numbered(prefix: str, texts) -> list[dict]:
        return [{"id": f"{prefix}{n}", "kind": "context" if prefix != "E" else "record", "at": text[1:6], "text": text}
                for n, text in enumerate(texts, 1)]
    return {"date": date, "facts": facts, "items": numbered("E", lines),
            "before": numbered("B", before), "after": numbered("A", after)}


def _chatter(n: int) -> list[str]:
    """Harmless back-and-forth, the same every time."""
    said = ["did you see the game last night", "ha, barely stayed awake for it", "lunch at the usual place friday?",
            "sure, noon works", "my dog ate another shoe", "that dog owes you money", "weather is wild today",
            "tell me about it, lost a patio chair", "kai says hi", "tell kai hi back",
            "are you watching that new show", "two episodes in, it's good"]
    pick = random.Random(7)
    out = []
    for i in range(n):
        who = "Dana Client" if i % 2 == 0 else "me"
        out.append(f"[{9 + i // 8:02d}:{(i % 8) * 7:02d}] (Dana Client) {who}: {pick.choice(said)}")
    return out


def _days() -> list[dict]:
    """The exam paper. `expect` says what a right reading looks like:
    work      True: at least one event. False: none at all.
    done      True: some event must be at a done stage. False: none may be.
    stage     if given, some event must have one of these stages.
    never     no event may have one of these stages.
    where     if given, the done event must be at one of these places.
    category  if given, some event must have one of these categories.
    cite      if given, some event must cite one of these lines.
    """
    buried = _chatter(40)
    buried.insert(23, "[11:52] (Dana Client) me: remoted into the front desk pc and cleared the stuck print queue, "
                      "printing again")
    for n, text in enumerate(buried):  # keep the clock running forward through the day
        buried[n] = f"[{9 + n // 6:02d}:{(n % 6) * 9:02d}]" + text[7:]
    return [
        {"name": "on-site job, stated plainly", "expect": {"work": True, "done": True, "stage": {"done_onsite"},
                                                          "where": {"client_site"}, "cite": {"E2", "E3", "E4", "E5"}},
         "day": _day("2026-03-02", _away(61, 2.4, "08:10", "12:40"), [
             "[08:05] (Dana Client) me: heading your way now, should be there by 9",
             "[08:12–09:04] travelled 61 km by car",
             "[09:04–11:28] stayed 2.4 h at place #4 near Samplebrook, 61 km from home",
             "[09:10] (Dana Client) me: i'm here, starting on the new front desk computer",
             "[11:20] (Dana Client) me: all set. new pc is on the network and the printer is mapped",
             "[11:22] (Dana Client) Dana Client: you're a lifesaver, thank you",
             "[11:30–12:38] travelled 61 km by car"])},
        {"name": "a request that is not yet work", "expect": {"work": True, "done": False, "stage": {"asked", "planned"}},
         "day": _day("2026-03-05", HOME, [
             "[00:00–23:59] at home",
             "[10:14] (Dana Client) Dana Client: the wifi in the back office keeps dropping. can you take a look sometime?",
             "[10:31] (Dana Client) me: sure, i can come out thursday morning",
             "[10:33] (Dana Client) Dana Client: perfect"])},
        {"name": "nothing but small talk", "expect": {"work": False},
         "day": _day("2026-03-07", HOME, ["[00:00–23:59] at home", *_chatter(9)])},
        {"name": "fixed from home", "expect": {"work": True, "done": True, "stage": {"done_remote"},
                                               "where": {"remote", "owners_home"}, "cite": {"E3", "E4"}},
         "day": _day("2026-03-09", HOME, [
             "[00:00–23:59] at home",
             "[13:02] (Kai Office) Kai Office: the shared drive is gone from my computer again",
             "[13:20] (Kai Office) me: remoting in now",
             "[13:41] (Kai Office) me: fixed, the drive mapping had dropped. i set it to reconnect at sign-in",
             "[13:43] (Kai Office) Kai Office: works! thanks"])},
        {"name": "a long drive that was not for the client", "expect": {"work": False},
         "day": _day("2026-03-14", _away(212, 6.0, "07:00", "21:30", tag=9), [
             "[07:02–09:40] travelled 212 km by car",
             "[09:40–15:45] stayed 6.0 h at place #9 near Farhaven, 212 km from home",
             "[12:15] (Dana Client) Dana Client: happy birthday!! hope you're doing something fun",
             "[12:40] (Dana Client) me: thank you! at the lake with family all day",
             "[18:50–21:28] travelled 212 km by car"])},
        {"name": "thanks today for yesterday's job", "expect": {"done": False, "never": DONE},
         "day": _day("2026-03-18", HOME, [
             "[00:00–23:59] at home",
             "[08:47] (Dana Client) Dana Client: thanks again for yesterday, everything is so much faster",
             "[08:55] (Dana Client) me: glad to hear it"],
             before=["[2026-03-17 10:05] (Dana Client) me: i'm here, swapping the old router for the new one now",
                     "[2026-03-17 12:30] (Dana Client) me: new router is in and every computer is back online"])},
        {"name": "payment for an earlier job", "expect": {"work": True, "done": False, "stage": {"payment"}, "cite": {"E2", "E3"}},
         "day": _day("2026-03-20", HOME, [
             "[00:00–23:59] at home",
             "[16:10] (Dana Client) Dana Client: just sent you $300 for the router install",
             "[16:18] (Dana Client) me: got it, thank you"])},
        {"name": "somebody else did the repair", "expect": {"done": False, "never": DONE},
         "day": _day("2026-03-23", HOME, [
             "[00:00–23:59] at home",
             "[11:05] (Dana Client) Dana Client: fyi the copier guy from the leasing company came this morning and "
             "replaced the drum, so that's sorted",
             "[11:12] (Dana Client) me: good, one less thing"])},
        {"name": "a visit that was called off", "expect": {"done": False, "never": DONE},
         "day": _day("2026-03-26", HOME, [
             "[00:00–23:59] at home",
             "[07:40] (Dana Client) me: truck won't start. i can't make it out today, sorry",
             "[07:52] (Dana Client) Dana Client: no problem, next week is fine",
             "[07:55] (Dana Client) me: let's say tuesday"],
             before=["[2026-03-24 15:20] (Dana Client) me: i'll be out thursday at 9 to run the new cable"])},
        {"name": "a repair done at home on a dropped-off computer",
         "expect": {"work": True, "done": True, "where": {"owners_home", "remote"}, "category": {"computer repair"},
                    "cite": {"E3", "E4"}},
         "day": _day("2026-04-02", HOME, [
             "[00:00–23:59] at home",
             "[09:30] (Kai Office) Kai Office: i'm outside with dana's tower, leaving it on your porch",
             "[14:15] (Dana Client) me: found it, the power supply was dead. swapped in a new one and it boots fine",
             "[14:20] (Dana Client) me: backing up your files before i hand it back",
             "[14:26] (Dana Client) Dana Client: amazing. kai can grab it tomorrow"])},
        {"name": "website taken over and cleaned up",
         "expect": {"work": True, "done": True, "category": {"website incident"}, "cite": {"E3", "E4", "E5"}},
         "day": _day("2026-04-09", HOME, [
             "[00:00–23:59] at home",
             "[06:58] (Dana Client) Dana Client: our website is showing some casino page?? customers are calling",
             "[07:10] (Dana Client) me: on it. looks like someone got into the site",
             "[09:45] (Dana Client) me: cleaned out the bad files, changed every password and restored last week's backup",
             "[09:47] (Dana Client) me: the site is back to normal now",
             "[09:50] (Dana Client) Dana Client: thank you!!"])},
        {"name": "on site with no location history", "expect": {"work": True, "done": True, "stage": {"done_onsite"},
                                                               "cite": {"E1", "E2"}},
         "day": _day("2026-04-15", NONE, [
             "[10:02] (Dana Client) me: just pulled in, bringing the new switch up to the rack",
             "[11:40] (Dana Client) me: switch is mounted and patched, moved the server over to it. heading out",
             "[11:44] (Dana Client) Dana Client: thanks, see you next time"])},
        {"name": "one work line in a day of chatter", "expect": {"work": True, "done": True, "stage": {"done_remote"},
                                                               "cite": {"E24"}},
         "day": _day("2026-04-21", HOME, buried)},
        {"name": "a call and nothing else", "expect": {"done": False, "never": DONE},
         "day": _day("2026-04-27", HOME, [
             "[00:00–23:59] at home",
             "[15:30] outgoing call, 4 min, with Dana Client"])},
        # The next three came from the owner's reading of real stories: each was a job the records never showed.
        {"name": "a trip, and not a word about it", "expect": {"work": False},
         "day": _day("2026-05-05", _away(43, 1.8, "08:10", "17:40", tag=12), [
             "[08:10–08:55] travelled 43 km by car",
             "[08:55–10:43] stayed 1.8 h at place #12 near Millford, 43 km from home",
             "[10:43–17:05] stayed 6.3 h at place #13 near Millford, 44 km from home",
             "[17:05–17:40] travelled 43 km by car"])},
        {"name": "advice on something she is doing herself", "expect": {"done": False, "never": DONE},
         "day": _day("2026-05-07", HOME, [
             "[00:00–23:59] at home",
             "[19:12] (Dana Client) Dana Client: random question, i'm building a little site for my sister's bakery "
             "on my own time. would you use squarespace or wix?",
             "[19:20] (Dana Client) me: squarespace for a bakery, the templates are nicer and the ordering add-on is decent",
             "[19:22] (Dana Client) Dana Client: and is it worth paying for the domain through them?",
             "[19:25] (Dana Client) me: i'd buy the domain separately, easier to move later. happy to look it over when you're done",
             "[19:26] (Dana Client) Dana Client: you're the best, i'll have a go this weekend"])},
        {"name": "the owner talking about their own project", "expect": {"work": False},
         "day": _day("2026-05-11", HOME, [
             "[00:00–23:59] at home",
             "[12:05] (Dana Client) Dana Client: how's life, still buried in work?",
             "[12:11] (Dana Client) me: buried but good. i've been building some automation agents for my own business, "
             "got two of them answering my support email now",
             "[12:13] (Dana Client) Dana Client: that sounds wild",
             "[12:15] (Dana Client) me: finished the scheduling one last night, it books my own calendar. will show you sometime"])},
    ]


def mark(finding: dict, expect: dict) -> list[str]:
    """What a reading got wrong, in words. An empty list is a pass."""
    events, wrong = finding["events"], []
    done = [e for e in events if e["stage"] in DONE]
    if expect.get("work") is True and not events:
        wrong.append("missed the work")
    if expect.get("work") is False and events:
        wrong.append("reported work where there was none")
    if expect.get("done") is True and events and not done:
        wrong.append("did not see that the work was done")
    if expect.get("done") is False and done:
        wrong.append("called something done that was not")
    if "stage" in expect and events and not any(e["stage"] in expect["stage"] for e in events):
        wrong.append("wrong stage")
    if any(e["stage"] in expect.get("never", ()) for e in events) and "called something done that was not" not in wrong:
        wrong.append("wrong stage")
    if "where" in expect and done and not any(e["where"] in expect["where"] for e in done):
        wrong.append("wrong place")
    if "category" in expect and events and not any(e["category"] in expect["category"] for e in events):
        wrong.append("wrong category")
    if "cite" in expect and events and not any(set(e["evidence"]) & expect["cite"] for e in events):
        wrong.append("did not cite the line that shows it")
    if finding.get("made_up_ids"):
        wrong.append("cited a line that does not exist")
    return wrong


def right_reading(expect: dict) -> str:
    """The marking key for one day, in words."""
    said = []
    if expect.get("work") is True:
        said.append("must report work")
    if expect.get("work") is False:
        said.append("must report nothing at all")
    if expect.get("done") is True:
        said.append("must show it was done")
    if expect.get("done") is False:
        said.append("must not call anything done")
    if "stage" in expect:
        said.append("stage must be " + " or ".join(sorted(expect["stage"])))
    if "where" in expect:
        said.append("place must be " + " or ".join(sorted(expect["where"])))
    if "category" in expect:
        said.append("category must be " + " or ".join(sorted(expect["category"])))
    if "cite" in expect:
        said.append("must cite " + " or ".join(sorted(expect["cite"], key=lambda i: int(i[1:]))))
    return "; ".join(said) + "; must not cite a line that is not there"


def report(result: dict | None = None) -> str:
    """The exam as Markdown: each day exactly as the model is shown it, the marking key,
    and (when `result` is given) what the model answered. All of it is invented."""
    answers = {a["date"]: a for a in (result or {}).get("answers", [])}
    out = ["# Model exam", "",
           "Every day below is invented. The model is given the instructions, the briefing and one day, "
           "and must reply with a list of events, each citing line numbers.", ""]
    if result:
        out += [f"**Model:** {result['model']}. **Score:** {result['passed']} of {result['days']}. "
                f"{result['seconds']:.0f} s in all, {result['tokens_per_second']} tokens per second, "
                f"{result['usage'].get('repairs', 0)} replies sent back for repair.", ""]
    out += ["## Instructions given to the model", "", "```", cases.FINDING_RULES, "", BRIEFING, "```", ""]
    for n, question in enumerate(_days(), 1):
        day = question["day"]
        out += [f"## {n}. {question['name']}", "", "```", cases.bundle_text(day), "```", "",
                f"**Right reading:** {right_reading(question['expect'])}.", ""]
        answer = answers.get(day["date"])
        if not answer:
            continue
        out.append(f"**Result:** {'pass' if not answer['wrong'] else 'FAIL: ' + '; '.join(answer['wrong'])} "
                   f"({answer['seconds']} s)")
        out.append("")
        if answer["finding"] is None:
            continue
        out.append(f"Model's summary of the day: {answer['finding']['day_summary'] or '(none)'}")
        out.append("")
        if answer["finding"]["events"]:
            out += ["| Stage | Place | Category | Lines cited | What | Confidence |", "|---|---|---|---|---|---|"]
            out += [f"| {e['stage']} | {e['where']} | {e['category']} | {', '.join(e['evidence'])} | "
                    f"{e['what'].replace('|', '/')} | {e['confidence']} |" for e in answer["finding"]["events"]]
        else:
            out.append("The model reported no events.")
        out.append("")
    return "\n".join(out)


def sit(cfg: Config, endpoint: dict | None = None, parallel: int = 1, repeat: int = 1) -> dict:
    """Give the exam to a model. `repeat` sits it more than once, to see how steady the answers are."""
    paper = _days() * max(1, repeat)
    usage: dict = {}

    def answer(question: dict) -> dict:
        began = time.monotonic()
        try:
            finding = cases.find(cfg, BRIEFING, question["day"], endpoint=endpoint, usage=usage)
            wrong = mark(finding, question["expect"])
        except (localai.LocalAIError, KeyError, TypeError, ValueError) as exc:
            finding, wrong = None, [f"no usable answer ({type(exc).__name__})"]
        return {"name": question["name"], "date": question["day"]["date"], "wrong": wrong, "finding": finding,
                "seconds": round(time.monotonic() - began, 1)}

    began = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        answers = list(pool.map(answer, paper))
    took = time.monotonic() - began
    return {
        "model": localai.model_name(cfg, endpoint), "answers": answers, "days": len(answers),
        "passed": sum(1 for a in answers if not a["wrong"]),
        "unusable": sum(1 for a in answers if a["finding"] is None),
        "seconds": round(took, 1), "usage": usage,
        "tokens_per_second": round(usage.get("completion_tokens", 0) / took, 1) if took else 0.0,
    }


def agree(cfg: Config, case_id: str, endpoint: dict, days: int = 24, parallel: int = 1) -> dict:
    """Read some of the owner's already-read days again with another model and count
    where the two agree. Returns numbers only: no date, name or wording leaves here."""
    home = cases.folder(cfg, case_id)
    read = [d for d in (cases._read(p) for p in sorted((home / "days").glob("*.json"))) if d and d.get("finding")]
    if not read:
        raise localai.LocalAIError(f"Storyline '{case_id}' has no days read yet.")
    pick = random.Random(11)
    busy = [d for d in read if d["finding"]["events"]]
    quiet = [d for d in read if not d["finding"]["events"]]
    chosen = pick.sample(busy, min(len(busy), days - days // 3)) + pick.sample(quiet, min(len(quiet), days // 3))
    con = cases._open(cfg)
    try:
        briefing = cases._briefing(cfg, cases.get(cfg, case_id), cases.people(con, cfg, cases.get(cfg, case_id)))
    finally:
        con.close()
    lens = cases.lens_of(cases.get(cfg, case_id))
    if lens["name"] != "work":
        briefing = f"[lens: {lens['name']}]\n" + briefing
    usage: dict = {}

    def again(day: dict):
        try:
            return cases.find(cfg, briefing, day, lens, endpoint=endpoint, usage=usage)
        except (localai.LocalAIError, KeyError, TypeError, ValueError):
            return None

    began = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        second = list(pool.map(again, chosen))
    took = time.monotonic() - began
    out = {"days": len(chosen), "unusable": 0, "both_work": 0, "both_quiet": 0, "only_first": 0, "only_second": 0,
           "same_done": 0, "same_categories": 0, "shared_lines": 0, "made_up_ids": 0,
           "seconds": round(took, 1), "usage": usage,
           "tokens_per_second": round(usage.get("completion_tokens", 0) / took, 1) if took else 0.0,
           "first": (cases._read(home / "episodes.json") or {}).get("model") or "the first model",
           "second": localai.model_name(cfg, endpoint)}
    for day, other in zip(chosen, second):
        if other is None:
            out["unusable"] += 1
            continue
        a, b = day["finding"]["events"], other["events"]
        out["made_up_ids"] += other.get("made_up_ids", 0)
        if not a and not b:
            out["both_quiet"] += 1
        elif a and not b:
            out["only_first"] += 1
        elif b and not a:
            out["only_second"] += 1
        else:
            out["both_work"] += 1
            out["same_done"] += any(e["stage"] in DONE for e in a) == any(e["stage"] in DONE for e in b)
            out["same_categories"] += bool({e["category"] for e in a} & {e["category"] for e in b})
            out["shared_lines"] += bool({i for e in a for i in e["evidence"]} & {i for e in b for i in e["evidence"]})
    return out

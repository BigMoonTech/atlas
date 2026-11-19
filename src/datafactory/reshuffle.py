"""Reshuffle: rearrange a storyline's events from what the owner said about them.

The owner goes through the events, answers yes / partly / no and writes notes
("this call was part of event 12", "this was the second visit, for the other
computer"). `suggest` has the local model read every event with those verdicts
and notes and propose a rearrangement. Nothing changes until the owner accepts:
`apply` then lays the accepted changes over the storyline, has only the changed
events reviewed again (with the owner's notes as evidence the reviewer may
cite), and leaves every other event exactly as it was. `undo` puts back the
storyline, the verdicts and the arrangement as they were before the last apply.

What the verdicts mean to a reshuffle:
    yes     the event is real; it is never dissolved, may take in findings from
            other events as further evidence, and keeps its title unless the
            owner's own note on it corrects the title, person, machine or date
    partly  the account is off, and the note says how; it may be retitled,
            merged, split or have findings moved
    no      left alone, unless its note says it belonged to another event
"""

from __future__ import annotations

import copy
import re
import shutil
from datetime import datetime, timezone
from typing import Callable

from . import cases, localai
from .config import Config

RULES = """You are helping the owner of these records tidy a list of events that was written from the records by a model. The owner has gone through some of the events, given a verdict, and sometimes written a note. Propose how the events should be rearranged so that they match what the owner said. You only propose; the owner decides.

What a verdict means:
- yes: the event is real. Never dissolve it into another event. It may take in findings from other events when a note says they belong to it. Keep its title and dates, unless the owner's own note on it says the title, the person, the machine or the date is wrong; then correct exactly that and nothing else.
- partly: something like it happened but the account is off, and the note says how. It may be retitled, re-dated, merged into another event, split in two, or have findings moved out of it.
- no: not an event for this storyline. Leave it exactly as it is, unless its note says it was really part of another event; then move its findings there.
- none: leave it alone unless a note on another event names it.

Rules, in order of importance:
1. Change only what a note asks for or plainly implies. Where no note calls for a change, propose nothing. An empty list is a good answer.
2. Notes name events by number ("#12", "event 12", "12"). The owner's word about what happened outranks the titles and summaries.
3. Each proposed event lists every finding id (F...) it should hold after the change. Use only finding ids shown below. A finding goes in at most one proposed event.
4. When a note says one event was part of another, propose ONE event holding the findings of both. When a note says an event is really two things, propose one event for each part.
5. "title": name the event the way the owner's notes describe it (whose machine, which visit). For an event the owner answered yes to with no correcting note, keep its title.
6. "work_dates": the dates on which it was actually done, taken from the findings and the notes.
7. "summary": two or three sentences on what the event now is, using the owner's notes.
8. "why": one or two sentences saying which note calls for this, quoting its key words.
9. If a note is too unclear to act on, do not guess. List it under "unclear" with the question you would ask the owner."""

LIFE_NOTE = "\nThis storyline is about the owner's life with these people, not about work: read \"event\" broadly."


def _schema(categories: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "events": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "category": {"type": "string", "enum": categories},
                    "mode": {"type": "string", "enum": cases.MODES},
                    "findings": {"type": "array", "items": {"type": "string"}},
                    "work_dates": {"type": "array", "items": {"type": "string"}},
                    "summary": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["title", "category", "mode", "findings", "work_dates", "summary", "why"],
            }},
            "unclear": {"type": "array", "items": {
                "type": "object",
                "properties": {"event": {"type": "integer"}, "question": {"type": "string"}},
                "required": ["event", "question"],
            }},
        },
        "required": ["events", "unclear"],
    }


def _days(cfg: Config, case_id: str) -> dict:
    home = cases.folder(cfg, case_id)
    return {d["date"]: d for d in (cases._read(p) for p in sorted((home / "days").glob("*.json"))) if d}


def _verdict(episode: dict) -> tuple[str, str]:
    owner = episode.get("owner") or {}
    return owner.get("verdict") or "", (owner.get("note") or "").strip()


def notes(result: dict) -> dict:
    """How much the owner has said so far: what a reshuffle has to go on."""
    said = [_verdict(e) for e in result["episodes"]]
    return {"verdicts": sum(1 for v, _ in said if v), "notes": sum(1 for _, n in said if n),
            "partly": sum(1 for v, _ in said if v == "partly")}


def _listing(result: dict, by_date: dict) -> str:
    """Every event on one line; the findings of each event a note could be about, underneath."""
    episodes = result["episodes"]
    named, noted = set(), set()
    for n, episode in enumerate(episodes, 1):
        verdict, note = _verdict(episode)
        if note or verdict == "partly":
            noted.add(n)
            named.update(int(x) for x in re.findall(r"(?<![\d./-])(\d{1,4})(?![\d./-])", note) if 1 <= int(x) <= len(episodes))
    near = set()
    for n in noted | named:
        start, end = episodes[n - 1]["start"], episodes[n - 1]["end"]
        for m, other in enumerate(episodes, 1):
            if abs((cases.Date.fromisoformat(other["start"]) - cases.Date.fromisoformat(end)).days) <= 21 or \
                    abs((cases.Date.fromisoformat(start) - cases.Date.fromisoformat(other["end"])).days) <= 21:
                near.add(m)
    out = []
    for n, episode in enumerate(episodes, 1):
        verdict, note = _verdict(episode)
        out.append(f"EVENT {n} | verdict: {verdict or 'none'} | {episode['start']} to {episode['end']} | "
                   f"done on: {', '.join(episode['work_dates']) or 'not stated'} | {episode['mode']} | "
                   f"{episode['category']} | {episode['title']}")
        if note:
            out.append(f"    OWNER'S NOTE on event {n}: {note}")
        if n in noted | named | near:
            for fid in episode["findings"]:
                event = cases._finding(fid, by_date)
                if event:
                    out.append(f"    {fid} | {event['stage']} | {event['where']} | {event['what']}")
    return "\n".join(out)


def suggest(cfg: Config, case_id: str, endpoint: dict | None = None, usage: dict | None = None) -> dict:
    """Ask the local model for a rearrangement that fits the owner's verdicts and notes. Changes nothing."""
    result = cases.load(cfg, case_id)
    if not result:
        raise KeyError(f"Storyline '{case_id}' has not been read yet.")
    if not notes(result)["notes"]:
        return {"changes": [], "unclear": [], "dropped": 0,
                "nothing": "There are no notes yet. Answer some events and write a note on any that are off, "
                           "for example “this was part of event 12”, then ask again."}
    by_date = _days(cfg, case_id)
    lens = cases.lens_of(cases.get(cfg, case_id))
    found = localai.chat_json(
        cfg,
        [{"role": "system", "content": RULES + (LIFE_NOTE if lens["name"] != "work" else "")},
         {"role": "user", "content": "The events, oldest first. Indented lines under an event are the owner's note "
                                     "on it and its findings.\n\n" + _listing(result, by_date)
                                     + "\n\nPropose the rearrangement."}],
        _schema(lens["categories"]), max_tokens=8000, think="low",
        **{k: v for k, v in (("endpoint", endpoint), ("usage", usage)) if v is not None},
    )
    return proposal(result, by_date, found, lens)


def proposal(result: dict, by_date: dict, found: dict, lens: dict) -> dict:
    """Check what the model proposed against the storyline and describe each change for the owner.
    Anything that names a finding that does not exist, or changes nothing, is dropped and counted."""
    episodes = result["episodes"]
    home_of = {f: n for n, e in enumerate(episodes, 1) for f in e["findings"]}
    changes, used, dropped = [], set(), 0
    for item in found.get("events") or []:
        if not isinstance(item, dict):
            continue
        ids = [f for f in dict.fromkeys(str(x).strip() for x in item.get("findings") or []) if f in home_of and f not in used]
        if not ids:
            dropped += 1
            continue
        shaped = cases._shape(ids, by_date, item, lens)
        numbers = sorted({home_of[f] for f in shaped["findings"]})
        sources = []
        for n in numbers:
            episode = episodes[n - 1]
            verdict, note = _verdict(episode)
            moved = sum(1 for f in episode["findings"] if f in shaped["findings"])
            sources.append({"n": n, "id": episode["id"], "title": episode["title"], "verdict": verdict, "note": note,
                            "start": episode["start"], "end": episode["end"], "work_dates": episode["work_dates"],
                            "mode": episode["mode"], "category": episode["category"],
                            "moved": moved, "all": moved == len(episode["findings"])})
        whole = [s for s in sources if s["all"]]
        kept_yes = [s for s in whole if s["verdict"] == "yes"]
        if len(kept_yes) == 1 and not kept_yes[0]["note"]:
            # A plain yes: the account stands. It takes the others in and keeps its name. A yes that came with
            # a note may be corrected by that note, and the owner sees the new name before accepting it.
            keep = episodes[kept_yes[0]["n"] - 1]
            shaped.update(title=keep["title"], category=keep["category"])
        if len(sources) == 1 and whole:
            was = episodes[numbers[0] - 1]
            if all(shaped[k] == was[k] for k in ("title", "category", "mode", "work_dates")):
                dropped += 1    # the same event under the same description: nothing to do
                continue
            kind = "rewrite"
        elif len(sources) == 1:
            kind = "split"
        else:
            kind = "merge" if len(whole) == len(sources) else "move"
        used.update(shaped["findings"])
        said = [f"(on event {s['n']}, answered {s['verdict'] or 'nothing'}) {s['note']}" for s in sources if s["note"]]
        changes.append({
            "kind": kind, "why": str(item.get("why", "")).strip(), "sources": sources,
            "keeps_yes": kept_yes[0]["n"] if len(kept_yes) == 1 else None,
            "event": {**{k: shaped[k] for k in ("title", "category", "mode", "findings", "work_dates", "summary", "start", "end")},
                      "owner_says": said,
                      "remembered": next((episodes[s["n"] - 1].get("remembered") for s in (kept_yes or whole)
                                          if episodes[s["n"] - 1].get("remembered")), None)},
            "lines": [{"id": f, "from": home_of[f], "date": f[1:].rsplit(".", 1)[0],
                       "stage": cases._finding(f, by_date)["stage"], "what": cases._finding(f, by_date)["what"]}
                      for f in shaped["findings"]],
        })
    unclear = [{"event": int(u["event"]), "question": str(u.get("question", "")).strip()}
               for u in found.get("unclear") or []
               if isinstance(u, dict) and isinstance(u.get("event"), int) and 1 <= u["event"] <= len(episodes)]
    return {"changes": changes, "unclear": unclear, "dropped": dropped, "nothing": ""}


def apply(cfg: Config, case_id: str, changes: list[dict], say: Callable[[str], None] = lambda text: None) -> dict:
    """Make the accepted changes. Only the events they touch are reviewed again; the rest are not rewritten.
    The storyline, verdicts and arrangement as they were are kept, so `undo` can put them back."""
    if not changes:
        raise ValueError("No change was chosen.")
    case, home = cases.get(cfg, case_id), cases.folder(cfg, case_id)
    result = cases._read(home / "episodes.json")
    if not result:
        raise KeyError(f"Storyline '{case_id}' has not been read yet.")
    by_date, lens = _days(cfg, case_id), cases.lens_of(case)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new_events = [{**{k: c["event"][k] for k in ("title", "category", "mode", "findings", "work_dates", "summary",
                                                 "owner_says", "remembered")}, "at": stamp} for c in changes]
    taken = {f for e in new_events for f in e["findings"]}
    plan = cases.arrangement(cfg, case_id)
    verdicts = cases._verdicts(cfg, case_id)
    before = {"events": copy.deepcopy(plan["events"]), "verdicts": copy.deepcopy(verdicts)}
    plan["events"] = [e for e in ({**e, "findings": [f for f in e["findings"] if f not in taken]} for e in plan["events"])
                      if e["findings"]] + new_events

    old = {e["id"]: e for e in result["episodes"]}
    episodes = cases.arrange(result["episodes"], new_events, by_date, lens)
    changed = [e for e in episodes if "reviews" not in e]    # new, trimmed or rewritten: no account yet
    say(f"{len(changed)} event(s) to write again; {len(episodes) - len(changed)} left exactly as they were.")
    con = cases._open(cfg)
    try:
        briefing = cases._briefing(cfg, case, cases.people(con, cfg, case))
    finally:
        con.close()
    if lens["name"] != "work":
        briefing = f"[lens: {lens['name']}]\n" + briefing
    model = localai.model_name(cfg)
    reviewers = (cfg.data.get("local_ai") or {}).get("reviewers") or [None]
    for number, episode in enumerate(changed, 1):
        say(f"Reviewing changed event {number} of {len(changed)} against its evidence...")
        cases.review_episode(cfg, home, case, briefing, model, reviewers, by_date, episode, say=say)
    repeat = cases.repeat_places(episodes, by_date)
    for episode in changed:
        episode["confidence"] = cases.grade(episode, episode["reviews"], by_date, repeat, lens["name"],
                                            bool(case.get("away_days")))
        episode["movements"] = [{"date": d, **by_date[d]["facts"]} for d in episode["work_dates"] if d in by_date]

    # An event that is gone hands its place in "events you remember" to whichever event took most of it.
    heir = {}
    for gone in (e for e in result["episodes"] if e["id"] not in {x["id"] for x in episodes}):
        best = max(episodes, key=lambda e: len(set(e["findings"]) & set(gone["findings"])))
        if set(best["findings"]) & set(gone["findings"]):
            heir[gone["id"]] = best["id"]
    for job in result.get("remembered") or []:
        job["episodes"] = list(dict.fromkeys(heir.get(i, i) for i in job.get("episodes") or []))
    for episode in episodes:
        if episode.get("remembered") is None:
            episode["remembered"] = next((n for n, job in enumerate(result.get("remembered") or [], 1)
                                          if episode["id"] in job.get("episodes", [])), None)
    # A "yes" follows its event into the new one. Every other answer on an event that was changed has been
    # used up: its note is now part of the new event, which waits for a fresh answer.
    touched = {s["id"] for c in changes for s in c["sources"]}
    verdicts = {k: v for k, v in verdicts.items() if k not in touched or v.get("verdict") == "yes"}

    result["episodes"] = episodes
    result["generated_at"] = stamp
    kept = cases._keep(home)
    cases._write(home / "episodes.json", result)
    plan.setdefault("applied", []).append({"at": stamp, "history": kept, "before": before, "changes": len(changes)})
    _save_owner(cfg, case_id, plan, verdicts)
    say("Done.")
    return {"changed": len(changed), "events": len(episodes), "was": len(old),
            "numbers": [n for n, e in enumerate(episodes, 1) if any(e is c for c in changed)]}


def _save_owner(cfg: Config, case_id: str, plan: dict, verdicts: dict) -> None:
    for name, value in (("arrangements", plan), ("verdicts", verdicts)):
        path = cfg.home / "settings" / name / f"{case_id}.json"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        cases._write(path, value)


def undo(cfg: Config, case_id: str) -> dict:
    """Put the storyline, the verdicts and the arrangement back as they were before the last reshuffle."""
    home, plan = cases.folder(cfg, case_id), cases.arrangement(cfg, case_id)
    if not plan.get("applied"):
        raise KeyError("There is no reshuffle to undo.")
    last = plan["applied"][-1]
    source = home / "history" / str(last.get("history"))
    if not last.get("history") or not source.exists():
        raise KeyError("The storyline as it was before that reshuffle is no longer on disk.")
    cases._keep(home)
    tmp = home / "episodes.tmp"
    shutil.copy2(source, tmp)
    tmp.replace(home / "episodes.json")
    plan["applied"].pop()
    plan["events"] = last["before"]["events"]
    _save_owner(cfg, case_id, plan, last["before"]["verdicts"])
    return {"undone": last["at"], "left": len(plan["applied"])}

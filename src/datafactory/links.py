"""Linking: which events of a storyline belong together, worked out without a model.

A storyline's events come from a model that reads one day at a time. What ties
one event to another is mostly plain in the records and in the titles the events
were given, and cheap to compute. Two things are made, both of which a person
can check by eye because each says what it rests on:

Chapters are events that happened together, within days of each other:

    told     the owner sent nearly the same words to several people
    subject  the titles of two events close in time share a word that names a
             thing (not what was done to it, and not a person's name), and that
             word is either rare in this storyline or bunched into these few
             days ("birthday" on the owner's birthday; not every birthday of
             the year)
    trip     both fall inside one stay away from home (not for work or Moments
             storylines, where being away is not what an event is about)

Themes are subjects that keep coming back, however far apart: every event whose
title holds a given word or two-word phrase ("Brother printer", "Bellwether"). An
event can sit in several themes. Membership is by the title alone: it is short,
it was written to say what the event is about, and matching the long account
of an event drags in whatever else was mentioned there.

Three ways of doing this were tried on a real storyline of 118 events and thrown
out. Tying any two events that share title words, at any distance, chains
everything into one lump (107 of 118). Tying events next to each other in one
conversation does the same when a storyline is mostly one conversation, as work
for a client is. And counting words shared anywhere in the events' summaries or
messages ties unrelated events through incidental words ("recommendation",
"color"). Hence the rules above: a chapter needs a title word that is rare or
bunched in time, and a theme needs the phrase itself.

What this cannot do: see that two events are about one thing when they use
different words for it ("the new job", "her promotion"). That takes a model.

Nothing here asks a model and nothing is sent anywhere. The same input gives the
same answer every time. `outline()` is the whole of it; `cached()` keeps the
answer beside the storyline so a page does not work it out twice.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from datetime import date as Date
from pathlib import Path

VERSION = 3
SAID = ("message", "voicemail")     # evidence lines that hold somebody's words
STRENGTH = {"nice": 1, "high point": 2, "milestone": 3}
# How far apart two events may be and still be tied by a shared subject, and how long a chapter may run.
# A Moments storyline moves fast (a piece of news is talked over within days); work and life move slowly.
REACH = {"tone": (5, 21), "work": (10, 45), "life": (7, 30)}
AWAY_KM = 40.0      # a stay at least this far from home is a trip

STOP = frozenset("""
a about above after again against all also always am an and any are aren around as at back be because been before being
below between both but by can cannot could couldn did didn do does doesn doing don done down during each either else
even ever every few for from further get gets getting go goes going gone got had hadn has hasn have haven having he
her here hers herself him himself his how however if in into is isn it its itself just know let like ll made make
many may maybe me might more most much must my myself need never no nor not now of off on once one only onto or other
our ours ourselves out over own re really right said same say says see she should shouldn since so some something
still such sure take than thank thanks that the their theirs them themselves then there these they thing things think
this those though through to today tomorrow tonight too under until up upon us very want was wasn way we well were
weren what when where which while who whom why will with won would wouldn yeah yes yesterday yet you your yours mine
yourself yourselves okay ok lol haha hey hi hello please sorry great good nice time day week morning night later
soon come came went been will shall owner says told asked wrote message messages call called text texted
monday tuesday wednesday thursday friday saturday sunday weekend january february march april june july august
september october november december
""".split())
# Words that say what was done to a thing, not which thing: no theme is named after one of these.
PROCESS = frozenset("""
issue troubleshooting setup update management investigation discussion request fix access configuration guidance
advice instruction status check planning implementation development installation project new old information
assistance support problem review inquiry creation connection connectivity visit failure repair diagnosis follow
followup unfinished minor general task work job tech technical process provision coordination contact verification
renewal integration feasibility concept scope content page tool program system software device unit account user
login admin password site onsite office client remote plan news talk chat conversation moment exchange share shared
sharing wish offer invitation question answer reply note reminder telling tell hear hearing asking saying
greeting mention
""".split())
_WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
_PREFIX = re.compile(r"^\[[^\]]*\]\s*(?:\([^)]*\)\s*)?[^:]{0,80}:\s*")


def _one(word: str) -> str:
    """A plain plural as its singular, so "pumpkins" and "pumpkin" are one word. Nothing cleverer than that."""
    if len(word) < 5 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-2] if word.endswith(("shes", "ches", "sses", "xes")) else word[:-1]


def words(text: str) -> list[str]:
    """The words of a text that could name a subject: lower-cased, three letters or more, no filler."""
    return [_one(w) for w in (m.group().lower() for m in _WORD.finditer(text or "")) if w not in STOP]


def _body(line: dict) -> str:
    """What was said in an evidence line, without the time, thread and speaker it starts with."""
    return _PREFIX.sub("", str(line.get("text") or ""), count=1)


def _days(a: str, b: str) -> int:
    return abs((Date.fromisoformat(a) - Date.fromisoformat(b)).days)


def _shingles(text: str) -> set[tuple]:
    seq = [m.group().lower() for m in _WORD.finditer(text)]
    return {tuple(seq[i:i + 3]) for i in range(len(seq) - 2)}


def _event(episode: dict) -> dict:
    """What linking needs to know about one event."""
    lines = [line for line in episode.get("evidence") or [] if line.get("kind") in SAID]
    people = Counter(str(line["with"]) for line in lines if line.get("with"))
    names = {w for name in list(people) + [str(line.get("from") or "") for line in lines] for w in words(name)}
    dates = sorted({d for d in [episode.get("start"), episode.get("end"), *(episode.get("work_dates") or [])] if d})
    gist = [w for w in words(f"{episode.get('title') or ''} {episode.get('summary') or ''}") if w not in names]
    return {
        "id": episode["id"], "start": dates[0], "end": dates[-1], "dates": dates,
        "gist": Counter(gist),                                           # a shared name alone ties nothing
        "spoken": Counter(w for line in lines for w in words(_body(line)) if w not in names),
        "head": str(episode.get("title") or ""), "names": names,
        "threads": {line["conversation"] for line in lines if line.get("conversation")},
        "people": people,
        "mine": [(line.get("conversation"), _shingles(_body(line))) for line in lines
                 if line.get("from") == "me" and len(_body(line)) >= 25],
        "strength": STRENGTH.get(episode.get("strength"), 1),
        "score": (episode.get("confidence") or {}).get("score") or 0, "lines": len(lines),
        "title": str(episode.get("title") or ""),
    }


def stays(by_date: dict) -> list[dict]:
    """Stretches of days spent well away from home, from the location facts kept with each day read."""
    out: list[dict] = []
    for date in sorted(by_date):
        main = ((by_date[date] or {}).get("facts") or {}).get("main")
        if not main or (main.get("km") or 0) < AWAY_KM:
            continue
        place = ", ".join(x for x in (main.get("city"), main.get("region")) if x)
        if out and _days(out[-1]["end"], date) <= 1:
            out[-1]["end"] = date
            out[-1]["places"][place] += 1
        else:
            out.append({"start": date, "end": date, "places": Counter({place: 1})})
    return [{"start": s["start"], "end": s["end"], "place": s["places"].most_common(1)[0][0]} for s in out]


def outline(result: dict, by_date: dict | None = None) -> dict:
    """The chapters, themes and months of a storyline that has been read.

    `by_date` (the days as read, with their location facts) is only needed to find trips.
    """
    lens = result.get("lens") or "work"
    reach, longest = REACH.get(lens, REACH["life"])
    events = [_event(e) for e in result.get("episodes") or []
              if e.get("start") and ((e.get("owner") or {}).get("verdict") != "no")]
    events.sort(key=lambda e: (e["start"], e["id"]))
    n = len(events)
    subjects = {term for e in events for term in e["gist"]}     # what some title or summary is about
    for e in events:
        e["terms"] = e["gist"] + e["gist"] + Counter({t: c for t, c in e["spoken"].items() if t in subjects})
        e["heads"] = {w for w in words(e["head"]) if w not in PROCESS and w not in e["names"]}
    df = Counter(term for e in events for term in e["terms"])
    idf = {term: math.log(1 + n / count) for term, count in df.items()}
    # A title word can tie two events when few titles use it, or when its uses are bunched around them.
    uses: dict[str, list[str]] = {}
    for e in events:
        for term in e["heads"]:
            uses.setdefault(term, []).append(e["start"])
    alone, together = max(3, math.ceil(0.03 * n)), max(3, math.ceil(0.05 * n))
    whole = (_days(events[0]["start"], events[-1]["start"]) + 1) if events else 1      # the storyline's length in days

    def tie(a: dict, b: dict) -> list[str]:
        """The title words that tie two events: one that is very rare or bunched around them is enough,
        and so are two that are each merely uncommon."""
        def bunched(term: str) -> bool:
            # Three or more uses around these two events, and at least four times what an even spread of
            # the word over the whole storyline would put there.
            dates = uses[term]
            near = sum(1 for d in dates if _days(d, a["start"]) <= reach or _days(d, b["start"]) <= reach)
            window = 2 * reach + _days(a["start"], b["start"]) + 1
            return near >= 3 and near >= 4 * len(dates) * window / whole
        shared = sorted(a["heads"] & b["heads"])
        strong = [t for t in shared if len(uses[t]) <= alone or bunched(t)]
        fair = [t for t in shared if len(uses[t]) <= together]
        return strong or (fair if len(fair) >= 2 else [])

    trips = stays(by_date or {}) if lens not in ("work", "tone") else []
    for e in events:
        e["trip"] = next((k for k, s in enumerate(trips) if s["start"] <= e["end"] and e["start"] <= s["end"]), None)

    ties: list[tuple] = []      # (weight, i, j, kind, what)
    for i, a in enumerate(events):
        for j in range(i + 1, n):
            b = events[j]
            gap = (Date.fromisoformat(b["start"]) - Date.fromisoformat(a["end"])).days
            if gap > reach:
                break
            if gap <= 3:
                same = max((len(x & y) / len(x | y) for ca, x in a["mine"] for cb, y in b["mine"]
                            if ca != cb and x and y), default=0.0)
                if same >= 0.5:
                    ties.append((2.5 + same, i, j, "told", ""))
            if a["trip"] is not None and a["trip"] == b["trip"]:
                ties.append((2.0, i, j, "trip", trips[a["trip"]]["place"]))
            shared = tie(a, b)
            if shared:
                again = 0.5 if gap <= 2 and a["threads"] & b["threads"] else 0.0
                ties.append((min(2.4, 1.0 + 0.5 * len(shared)) + again, i, j, "subject", ", ".join(shared[:3])))

    # Strongest ties first; a tie that would make a chapter run too long is left out, so one busy
    # month cannot swallow the year by a chain of resemblances.
    group = list(range(n))

    def root(x: int) -> int:
        while group[x] != x:
            group[x] = group[group[x]]
            x = group[x]
        return x

    span = {i: (e["start"], e["end"]) for i, e in enumerate(events)}
    kept: dict[int, list[tuple]] = {}
    for weight, i, j, kind, what in sorted(ties, key=lambda t: (-t[0], t[1], t[2])):
        a, b = root(i), root(j)
        if a != b:
            start, end = min(span[a][0], span[b][0]), max(span[a][1], span[b][1])
            if _days(start, end) > longest:
                continue
            group[b] = a
            span[a] = (start, end)
            kept[a] = kept.get(a, []) + kept.pop(b, [])
        kept.setdefault(root(i), []).append((kind, what))

    members: dict[int, list[dict]] = {}
    for i, e in enumerate(events):
        members.setdefault(root(i), []).append(e)
    chapters = []
    for key, group_events in members.items():
        if len(group_events) < 2:
            continue
        lead = max(group_events, key=lambda e: (e["strength"], e["score"], e["lines"], e["id"]))
        people = sum((e["people"] for e in group_events), Counter())
        weight = Counter()
        for e in group_events:
            for term, count in e["terms"].items():
                if term not in PROCESS:
                    weight[term] += count * idf[term]
        reasons = kept.get(key, [])
        kinds = Counter(kind for kind, _ in reasons)
        trip = next((what for kind, what in reasons if kind == "trip"), None)
        shared_words = list(dict.fromkeys(w for kind, what in reasons if kind == "subject" for w in what.split(", ")))
        why = []
        if kinds["told"]:
            why.append("you sent nearly the same words to more than one person")
        if trip is not None:
            why.append(f"the same stay away from home{', near ' + trip if trip else ''}")
        if shared_words:
            why.append("their titles share: " + ", ".join(shared_words[:4]))
        ids = [e["id"] for e in sorted(group_events, key=lambda e: (e["start"], e["id"]))]
        chapters.append({
            "id": "ch-" + hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest()[:10],
            "title": lead["title"], "lead": lead["id"], "events": ids,
            "start": min(e["start"] for e in group_events), "end": max(e["end"] for e in group_events),
            "kind": "trip" if trip is not None else "told" if kinds["told"] else "subject",
            "place": trip or None, "people": [name for name, _ in people.most_common(6)], "n_people": len(people),
            "words": [term for term, _ in sorted(weight.items(), key=lambda kv: (-kv[1], kv[0]))[:6]],
            "strength": max(e["strength"] for e in group_events), "why": why,
        })
    chapters.sort(key=lambda c: (c["start"], c["id"]))

    months: dict[str, dict] = {}
    for e in events:
        m = months.setdefault(e["start"][:7], {"month": e["start"][:7], "events": 0, "standouts": 0,
                                               "people": Counter(), "terms": Counter()})
        m["events"] += 1
        m["standouts"] += e["strength"] >= 2
        m["people"] += e["people"]
        m["terms"].update({t: c for t, c in e["terms"].items() if t not in PROCESS})
    spread = Counter(term for m in months.values() for term in m["terms"])     # in how many months a word turns up
    for m in months.values():
        # A month's words: used more than once in it, and in few other months.
        score = {t: c * math.log(1 + len(months) / spread[t]) for t, c in m["terms"].items() if c >= 2}
        m["words"] = [t for t, _ in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[:8]]
        m["people"] = [name for name, _ in m["people"].most_common(4)]
        del m["terms"]
    inside = {eid for c in chapters for eid in c["events"]}
    made = themes(result)
    return {"chapters": chapters, "themes": made, "months": [months[k] for k in sorted(months)],
            "linked": {"events": n, "in_chapters": len(inside), "in_themes": len({eid for t in made for eid in t["events"]}),
                       "ties": dict(Counter(kind for reasons in kept.values() for kind, _ in reasons))}}


def themes(result: dict, most: int = 40) -> list[dict]:
    """Subjects that keep coming back: every event whose title holds a word or a two-word phrase.

    A phrase needs two events, a single word three, and a word that is in a quarter of all titles
    is the storyline's own subject, not a theme of it. A word is dropped when phrases holding it
    cover most of its events ("Directory" beside "Active Directory"), and of two themes with nearly
    the same events the longer-named one stays."""
    episodes = sorted((e for e in result.get("episodes") or [] if e.get("start") and (e.get("owner") or {}).get("verdict") != "no"),
                      key=lambda e: (e["start"], e["id"]))
    n = len(episodes)
    shown: dict[str, Counter] = {}      # how each word is written in the titles, to name a theme the way they do
    heads = []
    for e in episodes:
        seq = []
        for raw in _WORD.findall(str(e.get("title") or "")):
            low = raw.lower()
            if low in STOP or _one(low) in PROCESS:
                continue
            seq.append(_one(low))
            shown.setdefault(_one(low), Counter())[raw[:-1] if _one(low) != low else raw] += 1
        heads.append(seq)
    single = Counter(t for seq in heads for t in set(seq))
    double = Counter(pair for seq in heads for pair in set(zip(seq, seq[1:])))
    found: dict[tuple, set[int]] = {pair: {i for i, seq in enumerate(heads) if pair in set(zip(seq, seq[1:]))}
                                    for pair, count in double.items() if count >= 2}
    for term, count in single.items():
        if 3 <= count <= max(5, 0.25 * n):
            members = {i for i, seq in enumerate(heads) if term in seq}
            inside = set().union(*(found[pair] for pair in found if term in pair and isinstance(pair, tuple))) if found else set()
            if len(members & inside) < 0.8 * len(members):
                found[(term,)] = members
    kept: list[tuple] = []
    for key in sorted(found, key=lambda k: (-len(k), -len(found[k]), k)):
        if not any(len(found[key] & found[other]) / len(found[key] | found[other]) >= 0.6 for other in kept):
            kept.append(key)
    kept.sort(key=lambda k: (-len(found[k]), k))
    name = lambda key: " ".join(shown[t].most_common(1)[0][0] for t in key)  # noqa: E731
    return [{"id": "th-" + hashlib.sha256(" ".join(key).encode()).hexdigest()[:10], "name": name(key), "words": list(key),
             "events": [episodes[i]["id"] for i in sorted(found[key])],
             "start": episodes[min(found[key])]["start"], "end": episodes[max(found[key])]["start"]}
            for key in kept[:most]]


def cached(home: Path, result: dict) -> dict:
    """outline() for a storyline in `home`, kept in links.json there until its events change."""
    key = hashlib.sha256(json.dumps(
        [VERSION, result.get("lens"), [[e["id"], e.get("start"), e.get("end"), e.get("strength"),
                                        (e.get("owner") or {}).get("verdict") == "no"] for e in result.get("episodes") or []]],
        sort_keys=True).encode()).hexdigest()[:24]
    path = home / "links.json"
    try:
        kept = json.loads(path.read_text())
        if kept.get("key") == key:
            return kept["outline"]
    except (OSError, ValueError, KeyError):
        pass
    by_date = {}
    if (result.get("lens") or "work") not in ("work", "tone") and (home / "days").is_dir():
        for day in sorted((home / "days").glob("*.json")):
            try:
                found = json.loads(day.read_text())
                by_date[found["date"]] = {"facts": found.get("facts")}
            except (OSError, ValueError, KeyError):
                continue
    made = outline(result, by_date)
    try:
        scratch = path.with_suffix(".tmp")
        scratch.write_text(json.dumps({"key": key, "outline": made}))
        scratch.replace(path)
    except OSError:
        pass        # a folder the app may not write: worked out again next time
    return made

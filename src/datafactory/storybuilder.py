"""Starting a storyline by answering a few questions.

The app asks what kind of story this is, who is in it, a question or two that
depend on the kind, and how far back to read. This module is that script: which
question comes next depends only on the answers so far, never on a model. The
answers become a storyline's settings, the same ones `factory story add` writes.

A kind is not a new engine. It chooses a lens (the reading rules), says in a
sentence what counts as an event (the storyline's "focus", which the model is
shown with every day it reads), and, for stories led by where the owner went,
lets days away from home count on their own.
"""

from __future__ import annotations

import re
from datetime import date as Date
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import cases, me
from .config import Config
from .normalize import normalize_handle

# What the owner picks from, in the order the cards appear.
KINDS: dict[str, dict] = {
    "work": {
        "name": "Work", "line": "Jobs you did for someone, dated and graded, ready to bill.", "lens": "work",
        "who": "Who was the work for?", "who_hint": "The client, their office, the people you dealt with.",
        "about": "What do you do for them?", "title": "Work for {names}",
        "about_example": "For example: I look after their office computers as a contractor.",
    },
    "life": {
        "name": "Life", "line": "Everything that happened between you and someone.", "lens": "life",
        "who": "Whose story with you is this?", "who_hint": "One person, or a few who belong together.",
        "about": "Who are they to you?", "title": "Life with {names}",
    },
    "travel": {
        "name": "Travel", "line": "Trips and days away: where you went, and who came along.", "lens": "life",
        "who": "Who did you travel with?", "who_hint": "Pick the people, or go by where you went alone.",
        "about": "Who are they to you?", "title": "Travels with {names}", "solo_title": "My travels",
        "solo": True, "away": True,
        "focus": "This storyline is about TRAVEL: trips, journeys, outings and days spent away from home, and the "
                 "planning of them.",
    },
    "relationships": {
        "name": "Relationships", "line": "Time together, and the conversations that mattered.", "lens": "life",
        "who": "Who is this about?", "who_hint": "The person, or the people, whose time with you this is.",
        "about": "Who are they to you?", "title": "{names} and me",
        "focus": "This storyline is about the RELATIONSHIP between the owner and these people.",
    },
    "health": {
        "name": "Health", "line": "Appointments, illness and recovery, as the records tell it.", "lens": "life",
        "who": "Who is part of it?", "who_hint": "A doctor's office, a clinic, the family you talk it over with.",
        "about": "Who are they to you?", "title": "Health, with {names}",
        "focus": "This storyline is about HEALTH and wellbeing: appointments, illness, injury, treatment, medication, "
                 "recovery, exercise, and how someone was feeling.",
    },
    "exploration": {
        "name": "Exploration", "line": "New places, days outdoors and first times.", "lens": "life",
        "who": "Who came along?", "who_hint": "Pick the people, or go by where you went alone.",
        "about": "Who are they to you?", "title": "Exploring with {names}", "solo_title": "Places I explored",
        "solo": True, "away": True,
        "focus": "This storyline is about EXPLORATION.",
    },
    "moments": {
        "name": "Moments", "line": "Conversations picked by how they felt: the good ones, or the hard ones.", "lens": "tone",
        "who": "Whose conversations?", "who_hint": "Everyone you talk to, or only some people.",
        "about": "Who are they to you?", "everyone": True,
        # (with everyone, with named people) for the feelings chosen: only bright ones, only hard ones, or both.
        "titles": {"bright": ("Every positive conversation", "Good moments with {names}"),
                   "hard": ("The hard conversations", "Hard moments with {names}"),
                   "mixed": ("Moments that mattered", "Moments with {names}")},
        "title": "Moments with {names}",
        "focus": "This storyline collects MOMENTS: conversations chosen for how they felt, not for what was done.",
    },
}

# The one question each kind adds. "one" takes a single answer, "many" at least one.
WANTS: dict[str, dict] = {
    "travel": {
        "ask": "What counts as a trip?", "pick": "one", "default": ["days"],
        "options": [
            ("nights", "Nights away", "Only trips with at least one night somewhere else.",
             "Only a trip with at least one night away from home counts; a day out is not an event here."),
            ("days", "Day trips too", "A long day out counts as much as a week away.",
             "A day trip counts as much as a longer journey."),
            ("any", "Every outing", "Near or far, as long as you went somewhere for it.",
             "Every outing counts, near or far, as long as the owner went somewhere for it."),
        ],
    },
    "relationships": {
        "ask": "What do you want to see most?", "pick": "many", "default": ["together", "talks", "help", "milestones", "hard"],
        "lead": "What counts here:", "tail": "Errands and logistics that say nothing about the relationship are not events here.",
        "options": [
            ("together", "Time together", "Visits, meals, evenings, days out.", "time spent together in person"),
            ("talks", "Conversations that mattered", "Good news, plans made, worries shared.",
             "conversations that mattered, such as good news, plans made or worries shared"),
            ("help", "Help, both ways", "What you did for each other.", "help given and help received"),
            ("milestones", "Celebrations", "Birthdays, milestones, gifts.", "celebrations, milestones and gifts"),
            ("hard", "Hard moments", "Disagreements, and making up.", "disagreements, hard conversations and making up"),
        ],
    },
    "health": {
        "ask": "Whose health?", "pick": "one", "default": ["both"],
        "options": [
            ("mine", "Mine", "Your own appointments, illness and recovery.", "Only the owner's own health counts."),
            ("theirs", "Theirs", "What these people went through.", "Only these people's health counts."),
            ("both", "Both", "Yours and theirs.", "The owner's health and these people's both count."),
        ],
    },
    "exploration": {
        "ask": "What are we looking for?", "pick": "many", "default": ["places", "outdoors", "nights", "firsts"],
        "lead": "What counts here:", "tail": "A routine trip to a familiar place is not an event here.",
        "options": [
            ("places", "New places", "Somewhere you had not been before.", "places visited for the first time"),
            ("outdoors", "Days outdoors", "Hikes, walks, water, mountains.", "hikes, walks and days outdoors"),
            ("nights", "Nights out", "Restaurants, music, shows.", "restaurants, concerts, shows and nights out"),
            ("firsts", "First times", "Anything tried for the first time.", "things tried for the first time"),
        ],
    },
    "moments": {
        "ask": "Which moments?", "pick": "many", "default": ["good", "warm", "fun"],
        "lead": "The feelings that count here:", "sep": "; ",
        "tail": "A conversation with any other feeling is not a moment here, however strong.",
        "options": [
            ("good", "Good news", "Wins, celebrations, things to look forward to.",
             "good news, celebration, pride in something achieved and plans to look forward to"),
            ("warm", "Warmth", "Thanks, praise, affection, comfort given.",
             "heartfelt thanks, praise, affection, and comfort or support given or received"),
            ("fun", "Laughter", "Jokes that landed, fun had together.", "laughter and fun had together"),
            ("hard", "The hard ones", "Arguments, worry, bad news, apologies.",
             "worry, bad news, disagreement, tension, and apologies or making up"),
        ],
    },
}

PERIODS = [("3m", "Last 3 months"), ("year", "Last 12 months"), ("ytd", "This year"), ("all", "Everything on record")]
LONG, VERY_LONG = 20 * 60, 2 * 3600      # seconds of reading from which the app says so plainly


class Problem(ValueError):
    """An answer that cannot be used, said in words the owner can act on."""


# ------------------------------------------------------------------- script --

def _text(value, most: int) -> str:
    return " ".join(str(value or "").split())[:most]


def _picked(kind: str, answers: dict) -> list[str]:
    """The options chosen for the kind's own question, or its default while it is unanswered."""
    want = WANTS.get(kind)
    if not want:
        return []
    known = [key for key, *_ in want["options"]]
    given = answers.get("want")
    given = [given] if isinstance(given, str) else given if isinstance(given, list) else []
    chosen = [key for key in known if key in given]
    if want["pick"] == "one":
        chosen = chosen[:1]
    return chosen or list(want["default"])


def focus(kind: str, answers: dict) -> str:
    """What the model is told counts as an event in this storyline. Built from fixed sentences."""
    base, want = KINDS[kind].get("focus", ""), WANTS.get(kind)
    if not want:
        return base
    said = {key: sentence for key, _, _, sentence in want["options"]}
    chosen = [said[key] for key in _picked(kind, answers)]
    if want["pick"] == "one":
        return f"{base} {chosen[0]}".strip()
    listed = (want["sep"].join(chosen) if want.get("sep")      # options that hold commas of their own
              else chosen[0] if len(chosen) == 1 else ", ".join(chosen[:-1]) + " and " + chosen[-1])
    return f"{base} {want['lead']} {listed}. {want['tail']}".strip()


def steps(answers: dict) -> list[dict]:
    """The questions for these answers, in order. Each says whether it has been answered."""
    kind = answers.get("kind") if answers.get("kind") in KINDS else None
    out = [{"key": "kind", "type": "kinds", "ask": "What kind of story are we building together?", "done": bool(kind)}]
    if not kind:
        return out
    spec, solo = KINDS[kind], bool(answers.get("solo")) and bool(KINDS[kind].get("solo"))
    everyone = bool(answers.get("everyone")) and bool(spec.get("everyone"))
    people = [p for p in answers.get("people") or [] if isinstance(p, dict) and p.get("id")]
    out.append({"key": "who", "type": "people", "ask": spec["who"], "hint": spec["who_hint"],
                "solo": bool(spec.get("solo")), "everyone": bool(spec.get("everyone")),
                "done": solo or everyone or bool(people)})
    if not (solo or everyone):      # nobody in particular to describe
        out.append({"key": "about", "type": "text", "ask": spec["about"], "optional": True,
                    "hint": "One plain sentence. It helps the reader tell a client from a cousin.",
                    "example": spec.get("about_example", "For example: my oldest friend; we met at school."),
                    "done": "about" in answers})
    want = WANTS.get(kind)
    if want:
        out.append({"key": "want", "type": "pick-" + want["pick"], "ask": want["ask"], "done": "want" in answers,
                    "chosen": _picked(kind, answers),
                    "options": [{"key": key, "label": label, "line": line} for key, label, line, _ in want["options"]]})
    if kind == "work":
        out.append({"key": "remembered", "type": "lines", "ask": "Are there jobs you already remember?", "optional": True,
                    "hint": "One per line, in your own words. Each one is looked for in the records.",
                    "done": "remembered" in answers})
    out.append({"key": "when", "type": "period", "ask": "How far back shall we read?", "done": bool(answers.get("period"))})
    out.append({"key": "title", "type": "name", "ask": "What shall we call it?", "done": bool(_text(answers.get("title"), 80))})
    return out


# ------------------------------------------------------------------ answers --

def _today(cfg: Config) -> Date:
    return datetime.now(ZoneInfo(cfg.timezone)).date()


def _months_ago(day: Date, months: int) -> Date:
    year, month = day.year, day.month - months
    while month < 1:
        year, month = year - 1, month + 12
    for last in (day.day, 30, 29, 28):
        try:
            return Date(year, month, last)
        except ValueError:
            continue
    return day


def _date(value, name: str) -> str | None:
    if value in (None, ""):
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)):
            raise ValueError
        return Date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise Problem(f"The {name} date is not a date like 2026-03-31.") from None


def span(cfg: Config, answers: dict, period: str | None = None) -> tuple[str | None, str | None]:
    """(since, until) for a period: one of the fixed ones, or the owner's own two dates."""
    period, today = period or answers.get("period") or "year", _today(cfg)
    if period == "3m":
        return _months_ago(today, 3).isoformat(), None
    if period == "year":
        return _months_ago(today, 12).isoformat(), None
    if period == "ytd":
        return Date(today.year, 1, 1).isoformat(), None
    if period == "all":
        return None, None
    since, until = _date(answers.get("since"), "first"), _date(answers.get("until"), "last")
    if since and until and since > until:
        raise Problem("The first date is after the last one.")
    return since, until


def _people(con, cfg: Config, answers: dict) -> tuple[list[str], list[str], list[dict]]:
    """(names, handles, the people as the page shows them) for the ids the page sent. Names come from
    the warehouse, never from the request."""
    names, handles, shown = [], [], []
    mine = me.ids(con, cfg)
    for item in (answers.get("people") or [])[:24]:
        pid = str(item.get("id") or "") if isinstance(item, dict) else ""
        if pid in mine:
            continue    # the owner: in every story already
        if pid.startswith("h:"):
            handle = normalize_handle(pid[2:], cfg.region)
            if handle and handle not in handles:
                handles.append(handle)
                shown.append({"id": pid, "name": handle})
        elif pid:
            row = con.execute("SELECT display_name FROM core.person WHERE person_id = ?", [pid]).fetchone()
            if row and row[0] and row[0] not in names:
                names.append(row[0])
                shown.append({"id": pid, "name": row[0]})
    return names, handles, shown


YOU = "That is you. You are in every story already: choose who else it is about."


def _others(con, cfg: Config, answers: dict) -> tuple[dict, list[dict]]:
    """The answers with the owner taken out of the people, and the entries that were the owner."""
    mine = me.ids(con, cfg)
    people = [p for p in answers.get("people") or [] if isinstance(p, dict)]
    you = [{"id": str(p.get("id"))} for p in people if str(p.get("id") or "") in mine]
    if not you:
        return answers, []
    return {**answers, "people": [p for p in people if str(p.get("id") or "") not in mine]}, you


def _short(name: str) -> str:
    first = name.split()[0] if name.split() else name
    return first if len(first) >= 2 and first.isalpha() else name


def _title(kind: str, shown: list[dict], solo: bool, answers: dict | None = None) -> str:
    spec = KINDS[kind]
    if spec.get("titles"):      # named for the feelings chosen
        picked = set(_picked(kind, answers or {}))
        for_all, with_names = spec["titles"]["hard" if picked == {"hard"} else "mixed" if "hard" in picked else "bright"]
        if not shown:
            return for_all
        spec = {**spec, "title": with_names}
    elif solo or not shown:
        return spec.get("solo_title") or spec["name"]
    names = [_short(p["name"]) for p in shown]
    listed = names[0] if len(names) == 1 else f"{names[0]} and {names[1]}" if len(names) == 2 else \
        f"{names[0]}, {names[1]} and {len(names) - 2} more"
    return spec["title"].format(names=listed)


def slug(cfg: Config, title: str) -> str:
    """A storyline id from its title, not yet in use."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:32].strip("-") or "story"
    taken = set(cases.known(cfg))
    kept = cfg.home / "analysis" / "cases"
    if kept.is_dir():
        taken |= {p.name for p in kept.iterdir()}
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


def settings(cfg: Config, con, answers: dict) -> tuple[dict, list[dict]]:
    """A storyline's settings from the answers so far, and the people as the page shows them."""
    kind = answers.get("kind")
    if kind not in KINDS:
        raise Problem("Choose what kind of story this is.")
    spec = KINDS[kind]
    names, handles, shown = _people(con, cfg, answers)
    solo = bool(spec.get("solo")) and bool(answers.get("solo")) and not shown
    everyone = bool(spec.get("everyone")) and bool(answers.get("everyone")) and not shown
    since, until = span(cfg, answers)
    case = {"kind": kind, "lens": spec["lens"],
            "title": _text(answers.get("title"), 80) or _title(kind, shown, solo, answers)}
    for key, value in (("names", names), ("handles", handles), ("solo", solo), ("everyone", everyone),
                       ("away_days", bool(spec.get("away"))), ("focus", focus(kind, answers)),
                       ("about", "" if solo or everyone else _text(answers.get("about"), 600)),
                       ("since", since), ("until", until)):
        if value:
            case[key] = value
    if kind == "work":
        lines = answers.get("remembered")
        lines = lines.splitlines() if isinstance(lines, str) else lines if isinstance(lines, list) else []
        remembered = [_text(line, 300) for line in lines[:40] if _text(line, 300)]
        if remembered:
            case["remembered"] = remembered
    if WANTS.get(kind):
        case["want"] = _picked(kind, answers)
    return case, shown


def _weight(seconds: float) -> int:
    return 2 if seconds >= VERY_LONG else 1 if seconds >= LONG else 0


def _sized(reading: dict) -> dict:
    return {**reading, "takes": cases.spell(reading["total_seconds"]), "at_least": cases.spell(reading["low_seconds"]),
            "at_most": cases.spell(reading["high_seconds"]), "weight": _weight(reading["total_seconds"])}


def draft(cfg: Config, answers: dict) -> dict:
    """Where the conversation stands: the questions, the next one to ask, and, once it is known who
    the story is about, how much reading each period would be. Nothing is saved and no model is asked."""
    answers = answers if isinstance(answers, dict) else {}
    standing = lambda asked: {"steps": asked, "next": next((s["key"] for s in asked if not s["done"]), None),  # noqa: E731
                              "ready": False}
    kind = answers.get("kind")
    if kind not in KINDS:
        return standing(steps(answers))
    con = cases._open(cfg)
    try:
        answers, you = _others(con, cfg, answers)
        out = {**standing(steps(answers)), "kind": {"key": kind, "name": KINDS[kind]["name"]}}
        if you:
            out["you"] = you
        try:
            case, shown = settings(cfg, con, {**answers, "period": answers.get("period") or "year"})
        except Problem as exc:
            return {**out, "problem": str(exc)}
        out.update(people=shown, solo=bool(case.get("solo")), everyone=bool(case.get("everyone")),
                   read_once=bool(cases.lens_of(case).get("single")), title=case["title"], focus=case.get("focus", ""),
                   since=case.get("since"), until=case.get("until"))
        if not (shown or case.get("solo") or case.get("everyone")):
            return out
        geo, periods, chosen = cases.Geo(con), [], answers.get("period")
        own = [("custom", "Your own dates")] if chosen == "custom" else []
        for key, label in PERIODS + own:
            since, until = span(cfg, answers, key)
            trial = {**case, "since": since, "until": until}
            trial = {k: v for k, v in trial.items() if v is not None}
            try:
                who = cases.people(con, cfg, trial)
            except SystemExit:
                return {**out, "problem": "None of the people chosen are in the records."}
            dates = cases.active_days(con, who, geo, since, until, bool(trial.get("away_days")))
            periods.append({"key": key, "label": label, **_sized(cases.reading(cfg, "", trial, dates, since, until))})
        out["periods"] = periods
        out["estimate"] = next((p for p in periods if p["key"] == chosen), None)
    finally:
        con.close()
    out["ready"] = out["next"] is None and bool(out.get("estimate")) and out["estimate"]["active_days"] > 0
    out["id"] = slug(cfg, out["title"])
    return out


def create(cfg: Config, answers: dict) -> dict:
    """Save the storyline these answers describe. Returns its id and settings."""
    answers = answers if isinstance(answers, dict) else {}
    con = cases._open(cfg)
    try:
        answers, you = _others(con, cfg, answers)
        missing = next((s for s in steps(answers) if not s["done"] and not s.get("optional")
                        and s["key"] not in ("want", "title")), None)   # those two have an answer already: the default
        if missing and missing["key"] == "who" and you:
            raise Problem(YOU)
        if missing:
            raise Problem(f"One question is still open: {missing['ask']}")
        case, shown = settings(cfg, con, answers)
        if not (shown or case.get("solo") or case.get("everyone")):
            raise Problem("None of the people chosen are in the records.")
        try:
            who = cases.people(con, cfg, case)
        except SystemExit:
            raise Problem("None of the people chosen are in the records.") from None
        if not cases.active_days(con, who, cases.Geo(con), case.get("since"), case.get("until"), bool(case.get("away_days"))):
            raise Problem("No day in that period has anything to read. Choose a longer period.")
    finally:
        con.close()
    case_id = slug(cfg, case["title"])
    case["made_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cases.store(cfg, case_id, case, where="settings")
    return {"id": case_id, "case": case}


def cards() -> list[dict]:
    """The kinds, as the first question shows them."""
    return [{"key": key, "name": spec["name"], "line": spec["line"], "solo": bool(spec.get("solo")),
             "everyone": bool(spec.get("everyone"))}
            for key, spec in KINDS.items()]

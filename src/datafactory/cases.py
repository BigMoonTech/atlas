"""Cases: a dated, evidence-backed account of the work done for a set of people.

A case names some people and, optionally, the jobs the owner remembers doing
for them. The factory reads the records day by day with the model on this
machine, writes down what it finds with every statement tied to numbered
evidence lines, and grades how sure it is. Nothing here contacts another host.

Stages (each cached under <home>/analysis/cases/<id>/, so a rerun redoes only
what changed):

  people    the case's people, plus numbers that were passed along inside
            their conversations and then contacted directly
  days      one evidence bundle per active day: movements from the location
            history, messages, calls, voicemails, photos taken, numbered E1...
  findings  local model: which pieces of work does this one day show?
  episodes  local model: group findings into jobs spanning one or more days
  review    a second look (other models too, when configured) that tries to
            knock each episode down using only its cited evidence
  match     which episodes are the jobs the owner says they remember
  grade     a fixed rubric, not the model's own opinion of itself, turns the
            review and the hard facts into two separate statements: how likely
            it is that the work happened (in the estimative words of ICD 203),
            and how strong the evidence base is (A, B or C)

The owner can then confirm or reject an episode (`factory case confirm`); that
verdict outranks everything above and is kept across reruns.

The model proposes; the rubric decides how much to believe it. A statement
that cites an evidence line which does not exist counts against the episode.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import shutil
import time
from datetime import date as Date
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import duckdb

from . import links, localai, me, vcardout
from .config import Config
from .normalize import normalize_handle

VERSION = 1  # part of every cache key: raising it makes every day and review be read again. The reading
# rules below were sharpened on 2026-11-11 without raising it, on purpose: the owner wants the
# stories already written to stay as they are. Days not read before get the sharper rules.

CATEGORIES = [
    "computer setup", "computer repair", "network or router", "website incident",
    "website maintenance", "phone or remote support", "general onsite visit", "other IT work",
    "scheduling only", "payment or billing", "not work for the client",
]
STAGES = ["asked", "planned", "done_onsite", "done_remote", "handover", "followup", "payment", "contact"]
PLACES = ["client_site", "owners_home", "remote", "unknown"]
MODES = ["onsite", "at_home", "remote", "mixed", "unknown"]
DONE = {"done_onsite", "done_remote", "handover", "followup", "payment"}
# ICD 203 estimative language. The score behind it is a rubric, not a measured
# probability: it becomes one only once enough episodes have an owner's verdict.
LIKELIHOOD = [(95, "Almost certain"), (80, "Very likely"), (55, "Likely"), (45, "Roughly even chance"),
              (20, "Unlikely"), (5, "Very unlikely"), (0, "Almost no chance")]
HOME_KM = 0.3   # a stop this close to home is home
AWAY_KM = 8.0   # a stop at least this far from home can back up an onsite job
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
_VEHICLE = {"IN_PASSENGER_VEHICLE": "in a vehicle", "WALKING": "on foot", "MOTORCYCLING": "by motorcycle",
            "FLYING": "by plane", "CYCLING": "by bicycle", "IN_BUS": "by bus", "IN_TRAIN": "by train"}
_CALLS = {"in": "incoming call (they called me, answered)", "out": "outgoing call (I called them)",
          "missed": "missed call (they called, I did not answer)", "rejected": "call I declined",
          "blocked": "blocked call"}


# ------------------------------------------------------------------ storage --

ID = r"[a-z0-9][a-z0-9-]{0,40}"


def _story_file(cfg: Config, case_id: str) -> Path:
    return cfg.home / "settings" / "storylines" / f"{case_id}.json"


def known(cfg: Config) -> dict[str, dict]:
    """Every storyline's settings by id: those set up from a terminal (config.json) and those made in
    the app, which may not write config.json and keeps its own in settings/storylines/."""
    out = dict(cfg.data.get("cases") or {})
    kept = cfg.home / "settings" / "storylines"
    if kept.is_dir():
        for path in sorted(kept.glob("*.json")):
            case = _read(path)
            if isinstance(case, dict) and re.fullmatch(ID, path.stem):
                out.setdefault(path.stem, case)
    return out


def get(cfg: Config, case_id: str) -> dict:
    try:
        return known(cfg)[case_id]
    except KeyError:
        names = ", ".join(sorted(known(cfg))) or "none yet"
        raise SystemExit(f"There is no case '{case_id}' (known: {names}). Add it with `factory case add`.") from None


def store(cfg: Config, case_id: str, case: dict, where: str = "config") -> None:
    """Save a storyline's settings where it already lives; a new one goes to `where`
    ("config" for config.json, "settings" for the app's own folder)."""
    if not re.fullmatch(ID, case_id):
        raise ValueError("A storyline id is lower-case letters, digits and dashes.")
    path = _story_file(cfg, case_id)
    if not path.exists() and (case_id in (cfg.data.get("cases") or {}) or where == "config"):
        cfg.data.setdefault("cases", {})[case_id] = case
        cfg.save()
        return
    for part in (cfg.home / "settings", path.parent):
        part.mkdir(mode=0o700, exist_ok=True)
    _write(path, case)


def folder(cfg: Config, case_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", case_id):
        raise SystemExit("A case id is lower-case letters, digits and dashes, e.g. 'limo-it'.")
    path = cfg.home / "analysis" / "cases" / case_id
    for part in (cfg.home / "analysis", cfg.home / "analysis" / "cases", path, path / "days", path / "groups",
                 path / "reviews", path / "checks"):
        part.mkdir(exist_ok=True)
        os.chmod(part, 0o700)
    return path


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _write(path: Path, value: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=1, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


_MINUTES = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?))?\s*(?:minutes?|mins?)\b", re.I)


def tidy_hours(raw) -> dict:
    """An estimate of hours, cleaned up. A model sometimes puts minutes in the hours fields ("5 to 20" with
    a basis that says "5–20 minutes"): when both numbers are minute figures its own basis gives, they are
    turned into hours."""
    raw = raw if isinstance(raw, dict) else {}

    def number(value) -> float:
        try:
            return max(0.0, min(200.0, float(value)))
        except (TypeError, ValueError):
            return 0.0

    low, high, basis = number(raw.get("low")), number(raw.get("high")), str(raw.get("basis", ""))
    high = max(low, high)
    minutes = {float(n) for pair in _MINUTES.findall(basis) for n in pair if n}
    if high >= 1 and high in minutes and (low == 0 or low in minutes):
        low, high = round(low / 60, 2), round(high / 60, 2)
    return {"low": low, "high": high, "basis": basis}


def _key(*parts) -> str:
    return hashlib.sha256(json.dumps([VERSION, *parts], sort_keys=True, default=str).encode()).hexdigest()[:24]


def _open(cfg: Config):
    con = duckdb.connect(str(cfg.db_path), read_only=True)
    con.execute(f"SET TimeZone = '{cfg.timezone}'")
    return con


def load(cfg: Config, case_id: str) -> dict | None:
    """The finished account of a case with the owner's verdicts applied, or None before the first run.

    A verdict is stored with the findings its episode was made of. If a later
    run groups the findings differently, the verdict follows the episode that
    kept most of them, as long as that is more than half.
    """
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", case_id):
        return None
    home = cfg.home / "analysis" / "cases" / case_id
    result = _read(home / "episodes.json")
    if result:
        for episode in result.get("episodes") or []:
            if isinstance(episode, dict) and "hours" in episode:
                episode["hours"] = tidy_hours(episode["hours"])    # accounts written before minutes were caught
        _owned(cfg, case_id, result)
        result.update(links.cached(home, result))     # chapters and months: worked out from the events, no model
    return result


def so_far(cfg: Config, case_id: str) -> dict | None:
    """A Moments storyline as far as its days have been read, put together from the days on disk: for
    looking at a long reading while it is still going. No model is asked and nothing is written. None for
    any other kind of storyline, whose events only exist once they have been grouped and reviewed."""
    case = known(cfg).get(case_id) if re.fullmatch(ID, case_id) else None
    home = cfg.home / "analysis" / "cases" / case_id
    if not case or not lens_of(case).get("single") or not (home / "days").is_dir():
        return None
    lens = lens_of(case)
    days = [d for d in (_read(path) for path in sorted((home / "days").glob("*.json")))
            if d and d.get("finding") and (not case.get("since") or d["date"] >= case["since"])
            and (not case.get("until") or d["date"] <= case["until"])]
    if not days:
        return None
    by_date = {day["date"]: day for day in days}
    episodes = arrange(moments(days, lens), arrangement(cfg, case_id)["events"], by_date, lens)
    for episode in episodes:
        settle(episode, by_date)
        episode["confidence"] = grade_moment(episode)
        episode["movements"] = []
    result = {
        "id": case_id, "title": case.get("title") or case_id, "about": case.get("about", ""), "lens": lens["name"],
        "kind": case.get("kind") or lens["name"], "everyone": bool(case.get("everyone")), "read_once": True,
        "partial": True, "live": True, "since": case.get("since"), "until": case.get("until"), "people": [],
        "introduced": [], "days_read": len(days), "days_total": len(days),
        "findings": sum(len(day["finding"]["events"]) for day in days), "stats": [], "remembered": [],
        "location_coverage": {}, "episodes": episodes, "second_reading": _second_tally(episodes),
    }
    _owned(cfg, case_id, result)
    result.update(links.outline(result))
    return result


def _owned(cfg: Config, case_id: str, result: dict) -> dict:
    """Lay the owner's verdicts over a storyline's events."""
    if result:
        verdicts = _verdicts(cfg, case_id)
        by_id = {episode["id"]: episode for episode in result["episodes"]}
        for episode in result["episodes"]:
            episode["owner"] = verdicts.get(episode["id"])
        for episode_id, verdict in verdicts.items():
            wanted = set(verdict.get("findings") or [])
            if episode_id in by_id or not wanted:
                continue
            heir = max(result["episodes"], key=lambda e: len(wanted & set(e["findings"])), default=None)
            if heir and not heir["owner"] and len(wanted & set(heir["findings"])) * 2 > len(wanted):
                heir["owner"] = verdict
    return result


# ------------------------------------------------------------------- people --

def people(con, cfg: Config, case: dict) -> dict:
    """Who the case is about: handles of the named people, plus numbers that were
    passed along in their conversations and that the owner then called or texted."""
    if case.get("everyone"):
        # Every thread the owner has written in, except notes to themself. A thread they never answered
        # (codes, receipts, advertisements, a group they only read) is not a conversation of theirs.
        mine = sorted(me.handles(con, cfg))
        threads = [r[0] for r in con.execute(
            """SELECT c.conversation_key FROM core.conversation c
               WHERE EXISTS (SELECT 1 FROM core.message m WHERE m.conversation_key = c.conversation_key
                             AND m.direction = 'out' AND m.kind = 'message')
                 AND EXISTS (SELECT 1 FROM core.conversation_participant cp WHERE cp.conversation_key = c.conversation_key
                             AND cp.handle NOT IN (SELECT unnest(?)))
               ORDER BY 1""", [mine]).fetchall()]
        return {"handles": {}, "terms": {}, "introduced": {}, "conversations": threads, "everyone": True}
    named: dict[str, str] = {}
    terms: dict[str, list[str]] = {}
    for term in case.get("who") or []:
        for name, handles in vcardout.find(con, term):
            terms.setdefault(term, []).append(name)
            for handle in handles:
                named.setdefault(handle, name)
    for name in case.get("names") or []:      # chosen from the list in the app: the whole name, nothing looser
        for display, handles in con.execute(
            """SELECT p.display_name, list(DISTINCT ph.handle ORDER BY ph.handle)
               FROM core.person p JOIN core.person_handle ph USING (person_id)
               WHERE lower(p.display_name) = lower(?) GROUP BY p.person_id, p.display_name""",
            [name],
        ).fetchall():
            terms.setdefault(name, []).append(display)
            for handle in handles:
                named.setdefault(handle, display)
    for handle in case.get("handles") or []:
        normal = normalize_handle(handle, cfg.region)
        if normal:
            named.setdefault(normal, normal)
    # The owner is in every storyline already. Their own card, or their number on another phone, is not
    # one of "the people": naming it would only add what they sent to themselves.
    own = me.handles(con, cfg)
    yours = bool(own & set(named))
    named = {handle: name for handle, name in named.items() if handle not in own}
    if not named:
        if case.get("solo"):    # the owner's own story: read from where they went, with nobody else named
            return {"handles": {}, "terms": {}, "introduced": {}, "conversations": []}
        if yours:
            raise SystemExit("The only person named in this storyline is you. You are in every story already: "
                             "name who else it is about.")
        raise SystemExit("Nobody in the warehouse matches this case's people.")
    conversations = [r[0] for r in con.execute(
        "SELECT DISTINCT conversation_key FROM mart.conversation_party WHERE handle IN (SELECT unnest(?))",
        [list(named)],
    ).fetchall()]
    span, params = "", [conversations]
    if case.get("since"):
        span = " AND sent_at >= CAST(? AS TIMESTAMPTZ)"
        params.append(case["since"])
    passed: dict[str, tuple] = {}
    # A client hands the owner on to other people ("ask Robin at ..."), and that work belongs to the same
    # story. In a story about a person, a number they happened to share is somebody else's thread: not followed.
    follows = (case.get("lens") or "work") == "work"
    for body, sender, at in [] if not follows else con.execute(
        f"""SELECT body, sender_name, epoch(sent_at) FROM mart.message
            WHERE kind = 'message' AND body IS NOT NULL AND conversation_key IN (SELECT unnest(?))
              AND regexp_matches(body, '[0-9]{{3}}[^0-9]{{0,2}}[0-9]{{4}}'){span} ORDER BY sent_at""",
        params,
    ).fetchall():
        for match in _PHONE.finditer(body):
            handle = normalize_handle(match.group(), cfg.region)
            if handle and handle not in named and handle not in own:
                passed.setdefault(handle, (sender, at))
    introduced: dict[str, dict] = {}
    if passed:
        # "Passed along, then contacted": the first direct contact comes within 45 days of the number being shared.
        firsts = con.execute(
            """SELECT handle, epoch(min(t)) FROM (
                 SELECT handle, started_at AS t FROM mart.call WHERE handle IN (SELECT unnest(?))
                 UNION ALL
                 SELECT cp.handle, m.sent_at FROM mart.conversation_party cp
                 JOIN core.conversation c USING (conversation_key)
                 JOIN mart.message m USING (conversation_key)
                 WHERE c.kind = 'direct' AND cp.handle IN (SELECT unnest(?))
               ) GROUP BY handle""",
            [list(passed), list(passed)],
        ).fetchall()
        known = dict(con.execute(
            """SELECT ph.handle, p.display_name FROM core.person_handle ph JOIN core.person p USING (person_id)
               WHERE ph.handle IN (SELECT unnest(?))""",
            [list(passed)],
        ).fetchall())
        for handle, first in firsts:
            sender, shared = passed[handle]
            if shared - 86400 <= first <= shared + 45 * 86400:
                introduced[handle] = {"name": known.get(handle) or handle, "passed_along_by": sender}
        if introduced:
            conversations += [r[0] for r in con.execute(
                """SELECT DISTINCT cp.conversation_key FROM mart.conversation_party cp
                   JOIN core.conversation c USING (conversation_key)
                   WHERE c.kind = 'direct' AND cp.handle IN (SELECT unnest(?))""",
                [list(introduced)],
            ).fetchall() if r[0] not in conversations]
    handles = {**named, **{h: info["name"] for h, info in introduced.items()}}
    return {"handles": handles, "terms": terms, "introduced": introduced, "conversations": conversations}


# ----------------------------------------------------------------- location --

def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(a))


class Geo:
    """Home, and a stable number for every place the owner has stopped at, so the
    model can tell "the same place as last month" without seeing an address."""

    def __init__(self, con):
        self.con, self.tags, self.home = con, {}, None
        dwell: dict[tuple, float] = {}
        labelled: set[tuple] = set()
        try:
            visits = con.execute(
                """SELECT latitude, longitude, label, epoch(coalesce(ended_at, started_at) - started_at)
                   FROM core.location WHERE kind = 'visit' ORDER BY started_at"""
            ).fetchall()
        except duckdb.Error:  # a warehouse built before locations existed
            visits = []
        for lat, lon, label, seconds in visits:
            cell = (round(lat, 3), round(lon, 3))
            self.tags.setdefault(cell, len(self.tags) + 1)
            dwell[cell] = dwell.get(cell, 0.0) + (seconds or 0.0)
            if label == "HOME":
                labelled.add(cell)
        pool = labelled or set(dwell)
        if pool:
            self.home = max(pool, key=lambda cell: dwell[cell])

    def day(self, date: str) -> tuple[list[dict], dict]:
        """(evidence lines, hard facts) about the owner's movements on one day."""
        con, lines, stops = self.con, [], []
        start = "CAST(? AS TIMESTAMPTZ)"
        try:
            visits = con.execute(
                f"""SELECT strftime(greatest(started_at, {start}), '%H:%M'),
                           strftime(least(coalesce(ended_at, started_at), {start} + INTERVAL 1 DAY - INTERVAL 1 MINUTE), '%H:%M'),
                           latitude, longitude, label, city, region,
                           epoch(least(coalesce(ended_at, started_at), {start} + INTERVAL 1 DAY)
                                 - greatest(started_at, {start})) / 3600.0
                    FROM mart.location
                    WHERE kind = 'visit' AND started_at < {start} + INTERVAL 1 DAY
                      AND coalesce(ended_at, started_at) >= {start}
                    ORDER BY started_at""",
                [date] * 6,
            ).fetchall()
            moves = con.execute(
                f"""SELECT DISTINCT ON (started_at) strftime(started_at, '%H:%M'),
                           strftime(coalesce(ended_at, started_at), '%H:%M'), label,
                           TRY_CAST(json_extract_string(extra, '$.distance_m') AS DOUBLE)
                    FROM stg.location_obs
                    WHERE kind = 'move' AND started_at >= {start} AND started_at < {start} + INTERVAL 1 DAY
                    ORDER BY started_at""",
                [date] * 2,
            ).fetchall()
        except duckdb.Error:
            visits, moves = [], []
        merged: list[list] = []  # back-to-back stays at one place are one stay
        for begin, end, lat, lon, label, city, region, hours in visits:
            km = _km(*self.home, lat, lon) if self.home else None
            tag = -1 if km is not None and km < HOME_KM else self.tags.get((round(lat, 3), round(lon, 3)), 0)
            if merged and merged[-1][0] == tag:
                merged[-1][2] = end
                merged[-1][8] += hours
            else:
                merged.append([tag, begin, end, km, label, city, region, None, hours])
        for tag, begin, end, km, label, city, region, _, hours in merged:
            span = f"{begin}–{end}"
            if tag == -1:
                lines.append({"at": begin, "kind": "location", "text": f"[{span}] at home"})
                continue
            where = ", ".join(x for x in (city, region) if x) or "an unnamed area"
            text = f"[{span}] stayed {hours:.1f} h at place #{tag} near {where}"
            if km is not None:
                text += f", {km:.0f} km from home"
            if label == "WORK":
                text += " (Google Maps labels this the owner's regular workplace)"
            lines.append({"at": begin, "kind": "location", "text": text})
            stops.append({"tag": tag, "city": city, "region": region, "km": round(km, 1) if km is not None else None,
                          "hours": round(hours, 2), "from": begin, "to": end, "workplace": label == "WORK"})
        for begin, end, label, metres in moves:
            if (metres or 0) < 1500 and label != "FLYING" and len(moves) > 4:
                continue  # short hops only bury the trips that matter
            how = _VEHICLE.get(label or "", (label or "moving").replace("_", " ").lower())
            far = f" {metres / 1000:.0f} km" if metres and metres >= 1000 else ""
            lines.append({"at": begin, "kind": "location", "text": f"[{begin}–{end}] travelled{far} {how}"})
        coverage = "timeline" if visits or moves else "none"
        if coverage == "none":
            try:
                sparse = con.execute(
                    """SELECT strftime(first_at, '%H:%M'), strftime(last_at, '%H:%M'), city, region, kinds
                       FROM mart.day_place WHERE day = CAST(? AS DATE) AND city IS NOT NULL ORDER BY first_at""",
                    [date],
                ).fetchall()
            except duckdb.Error:
                sparse = []
            for begin, end, city, region, kinds in sparse:
                coverage = "sparse"
                source = "a photo taken there" if "photo" in str(kinds) else "a recorded position"
                lines.append({"at": begin, "kind": "location",
                              "text": f"[{begin}–{end}] {source} places the owner near {', '.join(x for x in (city, region) if x)}"})
        away = [s for s in stops if not s["workplace"]]
        facts = {
            "coverage": coverage,
            "far_km": max((s["km"] or 0.0 for s in stops), default=0.0),
            "away_h": round(sum(s["hours"] for s in stops), 2),
            "left": stops[0]["from"] if stops else None,
            "back": stops[-1]["to"] if stops else None,
            "stops": stops,
            "main": max(away, key=lambda s: s["hours"]) if away else None,
        }
        return lines, facts


def _movement_note(facts: dict) -> str:
    if facts["coverage"] == "none":
        return "no location history for this day"
    if facts["coverage"] == "sparse":
        return "only scattered location points for this day"
    if not facts["stops"]:
        return "location history shows no stop away from home"
    main = facts["main"]
    note = f"away from home {facts['away_h']:.1f} h in all, farthest {facts['far_km']:.0f} km"
    if main:
        note += f"; longest stop {main['hours']:.1f} h at place #{main['tag']} ({main['km'] or 0:.0f} km from home)"
    return note


# ------------------------------------------------------------------ bundles --

def active_days(con, who: dict, geo: Geo, since: str | None, until: str | None, away: bool = False) -> list[str]:
    """Days with any contact with the case's people, plus days spent well away
    from home within two days of such contact (a visit nobody texted about).

    `away` is for storylines about travel: every day spent well away from home counts,
    whether or not anybody was in touch, and a stay of several days counts on each of them."""
    span, params = "", []
    if since:
        span += " AND t >= CAST(? AS TIMESTAMPTZ)"
        params.append(since)
    if until:
        span += " AND t < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY"
        params.append(until)
    handles, conversations = list(who["handles"]), who["conversations"]
    contact = [r[0] for r in con.execute(
        f"""SELECT DISTINCT strftime(t, '%Y-%m-%d') FROM (
              SELECT sent_at AS t FROM mart.message
              WHERE kind = 'message' AND conversation_key IN (SELECT unnest(?))
              UNION ALL SELECT started_at FROM mart.call WHERE handle IN (SELECT unnest(?))
              UNION ALL SELECT received_at FROM mart.voicemail WHERE handle IN (SELECT unnest(?))
            ) WHERE TRUE {span} ORDER BY 1""",
        [conversations, handles, handles, *params],
    ).fetchall()] if handles or conversations else []
    days = set(contact)
    if who.get("everyone"):     # every day somebody wrote; where the phone was adds no day to that
        return sorted(days)
    if geo.home and (contact or away):
        near = {(Date.fromisoformat(d) + timedelta(days=k)).isoformat() for d in contact for k in (-2, -1, 1, 2)}
        try:
            trips = con.execute(
                """SELECT DISTINCT strftime(started_at, '%Y-%m-%d'), latitude, longitude,
                          strftime(coalesce(ended_at, started_at), '%Y-%m-%d') FROM core.location
                   WHERE kind = 'visit' AND coalesce(label, '') <> 'WORK'
                     AND epoch(coalesce(ended_at, started_at) - started_at) >= 1500"""
            ).fetchall()
        except duckdb.Error:
            trips = []
        for day, lat, lon, last in trips:
            if _km(*geo.home, lat, lon) < 25:
                continue
            if day in near:
                days.add(day)
            if away:
                first, nights = Date.fromisoformat(day), (Date.fromisoformat(last) - Date.fromisoformat(day)).days
                days.update((first + timedelta(days=k)).isoformat() for k in range(min(max(nights, 0), 60) + 1))
    return sorted(d for d in days if (not since or d >= since) and (not until or d <= until))


def bundle(con, who: dict, geo: Geo, date: str) -> dict:
    """Everything on record for one day, as numbered evidence lines."""
    handles, conversations = list(who["handles"]), who["conversations"]
    in_day = "{c} >= CAST(? AS TIMESTAMPTZ) AND {c} < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY"
    items, facts = geo.day(date)

    def cut(text: str | None, most: int = 1200) -> str:
        text = " ".join((text or "").split())
        return text if len(text) <= most else text[:most] + " […]"

    def message(at, conversation, sender, body, attachments) -> str:
        extra = f" [+{attachments} attachment{'s' if attachments != 1 else ''}]" if attachments else ""
        return f"[{at}] ({conversation}) {sender}: {cut(body) or '(no text)'}{extra}"

    for at, conversation, sender, body, n_att, mid, key in con.execute(
        f"""SELECT strftime(sent_at, '%H:%M'), conversation, sender_name, body, n_attachments, message_id,
                   conversation_key
            FROM mart.message WHERE kind = 'message' AND conversation_key IN (SELECT unnest(?))
              AND {in_day.format(c='sent_at')} ORDER BY sent_at, message_id""",
        [conversations, date, date],
    ).fetchall() if conversations else []:
        items.append({"at": at, "kind": "message", "text": message(at, conversation, sender, body, n_att),
                      "ref": mid, "conversation": key, "with": conversation, "from": sender})
    for at, direction, seconds, party, cid in con.execute(
        f"""SELECT strftime(started_at, '%H:%M'), direction, duration_s, party_name, call_id FROM mart.call
            WHERE handle IN (SELECT unnest(?)) AND {in_day.format(c='started_at')} ORDER BY started_at""",
        [handles, date, date],
    ).fetchall() if handles else []:
        length = f", {round((seconds or 0) / 60)} min" if (seconds or 0) >= 60 else f", {seconds or 0} s"
        items.append({"at": at, "kind": "call", "ref": cid, "with": party, "from": party,
                      "text": f"[{at}] {_CALLS.get(direction, direction + ' call')}{length}, with {party}"})
    everyone = bool(who.get("everyone"))     # then: anybody's voicemail that says something, and no call log
    for at, seconds, party, transcript, vid in con.execute(
        f"""SELECT strftime(received_at, '%H:%M'), duration_s, party_name, transcript, voicemail_id
            FROM mart.voicemail WHERE {"length(transcript) > 20" if everyone else "handle IN (SELECT unnest(?))"}
              AND {in_day.format(c='received_at')}
            ORDER BY received_at""",
        [date, date] if everyone else [handles, date, date],
    ).fetchall() if handles or everyone else []:
        said = f': "{cut(transcript, 800)}"' if transcript else " (no transcript)"
        items.append({"at": at, "kind": "voicemail", "ref": vid, "with": party, "from": party,
                      "text": f"[{at}] voicemail from {party}, {round(seconds or 0)} s{said}"})
    try:
        n, first, last = con.execute(
            f"""SELECT count(*), strftime(min(taken_at), '%H:%M'), strftime(max(taken_at), '%H:%M')
                FROM mart.photo WHERE {in_day.format(c='taken_at')}""",
            [date, date],
        ).fetchone()
    except duckdb.Error:
        n = 0
    if n:
        items.append({"at": first, "kind": "photos",
                      "text": f"[{first}–{last}] the owner took {n} photo{'s' if n != 1 else ''} or videos (content not examined)"})
    items.sort(key=lambda item: item["at"])
    for number, item in enumerate(items, 1):
        item["id"] = f"E{number}"

    def context(sql_op: str, order: str, limit: int, days: int, prefix: str) -> list[dict]:
        if not conversations:
            return []
        edge = "CAST(? AS TIMESTAMPTZ)" if sql_op == "<" else "CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY"
        bound = (f"sent_at < {edge} AND sent_at >= {edge} - INTERVAL {days} DAY" if sql_op == "<"
                 else f"sent_at >= {edge} AND sent_at < {edge} + INTERVAL {days} DAY")
        found = con.execute(
            f"""SELECT strftime(sent_at, '%Y-%m-%d %H:%M'), conversation, sender_name, body, n_attachments
                FROM mart.message WHERE kind = 'message' AND conversation_key IN (SELECT unnest(?)) AND {bound}
                ORDER BY sent_at {order}, message_id {order} LIMIT {limit}""",
            [conversations, date, date],
        ).fetchall()
        found = sorted(found, key=lambda row: row[0])
        return [{"id": f"{prefix}{i}", "kind": "context", "at": row[0],
                 "text": message(row[0], row[1], row[2], cut(row[3], 500), row[4])} for i, row in enumerate(found, 1)]

    return {"date": date, "facts": facts, "items": items,
            "before": context("<", "DESC", 10, 4, "B"), "after": context(">", "ASC", 6, 2, "A")}


def bundle_text(b: dict) -> str:
    weekday = Date.fromisoformat(b["date"]).strftime("%A")
    out = [f"DAY UNDER REVIEW: {weekday} {b['date']}", f"Movements in brief: {_movement_note(b['facts'])}.", ""]
    if b["before"]:
        out += ["EARLIER MESSAGES (context only, from the days before):", *(f"{i['id']} {i['text']}" for i in b["before"]), ""]
    out += ["RECORDS FOR THIS DAY, in time order:", *(f"{i['id']} {i['text']}" for i in b["items"])]
    if b["after"]:
        out += ["", "LATER MESSAGES (context only, from the days after):", *(f"{i['id']} {i['text']}" for i in b["after"])]
    return "\n".join(out)


# ------------------------------------------------------------------ prompts --

def _briefing(cfg: Config, case: dict, who: dict) -> str:
    """What the owner has told the factory: who these people are and how to read the records."""
    names = sorted(set(who["handles"].values()))
    parts = [f"The case: {case.get('title') or 'work done for a client'}.",
             "People in this case: " + ", ".join(names) + "."]
    if (case.get("lens") or "work") == "life":
        parts[0] = f"The storyline: {case.get('title') or 'the owner and these people'}."
        parts[1] = "People in this storyline: " + ", ".join(names) + "."
    if who.get("everyone"):
        parts[1] = ("People in this storyline: everyone the owner exchanges messages with. No one is singled out; "
                    "name the person in each moment as the lines name them.")
    elif not names:
        parts[1] = "This storyline is about the owner alone: no other person is named."
    for handle, info in who["introduced"].items():
        parts.append(f"{info['name']} is a number that {info['passed_along_by']} passed along in a case conversation.")
    if case.get("focus"):
        parts.append("What this storyline is for: " + case["focus"] + " Something that has no part in that is not an "
                     "event here, however true: leave it out.")
    if case.get("about"):
        parts.append("The owner says: " + case["about"])
    notes = localai.owner_notes(cfg)
    if notes:
        parts.append("The owner's standing notes (true; use them to read the records):\n" + "\n".join(f"- {n}" for n in notes))
    return "\n".join(parts)


FINDING_RULES = """You are a careful analyst working privately for the owner of these records, on the owner's own computer.
You are shown ONE day of the owner's records involving a client and the people around that client: where the owner's phone was, and the messages, calls and voicemails exchanged. Lines written by 'me' are the owner's.

Task: list each distinct piece of WORK that the owner did, agreed to do, was asked to do, handed back, or was paid for, FOR THE CLIENT, on the day under review.

Rules, in order of importance:
1. Use only the numbered lines. Never add a fact, a time, a place or a reason that no line shows.
2. Every event must cite the ids of the lines that support it. Context lines (B…, A…) may be cited as support, but report only what happened on the day under review.
3. Keep "observed" (what the cited lines literally show) separate from "inferred" (what you are assuming beyond them). If nothing is assumed, leave "inferred" empty.
4. A request is not the work. Use stage "asked" or "planned" until a line shows the work being done, handed back or acknowledged.
5. "done_onsite" needs a line showing the owner travelled to or was at the client's place; "done_remote" is work done from the owner's home or by phone or remote access.
6. Ordinary conversation, personal talk, jokes, and anything that is not work for the client is NOT an event. If the day shows no work, return an empty events list and say so in day_summary.
7. Confidence: "high" only when the lines state it plainly; "medium" when it is the natural reading; "low" when it is a guess.
8. Do not copy long passages of the messages; describe them.
9. Where the phone was is never work by itself. A trip or a stop is an event only when a message, call or voicemail with these people ties it to them. A day whose only records are location lines has no events: the owner has other work and a life of their own.
10. A call or a short exchange whose purpose no line shows is not work done. Report it once with stage "contact" and confidence "low", and say that the records do not show what it was about. Never use a "done" stage for it.
11. Work counts only if the OWNER did it, or agreed to do it, for the client. Advice, opinions or tips about something the other person is doing themself are not a job: leave them out unless the owner takes the task on.
12. Things the owner says about their own projects, tools, employer or other clients belong to the owner. Do not turn them into work for this client, and do not credit the client with them."""

def _finding_schema(categories: list[str], titled: bool = False) -> dict:
    schema = {
    "type": "object",
    "properties": {
        "day_summary": {"type": "string"},
        "work_related": {"type": "boolean"},
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "what": {"type": "string"},
                    "category": {"type": "string", "enum": categories},
                    "stage": {"type": "string", "enum": STAGES},
                    "where": {"type": "string", "enum": PLACES},
                    "start": {"type": "string"},
                    "end": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                    "observed": {"type": "string"},
                    "inferred": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["what", "category", "stage", "where", "evidence", "observed", "inferred", "confidence"],
            },
        },
    },
    "required": ["day_summary", "work_related", "events"],
    }
    if titled:      # a Moments storyline: the reader names each moment, since nothing later will
        event = schema["properties"]["events"]["items"]
        event["properties"] = {"title": {"type": "string"}, **event["properties"],
                               "strength": {"type": "string", "enum": STRENGTHS}}
        event["required"] = ["title", *event["required"], "strength"]
    return schema


FINDING_SCHEMA = _finding_schema(CATEGORIES)

EPISODE_RULES = """You are a careful analyst working privately for the owner of these records.
Below is a list of findings, one per line, each drawn from a single day of the owner's records about a client. Group them into EPISODES: one episode is one job, from the first request through the work to the handover or payment. An episode may span several days.

Rules:
1. Use only the findings listed. Refer to them by their ids (F…). Never invent a finding, a date or a detail.
2. Put a finding in at most one episode. Leave out findings that are only chatter.
3. Two visits for two different purposes are two episodes, even in the same week. One job that needed two visits is one episode.
4. "work_dates" are the dates on which work was actually performed (stages done_onsite / done_remote), not the dates it was discussed.
5. A request that never shows any work being done is still an episode (the owner may have done it without writing about it), but say so in the summary.
6. Work on two different machines, or for two different people, is two episodes even when it is the same kind of work in the same month. Name whose machine or which thing it was in the title.
7. Keep one job together: its request, the visit or remote session, and the follow-up or payment belong in one episode, in the order they happened. Do not attach a later, unrelated day to an earlier job because the category is the same.
8. "mode" is "onsite" when any of the work was done at the client's place, "mixed" when some was on site and some remote."""

def _episode_schema(categories: list[str]) -> dict:
    return {
    "type": "object",
    "properties": {
        "episodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "category": {"type": "string", "enum": categories},
                    "mode": {"type": "string", "enum": MODES},
                    "findings": {"type": "array", "items": {"type": "string"}},
                    "work_dates": {"type": "array", "items": {"type": "string"}},
                    "summary": {"type": "string"},
                },
                "required": ["title", "category", "mode", "findings", "work_dates", "summary"],
            },
        },
    },
    "required": ["episodes"],
    }


EPISODE_SCHEMA = _episode_schema(CATEGORIES)

REVIEW_RULES = """You are a skeptical reviewer working privately for the owner of these records. Another analyst claims the episode below happened. Your job is to test that claim against the evidence lines, and to write the account the owner could stand behind when billing for the work.

Rules:
1. Only the numbered evidence lines count. If a claim is not shown by a line, it is unsupported, however plausible.
2. Break the episode into its separate claims (what was done, for whom, on which date, where, how long) and give each a verdict with the ids that support it.
3. "did_work_happen": "yes" only if a line shows the work being done, handed back, thanked for or paid for; "probably" if it was arranged and nothing contradicts it; "unclear" if it was only asked about, or if all there is is a call or a trip with nothing saying what it was for; "no" if the lines point the other way. Answer "no" as well when the owner only gave advice about something the other person was doing themself, or when the lines are about the owner's own projects, employer or other clients rather than work for this client.
4. "story": four to eight plain sentences telling what happened in order. End every sentence that states a fact with the ids it rests on, in square brackets. Say "the records do not show…" where they do not.
5. "alternatives": other reasonable readings of the same lines (for example the trip was for something else, or the work was done on a different day).
6. "missing": what record would settle the open questions.
7. "hours": a low and a high estimate, in hours (15 minutes is 0.25), of time spent on the work itself, and what it is based on (a stay at a place, a span of messages). Use 0 and 0 when there is no basis.
8. A line that begins "The owner says:" is the owner's own statement, made later while checking this account. It is true. Cite it like any other line, and where a fact rests only on it, write "the owner says" in the story."""

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["supported", "partly", "unsupported"]},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["claim", "verdict", "evidence"],
            },
        },
        "did_work_happen": {"type": "string", "enum": ["yes", "probably", "unclear", "no"]},
        "work_dates": {"type": "array", "items": {"type": "string"}},
        "story": {"type": "string"},
        "alternatives": {"type": "array", "items": {"type": "string"}},
        "missing": {"type": "array", "items": {"type": "string"}},
        "hours": {
            "type": "object",
            "properties": {"low": {"type": "number"}, "high": {"type": "number"}, "basis": {"type": "string"}},
            "required": ["low", "high", "basis"],
        },
    },
    "required": ["claims", "did_work_happen", "work_dates", "story", "alternatives", "missing", "hours"],
}


# -------------------------------------------------------------------- lenses --
# A storyline is read through a lens. "work" is the original: jobs done for a client.
# "life" reads anything that happened with these people. Both use the same stages and the
# same rubric, so an event that happened in person is checked against location history
# in exactly the same way whether it was a repair or a birthday.

LIFE_CATEGORIES = [
    "get-together or visit", "trip or outing", "help given", "help received", "work or business",
    "plan or invitation", "money or purchase", "celebration or milestone", "health or wellbeing",
    "news shared", "disagreement or hard conversation", "other event", "nothing notable",
]

LIFE_FINDING_RULES = """You are a careful analyst working privately for the owner of these records, on the owner's own computer.
You are shown ONE day of the owner's records involving the people of one storyline: where the owner's phone was, and the messages, calls and voicemails exchanged. Lines written by 'me' are the owner's.

Task: list each distinct EVENT of the day under review: something that happened, was arranged, was asked for, or was handed over between the owner and these people. Meeting up, travelling, helping, being helped, working together, making a plan, money changing hands, a celebration, a health matter, important news, a falling-out or a making-up are all events.

How to fill the fields:
- "stage": "asked" for a request or an invitation that is not yet agreed; "planned" when it is arranged for later; "done_onsite" when it happened with the owner there in person, away from home; "done_remote" when it happened from the owner's home, by phone or online; "handover" when something was given, returned, dropped off or collected; "followup" when it was talked about afterwards; "payment" when money changed hands.
- "where": "client_site" means at the other person's place or somewhere out together; "owners_home" means at the owner's home; "remote" means by phone or online; "unknown" when no line says.

Rules, in order of importance:
1. Use only the numbered lines. Never add a fact, a time, a place or a reason that no line shows.
2. Every event must cite the ids of the lines that support it. Context lines (B…, A…) may be cited as support, but report only what happened on the day under review.
3. Keep "observed" (what the cited lines literally show) separate from "inferred" (what you are assuming beyond them). If nothing is assumed, leave "inferred" empty.
4. A plan is not the event. Use "asked" or "planned" until a line shows it happening or being talked about as having happened.
5. "done_onsite" needs a line showing the owner travelled or was there in person.
6. Greetings, small talk, jokes, memes and routine check-ins are NOT events. If the day shows nothing notable, return an empty events list and say so in day_summary.
7. Confidence: "high" only when the lines state it plainly; "medium" when it is the natural reading; "low" when it is a guess.
8. Do not copy long passages of the messages; describe them."""

LIFE_EPISODE_RULES = """You are a careful analyst working privately for the owner of these records.
Below is a list of findings, one per line, each drawn from a single day of the owner's records about the people of one storyline. Group them into EPISODES: one episode is one event in the owner's life with these people, from the first mention through the event itself to what was said afterwards. An episode may span several days.

Rules:
1. Use only the findings listed. Refer to them by their ids (F…). Never invent a finding, a date or a detail.
2. Put a finding in at most one episode. Leave out findings that are only chatter.
3. Two get-togethers for two different reasons are two episodes, even in the same week. One event that took two visits is one episode.
4. "work_dates" are the dates on which the event actually took place (stages done_onsite / done_remote), not the dates it was discussed.
5. Something planned that never shows happening is still an episode (it may have happened without anything being written), but say so in the summary.
6. "mode": "onsite" when the owner was there in person away from home; "at_home" when it happened at the owner's home; "remote" by phone or online; "mixed" or "unknown" otherwise."""

LIFE_REVIEW_RULES = """You are a skeptical reviewer working privately for the owner of these records. Another analyst claims the episode below happened. Your job is to test that claim against the evidence lines, and to write the account of it that the owner could rely on years from now.

Rules:
1. Only the numbered evidence lines count. If a claim is not shown by a line, it is unsupported, however plausible.
2. Break the episode into its separate claims (what happened, with whom, on which date, where, how long) and give each a verdict with the ids that support it.
3. "did_work_happen" means "did this event happen": "yes" only if a line shows it happening or being spoken of as having happened; "probably" if it was arranged and nothing contradicts it; "unclear" if it was only talked about as a possibility; "no" if the lines point the other way.
4. "story": four to eight plain sentences telling what happened in order, warmly but without embroidery. End every sentence that states a fact with the ids it rests on, in square brackets. Say "the records do not show…" where they do not.
5. "alternatives": other reasonable readings of the same lines.
6. "missing": what record would settle the open questions.
7. "hours": a low and a high estimate, in hours (15 minutes is 0.25), of how long the event itself lasted, and what that is based on (a stay at a place, a span of messages, a call's length). Use 0 and 0 when there is no basis.
8. A line that begins "The owner says:" is the owner's own statement, made later while checking this account. It is true. Cite it like any other line, and where a fact rests only on it, write "the owner says" in the story."""

LIFE_MATCH_RULES = """You are a careful analyst working privately for the owner of these records.
The owner remembers certain events (R1, R2, …). Separately, the records were read and a list of episodes (EP1, EP2, …) was written from them. Decide, for each remembered event, which episodes are that event.

Rules:
1. Match on substance: what happened, with whom, where, and roughly when. Wording will differ.
2. A remembered event can match several episodes if the records split it up, and can match none: the records may not cover it. Never force a match.
3. "fit": "strong" when the episode plainly describes that event; "partial" when it could be that event but a key detail is missing or different; "none" when nothing in the list is that event.
4. Say in "why" which details matched and which did not, in one or two sentences."""


# "tone" reads for how a conversation felt, not for what happened. Its storylines are Moments: every
# moment the reader finds is its own event, read once. Nothing is grouped and no second request checks
# it, so a year of everybody's conversations is one request per day; the rubric says so on every card.
TONE_CATEGORIES = [
    "good news or celebration", "thanks or praise", "affection or closeness", "laughter or fun",
    "support or comfort", "pride or achievement", "something to look forward to", "worry or bad news",
    "disagreement or tension", "apology or making up", "other moment", "nothing notable",
]
MOMENTS_A_DAY = 8        # on an ordinary day; a very busy one (a birthday, a holiday) is allowed up to twice that
STRENGTHS = ["nice", "high point", "milestone"]
STITCH_HOURS = 6         # the same thread picked up again within this long is still the same conversation


def most_moments(b: dict) -> int:
    """How many moments the reader may list for one day: more when the day itself is larger."""
    said = sum(1 for item in b["items"] if item["kind"] in ("message", "voicemail"))
    return max(MOMENTS_A_DAY, min(2 * MOMENTS_A_DAY, said // 15))

TONE_FINDING_RULES = """You are a careful reader working privately for the owner of these records, on the owner's own computer.
You are shown ONE day of the owner's messages and voicemails with the people of one storyline. Lines written by 'me' are the owner's.

Task: list each MOMENT of the day under review whose feeling is one this storyline collects. The briefing below says which feelings count; a moment with any other feeling is not listed, however strong. A moment is one stretch of one conversation, a few lines to a few dozen, where the feeling is plain from the words.

How to fill the fields:
- "title": five to nine words naming the moment the way the owner would say it, with the other person's name. Write "me" and "my" for the owner, never "the owner".
- "what": one or two sentences: who said what kind of thing to whom, and what it was about.
- "category": the feeling that fits best.
- "strength": "milestone" for something a person remembers for years (an engagement, a birth, a new job, a recovery, peace made after a long rift); "high point" for a conversation that stood out from the week around it (real good news, heartfelt thanks, a long warm exchange, a hard talk that mattered); "nice" for an exchange worth a line and no more. Most moments are "nice".
- "stage": always "done_remote". "where": always "remote".
- "start" and "end": the times of the first and the last line of the moment.
- "evidence": the ids of the lines that carry the feeling, the ones a person would point to. Not every line of the conversation.
- "observed": what the cited lines literally show. "inferred": anything you are assuming about the feeling beyond the words; leave it empty if nothing.

Rules, in order of importance:
1. Use only the numbered lines. Never add a fact, a name or a reason that no line shows.
2. The feeling must be in the words. Do not guess it from the topic: a message about a birthday is warm only if it is written warmly.
3. Routine politeness is not a moment: a bare "thanks", "ok great", "lol", a thumbs-up, a sign-off said out of habit, a greeting sent to everyone at once.
4. Automated messages are never moments, whatever their wording: codes, receipts, reminders, delivery notices, advertisements, prize announcements.
5. Teasing and irony count only when the lines around them make the feeling plain. If a moment could be read either way, set confidence "low" and say why in "inferred".
6. One conversation is one moment. Two different conversations on the same day are two moments. A conversation that changes feeling (an argument, then making up) is one moment, named for how it ended.
7. List no more moments than the request allows. If there are more, keep the ones that stand out most.
8. Confidence: "high" when the words state the feeling plainly; "medium" when it is the natural reading; "low" when it is a guess.
9. If the day has no such moment, return an empty events list and say so in day_summary.
10. Do not copy long passages of the messages; describe them."""


def lens_of(case: dict) -> dict:
    """The reading rules for a storyline. Storylines made before lenses existed are work storylines."""
    if case.get("lens") == "tone":
        return {"name": "tone", "categories": TONE_CATEGORIES, "skip": "nothing notable", "other": "other moment",
                "find": TONE_FINDING_RULES, "group": LIFE_EPISODE_RULES, "review": LIFE_REVIEW_RULES,
                "match": LIFE_MATCH_RULES, "ask": "List the moments of the day under review.",
                "single": True}
    if (case.get("lens") or "work") == "life":
        return {"name": "life", "categories": LIFE_CATEGORIES, "skip": "nothing notable", "other": "other event",
                "find": LIFE_FINDING_RULES, "group": LIFE_EPISODE_RULES, "review": LIFE_REVIEW_RULES,
                "match": LIFE_MATCH_RULES, "ask": "List the events of the day under review."}
    return {"name": "work", "categories": CATEGORIES, "skip": "not work for the client", "other": "other IT work",
            "find": FINDING_RULES, "group": EPISODE_RULES, "review": REVIEW_RULES, "match": MATCH_RULES,
            "ask": "List the work events for the day under review."}


# ------------------------------------------------------------------- stages --

def find(cfg: Config, briefing: str, b: dict, lens: dict | None = None, **model) -> dict:
    """Stage 'findings': what one day shows. Evidence ids the model made up are dropped.
    `model` is passed to the model call (`endpoint`, `usage`), for testing another model."""
    lens = lens or lens_of({})
    most = most_moments(b) if lens.get("single") else None
    found = localai.chat_json(
        cfg,
        [{"role": "system", "content": lens["find"] + "\n\n" + briefing},
         {"role": "user", "content": bundle_text(b) + "\n\n" + lens["ask"] + (f" List at most {most}." if most else "")}],
        _finding_schema(lens["categories"], bool(lens.get("single"))),
        max_tokens=2500 if not most else 3500 if most <= MOMENTS_A_DAY else 6000, **model,
    )
    known = {i["id"] for i in (*b["items"], *b["before"], *b["after"])}
    events, invented = [], 0
    for event in found.get("events") or []:
        if not isinstance(event, dict) or event.get("category") not in lens["categories"]:
            continue
        named = [m.upper() for text in event.get("evidence") or [] for m in re.findall(r"\b[EBA]\d+\b", str(text), re.I)]
        cited = [e for e in dict.fromkeys(named) if e in known]
        event["made_up_ids"] = len(set(named)) - len(cited)
        invented += event["made_up_ids"]
        if not cited or event["category"] == lens["skip"]:
            continue
        if lens.get("single"):     # a moment is the conversation itself: it took place, in the records
            event = {**event, "stage": "done_remote", "where": "remote"}
        events.append({  # only the fields the later stages rely on, each with a safe value
            **({"title": " ".join(str(event.get("title", "")).split())[:120],
                "strength": event.get("strength") if event.get("strength") in STRENGTHS else "nice"} if lens.get("single") else {}),
            "what": str(event.get("what", ""))[:300], "category": event["category"],
            "stage": event.get("stage") if event.get("stage") in STAGES else "asked",
            "where": event.get("where") if event.get("where") in PLACES else "unknown",
            "start": str(event.get("start", ""))[:5], "end": str(event.get("end", ""))[:5],
            "evidence": cited, "made_up_ids": event["made_up_ids"],
            "observed": str(event.get("observed", "")), "inferred": str(event.get("inferred", "")),
            "confidence": event.get("confidence") if event.get("confidence") in ("high", "medium", "low") else "low",
        })
    events = events[:most] if most else events
    return {"day_summary": str(found.get("day_summary", "")), "work_related": bool(events), "events": events,
            "made_up_ids": invented}


def _finding_lines(days: list[dict]) -> tuple[list[str], dict]:
    lines, index = [], {}
    for day in days:
        weekday = Date.fromisoformat(day["date"]).strftime("%a")
        for n, event in enumerate(day["finding"]["events"], 1):
            fid = f"F{day['date']}.{n}"
            index[fid] = (day, event)
            lines.append(
                f"{fid} | {weekday} {day['date']} | {event['category']} | {event['stage']} | {event['where']} | "
                f"{event['confidence']} | {event['what']} | movements: {_movement_note(day['facts'])}"
            )
    return lines, index


def _windows(dates: list[str], most: int = 60) -> list[tuple[int, int]]:
    """Cut a dated, ordered list into runs of at most `most`, at the longest quiet gaps:
    a job rarely spans a long silence, so that is where a cut does least harm."""
    def cut(lo: int, hi: int) -> list[tuple[int, int]]:
        if hi - lo <= most:
            return [(lo, hi)]
        edge = max(1, (hi - lo) // 5)
        at = max(range(lo + edge, hi - edge + 1),
                 key=lambda i: (Date.fromisoformat(dates[i]) - Date.fromisoformat(dates[i - 1])).days)
        return cut(lo, at) + cut(at, hi)
    return cut(0, len(dates)) if dates else []


def group(cfg: Config, briefing: str, case: dict, days: list[dict], workers: int = 1,
          home: Path | None = None) -> list[dict]:
    """Stage 'episodes': findings grouped into jobs. Long histories are read a stretch at a time."""
    lens = lens_of(case)
    lines, index = _finding_lines(days)
    if not lines:
        return []
    model = localai.model_name(cfg)

    def read(span: tuple[int, int]) -> list[dict]:
        part = lines[span[0]:span[1]]
        path = home / "groups" / f"{_key('group', model, briefing, part)}.json" if home else None
        cached = _read(path) if path else None
        if not cached:
            found = localai.chat_json(
                cfg,
                [{"role": "system", "content": lens["group"] + "\n\n" + briefing},
                 {"role": "user", "content": "Findings, oldest first:\n" + "\n".join(part)
                                             + "\n\nGroup them into episodes."}],
                _episode_schema(lens["categories"]), max_tokens=9000, think="low",
            )
            cached = {"episodes": [e for e in found.get("episodes") or [] if isinstance(e, dict)]}
            if path:
                _write(path, cached)
        return cached["episodes"]

    spans = _windows([index[line.split(" | ", 1)[0]][0]["date"] for line in lines])
    episodes = [e for part in _each(workers, spans, read) for e in part]
    out, used = [], set()
    for episode in episodes:
        ids = [f for f in dict.fromkeys(episode.get("findings") or []) if f in index and f not in used]
        if not ids:
            continue
        used.update(ids)
        dates = sorted({index[f][0]["date"] for f in ids})
        worked = sorted({index[f][0]["date"] for f in ids if index[f][1]["stage"] in ("done_onsite", "done_remote")})
        claimed = sorted({d for d in episode.get("work_dates") or [] if d in dates})
        out.append({
            "id": "ep-" + _key(sorted(ids))[:10],
            "title": str(episode.get("title", ""))[:160],
            "category": episode.get("category") if episode.get("category") in lens["categories"] else lens["other"],
            "mode": episode.get("mode") if episode.get("mode") in MODES else "unknown",
            "summary": str(episode.get("summary", "")),
            "findings": ids, "start": dates[0], "end": dates[-1],
            "work_dates": claimed or worked, "remembered": None,
        })
    return sorted(out, key=lambda e: (e["start"], e["id"]))


_SURE = {"high": 3, "medium": 2, "low": 1}


def _second_tally(episodes: list[dict]) -> dict:
    """How the second readings came out, and separately for the ones picked at random among the moments the
    first reader called plain: that share is the measure of how far "plainly stated" holds in this storyline."""
    seen = [e["second"] for e in episodes if e.get("second")]
    tally = lambda rows: {"checked": len(rows), **{k: sum(1 for r in rows if r["holds"] == k) for k in ("yes", "partly", "no")}}  # noqa: E731
    return {"moments": len(episodes), **tally(seen), "sample": tally([r for r in seen if r.get("because") == "sample"])}


def moments(days: list[dict], lens: dict) -> list[dict]:
    """The events of a Moments storyline, put together without a model.

    Each finding is an event, except that findings which are one conversation going on are one event:
    the same thread, with no more than STITCH_HOURS between the last line one cites and the first line
    the next cites. That joins what the reader split within a day and what midnight split between days."""
    found = []
    for day in days:
        items = {item["id"]: item for item in day["items"]}
        for n, event in enumerate(day["finding"]["events"], 1):
            lines = [items[e] for e in event["evidence"] if e in items and items[e]["kind"] in ("message", "voicemail")]
            times = sorted(datetime.fromisoformat(f"{day['date']}T{line['at']}") for line in lines
                           if re.fullmatch(r"\d\d:\d\d", str(line.get("at") or "")))
            found.append({"fid": f"F{day['date']}.{n}", "date": day["date"], "event": event,
                          "threads": {line["conversation"] for line in lines if line.get("conversation")},
                          "first": times[0] if times else None, "last": times[-1] if times else None})
    found.sort(key=lambda f: (f["first"] or datetime.fromisoformat(f["date"]), f["fid"]))
    runs: list[dict] = []
    for f in found:
        near = next((r for r in reversed(runs[-40:]) if f["first"] and r["last"] and r["threads"] & f["threads"]
                     and f["first"] - r["last"] <= timedelta(hours=STITCH_HOURS)), None)
        if near:
            near["parts"].append(f)
            near["threads"] |= f["threads"]
            near["last"] = max(near["last"], f["last"])
        else:
            runs.append({"parts": [f], "threads": set(f["threads"]), "last": f["last"]})
    out = []
    for run in runs:
        parts = sorted(run["parts"], key=lambda f: f["fid"])
        lead = max(parts, key=lambda f: (STRENGTHS.index(f["event"].get("strength", "nice")),
                                         _SURE.get(f["event"].get("confidence"), 1), len(f["event"]["evidence"])))["event"]
        dates = sorted({f["date"] for f in parts})
        out.append({
            "id": "ep-" + _key(sorted(f["fid"] for f in parts))[:10], "title": lead.get("title") or lead["what"][:160],
            "category": lead["category"] if lead["category"] in lens["categories"] else lens["other"],
            "mode": "remote", "summary": " ".join(dict.fromkeys(f["event"]["what"] for f in parts)),
            "findings": [f["fid"] for f in parts], "start": dates[0], "end": dates[-1], "work_dates": dates,
            "remembered": None,
        })
    return sorted(out, key=lambda e: (e["start"], e["id"]))


def settle(episode: dict, by_date: dict) -> None:
    """Fill in a moment's account from what the reader wrote when it found it. There is no review to draw on."""
    parts = [event for event in (_finding(fid, by_date) for fid in episode["findings"]) if event]
    best = max((event.get("confidence") or "low" for event in parts), key=lambda c: _SURE.get(c, 1), default="low")
    episode["evidence"] = _evidence(episode, by_date, places=False)
    episode["reviews"] = []
    episode["story"] = " ".join(dict.fromkeys(x for event in parts for x in (event.get("what", ""), event.get("observed", "")) if x))
    # What the reader assumed beyond the words is another reading only where it said it was guessing.
    episode["alternatives"] = [event["inferred"] for event in parts
                               if (event.get("confidence") or "low") == "low" and event.get("inferred")]
    episode["missing"] = []
    episode["hours"] = {"low": 0, "high": 0, "basis": ""}
    episode["strength"] = max((event.get("strength") or "nice" for event in parts),
                              key=lambda x: STRENGTHS.index(x) if x in STRENGTHS else 0, default="nice")
    episode["read"] = {"confidence": best, "made_up_ids": sum(int(event.get("made_up_ids") or 0) for event in parts)}


# A second reading. Not of every moment: of each one the first reader was not sure of, of each milestone,
# and of one in eight of the rest, picked by the moment's id so the pick is the same every time. That
# sample is what says how far the first reader's "plainly stated" can be trusted in this storyline.
CHECK_RULES = """You are a second reader working privately for the owner of these records, on the owner's own computer. Another reader went through one day of the owner's conversations and said that one of them carries a certain feeling. You are shown that claim, the lines it pointed to (marked *), and the lines around them from the same conversation. Lines written by 'me' are the owner's.

Decide for yourself, from the words alone:
- "holds": "yes" if the lines plainly carry the feeling claimed; "partly" if it is there but weak, mixed, or mostly politeness or habit; "no" if it is not there, if the lines are automated or routine, or if they read the other way.
- "feeling": the feeling that fits these lines best, whatever was claimed.
- "why": one sentence saying what in the wording decided it. Describe; do not quote.

Do not give the first reader the benefit of the doubt: if you would not have picked this conversation out yourself, say "partly" or "no"."""

CHECK_SCHEMA = {
    "type": "object",
    "properties": {"holds": {"type": "string", "enum": ["yes", "partly", "no"]},
                   "feeling": {"type": "string", "enum": TONE_CATEGORIES}, "why": {"type": "string"}},
    "required": ["holds", "feeling", "why"],
}


def second_reading(episode: dict) -> str | None:
    """Why this moment gets a second reading ('unsure', 'milestone', 'sample'), or None when it does not."""
    if (episode.get("read") or {}).get("confidence") != "high":
        return "unsure"
    if episode.get("strength") == "milestone":
        return "milestone"
    return "sample" if int(hashlib.sha256(episode["id"].encode()).hexdigest(), 16) % 8 == 0 else None


def check_moment(cfg: Config, home: Path, model: str, by_date: dict, episode: dict, redo: bool = False) -> None:
    """Have a moment read a second time, by itself, with the lines around it (or reuse that reading)."""
    shown = []
    for fid in episode["findings"]:
        date, number = fid[1:].rsplit(".", 1)
        day = by_date[date]
        cited = set(day["finding"]["events"][int(number) - 1]["evidence"])
        threads = {item.get("conversation") for item in day["items"] if item["id"] in cited} - {None}
        talk = [item for item in day["items"] if item["kind"] in ("message", "voicemail")
                and (item.get("conversation") in threads or item["id"] in cited)]
        marks = [n for n, item in enumerate(talk) if item["id"] in cited]
        if marks:
            shown += [f"{'*' if item['id'] in cited else ' '} ({date}) {item['text']}"
                      for item in talk[max(0, marks[0] - 3):marks[-1] + 4]]
    claim = f"Claimed: {episode['title']}\nFeeling claimed: {episode['category']}\nThe first reader wrote: {episode['summary']}"
    path = home / "checks" / f"{_key('check', model, claim, shown)}.json"
    cached = None if redo else _read(path)
    if not cached:
        found = localai.chat_json(
            cfg, [{"role": "system", "content": CHECK_RULES},
                  {"role": "user", "content": f"{claim}\n\nThe conversation:\n" + "\n".join(shown) + "\n\nGive your reading."}],
            CHECK_SCHEMA, max_tokens=500,
        )
        cached = {"holds": found.get("holds") if found.get("holds") in ("yes", "partly", "no") else "partly",
                  "feeling": found.get("feeling") if found.get("feeling") in TONE_CATEGORIES else episode["category"],
                  "why": str(found.get("why", ""))[:300]}
        _write(path, cached)
    episode["second"] = {**cached, "because": second_reading(episode)}


def grade_moment(episode: dict) -> dict:
    """The rubric for a moment, which is a reading of tone and not a record of something done.

    likelihood      how sure it is that the conversation felt this way. It starts from how plainly the
                    reader said the words state it, and moves with how much of the conversation carries
                    it. A moment read once never ranks Almost certain: only the owner's own yes does that.
    evidence_grade  A at least four lines, with both sides speaking; B at least two lines; C a single line.
    """
    read = episode.get("read") or {}
    said = [line for line in episode["evidence"] if line["kind"] in SAID - {"owner"}]
    mine = sum(1 for line in said if line.get("from") == "me")
    both = bool(mine) and mine < len(said)
    score = {"high": 82, "medium": 62, "low": 38}.get(read.get("confidence"), 38)
    reasons = [{"high": "The reader found the feeling stated plainly in the words.",
                "medium": "The reader took this as the natural reading of the words.",
                "low": "The reader was guessing: the words could be read another way."}.get(read.get("confidence"),
               "The reader was guessing: the words could be read another way.")]
    gaps = []
    if both:
        score += 6
        reasons.append("Both of you show it in your own words.")
    if len(said) >= 4:
        score += 4
        reasons.append(f"{len(said)} lines of the conversation carry it.")
    elif len(said) <= 1:
        score -= 10
        reasons.append("It rests on a single line.")
    if read.get("confidence", "low") == "low":
        gaps.append("The reader could not tell this feeling from the words alone; what it assumed is listed as another reading.")
    if read.get("made_up_ids"):
        score -= min(15, 5 * read["made_up_ids"])
        reasons.append(f"The reader cited {read['made_up_ids']} line(s) that do not exist; treat this one with care.")
    second, ceiling = episode.get("second"), 90
    if second and second["holds"] == "yes":
        score, ceiling = score + 5, 94
        reasons.append("A second reading of the same lines agreed.")
    elif second and second["holds"] == "partly":
        score, ceiling = score - 10, 70
        reasons.append("A second reading found the feeling weaker or more mixed than the first.")
    elif second:
        ceiling = 30
        reasons.append("A second reading did not find this feeling in the words.")
    if score > ceiling:
        score = ceiling
        if not second:
            reasons.append("It was read once and not checked by a second reading, so it cannot rank Almost certain. "
                           "Your own yes or no settles it.")
        elif second["holds"] == "yes":
            reasons.append("Two readings agree; only your own yes ranks it Almost certain.")
    score = max(1, min(99, round(score)))
    return {
        "likelihood": next(word for floor, word in LIKELIHOOD if score >= floor), "score": score,
        "evidence_grade": "A" if len(said) >= 4 and both else "B" if len(said) >= 2 else "C",
        "kinds": sorted({line["kind"] for line in said}), "reasons": reasons, "gaps": gaps,
    }


def arrangement(cfg: Config, case_id: str) -> dict:
    """How the owner has rearranged the events of a storyline. Kept with the owner's settings."""
    return _read(cfg.home / "settings" / "arrangements" / f"{case_id}.json") or {"events": [], "applied": []}


def _finding(fid: str, by_date: dict) -> dict | None:
    try:
        date, number = fid[1:].rsplit(".", 1)
        return by_date[date]["finding"]["events"][int(number) - 1] if int(number) >= 1 else None
    except (KeyError, IndexError, ValueError):
        return None


def _shape(findings: list[str], by_date: dict, like: dict, lens: dict) -> dict:
    """An episode made of exactly these findings, described the way `like` describes it."""
    ids = sorted(dict.fromkeys(findings), key=lambda f: (f[1:].rsplit(".", 1)[0], int(f.rsplit(".", 1)[1])))
    dates = sorted({f[1:].rsplit(".", 1)[0] for f in ids})
    worked = sorted({f[1:].rsplit(".", 1)[0] for f in ids if _finding(f, by_date)["stage"] in ("done_onsite", "done_remote")})
    claimed = sorted({d for d in like.get("work_dates") or [] if d in dates})
    return {
        "id": "ep-" + _key(sorted(ids))[:10], "title": str(like.get("title", ""))[:160],
        "category": like.get("category") if like.get("category") in lens["categories"] else lens["other"],
        "mode": like.get("mode") if like.get("mode") in MODES else "unknown",
        "summary": str(like.get("summary", "")), "findings": ids, "start": dates[0], "end": dates[-1],
        "work_dates": claimed or worked, "remembered": like.get("remembered"),
    }


def arrange(episodes: list[dict], owner_events: list[dict], by_date: dict, lens: dict) -> list[dict]:
    """Lay the owner's arrangement over a grouping. Each owner event takes its findings out of whatever
    episodes held them; an episode left with none is gone, one left with some keeps its title."""
    out = [dict(e) for e in episodes]
    for spec in owner_events:
        wanted = [f for f in dict.fromkeys(spec.get("findings") or []) if _finding(f, by_date)]
        if not wanted:
            continue
        taken, kept = set(wanted), []
        for episode in out:
            rest = [f for f in episode["findings"] if f not in taken]
            if len(rest) == len(episode["findings"]):
                kept.append(episode)
            elif rest:
                kept.append({**_shape(rest, by_date, episode, lens),
                             **{k: episode[k] for k in ("arranged", "owner_says") if k in episode}})
        kept.append({**_shape(wanted, by_date, spec, lens), "arranged": True,
                     "owner_says": [str(x) for x in spec.get("owner_says") or [] if str(x).strip()]})
        out = kept
    return sorted(out, key=lambda e: (e["start"], e["id"]))


def _evidence(episode: dict, by_date: dict, places: bool = True) -> list[dict]:
    """The lines an episode rests on: everything its findings cited, plus that day's movements
    (`places`; left out for a moment, which is about what was said)."""
    lines, seen = [], set()
    for fid in episode["findings"]:
        date, number = fid[1:].rsplit(".", 1)
        day = by_date[date]
        event = day["finding"]["events"][int(number) - 1]
        every = {i["id"]: i for i in (*day["items"], *day["before"], *day["after"])}
        wanted = [*event["evidence"], *(i["id"] for i in day["items"] if places and i["kind"] == "location")]
        for eid in wanted:
            if (date, eid) in seen or eid not in every:
                continue
            seen.add((date, eid))
            item = every[eid]
            lines.append({"id": f"{date}/{eid}", "date": date, "kind": item["kind"], "text": item["text"],
                          "ref": item.get("ref"), "conversation": item.get("conversation"),
                          "with": item.get("with"), "from": item.get("from")})
    lines.sort(key=lambda line: (line["date"], line["kind"] == "context", line["text"][:8]))
    for n, said in enumerate(episode.get("owner_says") or [], 1):
        lines.append({"id": f"owner/{n}", "date": episode["end"], "kind": "owner", "text": "The owner says: " + said,
                      "ref": None, "conversation": None, "with": None})
    for number, line in enumerate(lines, 1):
        line["sid"] = f"S{number}"  # what a reviewer cites: short, and unique within the episode
    return lines


def review(cfg: Config, briefing: str, case: dict, episode: dict, evidence: list[dict],
           endpoint: dict | None = None) -> dict:
    """Stage 'review': try to knock the episode down using only its evidence."""
    shown = "\n".join(f"{line['sid']} ({line['date']}) {line['text']}" for line in evidence)
    claim = (f"Episode claimed: {episode['title']}\nCategory: {episode['category']}; how: {episode['mode']}; "
             f"dates discussed: {episode['start']} to {episode['end']}; "
             f"dates worked: {', '.join(episode['work_dates']) or 'not stated'}\n"
             f"Analyst's summary: {episode['summary']}")
    found = localai.chat_json(
        cfg,
        [{"role": "system", "content": lens_of(case)["review"] + "\n\n" + briefing},
         {"role": "user", "content": f"{claim}\n\nEvidence lines (cite them as S1, S2, …):\n{shown}\n\nReview the episode."}],
        REVIEW_SCHEMA, max_tokens=6000, think="low", endpoint=endpoint,
    )
    known = {line["sid"] for line in evidence}
    made_up, claims = 0, []
    for item in found.get("claims") or []:
        if not isinstance(item, dict):
            continue
        cited = list(dict.fromkeys(_sids(item.get("evidence") or [])))
        kept = [e for e in cited if e in known]
        made_up += len(cited) - len(kept)
        claims.append({"claim": str(item.get("claim", "")), "evidence": kept,
                       "verdict": item.get("verdict") if item.get("verdict") in ("supported", "partly") else "unsupported"})
    story = str(found.get("story", ""))
    made_up += sum(1 for e in set(_sids([story])) if e not in known)
    dates = {line["date"] for line in evidence}

    return {
        "claims": claims,
        "did_work_happen": found.get("did_work_happen") if found.get("did_work_happen") in _HAPPENED else "unclear",
        "work_dates": sorted({d for d in found.get("work_dates") or [] if d in dates}),
        "story": story,
        "alternatives": [str(x) for x in found.get("alternatives") or []][:6],
        "missing": [str(x) for x in found.get("missing") or []][:6],
        "hours": tidy_hours(found.get("hours")),
        "made_up_ids": made_up, "model": (endpoint or {}).get("model") or "main",
    }


def _sids(texts: list) -> list[str]:
    """Every S-number cited in a list of strings, however the model wrote it ('S3', '[S3, S4]', 's3')."""
    return [f"S{n}" for text in texts for n in re.findall(r"\bS(\d+)\b", str(text), re.I)]


MATCH_RULES = """You are a careful analyst working privately for the owner of these records.
The owner remembers doing certain jobs (R1, R2, …). Separately, the records were read and a list of episodes (EP1, EP2, …) was written from them. Decide, for each remembered job, which episodes are that job.

Rules:
1. Match on substance: what was done, for whom, where, and roughly when. Wording will differ.
2. A remembered job can match several episodes if the records split it up, and can match none: the records may not cover it. Never force a match.
3. "fit": "strong" when the episode plainly describes that job; "partial" when it could be that job but a key detail is missing or different; "none" when nothing in the list is that job.
4. Say in "why" which details matched and which did not, in one or two sentences."""

MATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "matches": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "remembered": {"type": "string"},
                    "episodes": {"type": "array", "items": {"type": "string"}},
                    "fit": {"type": "string", "enum": ["strong", "partial", "none"]},
                    "why": {"type": "string"},
                },
                "required": ["remembered", "episodes", "fit", "why"],
            },
        },
    },
    "required": ["matches"],
}


def match(cfg: Config, briefing: str, case: dict, episodes: list[dict]) -> list[dict]:
    """Stage 'match': tie the jobs the owner remembers to the episodes found."""
    remembered = case.get("remembered") or []
    out = [{"text": text, "episodes": [], "fit": "none", "why": ""} for text in remembered]
    if not remembered or not episodes:
        return out
    listing = "\n".join(
        f"EP{n} | {e['start']} to {e['end']} | worked: {', '.join(e['work_dates']) or 'no date stated'} | "
        f"{e['category']} | {e['mode']} | {e['title']} | {e.get('story') or e['summary']}"
        for n, e in enumerate(episodes, 1)
    )
    found = localai.chat_json(
        cfg,
        [{"role": "system", "content": lens_of(case)["match"] + "\n\n" + briefing},
         {"role": "user", "content": "Remembered jobs:\n" + "\n".join(f"R{i}: {t}" for i, t in enumerate(remembered, 1))
                                     + "\n\nEpisodes found in the records:\n" + listing
                                     + "\n\nGive one entry per remembered job."}],
        MATCH_SCHEMA, max_tokens=5000, think="low",
    )
    for item in found.get("matches") or []:
        slot = re.fullmatch(r"R(\d+)", str(item.get("remembered", "")).strip())
        if not slot or not 1 <= int(slot.group(1)) <= len(remembered) or item.get("fit") not in ("strong", "partial"):
            continue
        numbers = [int(m.group(1)) for m in (re.fullmatch(r"EP(\d+)", str(x).strip()) for x in item.get("episodes") or []) if m]
        ids = [episodes[n - 1]["id"] for n in numbers if 1 <= n <= len(episodes)]
        if ids:
            out[int(slot.group(1)) - 1].update({"episodes": ids, "fit": item["fit"], "why": str(item.get("why", ""))})
    return out


_HAPPENED = {"yes": 3, "probably": 2, "unclear": 1, "no": 0}


def _stage_of(fid: str, by_date: dict) -> str:
    date, number = fid[1:].rsplit(".", 1)
    return by_date[date]["finding"]["events"][int(number) - 1]["stage"]


SAID = {"message", "call", "voicemail", "owner"}   # lines in which somebody says or writes something


def _said(episode: dict) -> set[str]:
    return {line["kind"] for line in episode["evidence"]} & SAID


def repeat_places(episodes: list[dict], by_date: dict) -> dict:
    """How many in-person episodes each place appears in. Only episodes somebody said or wrote
    something about count: a place visited twice is not a client's place for that reason alone."""
    repeat: dict = {}
    for episode in episodes:
        if episode["mode"] in ("onsite", "mixed") and _said(episode):
            tags = {by_date[d]["facts"]["main"]["tag"] for d in episode["work_dates"]
                    if d in by_date and by_date[d]["facts"]["main"]}
            for tag in tags:
                repeat[tag] = repeat.get(tag, 0) + 1
    return repeat


def grade(episode: dict, reviews: list[dict], by_date: dict, repeat_places: dict, lens: str = "work",
          location_led: bool = False) -> dict:
    """Stage 'grade': a fixed rubric, in two parts that are kept apart.

    likelihood      how likely it is that the work (or, in a life storyline, the event)
                    happened as described
    evidence_grade  how strong the base is: A three or more kinds of record
                    agree across at least four lines, B at least two kinds,
                    C a single kind or very little

    Location history can back up what the records say; it never makes the claim. A
    reviewer's doubt, a call with nothing written about it, or nothing said at all each
    set a ceiling that nothing else lifts.

    `location_led` is for storylines about travel, where the claim is that the owner went
    somewhere: there a trip on record is the event itself, so a trip nobody wrote about is
    not held down for that. Who came along and why stay open questions.
    """
    if lens == "tone" and not reviews:     # a moment as first read; one the owner rearranged has a review
        return grade_moment(episode)
    it = "the work" if lens == "work" else "it"
    day = "the work date" if lens == "work" else "the day"     # the wording for a work storyline is unchanged
    reasons, gaps, ceilings = [], [], []
    verdicts = [_HAPPENED.get(r.get("did_work_happen"), 1) for r in reviews] or [1]
    worst = min(verdicts)
    score = float((5, 35, 50, 70)[worst])
    reasons.append({3: f"A record shows {it} being done, handed back or acknowledged.",
                    2: "It was arranged and nothing contradicts it, but no record shows it finished.",
                    1: "The records show it being discussed, not done.",
                    0: "The reviewer read the records as pointing the other way."}[worst])
    ceilings.append(((12, None), (44, None), (79, "No record shows it finished, so it cannot rank above Likely."),
                     (99, None))[worst])
    if not reviews:
        gaps.append("No review could be completed for this episode.")
    if len(set(verdicts)) > 1:
        score -= 5
        reasons.append("The reviewing models disagreed; the more doubtful reading was used.")
    claims = [c for r in reviews for c in r.get("claims") or []]
    if claims:
        held = sum({"supported": 1.0, "partly": 0.5}.get(c.get("verdict"), 0.0) for c in claims) / len(claims)
        score += 20 * (held - 0.5)
        reasons.append(f"{round(held * 100)}% of the separate claims are backed by a cited record.")
        if held < 0.5 and worst < 3:
            ceilings.append((44, "The reviewer could not back most of the claims with a record, so it cannot rank above Unlikely."))
    stages = {_stage_of(f, by_date) for f in episode["findings"]}
    if stages & DONE:
        score += 5
    else:
        score -= 5
        reasons.append("Only a contact with no stated purpose is on record." if stages == {"contact"}
                       else "Only a request or a plan is on record.")
    said = _said(episode)
    dates = episode["work_dates"] or [episode["start"]]
    facts = [by_date[d]["facts"] for d in dates if d in by_date]
    covered = [f for f in facts if f["coverage"] == "timeline"]
    trips = [f for f in covered if f["main"] and (f["main"]["km"] or 0) >= AWAY_KM and f["main"]["hours"] >= 0.4]
    went = location_led and bool(trips)      # a storyline about travel, and the trip is on record
    if not said and went:
        gaps.append("Nothing was said or written about this trip: where the phone was shows that it was made, "
                    "not who came along or what it was for.")
    elif not said:
        ceilings.append((12, "Nobody said or wrote anything about this: it rests on where the phone was, which shows "
                             "a trip or a stop but not what it was for."))
    elif said <= {"owner"}:
        pass  # the owner has spoken for it; their verdict, not this rubric, is what settles it
    elif said - {"owner"} == {"call"} and "owner" not in said and not went:
        ceilings.append((30, "Only a call is on record: contact with someone in this storyline, but nothing shows "
                             "what it was about or that anything was done."))
    location_agrees = False
    if episode["mode"] in ("onsite", "mixed"):
        if trips and (said or went):
            best = max(trips, key=lambda f: f["main"]["hours"])["main"]
            score += 15
            location_agrees = True
            reasons.append(f"Location history puts the owner {best['km']:.0f} km from home for "
                           f"{best['hours']:.1f} h on " + ("a work date." if lens == "work" else "the day."))
            if repeat_places.get(best["tag"], 0) >= 2:
                score += 3
                reasons.append(f"The same place appears in {repeat_places[best['tag']]} onsite jobs in this case." if lens == "work"
                               else f"The same place appears in {repeat_places[best['tag']]} events in this storyline.")
        elif trips:
            gaps.append("A trip is on record for the date, but no message or call ties it to these people.")
        elif covered:
            score -= 30
            reasons.append(f"Location history for {day} does not show a trip away from home.")
        else:
            gaps.append(f"There is no location history for {day}, so the visit itself is unconfirmed.")
    elif episode["mode"] in ("at_home", "remote") and covered:
        if not trips:
            score += 5
            location_agrees = True
            reasons.append("Location history shows the owner at or near home on the work date, as work done there would need."
                           if lens == "work" else "Location history shows the owner at or near home on the day, as this would need.")
    elif not covered:
        gaps.append("There is no location history for these dates.")
    made_up = sum(r.get("made_up_ids", 0) for r in reviews)
    if made_up:
        score -= min(15, 5 * made_up)
        reasons.append(f"A reviewer cited {made_up} evidence line(s) that do not exist; treat its account with care.")
    if not episode["work_dates"]:
        score -= 5
        gaps.append("No date of work is stated in the records; the dates shown are when it was discussed." if lens == "work"
                    else "The records do not say on which day this happened; the dates shown are when it was discussed.")
    ceiling, why = min(ceilings, key=lambda c: c[0])
    if score > ceiling:
        score = ceiling
        if why:
            reasons.append(why)
    score = max(1, min(99, round(score)))
    kinds = {line["kind"] for line in episode["evidence"]} - {"context", "location", "owner"}
    if location_agrees:
        kinds.add("location")
    n_lines = sum(1 for line in episode["evidence"]
                  if line["kind"] not in ("context", "owner") and (went or line["kind"] != "location"))
    evidence_grade = "A" if len(kinds) >= 3 and n_lines >= 4 else "B" if len(kinds) >= 2 and n_lines >= 2 else "C"
    return {
        "likelihood": next(word for floor, word in LIKELIHOOD if score >= floor), "score": score,
        "evidence_grade": evidence_grade, "kinds": sorted(kinds), "reasons": reasons, "gaps": gaps,
    }


def _keep(home: Path) -> str | None:
    """Before episodes.json is replaced, put the one being replaced in history/. Nothing there is ever deleted.
    Returns the name it was kept under."""
    current = home / "episodes.json"
    if not current.exists():
        return None
    (home / "history").mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    shutil.copy2(current, home / "history" / f"episodes-{stamp}.json")
    return f"episodes-{stamp}.json"


def regrade(cfg: Config, case_id: str) -> dict:
    """Apply the rubric again to the stories already written. No model is asked and no story,
    account or evidence changes: only the likelihood, its reasons and the evidence grade.
    Returns how many episodes moved from each likelihood word to each other one."""
    home = folder(cfg, case_id)
    result = _read(home / "episodes.json")
    if not result:
        raise KeyError(f"Storyline '{case_id}' has not been read yet.")
    by_date = {d["date"]: d for d in (_read(p) for p in sorted((home / "days").glob("*.json"))) if d}
    repeat = repeat_places(result["episodes"], by_date)
    moved: dict = {}
    for episode in result["episodes"]:
        before = episode["confidence"]["likelihood"]
        episode["confidence"] = grade(episode, episode["reviews"], by_date, repeat, result.get("lens") or "work",
                                      bool(result.get("location_led")))
        after = episode["confidence"]["likelihood"]
        if after != before:
            moved[(before, after)] = moved.get((before, after), 0) + 1
    _keep(home)
    _write(home / "episodes.json", result)
    return moved


def _stats(con, who: dict, days: list[dict], since: str | None, until: str | None = None) -> list[dict]:
    """Per named person: how much contact there was, and on how many days it was about work."""
    out = []
    for term, names in who["terms"].items():
        handles = [h for h, name in who["handles"].items() if name in names]
        span = ("AND t >= CAST(? AS TIMESTAMPTZ) " if since else "") + (
            "AND t < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY" if until else "")
        params = [handles, handles, handles] + ([since] if since else []) + ([until] if until else [])
        n_msg, n_call, n_days, n_sessions = con.execute(
            f"""WITH ev AS (
                  SELECT m.sent_at AS t, 'm' AS k FROM mart.message m
                  WHERE m.kind = 'message' AND m.conversation_key IN (
                        SELECT cp.conversation_key FROM mart.conversation_party cp
                        JOIN core.conversation c USING (conversation_key)
                        WHERE c.kind = 'direct' AND cp.handle IN (SELECT unnest(?)))
                  UNION ALL SELECT started_at, 'c' FROM mart.call WHERE handle IN (SELECT unnest(?))
                  UNION ALL SELECT received_at, 'c' FROM mart.voicemail WHERE handle IN (SELECT unnest(?))
                ), cut AS (SELECT * FROM ev WHERE TRUE {span}),
                gaps AS (SELECT t, k, lag(t) OVER (ORDER BY t) AS prev FROM cut)
                SELECT count(*) FILTER (WHERE k = 'm'), count(*) FILTER (WHERE k = 'c'),
                       count(DISTINCT strftime(t, '%Y-%m-%d')),
                       count(*) FILTER (WHERE prev IS NULL OR t - prev > INTERVAL 6 HOUR) FROM gaps""",
            params,
        ).fetchone()
        work_days = 0
        for day in days:
            cited = {e for event in day["finding"]["events"] for e in event["evidence"]}
            if any(i["id"] in cited and (i.get("with") in names or i.get("from") in names) for i in day["items"]):
                work_days += 1
        out.append({"who": term, "people": len(names), "messages": n_msg, "calls": n_call, "active_days": n_days,
                    "conversations": n_sessions, "work_days": work_days})
    return out


def _each(workers: int, items: list, work: Callable) -> list:
    """Run `work` over `items`, a few at a time: the model server batches requests."""
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(work, items))


def review_episode(cfg: Config, home: Path, case: dict, briefing: str, model: str, reviewers: list, by_date: dict,
                   episode: dict, redo: bool = False, say: Callable[[str], None] = lambda text: None) -> None:
    """Gather an episode's evidence, have it reviewed (or reuse the review on disk) and fill in its account."""
    episode["evidence"] = _evidence(episode, by_date)
    episode["reviews"] = []
    for endpoint in reviewers:
        key = _key("review", endpoint, model, briefing, episode["title"], episode["summary"],
                   episode["work_dates"], [line["id"] + line["text"] for line in episode["evidence"]])
        path = home / "reviews" / f"{key}.json"
        cached = None if redo else _read(path)
        if not cached:
            try:
                cached = review(cfg, briefing, case, episode, episode["evidence"], endpoint)
            except (localai.LocalAIError, KeyError, TypeError, ValueError) as exc:
                say(f"  a reviewer gave no usable answer for one job ({type(exc).__name__}).")
                continue
            _write(path, cached)
        episode["reviews"].append(cached)
    dated = sorted({d for r in episode["reviews"] for d in r.get("work_dates") or []})
    if dated and not episode["work_dates"]:
        episode["work_dates"] = dated
    first = episode["reviews"][0] if episode["reviews"] else {}
    episode["story"] = first.get("story", "")
    episode["alternatives"] = [a for r in episode["reviews"] for a in r.get("alternatives") or []]
    episode["missing"] = [m for r in episode["reviews"] for m in r.get("missing") or []]
    episode["hours"] = tidy_hours(first.get("hours"))


# Seconds of waiting per item at this machine's usual four requests at once, before anything has been
# measured here. Every run replaces them with what it measured (analysis/rates.json).
RATES = {"day": 9.0, "window": 100.0, "review": 38.0, "match": 60.0, "check": 9.0}
SECOND_SHARE = 0.25      # of a Moments storyline's moments, about this many get a second reading
EVENTS_PER_DAY = 0.5      # events found per active day, until a storyline of the same kind has shown its own
# Moments storylines read differently enough to keep their own pace: one request per day and nothing after
# it, and a day of everybody's conversations is several times one person's. Until one has been timed, a
# day is taken to cost this many times the usual day, and to hold this many moments.
# (Timed on this machine on 2026-11-12: about 16 s a day for everybody's conversations, two moments a day.)
PACES = {"moments": {"day": 1.0, "events": 0.6}, "moments-all": {"day": 1.8, "events": 2.0}}


def pace_of(case: dict) -> str | None:
    """Which of PACES a storyline reads at, or None for the usual one."""
    if not lens_of(case).get("single"):
        return None
    return "moments-all" if case.get("everyone") else "moments"


def rates(cfg: Config, pace: str | None = None) -> dict:
    """How long each kind of model request has taken here, per item, and with which model.
    `pace` names one of PACES: its own timing when it has one, else the usual day scaled by its factor."""
    measured = _read(cfg.home / "analysis" / "rates.json") or {}
    good = lambda found: {k: v for k, v in (found or {}).items() if k in RATES and isinstance(v, (int, float)) and v > 0}  # noqa: E731
    timed = good(measured)
    out = {**RATES, **timed, "model": measured.get("model") if timed else None, "measured": "day" in timed}
    if pace:
        own = good((measured.get("by") or {}).get(pace))
        out.update({"day": round(out["day"] * PACES[pace]["day"], 2), **own, "measured": "day" in own,
                    "model": measured.get("model") if own else None})
    return out


def _clock(cfg: Config, model: str, stage: str, items: int, seconds: float, pace: str | None = None) -> None:
    """Remember what a stage cost. Small stages say little, so only a real batch moves the figure."""
    if items < (1 if stage in ("window", "match") else 5) or seconds <= 0:
        return
    path = cfg.home / "analysis" / "rates.json"
    known = _read(path) or {}
    if known.get("model") != model:
        known = {"model": model}
    where = known.setdefault("by", {}).setdefault(pace, {}) if pace else known
    where[stage] = round(seconds / items, 2)
    known["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _write(path, known)


def estimate(cfg: Config, case_id: str, since: str | None = None, until: str | None = None,
             case: dict | None = None) -> dict:
    """How much reading a storyline over this period is, and about how long it will take. No model is
    asked: the days come from a count of the records, the pace from earlier runs on this machine.

    A longer period means more requests, never a larger one: each day is read on its own, events are
    grouped a stretch at a time and reviewed one by one, so no period can outgrow the model's context."""
    case = case or get(cfg, case_id)
    since, until = since or case.get("since"), until or case.get("until")
    con = _open(cfg)
    try:
        who, geo = people(con, cfg, case), Geo(con)
        dates = active_days(con, who, geo, since, until, bool(case.get("away_days")))
    finally:
        con.close()
    return reading(cfg, case_id, case, dates, since, until)


def reading(cfg: Config, case_id: str, case: dict, dates: list[str], since: str | None = None,
            until: str | None = None) -> dict:
    """What reading these days costs: the arithmetic of an estimate, once the days are counted.
    `case_id` may be empty for a storyline that does not exist yet."""
    home = cfg.home / "analysis" / "cases" / (case_id or "-")
    read = {p.stem for p in (home / "days").glob("*.json")} if (home / "days").is_dir() else set()
    todo = [d for d in dates if d not in read]
    result = _read(home / "episodes.json") or {}
    kind = pace_of(case)        # a Moments storyline: one request per day, and nothing after it
    per_day = ((len(result.get("episodes") or []) / result["days_read"]) if result.get("days_read")
               else PACES[kind]["events"] if kind else EVENTS_PER_DAY)
    events = round(len(dates) * per_day)
    findings = round(len(dates) * ((result.get("findings") or 0) / result["days_read"] if result.get("days_read") else 1.3))
    pace = rates(cfg, kind)
    windows = 0 if kind else max(1, math.ceil(findings / 60)) if dates else 0
    checks = round(events * SECOND_SHARE) if kind and todo else 0
    parts = {"days": len(todo) * pace["day"], "grouping": windows * pace["window"] if todo else 0.0,
             "reviews": checks * pace["check"] if kind else (events if todo else 0) * pace["review"],
             "matching": pace["match"] if todo and case.get("remembered") else 0.0}
    total = sum(parts.values())
    return {
        "id": case_id, "since": since, "until": until, "first_day": dates[0] if dates else None,
        "last_day": dates[-1] if dates else None, "active_days": len(dates), "already_read": len(dates) - len(todo),
        "to_read": len(todo), "events_expected": events, "seconds": {k: round(v) for k, v in parts.items()},
        "total_seconds": round(total), "low_seconds": round(total * 0.6), "high_seconds": round(total * 1.7),
        "measured": pace["measured"], "model": pace["model"],
        "requests": len(todo) + (checks if kind else windows + events if todo else 0), "second_readings": checks,
    }


def spell(seconds: float) -> str:
    """A length of time the way a person would say it."""
    if seconds < 90:
        return "about a minute" if seconds >= 20 else "a few seconds"
    if seconds < 3300:
        return f"about {round(seconds / 60 / 5) * 5 or 5} minutes" if seconds >= 600 else f"about {round(seconds / 60)} minutes"
    hours = seconds / 3600
    return f"about {hours:.1f} hours".replace(".0 hours", " hours").replace("about 1 hours", "about an hour")


class Stopped(Exception):
    """A run was asked to stop. Every day and review finished so far is kept; the next run picks up there."""


def run(cfg: Config, case_id: str, limit: int | None = None, redo: bool = False,
        say: Callable[[str], None] = lambda text: None, watch: Callable[[dict], None] = lambda step: None,
        halt: Callable[[], bool] = lambda: False) -> dict:
    """Run every stage and write <case>/episodes.json. Safe to interrupt and rerun.

    `watch` is told each step as it finishes ({"stage", "done", "total", ...}: counts and dates,
    never wording); `halt` is asked before each request and stops the run when it says yes."""
    case, home = get(cfg, case_id), folder(cfg, case_id)
    workers = int((cfg.data.get("local_ai") or {}).get("parallel") or 4)
    con = _open(cfg)
    try:
        who, geo = people(con, cfg, case), Geo(con)
        dates = active_days(con, who, geo, case.get("since"), case.get("until"), bool(case.get("away_days")))
        if limit:
            dates = dates[-limit:]
        say(f"{len(who['handles'])} numbers and addresses in the case ({len(who['introduced'])} passed along in "
            f"conversation), {len(who['conversations'])} conversations, {len(dates)} active days.")
        watch({"stage": "days", "done": 0, "total": len(dates), "dates": dates})    # before the days are gathered: that takes a while for years
        bundles = [bundle(con, who, geo, date) for date in dates]
        briefing = _briefing(cfg, case, who)
        model = localai.model_name(cfg)
        lens = lens_of(case)
        if lens["name"] != "work":
            briefing = f"[lens: {lens['name']}]\n" + briefing
        done = [0]

        def read_day(b: dict) -> dict | None:
            if halt():
                raise Stopped
            path, key = home / "days" / f"{b['date']}.json", _key("day", model, briefing, bundle_text(b))
            cached = None if redo else _read(path)
            fresh = not (cached and cached.get("key") == key)
            if fresh:
                try:
                    asked[0] += 1
                    cached = {**b, "key": key, "finding": find(cfg, briefing, b, lens)}
                except (localai.LocalAIError, KeyError, TypeError, ValueError) as exc:
                    say(f"  {b['date']}: the model gave no usable answer ({type(exc).__name__}); skipped for now.")
                    done[0] += 1
                    watch({"stage": "days", "done": done[0], "total": len(bundles), "date": b["date"], "events": 0,
                           "missed": True})
                    return None
                _write(path, cached)
            done[0] += 1
            watch({"stage": "days", "done": done[0], "total": len(bundles), "date": b["date"],
                   "events": len(cached["finding"]["events"]), "fresh": fresh})
            if done[0] % 20 == 0 or done[0] == len(bundles):
                say(f"  read {done[0]}/{len(bundles)} days")
            finished.append(cached)
            return cached

        began, asked, finished, cut_short = time.monotonic(), [0], [], False
        try:
            days = [day for day in _each(workers, bundles, read_day) if day]
        except Stopped:
            if not lens.get("single") or not finished:
                raise
            # A Moments storyline is whole at every day: stopped part-way, the days read are its story so far.
            # It is written out as such, and the run still ends as stopped.
            cut_short, days = True, sorted(finished, key=lambda day: day["date"])
        _clock(cfg, model, "day", asked[0], time.monotonic() - began, pace_of(case))
        stats = _stats(con, who, days, case.get("since"), case.get("until"))
    finally:
        con.close()
    by_date = {day["date"]: day for day in days}
    n_events = sum(len(day["finding"]["events"]) for day in days)
    single = bool(lens.get("single"))
    if halt() and not cut_short:
        raise Stopped
    if single:      # a Moments storyline: every moment found is its own event, as the reader wrote it
        say(f"{n_events} moments on {sum(1 for d in days if d['finding']['events'])} of {len(days)} days.")
        episodes = arrange(moments(days, lens), arrangement(cfg, case_id)["events"], by_date, lens)
    else:
        say(f"{n_events} work findings on {sum(1 for d in days if d['finding']['events'])} of {len(days)} days. Grouping into jobs...")
        group_key = _key("episodes", model, briefing, [[d["date"], d["finding"]["events"]] for d in days])
        grouped = None if redo else _read(home / "grouped.json")
        watch({"stage": "grouping", "done": 0, "total": 1, "findings": n_events})
        if not grouped or grouped.get("key") != group_key:
            began, made = time.monotonic(), len(list((home / "groups").glob("*.json"))) if (home / "groups").is_dir() else 0
            grouped = {"key": group_key, "episodes": group(cfg, briefing, case, days, workers, home)}
            _write(home / "grouped.json", grouped)
            _clock(cfg, model, "window", len(list((home / "groups").glob("*.json"))) - made, time.monotonic() - began)
        episodes = arrange(grouped["episodes"], arrangement(cfg, case_id)["events"], by_date, lens)
    reviewers = (cfg.data.get("local_ai") or {}).get("reviewers") or [None]
    # Only an event the owner has rearranged is reviewed in a Moments storyline: their note is evidence to weigh.
    to_review = [e for e in episodes if (not single or e.get("arranged")) and not cut_short]
    for episode in episodes:
        if single and (cut_short or not episode.get("arranged")):
            settle(episode, by_date)
    # ...and some moments are read a second time, each by itself (see second_reading).
    again = [e for e in episodes if single and not cut_short and not e.get("arranged") and second_reading(e)]
    done, jobs = [0], [*to_review, *again]
    if jobs:
        say(f"{len(again)} moments to read a second time." if single else
            f"{len(to_review)} candidate jobs. Reviewing each against its evidence with {len(reviewers)} reviewer(s)...")
        watch({"stage": "reviews", "done": 0, "total": len(jobs)})

    def read_episode(episode: dict) -> None:
        if halt():
            raise Stopped
        if single and not episode.get("arranged"):
            try:
                check_moment(cfg, home, model, by_date, episode, redo)
            except (localai.LocalAIError, KeyError, TypeError, ValueError):
                pass    # no usable second reading: the moment stands as read once, and is graded as such
        else:
            review_episode(cfg, home, case, briefing, model, reviewers, by_date, episode, redo, say)
        done[0] += 1
        watch({"stage": "reviews", "done": done[0], "total": len(jobs), "date": episode["start"]})
        if done[0] % 5 == 0 or done[0] == len(jobs):
            say(f"  reviewed {done[0]}/{len(jobs)} jobs")

    count = lambda name: len(list((home / name).glob("*.json"))) if (home / name).is_dir() else 0  # noqa: E731
    began, made, checked = time.monotonic(), count("reviews"), count("checks")
    try:
        _each(workers if reviewers == [None] else 1, jobs, read_episode)
    except Stopped:
        if not single:
            raise
        cut_short = True    # every day is read; the second readings left over are taken up by the next run
    if single:
        _clock(cfg, model, "check", count("checks") - checked, time.monotonic() - began, pace_of(case))
    else:
        _clock(cfg, model, "review", count("reviews") - made, time.monotonic() - began)
    match_key = _key("match", model, case.get("remembered"), [[e["id"], e["story"], e["work_dates"]] for e in episodes])
    matched = None if redo else _read(home / "matched.json")
    if halt() and not cut_short:
        raise Stopped
    if not matched or matched.get("key") != match_key:
        if case.get("remembered"):
            watch({"stage": "matching", "done": 0, "total": 1})
        say("Matching against the jobs you remember...")
        try:
            matched = {"key": match_key, "remembered": match(cfg, briefing, case, episodes)}
            _write(home / "matched.json", matched)
        except localai.LocalAIError as exc:
            say(f"  the model gave no usable answer for the matching step ({exc}).")
            matched = {"remembered": [{"text": t, "episodes": [], "fit": "none", "why": ""}
                                      for t in case.get("remembered") or []]}
    for episode in episodes:
        episode["remembered"] = next((n for n, job in enumerate(matched["remembered"], 1)
                                      if episode["id"] in job["episodes"]), episode.get("remembered"))
    repeat = repeat_places(episodes, by_date)
    for episode in episodes:
        episode["confidence"] = grade(episode, episode["reviews"], by_date, repeat, lens["name"],
                                      bool(case.get("away_days")))
        episode["movements"] = [] if single else [{"date": d, **by_date[d]["facts"]} for d in episode["work_dates"]
                                                  if d in by_date]
    covered = sorted(d["date"] for d in days if d["facts"]["coverage"] == "timeline")
    result = {
        "id": case_id, "title": case.get("title") or case_id, "about": case.get("about", ""), "lens": lens["name"],
        "kind": case.get("kind") or lens["name"], "location_led": bool(case.get("away_days")),
        "everyone": bool(who.get("everyone")), "read_once": single, "partial": cut_short,
        **({"second_reading": _second_tally(episodes)} if single else {}),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model, "reviewers": [(r or {}).get("model") or model for r in reviewers],
        "since": case.get("since"), "until": case.get("until"),
        "people": sorted(set(who["handles"].values())),
        "introduced": [{"name": i["name"], "passed_along_by": i["passed_along_by"]} for i in who["introduced"].values()],
        "days_read": len(days), "days_total": len(bundles), "findings": n_events,
        "location_coverage": {"days": len(covered), "first": covered[0] if covered else None,
                              "last": covered[-1] if covered else None, "dates": covered},
        "stats": stats, "remembered": matched["remembered"], "episodes": episodes,
    }
    _keep(home)
    _write(home / "episodes.json", result)
    if cut_short:
        raise Stopped
    watch({"stage": "done", "done": len(episodes), "total": len(episodes)})
    return load(cfg, case_id)


# ------------------------------------------------------------------ verdict --

def _verdict_file(cfg: Config, case_id: str) -> Path:
    return cfg.home / "settings" / "verdicts" / f"{case_id}.json"


def _verdicts(cfg: Config, case_id: str) -> dict:
    """The owner's verdicts. They are kept with the owner's settings, apart from anything a run writes."""
    return _read(_verdict_file(cfg, case_id)) or _read(cfg.home / "analysis" / "cases" / case_id / "verdicts.json") or {}


def confirm(cfg: Config, case_id: str, episode_id: str, verdict: str, note: str = "") -> dict | None:
    """The owner's own word on an episode: 'yes', 'no' or 'partly'; 'clear' takes it back. Kept across reruns."""
    if verdict not in ("yes", "no", "partly", "clear"):
        raise ValueError("A verdict is yes, no, partly or clear.")
    result = load(cfg, case_id) or {"episodes": []}
    episode = next((e for e in result["episodes"] if e["id"] == episode_id), None)
    if episode is None:
        raise KeyError("There is no such event in this storyline.")
    findings = episode["findings"]
    verdicts = {k: v for k, v in _verdicts(cfg, case_id).items()
                if k != episode_id and not set(v.get("findings") or []) & set(findings)}
    if verdict != "clear":
        verdicts[episode_id] = {"verdict": verdict, "note": note.strip()[:500], "findings": findings,
                                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    path = _verdict_file(cfg, case_id)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(path, verdicts)
    return verdicts.get(episode_id)


def outline(result: dict) -> list[dict]:
    """The account with every name and sentence left out: dates, categories and grades only."""
    return [{
        "dates": ", ".join(e["work_dates"]) or f"{e['start']}..{e['end']} (discussed)",
        "category": e["category"], "mode": e["mode"], "likelihood": e["confidence"]["likelihood"],
        "score": e["confidence"]["score"], "grade": e["confidence"]["evidence_grade"],
        "evidence": len(e["evidence"]), "remembered": f"R{e['remembered']}" if e.get("remembered") else "",
        "hours": f"{e['hours'].get('low', 0):g}-{e['hours'].get('high', 0):g}",
        "owner": (e.get("owner") or {}).get("verdict", ""),
    } for e in result["episodes"]]


def export_csv(result: dict, out: Path) -> int:
    """One row per job, for a billing worksheet."""
    with open(out, "w", newline="", encoding="utf-8") as fh:
        sheet = csv.writer(fh)
        sheet.writerow(["work dates", "discussed from", "discussed to", "job", "category", "how", "likelihood",
                        "evidence grade", "your verdict", "hours low", "hours high", "hours based on",
                        "why", "open questions", "story"])
        for e in result["episodes"]:
            sheet.writerow([
                " ".join(e["work_dates"]), e["start"], e["end"], e["title"], e["category"], e["mode"],
                e["confidence"]["likelihood"], e["confidence"]["evidence_grade"],
                (e.get("owner") or {}).get("verdict", ""), e["hours"].get("low", 0), e["hours"].get("high", 0),
                e["hours"].get("basis", ""), " ".join(e["confidence"]["reasons"]),
                " ".join(e["confidence"]["gaps"]), e["story"],
            ])
    os.chmod(out, 0o600)
    return len(result["episodes"])

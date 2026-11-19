"""The dashboard's HTTP server: standard library only.

Routes (all relative, so the app can sit behind a reverse proxy under a prefix):

    GET  ./                     the single page
    GET  static/<file>          its script, stylesheet and icon
    GET  api/meta               time zone and which optional helpers are present
    GET  api/overview           totals, coverage, monthly activity
    GET  api/people             searchable, paginated list
    GET  api/person             one person: handles, totals, monthly strip, conversations
    GET  api/me                 which contacts are the owner; POST marks or unmarks one
    GET  api/person/timeline    their messages, calls and voicemails merged by date
    GET  api/activity/daily     per-day counts for the calendar heatmap (optionally one person)
    GET  api/day                everything on one day, across all people
    GET  api/search             text search over message bodies
    GET  api/conversations      list of threads
    GET  api/conversation       one page of a thread, with attachments
    GET  api/calls              call log
    GET  api/voicemails         voicemail with transcripts
    GET  api/photos             photo library page (date, kind, bounding-box filters)
    GET  api/photos/months      photo counts per month
    GET  api/photos/points      bare GPS coordinates for the local map
    GET  api/thumb              cached JPEG thumbnail or preview of an image or video
    GET  api/audio              a recording in a form the browser can play
    GET  api/ask/status         is the local model reachable
    POST api/ask                question for the local model
    POST api/case/verdict       the owner's yes / no / partly on one event of a storyline
    GET  api/case/tidy          where a storyline's reshuffle stands
    POST api/case/tidy          suggest, apply, discard or undo a reshuffle; regrade
    GET  media                  an original file from the vault (Range supported)

A new read-only DuckDB connection is opened for every request and closed
before the response is finished, so an ingest in another process is never
blocked for long and the dashboard can never write to the warehouse.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import signal
import socket
import sys
import threading
import time
import traceback
import webbrowser
from contextlib import contextmanager
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import duckdb

from .. import cases, localai, me, reshuffle, storybuilder
from ..config import Config
from . import journeys, media, queries, track

STATIC = Path(__file__).parent / "static"
MAX_POST = 64 * 1024
CLIENT_HEADER = "factory-dashboard"  # a custom header no cross-site form or image can send

# The owner's records are only ever fetched from this server ('self'). The 3D map's public base layers
# (satellite imagery, place labels, terrain, night lights) come from the hosts below and from nowhere
# else: the browser asks them for map tiles of the area in view, and is given none of the owner's data.
MAP_HOSTS = (
    "https://server.arcgisonline.com", "https://services.arcgisonline.com",   # Esri World Imagery and labels
    "https://s3.amazonaws.com",                                                # terrain elevation tiles
    "https://gibs.earthdata.nasa.gov",                                         # NASA night lights and Blue Marble
    "https://tiles.openfreemap.org",                                           # building shapes (OpenStreetMap)
    "https://api.mapbox.com",                                                  # sharper imagery, with the owner's token
)
LOCAL_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; media-src 'self'; "
    "connect-src 'self'; font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
PAGE_CSP = (
    "default-src 'none'; script-src 'self'; worker-src 'self' blob:; style-src 'self'; "
    f"img-src 'self' blob: data: {' '.join(MAP_HOSTS)}; media-src 'self'; "
    f"connect-src 'self' {' '.join(MAP_HOSTS)}; font-src 'self'; form-action 'self'; base-uri 'none'; "
    "frame-ancestors 'none'"
)


_MAPBOX_PUBLIC = re.compile(r"pk\.[A-Za-z0-9_-]{20,400}\.[A-Za-z0-9_-]{6,200}")


def app_settings(cfg: Config) -> dict:
    """What the owner chose on the Settings page (<home>/settings/app.json), over anything in config.json."""
    chosen = {"online": True, "mapbox_token": ""}
    chosen.update({k: v for k, v in (Config.load(cfg.home).data.get("map") or {}).items() if k in chosen})
    try:
        saved = json.loads((cfg.home / "settings" / "app.json").read_text()).get("map") or {}
        chosen.update({k: v for k, v in saved.items() if k in chosen})
    except (OSError, ValueError, AttributeError):
        pass
    token = chosen["mapbox_token"] if isinstance(chosen["mapbox_token"], str) else ""
    return {"online": bool(chosen["online"]), "mapbox_token": token if _MAPBOX_PUBLIC.fullmatch(token) else ""}


def save_settings(cfg: Config, body: dict) -> dict:
    """Store the Settings page's choices. Only a public Mapbox token (pk.…) is ever accepted."""
    current = app_settings(cfg)
    if "online" in body:
        current["online"] = bool(body["online"])
    if "mapbox_token" in body:
        token = str(body["mapbox_token"] or "").strip()
        if token.startswith("sk."):
            raise ApiError(400, "That is a secret token (sk.…). Make a public one, which starts with pk., and use that: "
                                "a secret token must never be put in a web page.")
        if token and not _MAPBOX_PUBLIC.fullmatch(token):
            raise ApiError(400, "That does not look like a Mapbox public token. It starts with pk. and is one long line.")
        current["mapbox_token"] = token
    folder = cfg.home / "settings"
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        tmp = folder / "app.json.tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
            json.dump({"map": current}, fh, indent=1)
        tmp.replace(folder / "app.json")
    except OSError:
        raise ApiError(500, "The settings folder is not writable. If the app runs in Docker, start it again with "
                            "`docker compose up -d` so the settings folder is mounted.") from None
    return api_settings(cfg, Params({}))


def api_settings(cfg: Config, p: Params) -> dict:
    chosen = app_settings(cfg)
    try:
        model = {"available": True, "models": [m.get("id") for m in localai.models(cfg)]}
    except Exception as exc:  # the model server being down is a normal state
        model = {"available": False, "error": str(exc)}
    try:
        with open_db(cfg) as con:
            you = _me(cfg, con)
    except ApiError:
        you = None      # no warehouse yet, or it is being rebuilt: the rest of the page still works
    return {"map": chosen, "model": model, "you": you, "writable": os.access(cfg.home / "settings", os.W_OK)
            or (not (cfg.home / "settings").exists() and os.access(cfg.home, os.W_OK))}


def page_csp(cfg: Config) -> str:
    """With the map switched off on the Settings page, the browser may contact no outside host at all."""
    return PAGE_CSP if app_settings(cfg)["online"] else LOCAL_CSP
FILE_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"

_STATIC_TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".png": "image/png", ".json": "application/json",
}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ------------------------------------------------------------- database --

@contextmanager
def open_db(cfg: Config):
    """A fresh read-only connection, closed on exit. Clear errors when that is not possible."""
    if not cfg.db_path.exists():
        raise ApiError(503, f"There is no warehouse yet at {cfg.db_path}. Ingest something first "
                            "(`factory ingest ...`), then reload.")
    zone = cfg.timezone
    if not re.fullmatch(r"[A-Za-z0-9_+\-/]+", zone):
        raise ApiError(500, "The configured time zone name is not usable.")
    try:
        con = duckdb.connect(str(cfg.db_path), read_only=True)
    except duckdb.IOException as exc:
        if "lock" in str(exc).lower():
            raise ApiError(503, "The warehouse is locked by another process (an ingest or rebuild is "
                                "probably running). Try again when it has finished.") from None
        raise ApiError(503, "The warehouse file could not be opened: " + str(exc).splitlines()[0]) from None
    except duckdb.Error as exc:
        raise ApiError(503, "The warehouse file could not be opened: " + str(exc).splitlines()[0]) from None
    try:
        con.execute(f"SET TimeZone = '{zone}'")
        # The data folder may be mounted read-only (Docker); spill files go to the cache.
        spill = cfg.home / "cache" / "duckdb-tmp"
        if os.access(cfg.home / "cache", os.W_OK):
            con.execute(f"SET temp_directory = '{spill}'")
        yield con
    except duckdb.CatalogException as exc:
        raise ApiError(503, "The warehouse is missing a table or view this page needs. Run "
                            "`factory rebuild`. (" + str(exc).splitlines()[0] + ")") from None
    finally:
        con.close()


# ------------------------------------------------------------ parameters --

class Params:
    """Validated access to query-string (or JSON body) values."""

    def __init__(self, values: dict):
        self.values = values

    def text(self, name: str, limit: int = 300) -> str:
        value = self.values.get(name)
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ApiError(400, f"'{name}' must be text.")
        return value.strip()[:limit]

    def require(self, name: str, limit: int = 300) -> str:
        value = self.text(name, limit)
        if not value:
            raise ApiError(400, f"'{name}' is required.")
        return value

    def date(self, name: str) -> str | None:
        value = self.text(name, 10)
        if not value:
            return None
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError
            date.fromisoformat(value)
        except ValueError:
            raise ApiError(400, f"'{name}' must be a date like 2026-03-31.") from None
        return value

    def month(self, name: str) -> str | None:
        value = self.text(name, 7)
        if not value:
            return None
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
            raise ApiError(400, f"'{name}' must be a month like 2026-03.")
        return value

    def integer(self, name: str, default: int, low: int, high: int) -> int:
        value = self.values.get(name)
        if value in (None, ""):
            return default
        try:
            return max(low, min(high, int(value)))
        except (TypeError, ValueError):
            raise ApiError(400, f"'{name}' must be a whole number.") from None

    def flag(self, name: str) -> bool:
        return str(self.values.get(name, "")).lower() in ("1", "true", "yes", "on")

    def page(self, default: int, most: int = 500) -> tuple[int, int]:
        return self.integer("limit", default, 1, most), self.integer("offset", 0, 0, 10**9)

    def bbox(self, name: str) -> tuple[float, float, float, float] | None:
        value = self.text(name, 120)
        if not value:
            return None
        try:
            south, west, north, east = (float(part) for part in value.split(","))
        except ValueError:
            raise ApiError(400, f"'{name}' must be south,west,north,east in degrees.") from None
        if not (-90 <= south <= north <= 90 and -180 <= west <= east <= 180):
            raise ApiError(400, f"'{name}' is not a valid bounding box.")
        return south, west, north, east


# ------------------------------------------------------------ api routes --

def _with_audio_mode(items: list[dict]) -> list[dict]:
    for item in items:
        if item.get("audio_path"):
            item["audio_mode"] = media.audio_mode(item["audio_path"])
    return items


def api_meta(cfg: Config, p: Params) -> dict:
    return {"timezone": cfg.timezone, "features": media.features(), "warehouse": cfg.db_path.exists()}


def api_overview(cfg: Config, p: Params) -> dict:
    with open_db(cfg) as con:
        return queries.overview(con)


def api_people(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(50)
    with open_db(cfg) as con:
        found = queries.people(con, p.text("q"), p.text("sort", 20) or "last", limit, offset)
        mine = me.ids(con, cfg)
    for item in found["items"]:
        item["you"] = item["id"] in mine    # the owner's own card, or their number on another phone
    return found


def api_person(cfg: Config, p: Params) -> dict:
    with open_db(cfg) as con:
        found = queries.person(con, p.require("id"), p.flag("groups"))
        found["you"] = me.why(con, cfg, p.require("id"))
        found["regroup"] = bool(found["you"]) and me.waiting(con, cfg)
    return found


def _me(cfg: Config, con) -> dict:
    mine = sorted(me.handles(con, cfg))
    cards = con.execute(
        """SELECT p.person_id, p.display_name, count(*) FROM core.person p JOIN core.person_handle ph USING (person_id)
           WHERE p.person_id IN (SELECT person_id FROM core.person_handle WHERE handle IN (SELECT unnest(?)))
           GROUP BY ALL ORDER BY 2""", [mine]).fetchall() if mine else []
    carded = {r[0] for r in con.execute(
        "SELECT handle FROM core.person_handle WHERE handle IN (SELECT unnest(?))", [mine]).fetchall()} if mine else set()
    people = [{"id": pid, "name": name, "handles": n, "why": me.why(con, cfg, pid)} for pid, name, n in cards]
    people += [{"id": "h:" + h, "name": h, "handles": 1, "why": me.why(con, cfg, "h:" + h)} for h in mine if h not in carded]
    return {"people": people, "regroup": me.waiting(con, cfg)}


def api_me(cfg: Config, p: Params) -> dict:
    """Which contacts the app takes to be the owner."""
    with open_db(cfg) as con:
        return _me(cfg, con)


def save_me(cfg: Config, body: dict) -> dict:
    """The owner says a contact is them ("mine": true) or is not. Shown at once; threads are regrouped
    by the next `factory build`, which the app cannot run: it may not write the warehouse."""
    pid = str(body.get("id") or "")[:200]
    with open_db(cfg) as con:
        try:
            me.mark(con, cfg, pid, bool(body.get("mine")))
        except LookupError as exc:
            raise ApiError(404, str(exc)) from None
        except OSError:
            raise ApiError(500, "That could not be saved: the settings folder is not writable. If the app runs in "
                                "Docker, start it again with `docker compose up -d`.") from None
        return {"id": pid, "you": me.why(con, cfg, pid), **_me(cfg, con)}


def api_person_timeline(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(100)
    types = tuple(t for t in p.text("types").split(",") if t) or ("message", "call", "voicemail")
    with open_db(cfg) as con:
        result = queries.person_timeline(
            con, p.require("id"), p.date("since"), p.date("until"), p.flag("groups"), types,
            p.text("order", 10) == "desc", limit, offset,
        )
    _with_audio_mode(result["items"])
    return result


def api_daily(cfg: Config, p: Params) -> dict:
    with open_db(cfg) as con:
        return queries.daily(con, p.text("id", 120) or None, p.flag("groups"))


def api_day(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(200)
    when = p.date("date")
    if not when:
        raise ApiError(400, "'date' is required.")
    with open_db(cfg) as con:
        result = queries.day(con, when, limit, offset)
    _with_audio_mode(result["items"])
    return result


def api_search(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(25, 200)
    with open_db(cfg) as con:
        return queries.search(con, p.text("q"), p.text("who"), p.date("since"), p.date("until"),
                              p.text("order", 10) != "asc", limit, offset)


def api_conversations(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(50)
    with open_db(cfg) as con:
        return queries.conversations(con, p.text("q"), p.text("kind", 10), limit, offset)


def api_conversation(cfg: Config, p: Params) -> dict:
    limit = p.integer("limit", 100, 1, 500)
    offset = p.integer("offset", 0, 0, 10**9) if p.text("offset") else None
    with open_db(cfg) as con:
        result = queries.conversation(con, p.require("key", 64), limit, offset, p.text("around", 64) or None,
                                      p.date("date"), p.flag("end"))
    for message in result["messages"]:
        for attachment in message["attachments"]:
            if attachment["kind"] == "audio" and attachment["path"]:
                attachment["audio_mode"] = media.audio_mode(attachment["path"])
    return result


def api_calls(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(50)
    with open_db(cfg) as con:
        return queries.calls(con, p.text("q"), p.text("direction", 12), p.date("since"), p.date("until"),
                             p.text("person", 120), limit, offset)


def api_voicemails(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(25, 200)
    with open_db(cfg) as con:
        result = queries.voicemails(con, p.text("q"), p.date("since"), p.date("until"),
                                    p.text("person", 120), limit, offset)
    _with_audio_mode(result["items"])
    return result


def _photo_args(p: Params) -> dict:
    return {"since": p.date("since"), "until": p.date("until"), "month": p.month("month"),
            "kind": p.text("kind", 10), "hidden": p.flag("hidden")}


def api_photos(cfg: Config, p: Params) -> dict:
    limit, offset = p.page(120)
    with open_db(cfg) as con:
        return queries.photos(con, **_photo_args(p), gps=p.flag("gps"), local=p.flag("local"),
                              favorite=p.flag("favorite"), bbox=p.bbox("bbox"), limit=limit, offset=offset)


def api_photo_months(cfg: Config, p: Params) -> dict:
    with open_db(cfg) as con:
        return queries.photo_months(con, p.flag("hidden"))


def api_photo_points(cfg: Config, p: Params) -> dict:
    with open_db(cfg) as con:
        return queries.photo_points(con, **_photo_args(p))


def api_ask_status(cfg: Config, p: Params) -> dict:
    try:
        return {"available": True, "models": [m.get("id") for m in localai.models(cfg)]}
    except Exception as exc:  # the model server being down is a normal state, not a failure
        return {"available": False, "error": str(exc)}


def api_ask(cfg: Config, p: Params) -> dict:
    question = p.require("question", 4000)
    who, since, until = p.text("who", 200) or None, p.date("since"), p.date("until")
    started = time.monotonic()
    with open_db(cfg) as con:
        try:
            result = localai.answer(cfg, con, question, who=who, since=since, until=until)
        except localai.LocalAIError as exc:
            raise ApiError(502, str(exc)) from None
    return {"answer": str(result.get("answer", "")), "records_used": int(result.get("records_used", 0)),
            "seconds": round(time.monotonic() - started, 1)}


def api_day_track(cfg: Config, p: Params) -> dict:
    """One day as timed track points, stops, moves and contact events, for the replay."""
    when = p.date("date")
    if not when:
        raise ApiError(400, "'date' is required.")
    with open_db(cfg) as con:
        return track.day_track(con, when, p.flag("hidden"))


def api_journeys(cfg: Config, p: Params) -> dict:
    with open_db(cfg) as con:
        return journeys.journeys(con)


def api_span(cfg: Config, p: Params) -> dict:
    """A day, or a run of days, as one replayable document."""
    start, end = p.date("from"), p.date("to")
    if not start:
        raise ApiError(400, "'from' is required.")
    with open_db(cfg) as con:
        return {**journeys.span(con, start, end or start, p.flag("hidden")), "map_online": app_settings(cfg)["online"]}


def api_life(cfg: Config, p: Params) -> dict:
    """The front page: everywhere on record, and what this calendar day held in other years."""
    with open_db(cfg) as con:
        today = con.execute("SELECT strftime(current_date, '%Y-%m-%d')").fetchone()[0]
        return {**journeys.places(con), "today": today, "on_this_day": journeys.on_this_day(con, today),
                "map_online": app_settings(cfg)["online"]}


def api_cases(cfg: Config, p: Params) -> dict:
    """Every case the owner has set up, with how far it has got. Read fresh: a run may have just finished."""
    out = []
    with _RUNS_LOCK:
        reading = {case_id for case_id, job in _RUNS.items() if job["state"] in ("working", "stopping")}
    for case_id, case in sorted(cases.known(Config.load(cfg.home)).items()):
        result = cases.load(cfg, case_id) or {}
        episodes = result.get("episodes") or []
        tally: dict[str, int] = {}
        for episode in episodes:
            word = episode["confidence"]["likelihood"]
            tally[word] = tally.get(word, 0) + 1
        out.append({
            "id": case_id, "title": case.get("title") or case_id, "ready": bool(result),
            "kind": case.get("kind") or case.get("lens") or "work", "reading": case_id in reading,
            "everyone": bool(case.get("everyone")), "partial": bool(result.get("partial")),
            "generated_at": result.get("generated_at"), "since": case.get("since"), "until": case.get("until"),
            "people": result.get("people") or [], "episodes": len(episodes), "days_read": result.get("days_read", 0),
            "likelihoods": [{"word": word, "n": tally[word]} for _, word in cases.LIKELIHOOD if word in tally],
            "remembered": len((result.get("remembered") if result else case.get("remembered")) or []),
            "remembered_found": sum(1 for job in result.get("remembered") or [] if job.get("episodes")),
        })
    return {"cases": out}


def api_case(cfg: Config, p: Params) -> dict:
    """One case's full account: episodes, evidence lines, reviews, confidence and the owner's verdicts."""
    case_id = p.require("id", 60)
    with _RUNS_LOCK:
        reading = (_RUNS.get(case_id) or {}).get("state") in ("working", "stopping")
    # A Moments storyline can be looked at while it is being read: its days so far are already a story.
    result = (cases.so_far(Config.load(cfg.home), case_id) if reading else None) or cases.load(cfg, case_id)
    if result is None:
        known = case_id in cases.known(Config.load(cfg.home))
        raise ApiError(404, "This storyline has not been read yet. Start reading it from the Storylines page."
                       if known else "There is no such storyline.")
    return result


def api_case_estimate(cfg: Config, p: Params) -> dict:
    """How long reading a storyline over a period would take. Counts records; asks no model."""
    case_id = p.require("id", 60)
    if case_id not in cases.known(Config.load(cfg.home)):
        raise ApiError(404, "There is no such storyline.")
    try:
        out = cases.estimate(Config.load(cfg.home), case_id, p.date("since"), p.date("until"))
    except SystemExit as exc:
        raise ApiError(400, str(exc)) from None
    return {**out, "takes": cases.spell(out["total_seconds"]), "at_least": cases.spell(out["low_seconds"]),
            "at_most": cases.spell(out["high_seconds"])}


def save_verdict(cfg: Config, body: dict) -> dict:
    """The owner's word on one event of a storyline, from the buttons on its card."""
    case_id, episode_id = str(body.get("id") or ""), str(body.get("episode") or "")
    verdict, note = str(body.get("verdict") or ""), str(body.get("note") or "")
    if verdict not in ("yes", "no", "partly", "clear") or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", case_id):
        raise ApiError(400, "A verdict is yes, no, partly or clear.")
    try:
        owner = cases.confirm(cfg, case_id, episode_id, verdict, note)
    except KeyError:
        raise ApiError(404, "There is no such event in this storyline.") from None
    except OSError:
        raise ApiError(500, "Your verdict could not be saved: the settings folder is not writable. If the app runs "
                            "in Docker, start it again with `docker compose up -d`.") from None
    return {"episode": episode_id, "owner": owner}


# One reshuffle at a time per storyline. A suggestion or an apply asks the local model, which can take
# minutes, so it runs on its own thread and the page asks how it is going.
_TIDY: dict[str, dict] = {}
_TIDY_LOCK = threading.Lock()


def _tidy_state(cfg: Config, case_id: str) -> dict:
    with _TIDY_LOCK:
        job = dict(_TIDY.get(case_id) or {"state": "idle", "steps": []})
    result = cases.load(cfg, case_id)
    if result is None:
        raise ApiError(404, "There is no such storyline, or it has not been read yet.")
    return {**job, "said": reshuffle.notes(result), "can_undo": bool(cases.arrangement(cfg, case_id).get("applied"))}


def api_tidy(cfg: Config, p: Params) -> dict:
    """Where a storyline's reshuffle stands: idle, working, proposed (with the proposal), applied or failed."""
    return _tidy_state(cfg, p.require("id", 60))


def _tidy_run(cfg: Config, case_id: str, work, done_state: str) -> None:
    def step(text: str) -> None:
        with _TIDY_LOCK:
            _TIDY[case_id]["steps"].append(text)

    try:
        out = work(step)
        with _TIDY_LOCK:
            _TIDY[case_id].update(state=done_state, **out)
    except (localai.LocalAIError, KeyError, ValueError, OSError) as exc:
        message = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
        if isinstance(exc, OSError):
            message = ("The storyline could not be written. If the app runs in Docker, start it again with "
                       "`docker compose up -d` so its analysis folder is writable.")
        with _TIDY_LOCK:
            _TIDY[case_id].update(state="failed", error=str(message))
    except Exception:
        traceback.print_exc(file=sys.stderr)
        with _TIDY_LOCK:
            _TIDY[case_id].update(state="failed", error="Something unexpected went wrong; the terminal running the app has the details.")


def save_tidy(cfg: Config, body: dict) -> dict:
    """suggest | apply | discard | undo | regrade for one storyline, from the buttons on its page."""
    case_id, action = str(body.get("id") or ""), str(body.get("action") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", case_id) or cases.load(cfg, case_id) is None:
        raise ApiError(404, "There is no such storyline, or it has not been read yet.")
    with _TIDY_LOCK:
        job = _TIDY.get(case_id) or {"state": "idle", "steps": []}
        if job["state"] == "working":
            raise ApiError(409, "A reshuffle is already being worked on for this storyline.")
        if action == "suggest":
            _TIDY[case_id] = {"state": "working", "doing": "suggest", "steps": ["Reading every event with your verdicts and notes..."]}
            work, done = (lambda step: {"proposal": reshuffle.suggest(cfg, case_id)}), "proposed"
        elif action == "apply":
            changes = (job.get("proposal") or {}).get("changes") or []
            accept = body.get("accept")
            chosen = [c for i, c in enumerate(changes) if not isinstance(accept, list) or i in accept]
            if job["state"] != "proposed" or not chosen:
                raise ApiError(400, "There is no proposal to apply. Ask for a suggestion first, and choose at least one change.")
            _TIDY[case_id] = {"state": "working", "doing": "apply", "steps": []}
            work, done = (lambda step: {"applied": reshuffle.apply(cfg, case_id, chosen, say=step)}), "applied"
        elif action == "discard":
            _TIDY.pop(case_id, None)
            work = None
        elif action in ("undo", "regrade"):
            work = None
        else:
            raise ApiError(400, "Unknown action.")
    if action in ("suggest", "apply"):
        threading.Thread(target=_tidy_run, args=(cfg, case_id, work, done), daemon=True).start()
    elif action in ("undo", "regrade"):
        try:
            if action == "undo":
                out = {"state": "undone", "steps": [], "undone": reshuffle.undo(cfg, case_id)}
            else:
                moved = cases.regrade(cfg, case_id)
                out = {"state": "regraded", "steps": [],
                       "moved": [{"from": a, "to": b, "n": n} for (a, b), n in sorted(moved.items(), key=lambda kv: -kv[1])]}
        except KeyError as exc:
            raise ApiError(400, str(exc.args[0])) from None
        except OSError:
            raise ApiError(500, "The storyline could not be written. If the app runs in Docker, start it again with "
                                "`docker compose up -d` so its analysis folder is writable.") from None
        with _TIDY_LOCK:
            _TIDY[case_id] = out
    return _tidy_state(cfg, case_id)


# ------------------------------------------------- starting and reading a story --

def _model(cfg: Config) -> dict:
    try:
        return {"available": True, "name": localai.model_name(cfg)}
    except Exception as exc:  # the model server being down is a normal state, not a failure
        return {"available": False, "name": None, "error": str(exc)}


def api_story_kinds(cfg: Config, p: Params) -> dict:
    """What the first question of the story builder offers, and whether a model is there to read."""
    return {"kinds": storybuilder.cards(), "model": _model(cfg)}


def save_story_draft(cfg: Config, body: dict) -> dict:
    """The builder's answers so far, in; the next question and the reading each period would take, out.
    Nothing is saved and no model is asked."""
    with open_db(cfg):
        pass   # the same clear errors as every other page when there is no warehouse, or it is locked
    return storybuilder.draft(Config.load(cfg.home), body.get("answers") or {})


def save_story_create(cfg: Config, body: dict) -> dict:
    """Save the storyline the answers describe and, unless asked not to, begin reading it."""
    fresh = Config.load(cfg.home)
    with open_db(cfg):
        pass
    try:
        made = storybuilder.create(fresh, body.get("answers") or {})
    except storybuilder.Problem as exc:
        raise ApiError(400, str(exc)) from None
    except OSError:
        raise ApiError(500, "The storyline could not be saved: the settings folder is not writable. If the app runs "
                            "in Docker, start it again with `docker compose up -d`.") from None
    out = {"id": made["id"], "title": made["case"]["title"], "started": False}
    if body.get("begin", True):
        try:
            save_run(cfg, {"id": made["id"], "action": "start"})
            out["started"] = True
        except ApiError as exc:
            out["waiting"] = exc.message      # saved all the same; reading can begin later
    return out


# One storyline is read at a time: the model answers a few requests at once, and two readings would
# only slow each other. A reading runs on its own thread; the page asks how it is going.
_RUNS: dict[str, dict] = {}
_RUNS_LOCK = threading.Lock()
_STAGES = ("days", "grouping", "reviews", "matching")


def _run_left(job: dict, now: float) -> float | None:
    """Seconds still to go: the pace of this very run where it has one, the estimate elsewhere."""
    if job["state"] not in ("working", "stopping") or not job.get("estimate"):
        return None
    planned, at = job["estimate"]["seconds"], _STAGES.index(job["stage"]) if job["stage"] in _STAGES else 0
    left = 0.0
    for n, stage in enumerate(_STAGES):
        plan = float(planned.get(stage, 0))
        if n < at:
            continue
        part = job[stage] if stage in ("days", "reviews") else None
        if part is None:
            left += plan if n > at else max(plan - (now - job["stage_began"]), plan * 0.1)
        elif n > at:
            left += plan if stage == "days" else job["pace"]["review"] * (job.get("expected") or 0)
        else:
            todo, fresh = part["total"] - part["done"], part.get("fresh", 0)
            each = (job["moved"] - job["stage_began"]) / fresh if fresh >= 4 else job["pace"]["day" if stage == "days" else "review"]
            left += max(todo * each - (now - job["moved"]), min(todo * each, 15.0))
    return left


def _run_late(job: dict, now: float) -> bool:
    """Nothing has finished for well over the time a request usually takes."""
    usual = job["pace"].get({"days": "day", "reviews": "review", "grouping": "window", "matching": "match"}.get(job["stage"]), 60)
    return job["state"] == "working" and now - job["moved"] > max(90.0, 2.5 * usual)


def _run_state(cfg: Config, case_id: str, seen: int = 0) -> dict:
    now = time.monotonic()
    with _RUNS_LOCK:
        job = _RUNS.get(case_id)
        if not job:
            result = cases.load(cfg, case_id)
            return {"id": case_id, "state": "idle", "ready": result is not None,
                    "so_far": bool(result and result.get("partial")),      # stopped part-way, with a story so far
                    "days": {"done": (result or {}).get("days_read", 0), "total": (result or {}).get("days_total", 0)}}
        left = _run_left(job, now)
        return {
            "id": case_id, "state": job["state"], "stage": job["stage"], "title": job["title"], "kind": job["kind"],
            "days": dict(job["days"]), "reviews": dict(job["reviews"]), "found": job["found"], "events": job.get("events"),
            "lights": job["lights"][seen:], "seen": len(job["lights"]), "beads": job["beads"],
            "dates": job["dates"] if seen == 0 else None,
            "elapsed": round((job.get("ended") or now) - job["began"]), "left_seconds": None if left is None else round(left),
            "left": None if left is None else cases.spell(left), "estimate": job.get("estimate"), "model": job.get("model"),
            "error": job.get("error"), "ready": job["state"] == "done", "late": _run_late(job, now),
            "so_far": job["state"] == "stopped" and bool((cases.load(cfg, case_id) or {}).get("partial")),
            "read_once": bool(job.get("read_once")),
        }


def api_run(cfg: Config, p: Params) -> dict:
    """How a storyline's reading is going: stage, counts, the days read since the page last asked."""
    case_id = p.require("id", 60)
    if case_id not in cases.known(Config.load(cfg.home)):
        raise ApiError(404, "There is no such storyline.")
    return _run_state(cfg, case_id, p.integer("seen", 0, 0, 10**7))


def _run_work(cfg: Config, case_id: str) -> None:
    job = _RUNS[case_id]

    def watch(step: dict) -> None:
        with _RUNS_LOCK:
            stage = step["stage"]
            job["moved"] = time.monotonic()
            if stage != job["stage"] and stage != "done":
                job["stage"], job["stage_began"] = stage, job["moved"]
            if stage in ("days", "reviews"):
                part = job[stage]
                part.update(done=step["done"], total=step["total"])
                if step.get("dates") is not None:
                    job["dates"] = step["dates"]
                if step.get("fresh"):
                    part["fresh"] = part.get("fresh", 0) + 1
                if stage == "days" and step.get("date"):
                    job["lights"].append([step["date"], step.get("events", 0)])
                    job["found"] += step.get("events", 0)
                elif stage == "reviews":
                    job["expected"] = step["total"] - step["done"]
                    if step.get("date"):
                        part["fresh"] = part.get("fresh", 0) + 1
                        job["beads"].append(step["date"])
            elif stage == "done":
                job["events"] = step["total"]

    def finish(state: str, error: str | None = None) -> None:
        with _RUNS_LOCK:
            job.update(state=state, error=error, ended=time.monotonic())

    try:
        cases.run(Config.load(cfg.home), case_id, watch=watch, halt=lambda: job["state"] == "stopping")
        finish("done")
    except cases.Stopped:
        finish("stopped")
    except SystemExit as exc:
        finish("failed", str(exc))
    except localai.LocalAIError as exc:
        finish("failed", f"The model on this machine stopped answering: {exc} What was read so far is kept.")
    except OSError:
        finish("failed", "The storyline could not be written. If the app runs in Docker, start it again with "
                         "`docker compose up -d` so its analysis folder is writable.")
    except Exception:
        traceback.print_exc(file=sys.stderr)
        finish("failed", "Something unexpected went wrong; the terminal running the app has the details. "
                         "What was read so far is kept.")


def save_run(cfg: Config, body: dict) -> dict:
    """start | stop the reading of one storyline."""
    case_id, action = str(body.get("id") or ""), str(body.get("action") or "")
    fresh = Config.load(cfg.home)
    case = cases.known(fresh).get(case_id) if re.fullmatch(cases.ID, case_id) else None
    if case is None:
        raise ApiError(404, "There is no such storyline.")
    if action == "stop":
        with _RUNS_LOCK:
            job = _RUNS.get(case_id)
            if job and job["state"] == "working":
                job["state"] = "stopping"
        return _run_state(cfg, case_id)
    if action != "start":
        raise ApiError(400, "Unknown action.")
    with _RUNS_LOCK:
        busy = next((job for job in _RUNS.values() if job["state"] in ("working", "stopping")), None)
    if busy and busy["id"] == case_id:
        return _run_state(cfg, case_id)
    if busy:
        raise ApiError(409, f"“{busy['title']}” is being read right now. One storyline is read at a time; this one is "
                            "saved and can be started when that one is done.")
    model = _model(fresh)
    if not model["available"]:
        raise ApiError(502, "The model on this machine is not answering, so reading cannot begin. The storyline is "
                            "saved; start it from the Storylines page once the model is running.")
    written = cases.load(fresh, case_id)
    if written and written.get("model") != model["name"] and not body.get("rewrite"):
        raise ApiError(409, f"This storyline was written by {written.get('model')}; the model answering now is "
                            f"{model['name']}. Reading it again would write every story anew, so it was not started.")
    try:
        cases.folder(fresh, case_id)
        estimate = cases.estimate(fresh, case_id)
    except SystemExit as exc:
        raise ApiError(400, str(exc)) from None
    except OSError:
        raise ApiError(500, "The storyline's folder could not be written. If the app runs in Docker, start it again "
                            "with `docker compose up -d` so its analysis folder is writable.") from None
    now = time.monotonic()
    with _RUNS_LOCK:
        _RUNS[case_id] = {
            "id": case_id, "state": "working", "stage": "days", "title": case.get("title") or case_id,
            "kind": case.get("kind") or case.get("lens") or "work", "began": now, "stage_began": now, "moved": now,
            "days": {"done": 0, "total": estimate["active_days"]}, "reviews": {"done": 0, "total": 0}, "found": 0,
            "lights": [], "beads": [], "dates": [], "estimate": estimate, "model": model["name"],
            # A storyline that is read once (Moments) has its own pace and nothing to review afterwards.
            "read_once": bool(cases.pace_of(case)),
            # ...its "reviews" are the second readings some of its moments get, which are short.
            "pace": {**cases.rates(fresh, cases.pace_of(case)),
                     **({"review": cases.rates(fresh, cases.pace_of(case))["check"]} if cases.pace_of(case) else {})},
            "expected": estimate.get("second_readings", 0) if cases.pace_of(case) else estimate["events_expected"],
        }
    threading.Thread(target=_run_work, args=(cfg, case_id), daemon=True).start()
    return _run_state(cfg, case_id)


GET_API = {
    "/api/meta": api_meta,
    "/api/overview": api_overview,
    "/api/people": api_people,
    "/api/person": api_person,
    "/api/me": api_me,
    "/api/person/timeline": api_person_timeline,
    "/api/activity/daily": api_daily,
    "/api/day": api_day,
    "/api/search": api_search,
    "/api/conversations": api_conversations,
    "/api/conversation": api_conversation,
    "/api/calls": api_calls,
    "/api/voicemails": api_voicemails,
    "/api/photos": api_photos,
    "/api/photos/months": api_photo_months,
    "/api/photos/points": api_photo_points,
    "/api/ask/status": api_ask_status,
    "/api/day/track": api_day_track,
    "/api/settings": api_settings,
    "/api/journeys": api_journeys,
    "/api/span": api_span,
    "/api/life": api_life,
    "/api/cases": api_cases,
    "/api/case": api_case,
    "/api/case/tidy": api_tidy,
    "/api/case/estimate": api_case_estimate,
    "/api/case/run": api_run,
    "/api/story/kinds": api_story_kinds,
}


POST_API = {"/api/settings": save_settings, "/api/case/verdict": save_verdict, "/api/case/tidy": save_tidy,
            "/api/case/run": save_run, "/api/story/draft": save_story_draft, "/api/story/create": save_story_create,
            "/api/me": save_me}


# ---------------------------------------------------------------- handler --

def is_loopback(host: str) -> bool:
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "FactoryDashboard"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    server: "DashboardServer"

    # -- plumbing ----------------------------------------------------------

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass  # request lines contain search terms and file paths: keep them off the terminal

    def _common_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")

    def _send_bytes(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self._common_headers()
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _send_error(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def _host_allowed(self) -> bool:
        """Refuse requests addressed to a name we do not answer to (DNS rebinding)."""
        if not self.server.loopback_only:
            return True
        header = self.headers.get("Host")
        if not header:
            return True
        header = header.strip().lower()
        if header.startswith("["):  # [::1]:8765
            host = header[1:].split("]", 1)[0]
        else:
            host = header.rsplit(":", 1)[0] if ":" in header else header
        return is_loopback(host) or host in self.server.allowed_hosts

    def _send_file(self, path: Path, ctype: str, download: bool = False, name: str | None = None) -> None:
        stat = path.stat()
        size = stat.st_size
        etag = f'"{stat.st_mtime_ns:x}-{size:x}"'
        headers = {"ETag": etag, "Cache-Control": "private, max-age=3600", "Accept-Ranges": "bytes"}
        if self.headers.get("If-None-Match") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self._common_headers()
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if download or not media.is_inline_safe(ctype):
            shown = name or path.name
            ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", shown) or "file"
            headers["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(shown)}"
            if not media.is_inline_safe(ctype) and not ctype.startswith("text/"):
                ctype = "application/octet-stream"
            elif ctype.startswith("text/"):
                ctype = "text/plain; charset=utf-8"
        if ctype != "application/pdf":
            headers["Content-Security-Policy"] = FILE_CSP
        span = None
        if_range = self.headers.get("If-Range")
        if if_range is None or if_range == etag:
            try:
                span = media.parse_range(self.headers.get("Range"), size)
            except media.MediaError as exc:
                self._send_bytes(exc.status, b"", ctype, {"Content-Range": f"bytes */{size}"})
                return
        first, last = span if span else (0, size - 1)
        length = max(last - first + 1, 0)
        self.send_response(HTTPStatus.PARTIAL_CONTENT if span else HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        if span:
            self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self._common_headers()
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command == "HEAD" or length == 0:
            return
        with open(path, "rb") as handle:
            handle.seek(first)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(256 * 1024, remaining))
                if not chunk:
                    self.close_connection = True  # the file shrank under us
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    # -- routes ------------------------------------------------------------

    def _static(self, name: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            return self._send_error(404, "Not found.")
        path = STATIC / name
        ctype = _STATIC_TYPES.get(path.suffix.lower())
        if ctype is None or not path.is_file():
            return self._send_error(404, "Not found.")
        body = path.read_bytes()
        stat = path.stat()
        etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
        headers = {"ETag": etag, "Cache-Control": "no-cache"}
        if name == "index.html":
            headers["Content-Security-Policy"] = page_csp(self.server.cfg)
        if self.headers.get("If-None-Match") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self._common_headers()
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_bytes(200, body, ctype, headers)

    def _media(self, route: str, p: Params) -> None:
        cfg = self.server.cfg
        source = media.resolve(cfg, p.text("path", 2000))
        if route == "/api/thumb":
            shown = media.thumbnail(cfg, source, p.integer("size", 320, 16, 4096))
            ctype = "image/jpeg" if shown != source else media.content_type(source)
            self._send_file(shown, ctype)
        elif route == "/api/audio":
            shown = media.playable_audio(cfg, source)
            ctype = "audio/wav" if shown != source else media.content_type(source)
            self._send_file(shown, ctype)
        else:
            self._send_file(source, media.content_type(source), download=p.flag("download"), name=source.name)

    def _handle(self) -> None:
        url = urlsplit(self.path)
        route = re.sub(r"/{2,}", "/", url.path) or "/"
        query = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=False).items()}
        if not self._host_allowed():
            self.close_connection = True
            return self._send_error(403, "This dashboard only answers to a loopback address. To reach it "
                                         "under another name, list that name in config.json under "
                                         'dashboard.allowed_hosts.')
        if self.command == "POST":
            return self._post(route)
        if route in ("/", "/index.html"):
            return self._static("index.html")
        if route.startswith("/static/"):
            return self._static(route[len("/static/"):])
        if route in ("/media", "/api/thumb", "/api/audio"):
            return self._media(route, Params(query))
        if route in GET_API:
            payload = GET_API[route](self.server.cfg, Params(query))
            if route == "/api/meta":
                payload["loopback"] = self.server.loopback_only
            return self._send_json(200, payload)
        if route == "/api/ask":
            self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
            self.send_header("Allow", "POST")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_error(404, "Not found.")

    def _post(self, route: str) -> None:
        self.close_connection = True  # simplest way to never leave an unread body on the socket
        if route not in POST_API and route != "/api/ask":
            return self._send_error(404, "Not found.")
        if self.headers.get("X-Requested-With") != CLIENT_HEADER or \
                not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return self._send_error(403, "This must come from the app's own page.")
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            return self._send_error(411, "Content-Length is required.")
        if length < 0 or length > MAX_POST:
            return self._send_error(413, "That request is too large.")
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._send_error(400, "The request body must be a JSON object.")
        if route in POST_API:
            try:
                return self._send_json(200, POST_API[route](self.server.cfg, body))
            except ApiError as exc:
                return self._send_error(exc.status, exc.message)
        self._send_json(200, api_ask(self.server.cfg, Params(body)))

    def _guarded(self) -> None:
        try:
            self._handle()
        except (ApiError, media.MediaError) as exc:
            self._send_error(exc.status, exc.message)
        except queries.NotFound as exc:
            self._send_error(404, str(exc))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True  # the browser went away (closed tab, cancelled seek)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            self.close_connection = True
            try:
                self._send_error(500, "The dashboard hit an unexpected error. The terminal running "
                                      "`factory dashboard` has the details.")
            except OSError:
                pass

    do_GET = do_HEAD = do_POST = _guarded


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, cfg: Config, host: str, port: int):
        self.cfg = cfg
        self.loopback_only = is_loopback(host)
        extra = (cfg.data.get("dashboard") or {}).get("allowed_hosts") or []
        self.allowed_hosts = {str(name).lower() for name in extra}
        if ":" in host:
            self.address_family = socket.AF_INET6
        super().__init__((host, port), Handler)

    def handle_error(self, request, client_address) -> None:
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        if ":" in host:
            host = f"[{host}]"
        return f"http://{host}:{port}/"


def make_server(cfg: Config, host: str = "127.0.0.1", port: int = 8765) -> DashboardServer:
    """Bind the dashboard without starting it. Use port 0 for any free port."""
    return DashboardServer(cfg, host, port)


def serve(cfg: Config, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    """Run the dashboard until Ctrl-C."""
    try:
        server = make_server(cfg, host, port)
    except OSError as exc:
        raise SystemExit(f"Cannot listen on {host}:{port}: {exc.strerror or exc}") from None
    if not server.loopback_only:
        print(
            f"WARNING: {host} is not a loopback address. Your messages, call log, voicemail and photos "
            "will be readable by anyone who can reach this machine on the network, with no password. "
            "Use --host 127.0.0.1 unless you mean that.",
            file=sys.stderr, flush=True,
        )
    print(f"Dashboard running at {server.url}  (Ctrl-C to stop)", flush=True)
    if open_browser:
        threading.Timer(0.4, webbrowser.open, [server.url]).start()

    def interrupt(signum, frame):  # `kill`, systemd and `docker stop` send SIGTERM, not Ctrl-C
        raise KeyboardInterrupt

    try:
        previous = signal.signal(signal.SIGTERM, interrupt)
    except ValueError:  # not the main thread: only Ctrl-C handling is available
        previous = None
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
    finally:
        server.server_close()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)

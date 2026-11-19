"""The "day document" behind the day replay: one day of the owner's life as plain data.

`day_track(con, date)` reads where the owner was (Timeline visits, moves and
path points, workout routes, photo GPS) and who they were in contact with, and
returns a JSON-ready dict that knows nothing about how it will be drawn. The
dashboard's canvas replay consumes it today; a globe renderer could consume the
same document later.

Conventions (the same as queries.py): the connection is read-only and its
session TimeZone is the owner's zone; every time is worked out in SQL, so
Python never converts a TIMESTAMPTZ; the date is always a bound parameter.

Times are "t": seconds of the wall clock since local midnight, 0..86400. On a
day the clocks change, `timezone_note` says so; points and events are still put
in the order they happened, and `t` never runs backwards through them.

A figure that was measured and a figure that is only a straight line between
two known spots are kept apart: `distance_recorded_km` against `distance_km`,
`km_measured` on each move, `unaccounted_h` beside `away_h`.
"""

from __future__ import annotations

import math

import duckdb

HOME_KM = 0.3          # a stop this close to home is home (the same rule as cases.Geo)
SAME_SPOT_KM = 0.15    # two visits this close together are the same spot
MERGE_GAP_S = 600      # ...and are one stay when no more than this separates them
MAX_POINTS = 5000
MAX_EVENTS = 2000
MAX_ACCURACY_M = 1000  # a fix vaguer than this would only draw a detour that never happened
RECORDED_GAP_S = 1200  # two positions further apart in time than this say nothing about the route between them
DAY_S = 86400

_TRACK_KINDS = ("path", "workout", "photo")
_ANCHORS = ("visit", "move")
_VEHICLE = {"IN_PASSENGER_VEHICLE": "in a vehicle", "WALKING": "on foot", "MOTORCYCLING": "by motorcycle",
            "FLYING": "by plane", "CYCLING": "by bicycle", "IN_BUS": "by bus", "IN_TRAIN": "by train"}

# The day as [ds, de) in the session time zone. Two bound parameters, both the date.
_DAY = "WITH d AS (SELECT CAST(? AS TIMESTAMPTZ) AS ds, CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY AS de)"


def _t(column: str) -> str:
    """Seconds of the local wall clock for a TIMESTAMPTZ column."""
    return (f"(date_part('hour', {column}) * 3600 + date_part('minute', {column}) * 60 "
            f"+ date_part('second', {column}))")


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, a)))


def _fetch(con, sql: str, date: str) -> list[tuple]:
    """Rows for one day, or nothing when the warehouse predates the table or view.

    Only a missing table, view or schema is forgiven. Anything else (a renamed
    column, a type error) is a bug and must surface as one.
    """
    try:
        return con.execute(sql, [date, date]).fetchall()
    except duckdb.CatalogException:
        return []


def empty_document(date: str) -> dict:
    return {
        "date": date, "timezone_note": None, "home": None,
        "points": [], "truncated": False, "stops": [], "moves": [],
        "events": [], "events_truncated": False,
        "bounds": None, "distance_km": 0.0, "distance_recorded_km": 0.0,
        "summary": {"first_t": None, "last_t": None, "stops": 0, "away_h": None, "unaccounted_h": None,
                    "far_km": None, "moved_km": None, "contacts": 0},
    }


# ------------------------------------------------------------------- where --

def _home(con) -> tuple[float, float] | None:
    """The ~100 m cell where the owner dwells most among visits labelled HOME, else among all visits."""
    try:
        cells = con.execute(
            """SELECT round(latitude, 3), round(longitude, 3),
                      coalesce(sum(epoch(coalesce(ended_at, started_at) - started_at)), 0) AS dwell,
                      coalesce(bool_or(label = 'HOME'), false)
               FROM mart.location WHERE kind = 'visit'
               GROUP BY 1, 2 ORDER BY dwell DESC, 1, 2"""
        ).fetchall()
    except duckdb.CatalogException:  # a warehouse built before locations existed
        return None
    pool = [c for c in cells if c[3]] or cells
    return (float(pool[0][0]), float(pool[0][1])) if pool else None


def _clock_note(con, date: str) -> str | None:
    (seconds,) = con.execute(
        "SELECT epoch(CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY) - epoch(CAST(? AS TIMESTAMPTZ))", [date, date]
    ).fetchone()
    if seconds is None or abs(seconds - DAY_S) < 1:
        return None
    return (f"The clocks changed on this day, which was {seconds / 3600:g} hours long. "
            "Times are shown as the clock read.")


def _place(city, region, country) -> str | None:
    return ", ".join(x for x in (city, region or country) if x) if city else None


def _stops(visits: list[tuple], home: tuple[float, float] | None) -> list[dict]:
    """Visits clipped to the day; back-to-back visits at one spot are one stay.

    `began_before` / `ends_after` say the stay was cut at midnight, so `from` or
    `to` is the edge of the day and not when the owner arrived or left.
    """
    stops: list[dict] = []
    for begin, end, lat, lon, label, city, region, country, before, after, *_ in visits:
        begin, end = int(begin), max(int(begin), int(end))
        km = _km(*home, lat, lon) if home else None
        at_home = km is not None and km < HOME_KM
        last = stops[-1] if stops else None
        if last and begin - last["to"] <= MERGE_GAP_S and (
                (at_home and last["home"]) or _km(last["lat"], last["lon"], lat, lon) < SAME_SPOT_KM):
            last["to"] = max(last["to"], end)
            last["ends_after"] = last["ends_after"] or bool(after)
            last["label"] = last["label"] or label
            last["place"] = last["place"] or _place(city, region, country)
            continue
        stops.append({"from": begin, "to": end, "lat": lat, "lon": lon, "place": _place(city, region, country),
                      "home": at_home, "label": label, "km_from_home": None if km is None else round(km, 2),
                      "began_before": bool(before), "ends_after": bool(after)})
    return stops


def _thin(points: list[list], cap: int) -> tuple[list[list], bool]:
    """At most `cap` points, taken evenly. Stop and move endpoints are kept when there is room for them."""
    if len(points) <= cap:
        return points, False
    anchors = {i for i, p in enumerate(points) if p[3] in _ANCHORS}
    if len(anchors) > cap // 2:
        anchors = set()
    rest = [i for i in range(len(points)) if i not in anchors]
    room = cap - len(anchors)
    step = (len(rest) - 1) / (room - 1)
    keep = anchors | {rest[round(k * step)] for k in range(room)}
    return [points[i] for i in sorted(keep)], True


def _shown(alias: str, hidden: bool) -> str:
    """SQL that leaves out the photos the owner has hidden, unless they are asked for."""
    return "" if hidden else f" AND NOT coalesce({alias}.hidden, false)"


def _union_seconds(spans: list[tuple[int, int]]) -> int:
    total, reach = 0, -1
    for begin, end in sorted(spans):
        begin = max(begin, reach)
        if end > begin:
            total += end - begin
            reach = end
    return total


# --------------------------------------------------------------------- who --

def _events(con, date: str, hidden: bool = False) -> list[dict]:
    """Everyone the owner was in contact with that day. Bursts in one thread within a minute are one event.

    Returned in the order things happened. `t` is the wall clock, held still
    where the clocks went back, so it never decreases down the list.
    """
    found: list[tuple] = []   # (instant, rank of the type, event)
    for t, direction, who, thread, key, kind, n, files, instant in _fetch(con, f"""{_DAY}
            SELECT arg_min({_t('m.sent_at')}, m.sent_at), m.direction, arg_min(m.sender_name, m.sent_at),
                   any_value(m.conversation), m.conversation_key, any_value(m.conversation_kind), count(*),
                   sum(coalesce(m.n_attachments, 0)), min(epoch(m.sent_at))
            FROM mart.message m, d
            WHERE m.kind = 'message' AND m.sent_at >= d.ds AND m.sent_at < d.de
            GROUP BY date_trunc('minute', m.sent_at), m.conversation_key, m.direction
            ORDER BY min(m.sent_at), m.conversation_key, m.direction""", date):
        found.append((instant, 0, {
            "t": int(t), "type": "message", "direction": direction,
            "who": who if direction == "in" else thread, "conversation_key": key, "n": int(n),
            "thread": thread, "group": kind == "group", "attachments": int(files or 0)}))
    for t, direction, who, person, seconds, instant in _fetch(con, f"""{_DAY}
            SELECT {_t('c.started_at')}, c.direction, c.party_name, coalesce(c.person_id, 'h:' || c.handle), c.duration_s,
                   epoch(c.started_at)
            FROM mart.call c, d WHERE c.started_at >= d.ds AND c.started_at < d.de
            ORDER BY c.started_at, c.call_id""", date):
        found.append((instant, 1, {
            "t": int(t), "type": "call", "direction": direction, "who": who, "person": person, "n": 1,
            "duration_s": None if seconds is None else int(seconds)}))
    for t, who, person, seconds, instant in _fetch(con, f"""{_DAY}
            SELECT {_t('v.received_at')}, v.party_name, coalesce(v.person_id, 'h:' || v.handle), v.duration_s,
                   epoch(v.received_at)
            FROM mart.voicemail v, d WHERE v.received_at >= d.ds AND v.received_at < d.de
            ORDER BY v.received_at, v.voicemail_id""", date):
        found.append((instant, 2, {
            "t": int(t), "type": "voicemail", "direction": "in", "who": who, "person": person, "n": 1,
            "duration_s": None if seconds is None else round(float(seconds))}))
    # Photos the owner has hidden stay out, as they do everywhere else in the dashboard, unless asked for.
    for t, n, located, instant in _fetch(con, f"""{_DAY}
            SELECT arg_min({_t('p.taken_at')}, p.taken_at), count(*), count(*) FILTER (WHERE p.has_gps),
                   min(epoch(p.taken_at))
            FROM mart.photo p, d WHERE p.taken_at >= d.ds AND p.taken_at < d.de{_shown('p', hidden)}
            GROUP BY date_trunc('minute', p.taken_at) ORDER BY min(p.taken_at)""", date):
        found.append((instant, 3, {
            "t": int(t), "type": "photo", "direction": None, "who": None, "n": int(n), "located": int(located)}))
    found.sort(key=lambda row: row[:2])
    out, clock = [], 0
    for _, _, event in found:
        event["t"] = clock = max(clock, event["t"])
        out.append(event)
    return out


def _fold(events: list[dict], bucket_s: int) -> list[dict]:
    """Merge message and photo events that fall in the same slice of the day and the same thread."""
    seen: dict[tuple, dict] = {}
    out: list[dict] = []
    for event in events:
        if event["type"] not in ("message", "photo"):
            out.append(event)
            continue
        key = (event["t"] // bucket_s, event["type"], event["direction"], event.get("conversation_key"))
        first = seen.get(key)
        if first is None:
            seen[key] = event = dict(event)
            out.append(event)
            continue
        first["n"] += event["n"]
        for extra in ("attachments", "located"):
            if extra in first:
                first[extra] += event.get(extra, 0)
    return out


def _cap_events(events: list[dict], cap: int) -> tuple[list[dict], bool]:
    for bucket_s in (300, 900, 3600):
        if len(events) <= cap:
            break
        events = _fold(events, bucket_s)
    return events[:cap], len(events) > cap


# ---------------------------------------------------------------- document --

def day_track(con, date: str, hidden: bool = False) -> dict:
    """One local day as an engine-neutral document: track points, stops, moves, contact events, totals.

    `date` is an already validated 'YYYY-MM-DD'. Never raises for a warehouse
    that lacks the location tables: those parts simply come back empty.
    `hidden` lets in the photos the owner has hidden (their events and their
    GPS fixes); like the rest of the dashboard, they are left out by default.
    """
    doc = empty_document(date)
    doc["timezone_note"] = _clock_note(con, date)
    home = _home(con)
    if home:
        doc["home"] = {"lat": home[0], "lon": home[1]}

    # A photo's fix counts only while a photo that is not hidden stands behind it.
    backed = "" if hidden else f"""
          AND (l.kind <> 'photo' OR EXISTS (
                SELECT 1 FROM mart.photo p
                WHERE p.taken_at = l.started_at AND round(p.latitude, 5) = l.latitude
                  AND round(p.longitude, 5) = l.longitude{_shown('p', hidden)}))"""
    # Every query also returns the true instant (epoch seconds), which orders the points on a day the clocks go back.
    fixes = _fetch(con, f"""{_DAY}
        SELECT {_t('l.started_at')}, l.latitude, l.longitude, l.kind, epoch(l.started_at)
        FROM mart.location l, d
        WHERE l.kind IN ('path', 'workout', 'photo') AND l.started_at >= d.ds AND l.started_at < d.de
          AND (l.accuracy_m IS NULL OR l.accuracy_m <= {MAX_ACCURACY_M}){backed}
        ORDER BY l.started_at, l.kind""", date)
    visits = _fetch(con, f"""{_DAY}
        SELECT CASE WHEN l.started_at < d.ds THEN 0 ELSE {_t('l.started_at')} END,
               CASE WHEN coalesce(l.ended_at, l.started_at) >= d.de THEN {DAY_S}
                    ELSE {_t('coalesce(l.ended_at, l.started_at)')} END,
               l.latitude, l.longitude, l.label, l.city, l.region, l.country,
               l.started_at < d.ds, coalesce(l.ended_at, l.started_at) > d.de,
               epoch(greatest(l.started_at, d.ds)), epoch(least(coalesce(l.ended_at, l.started_at), d.de))
        FROM mart.location l, d
        WHERE l.kind = 'visit' AND l.started_at < d.de
          AND (coalesce(l.ended_at, l.started_at) > d.ds OR l.started_at >= d.ds)
        ORDER BY l.started_at, coalesce(l.ended_at, l.started_at)""", date)
    # A move's distance and far end live in the staged row's JSON, not in the mart.
    moved = _fetch(con, f"""{_DAY}
        SELECT DISTINCT ON (o.started_at)
               o.started_at >= d.ds, coalesce(o.ended_at, o.started_at) < d.de,
               {_t('o.started_at')}, {_t('coalesce(o.ended_at, o.started_at)')},
               o.latitude, o.longitude, o.label,
               TRY_CAST(json_extract_string(o.extra, '$.distance_m') AS DOUBLE),
               TRY_CAST(json_extract_string(o.extra, '$.end_latitude') AS DOUBLE),
               TRY_CAST(json_extract_string(o.extra, '$.end_longitude') AS DOUBLE),
               epoch(greatest(o.started_at, d.ds)), epoch(least(coalesce(o.ended_at, o.started_at), d.de))
        FROM stg.location_obs o, d
        WHERE o.kind = 'move' AND o.started_at < d.de AND coalesce(o.ended_at, o.started_at) > d.ds
          AND o.latitude BETWEEN -90 AND 90 AND o.longitude BETWEEN -180 AND 180
        ORDER BY o.started_at, json_extract_string(o.extra, '$.distance_m') IS NULL""", date)

    # Every known position, in the order it happened. At the same instant, what ends there comes before
    # what starts there. Each entry is (instant, rank, t, lat, lon, kind).
    ranked: list[tuple] = [(at, 1, int(t), round(lat, 5), round(lon, 5), kind) for t, lat, lon, kind, at in fixes]
    stops = _stops(visits, home)
    for begin, end, lat, lon, *_, began_at, ended_at in visits:
        begin, end = int(begin), max(int(begin), int(end))
        ranked.append((began_at, 2, begin, round(lat, 5), round(lon, 5), "visit"))
        if end > begin:
            ranked.append((ended_at, 0, end, round(lat, 5), round(lon, 5), "visit"))
    moves: list[dict] = []
    for (starts_today, ends_today, begin, end, lat, lon, label, metres, end_lat, end_lon,
         began_at, ended_at) in moved:
        begin = int(begin) if starts_today else 0
        end = max(begin, int(end)) if ends_today else DAY_S
        far_end = end_lat is not None and end_lon is not None and -90 <= end_lat <= 90 and -180 <= end_lon <= 180
        measured = bool(metres and metres > 0)
        # Without a recorded distance the best that can be said is the straight line between the two ends.
        km = metres / 1000 if measured else (_km(lat, lon, end_lat, end_lon) if far_end else None)
        # km is for the whole move, also when midnight cuts it: began_before / ends_after say so.
        moves.append({"from": begin, "to": end, "km": None if km is None else round(km, 2), "km_measured": measured,
                      "how": _VEHICLE.get(label or "", (label or "moving").replace("_", " ").lower()),
                      "began_before": not starts_today, "ends_after": not ends_today})
        if starts_today:
            ranked.append((began_at, 2, begin, round(lat, 5), round(lon, 5), "move"))
        if ends_today and far_end and end > begin:
            ranked.append((ended_at, 0, end, round(end_lat, 5), round(end_lon, 5), "move"))
    ranked.sort(key=lambda p: p[:2])

    points: list[list] = []
    instants: list[float] = []   # when each point truly was, beside it
    index: dict[tuple, int] = {}
    clock = 0
    for instant, _, t, lat, lon, kind in ranked:
        t = clock = max(clock, t)  # the wall clock, held still where it went back
        at = index.get((t, lat, lon))
        if at is None:
            index[(t, lat, lon)] = len(points)
            points.append([t, lat, lon, kind])
            instants.append(instant)
        elif points[at][3] in _ANCHORS and kind in _TRACK_KINDS:
            points[at][3] = kind  # a recorded fix says more than the stop's own corner
    # Two distances. `distance` is the straight line through every known position, guesses included.
    # `recorded` counts only the legs the replay draws solid: close in time, and at least one end a recorded fix.
    distance = recorded = 0.0
    for i in range(len(points) - 1):
        a, b = points[i], points[i + 1]
        leg = _km(a[1], a[2], b[1], b[2])
        distance += leg
        if instants[i + 1] - instants[i] <= RECORDED_GAP_S and (a[3] in _TRACK_KINDS or b[3] in _TRACK_KINDS):
            recorded += leg
    far = [_km(*home, p[1], p[2]) for p in points] + [_km(*home, s["lat"], s["lon"]) for s in stops] if home else []
    spots = [(p[1], p[2]) for p in points] + [(s["lat"], s["lon"]) for s in stops]
    points, truncated = _thin(points, MAX_POINTS)

    events, events_truncated = _cap_events(_events(con, date, hidden), MAX_EVENTS)

    # "Active" means something happened: a contact, a recorded fix, a departure or an arrival.
    # Simply being somewhere at midnight is not activity.
    active = [e["t"] for e in events] + [p[0] for p in points if p[3] != "visit"]
    active += [s["to"] for s in stops[:-1]] + [s["from"] for s in stops[1:]]
    away = [(s["from"], s["to"]) for s in stops if not s["home"]] + [(m["from"], m["to"]) for m in moves]
    placed = [(s["from"], s["to"]) for s in stops] + [(m["from"], m["to"]) for m in moves]
    # A move cut by midnight is left out of the day's total: how much of it belongs to this day is not known.
    measured_km = [m["km"] for m in moves if m["km_measured"] and not (m["began_before"] or m["ends_after"])]
    located = bool(home and (stops or moves))

    doc.update({
        "points": points, "truncated": truncated, "stops": stops, "moves": moves,
        "events": events, "events_truncated": events_truncated,
        "distance_km": round(float(distance), 2), "distance_recorded_km": round(float(recorded), 2),
        "bounds": {"south": min(s[0] for s in spots), "west": min(s[1] for s in spots),
                   "north": max(s[0] for s in spots), "east": max(s[1] for s in spots)} if spots else None,
    })
    doc["summary"] = {
        "first_t": min(active) if active else None,
        "last_t": max(active) if active else None,
        "stops": sum(1 for s in stops if not s["home"]),
        # Away is what the stops and moves prove. The hours no stop or move covers could be either,
        # so away_h is a lower bound whenever unaccounted_h is more than a few minutes.
        "away_h": round(_union_seconds(away) / 3600, 2) if located else None,
        "unaccounted_h": round(max(0, DAY_S - _union_seconds(placed)) / 3600, 2) if located else None,
        "far_km": round(max(far), 2) if far else None,
        "moved_km": round(sum(measured_km), 2) if measured_km else None,  # measured moves only, never a straight line
        "contacts": len({e.get("thread") or e["who"] or e.get("conversation_key") or e.get("person")
                         for e in events if e["type"] != "photo"} - {None}),
    }
    return doc

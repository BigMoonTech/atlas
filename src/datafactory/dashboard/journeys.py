"""Journeys, places and anniversaries: the shape of a life, read from every position on record.

Nothing here needs a model. A journey is simply a run of days spent away from
home, found from Timeline visits and paths, workout routes and the GPS in
photos, so it reaches back as far as the oldest located photo.

    journeys(con)            every outing and trip, newest first
    span(con, start, end)    one journey (or one day) as a single replayable document
    places(con)              everywhere the owner has been, for the globe
    on_this_day(con, date)   what the same calendar day held in other years

All of these take an open read-only connection whose session time zone is the
owner's, and return JSON-ready values.
"""

from __future__ import annotations

from datetime import date as Date
from datetime import timedelta

import duckdb

from . import track

OUTING_KM = 30     # a day this far from home is an outing
TRIP_KM = 150      # this far, or overnight, and it is a trip
MAX_SPAN_DAYS = 31
MAX_PHOTOS = 600


def _homes(con) -> tuple[dict[str, tuple[float, float]], tuple[float, float] | None]:
    """Home for each year (people move): the roughly 1 km cell seen on the most days."""
    try:
        found = con.execute(
            """SELECT strftime(started_at, '%Y'), round(latitude, 2), round(longitude, 2),
                      count(DISTINCT strftime(started_at, '%Y-%m-%d')) AS n
               FROM core.location GROUP BY 1, 2, 3"""
        ).fetchall()
    except duckdb.CatalogException:
        return {}, None
    best: dict[str, tuple] = {}
    total: dict[tuple, int] = {}
    for year, lat, lon, n in found:
        total[(lat, lon)] = total.get((lat, lon), 0) + n
        if year not in best or n > best[year][0]:
            best[year] = (n, lat, lon)
    overall = max(total, key=total.get) if total else None
    # A year known only from a handful of days cannot say by itself where home was. If its most-seen spot is
    # near somewhere that was home in a well-recorded year, that was home then too (an earlier address,
    # not a trip); otherwise fall back to the lifetime answer.
    known = [(lat, lon) for n, lat, lon in best.values() if n >= 20] + ([overall] if overall else [])
    homes = {}
    for year, (n, lat, lon) in best.items():
        nearest = min(known, key=lambda home: track._km(home[0], home[1], lat, lon))
        homes[year] = (lat, lon) if n >= 20 else nearest if track._km(nearest[0], nearest[1], lat, lon) < 100 else overall
    return homes, overall


def _name(city, region, country) -> str | None:
    return ", ".join(x for x in (city, region if country == "US" or not country else country) if x) or None


def journeys(con, min_km: float = OUTING_KM) -> dict:
    """Every run of days away from home, newest first."""
    homes, overall = _homes(con)
    if not overall:
        return {"journeys": [], "years": [], "home_known": False}
    days: dict[str, dict] = {}
    for day, lat, lon, city, region, country in con.execute(
        """SELECT strftime(started_at, '%Y-%m-%d'), latitude, longitude, city, region, country
           FROM mart.location ORDER BY started_at"""
    ).fetchall():
        home = homes.get(day[:4]) or overall
        km = track._km(home[0], home[1], lat, lon)
        seen = days.setdefault(day, {"far": 0.0, "where": None, "at": None, "places": {}, "n": 0})
        seen["n"] += 1
        place = _name(city, region, country)
        if km > seen["far"]:
            seen.update(far=km, where=place, at=(lat, lon))
        if km >= min_km * 0.6 and place:
            seen["places"].setdefault(place, None)
    counts = {day: (photos, contacts) for day, photos, contacts in con.execute(
        """SELECT d, sum(p), sum(c) FROM (
             SELECT strftime(taken_at, '%Y-%m-%d') AS d, count(*) AS p, 0 AS c FROM mart.photo
             WHERE taken_at IS NOT NULL GROUP BY 1
             UNION ALL SELECT strftime("at", '%Y-%m-%d'), 0, count(*) FROM mart.event GROUP BY 1
           ) GROUP BY 1"""
    ).fetchall()}
    away = sorted(day for day, seen in days.items() if seen["far"] >= min_km)
    runs: list[list[str]] = []
    for day in away:
        if runs:
            gap = (Date.fromisoformat(day) - Date.fromisoformat(runs[-1][-1])).days
            between = [(Date.fromisoformat(runs[-1][-1]) + timedelta(days=k)).isoformat() for k in range(1, gap)]
            # Days in between with no position at all do not show a return home; bridge up to two of them.
            if gap == 1 or (gap <= 3 and not any(d in days for d in between)):
                runs[-1].append(day)
                continue
        runs.append([day])
    out = []
    for run in runs:
        start, end = run[0], run[-1]
        span = [(Date.fromisoformat(start) + timedelta(days=k)).isoformat()
                for k in range((Date.fromisoformat(end) - Date.fromisoformat(start)).days + 1)]
        top = max(run, key=lambda d: days[d]["far"])
        places: dict[str, None] = {}
        for day in run:
            places.update(days[day]["places"])
        far = days[top]["far"]
        out.append({
            "id": f"{start}_{end}", "start": start, "end": end, "days": len(span),
            # One lone position (a single photo, say) is a glimpse of having been somewhere, not a trip to replay.
            "kind": "glimpse" if sum(days[d]["n"] for d in run) < 2 else "trip" if len(span) > 1 or far >= TRIP_KM else "outing",
            "far_km": round(far, 1), "title": days[top]["where"] or f"{far:.0f} km from home",
            "lat": days[top]["at"][0], "lon": days[top]["at"][1], "places": list(places)[:8],
            "photos": int(sum(counts.get(d, (0, 0))[0] for d in span)),
            "contacts": int(sum(counts.get(d, (0, 0))[1] for d in span)),
            "points": sum(days[d]["n"] for d in run),
        })
    out.reverse()
    years: dict[str, dict] = {}
    for j in out:
        y = years.setdefault(j["start"][:4], {"year": j["start"][:4], "trips": 0, "outings": 0, "glimpses": 0, "days": 0, "far_km": 0.0})
        y[j["kind"] + "s"] += 1
        y["days"] += j["days"]
        y["far_km"] = max(y["far_km"], j["far_km"])
    return {"journeys": out, "years": sorted(years.values(), key=lambda y: y["year"], reverse=True), "home_known": True}


def span(con, start: str, end: str, hidden: bool = False) -> dict:
    """One or more consecutive days as a single document: the day documents joined end to end
    (t counts seconds from the first midnight), plus the located photos taken along the way."""
    first, last = Date.fromisoformat(start), Date.fromisoformat(end)
    if last < first:
        first, last = last, first
    last = min(last, first + timedelta(days=MAX_SPAN_DAYS - 1))
    dates = [(first + timedelta(days=k)).isoformat() for k in range((last - first).days + 1)]
    doc = {"start": dates[0], "end": dates[-1], "days": dates, "home": None, "points": [], "stops": [], "moves": [],
           "events": [], "photos": [], "bounds": None, "distance_km": 0.0, "truncated": False}
    for index, day in enumerate(dates):
        one, shift = track.day_track(con, day, hidden), index * track.DAY_S
        doc["home"] = doc["home"] or one["home"]
        doc["truncated"] = doc["truncated"] or one["truncated"]
        doc["distance_km"] += one.get("distance_recorded_km") or one.get("distance_km") or 0.0
        doc["points"] += [[p[0] + shift, *p[1:]] for p in one["points"]]
        for kind in ("stops", "moves"):
            for item in one[kind]:
                item = {**item, "from": item["from"] + shift, "to": item["to"] + shift}
                previous = doc[kind][-1] if doc[kind] else None
                if (kind == "stops" and previous and item.get("began_before") and previous.get("ends_after")
                        and track._km(previous["lat"], previous["lon"], item["lat"], item["lon"]) < track.SAME_SPOT_KM):
                    previous.update(to=item["to"], ends_after=item.get("ends_after"))  # one night, not two stays
                else:
                    doc[kind].append(item)
        doc["events"] += [{**event, "t": event["t"] + shift} for event in one["events"]]
        if one["bounds"]:
            b, o = doc["bounds"], one["bounds"]
            doc["bounds"] = o if not b else {"south": min(b["south"], o["south"]), "west": min(b["west"], o["west"]),
                                             "north": max(b["north"], o["north"]), "east": max(b["east"], o["east"])}
    try:
        doc["photos"] = [
            {"t": round(t), "lat": lat, "lon": lon, "path": path, "kind": kind, "device": device, "id": asset}
            for t, lat, lon, path, kind, device, asset in con.execute(
                f"""SELECT epoch(taken_at) - epoch(CAST(? AS TIMESTAMPTZ)), latitude, longitude, home_path, kind,
                           device_id, asset_id
                    FROM mart.photo
                    WHERE has_gps AND home_path IS NOT NULL AND taken_at >= CAST(? AS TIMESTAMPTZ)
                      AND taken_at < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY {'' if hidden else 'AND NOT coalesce(hidden, FALSE)'}
                    ORDER BY taken_at LIMIT {MAX_PHOTOS}""",
                [dates[0], dates[0], dates[-1]],
            ).fetchall()]
    except duckdb.CatalogException:
        pass
    for photo in doc["photos"]:  # a photo is a position too: let the frame include it
        b = doc["bounds"] or {"south": photo["lat"], "west": photo["lon"], "north": photo["lat"], "east": photo["lon"]}
        doc["bounds"] = {"south": min(b["south"], photo["lat"]), "west": min(b["west"], photo["lon"]),
                         "north": max(b["north"], photo["lat"]), "east": max(b["east"], photo["lon"])}
    doc["distance_km"] = round(doc["distance_km"], 1)
    return doc


def places(con, limit: int = 4000) -> dict:
    """Everywhere on record, as roughly 10 km cells with how many days were spent there."""
    try:
        found = con.execute(
            f"""SELECT round(latitude, 1), round(longitude, 1), count(DISTINCT strftime(started_at, '%Y-%m-%d')) AS n,
                       min(strftime(started_at, '%Y')), max(strftime(started_at, '%Y')),
                       any_value(city), any_value(region), any_value(country)
                FROM mart.location GROUP BY 1, 2 ORDER BY n DESC LIMIT {int(limit)}"""
        ).fetchall()
        totals = con.execute(
            """SELECT count(DISTINCT strftime(started_at, '%Y-%m-%d')), count(DISTINCT country),
                      count(DISTINCT CASE WHEN country = 'US' THEN region END), count(DISTINCT city),
                      strftime(min(started_at), '%Y-%m-%d'), strftime(max(started_at), '%Y-%m-%d')
               FROM mart.location WHERE started_at > TIMESTAMPTZ '2001-01-01'"""
        ).fetchone()
    except duckdb.CatalogException:
        return {"places": [], "totals": None}
    return {
        "places": [{"lat": lat, "lon": lon, "days": n, "first": first, "last": last, "name": _name(city, region, country)}
                   for lat, lon, n, first, last, city, region, country in found],
        "totals": {"days": totals[0], "countries": totals[1], "states": totals[2], "towns": totals[3],
                   "first": totals[4], "last": totals[5]},
    }


def on_this_day(con, today: str) -> list[dict]:
    """The same month and day in every other year that has anything on record."""
    month_day = today[5:]
    try:
        found = con.execute(
            """SELECT d, sum(m), sum(c), sum(p) FROM (
                 SELECT strftime("at", '%Y-%m-%d') AS d, count(*) FILTER (WHERE event = 'message') AS m,
                        count(*) FILTER (WHERE event <> 'message') AS c, 0 AS p
                 FROM mart.event WHERE strftime("at", '%m-%d') = ? GROUP BY 1
                 UNION ALL
                 SELECT strftime(taken_at, '%Y-%m-%d'), 0, 0, count(*) FROM mart.photo
                 WHERE strftime(taken_at, '%m-%d') = ? GROUP BY 1
               ) WHERE d < ? GROUP BY 1 ORDER BY 1 DESC""",
            [month_day, month_day, today],
        ).fetchall()
    except duckdb.CatalogException:
        return []
    where = {}
    try:
        for day, city, region, country in con.execute(
            """SELECT strftime(day, '%Y-%m-%d'), city, region, country FROM mart.day_place
               WHERE strftime(day, '%m-%d') = ? AND city IS NOT NULL ORDER BY n_points""",
            [month_day],
        ).fetchall():
            where[day] = _name(city, region, country)
    except duckdb.CatalogException:
        pass
    return [{"date": day, "years_ago": int(today[:4]) - int(day[:4]), "messages": int(m), "calls": int(c),
             "photos": int(p), "place": where.get(day)} for day, m, c, p in found]

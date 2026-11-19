"""Read-only queries behind the dashboard's JSON endpoints.

Every function takes an open read-only DuckDB connection and plain, already
validated arguments, and returns JSON-ready dicts and lists. All values that
come from the browser are bound as parameters; the only text spliced into SQL
is chosen from fixed tables in this file.

Timestamps are formatted in SQL (in the session time zone, which the caller
sets to the factory's configured zone), so no TIMESTAMPTZ value ever has to be
converted by Python.
"""

from __future__ import annotations

import re

PID = "coalesce(person_id, 'h:' || handle)"  # a resolved person, or a bare handle


class NotFound(LookupError):
    pass


def ts(column: str) -> str:
    return f"strftime({column}, '%Y-%m-%d %H:%M:%S')"


def rows(con, sql: str, params: list | tuple = ()) -> list[dict]:
    cursor = con.execute(sql, list(params))
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def one(con, sql: str, params: list | tuple = ()) -> dict | None:
    found = rows(con, sql, params)
    return found[0] if found else None


def _between(column: str, since: str | None, until: str | None, where: list, params: list) -> None:
    """Both ends inclusive: `until` covers that whole day."""
    if since:
        where.append(f"{column} >= CAST(? AS TIMESTAMPTZ)")
        params.append(since)
    if until:
        where.append(f"{column} < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY")
        params.append(until)


def _text_match(columns: list[str], text: str, where: list, params: list, handle: str | None = None) -> None:
    """Case-insensitive substring match on any column; digits also match a phone handle."""
    needle = text.strip().lower()
    if not needle:
        return
    tests = [f"contains(lower(coalesce({c}, '')), ?)" for c in columns]
    params += [needle] * len(columns)
    digits = re.sub(r"\D", "", needle)
    if handle and len(digits) >= 3 and not re.search(r"[a-z@]", needle):
        tests.append(f"contains(coalesce({handle}, ''), ?)")
        params.append(digits)
    where.append("(" + " OR ".join(tests) + ")")


def _where(clauses: list[str]) -> str:
    return ("WHERE " + " AND ".join(clauses)) if clauses else ""


def _total(found: list[dict]) -> int:
    return int(found[0]["_total"]) if found else 0


def _strip(found: list[dict], *keys: str) -> list[dict]:
    for row in found:
        for key in keys:
            row.pop(key, None)
    return found


# --------------------------------------------------------------- overview --

_MONTHLY = f"""
    SELECT strftime(m, '%Y-%m') AS month,
           count(*) FILTER (WHERE k = 'msg_in')    AS msg_in,
           count(*) FILTER (WHERE k = 'msg_out')   AS msg_out,
           count(*) FILTER (WHERE k = 'call')      AS calls,
           count(*) FILTER (WHERE k = 'voicemail') AS voicemails
    FROM ev WHERE m IS NOT NULL GROUP BY m ORDER BY m
"""


def overview(con) -> dict:
    totals = one(
        con,
        f"""SELECT
              (SELECT count(*) FROM mart.message WHERE kind = 'message')            AS messages,
              (SELECT count(*) FROM mart.message WHERE kind = 'message' AND direction = 'in')  AS messages_in,
              (SELECT count(*) FROM mart.message WHERE kind = 'message' AND direction = 'out') AS messages_out,
              (SELECT count(*) FROM core.conversation)                              AS conversations,
              (SELECT count(*) FROM core.person)                                    AS people,
              (SELECT count(*) FROM mart.call)                                      AS calls,
              (SELECT count(*) FROM mart.voicemail)                                 AS voicemails,
              (SELECT count(*) FROM mart.photo)                                     AS photos,
              (SELECT count(*) FROM mart.photo WHERE has_gps)                       AS photos_with_gps,
              (SELECT count(*) FROM mart.attachment)                                AS attachments,
              (SELECT count(*) FROM core.file)                                      AS files,
              (SELECT {ts('min("at")')} FROM mart.event)                              AS first_at,
              (SELECT {ts('max("at")')} FROM mart.event)                              AS last_at""",
    )
    coverage = rows(
        con,
        f"""WITH seen AS (
              SELECT unnest(seen_on) AS device, 'messages' AS what, sent_at AS t
              FROM mart.message WHERE kind = 'message'
              UNION ALL SELECT unnest(seen_on), 'calls', started_at FROM mart.call
              UNION ALL SELECT unnest(seen_on), 'voicemails', received_at FROM mart.voicemail
              UNION ALL SELECT device_id, 'photos', taken_at FROM mart.photo
            )
            SELECT device, what, count(*) AS n, {ts('min(t)')} AS first_at, {ts('max(t)')} AS last_at
            FROM seen GROUP BY device, what
            ORDER BY device, CASE what WHEN 'messages' THEN 1 WHEN 'calls' THEN 2
                                       WHEN 'voicemails' THEN 3 ELSE 4 END""",
    )
    snapshots = rows(
        con,
        f"""SELECT device_id AS device, source_type AS source, {ts('registered_at')} AS registered_at,
                   {ts('loaded_at')} AS loaded_at, n_messages, n_contacts, n_calls, n_voicemails,
                   n_files, n_photos, n_attachments
            FROM meta.snapshot ORDER BY device_id, registered_at, source_type""",
    )
    monthly = rows(
        con,
        f"""WITH ev AS (
              SELECT date_trunc('month', sent_at) AS m,
                     CASE direction WHEN 'out' THEN 'msg_out' ELSE 'msg_in' END AS k
              FROM mart.message WHERE kind = 'message'
              UNION ALL SELECT date_trunc('month', started_at), 'call' FROM mart.call
              UNION ALL SELECT date_trunc('month', received_at), 'voicemail' FROM mart.voicemail
            ) {_MONTHLY}""",
    )
    return {"totals": totals, "coverage": coverage, "snapshots": snapshots, "monthly": monthly}


# ----------------------------------------------------------------- people --

_PEOPLE_SORT = {
    "last": "last_at DESC NULLS LAST, lower(name), pid",
    "name": "lower(name), pid",
    "messages": "n_messages DESC, lower(name), pid",
    "calls": "n_calls DESC, lower(name), pid",
}

_PEOPLE = f"""
    WITH conv AS (
        SELECT conversation_key, any_value(conversation_kind) AS kind, count(*) AS n,
               min(sent_at) AS first_at, max(sent_at) AS last_at
        FROM mart.message WHERE kind = 'message' GROUP BY conversation_key
    ), party AS (
        SELECT {PID} AS pid, party_name AS name, handle, conversation_key
        FROM mart.conversation_party
    ), parts AS (
        SELECT p.pid, any_value(p.name) AS name,
               coalesce(sum(c.n) FILTER (WHERE c.kind = 'direct'), 0) AS n_messages,
               count(DISTINCT c.conversation_key) FILTER (WHERE c.kind = 'group') AS n_groups,
               0 AS n_calls, 0 AS n_voicemails,
               min(c.first_at) FILTER (WHERE c.kind = 'direct') AS first_at,
               max(c.last_at) FILTER (WHERE c.kind = 'direct') AS last_at
        FROM party p JOIN conv c USING (conversation_key) GROUP BY p.pid
        UNION ALL
        SELECT {PID}, any_value(party_name), 0, 0, count(*), 0, min(started_at), max(started_at)
        FROM mart.call WHERE handle IS NOT NULL GROUP BY 1
        UNION ALL
        SELECT {PID}, any_value(party_name), 0, 0, 0, count(*), min(received_at), max(received_at)
        FROM mart.voicemail WHERE handle IS NOT NULL GROUP BY 1
    ), handles AS (
        SELECT pid, string_agg(DISTINCT handle, ' ') AS handles FROM (
            SELECT pid, handle FROM party
            UNION ALL SELECT {PID}, handle FROM mart.call WHERE handle IS NOT NULL
            UNION ALL SELECT {PID}, handle FROM mart.voicemail WHERE handle IS NOT NULL
            UNION ALL SELECT person_id, handle FROM core.person_handle
        ) GROUP BY pid
    ), people AS (
        SELECT pid, any_value(name) AS name,
               CAST(sum(n_messages) AS BIGINT) AS n_messages, CAST(sum(n_groups) AS BIGINT) AS n_groups,
               CAST(sum(n_calls) AS BIGINT) AS n_calls, CAST(sum(n_voicemails) AS BIGINT) AS n_voicemails,
               min(first_at) AS first_at, max(last_at) AS last_at
        FROM parts GROUP BY pid
    )
"""


def people(con, q: str = "", sort: str = "last", limit: int = 50, offset: int = 0) -> dict:
    where, params = [], []
    _text_match(["p.name", "h.handles"], q, where, params, handle="h.handles")
    order = _PEOPLE_SORT.get(sort, _PEOPLE_SORT["last"])
    found = rows(
        con,
        f"""{_PEOPLE}
            SELECT p.pid AS id, p.name, p.n_messages, p.n_groups, p.n_calls, p.n_voicemails,
                   {ts('p.first_at')} AS first_at, {ts('p.last_at')} AS last_at,
                   NOT starts_with(p.pid, 'h:') AS in_contacts, count(*) OVER () AS _total
            FROM people p LEFT JOIN handles h USING (pid)
            {_where(where)} ORDER BY {order} LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    )
    return {"total": _total(found), "limit": limit, "offset": offset, "items": _strip(found, "_total")}


_PERSON_KEYS = f"""
    SELECT DISTINCT cp.conversation_key
    FROM mart.conversation_party cp JOIN core.conversation c USING (conversation_key)
    WHERE coalesce(cp.person_id, 'h:' || cp.handle) = ? AND (c.kind = 'direct' OR ?)
"""


def person(con, pid: str, groups: bool = False) -> dict:
    if pid.startswith("h:"):
        name, handles = pid[2:], [pid[2:]]
    else:
        card = one(con, "SELECT display_name FROM core.person WHERE person_id = ?", [pid])
        if card is None:
            raise NotFound("No such person in the warehouse.")
        name = card["display_name"]
        handles = [r["handle"] for r in rows(
            con, "SELECT handle FROM core.person_handle WHERE person_id = ? ORDER BY handle", [pid])]
    totals = one(
        con,
        f"""WITH keys AS ({_PERSON_KEYS}), ev AS (
              SELECT sent_at AS t, 'msg_' || direction AS k FROM mart.message
              WHERE kind = 'message' AND conversation_key IN (SELECT conversation_key FROM keys)
              UNION ALL SELECT started_at, 'call' FROM mart.call WHERE {PID} = ?
              UNION ALL SELECT received_at, 'voicemail' FROM mart.voicemail WHERE {PID} = ?
            )
            SELECT count(*) FILTER (WHERE k = 'msg_in') AS msg_in,
                   count(*) FILTER (WHERE k = 'msg_out') AS msg_out,
                   count(*) FILTER (WHERE k = 'call') AS calls,
                   count(*) FILTER (WHERE k = 'voicemail') AS voicemails,
                   {ts('min(t)')} AS first_at, {ts('max(t)')} AS last_at
            FROM ev""",
        [pid, groups, pid, pid],
    )
    monthly = rows(
        con,
        f"""WITH keys AS ({_PERSON_KEYS}), ev AS (
              SELECT date_trunc('month', sent_at) AS m,
                     CASE direction WHEN 'out' THEN 'msg_out' ELSE 'msg_in' END AS k
              FROM mart.message
              WHERE kind = 'message' AND conversation_key IN (SELECT conversation_key FROM keys)
              UNION ALL SELECT date_trunc('month', started_at), 'call' FROM mart.call WHERE {PID} = ?
              UNION ALL SELECT date_trunc('month', received_at), 'voicemail' FROM mart.voicemail WHERE {PID} = ?
            ) {_MONTHLY}""",
        [pid, groups, pid, pid],
    )
    conversations = rows(
        con,
        f"""SELECT c.conversation_key AS key, c.title, c.kind, c.n_messages,
                   {ts('c.first_at')} AS first_at, {ts('c.last_at')} AS last_at
            FROM core.conversation c
            WHERE c.conversation_key IN ({_PERSON_KEYS})
            ORDER BY c.kind = 'direct' DESC, c.last_at DESC LIMIT 200""",
        [pid, True],
    )
    return {"id": pid, "name": name, "handles": handles, "in_contacts": not pid.startswith("h:"),
            "groups": groups, "totals": totals, "monthly": monthly, "conversations": conversations}


_EVENT_TYPES = ("message", "call", "voicemail")


def person_timeline(
    con, pid: str, since: str | None = None, until: str | None = None, groups: bool = False,
    types: tuple[str, ...] = _EVENT_TYPES, newest_first: bool = False, limit: int = 100, offset: int = 0,
) -> dict:
    """One person's messages, calls and voicemails merged into a single dated stream."""
    wanted = [t for t in _EVENT_TYPES if t in types] or list(_EVENT_TYPES)
    where, params = ["event IN (" + ", ".join("?" for _ in wanted) + ")"], [pid, groups, pid, pid, *wanted]
    _between("ev.t", since, until, where, params)
    direction = "DESC" if newest_first else "ASC"
    found = rows(
        con,
        f"""WITH keys AS ({_PERSON_KEYS}), ev AS (
              SELECT sent_at AS t, 'message' AS event, direction, kind, sender_name AS who, body AS text,
                     message_id AS id, conversation_key, conversation, conversation_kind, n_attachments,
                     CAST(NULL AS DOUBLE) AS duration_s, CAST(NULL AS VARCHAR) AS audio_path
              FROM mart.message WHERE conversation_key IN (SELECT conversation_key FROM keys)
              UNION ALL
              SELECT started_at, 'call', direction, NULL, party_name, NULL, call_id, NULL, NULL, NULL, NULL,
                     CAST(duration_s AS DOUBLE), NULL
              FROM mart.call WHERE {PID} = ?
              UNION ALL
              SELECT received_at, 'voicemail', 'in', NULL, party_name, transcript, voicemail_id, NULL, NULL,
                     NULL, NULL, duration_s, audio_home_path
              FROM mart.voicemail WHERE {PID} = ?
            )
            SELECT {ts('ev.t')} AS at, event, direction, kind, who, text, id, conversation_key, conversation,
                   conversation_kind, n_attachments, duration_s, audio_path, count(*) OVER () AS _total
            FROM ev {_where(where)}
            ORDER BY ev.t {direction}, id LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    )
    return {"total": _total(found), "limit": limit, "offset": offset, "items": _strip(found, "_total")}


# --------------------------------------------------------- days in detail --

def daily(con, pid: str | None = None, groups: bool = False) -> dict:
    """Counts for every day that has any activity, for the calendar heatmap.

    Rows are [date, received, sent, calls, voicemails]. With `pid`, only that
    person's activity is counted.
    """
    if pid:
        source = f"""WITH keys AS ({_PERSON_KEYS}), ev AS (
              SELECT CAST(sent_at AS DATE) AS d, 'msg_' || direction AS k FROM mart.message
              WHERE kind = 'message' AND conversation_key IN (SELECT conversation_key FROM keys)
              UNION ALL SELECT CAST(started_at AS DATE), 'call' FROM mart.call WHERE {PID} = ?
              UNION ALL SELECT CAST(received_at AS DATE), 'voicemail' FROM mart.voicemail WHERE {PID} = ?
            )"""
        params = [pid, groups, pid, pid]
    else:
        source = """WITH ev AS (
              SELECT CAST(sent_at AS DATE) AS d, 'msg_' || direction AS k FROM mart.message WHERE kind = 'message'
              UNION ALL SELECT CAST(started_at AS DATE), 'call' FROM mart.call
              UNION ALL SELECT CAST(received_at AS DATE), 'voicemail' FROM mart.voicemail
            )"""
        params = []
    cursor = con.execute(
        f"""{source}
            SELECT strftime(d, '%Y-%m-%d'), count(*) FILTER (WHERE k = 'msg_in'),
                   count(*) FILTER (WHERE k = 'msg_out'), count(*) FILTER (WHERE k = 'call'),
                   count(*) FILTER (WHERE k = 'voicemail')
            FROM ev WHERE d IS NOT NULL GROUP BY d ORDER BY d""",
        params,
    )
    return {"days": [list(row) for row in cursor.fetchall()]}


def day(con, date: str, limit: int = 200, offset: int = 0) -> dict:
    """Everything that happened on one day, across all people, in time order."""
    span = "CAST(? AS TIMESTAMPTZ) AND {c} < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY"
    in_day = lambda column: f"{column} >= " + span.format(c=column)  # noqa: E731
    summary = one(
        con,
        f"""SELECT
              (SELECT count(*) FROM mart.message WHERE kind = 'message' AND direction = 'in' AND {in_day('sent_at')}) AS msg_in,
              (SELECT count(*) FROM mart.message WHERE kind = 'message' AND direction = 'out' AND {in_day('sent_at')}) AS msg_out,
              (SELECT count(*) FROM mart.call WHERE {in_day('started_at')}) AS calls,
              (SELECT count(*) FROM mart.voicemail WHERE {in_day('received_at')}) AS voicemails""",
        [date] * 8,
    )
    threads = rows(
        con,
        f"""SELECT conversation_key AS key, any_value(conversation) AS title, any_value(conversation_kind) AS kind,
                   count(*) AS n, {ts('min(sent_at)')} AS first_at
            FROM mart.message WHERE kind = 'message' AND {in_day('sent_at')}
            GROUP BY conversation_key ORDER BY n DESC, key LIMIT 30""",
        [date, date],
    )
    found = rows(
        con,
        f"""WITH ev AS (
              SELECT sent_at AS t, 'message' AS event, direction, kind, sender_name AS who, body AS text,
                     message_id AS id, conversation_key, conversation, conversation_kind, n_attachments,
                     CAST(NULL AS DOUBLE) AS duration_s, CAST(NULL AS VARCHAR) AS audio_path,
                     CAST(NULL AS VARCHAR) AS person
              FROM mart.message WHERE {in_day('sent_at')}
              UNION ALL
              SELECT started_at, 'call', direction, NULL, party_name, NULL, call_id, NULL, NULL, NULL, NULL,
                     CAST(duration_s AS DOUBLE), NULL, {PID}
              FROM mart.call WHERE {in_day('started_at')}
              UNION ALL
              SELECT received_at, 'voicemail', 'in', NULL, party_name, transcript, voicemail_id, NULL, NULL,
                     NULL, NULL, duration_s, audio_home_path, {PID}
              FROM mart.voicemail WHERE {in_day('received_at')}
            )
            SELECT {ts('ev.t')} AS at, event, direction, kind, who, text, id, conversation_key, conversation,
                   conversation_kind, n_attachments, duration_s, audio_path, person, count(*) OVER () AS _total
            FROM ev ORDER BY ev.t, id LIMIT ? OFFSET ?""",
        [date] * 6 + [limit, offset],
    )
    return {"date": date, "summary": summary, "threads": threads, "places": day_places(con, date),
            "total": _total(found), "limit": limit, "offset": offset, "items": _strip(found, "_total")}


def day_places(con, date: str) -> list[dict]:
    """Where the owner was that day, earliest first. Empty for a warehouse built before locations."""
    try:
        return rows(
            con,
            f"""SELECT city, region, country, latitude, longitude, n_points, kinds,
                       {ts('first_at')} AS first_at, {ts('last_at')} AS last_at
                FROM mart.day_place WHERE day = CAST(? AS DATE)
                ORDER BY first_at LIMIT 40""",
            [date],
        )
    except Exception:  # noqa: BLE001 - the view does not exist yet
        return []


# ----------------------------------------------------------------- search --

def search_terms(q: str) -> list[str]:
    """Words, plus "quoted phrases" kept whole. Every term has to appear."""
    terms = [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', q)]
    return [t.strip().lower() for t in terms if t.strip().strip('"')][:8]


def _who_clause(who: str, where: list, params: list, column: str = "m.conversation_key") -> None:
    inner, inner_params = [], []
    _text_match(["party_name", "handle"], who, inner, inner_params, handle="handle")
    if inner:
        where.append(f"{column} IN (SELECT conversation_key FROM mart.conversation_party WHERE {inner[0]})")
        params += inner_params


def search(
    con, q: str, who: str = "", since: str | None = None, until: str | None = None,
    newest_first: bool = True, limit: int = 25, offset: int = 0,
) -> dict:
    terms = search_terms(q)
    if not terms:
        return {"total": 0, "limit": limit, "offset": offset, "terms": [], "items": []}
    where, params = ["m.kind = 'message'", "m.body IS NOT NULL"], []
    for term in terms:
        where.append("contains(lower(m.body), ?)")
        params.append(term)
    _who_clause(who, where, params)
    _between("m.sent_at", since, until, where, params)
    direction = "DESC" if newest_first else "ASC"
    hits = rows(
        con,
        f"""SELECT m.message_id AS id, {ts('m.sent_at')} AS at, m.direction, m.conversation_key,
                   m.conversation, m.conversation_kind, m.sender_name, left(m.body, 4000) AS body,
                   m.n_attachments, count(*) OVER () AS _total
            FROM mart.message m {_where(where)}
            ORDER BY m.sent_at {direction}, m.message_id LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    )
    total = _total(hits)
    if hits:
        keys = sorted({h["conversation_key"] for h in hits})
        ids = [h["id"] for h in hits]
        around = rows(
            con,
            f"""WITH w AS (
                  SELECT message_id,
                         lag(sender_name) OVER x AS prev_sender, left(lag(body) OVER x, 300) AS prev_body,
                         {ts('lag(sent_at) OVER x')} AS prev_at,
                         lead(sender_name) OVER x AS next_sender, left(lead(body) OVER x, 300) AS next_body,
                         {ts('lead(sent_at) OVER x')} AS next_at
                  FROM mart.message
                  WHERE kind = 'message' AND conversation_key IN ({', '.join('?' for _ in keys)})
                  WINDOW x AS (PARTITION BY conversation_key ORDER BY sent_at, message_id)
                )
                SELECT * FROM w WHERE message_id IN ({', '.join('?' for _ in ids)})""",
            [*keys, *ids],
        )
        context = {r["message_id"]: r for r in around}
        for hit in hits:
            c = context.get(hit["id"]) or {}
            hit["before"] = ({"at": c["prev_at"], "sender_name": c["prev_sender"], "body": c["prev_body"]}
                             if c.get("prev_at") else None)
            hit["after"] = ({"at": c["next_at"], "sender_name": c["next_sender"], "body": c["next_body"]}
                            if c.get("next_at") else None)
    return {"total": total, "limit": limit, "offset": offset, "terms": terms, "items": _strip(hits, "_total")}


# ---------------------------------------------------------- conversations --

def conversations(con, q: str = "", kind: str = "", limit: int = 50, offset: int = 0) -> dict:
    where, params = [], []
    _text_match(["c.title"], q, where, params)
    if kind in ("direct", "group", "unknown"):
        where.append("c.kind = ?")
        params.append(kind)
    found = rows(
        con,
        f"""SELECT c.conversation_key AS key, c.title, c.kind, c.n_participants, c.n_messages,
                   {ts('c.first_at')} AS first_at, {ts('c.last_at')} AS last_at, count(*) OVER () AS _total
            FROM core.conversation c {_where(where)}
            ORDER BY c.last_at DESC NULLS LAST, c.conversation_key LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    )
    return {"total": _total(found), "limit": limit, "offset": offset, "items": _strip(found, "_total")}


def conversation(
    con, key: str, limit: int = 100, offset: int | None = None,
    around: str | None = None, date: str | None = None, end: bool = False,
) -> dict:
    """One page of a thread, oldest first.

    The page is chosen by, in order: `around` (the page holding that message),
    `date` (start at the first message on or after that day), `end` (the last
    page), else `offset`.
    """
    info = one(
        con,
        f"""SELECT conversation_key AS key, title, kind, n_participants,
                   {ts('first_at')} AS first_at, {ts('last_at')} AS last_at
            FROM core.conversation WHERE conversation_key = ?""",
        [key],
    )
    if info is None:
        raise NotFound("No such conversation in the warehouse.")
    info["parties"] = rows(
        con,
        f"""SELECT {PID} AS id, party_name AS name, handle FROM mart.conversation_party
            WHERE conversation_key = ? ORDER BY lower(party_name)""",
        [key],
    )
    total = one(con, "SELECT count(*) AS n FROM mart.message WHERE conversation_key = ?", [key])["n"]
    focus = None
    if around:
        hit = one(
            con,
            """SELECT rn FROM (SELECT message_id, row_number() OVER (ORDER BY sent_at, message_id) - 1 AS rn
                               FROM mart.message WHERE conversation_key = ?) WHERE message_id = ?""",
            [key, around],
        )
        if hit is not None:
            offset, focus = (hit["rn"] // limit) * limit, around
    if focus is None and date:
        offset = one(
            con,
            "SELECT count(*) AS n FROM mart.message WHERE conversation_key = ? AND sent_at < CAST(? AS TIMESTAMPTZ)",
            [key, date],
        )["n"]
        offset = min(offset, max(total - 1, 0))
    elif focus is None and (end or offset is None):
        offset = ((total - 1) // limit) * limit if total else 0
    offset = max(0, min(int(offset or 0), max(total - 1, 0)))
    messages = rows(
        con,
        f"""SELECT message_id AS id, {ts('sent_at')} AS at, direction, kind, sender_name, body,
                   n_attachments, services, seen_on
            FROM mart.message WHERE conversation_key = ?
            ORDER BY sent_at, message_id LIMIT ? OFFSET ?""",
        [key, limit, offset],
    )
    with_files = [m["id"] for m in messages if m["n_attachments"]]
    files: dict[str, list] = {}
    if with_files:
        for a in rows(
            con,
            f"""SELECT message_id, seq, kind, mime, name, size, home_path AS path, held_locally
                FROM mart.attachment
                WHERE conversation_key = ? AND message_id IN ({', '.join('?' for _ in with_files)})
                ORDER BY message_id, seq""",
            [key, *with_files],
        ):
            files.setdefault(a.pop("message_id"), []).append(a)
    for m in messages:
        m["attachments"] = files.get(m["id"], [])
    return {"conversation": info, "total": total, "limit": limit, "offset": offset,
            "focus": focus, "messages": messages}


# ------------------------------------------------------ calls, voicemails --

CALL_DIRECTIONS = ("in", "out", "missed", "rejected", "blocked", "voicemail", "unknown")


def calls(
    con, q: str = "", direction: str = "", since: str | None = None, until: str | None = None,
    pid: str = "", limit: int = 50, offset: int = 0,
) -> dict:
    where, params = [], []
    _text_match(["party_name", "handle"], q, where, params, handle="handle")
    if direction in CALL_DIRECTIONS:
        where.append("direction = ?")
        params.append(direction)
    if pid:
        where.append(f"{PID} = ?")
        params.append(pid)
    _between("started_at", since, until, where, params)
    found = rows(
        con,
        f"""SELECT call_id AS id, {ts('started_at')} AS at, direction, duration_s, party_name, handle,
                   {PID} AS person, seen_on, count(*) OVER () AS _total,
                   CAST(sum(duration_s) OVER () AS BIGINT) AS _seconds
            FROM mart.call {_where(where)}
            ORDER BY started_at DESC, call_id LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    )
    seconds = int(found[0]["_seconds"] or 0) if found else 0
    return {"total": _total(found), "total_seconds": seconds, "limit": limit, "offset": offset,
            "items": _strip(found, "_total", "_seconds")}


def voicemails(
    con, q: str = "", since: str | None = None, until: str | None = None,
    pid: str = "", limit: int = 25, offset: int = 0,
) -> dict:
    where, params = [], []
    _text_match(["party_name", "handle", "transcript"], q, where, params, handle="handle")
    if pid:
        where.append(f"{PID} = ?")
        params.append(pid)
    _between("received_at", since, until, where, params)
    found = rows(
        con,
        f"""SELECT voicemail_id AS id, {ts('received_at')} AS at, duration_s, party_name, handle,
                   {PID} AS person, transcript, trashed, audio_home_path AS audio_path, seen_on,
                   count(*) OVER () AS _total
            FROM mart.voicemail {_where(where)}
            ORDER BY received_at DESC, voicemail_id LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    )
    return {"total": _total(found), "limit": limit, "offset": offset, "items": _strip(found, "_total")}


# ----------------------------------------------------------------- photos --

def _photo_filters(
    since: str | None, until: str | None, month: str | None, kind: str, gps: bool, local: bool,
    favorite: bool, hidden: bool, bbox: tuple[float, float, float, float] | None,
) -> tuple[list, list]:
    where, params = [], []
    if month:
        where.append("taken_at >= CAST(? AS TIMESTAMPTZ) AND taken_at < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 MONTH")
        params += [month + "-01", month + "-01"]
    _between("taken_at", since, until, where, params)
    if kind in ("image", "video"):
        where.append("kind = ?")
        params.append(kind)
    if gps or bbox:
        where.append("has_gps")
    if local:
        where.append("home_path IS NOT NULL")
    if favorite:
        where.append("favorite")
    if not hidden:
        where.append("NOT coalesce(hidden, false)")
    if bbox:
        where.append("latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?")
        params += [bbox[0], bbox[2], bbox[1], bbox[3]]
    return where, params


def photo_months(con, hidden: bool = False) -> dict:
    where = [] if hidden else ["NOT coalesce(hidden, false)"]
    found = rows(
        con,
        f"""SELECT strftime(date_trunc('month', taken_at), '%Y-%m') AS month, count(*) AS n,
                   count(*) FILTER (WHERE has_gps) AS n_gps,
                   count(*) FILTER (WHERE home_path IS NOT NULL) AS n_local
            FROM mart.photo {_where(where)} GROUP BY 1 ORDER BY 1 DESC NULLS LAST""",
    )
    return {"months": found}


def photos(
    con, since: str | None = None, until: str | None = None, month: str | None = None, kind: str = "",
    gps: bool = False, local: bool = False, favorite: bool = False, hidden: bool = False,
    bbox: tuple[float, float, float, float] | None = None, limit: int = 120, offset: int = 0,
) -> dict:
    where, params = _photo_filters(since, until, month, kind, gps, local, favorite, hidden, bbox)
    found = rows(
        con,
        f"""SELECT device_id AS device, asset_id AS id, {ts('taken_at')} AS at,
                   strftime(taken_at, '%Y-%m') AS month, kind, latitude, longitude, width, height,
                   duration_s, favorite, home_path AS path, count(*) OVER () AS _total
            FROM mart.photo {_where(where)}
            ORDER BY taken_at DESC NULLS LAST, device_id, asset_id LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    )
    return {"total": _total(found), "limit": limit, "offset": offset, "items": _strip(found, "_total")}


MAX_POINTS = 50_000


def photo_points(
    con, since: str | None = None, until: str | None = None, month: str | None = None,
    kind: str = "", hidden: bool = False,
) -> dict:
    """Bare coordinates for the map: no ids, no paths, five decimals (about a metre)."""
    where, params = _photo_filters(since, until, month, kind, True, False, False, hidden, None)
    where.append("latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180")
    cursor = con.execute(
        f"""SELECT round(latitude, 5), round(longitude, 5) FROM mart.photo {_where(where)}
            ORDER BY taken_at LIMIT {MAX_POINTS + 1}""",
        params,
    )
    points = [[lat, lon] for lat, lon in cursor.fetchall()]
    return {"points": points[:MAX_POINTS], "truncated": len(points) > MAX_POINTS}

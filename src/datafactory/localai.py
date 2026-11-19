"""Talk to a language model running on this machine.

Anything that needs message text to be *read* (answering questions,
classifying conversations) goes through here, to an OpenAI-compatible server
on the loopback interface. Nothing in this module can reach another host: a
non-local address is refused unless the owner explicitly allows it in
config.json.

Three entry points:
  answer()  the owner asks a question; the answer is for the owner's eyes.
  probe()   someone who may not see the data asks about it; the local model may
            look at rows but its reply is scrubbed of names, numbers and addresses
            before it is returned.
  chat()    the plain call both are built on.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .config import Config

DEFAULT_URL = "http://127.0.0.1:8000/v1"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_CONTEXT_CHARS = 180_000  # stays well inside a 131k-token window
_STOPWORDS = set(
    "about after again also been before being could does doing done from have just like more "
    "much over said some than that them then there these they this those what when where which "
    "while with would your were will into every ever during between because".split()
)


class LocalAIError(RuntimeError):
    pass


def _is_private(host: str) -> bool:
    try:
        return ipaddress.ip_address(socket.gethostbyname(host)).is_private
    except (OSError, ValueError):
        return False


def settings(cfg: Config, endpoint: dict | None = None) -> dict:
    """Where the model lives. Loopback is always allowed.

    `endpoint` ({"base_url": ..., "model": ...}) names another model server,
    e.g. a second opinion for case reviews. It passes the same test as the
    main one: this machine, or a trusted private host.

    A named host is allowed only when the owner lists it as trusted (config
    key `local_ai.trusted_hosts`, or FACTORY_LOCAL_AI_TRUSTED_HOSTS) AND it
    resolves to a private address, e.g. the model's container on a shared
    Docker network. A public address is never accepted from the environment.
    """
    conf = dict(cfg.data.get("local_ai") or {})
    conf["base_url"] = os.environ.get("FACTORY_LOCAL_AI_URL") or conf.get("base_url") or DEFAULT_URL
    if endpoint:
        conf["base_url"] = endpoint.get("base_url") or conf["base_url"]
        conf["model"] = endpoint.get("model")
    trusted = set(conf.get("trusted_hosts") or [])
    trusted |= {h.strip() for h in os.environ.get("FACTORY_LOCAL_AI_TRUSTED_HOSTS", "").split(",") if h.strip()}
    host = urlparse(conf["base_url"]).hostname or ""
    allowed = host in _LOOPBACK or (host in trusted and _is_private(host)) or bool(conf.get("allow_remote"))
    if not allowed:
        raise LocalAIError(
            f"Refusing to send personal data to {host!r}: only a model on this machine is allowed."
        )
    return conf


def _request(url: str, payload: dict | None = None, timeout: float = 600) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise LocalAIError(f"Local model returned an error: HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise LocalAIError(f"Local model is not reachable at {url}: {exc}") from None


def models(cfg: Config, endpoint: dict | None = None) -> list[dict]:
    conf = settings(cfg, endpoint)
    return _request(conf["base_url"].rstrip("/") + "/models", timeout=10).get("data", [])


def model_name(cfg: Config, endpoint: dict | None = None) -> str:
    conf = settings(cfg, endpoint)
    if conf.get("model"):
        return conf["model"]
    available = models(cfg, endpoint)
    if not available:
        raise LocalAIError("The local model server lists no models.")
    return available[0]["id"]


def chat(
    cfg: Config,
    messages: list[dict],
    max_tokens: int = 900,
    temperature: float = 0.2,
    json_schema: dict | None = None,
    think: bool | str = False,
    endpoint: dict | None = None,
    timeout: float = 600,
    usage: dict | None = None,
) -> str:
    """`think` is False, True, or how hard to think: "low", "medium" or "high".
    `usage`, when given, collects the token counts the server reports."""
    conf = settings(cfg, endpoint)
    thinking = {"enable_thinking": bool(think)}
    if isinstance(think, str):
        thinking["reasoning_effort"] = think
    payload = {
        "model": model_name(cfg, endpoint),
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "chat_template_kwargs": thinking,
    }
    if json_schema is not None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "result", "schema": json_schema},
        }
    reply = _request(conf["base_url"].rstrip("/") + "/chat/completions", payload, timeout=timeout)
    if usage is not None:
        usage["calls"] = usage.get("calls", 0) + 1
        for name in ("prompt_tokens", "completion_tokens"):
            usage[name] = usage.get(name, 0) + int((reply.get("usage") or {}).get(name) or 0)
    return (reply["choices"][0]["message"].get("content") or "").strip()


_SHAPE = ("\n\nReply with one JSON object and nothing else: no prose before or after it, no code fence. "
          "It must match this JSON Schema:\n")
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "number": (int, float), "integer": int}


def schema_problem(value, schema: dict, at: str = "reply") -> str | None:
    """The first way `value` breaks `schema`, in words, or None. Covers the parts of
    JSON Schema this package uses: type, properties, required, items and enum."""
    kind = schema.get("type")
    if kind in _TYPES and (not isinstance(value, _TYPES[kind]) or (kind != "boolean" and isinstance(value, bool))):
        return f"{at} should be of type {kind}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{at} must be one of: {', '.join(map(str, schema['enum']))}"
    if isinstance(value, dict):
        for name in schema.get("required") or []:
            if name not in value:
                return f'{at} is missing "{name}"'
        for name, part in (schema.get("properties") or {}).items():
            if name in value and (problem := schema_problem(value[name], part, f"{at}.{name}")):
                return problem
    if isinstance(value, list) and "items" in schema:
        for n, item in enumerate(value):
            if problem := schema_problem(item, schema["items"], f"{at}[{n}]"):
                return problem
    return None


def chat_json(
    cfg: Config, messages: list[dict], schema: dict, max_tokens: int = 2000,
    think: bool | str = False, endpoint: dict | None = None, usage: dict | None = None,
) -> dict:
    """A reply that parses as JSON matching `schema`.

    Not every model server can hold a model to a schema, so nothing here relies
    on it: the shape is spelled out in the prompt, the reply is checked in code,
    and a reply that fails is sent back once with what was wrong. A model that
    spends its whole budget thinking returns nothing, so the second try asks
    without thinking. A reply that is still imperfect but is an object is
    returned as it is; callers keep only the fields they can trust.
    """
    ask = [*messages[:-1], {**messages[-1], "content": messages[-1]["content"] + _SHAPE + json.dumps(schema)}]
    last, problem, best = "", "", None
    for attempt in (think, False):
        turn = ask
        if problem and last:
            turn = [*ask, {"role": "assistant", "content": last[:6000]},
                    {"role": "user", "content": f"That reply cannot be used: {problem}. Send the corrected JSON object only."}]
            if usage is not None:
                usage["repairs"] = usage.get("repairs", 0) + 1
        # Long structured answers are slow on a local model: allow about a minute per 500 tokens.
        last = chat(cfg, turn, max_tokens=max_tokens, temperature=0.1, json_schema=schema,
                    think=attempt, endpoint=endpoint, timeout=max(600, max_tokens * 0.15), usage=usage)
        try:
            found = json.loads(last[last.index("{"): last.rindex("}") + 1])
        except ValueError:
            problem = "it was not a JSON object"
            continue
        if not isinstance(found, dict):
            problem = "it was not a JSON object"
            continue
        problem = schema_problem(found, schema)
        if not problem:
            return found
        best = found
    if best is not None:
        return best
    raise LocalAIError(f"The local model did not return usable JSON ({len(last)} characters came back).")


# ----------------------------------------------------------------- answer --

def _keywords(question: str) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z'-]{3,}", question.lower())
    return [w for w in dict.fromkeys(words) if w not in _STOPWORDS][:8]


def gather(con, question: str, who: str | None, since: str | None, until: str | None) -> tuple[str, int]:
    """Collect the messages, calls and voicemails relevant to a question as plain text."""
    where, params = ["m.kind = 'message'", "m.body IS NOT NULL"], []
    if who:
        where.append(
            """m.conversation_key IN (SELECT conversation_key FROM mart.conversation_party
                                      WHERE party_name ILIKE '%' || ? || '%' OR handle ILIKE '%' || ? || '%')"""
        )
        params += [who, who]
    else:
        terms = _keywords(question)
        if terms:
            where.append("(" + " OR ".join("m.body ILIKE '%' || ? || '%'" for _ in terms) + ")")
            params += terms
    if since:
        where.append("m.sent_at >= CAST(? AS TIMESTAMPTZ)")
        params.append(since)
    if until:
        where.append("m.sent_at < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY")
        params.append(until)
    rows = con.execute(
        f"""SELECT strftime(m.sent_at, '%Y-%m-%d %H:%M'), m.conversation, m.sender_name, m.body
            FROM mart.message m WHERE {' AND '.join(where)}
            ORDER BY m.sent_at DESC LIMIT 6000""",
        params,
    ).fetchall()
    lines, used = [], 0
    for sent, conversation, sender, body in rows:  # newest first until the budget is spent
        line = f"[{sent}] ({conversation}) {sender}: {body}"
        if used + len(line) > _CONTEXT_CHARS:
            break
        lines.append(line)
        used += len(line) + 1
    lines.reverse()
    if who:
        extra = con.execute(
            """SELECT strftime(at, '%Y-%m-%d %H:%M'), event, direction, detail FROM mart.event
               WHERE event <> 'message' AND party ILIKE '%' || ? || '%' ORDER BY at""",
            [who],
        ).fetchall()
        lines += [f"[{at}] {event} ({direction}, {detail})" for at, event, direction, detail in extra[:500]]
    lines += _where(con, {line[1:11] for line in lines}, since, until)
    return "\n".join(lines), len(lines)


def _where(con, days: set[str], since: str | None, until: str | None) -> list[str]:
    """One line per day and place, for the days the gathered records fall on (or the asked range)."""
    try:
        if since and until:
            found = con.execute(
                """SELECT strftime(day, '%Y-%m-%d'), city, region, country, strftime(first_at, '%H:%M'),
                          strftime(last_at, '%H:%M') FROM mart.day_place
                   WHERE city IS NOT NULL AND day BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
                   ORDER BY day, first_at LIMIT 1500""",
                [since, until],
            ).fetchall()
        elif days:
            found = con.execute(
                """SELECT strftime(day, '%Y-%m-%d'), city, region, country, strftime(first_at, '%H:%M'),
                          strftime(last_at, '%H:%M') FROM mart.day_place
                   WHERE city IS NOT NULL AND strftime(day, '%Y-%m-%d') IN (SELECT unnest(?))
                   ORDER BY day, first_at LIMIT 1500""",
                [sorted(days)[-400:]],
            ).fetchall()
        else:
            return []
    except Exception:  # noqa: BLE001 - a warehouse built before locations has no such view
        return []
    return [
        f"[{day} {first}] location: I was in {', '.join(x for x in (city, region, country) if x)} (until {last})"
        for day, city, region, country, first, last in found
    ]


def owner_notes(cfg: Config) -> list[str]:
    """Things the owner has told the factory that the records cannot show by themselves,
    e.g. that two numbers belong to one person, or that a number is a business line.
    Kept in config.json (`factory note add`), never in the repo."""
    return [n.strip() for n in cfg.data.get("notes") or [] if isinstance(n, str) and n.strip()]


def answer(
    cfg: Config, con, question: str, who: str | None = None,
    since: str | None = None, until: str | None = None,
) -> dict:
    """Answer the owner's question from their own records. For the owner only.

    `con` is closed as soon as the records are gathered: the model can take a
    minute or two, and holding the warehouse open that long would block an ingest.
    """
    context, n = gather(con, question, who, since, until)
    con.close()
    if not n:
        return {"answer": "Nothing in the warehouse matches that.", "records_used": 0}
    system = (
        "You are a private assistant answering the owner's questions about their own "
        "messages, calls, voicemails and whereabouts. Use only the records provided. Give dates. "
        "Lines sent by 'me' were written by the owner. If the records do not answer the "
        "question, say so plainly."
    )
    if notes := owner_notes(cfg):
        system += (
            "\n\nThe owner's own notes follow. They are true; use them to interpret the records.\n"
            + "\n".join(f"- {note}" for note in notes)
        )
    text = chat(
        cfg,
        [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Records, oldest first:\n{context}\n\nQuestion: {question}"},
        ],
        max_tokens=1200,
    )
    return {"answer": text, "records_used": n}


# ------------------------------------------------------------------ probe --

def scrub(text: str, con) -> str:
    """Remove anything that could identify a person from model output."""
    names = [r[0] for r in con.execute("SELECT display_name FROM core.person").fetchall()]
    tokens = {part for name in names for part in re.split(r"\s+", name) if len(part) >= 3}
    for token in sorted(tokens | set(names), key=len, reverse=True):
        text = re.sub(rf"(?i)\b{re.escape(token)}\b", "<name>", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", text)
    text = re.sub(r"\+?\d[\d\s().-]{5,}\d", "<number>", text)
    return text[:1200]


def probe(cfg: Config, con, sql: str, question: str, max_rows: int = 300) -> str:
    """Let someone ask about data they are not allowed to see.

    The rows selected by `sql` are shown only to the local model. It is told
    to describe structure, format, categories and counts, never to quote. Its
    reply is then scrubbed of names, emails and numbers as a second barrier.
    """
    cursor = con.execute(sql)
    columns = [d[0] for d in cursor.description]
    rows = cursor.fetchmany(max_rows)
    table = "\n".join(json.dumps(dict(zip(columns, map(str, row))), ensure_ascii=False)[:2000] for row in rows)
    reply = chat(
        cfg,
        [
            {
                "role": "system",
                "content": (
                    "You inspect private records on behalf of an engineer who is not permitted to see "
                    "them. Answer the engineer's question about structure, format, categories, counts, "
                    "yes/no findings and date ranges. Never quote the records. Never include a "
                    "person's name, a phone number, an address, an email or any message wording. "
                    "Be brief."
                ),
            },
            {"role": "user", "content": f"Records ({len(rows)} rows):\n{table[:_CONTEXT_CHARS]}\n\nQuestion: {question}"},
        ],
        max_tokens=500,
    )
    return scrub(reply, con)

"""Which contacts are the owner.

Every phone knows its own number and leaves it out of what it exports. It does
not know the owner's other numbers. On one phone, a thread that also includes
the owner's second phone looks like a thread with one more person in it, and
what the owner sent from that second phone looks like someone else's words.
The owner's own contact card turns up in the list of people like anybody's.

This module is the one place that says which handles are the owner's:

    declared(cfg)       the numbers given for each phone (`factory device add
                        --number`), plus whatever the owner marked as theirs,
                        minus whatever they marked as not theirs
    handles(con, cfg)   those, plus every other handle on a contact card that
                        holds one of them: the owner's own card
    ids(con, cfg)       the same, as the ids the app uses for people

`warehouse.build` writes handles() to core.own_handle, and the message model
takes those handles out of every thread (see sql/models/10_core_message.sql).
What the owner marks in the app is kept in <home>/settings/me.json, because the
app may not write config.json. A mark shows in the app at once; threads are
regrouped by the next `factory build`.
"""

from __future__ import annotations

import json
import os

import duckdb

from .config import Config
from .normalize import normalize_handle


def _file(cfg: Config):
    return cfg.home / "settings" / "me.json"


def saved(cfg: Config) -> dict:
    """What the owner has said in so many words: handles that are theirs, and handles that are not."""
    try:
        data = json.loads(_file(cfg).read_text())
    except (OSError, ValueError):
        data = {}
    clean = lambda key: sorted({h for h in data.get(key) or [] if isinstance(h, str) and h})  # noqa: E731
    return {"handles": clean("handles"), "not": clean("not")}


def of_phones(cfg: Config) -> set[str]:
    return {h for device in cfg.devices.values() for h in device.get("own_handles") or []}


def declared(cfg: Config) -> set[str]:
    said = saved(cfg)
    return (of_phones(cfg) | set(said["handles"])) - set(said["not"])


def handles(con, cfg: Config) -> set[str]:
    """Every handle that is the owner's: declared ones, and the rest of the card they sit on."""
    mine = declared(cfg)
    if not mine:
        return set()
    card = {r[0] for r in con.execute(
        """SELECT handle FROM core.person_handle WHERE person_id IN (
               SELECT person_id FROM core.person_handle WHERE handle IN (SELECT unnest(?)))""",
        [sorted(mine)],
    ).fetchall()}
    return (mine | card) - set(saved(cfg)["not"])


def ids(con, cfg: Config) -> set[str]:
    """The owner as the app names people: a contact card's id, or 'h:' and a bare handle."""
    mine = handles(con, cfg)
    if not mine:
        return set()
    cards = {r[0] for r in con.execute(
        "SELECT DISTINCT person_id FROM core.person_handle WHERE handle IN (SELECT unnest(?))", [sorted(mine)],
    ).fetchall()}
    return cards | {"h:" + h for h in mine}


def of(con, cfg: Config, pid: str) -> list[str]:
    """The handles behind one of the app's ids."""
    if pid.startswith("h:"):
        handle = normalize_handle(pid[2:], cfg.region)
        return [handle] if handle else []
    return [r[0] for r in con.execute(
        "SELECT handle FROM core.person_handle WHERE person_id = ? ORDER BY handle", [pid]).fetchall()]


def why(con, cfg: Config, pid: str) -> str | None:
    """Why the app takes this contact to be the owner, or None when it does not:
    'phone' (holds a number given for one of the phones), 'marked' (the owner said so), 'card'
    (shares a contact card with one of those)."""
    theirs = set(of(con, cfg, pid))
    if not theirs & handles(con, cfg):
        return None
    said = saved(cfg)
    if theirs & (of_phones(cfg) - set(said["not"])):
        return "phone"
    return "marked" if theirs & set(said["handles"]) else "card"


def mark(con, cfg: Config, pid: str, mine: bool) -> list[str]:
    """The owner says a contact is them, or is not. Returns the handles this was about."""
    which = of(con, cfg, pid)
    if not which:
        raise LookupError("Nobody in the records goes by that.")
    return say(cfg, which, mine)


def find(con, cfg: Config, who: str) -> list[str]:
    """The handles meant by what the owner typed in a terminal: an email, a number, or part of the
    name of exactly one contact."""
    if "@" in who or (sum(c.isdigit() for c in who) >= 7 and not any(c.isalpha() for c in who)):
        handle = normalize_handle(who, cfg.region)
        return [handle] if handle else []
    from . import vcardout  # imported here: vcardout is only needed for this
    found = vcardout.find(con, who)
    if len(found) != 1:
        raise LookupError(f"{len(found)} contacts match that. Give a number, an email, or more of the name.")
    return list(found[0][1])


def say(cfg: Config, which: list[str], mine: bool) -> list[str]:
    said = saved(cfg)
    add, drop = ("handles", "not") if mine else ("not", "handles")
    said[add] = sorted(set(said[add]) | set(which))
    said[drop] = sorted(set(said[drop]) - set(which))
    path = _file(cfg)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(said, indent=2, sort_keys=True) + "\n")
    os.chmod(scratch, 0o600)
    scratch.replace(path)
    return which


def baked(con) -> set[str] | None:
    """The handles the warehouse was last built with, or None for a warehouse from before it kept them."""
    try:
        return {r[0] for r in con.execute("SELECT handle FROM core.own_handle").fetchall()}
    except duckdb.CatalogException:
        return None


def waiting(con, cfg: Config) -> bool:
    """True when what counts as the owner has changed since the warehouse was built: the app already
    shows it, and the next `factory build` regroups the threads."""
    built = baked(con)
    return handles(con, cfg) != (built or set())


def bake(con, cfg: Config | None) -> int:
    """Write the owner's handles where the SQL models can use them. Called by warehouse.build after
    people are resolved, since the owner's card is part of the answer."""
    mine = sorted(handles(con, cfg)) if cfg is not None else []
    con.execute("DELETE FROM core.own_handle")
    if mine:
        con.executemany("INSERT INTO core.own_handle VALUES (?)", [(h,) for h in mine])
    return len(mine)

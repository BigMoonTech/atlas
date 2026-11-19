"""Write chosen people back out as a vCard file, e.g. to put a few contacts on a phone.

Names and numbers come from the warehouse, where every phone's contacts are
already merged. Whatever else a vaulted contacts export knew about the person
(photo, company, address, birthday, note, how a number was labelled) is carried
over as it was written, so a card never holds less than its sources.

The output is vCard 2.1, the dialect the Android Contacts app itself exports,
and it imports on Android and iOS alike.
"""

from __future__ import annotations

import quopri
import re
from pathlib import Path

from . import vault
from .config import Config
from .normalize import normalize_handle
from .sources.vcard import _PROP, _unfold

_PREFIXES = {"dr", "dr.", "mr", "mr.", "mrs", "mrs.", "ms", "ms."}


def find(con, term: str) -> list[tuple[str, list[str]]]:
    """People whose name contains `term`; or, when it is four or more digits,
    people with a number ending in them. Returns (name, handles) per person."""
    digits = re.sub(r"\D", "", term)
    if len(digits) >= 4 and not re.search(r"[A-Za-z@]", term):
        test, value = "regexp_replace(ph.handle, '[^0-9]', '', 'g') LIKE '%' || ?", digits
    else:
        test, value = "p.display_name ILIKE '%' || ? || '%'", term
    return con.execute(
        f"""SELECT p.display_name, list(DISTINCT ph.handle ORDER BY ph.handle)
            FROM core.person p JOIN core.person_handle ph USING (person_id)
            WHERE p.person_id IN (SELECT p.person_id FROM core.person p
                                  JOIN core.person_handle ph USING (person_id) WHERE {test})
            GROUP BY p.person_id, p.display_name ORDER BY p.display_name""",
        [value],
    ).fetchall()


def _value(line: str) -> tuple[str, str]:
    """(property name, decoded value) of one unfolded vCard line."""
    match = _PROP.match(line)
    if not match:
        return "", ""
    value = match["value"].strip()
    if "QUOTED-PRINTABLE" in match["params"].upper():
        value = quopri.decodestring(value).decode("utf-8", errors="replace")
    return match["name"].upper(), value


def exported_cards(cfg: Config) -> list[tuple[set[str], list[str]]]:
    """Every card in the vaulted contact exports, newest export first, as
    (its normalised numbers and emails, its property lines as written)."""
    cards = []
    for snap in reversed(vault.iter_snapshots(cfg)):
        if snap.source_type != "vcard":
            continue
        lines: list[str] | None = None
        for line in _unfold(snap.file.read_text(encoding="utf-8", errors="replace")):
            upper = line.strip().upper()
            if upper == "BEGIN:VCARD":
                lines = []
            elif upper == "END:VCARD" and lines is not None:
                handles = {
                    normalize_handle(value, cfg.region)
                    for prop, value in map(_value, lines) if prop in ("TEL", "EMAIL")
                }
                cards.append((handles - {None}, lines))
                lines = None
            elif lines is not None and line.strip():
                lines.append(line.strip())
    return cards


def _text(prop: str, value: str) -> str:
    if value.isascii():
        return f"{prop}:{value}"
    encoded = quopri.encodestring(value.encode(), quotetabs=True).decode().replace("=\n", "").strip()
    return f"{prop};CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:{encoded}"


def _name_lines(name: str, business: bool = False) -> list[str]:
    words = name.split()
    prefix = words.pop(0) if len(words) > 1 and words[0].lower() in _PREFIXES else ""
    if business or len(words) == 1:
        family, given = "", " ".join(words)
    else:
        family, given = words[-1], " ".join(words[:-1])
    if prefix and not family:  # "Dr. Avery" is a surname, not a first name
        family, given = given, ""
    parts = [p.replace(";", r"\;") for p in (family, given, "", prefix, "")]
    return [_text("N", ";".join(parts)), _text("FN", name)]


def _photo(line: str) -> list[str]:
    """Base64 folded the way the phone wrote it: indented continuation lines, then a blank line."""
    head, _, data = line.partition(":")
    return [f"{head}:{data[:60]}", *(" " + data[i:i + 72] for i in range(60, len(data), 72)), ""]


def card(
    name: str, handles: list[str], sources: list[list[str]], region: str = "US",
    rename: bool = False, business: bool = False, skip: frozenset[str] = frozenset(),
) -> str:
    """One card. `sources` are the exported cards for this person, best first;
    `skip` are numbers that belong on another card and are left off this one."""
    out, seen, extras, has_photo = ["BEGIN:VCARD", "VERSION:2.1"], set(skip), [], False
    own = [line for line in (sources[0] if sources else []) if _value(line)[0] in ("N", "FN")]
    out += _name_lines(name, business) if rename or len(own) < 2 else own
    for line in (line for source in sources for line in source):
        prop, value = _value(line)
        if prop in ("TEL", "EMAIL"):
            handle = normalize_handle(value, region)
            if handle and handle not in seen:
                seen.add(handle)
                (out if prop == "TEL" else extras).append(line)
        elif prop == "PHOTO":
            if not has_photo:
                has_photo = True
                extras += _photo(line)
        elif prop and prop not in ("N", "FN", "VERSION") and line not in extras:
            extras.append(line)
    for handle in handles:
        if handle in seen:
            continue
        if "@" in handle:
            extras.insert(0, f"EMAIL:{handle}")
        elif re.fullmatch(r"\+?\d{7,}", handle):
            out.append(f"TEL;{'WORK' if business else 'CELL'}:{handle}")
    return "\n".join([*out, *extras, "END:VCARD"]) + "\n"


def export(cfg: Config, con, picks: list[str], new: list[str], out: Path) -> list[dict]:
    """Write `out` and return one report row per request.

    picks: "term" or "term=Name to use instead".  new: "Name=number" for a
    business or place that has no card of its own yet. Its number is left off
    every picked person's card, so a shared work line shows up under one name.
    """
    exported, report, text, done = exported_cards(cfg), [], [], set()
    places = []
    for entry in new:
        name, _, number = (part.strip() for part in entry.rpartition("="))
        handle = normalize_handle(number, cfg.region)
        if not name or not handle:
            raise SystemExit(f"--new takes NAME=NUMBER, got {entry!r}.")
        places.append((name, handle))
    taken = frozenset(handle for _, handle in places)
    for pick in picks:
        term, _, new_name = (part.strip() for part in pick.partition("="))
        people = find(con, term)
        report.append({"request": term, "people": people, "as": new_name})
        for name, handles in people:
            if (key := tuple(handles)) in done:
                continue
            done.add(key)
            sources = [lines for have, lines in exported if have & set(handles)]
            text.append(
                card(new_name or name, handles, sources, cfg.region, rename=bool(new_name), skip=taken)
            )
    for name, handle in places:
        report.append({"request": name, "people": [(name, [handle])], "as": ""})
        text.append(card(name, [handle], [], cfg.region, rename=True, business=True))
    out.write_text("".join(text), encoding="utf-8")
    out.chmod(0o600)
    return report

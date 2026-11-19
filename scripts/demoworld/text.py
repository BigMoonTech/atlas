"""Read the written corpus and turn it into timed messages on the right phone.

The corpus is one text file per stretch of a thread (see WRITING.md for the
format). `read` parses it and lists anything wrong with it; `messages` gives
every line a time, a phone and a service, following the plan.
"""

from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta
from pathlib import Path

_GAP = re.compile(r"^\+(\d+) ?([mhd])$")
_FILE = re.compile(r"^\[(img|vid|pdf|audio)\]\s*")
REACTIONS = {"~love": (2000, "Loved"), "~like": (2001, "Liked"), "~dislike": (2002, "Disliked"),
             "~haha": (2003, "Laughed at"), "~!!": (2004, "Emphasized"), "~?": (2005, "Questioned")}
SLOW = {"mom", "dad", "hank", "rita"}   # went on texting the old number for a month after the switch
_PHONE = re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?(\d{3})\)?[ .-]?(\d{3})[ .-](\d{4})(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
_LINK = re.compile(r"\b(?:https?://|www\.)\S+|\b[\w-]+\.(?:com|net|org|io|co|app)\b", re.I)


def rnd(*key) -> random.Random:
    """A generator that depends only on what it is for, so the same plan always builds the same files."""
    return random.Random("|".join(map(str, key)))


def not_fiction(text: str) -> list[str]:
    """Anything in a line that could be a real number, address or site."""
    found = [m.group(0) for m in _PHONE.finditer(text) if not (m.group(2) == "555" and m.group(3).startswith("01"))]
    found += [m.group(0) for m in _EMAIL.finditer(text) if m.group(1).lower() != "example.com"]
    found += [m.group(0) for m in _LINK.finditer(text) if "example.com" not in m.group(0).lower()]
    return found


def read(folder: Path, plan: dict) -> tuple[dict[str, list], list[str]]:
    """scene id -> [(gap in seconds or None, sent by owner, sender id or None, text)], and what is wrong."""
    scenes = {s["id"]: s for s in plan["scenes"]}
    groups = {g["id"]: set(g["members"]) for g in plan["groups"]}
    out: dict[str, list] = {}
    problems: list[str] = []
    for path in sorted(folder.glob("*.txt")):
        if path.name == "voicemail.txt":
            continue
        current, gap = None, None
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.rstrip()
            where = f"{path.name}:{n}"
            if not line:
                continue
            if line.startswith("## "):
                current, gap = line[3:].strip(), None
                if current not in scenes:
                    problems.append(f"{where}: no such scene {current}")
                    current = None
                elif current in out:
                    problems.append(f"{where}: scene {current} written twice")
                    current = None
                else:
                    out[current] = []
                continue
            if current is None:
                continue
            if m := _GAP.match(line):
                gap = int(m[1]) * {"m": 60, "h": 3600, "d": 86400}[m[2]]
                continue
            if line[0] not in "<>" or len(line) < 2:
                problems.append(f"{where}: not a message line")
                continue
            sent, text, sender = line[0] == ">", line[1:].strip(), None
            members = groups.get(scenes[current]["thread"])
            if not sent and members is not None:
                name, _, rest = text.partition(":")
                if name.strip().lower() in members:
                    sender, text = name.strip().lower(), rest.strip()
                else:
                    problems.append(f"{where}: group line without a member's name")
                    continue
            if not text:
                continue
            if bad := not_fiction(text):
                problems.append(f"{where}: not fictional: {', '.join(bad)}")
                continue
            out[current].append((gap, sent, sender, text.replace("\\n", "\n")))
            gap = None
    for sid in scenes:
        if not out.get(sid):
            problems.append(f"scene {sid} ({scenes[sid]['thread']}) has no messages")
            out.pop(sid, None)
    return out, problems


def voicemail_text(folder: Path) -> dict[str, str]:
    path = folder / "voicemail.txt"
    found = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            vid, _, text = line.partition("|")
            if re.fullmatch(r"V\d{3}", vid.strip()) and text.strip() and not not_fiction(text):
                found[vid.strip()] = text.strip()
    return found


def captions(folder: Path) -> dict[str, list[str]]:
    path = folder / "photos.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


class Kit:
    """The plan, with the lookups every writer needs."""

    def __init__(self, plan: dict):
        from zoneinfo import ZoneInfo

        self.plan, self.seed = plan, plan["meta"]["seed"]
        self.tz = ZoneInfo(plan["meta"]["timezone"])
        self.cast = {p["id"]: p for p in plan["cast"]}
        self.groups = {g["id"]: g for g in plan["groups"]}
        self.switch = datetime.fromisoformat(plan["meta"]["switch"])
        self.me, self.me_work = plan["meta"]["iphone_number"], plan["meta"]["android_number"]
        self.owner = plan["meta"]["owner"]

    def ms(self, when: datetime | str) -> int:
        when = datetime.fromisoformat(when) if isinstance(when, str) else when
        return int(when.replace(tzinfo=self.tz).timestamp() * 1000)

    def offset(self, when: datetime) -> str:
        text = when.replace(tzinfo=self.tz).strftime("%z")
        return f"{text[:3]}:{text[3:]}"

    def line(self, who: str) -> str:
        if who in self.groups:
            return self.groups[who]["line"]
        person = self.cast.get(who)
        return "work" if person is None or person["group"] == "unknown" else person["line"]

    def phone(self, who: str, when: datetime, kind: str = "") -> str:
        """Which phone a thread or a caller reaches at that moment."""
        if self.line(who) == "work" or when < self.switch:
            return "android"
        if who in SLOW and kind != "new number" and when < self.switch + timedelta(days=35):
            return "android"
        return "iphone"


def messages(kit: Kit, corpus: dict[str, list]) -> list[dict]:
    """Every written line as a message: when, on which phone, from whom, with what attached."""
    out, last = [], {}
    for scene in kit.plan["scenes"]:
        lines = corpus.get(scene["id"])
        if not lines:
            continue
        thread, r = scene["thread"], rnd(kit.seed, scene["id"])
        when = datetime.fromisoformat(scene["at"]) + timedelta(seconds=r.randint(0, 55))
        phone = "both" if thread == "self" else kit.phone(thread, when, scene["kind"])
        direct = kit.cast.get(thread)
        blue = phone == "iphone" and direct is not None and direct["phone"] == "iphone"   # an iMessage thread
        said: list[dict] = []
        for i, (gap, sent, sender, text) in enumerate(lines):
            if i:
                same = said and said[-1]["out"] == sent and said[-1]["sender"] == sender
                when += timedelta(seconds=gap if gap else r.uniform(3, 28) if same else min(900, r.lognormvariate(3.9, 0.9)))
            else:
                when = max(when, last.get(thread, when) + timedelta(seconds=1))
            who = sender or (None if sent else thread)
            msg = {"scene": scene["id"], "thread": thread, "at": when, "out": sent, "sender": who, "text": text,
                   "file": None, "react": None, "target": None, "phone": phone, "blue": blue}
            if text in REACTIONS:   # a tapback the writer put in
                target = next((m for m in reversed(said) if (m["out"], m["sender"]) != (sent, who) and not m["react"] and m["text"]), None)
                if target is None or not _tapback(kit, msg, target, REACTIONS[text]):
                    continue
            elif m := _FILE.match(text):
                msg["file"], msg["text"] = m[1], text[m.end():].strip()
            said.append(msg)
        # Tapbacks nobody wrote: on an iPhone a fair share of replies are a heart or a thumb on the message itself.
        for target in [m for m in said if m["text"] and not m["react"]]:
            other = direct is not None and direct["phone"] == "iphone" and (blue or target["out"])
            if other and r.random() < (0.07 if blue else 0.012):
                back = {**target, "out": not target["out"], "sender": None if not target["out"] else thread, "file": None,
                        "at": target["at"] + timedelta(seconds=r.uniform(4, 200))}
                kind = r.choices(list(REACTIONS.values()), weights=[30, 30, 2, 24, 11, 3])[0]
                if _tapback(kit, back, target, kind):
                    said.append(back)
        out += said
        last[thread] = max(m["at"] for m in said) if said else when
    out.sort(key=lambda m: (m["at"], m["scene"]))
    for n, m in enumerate(out):
        m["n"] = n
    return out


def _tapback(kit: Kit, msg: dict, target: dict, kind: tuple) -> bool:
    """Make `msg` a tapback on `target`. Only an iPhone sends one that shows up as a message of its own."""
    sender = kit.cast.get(msg["sender"] or "", {})
    if not (msg["out"] and msg["phone"] == "iphone" or not msg["out"] and sender.get("phone") == "iphone"):
        return False
    code, word = kind
    msg["text"] = f"{word} “{target['text'][:120]}”"
    msg["react"] = code if msg["blue"] else None   # outside iMessage it arrives as an ordinary text
    msg["target"] = target
    return True

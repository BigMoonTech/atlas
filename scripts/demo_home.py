#!/usr/bin/env python3
"""Build a throw-away factory full of FICTIONAL data, for demos, screenshots and UI work.

    python scripts/demo_home.py /tmp/demo-home
    factory --home /tmp/demo-home dashboard --port 8799

Everything here is made up: 555-01xx numbers, example.com addresses, towns
that do not exist. No model server is needed: the case is "read" by a small
keyword script that stands in for the local model, so the Cases page has
realistic content of every confidence level.
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from datafactory import cases, localai, places, warehouse
from datafactory.cli import main
from datafactory.config import Config

ME, DANA, KAI, ROBIN, SAM = "+12025550100", "+12025550143", "+12025550177", "+12025550188", "+12025550166"
ME_OLD = "+12025550111"     # the owner's previous phone: its number is still theirs, and this phone has it as a contact
HOME, SITE, CAFE = (39.7400, -104.9900), (40.0150, -105.2705), (39.7550, -105.0000)
FAR, PEAK = (37.2753, -107.8801), (37.8136, -107.6645)   # a mountain town 330 km away, and a pass above it


def ms(day: int, hour: int, minute: int = 0) -> int:
    return int(datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc).timestamp() * 1000)


def iso(day: int, hour: int, minute: int = 0) -> str:
    return datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+00:00")


TEXTS = [  # (day, hour, minute, number, name, incoming, body)
    (1, 18, 0, DANA, "Dana Client", True, "Can you come set up the new office computer tomorrow morning?"),
    (1, 18, 5, DANA, "Dana Client", False, "Yes, I will be there around 9."),
    (2, 13, 0, DANA, "Dana Client", False, "All set. The new PC is on the network and the old files are copied over."),
    (2, 13, 5, DANA, "Dana Client", True, "Thank you! Ask Robin at 202-555-0188 where to send the invoice."),
    (2, 19, 30, SAM, "Sam Friend", True, "Lunch on Friday?"),
    (3, 21, 0, ME_OLD, "Morgan Owner", True, "Note to self: order toner for the Example office."),
    (5, 10, 0, ROBIN, "(Unknown)", True, "Robin here. Send the invoice to billing@example.com"),
    (9, 8, 40, KAI, "Kai Office", True, "The website shows a strange page this morning. I think we got hacked?"),
    (9, 8, 45, KAI, "Kai Office", False, "Looking now from home. Do not log in until I say so."),
    (9, 16, 20, KAI, "Kai Office", False, "Cleaned it up, removed the bad files and changed all passwords. Site is back."),
    (9, 16, 25, KAI, "Kai Office", True, "You are a lifesaver."),
    (12, 11, 0, DANA, "Dana Client", True, "Could you look at the router sometime? The wifi keeps dropping."),
    (12, 11, 10, DANA, "Dana Client", False, "Sure, I will come by next week."),
    (14, 15, 0, KAI, "Kai Office", True, "Can you also add a printer for the front desk sometime?"),
    (17, 11, 15, DANA, "Dana Client", False, "Router replaced. The old one is in the closet if you want it."),
    (17, 11, 20, DANA, "Dana Client", True, "Great, wifi is solid again."),
    (18, 8, 0, DANA, "Dana Client", True, "Happy birthday!"),
    (20, 9, 0, KAI, "Kai Office", True, "My laptop will not turn on. Can I drop it off at your place today?"),
    (20, 9, 5, KAI, "Kai Office", False, "Yes, leave it on the porch."),
    (21, 14, 0, KAI, "Kai Office", False, "Laptop is fixed, it was a bad power supply. Pick up anytime."),
    (21, 17, 30, KAI, "Kai Office", True, "Picked it up, thanks!"),
    (24, 13, 45, SAM, "Sam Friend", False, "Made it down. The pass is clear, going up tomorrow."),
    (25, 12, 10, SAM, "Sam Friend", False, "You would not believe the view from up here."),
    (25, 12, 20, SAM, "Sam Friend", True, "Jealous. Bring back pictures!"),
    (26, 14, 10, SAM, "Sam Friend", False, "Home. Long drive, worth it."),
    (28, 19, 0, SAM, "Sam Friend", True, "I got the promotion!! Drinks on me Saturday."),
    (28, 19, 4, SAM, "Sam Friend", False, "YES! So proud of you. You earned every bit of it."),
    (28, 19, 6, SAM, "Sam Friend", True, "Could not have done it without you talking me into applying."),
]
CALLS = [(2, 8, 5, DANA, "Dana Client", 1, 130), (9, 8, 50, KAI, "Kai Office", 2, 410), (17, 9, 40, DANA, "Dana Client", 3, 0),
         (25, 18, 30, SAM, "Sam Friend", 1, 900)]


def path(day: int, hour: int, minute: int, a: tuple, b: tuple, minutes: int, steps: int = 14) -> dict:
    """A drive from a to b as a Timeline path segment, with a gentle bend so it is not a ruler line."""
    start = datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc)
    points = []
    for i in range(steps + 1):
        f = i / steps
        bend = 0.02 * (1 - (2 * f - 1) ** 2)
        lat, lon = a[0] + (b[0] - a[0]) * f + bend, a[1] + (b[1] - a[1]) * f - bend
        when = start + timedelta(minutes=minutes * f)
        points.append({"point": f"{lat:.5f}°, {lon:.5f}°", "time": when.strftime("%Y-%m-%dT%H:%M:%S.000+00:00")})
    return {"startTime": iso(day, hour, minute), "endTime": points[-1]["time"], "timelinePath": points}


def visit(day1: int, h1: int, m1: int, day2: int, h2: int, m2: int, where: tuple, kind: str | None = None) -> dict:
    top = {"placeId": f"demo-{where[0]}", "placeLocation": {"latLng": f"{where[0]}°, {where[1]}°"}}
    if kind:
        top["semanticType"] = kind
    return {"startTime": iso(day1, h1, m1), "endTime": iso(day2, h2, m2), "visit": {"topCandidate": top}}


def drive(day: int, h1: int, m1: int, h2: int, m2: int, a: tuple, b: tuple, metres: int) -> dict:
    return {"startTime": iso(day, h1, m1), "endTime": iso(day, h2, m2),
            "activity": {"start": {"latLng": f"{a[0]}°, {a[1]}°"}, "end": {"latLng": f"{b[0]}°, {b[1]}°"},
                         "distanceMeters": metres, "topCandidate": {"type": "IN_PASSENGER_VEHICLE"}}}


TIMELINE = {"semanticSegments": [
    visit(1, 0, 0, 2, 8, 15, HOME, "HOME"),
    drive(2, 8, 15, 9, 0, HOME, SITE, 39000), path(2, 8, 15, HOME, SITE, 45),
    visit(2, 9, 0, 2, 12, 30, SITE),
    drive(2, 12, 30, 13, 20, SITE, HOME, 39000), path(2, 12, 30, SITE, HOME, 50),
    visit(2, 13, 20, 2, 23, 50, HOME, "HOME"),
    visit(9, 0, 0, 9, 12, 0, HOME, "HOME"), drive(9, 12, 0, 12, 10, HOME, CAFE, 2100), path(9, 12, 0, HOME, CAFE, 10, 5),
    visit(9, 12, 10, 9, 12, 50, CAFE), drive(9, 12, 50, 13, 0, CAFE, HOME, 2100), path(9, 12, 50, CAFE, HOME, 10, 5),
    visit(9, 13, 0, 9, 23, 50, HOME, "HOME"),
    visit(17, 0, 0, 17, 9, 15, HOME, "HOME"),
    drive(17, 9, 15, 10, 0, HOME, SITE, 39000), path(17, 9, 15, HOME, SITE, 45),
    visit(17, 10, 0, 17, 11, 10, SITE),
    drive(17, 11, 10, 12, 0, SITE, HOME, 39000), path(17, 11, 10, SITE, HOME, 50),
    visit(17, 12, 0, 17, 23, 50, HOME, "HOME"),
    # Three days away: the long drive down, a day up at the pass, and home again.
    visit(24, 0, 0, 24, 8, 0, HOME, "HOME"),
    drive(24, 8, 0, 13, 30, HOME, FAR, 540000), path(24, 8, 0, HOME, FAR, 330, 40),
    visit(24, 13, 30, 25, 9, 0, FAR),
    drive(25, 9, 0, 10, 20, FAR, PEAK, 76000), path(25, 9, 0, FAR, PEAK, 80, 22),
    visit(25, 10, 20, 25, 15, 0, PEAK),
    drive(25, 15, 0, 16, 20, PEAK, FAR, 76000), path(25, 15, 0, PEAK, FAR, 80, 22),
    visit(25, 16, 20, 26, 8, 30, FAR),
    drive(26, 8, 30, 14, 0, FAR, HOME, 540000), path(26, 8, 30, FAR, HOME, 330, 40),
    visit(26, 14, 0, 26, 23, 50, HOME, "HOME"),
]}

RULES = [  # (words in a line, category, stage, where, what)
    ("come set up", "computer setup", "asked", "client_site", "Asked to set up a new office computer"),
    ("All set", "computer setup", "done_onsite", "client_site", "Set up the new office computer on site"),
    ("Send the invoice", "payment or billing", "payment", "remote", "Told where to send the invoice"),
    ("got hacked", "website incident", "asked", "remote", "Told the website looked hacked"),
    ("Cleaned it up", "website incident", "done_remote", "owners_home", "Cleaned the hacked website and changed passwords"),
    ("look at the router", "network or router", "asked", "client_site", "Asked to look at the router"),
    ("Router replaced", "network or router", "done_onsite", "client_site", "Replaced the office router"),
    ("add a printer", "other IT work", "asked", "client_site", "Asked to add a printer"),
    ("drop it off", "computer repair", "asked", "owners_home", "Asked to repair a laptop that will not start"),
    ("Laptop is fixed", "computer repair", "done_remote", "owners_home", "Repaired the laptop: replaced the power supply"),
    ("Picked it up", "computer repair", "handover", "owners_home", "Laptop collected"),
]
JOBS = {"computer setup": "New office computer", "website incident": "Hacked website clean-up",
        "network or router": "Office router replaced", "other IT work": "Printer for the front desk",
        "computer repair": "Laptop power supply repair"}
REMEMBERED = ["Set up a new office computer on site.", "Cleaned up the website after it was hacked.",
              "Rewired the phone system."]


def stand_in_model(cfg, messages, schema, max_tokens=2000, think=False, endpoint=None):
    """A keyword script that answers the case prompts the way the local model would."""
    system, user = messages[0]["content"], messages[1]["content"]
    if system.startswith(cases.FINDING_RULES):
        day = user.split("RECORDS FOR THIS DAY")[1].split("LATER MESSAGES")[0].splitlines()
        stayed = [ln.split()[0] for ln in day if "stayed" in ln]
        events = []
        for words, category, stage, where, what in RULES:
            for ln in day:
                if words in ln:
                    cited = [ln.split()[0]] + (stayed if stage == "done_onsite" else [])
                    events.append({"what": what, "category": category, "stage": stage, "where": where,
                                   "evidence": cited, "observed": "The cited line says so.", "inferred": "",
                                   "confidence": "high" if stage != "asked" else "medium"})
        return {"day_summary": "", "work_related": bool(events), "events": events}
    if system.startswith(cases.EPISODE_RULES):
        found: dict[str, list] = {}
        for fid, _, category, stage in re.findall(r"^(F\S+) \| (\S+ \S+) \| ([^|]+) \| (\S+) \|", user, re.M):
            found.setdefault("computer setup" if category.strip() == "payment or billing" else category.strip(), []).append((fid, stage))
        return {"episodes": [{
            "title": JOBS.get(category, category), "category": category, "findings": [f for f, _ in items],
            "mode": ("onsite" if any(s == "done_onsite" for _, s in items) else
                     "at_home" if any(s == "done_remote" for _, s in items) else "unknown"),
            "work_dates": [], "summary": f"{JOBS.get(category, category)}: {len(items)} findings."} for category, items in found.items()]}
    if system.startswith(cases.MATCH_RULES):
        listing = dict(re.findall(r"^(EP\d+) \|.*?\| ([a-z ]+) \| \w+ \|", user, re.M))
        pick = lambda category: [ep for ep, cat in listing.items() if cat.strip() == category]  # noqa: E731
        return {"matches": [
            {"remembered": "R1", "episodes": pick("computer setup"), "fit": "strong", "why": "Same job, same place."},
            {"remembered": "R2", "episodes": pick("website incident"), "fit": "strong", "why": "The hacked website."},
            {"remembered": "R3", "episodes": [], "fit": "none", "why": "Nothing in the records mentions phones."}]}
    lines = re.findall(r"^(S\d+) \((\d{4}-\d{2}-\d{2})\) (.*)$", user, re.M)
    done = [(sid, day) for sid, day, text in lines if any(w in text for w, _, st, *_ in RULES if st.startswith("done") and w in text)]
    said = [sid for sid, _, text in lines if "stayed" not in text and "travelled" not in text and "at home" not in text]
    stay = [sid for sid, _, text in lines if "stayed" in text]
    return {
        "claims": [{"claim": "The work was asked for", "verdict": "supported", "evidence": said[:1]},
                   {"claim": "The work was carried out", "verdict": "supported" if done else "unsupported",
                    "evidence": [sid for sid, _ in done]},
                   *([{"claim": "The owner was at the client's place", "verdict": "supported", "evidence": stay}] if stay else [])],
        "did_work_happen": "yes" if done else "unclear", "work_dates": sorted({day for _, day in done}),
        "story": (f"The job was raised in a message [{said[0]}]. "
                  + (f"A later message says it was finished [{done[0][0]}]. " if done else "The records do not show it being done. ")
                  + (f"Location history shows a stay at the client's place that day [{stay[0]}]." if stay else "")),
        "alternatives": [] if done else ["It may have been done without anything being written about it."],
        "missing": [] if done else ["A message, call or visit showing the work itself."],
        "hours": {"low": 3, "high": 3.5, "basis": "the stay at the client's place"} if stay else
                 {"low": 1, "high": 4, "basis": "the span of messages that day"} if done else {"low": 0, "high": 0, "basis": ""},
    }


def photo(path: Path, day: int, hour: int, minute: int, where: tuple, tint: tuple) -> None:
    """A small generated picture (a sky gradient, no real photograph) with a capture time and a GPS position."""
    try:
        from PIL import ExifTags, Image
    except ImportError:   # the demo simply has no photos without Pillow
        return
    image = Image.new("RGB", (240, 180))
    image.putdata([(int(tint[0] * (1 - y / 260)), int(tint[1] * (1 - y / 320)), int(tint[2] * (1 - y / 400) + x / 8))
                   for y in range(180) for x in range(240)])
    exif = image.getexif()
    detail = exif.get_ifd(ExifTags.IFD.Exif)
    detail[36867], detail[36881] = f"2026:03:{day:02d} {hour:02d}:{minute:02d}:00", "+00:00"
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    dms = lambda v: (float(int(abs(v))), float(int(abs(v) * 60 % 60)), round(abs(v) * 3600 % 60, 2))  # noqa: E731
    gps[1], gps[2], gps[3], gps[4] = "N" if where[0] >= 0 else "S", dms(where[0]), "E" if where[1] >= 0 else "W", dms(where[1])
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, exif=exif)


def build(home: Path) -> None:
    src = home.parent / (home.name + "-exports")
    src.mkdir(parents=True, exist_ok=True)
    sms = "".join(
        f'  <sms address="{number}" date="{ms(day, hour, minute)}" type="{1 if incoming else 2}" '
        f'body="{body}" contact_name="{name}" />\n' for day, hour, minute, number, name, incoming, body in TEXTS)
    (src / "sms.xml").write_text(f"<?xml version='1.0' encoding='UTF-8' ?>\n<smses count=\"{len(TEXTS)}\">\n{sms}</smses>\n")
    calls = "".join(f'  <call number="{number}" duration="{seconds}" date="{ms(day, hour, minute)}" type="{kind}" '
                    f'contact_name="{name}" />\n' for day, hour, minute, number, name, kind, seconds in CALLS)
    (src / "calls.xml").write_text(f"<?xml version='1.0' encoding='UTF-8' ?>\n<calls count=\"{len(CALLS)}\">\n{calls}</calls>\n")
    (src / "Timeline.json").write_text(json.dumps(TIMELINE))
    camera = src / "DCIM" / "Camera"
    shots = [(2, 8, 40, (39.90, -105.14), (255, 170, 90)), (2, 9, 30, SITE, (120, 170, 255)), (2, 11, 5, (40.017, -105.268), (90, 200, 160)),
             (2, 12, 50, (39.86, -105.10), (255, 120, 140)), (17, 10, 20, (40.013, -105.272), (200, 160, 255)), (17, 11, 40, (39.93, -105.17), (255, 210, 120)),
             (24, 11, 0, (38.45, -106.40), (255, 190, 120)), (24, 17, 30, FAR, (255, 140, 110)), (25, 10, 40, PEAK, (150, 200, 255)),
             (25, 12, 5, (37.815, -107.668), (120, 220, 200)), (25, 13, 30, (37.81, -107.66), (230, 230, 255)), (25, 19, 0, (37.277, -107.879), (255, 120, 90)),
             (26, 10, 30, (38.40, -106.50), (200, 170, 255))]
    for n, (day, hour, minute, where, tint) in enumerate(shots):
        photo(camera / f"202603{day:02d}_{hour:02d}{minute:02d}0{n}.jpg", day, hour, minute, where, tint)
    reference = src / "reference"
    reference.mkdir(exist_ok=True)
    (reference / places.REGIONS).write_text("US.CO\tColorado\tColorado\t5417618\n")
    towns = [["1", "Exampleville", "", "", str(HOME[0]), str(HOME[1])], ["2", "Samplebrook", "", "", str(SITE[0]), str(SITE[1])],
             ["3", "Farhaven", "", "", str(FAR[0]), str(FAR[1])], ["4", "Highpass", "", "", str(PEAK[0]), str(PEAK[1])]]
    rows = ["\t".join([*t, "P", "PPL", "US", "", "CO", "", "", "", "5000", "", "1600", "America/Denver", "2026-01-01"]) for t in towns]
    with zipfile.ZipFile(reference / places.CITIES, "w") as archive:
        archive.writestr("cities1000.txt", "\n".join(rows) + "\n")

    run = lambda *argv: main(["--home", str(home), *argv])  # noqa: E731
    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"
    cfg.save()
    run("device", "add", "phone", "--platform", "android", "--number", ME)
    run("device", "add", "old-phone", "--platform", "android", "--number", ME_OLD)   # so the app knows that card is the owner
    run("ingest", "android-smsbr-xml", str(src / "sms.xml"), "--device", "phone")
    run("ingest", "android-smsbr-calls", str(src / "calls.xml"), "--device", "phone")
    run("ingest", "google-timeline", str(src / "Timeline.json"), "--device", "phone")
    if camera.exists():
        run("ingest", "folder", str(src / "DCIM"), "--device", "phone")
    run("places", "install", "--folder", str(reference))
    run("case", "add", "office-it", "--lens", "work", "--title", "IT work for the Example office", "--who", "dana", "--who", "kai",
        "--since", "2026-01-01", "--about", "Dana runs the Example office and Kai works there. I do their IT as a contractor.")
    for text in REMEMBERED:
        run("case", "remember", "office-it", text)
    localai.chat_json, localai.model_name = stand_in_model, lambda cfg, endpoint=None: "demo-stand-in"
    run("case", "run", "office-it")
    run("case", "confirm", "office-it", "1", "yes", "That", "was", "the", "Monday.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    target = Path(sys.argv[1]).expanduser().resolve()
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"{target} is not empty. Choose a new folder.")
    build(target)
    print(f"\nDemo factory ready: factory --home {target} dashboard --port 8799")

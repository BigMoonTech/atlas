"""Write the invented life out as the files real phones export.

Each writer produces one export in the layout its parser in
src/datafactory/sources reads, with the quirks a real one has (numbers typed
three different ways, MMS dates in seconds, RCS chats hiding in the MMS store,
an iPhone backup under hashed names with browser data the vault must refuse).
Nothing here reads a real export; the layouts come from the parsers and tests.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from .text import Kit, rnd

APPLE_EPOCH = 978_307_200
READABLE = "%b %-d, %Y %-I:%M:%S %p"
TINTS = {"landscape": ((40, 90, 160), (250, 190, 120)), "hike": ((50, 110, 70), (200, 220, 160)), "people": ((120, 70, 110), (250, 200, 170)),
         "friends": ((90, 50, 30), (250, 180, 90)), "family": ((110, 60, 60), (250, 210, 180)), "food": ((130, 50, 30), (250, 200, 110)),
         "pet": ((110, 85, 55), (235, 215, 180)), "jobsite": ((45, 50, 60), (170, 180, 195)), "home": ((70, 80, 95), (220, 215, 200)),
         "concert": ((30, 10, 60), (230, 60, 150)), "misc": ((70, 70, 70), (200, 200, 200)), "screenshot": ((235, 238, 242), (200, 208, 220)),
         "received": ((60, 90, 110), (190, 220, 230))}
MIME = {"img": ("image/jpeg", "jpg"), "vid": ("video/mp4", "mp4"), "pdf": ("application/pdf", "pdf"), "audio": ("audio/amr", "amr")}


def q(value) -> str:
    """An XML attribute the way SMS Backup & Restore writes it: always double quotes, line breaks as entities."""
    text = str(value)
    for a, b in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;"), ("\n", "&#10;"), ("\r", "&#13;"), ("\t", "&#9;")):
        text = text.replace(a, b)
    return f'"{text}"'


def attrs(**pairs) -> str:
    return " ".join(f"{k}={q(v)}" for k, v in pairs.items())


def typed(number: str, how: int) -> str:
    """One number as three people would type it."""
    d = number[2:] if number.startswith("+1") and len(number) == 12 else None
    if d is None or how == 0:
        return number
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if how == 1 else d


def amr(seconds: float) -> bytes:
    return b"#!AMR\n" + (b"\x04" + bytes(12)) * int(seconds * 50)   # silent 20 ms frames: the length is real, the voice is not


def pdf(lines: list[str]) -> bytes:
    text = "BT /F1 13 Tf 72 720 Td 18 TL " + " ".join(f"({ln.replace('(', '[').replace(')', ']')}) Tj T*" for ln in lines) + " ET"
    return ("%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
            f"4 0 obj<</Length {len(text)}>>stream\n{text}\nendstream endobj\n"
            "5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n").encode("latin-1", "replace")


def card(kind: str, title: str, caption: str, size=(320, 240), fmt="JPEG", taken: datetime | None = None, offset: str = "",
         where: tuple | None = None) -> bytes:
    """A stand-in for a photograph: a tinted card that says what the photo shows, with real capture time and GPS inside."""
    try:
        from PIL import ExifTags, Image, ImageDraw, ImageFont, ImageOps
    except ImportError:
        raise SystemExit("The demo world draws its photos with Pillow: pip install -e '.[dashboard]'") from None

    dark, light = TINTS.get(kind, TINTS["misc"])
    image = ImageOps.colorize(Image.linear_gradient("L").resize(size), dark, light)
    draw = ImageDraw.Draw(image)
    ink = (20, 20, 30) if kind == "screenshot" else (255, 255, 255)
    try:
        small, big = ImageFont.load_default(size=max(10, size[0] // 26)), ImageFont.load_default(size=max(12, size[0] // 19))
    except TypeError:   # an older Pillow has one fixed font
        small = big = ImageFont.load_default()
    draw.text((size[0] * 0.05, size[1] * 0.06), title[:60], font=small, fill=ink)
    words, rows, row = caption.split(), [], ""
    for word in words:
        if draw.textlength(f"{row} {word}".strip(), font=big) > size[0] * 0.9 and row:
            rows.append(row)
            row = word
        else:
            row = f"{row} {word}".strip()
    rows.append(row)
    for i, text in enumerate(rows[:6]):
        draw.text((size[0] * 0.05, size[1] * 0.36 + i * size[1] * 0.1), text, font=big, fill=ink)
    buffer = io.BytesIO()
    if fmt != "JPEG":
        image.save(buffer, fmt)
        return buffer.getvalue()
    exif = image.getexif()
    exif[270], exif[271], exif[272] = caption, "Demo", "DemoPhone"
    if taken:
        detail = exif.get_ifd(ExifTags.IFD.Exif)
        detail[36867], detail[36881] = taken.strftime("%Y:%m:%d %H:%M:%S"), offset
    if where:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        dms = lambda v: (float(int(abs(v))), float(int(abs(v) * 60 % 60)), round(abs(v) * 3600 % 60, 2))  # noqa: E731
        gps[1], gps[2], gps[3], gps[4] = "N" if where[0] >= 0 else "S", dms(where[0]), "E" if where[1] >= 0 else "W", dms(where[1])
    image.save(buffer, "JPEG", quality=78, exif=exif)
    return buffer.getvalue()


def headline(why: str) -> str:
    """What a photo is of, without the plan's own reference ("T03: Aspen Lake" -> "Aspen Lake")."""
    return re.sub(r"^[A-Z]\d+:\s*", "", why)


def clip(kind: str, title: str, caption: str, seconds: float, stand_in: bytes) -> bytes:
    """A short real video when ffmpeg is installed: the photo card held still for `seconds`.

    Without ffmpeg the stand-in (a header and nothing playable) is used, and the app shows "no preview" for it.
    """
    binary = shutil.which("ffmpeg")
    if not binary:
        return stand_in
    with tempfile.TemporaryDirectory() as tmp:
        still, out = Path(tmp) / "still.png", Path(tmp) / "clip.mp4"
        still.write_bytes(card(kind, title, caption, (480, 270), fmt="PNG"))
        for codec in (["-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-pix_fmt", "yuv420p"], ["-c:v", "mpeg4", "-q:v", "6"]):
            done = subprocess.run([binary, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "2", "-i", str(still),
                                   "-t", f"{seconds:.2f}", *codec, "-fflags", "+bitexact", "-movflags", "+faststart", str(out)],
                                  capture_output=True, timeout=60)
            if done.returncode == 0 and out.exists():
                return out.read_bytes()
    return stand_in


def attachment(kit: Kit, msg: dict) -> tuple[bytes, str, str]:
    """The bytes, mime type and file name of what a message carried."""
    r = rnd(kit.seed, "file", msg["n"])
    mime, ext = MIME[msg["file"]]
    who = "Morgan" if msg["out"] else kit.cast.get(msg["sender"], {}).get("name", "someone").split()[0]
    if msg["file"] == "img":
        return card("received", f"photo sent by {who}", msg["text"] or "a photo, sent without a word", (200, 150)), mime, f"IMG_{r.randint(1000, 9999)}.jpg"
    if msg["file"] == "pdf":
        return pdf([f"Document sent by {who}", msg["text"][:80]]), mime, f"document-{r.randint(100, 999)}.pdf"
    if msg["file"] == "audio":
        return amr(r.uniform(2, 9)), mime, f"voice-{r.randint(100, 999)}.amr"
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + bytes(r.randint(900, 2400)), mime, f"VID_{r.randint(1000, 9999)}.mp4"


# ------------------------------------------------------------------ Android --

def android_sms(kit: Kit, msgs: list[dict], until: datetime | None = None) -> str:
    """SMS Backup & Restore: plain texts as <sms>, everything else (pictures, groups, RCS chats) as <mms>."""
    gaps = [(g["thread"], datetime.fromisoformat(g["from"]), datetime.fromisoformat(g["to"]) + timedelta(days=1)) for g in kit.plan["gaps"]]
    rows: list[tuple[int, str]] = []
    name = lambda pid: (kit.cast[pid]["android"] if pid in kit.cast else None) or "(Unknown)"  # noqa: E731

    def sms(when: datetime, address: str, box: int, body: str, contact: str):
        t = kit.ms(when)
        rows.append((t, f"  <sms {attrs(protocol=0, address=address, date=t, type=box, subject='null', body=body, toa='null', sc_toa='null')} "
                        f"{attrs(service_center='null', read=1, status=-1, locked=0, date_sent=t - 900 if box == 1 else 0, sub_id=1)} "
                        f"{attrs(readable_date=when.strftime(READABLE), contact_name=contact)} />"))

    for m in msgs:
        when, thread = m["at"], m["thread"]
        if m["phone"] not in ("android", "both") or (until and when > until):
            continue
        r = rnd(kit.seed, "android", m["n"])
        if thread == "self":   # the work phone receives what the personal phone sent it
            sms(when + timedelta(seconds=2), kit.me, 1, m["text"], kit.owner)
            continue
        if m["out"] and any(t == thread and a <= when < b for t, a, b in gaps):
            continue   # sent RCS chats that the export could not reach
        group = kit.groups.get(thread)
        others = group["members"] if group else [thread]
        person = kit.cast[others[0]]
        rcs = group is None and person["rcs"]
        if group is None and not m["file"] and not rcs:
            how = int(hashlib.md5(thread.encode()).hexdigest(), 16) % 3 if m["out"] else 0
            failed = m["out"] and r.random() < 0.004
            sms(when, typed(person["number"], how), 5 if failed else 2 if m["out"] else 1, m["text"], name(thread))
            continue
        t = kit.ms(when)
        box = 2 if m["out"] else 1
        bare = rcs and not m["out"]   # a received RCS chat keeps its bare content type; the rest are multipart
        parts = [] if bare else [f'      <part {attrs(seq=-1, ct="application/smil", name="null", chset="null", cl="smil.xml", text="<smil><body><par/></body></smil>")} />']
        if m["text"]:
            parts.append(f'      <part {attrs(seq=0, ct="text/plain", name="null", chset=106, cl="text000001.txt", text=m["text"])} />')
        kind = "text/plain"
        if m["file"]:
            data, kind, filename = attachment(kit, m)
            parts.append(f'      <part {attrs(seq=0, ct=kind, name=filename, chset="null", cl=filename, text="null", data=base64.b64encode(data).decode())} />')
        sender = kit.cast[m["sender"]]["number"] if not m["out"] else None
        token = "insert-address-token" if r.random() < 0.5 else kit.me_work
        addr = [(sender or token, 137)] + [(kit.cast[o]["number"], 151) for o in others if kit.cast[o]["number"] != sender]
        if not m["out"]:
            addr.insert(1, (kit.me_work, 151))
        addr_xml = "\n".join(f'      <addr {attrs(address=a, type=kind_, charset=106)} />' for a, kind_ in addr)
        stamp = t // 1000 if not rcs and r.random() < 0.08 else t   # some true MMS rows carry seconds
        head = attrs(date=stamp, msg_box=box, address="~".join(kit.cast[o]["number"] for o in others),
                     m_id=f"{r.getrandbits(64):016X}", tr_id=("proto:Cl" if rcs else "T") + f"{r.getrandbits(72):018x}",
                     ct_t=kind if bare else "application/vnd.wap.multipart.related", sub="null", m_type=132 if box == 1 else 128,
                     read=1, seen=1, text_only=0 if m["file"] else 1, date_sent=t // 1000 if box == 1 else 0, sub_id=1,
                     creator="com.google.android.apps.messaging", readable_date=when.strftime(READABLE),
                     contact_name=", ".join(name(o) for o in others))
        rows.append((t, f"  <mms {head}>\n    <parts>\n" + "\n".join(parts) + f"\n    </parts>\n    <addrs>\n{addr_xml}\n    </addrs>\n  </mms>"))

    for a in kit.plan["autos"]:
        when = datetime.fromisoformat(a["at"])
        if _auto_phone(kit, a["sender"], when) == "android" and not (until and when > until):
            sms(when, a["sender"], 1, a["body"], "(Unknown)")
    for n, body in enumerate(["ok so the thing with the", "Hi Dana, about the invoice", "running"]):   # drafts never sent
        when = datetime.fromisoformat(kit.plan["meta"]["start"]) + timedelta(days=40 + 90 * n, hours=13)
        if not (until and when > until):
            t = kit.ms(when)
            rows.append((t, f"  <sms {attrs(protocol=0, address=kit.cast['dana']['number'], date=t, type=3, body=body, read=1, contact_name='Dana Whitlock')} />"))
    rows.sort()
    body = "\n".join(row for _, row in rows)
    return f"<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>\n<!--File Created By SMS Backup & Restore (demo)-->\n<smses count=\"{len(rows)}\">\n{body}\n</smses>\n"


def _auto_phone(kit: Kit, sender: str, when: datetime) -> str:
    """Automated senders follow the number they were given: the carrier and the junk stay on the old one."""
    return "android" if when < kit.switch or sender in ("611611", "+18335550119", "vote-info") else "iphone"


def call_phone(kit: Kit, who: str, when: datetime) -> str:
    if who in kit.cast:
        return kit.phone(who, when)
    return "android" if when < kit.switch or int(hashlib.md5(who.encode()).hexdigest(), 16) % 2 else "iphone"


def android_calls(kit: Kit) -> str:
    kinds = {"in": 1, "out": 2, "missed": 3, "voicemail": 4, "rejected": 5, "blocked": 6}
    rows = []
    for n, c in enumerate(kit.plan["calls"]):
        when = datetime.fromisoformat(c["at"])
        if call_phone(kit, c["who"], when) != "android":
            continue
        person = kit.cast.get(c["who"])
        number = typed(person["number"], n % 3) if person else c["who"]
        rows.append(f"  <call {attrs(number=number, duration=c['seconds'], date=kit.ms(when), type=kinds[c['direction']], presentation=1)} "
                    f"{attrs(subscription_id=1, readable_date=when.strftime(READABLE), contact_name=(person or {}).get('android') or '(Unknown)')} />")
    return f"<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>\n<calls count=\"{len(rows)}\">\n" + "\n".join(rows) + "\n</calls>\n"


def vcard(kit: Kit) -> str:
    """The Android contact list as a .vcf, version 2.1, so a name with an accent is quoted-printable."""
    cards = [(kit.owner, [kit.me_work, kit.me], "morgan@example.com")]
    cards += [(p["android"], [p["number"]], p["email"]) for p in kit.plan["cast"] if p["android"]]
    out = []
    for n, (name, numbers, email) in enumerate(cards):
        if name.isascii():
            fn = f"FN:{name}"
        else:
            fn = "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:" + "".join(f"={b:02X}" if b > 126 or b == 61 else chr(b) for b in name.encode())
        lines = ["BEGIN:VCARD", "VERSION:2.1", fn] + [f"TEL;CELL:{typed(number, (n + i) % 3)}" for i, number in enumerate(numbers)]
        if email:
            lines.append(f"EMAIL;HOME:{email.title() if n % 4 == 0 else email}")
        out.append("\n".join(lines + ["END:VCARD"]))
    return "\n".join(out) + "\n"


def stamp(path: Path, kit: Kit, when: datetime) -> None:
    seconds = kit.ms(when) / 1000
    os.utime(path, (seconds, seconds))


def android_storage(kit: Kit, root: Path, captions: dict) -> None:
    """What sits on the phone's own storage: the camera roll, screenshots, invoices and a few downloads."""
    places = kit.plan["places"]
    used: set[str] = set()
    for n, p in enumerate(kit.plan["photos"]):
        when = datetime.fromisoformat(p["at"])
        if when >= kit.switch:
            continue
        r = rnd(kit.seed, "photo", n)
        name = when.strftime("%Y%m%d_%H%M%S")
        while name in used:
            when += timedelta(seconds=1)
            name = when.strftime("%Y%m%d_%H%M%S")
        used.add(name)
        if p["video"]:
            path = root / "DCIM" / "Camera" / f"{name}.mp4"
            path.parent.mkdir(parents=True, exist_ok=True)
            stub = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + bytes(r.randint(2000, 6000))
            path.write_bytes(clip(p["kind"], headline(p["why"]), _caption(captions, p["kind"], r), r.uniform(3, 20), stub))
        else:
            path = root / "DCIM" / "Camera" / f"{name}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(card(p["kind"], headline(p["why"]), _caption(captions, p["kind"], r), taken=when, offset=kit.offset(when),
                                  where=(p["lat"], p["lon"]) if p["gps"] else None))
        stamp(path, kit, when)
    start, days = datetime.fromisoformat(kit.plan["meta"]["start"]), (kit.switch - datetime.fromisoformat(kit.plan["meta"]["start"])).days
    r = rnd(kit.seed, "screens")
    for n in range(70):   # screenshots have no capture time inside them: they stay plain files
        when = start + timedelta(days=r.uniform(0, days), hours=r.uniform(8, 22))
        path = root / "Pictures" / "Screenshots" / f"Screenshot_{when:%Y%m%d-%H%M%S}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(card("screenshot", "screenshot", _caption(captions, "screenshot", r), (180, 320), "PNG"))
        stamp(path, kit, when)
    for job in kit.plan["jobs"]:
        if job["invoice"]:
            when = datetime.fromisoformat(job["invoice"]["sent_at"])
            path = root / "Documents" / "Invoices" / f"Invoice-{job['invoice']['number']}-{job['business'].replace(' ', '-').replace('&', 'and')}.pdf"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pdf([f"INVOICE {job['invoice']['number']}", f"From: {kit.owner}, IT services", f"To: {job['business']}",
                                  f"Date: {when:%Y-%m-%d}", f"Work: {job['fix']}", f"Hours: {job['hours']}", f"Total due: ${job['invoice']['amount']}"]))
            stamp(path, kit, when)
    for name, data, day in [("Download/router-firmware-notes.txt", b"Check the hardware revision before flashing.\n", 30),
                            ("Download/label-printer-driver.zip", b"PK\x05\x06" + bytes(18), 75), ("Download/lease-2026.pdf", pdf(["Lease renewal 2026"]), 250),
                            ("Documents/parts-to-order.txt", b"- 2x patch panel\n- cable testers\n- thermal paste\n", 120),
                            ("Recordings/Voice 001.m4a", bytes(4000), 160), ("Recordings/Voice 002.m4a", bytes(9000), 300)]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        stamp(path, kit, start + timedelta(days=day, hours=11))


def _caption(captions: dict, kind: str, r) -> str:
    pool = captions.get(kind) or captions.get("misc") or [f"a {kind} photo"]
    return r.choice(pool)


def android_voicemail(kit: Kit, folder: Path) -> None:
    for n, v in enumerate(kit.plan["voicemails"]):
        when = datetime.fromisoformat(v["at"])
        if call_phone(kit, v["who"], when) == "android":
            number = kit.cast[v["who"]]["number"] if v["who"] in kit.cast else v["who"]
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{number[2:] if n % 2 else number}_{when:%Y%m%d%H%M%S}_{n + 1}.amr"
            path.write_bytes(amr(v["seconds"]))
            stamp(path, kit, when)


# ----------------------------------------------------------------- location --

def _bend(a: tuple, b: tuple, f: float, r_seed) -> tuple:
    """A point f of the way from a to b, on a gently curving line rather than a ruler."""
    r = rnd(*r_seed)
    lat0 = math.radians((a[0] + b[0]) / 2)
    dx, dy = (b[1] - a[1]) * math.cos(lat0), b[0] - a[0]
    length = math.hypot(dx, dy) or 1e-9
    swing = min(0.14 * length, 0.03) * r.uniform(-1, 1)
    wobble = 0.25 * swing * math.sin(f * math.pi * r.choice([3, 4, 5]))
    off = swing * math.sin(f * math.pi) + wobble
    return a[0] + dy * f + off * dx / length, a[1] + (dx * f - off * dy / length) / math.cos(lat0)


def _loop(home: tuple, km: float, f: float, r_seed) -> tuple:
    """A point f of the way round a walk or a run that starts and ends at home."""
    r = rnd(*r_seed)
    radius, heading = km / (2 * math.pi) / 111.2, r.uniform(0, 2 * math.pi)
    squash = r.uniform(0.55, 1.0)
    angle = heading + math.pi + 2 * math.pi * f * r.choice([-1, 1])
    lat = home[0] + radius * math.sin(heading) + radius * squash * math.sin(angle)
    lon = home[1] + (radius * math.cos(heading) + radius * math.cos(angle)) / math.cos(math.radians(home[0]))
    return lat, lon


def segments(kit: Kit, first: datetime, last: datetime) -> list[dict]:
    """Stays, moves and the points along each move between two moments, in time order."""
    places, out = kit.plan["places"], []
    at = lambda pid: (places[pid]["lat"], places[pid]["lon"])  # noqa: E731
    for s in kit.plan["stays"]:
        a, b = datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"])
        if a < last and b > first:
            out.append({"kind": "visit", "start": a, "end": b, "at": at(s["place"]), "place": s["place"]})
    for n, m in enumerate(kit.plan["moves"]):
        a, b = datetime.fromisoformat(m["start"]), datetime.fromisoformat(m["end"])
        if not (first <= a < last):
            continue
        minutes = max(1, (b - a).total_seconds() / 60)
        steps = 1 if m["how"] == "FLYING" else max(2, min(260, round(minutes / (0.75 if m["how"] == "WALKING" else 1.5))))
        points = [(a + (b - a) * (i / steps), _bend(at(m["from"]), at(m["to"]), i / steps, (kit.seed, "move", n))) for i in range(steps + 1)]
        out.append({"kind": "move", "start": a, "end": b, "from": at(m["from"]), "to": at(m["to"]), "how": m["how"], "metres": m["km"] * 1000, "points": points})
    for n, lp in enumerate(kit.plan["loops"]):
        a = datetime.fromisoformat(lp["start"])
        if not (first <= a < last) or (lp["kind"] == "run" and a >= kit.switch):
            continue   # once there is an iPhone, runs are recorded as workouts instead
        b, steps = a + timedelta(minutes=lp["minutes"]), lp["minutes"] * 2
        points = [(a + (b - a) * (i / steps), _loop(at("home"), lp["km"], i / steps, (kit.seed, "loop", n))) for i in range(steps + 1)]
        out.append({"kind": "move", "start": a, "end": b, "from": at("home"), "to": at("home"), "how": "WALKING" if lp["kind"] == "walk" else "RUNNING",
                    "metres": lp["km"] * 1000, "points": points})
    return sorted(out, key=lambda s: s["start"])


def timeline_android(kit: Kit, first: datetime, last: datetime) -> dict:
    """Google Maps Timeline as an Android phone exports it: segments, plus raw position fixes for the last weeks."""
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.000") + kit.offset(t)  # noqa: E731
    deg = lambda p: f"{p[0]:.7f}°, {p[1]:.7f}°"  # noqa: E731
    out, signals = [], []
    for s in segments(kit, first, last):
        if s["kind"] == "visit":
            top = {"placeId": f"demo-{s['place']}", "probability": 0.9, "placeLocation": {"latLng": deg(s["at"])}}
            if s["place"] == "home":
                top["semanticType"] = "HOME"
            out.append({"startTime": iso(max(s["start"], first)), "endTime": iso(min(s["end"], last)),
                        "visit": {"hierarchyLevel": 0, "probability": 0.85, "topCandidate": top}})
            t, r = max(s["start"], last - timedelta(days=45)), rnd(kit.seed, "fix", s["start"])
            while t < min(s["end"], last):   # the export only keeps recent raw signals
                p = (s["at"][0] + r.gauss(0, 0.00009), s["at"][1] + r.gauss(0, 0.00012))
                signals.append({"position": {"LatLng": deg(p), "accuracyMeters": r.choice([8, 12, 14, 20, 35]), "altitudeMeters": 1609.0,
                                             "source": r.choice(["WIFI", "WIFI", "CELL", "GPS"]), "timestamp": iso(t), "speedMetersPerSecond": 0.0}})
                t += timedelta(minutes=r.uniform(4, 9))
        else:
            out.append({"startTime": iso(s["start"]), "endTime": iso(s["end"]),
                        "activity": {"start": {"latLng": deg(s["from"])}, "end": {"latLng": deg(s["to"])}, "distanceMeters": s["metres"],
                                     "probability": 0.9, "topCandidate": {"type": s["how"], "probability": 0.8}}})
            out.append({"startTime": iso(s["start"]), "endTime": iso(s["end"]),
                        "timelinePath": [{"point": deg(p), "time": iso(t)} for t, p in s["points"]]})
    return {"semanticSegments": out, "rawSignals": signals}


def timeline_ios(kit: Kit, first: datetime, last: datetime) -> list:
    """The same history as Google Maps on an iPhone exports it: a bare list, `geo:` points, minutes from the segment start."""
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.000") + kit.offset(t)  # noqa: E731
    geo = lambda p: f"geo:{p[0]:.6f},{p[1]:.6f}"  # noqa: E731
    out = []
    for s in segments(kit, first, last):
        if s["kind"] == "visit":
            top = {"probability": 0.9, "placeID": f"demo-{s['place']}", "placeLocation": geo(s["at"])}
            if s["place"] == "home":
                top["semanticType"] = "HOME"
            out.append({"startTime": iso(max(s["start"], first)), "endTime": iso(min(s["end"], last)),
                        "visit": {"hierarchyLevel": 0, "probability": 0.85, "topCandidate": top}})
        else:
            out.append({"startTime": iso(s["start"]), "endTime": iso(s["end"]),
                        "activity": {"start": geo(s["from"]), "end": geo(s["to"]), "distanceMeters": s["metres"],
                                     "topCandidate": {"type": s["how"], "probability": 0.8}}})
            out.append({"startTime": iso(s["start"]), "endTime": iso(s["end"]),
                        "timelinePath": [{"point": geo(p), "durationMinutesOffsetFromStartTime": str(round((t - s["start"]).total_seconds() / 60, 2))}
                                         for t, p in s["points"]]})
    return out


def reference(kit: Kit, folder: Path) -> None:
    """The towns of this world in the GeoNames layout `factory places install --folder` reads."""
    from datafactory import places

    from .plan import REGIONS

    folder.mkdir(parents=True, exist_ok=True)
    (folder / places.REGIONS).write_text("".join(f"{code}\t{name}\t{name}\t0\n" for code, name in REGIONS.items()))
    rows = ["\t".join([str(n), t["name"], "", "", str(t["lat"]), str(t["lon"]), "P", "PPL", t["country"], "", t["region"], "", "", "",
                       "5000", "", "1600", "America/Denver", "2026-01-01"]) for n, t in enumerate(kit.plan["towns"], 1)]
    with zipfile.ZipFile(folder / places.CITIES, "w") as archive:
        archive.writestr("cities1000.txt", "\n".join(rows) + "\n")


# ------------------------------------------------------------------- iPhone --

def keyed_archive(*objects) -> bytes:
    return plistlib.dumps({"$archiver": "NSKeyedArchiver", "$version": 100000, "$top": {"root": plistlib.UID(1)},
                           "$objects": ["$null", *objects]}, fmt=plistlib.FMT_BINARY)


def typedstream(text: str) -> bytes:
    """A message body the way newer iOS stores it: inside an NSAttributedString blob, with `text` left NULL."""
    raw = text.encode()
    size = bytes([len(raw)]) if len(raw) < 0x80 else b"\x81" + len(raw).to_bytes(2, "little")
    return (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84"
            b"\x08NSString\x01\x94\x84\x01+" + size + raw + b"\x86\x84\x02iI\x01\x01")


def apple(kit: Kit, when: datetime) -> float:
    return kit.ms(when) / 1000 - APPLE_EPOCH


def ios_backup(kit: Kit, root: Path, msgs: list[dict], transcripts: dict, captions: dict) -> Path:
    """A whole unencrypted iPhone backup: Manifest.db over files stored under hashed names."""
    backup = root / "00008130-DEMO000000000001"
    stage = root / "_staging"
    backup.mkdir(parents=True)
    stage.mkdir()
    files: list[tuple[str, str, Path, datetime]] = []   # domain, relative path, staged file, last modified
    end = datetime.fromisoformat(kit.plan["meta"]["end"]) + timedelta(hours=23)

    def put(domain: str, rel: str, data: bytes | None, when: datetime = end, name: str | None = None) -> None:
        path = stage / (name or f"f{len(files):06d}")
        if data is not None:
            path.write_bytes(data)
        files.append((domain, rel, path, when))

    put("HomeDomain", "Library/SMS/sms.db", None, name="sms.db")
    _ios_messages(kit, stage / "sms.db", msgs, put)
    put("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb", None, name="ab.db")
    _ios_contacts(kit, stage / "ab.db")
    put("HomeDomain", "Library/CallHistoryDB/CallHistory.storedata", None, name="calls.db")
    _ios_calls(kit, stage / "calls.db")
    put("HomeDomain", "Library/Voicemail/voicemail.db", None, name="vm.db")
    _ios_voicemail(kit, stage / "vm.db", transcripts, put)
    put("CameraRollDomain", "Media/PhotoData/Photos.sqlite", None, name="Photos.sqlite")
    _ios_photos(kit, stage / "Photos.sqlite", captions, put)
    put("HealthDomain", "Health/healthdb_secure.sqlite", None, name="health.db")
    _ios_workouts(kit, stage / "health.db")
    # Browser history and Wi-Fi settings are in every real backup. The vault must leave them out and keep the bookmarks.
    put("HomeDomain", "Library/Safari/History.db", b"SQLite format 3\x00 demo browser history: must not be vaulted")
    put("HomeDomain", "Library/Safari/Bookmarks.db", b"SQLite format 3\x00 demo bookmarks: kept")
    put("SystemPreferencesDomain", "SystemConfiguration/com.apple.wifi.plist", plistlib.dumps({"List of known networks": ["demo-network"]}))
    put("AppDomain-com.google.chrome.ios", "Library/Application Support/Google/Chrome/Default/History", b"demo chrome history: must not be vaulted")
    put("AppDomain-com.example.notes", "Documents/notes.txt", b"Demo notes app file: an ordinary app's data is kept.\n")

    manifest = sqlite3.connect(backup / "Manifest.db")
    manifest.execute("CREATE TABLE Files (fileID TEXT PRIMARY KEY, domain TEXT, relativePath TEXT, flags INTEGER, file BLOB)")
    folders = set()
    for domain, rel, src, when in files:
        file_id = hashlib.sha1(f"{domain}-{rel}".encode()).hexdigest()
        dest = backup / file_id[:2] / file_id
        dest.parent.mkdir(exist_ok=True)
        os.replace(src, dest)
        seconds = kit.ms(when) // 1000
        blob = keyed_archive({"Size": dest.stat().st_size, "LastModified": seconds, "Birth": seconds, "Mode": 33188,
                              "RelativePath": plistlib.UID(2)}, rel)
        manifest.execute("INSERT INTO Files VALUES (?, ?, ?, 1, ?)", (file_id, domain, rel, blob))
        folders.add((domain, rel.rsplit("/", 1)[0]))
    for domain, rel in sorted(folders):
        manifest.execute("INSERT OR IGNORE INTO Files VALUES (?, ?, ?, 2, NULL)", (hashlib.sha1(f"{domain}-{rel}".encode()).hexdigest(), domain, rel))
    manifest.commit()
    manifest.close()
    stage.rmdir()
    pretty = f"+1 ({kit.me[2:5]}) {kit.me[5:8]}-{kit.me[8:]}"
    (backup / "Info.plist").write_bytes(plistlib.dumps({"Phone Number": pretty, "Device Name": "Morgan's iPhone", "Display Name": "Morgan's iPhone",
                                                       "Product Type": "iPhone16,1", "Product Version": "19.1", "Last Backup Date": end}))
    (backup / "Manifest.plist").write_bytes(plistlib.dumps({"IsEncrypted": False, "Version": "10.0", "Date": end, "WasPasscodeSet": True}))
    (backup / "Status.plist").write_bytes(plistlib.dumps({"IsFullBackup": True, "Version": "3.3", "BackupState": "new", "Date": end}))
    return root


def _ios_messages(kit: Kit, path: Path, msgs: list[dict], put) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT, service TEXT, country TEXT);
        CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, guid TEXT, chat_identifier TEXT, style INTEGER, display_name TEXT, service_name TEXT);
        CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        CREATE TABLE message (ROWID INTEGER PRIMARY KEY, guid TEXT, text TEXT, attributedBody BLOB, handle_id INTEGER,
            service TEXT, date INTEGER, is_from_me INTEGER, cache_has_attachments INTEGER, associated_message_type INTEGER,
            associated_message_guid TEXT, item_type INTEGER, is_read INTEGER);
        CREATE TABLE attachment (ROWID INTEGER PRIMARY KEY, guid TEXT, filename TEXT, mime_type TEXT, transfer_name TEXT, total_bytes INTEGER);
        CREATE TABLE message_attachment_join (message_id INTEGER, attachment_id INTEGER);
        """
    )
    handles: dict[tuple, int] = {}
    chats: dict[str, int] = {}
    guids: dict[int, str] = {}

    def handle(value: str, service: str) -> int:
        if (value, service) not in handles:
            handles[(value, service)] = len(handles) + 1
            con.execute("INSERT INTO handle VALUES (?, ?, ?, 'us')", (handles[(value, service)], value, service))
        return handles[(value, service)]

    def reach(pid: str, service: str) -> str:
        """iMessage reaches some people at an email address; their card has the number too."""
        p = kit.cast[pid]
        return p["email"].title() if service == "iMessage" and p["email"] and pid in ("tess", "imani") else p["number"]

    def chat(key: str, service: str, members: list[str], title: str | None) -> int:
        if key not in chats:
            chats[key] = len(chats) + 1
            many = len(members) > 1
            ident = f"chat{int(hashlib.md5(key.encode()).hexdigest()[:15], 16)}" if many else members[0]
            con.execute("INSERT INTO chat VALUES (?, ?, ?, ?, ?, ?)", (chats[key], f"{service};{'+' if many else '-'};{ident}", ident, 43 if many else 45, title, service))
            con.executemany("INSERT INTO chat_handle_join VALUES (?, ?)", [(chats[key], handle(m, service)) for m in members])
        return chats[key]

    rowid = att = 0
    todo = [m for m in msgs if m["phone"] in ("iphone", "both")]
    autos = [{"auto": a, "at": datetime.fromisoformat(a["at"])} for a in kit.plan["autos"]]
    todo += [a for a in autos if _auto_phone(kit, a["auto"]["sender"], a["at"]) == "iphone"]
    for m in sorted(todo, key=lambda m: m["at"]):
        rowid += 1
        r = rnd(kit.seed, "ios", rowid)
        guid = f"{r.getrandbits(32):08X}-{r.getrandbits(16):04X}-{r.getrandbits(16):04X}-{r.getrandbits(16):04X}-{r.getrandbits(48):012X}"
        date = int(apple(kit, m["at"]) * 1e9)
        if "auto" in m:
            sender = m["auto"]["sender"]
            cid = chat(f"auto:{sender}", "SMS", [sender], None)
            con.execute("INSERT INTO message VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (rowid, guid, m["auto"]["body"], None, handle(sender, "SMS"), "SMS", date, 0, 0, 0, None, 0, 1))
            con.execute("INSERT INTO chat_message_join VALUES (?, ?)", (cid, rowid))
            continue
        thread, group = m["thread"], kit.groups.get(m["thread"])
        guids[m["n"]] = guid
        if thread == "self":
            service, members, sender = "SMS", [kit.me_work], None
        elif group:
            service = "SMS"   # every group here has an Android in it, so it is a green group text
            members, sender = [kit.cast[x]["number"] for x in group["members"]], None if m["out"] else kit.cast[m["sender"]]["number"]
        else:
            service = "iMessage" if m["blue"] else "SMS"
            members = [reach(thread, service)]
            sender = None if m["out"] else members[0]
        cid = chat(thread, service, members, group["title"] if group else None)
        hid = handle(sender, service) if sender else (handle(members[0], service) if not group else 0)
        text, blob = m["text"] or None, None
        if text and service == "iMessage" and not m["react"] and r.random() < 0.45 and len(text.encode()) < 60000:
            text, blob = None, typedstream(m["text"])
        target = guids.get(m["target"]["n"]) if m["react"] and m["target"] else None
        con.execute("INSERT INTO message VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (rowid, guid, text, blob, hid, service, date, int(m["out"]), int(bool(m["file"])), m["react"] or 0,
                     f"p:0/{target}" if target else None, 0, 1))
        con.execute("INSERT INTO chat_message_join VALUES (?, ?)", (cid, rowid))
        if m["file"]:
            att += 1
            data, mime, name = attachment(kit, m)
            if mime == "image/jpeg" and m["blue"]:
                name = name.replace(".jpg", ".jpeg")
            rel = f"Library/SMS/Attachments/{guid[:2].lower()}/{guid[2:4].lower()}/{guid}/{name}"
            con.execute("INSERT INTO attachment VALUES (?, ?, ?, ?, ?, ?)", (att, f"at_0_{guid}", f"~/{rel}", mime, name, len(data)))
            con.execute("INSERT INTO message_attachment_join VALUES (?, ?)", (rowid, att))
            if r.random() < 0.85:   # the rest were cleared from the phone: the row stays, the bytes are gone
                put("MediaDomain", rel, data, m["at"])
    for title, when in [("fam ❤️", kit.switch + timedelta(days=20, hours=19)), ("Trivia Goblins 🧠", kit.switch + timedelta(days=48, hours=21))]:
        key = "fam" if title.startswith("fam") else "goblins"   # somebody renamed the group: a system line, not a message
        if key in chats:
            rowid += 1
            con.execute("INSERT INTO message VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (rowid, f"SYS-{rowid}", None, None, 0, "SMS", int(apple(kit, when) * 1e9), 0, 0, 0, None, 2, 1))
            con.execute("INSERT INTO chat_message_join VALUES (?, ?)", (chats[key], rowid))
    con.commit()
    con.close()


def _ios_contacts(kit: Kit, path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE ABPerson (ROWID INTEGER PRIMARY KEY, First TEXT, Last TEXT, Organization TEXT, Nickname TEXT);
        CREATE TABLE ABMultiValue (UID INTEGER PRIMARY KEY, record_id INTEGER, property INTEGER, value TEXT);
        """
    )
    cards = [(kit.owner, [kit.me, kit.me_work], "morgan@example.com")]
    cards += [(p["ios"], [p["number"]], p["email"]) for p in kit.plan["cast"] if p["ios"]]
    uid = 0
    for n, (name, numbers, email) in enumerate(cards, 1):
        first, _, last = name.partition(" ")
        business = any(word in name for word in ("Vet", "Dental", "Tread"))
        con.execute("INSERT INTO ABPerson VALUES (?, ?, ?, ?, NULL)", (n, None if business else first, None if business else last or None, name if business else None))
        for i, number in enumerate(numbers):
            uid += 1
            con.execute("INSERT INTO ABMultiValue VALUES (?, ?, 3, ?)", (uid, n, typed(number, (n + i) % 3)))
        if email:
            uid += 1
            con.execute("INSERT INTO ABMultiValue VALUES (?, ?, 4, ?)", (uid, n, email))
        if n % 5 == 0:
            uid += 1
            con.execute("INSERT INTO ABMultiValue VALUES (?, ?, 5, ?)", (uid, n, f"{100 + n} Example Street"))
    con.commit()
    con.close()


def _ios_calls(kit: Kit, path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE ZCALLRECORD (Z_PK INTEGER PRIMARY KEY, ZDATE REAL, ZDURATION REAL, ZORIGINATED INTEGER,
            ZANSWERED INTEGER, ZCALLTYPE INTEGER, ZUNIQUE_ID TEXT);
        CREATE TABLE ZHANDLE (Z_PK INTEGER PRIMARY KEY, ZVALUE TEXT, ZNORMALIZEDVALUE TEXT);
        CREATE TABLE Z_2REMOTEPARTICIPANTHANDLES (Z_2REMOTEPARTICIPANTCALLS INTEGER, Z_4REMOTEPARTICIPANTHANDLES INTEGER);
        """
    )
    handles: dict[str, int] = {}
    pk = 0
    for n, c in enumerate(kit.plan["calls"]):
        when = datetime.fromisoformat(c["at"])
        if call_phone(kit, c["who"], when) != "iphone":
            continue
        pk += 1
        r = rnd(kit.seed, "call", n)
        number = kit.cast[c["who"]]["number"] if c["who"] in kit.cast else c["who"]
        if number not in handles:
            handles[number] = len(handles) + 1
            con.execute("INSERT INTO ZHANDLE VALUES (?, ?, ?)", (handles[number], typed(number, n % 3), number))
        facetime = c["who"] in ("jules", "tess", "imani") and c["seconds"] and r.random() < 0.25
        con.execute("INSERT INTO ZCALLRECORD VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (pk, apple(kit, when), float(c["seconds"]) + r.random(), int(c["direction"] == "out"), int(c["direction"] in ("in", "out")),
                     8 if facetime else 1, f"{r.getrandbits(64):016X}-{pk}"))
        con.execute("INSERT INTO Z_2REMOTEPARTICIPANTHANDLES VALUES (?, ?)", (pk, handles[number]))
    con.commit()
    con.close()


def _ios_voicemail(kit: Kit, path: Path, transcripts: dict, put) -> None:
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE voicemail (ROWID INTEGER PRIMARY KEY, remote_uid INTEGER, date INTEGER, token TEXT,
        sender TEXT, callback_num TEXT, duration INTEGER, expiration INTEGER, trashed_date INTEGER, flags INTEGER)""")
    rowid = 0
    for v in kit.plan["voicemails"]:
        when = datetime.fromisoformat(v["at"])
        if call_phone(kit, v["who"], when) != "iphone":
            continue
        rowid += 1
        number = kit.cast[v["who"]]["number"] if v["who"] in kit.cast else v["who"]
        seconds = kit.ms(when) // 1000
        con.execute("INSERT INTO voicemail VALUES (?, ?, ?, 'x', ?, ?, ?, ?, ?, ?)",
                    (rowid, rowid, seconds, number if rowid % 4 else None, number, v["seconds"], seconds + 30 * 86400,
                     int(apple(kit, when)) + 86400 if v["trashed"] else 0, 11 if v["trashed"] else 3))
        put("HomeDomain", f"Library/Voicemail/{rowid}.amr", amr(v["seconds"]), when)
        if v["id"] in transcripts:
            put("HomeDomain", f"Library/Voicemail/{rowid}.transcript",
                keyed_archive({"$class": plistlib.UID(3), "confidence": 0.82}, transcripts[v["id"]], {"$classes": ["VMVoicemailTranscript", "NSObject"]}), when)
    con.commit()
    con.close()


def _ios_photos(kit: Kit, path: Path, captions: dict, put) -> None:
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE ZASSET (Z_PK INTEGER PRIMARY KEY, ZUUID TEXT, ZDATECREATED REAL, ZKIND INTEGER,
        ZDIRECTORY TEXT, ZFILENAME TEXT, ZLATITUDE REAL, ZLONGITUDE REAL, ZWIDTH INTEGER, ZHEIGHT INTEGER,
        ZDURATION REAL, ZFAVORITE INTEGER, ZHIDDEN INTEGER, ZTRASHEDSTATE INTEGER)""")
    pk = 0
    for n, p in enumerate(kit.plan["photos"]):
        when = datetime.fromisoformat(p["at"])
        if when < kit.switch:
            continue
        pk += 1
        r = rnd(kit.seed, "photo", n)
        uuid = f"{r.getrandbits(32):08X}-{r.getrandbits(16):04X}-{r.getrandbits(16):04X}-{r.getrandbits(16):04X}-{r.getrandbits(48):012X}"
        folder, name = f"DCIM/{100 + pk // 1000}APPLE", f"IMG_{pk % 10000:04d}.{'MOV' if p['video'] else 'JPG'}"
        cloud = r.random() < 0.05   # an "optimised" phone holds only a pointer: a row with no file
        seconds = round(r.uniform(3, 40), 2) if p["video"] else 0.0
        if cloud:
            folder = "PhotoData/CPLAssets/group1"
        elif p["video"]:
            stub = b"\x00\x00\x00\x14ftypqt  " + bytes(r.randint(2000, 6000))
            put("CameraRollDomain", f"Media/{folder}/{name}", clip(p["kind"], headline(p["why"]), _caption(captions, p["kind"], r), seconds, stub), when)
        else:
            put("CameraRollDomain", f"Media/{folder}/{name}", card(p["kind"], headline(p["why"]), _caption(captions, p["kind"], r), taken=when,
                                                                    offset=kit.offset(when), where=(p["lat"], p["lon"]) if p["gps"] else None), when)
        lat, lon = (p["lat"], p["lon"]) if p["gps"] else (-180.0, -180.0)
        wide = r.random() < 0.7
        con.execute("INSERT INTO ZASSET VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pk, uuid, apple(kit, when), int(p["video"]), folder, name, lat, lon, 1920 if p["video"] else 4032 if wide else 3024,
                     1080 if p["video"] else 3024 if wide else 4032, seconds,
                     int(p["favorite"]), int(r.random() < 0.01), int(r.random() < 0.02)))
    con.commit()
    con.close()


def _ios_workouts(kit: Kit, path: Path) -> None:
    """Runs recorded by the Health app: one GPS point every few seconds."""
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE location_series_data (series_identifier INTEGER, timestamp REAL, longitude REAL, latitude REAL,
        altitude REAL, speed REAL, course REAL, horizontal_accuracy REAL, vertical_accuracy REAL)""")
    home = (kit.plan["places"]["home"]["lat"], kit.plan["places"]["home"]["lon"])
    series = 0
    for n, lp in enumerate(kit.plan["loops"]):
        start = datetime.fromisoformat(lp["start"])
        if lp["kind"] != "run" or start < kit.switch:
            continue
        series += 1
        r = rnd(kit.seed, "run", n)
        steps = lp["minutes"] * 10
        speed = lp["km"] * 1000 / (lp["minutes"] * 60)
        rows = []
        for i in range(steps + 1):
            lat, lon = _loop(home, lp["km"], i / steps, (kit.seed, "loop", n))
            rows.append((series, apple(kit, start) + i * 6, lon + r.gauss(0, 0.00002), lat + r.gauss(0, 0.00002), 1609 + r.uniform(-8, 8),
                         speed * r.uniform(0.85, 1.15), 0.0, r.choice([3.0, 4.5, 6.0, 9.0]), 4.0))
        con.executemany("INSERT INTO location_series_data VALUES (?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()


# -------------------------------------------------------------------- build --

def write_all(kit: Kit, src: Path, msgs: list[dict], transcripts: dict, captions: dict) -> dict[str, Path]:
    """Every export, in a folder beside the factory. Returns where each one is."""
    start, end = datetime.fromisoformat(kit.plan["meta"]["start"]), datetime.fromisoformat(kit.plan["meta"]["end"]) + timedelta(days=1)
    early = datetime(2025, 12, 14, 12, 0)   # an older export of the same phone, so history arrives twice
    overlap = kit.switch + timedelta(days=14)   # both phones were carried for a fortnight
    out = {"sms_early": src / "android" / "sms-20251214.xml", "sms": src / "android" / "sms-20261101.xml",
           "calls": src / "android" / "calls-20261101.xml", "vcf": src / "android" / "contacts.vcf",
           "voicemail": src / "android" / "VisualVoiceMail", "storage": src / "android" / "sdcard",
           "timeline_android": src / "android" / "Timeline.json", "timeline_ios": src / "iphone" / "location-history.json",
           "backup": src / "iphone" / "backup", "reference": src / "reference"}
    (src / "android").mkdir(parents=True, exist_ok=True)
    (src / "iphone").mkdir(parents=True, exist_ok=True)
    out["sms_early"].write_text(android_sms(kit, msgs, until=early), encoding="utf-8")
    out["sms"].write_text(android_sms(kit, msgs), encoding="utf-8")
    out["calls"].write_text(android_calls(kit), encoding="utf-8")
    out["vcf"].write_text(vcard(kit), encoding="utf-8")
    android_voicemail(kit, out["voicemail"])
    android_storage(kit, out["storage"], captions)
    out["timeline_android"].write_text(json.dumps(timeline_android(kit, start, overlap), ensure_ascii=False), encoding="utf-8")
    out["timeline_ios"].write_text(json.dumps(timeline_ios(kit, kit.switch, end), ensure_ascii=False), encoding="utf-8")
    ios_backup(kit, out["backup"], msgs, transcripts, captions)
    reference(kit, out["reference"])
    return out

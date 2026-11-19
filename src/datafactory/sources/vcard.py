"""Contacts from a vCard (.vcf) export. Works for any phone: both the Android
Contacts app and iCloud/iOS can export one."""

from __future__ import annotations

import quopri
import re
from pathlib import Path
from typing import Iterator

from ..models import ContactObs
from ..normalize import normalize_handles

_PROP = re.compile(r"^(?:[\w-]+\.)?(?P<name>[A-Za-z-]+)(?P<params>(?:;[^:]*)?):(?P<value>.*)$")


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for line in text.splitlines():
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        elif lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].upper():
            lines[-1] = lines[-1][:-1] + line  # quoted-printable soft line break
        else:
            lines.append(line)
    return lines


def parse(path: Path, device: dict, region: str, scratch: Path | None = None) -> Iterator[ContactObs]:
    name, raws = None, []
    for line in _unfold(path.read_text(encoding="utf-8", errors="replace")):
        upper = line.strip().upper()
        if upper == "BEGIN:VCARD":
            name, raws = None, []
            continue
        if upper == "END:VCARD":
            handles = normalize_handles(raws, region)
            if name and handles:
                yield ContactObs(display_name=name, handles=handles)
            continue
        match = _PROP.match(line)
        if not match:
            continue
        prop, value = match["name"].upper(), match["value"].strip()
        if "QUOTED-PRINTABLE" in match["params"].upper():
            value = quopri.decodestring(value).decode("utf-8", errors="replace")
        if prop == "FN" and value:
            name = value
        elif prop in ("TEL", "EMAIL") and value:
            raws.append(value)

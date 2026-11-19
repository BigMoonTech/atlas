"""Turn the many spellings of a phone number or email into one canonical handle.

A handle is how a person is reached: an E.164 phone number (+12025550143), a
lowercased email (iMessage), a bare short code (22000) or an alphanumeric
sender id (verizon). Every source is normalised through here so the same
person lines up across an iPhone and two Androids.
"""

from __future__ import annotations

import re

import phonenumbers

_PLACEHOLDERS = {"", "null", "insert-address-token", "unknown", "(unknown)"}
_SCHEME = re.compile(r"^(tel|mailto|sms|e):", re.I)


def normalize_handle(raw: str | None, region: str = "US") -> str | None:
    if raw is None:
        return None
    value = _SCHEME.sub("", raw.strip())
    if value.lower() in _PLACEHOLDERS:
        return None
    if "@" in value:
        return value.lower()
    if re.search(r"[A-Za-z]", value):
        return re.sub(r"\s+", "", value).lower()
    digits = re.sub(r"\D", "", value)
    if not digits:
        return None
    try:
        number = phonenumbers.parse(value, region)
        if phonenumbers.is_possible_number(number):
            return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    return digits


def normalize_handles(raws, region: str = "US", exclude=()) -> list[str]:
    """Normalise, drop blanks and anything in `exclude`, dedupe, sort."""
    skip = set(exclude)
    out = {h for h in (normalize_handle(r, region) for r in raws) if h and h not in skip}
    return sorted(out)

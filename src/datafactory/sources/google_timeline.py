"""Google Maps Timeline, as exported from a phone.

Since 2024 Timeline lives on the device, and each phone exports its own file
(Android: Settings > Location > Location services > Timeline > Export; iPhone:
Google Maps > Your Timeline > Location and privacy settings > Export).

Two layouts exist. Android writes an object with `semanticSegments` (visits,
activities and timeline paths) plus `rawSignals` (individual position fixes).
iOS writes a bare list of segments. Both are read here. The export carries
coordinates and Google place ids but no place names.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

from ..models import LocationObs

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _latlng(value) -> tuple[float, float] | None:
    """'39.7392°, -104.9903°', 'geo:39.7392,-104.9903' or {'latLng': ...} -> (lat, lon)."""
    if isinstance(value, dict):
        if "latitudeE7" in value and "longitudeE7" in value:
            return value["latitudeE7"] / 1e7, value["longitudeE7"] / 1e7
        value = value.get("latLng") or value.get("LatLng") or value.get("point")
    if not isinstance(value, str):
        return None
    found = _NUMBER.findall(value)
    if len(found) < 2:
        return None
    lat, lon = float(found[0]), float(found[1])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return lat, lon


def _when(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else None


def _ms(when: datetime | None) -> int | None:
    return int(when.timestamp() * 1000) if when else None


def _segment(seg: dict, n: int) -> Iterator[LocationObs]:
    start, end = _when(seg.get("startTime")), _when(seg.get("endTime"))
    visit, activity = seg.get("visit"), seg.get("activity")
    if isinstance(visit, dict) and start:
        top = visit.get("topCandidate") or {}
        spot = _latlng(top.get("placeLocation"))
        if spot:
            extra = {"place_id": top.get("placeId") or top.get("placeID"), "probability": visit.get("probability")}
            yield LocationObs(
                source_pk=f"visit:{n}", at_ms=_ms(start), end_ms=_ms(end), latitude=spot[0], longitude=spot[1],
                kind="visit", label=top.get("semanticType"), extra={k: v for k, v in extra.items() if v is not None},
            )
    if isinstance(activity, dict) and start:
        begin, finish = _latlng(activity.get("start")), _latlng(activity.get("end"))
        if begin:
            extra = {"distance_m": activity.get("distanceMeters")}
            if finish:
                extra["end_latitude"], extra["end_longitude"] = finish
            yield LocationObs(
                source_pk=f"move:{n}", at_ms=_ms(start), end_ms=_ms(end), latitude=begin[0], longitude=begin[1],
                kind="move", label=(activity.get("topCandidate") or {}).get("type"),
                extra={k: v for k, v in extra.items() if v is not None},
            )
    for i, point in enumerate(seg.get("timelinePath") or []):
        spot = _latlng(point.get("point"))
        when = _when(point.get("time"))
        if when is None and start and point.get("durationMinutesOffsetFromStartTime") is not None:
            try:  # the iOS layout gives minutes from the segment start
                when = start + timedelta(minutes=float(point["durationMinutesOffsetFromStartTime"]))
            except (TypeError, ValueError):
                when = None
        if spot and when:
            yield LocationObs(source_pk=f"path:{n}:{i}", at_ms=_ms(when), latitude=spot[0], longitude=spot[1], kind="path")


def parse(path: Path, device: dict, region: str, scratch: Path | None = None) -> Iterator[LocationObs]:
    data = json.loads(path.read_text(encoding="utf-8"))
    segments = data if isinstance(data, list) else data.get("semanticSegments") or []
    for n, seg in enumerate(segments):
        if isinstance(seg, dict):
            yield from _segment(seg, n)
    signals = data.get("rawSignals") if isinstance(data, dict) else None
    for n, signal in enumerate(signals or []):
        position = signal.get("position") if isinstance(signal, dict) else None
        if not isinstance(position, dict):
            continue
        spot, when = _latlng(position), _when(position.get("timestamp"))
        if spot and when:
            yield LocationObs(
                source_pk=f"fix:{n}", at_ms=_ms(when), latitude=spot[0], longitude=spot[1], kind="path",
                accuracy_m=position.get("accuracyMeters"), extra={"source": position.get("source")},
            )

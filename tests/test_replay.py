"""The day replay's document: one day of movements and contacts as plain data.

All names and numbers are fictional (555-01xx range); coordinates are public
landmarks and the town names do not exist.
"""

from __future__ import annotations

import json

import duckdb
import pytest
from test_pipeline import ms

from datafactory import warehouse
from datafactory.cli import main
from datafactory.config import Config
from datafactory.dashboard import track
from datafactory.dashboard.server import open_db

DANA, SAM, ME = "+12025550143", "+12025550166", "+12025550100"

SMS = f"""<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<smses count="5">
  <sms address="{DANA}" date="{ms(2026, 3, 2, 9, 30, 0)}" type="1" body="Is the new computer on the network yet?" contact_name="Dana Client" />
  <sms address="{DANA}" date="{ms(2026, 3, 2, 9, 30, 20)}" type="1" body="No rush." contact_name="Dana Client" />
  <sms address="{DANA}" date="{ms(2026, 3, 2, 9, 31, 0)}" type="2" body="Nearly. Moving it to the rack now." contact_name="Dana Client" />
  <sms address="{SAM}" date="{ms(2026, 3, 5, 10, 0, 0)}" type="1" body="Lunch on Friday?" contact_name="Sam Friend" />
  <sms address="{SAM}" date="{ms(2026, 3, 5, 10, 0, 5)}" type="2" body="Yes!" contact_name="Sam Friend" />
</smses>
"""
CALLS = f"""<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<calls count="2">
  <call number="{DANA}" duration="130" date="{ms(2026, 3, 2, 8, 5, 0)}" type="1" contact_name="Dana Client" />
  <call number="2025550199" duration="0" date="{ms(2026, 3, 2, 20, 0, 0)}" type="3" contact_name="(Unknown)" />
</calls>
"""

HOME, SITE, SITE_DOOR = "39.7392°, -104.9903°", "40.0150°, -105.2705°", "40.0153°, -105.2702°"
TIMELINE = {"semanticSegments": [
    {"startTime": "2026-03-01T00:00:00.000+00:00", "endTime": "2026-03-02T08:15:00.000+00:00",
     "visit": {"topCandidate": {"placeId": "home", "semanticType": "HOME", "placeLocation": {"latLng": HOME}}}},
    {"startTime": "2026-03-02T08:15:00.000+00:00", "endTime": "2026-03-02T09:00:00.000+00:00",
     "activity": {"start": {"latLng": HOME}, "end": {"latLng": SITE}, "distanceMeters": 39000,
                  "topCandidate": {"type": "IN_PASSENGER_VEHICLE"}}},
    {"startTime": "2026-03-02T08:00:00.000+00:00", "endTime": "2026-03-02T10:00:00.000+00:00",
     "timelinePath": [{"point": "39.8300°, -105.0800°", "time": "2026-03-02T08:25:00.000+00:00"},
                      {"point": "39.9200°, -105.1700°", "time": "2026-03-02T08:40:00.000+00:00"},
                      {"point": "40.0000°, -105.2500°", "time": "2026-03-02T08:55:00.000+00:00"},
                      {"point": SITE, "time": "2026-03-02T09:00:00.000+00:00"}]},  # the same instant and spot as the arrival
    {"startTime": "2026-03-02T09:00:00.000+00:00", "endTime": "2026-03-02T10:30:00.000+00:00",
     "visit": {"topCandidate": {"placeId": "site", "placeLocation": {"latLng": SITE}}}},
    {"startTime": "2026-03-02T10:30:00.000+00:00", "endTime": "2026-03-02T12:30:00.000+00:00",
     "visit": {"topCandidate": {"placeId": "site-door", "placeLocation": {"latLng": SITE_DOOR}}}},
    {"startTime": "2026-03-02T12:30:00.000+00:00", "endTime": "2026-03-02T13:20:00.000+00:00",
     "activity": {"start": {"latLng": SITE_DOOR}, "end": {"latLng": HOME}, "topCandidate": {"type": "WALKING"}}},
    {"startTime": "2026-03-02T13:20:00.000+00:00", "endTime": "2026-03-03T02:00:00.000+00:00",
     "visit": {"topCandidate": {"placeId": "home", "semanticType": "HOME", "placeLocation": {"latLng": HOME}}}},
]}


@pytest.fixture(scope="module")
def home(tmp_path_factory):
    root = tmp_path_factory.mktemp("replay")
    home, src = root / "home", root / "exports"
    src.mkdir()
    (src / "sms.xml").write_text(SMS)
    (src / "calls.xml").write_text(CALLS)
    (src / "Timeline.json").write_text(json.dumps(TIMELINE))

    def run(*argv: str) -> None:
        main(["--home", str(home), *argv])

    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"
    cfg.save()
    run("device", "add", "phone", "--platform", "android", "--number", ME)
    run("ingest", "android-smsbr-xml", str(src / "sms.xml"), "--device", "phone")
    run("ingest", "android-smsbr-calls", str(src / "calls.xml"), "--device", "phone")
    run("ingest", "google-timeline", str(src / "Timeline.json"), "--device", "phone")
    con = warehouse.connect(Config.load(home))
    con.executemany("INSERT INTO ref.city VALUES (?, ?, ?, ?, ?, ?)", [
        ("Exampleville", "Colorado", "US", 39.74, -104.99, 5000), ("Sampleton", "Colorado", "US", 40.01, -105.27, 3000)])
    warehouse.build(con)
    con.close()
    return home


def document(home, date: str) -> dict:
    with open_db(Config.load(home)) as con:
        doc = track.day_track(con, date)
    json.dumps(doc)  # everything in it is plain data
    return doc


def test_a_trip_day_becomes_points_stops_moves_and_events(home):
    doc = document(home, "2026-03-02")
    assert doc["date"] == "2026-03-02" and doc["timezone_note"] is None and doc["truncated"] is False
    assert doc["home"] == {"lat": 39.739, "lon": -104.99}

    points = doc["points"]
    times = [p[0] for p in points]
    assert times == sorted(times) and times[0] == 0 and times[-1] == 86400      # inside the day, clipped at both ends
    assert len({(p[0], p[1], p[2]) for p in points}) == len(points)             # no instant-and-spot twice
    assert points[0] == [0, 39.7392, -104.9903, "visit"]
    assert [p[0] for p in points if p[3] == "path"] == [30300, 31200, 32100, 32400]
    # 09:00 at the site is the end of the drive, the start of the visit and a recorded fix: one point, the fix.
    assert [p for p in points if p[0] == 32400] == [[32400, 40.015, -105.2705, "path"]]
    assert {p[3] for p in points} == {"visit", "move", "path"}

    first, site, last = doc["stops"]
    assert (first["from"], first["to"], first["home"], first["label"]) == (0, 29700, True, "HOME")
    assert first["place"] == "Exampleville, Colorado" and first["km_from_home"] < 0.3
    # Two back-to-back visits a few metres apart are one stay.
    assert (site["from"], site["to"], site["home"], site["label"]) == (32400, 45000, False, None)
    assert site["place"] == "Sampleton, Colorado" and 38 < site["km_from_home"] < 40
    assert (last["from"], last["to"], last["home"]) == (48000, 86400, True)     # runs past midnight: clipped
    # A stay cut at midnight says so, because its "from" or "to" is then not an arrival or a departure.
    assert [(s["began_before"], s["ends_after"]) for s in doc["stops"]] == [(True, False), (False, False), (False, True)]

    drive, walk = doc["moves"]
    assert drive == {"from": 29700, "to": 32400, "how": "in a vehicle", "km": 39.0, "km_measured": True,
                     "began_before": False, "ends_after": False}
    assert (walk["from"], walk["to"], walk["how"]) == (45000, 48000, "on foot")
    assert 38 < walk["km"] < 40 and walk["km_measured"] is False                # no recorded distance: straight line

    call, burst, reply, missed = doc["events"]
    assert (call["t"], call["type"], call["direction"], call["who"], call["n"]) == (29100, "call", "in", "Dana Client", 1)
    assert call["person"].startswith("p_") and call["duration_s"] == 130
    assert (burst["t"], burst["type"], burst["direction"], burst["who"], burst["n"]) == (34200, "message", "in", "Dana Client", 2)
    assert (reply["t"], reply["direction"], reply["who"], reply["n"]) == (34260, "out", "Dana Client", 1)
    assert reply["conversation_key"] == burst["conversation_key"] and len(burst["conversation_key"]) == 32
    assert (missed["t"], missed["direction"], missed["person"]) == (72000, "missed", "h:+12025550199")

    assert doc["bounds"] == {"south": 39.7392, "west": -105.2705, "north": 40.0153, "east": -104.9903}
    assert 77 < doc["distance_km"] < 80
    # Only the drive was recorded (fixes a quarter of an hour apart). The walk home is a straight-line guess.
    assert 38 < doc["distance_recorded_km"] < 40
    assert doc["distance_km"] - doc["distance_recorded_km"] == pytest.approx(walk["km"], abs=0.1)
    summary = doc["summary"]
    assert (summary["first_t"], summary["last_t"], summary["stops"]) == (29100, 72000, 1)
    assert summary["away_h"] == 5.08 and 38 < summary["far_km"] < 40           # 08:15 to 13:20
    assert summary["unaccounted_h"] == 0                                        # stops and moves cover the whole day
    assert summary["contacts"] == 2 and summary["moved_km"] == 39.0            # the measured drive, not the guessed walk


def test_a_day_with_only_messages_has_events_and_no_track(home):
    doc = document(home, "2026-03-05")
    assert doc["points"] == [] and doc["stops"] == [] and doc["moves"] == [] and doc["bounds"] is None
    assert doc["distance_km"] == 0 and doc["home"] == {"lat": 39.739, "lon": -104.99}
    assert [(e["t"], e["type"], e["direction"], e["who"]) for e in doc["events"]] == [
        (36000, "message", "in", "Sam Friend"), (36005, "message", "out", "Sam Friend")]
    assert doc["distance_recorded_km"] == 0
    assert doc["summary"] == {"first_t": 36000, "last_t": 36005, "stops": 0, "away_h": None, "unaccounted_h": None,
                              "far_km": None, "moved_km": None, "contacts": 1}


def test_a_day_spent_at_home_is_one_clipped_stop(home):
    doc = document(home, "2026-03-01")
    (stop,) = doc["stops"]
    assert (stop["from"], stop["to"], stop["home"]) == (0, 86400, True)
    assert (stop["began_before"], stop["ends_after"]) == (False, True)          # it began at midnight exactly
    assert doc["summary"]["unaccounted_h"] == 0 and doc["distance_recorded_km"] == 0
    assert doc["points"] == [[0, 39.7392, -104.9903, "visit"], [86400, 39.7392, -104.9903, "visit"]]
    assert doc["distance_km"] == 0 and doc["summary"]["away_h"] == 0 and doc["summary"]["first_t"] is None


def test_an_empty_day_is_an_empty_document(home):
    doc = document(home, "2026-04-01")
    empty = track.empty_document("2026-04-01")
    assert {**doc, "home": None} == empty and doc["home"] is not None  # home is known whatever the day
    assert empty["points"] == [] and empty["events"] == [] and empty["bounds"] is None


def test_a_warehouse_without_locations_does_not_raise(home, tmp_path):
    cfg = Config.load(home)
    old = tmp_path / "old-home"
    old.mkdir()
    for name in ("config.json", "warehouse.duckdb"):
        (old / name).write_bytes((home / name).read_bytes())
    con = duckdb.connect(str(old / "warehouse.duckdb"))
    for statement in ("DROP VIEW mart.day_place", "DROP VIEW mart.location", "DROP TABLE core.place_cell",
                      "DROP TABLE core.location", "DROP TABLE stg.location_obs"):
        con.execute(statement)
    con.close()
    assert cfg.db_path.name == "warehouse.duckdb"
    doc = document(old, "2026-03-02")
    assert doc["home"] is None and doc["points"] == [] and doc["stops"] == [] and doc["moves"] == []
    assert doc["bounds"] is None and doc["distance_km"] == 0 and doc["summary"]["away_h"] is None
    assert len(doc["events"]) == 4  # the contacts are still the owner's day
    # Nothing at all to read: the plain empty document, still no error.
    bare = duckdb.connect()
    assert track.day_track(bare, "2026-03-02") == track.empty_document("2026-03-02")
    # A table that is there but has the wrong shape is a bug, and is not passed off as "no calls".
    bare.execute("CREATE SCHEMA mart")
    bare.execute("CREATE TABLE mart.call (started_at TIMESTAMPTZ)")
    with pytest.raises(duckdb.BinderException):
        track.day_track(bare, "2026-03-02")
    bare.close()


def bare_warehouse(zone: str = "UTC"):
    """An in-memory stand-in with just the columns day_track reads. No message, call or voicemail views at all."""
    con = duckdb.connect()
    con.execute(f"SET TimeZone = '{zone}'")
    con.execute("CREATE SCHEMA mart")
    con.execute("CREATE SCHEMA stg")
    con.execute("""CREATE TABLE mart.location (kind VARCHAR, started_at TIMESTAMPTZ, ended_at TIMESTAMPTZ,
                   latitude DOUBLE, longitude DOUBLE, accuracy_m DOUBLE, label VARCHAR, city VARCHAR, region VARCHAR,
                   country VARCHAR)""")
    con.execute("""CREATE TABLE stg.location_obs (kind VARCHAR, started_at TIMESTAMPTZ, ended_at TIMESTAMPTZ,
                   latitude DOUBLE, longitude DOUBLE, label VARCHAR, extra VARCHAR)""")
    con.execute("""CREATE TABLE mart.photo (taken_at TIMESTAMPTZ, latitude DOUBLE, longitude DOUBLE, has_gps BOOLEAN,
                   hidden BOOLEAN)""")
    return con


def place(con, kind: str, start: str, end: str | None, lat: float, lon: float, label: str | None = None) -> None:
    con.execute("INSERT INTO mart.location VALUES (?, ?, ?, ?, ?, NULL, ?, NULL, NULL, NULL)",
                [kind, start, end, lat, lon, label])


def test_guessed_distance_and_unknown_hours_are_kept_apart_from_recorded_ones():
    con = bare_warehouse()
    place(con, "visit", "2026-03-01 20:00:00+00", "2026-03-02 08:00:00+00", 39.74, -104.99, "HOME")
    place(con, "photo", "2026-03-02 11:00:05+00", None, 40.0, -105.0)
    place(con, "visit", "2026-03-02 21:00:00+00", "2026-03-03 09:00:00+00", 40.5, -105.5)
    con.execute("INSERT INTO mart.photo VALUES ('2026-03-02 11:00:05+00', 40.0, -105.0, true, false)")
    # A drive that began the evening before and a walk measured on the day itself.
    con.execute("""INSERT INTO stg.location_obs VALUES
        ('move', '2026-03-01 23:30:00+00', '2026-03-02 00:20:00+00', 39.0, -104.0, 'IN_PASSENGER_VEHICLE',
         '{"distance_m": 90000, "end_latitude": 39.74, "end_longitude": -104.99}'),
        ('move', '2026-03-02 08:00:00+00', '2026-03-02 08:10:00+00', 39.74, -104.99, 'WALKING',
         '{"distance_m": 600, "end_latitude": 39.745, "end_longitude": -104.99}')""")
    doc = track.day_track(con, "2026-03-02")
    con.close()
    # Nearly a hundred kilometres lie between the known spots, and none of that route was recorded.
    assert 95 < doc["distance_km"] < 105 and doc["distance_recorded_km"] == 0
    overnight, walk = doc["moves"]
    assert (overnight["from"], overnight["to"], overnight["began_before"], overnight["km"]) == (0, 1200, True, 90.0)
    assert (walk["km"], walk["km_measured"], walk["began_before"], walk["ends_after"]) == (0.6, True, False, False)
    # The day's measured total leaves out the drive that midnight cut: its 90 km are not all this day's.
    assert doc["summary"]["moved_km"] == 0.6
    # Away for the walk and from 21:00; 08:10 to 21:00 is covered by no stop or move.
    assert doc["summary"]["away_h"] == pytest.approx(3.5, abs=0.01)
    assert doc["summary"]["unaccounted_h"] == pytest.approx(12.83, abs=0.01)
    home_stop, far_stop = doc["stops"]
    assert (home_stop["began_before"], home_stop["ends_after"]) == (True, False)
    assert (far_stop["from"], far_stop["to"], far_stop["began_before"], far_stop["ends_after"]) == (75600, 86400, False, True)


def test_the_hour_the_clocks_repeat_keeps_its_true_order():
    con = bare_warehouse("America/Denver")
    con.execute("""CREATE TABLE mart.call (call_id VARCHAR, started_at TIMESTAMPTZ, direction VARCHAR, duration_s INTEGER,
                   party_name VARCHAR, handle VARCHAR, person_id VARCHAR)""")
    # 2026-11-01: 02:00 daylight time becomes 01:00 standard time, so 01:00-02:00 happens twice.
    walk = [("2026-11-01 01:10:00-06", 40.00), ("2026-11-01 01:50:00-06", 40.01), ("2026-11-01 01:20:00-07", 40.02),
            ("2026-11-01 01:40:00-07", 40.03), ("2026-11-01 02:10:00-07", 40.04)]
    for instant, lat in reversed(walk):
        place(con, "path", instant, None, lat, -105.0)
    con.execute("""INSERT INTO mart.call VALUES
        ('b', '2026-11-01 01:05:00-07', 'out', 30, 'Sam Friend', '+12025550166', NULL),
        ('a', '2026-11-01 01:55:00-06', 'in', 60, 'Dana Client', '+12025550143', NULL)""")
    doc = track.day_track(con, "2026-11-01")
    con.close()
    assert "25 hours" in doc["timezone_note"]
    assert [p[1] for p in doc["points"]] == [40.00, 40.01, 40.02, 40.03, 40.04]          # as walked, no zigzag
    assert [p[0] for p in doc["points"]] == [4200, 6600, 6600, 6600, 7800]                # the clock never runs back
    assert [(e["who"], e["t"]) for e in doc["events"]] == [("Dana Client", 6900), ("Sam Friend", 6900)]
    # True gaps of 40, 30, 20 and 30 minutes: only the 20-minute leg counts as recorded, whatever the clock read.
    assert doc["distance_km"] == pytest.approx(4.45, abs=0.02) and doc["distance_recorded_km"] == pytest.approx(1.11, abs=0.01)


def test_hidden_photos_stay_out_unless_asked_for():
    con = bare_warehouse()
    for instant, lat, hidden in (("2026-03-02 11:00:00+00", 40.0, True), ("2026-03-02 12:00:00+00", 40.1, False)):
        place(con, "photo", instant, None, lat, -105.0)
        con.execute("INSERT INTO mart.photo VALUES (?, ?, -105.0, true, ?)", [instant, lat, hidden])
    shown, everything = track.day_track(con, "2026-03-02"), track.day_track(con, "2026-03-02", hidden=True)
    con.close()
    assert shown["points"] == [[43200, 40.1, -105.0, "photo"]]
    assert [(e["t"], e["type"], e["n"], e["located"]) for e in shown["events"]] == [(43200, "photo", 1, 1)]
    assert [p[0] for p in everything["points"]] == [39600, 43200] and len(everything["events"]) == 2


def test_long_days_are_thinned_and_busy_days_folded():
    track_points = [[t, 39.0 + t / 1e6, -105.0, "path"] for t in range(12000)]
    track_points[0][3] = track_points[-1][3] = track_points[6001][3] = "visit"
    thinned, truncated = track._thin(track_points, track.MAX_POINTS)
    assert truncated and len(thinned) == track.MAX_POINTS
    assert thinned[0] == track_points[0] and thinned[-1] == track_points[-1] and track_points[6001] in thinned
    assert [p[0] for p in thinned] == sorted(p[0] for p in thinned)
    assert track._thin(track_points[:10], track.MAX_POINTS) == (track_points[:10], False)

    chatter = [{"t": minute * 60, "type": "message", "direction": "in", "who": "Dana Client",
                "conversation_key": f"thread{minute % 3}", "n": 1, "thread": "Dana Client", "group": False, "attachments": 1}
               for minute in range(1440)]
    chatter.append({"t": 600, "type": "call", "direction": "in", "who": "Dana Client", "person": "p_1", "n": 1, "duration_s": 5})
    events, cut = track._cap_events(list(chatter), 1000)
    assert not cut and len(events) == 288 * 3 + 1                               # five-minute slices per thread, call kept
    assert sum(e["n"] for e in events if e["type"] == "message") == 1440
    assert events[0] == {**chatter[0], "n": 2, "attachments": 2} and chatter[0]["n"] == 1   # folded copies, inputs untouched
    assert track._cap_events(list(chatter), 10) == (track._fold(track._fold(track._fold(chatter, 300), 900), 3600)[:10], True)


def test_a_day_the_clocks_change_says_so():
    con = duckdb.connect()
    con.execute("SET TimeZone = 'America/Denver'")
    assert "23 hours" in track._clock_note(con, "2026-03-08")
    assert track._clock_note(con, "2026-03-09") is None
    con.close()


def test_journeys_span_and_life_are_found_from_positions_alone(tmp_path, monkeypatch, capsys):
    """The fictional demo factory has two drives to a town 39 km away and six located pictures."""
    import importlib.util
    from pathlib import Path

    from datafactory import localai
    from datafactory.dashboard import journeys

    monkeypatch.setattr(localai, "chat_json", localai.chat_json)
    monkeypatch.setattr(localai, "model_name", localai.model_name)
    spec = importlib.util.spec_from_file_location("demo_home", Path(__file__).resolve().parents[1] / "scripts" / "demo_home.py")
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    demo.build(tmp_path / "demo")
    capsys.readouterr()
    from datafactory import cases
    from datafactory.config import Config

    con = cases._open(Config.load(tmp_path / "demo"))
    found = journeys.journeys(con)
    assert [(j["start"], j["end"], j["kind"], j["title"]) for j in found["journeys"]] == [
        ("2026-03-24", "2026-03-26", "trip", "Farhaven, Colorado"),
        ("2026-03-17", "2026-03-17", "outing", "Samplebrook, Colorado"), ("2026-03-02", "2026-03-02", "outing", "Samplebrook, Colorado")]
    assert 38 < found["journeys"][1]["far_km"] < 40 and found["years"][0]["outings"] == 2 and found["years"][0]["trips"] == 1
    trip = journeys.span(con, "2026-03-24", "2026-03-26")
    nights = [s for s in trip["stops"] if not s["home"] and s["to"] - s["from"] > 12 * 3600]
    assert len(trip["days"]) == 3 and len(nights) == 2            # each night away is one stay across midnight
    assert trip["distance_km"] > 600 and len(trip["photos"]) in (0, 7)
    # A single stray position far away is a glimpse, not a trip.
    one = {"far": 900.0, "where": "Elsewhere", "at": (1.0, 1.0), "places": {}, "n": 1}
    assert one["n"] < 2

    doc = journeys.span(con, "2026-03-01", "2026-03-02")
    assert doc["days"] == ["2026-03-01", "2026-03-02"]
    times = [p[0] for p in doc["points"]]
    assert times == sorted(times) and times[-1] > 86400          # the second day continues the clock
    assert sum(1 for s in doc["stops"] if s["home"]) == 2         # the night at home is one stay, not two
    pytest.importorskip("PIL.Image")
    assert len(doc["photos"]) == 4 and all(86400 < p["t"] < 2 * 86400 and p["path"] for p in doc["photos"])

    life = journeys.places(con)
    assert life["totals"]["towns"] >= 4 and life["places"][0]["name"] == "Exampleville, Colorado"
    assert journeys.on_this_day(con, "2027-03-02")[0]["date"] == "2026-03-02"
    con.close()

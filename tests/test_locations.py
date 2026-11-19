"""Where the owner was: Google Timeline, photo GPS, workout routes, place names.

All coordinates are public landmarks or made up; "Exampleville" does not exist.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest
from test_pipeline import query

from datafactory import localai, warehouse
from datafactory.cli import main
from datafactory.config import Config
from datafactory.dashboard import queries
from datafactory.sources import folder, google_timeline, ios_backup

ANDROID_TIMELINE = {
    "semanticSegments": [
        {
            "startTime": "2026-03-02T09:00:00.000-07:00", "endTime": "2026-03-02T12:30:00.000-07:00",
            "visit": {"probability": 0.9, "topCandidate": {
                "placeId": "ChIJexample", "semanticType": "WORK",
                "placeLocation": {"latLng": "39.7392°, -104.9903°"}}},
        },
        {
            "startTime": "2026-03-02T12:30:00.000-07:00", "endTime": "2026-03-02T13:10:00.000-07:00",
            "activity": {"start": {"latLng": "39.7392°, -104.9903°"}, "end": {"latLng": "40.0150°, -105.2705°"},
                         "distanceMeters": 39000.5, "topCandidate": {"type": "IN_PASSENGER_VEHICLE"}},
        },
        {
            "startTime": "2026-03-02T12:00:00.000-07:00", "endTime": "2026-03-02T14:00:00.000-07:00",
            "timelinePath": [{"point": "39.8000°, -105.0500°", "time": "2026-03-02T12:40:00.000-07:00"},
                             {"point": "0.0°, 0.0°", "time": "2026-03-02T12:41:00.000-07:00"}],
        },
        {"startTime": "2026-03-02T15:00:00.000-07:00", "timelineMemory": {"trip": {}}},
    ],
    "rawSignals": [
        {"position": {"LatLng": "40.0150°, -105.2705°", "accuracyMeters": 12, "source": "GPS",
                      "timestamp": "2026-03-02T13:15:00.000-07:00"}},
        {"wifiScan": {"deliveryTime": "2026-03-02T13:15:00.000-07:00"}},
    ],
}
IOS_TIMELINE = [
    {"startTime": "2026-03-03T10:00:00.000-07:00", "endTime": "2026-03-03T11:00:00.000-07:00",
     "visit": {"topCandidate": {"placeID": "ChIJother", "placeLocation": "geo:40.015000,-105.270500"}}},
    {"startTime": "2026-03-03T11:00:00.000-07:00", "endTime": "2026-03-03T11:30:00.000-07:00",
     "timelinePath": [{"point": "geo:40.02,-105.25", "durationMinutesOffsetFromStartTime": "10"}]},
]


def test_timeline_parser_reads_both_layouts(tmp_path):
    android = tmp_path / "Timeline.json"
    android.write_text(json.dumps(ANDROID_TIMELINE))
    obs = list(google_timeline.parse(android, {}, "US"))
    assert [o.kind for o in obs] == ["visit", "move", "path", "path"]
    visit, move, path, fix = obs
    assert (visit.latitude, visit.longitude, visit.label) == (39.7392, -104.9903, "WORK")
    assert visit.end_ms - visit.at_ms == 3.5 * 3600 * 1000
    assert visit.at_ms == int(datetime(2026, 3, 2, 16, 0, tzinfo=timezone.utc).timestamp() * 1000)
    assert move.label == "IN_PASSENGER_VEHICLE" and move.extra["end_latitude"] == 40.015
    assert fix.accuracy_m == 12 and fix.extra == {"source": "GPS"}

    ios = tmp_path / "ios.json"
    ios.write_text(json.dumps(IOS_TIMELINE))
    visit, path = list(google_timeline.parse(ios, {}, "US"))
    assert (visit.kind, visit.latitude, visit.extra["place_id"]) == ("visit", 40.015, "ChIJother")
    assert path.at_ms - visit.at_ms == 70 * 60 * 1000  # 11:00 + 10 minutes


def make_photo(path, when="2026:03:02 10:15:00", offset="-07:00", gps=True):
    Image = pytest.importorskip("PIL.Image")
    from PIL import ExifTags

    image = Image.new("RGB", (8, 6), "white")
    exif = image.getexif()
    detail = exif.get_ifd(ExifTags.IFD.Exif)
    detail[36867] = when
    if offset:
        detail[36881] = offset
    if gps:
        ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
        ifd[1], ifd[2], ifd[3], ifd[4] = "N", (39.0, 44.0, 21.12), "W", (104.0, 59.0, 25.08)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, exif=exif)


@pytest.fixture()
def located(tmp_path):
    home, src = tmp_path / "home", tmp_path / "exports"
    camera = src / "DCIM" / "Camera"
    make_photo(camera / "20260302_101500.jpg")
    make_photo(camera / "no-gps.jpg", gps=False, offset=None)
    (camera / "20260302_180000.mp4").write_bytes(b"not really a video")
    (camera / ".thumbnails").mkdir()
    make_photo(camera / ".thumbnails" / "20260302_101500.jpg")
    (src / "DCIM" / "notes.txt").write_text("x")
    (src / "Timeline.json").write_text(json.dumps(ANDROID_TIMELINE))

    def run(*argv):
        main(["--home", str(home), *argv])

    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "America/Denver"
    cfg.save()
    run("device", "add", "galaxy", "--platform", "android")
    run("ingest", "folder", str(src / "DCIM"), "--device", "galaxy")
    run("ingest", "google-timeline", str(src / "Timeline.json"), "--device", "galaxy")
    return home, run


def test_android_photos_get_capture_time_and_gps(located):
    home, _ = located
    photos = query(home, "SELECT asset_id, kind, has_gps, round(latitude, 4), taken_at AT TIME ZONE 'UTC' FROM mart.photo ORDER BY asset_id")
    assert photos == [
        ("DCIM/Camera/20260302_101500.jpg", "image", True, 39.7392, datetime(2026, 3, 2, 17, 15)),
        ("DCIM/Camera/20260302_180000.mp4", "video", False, None, datetime(2026, 3, 3, 1, 0)),  # from the name, local time
        ("DCIM/Camera/no-gps.jpg", "image", False, None, datetime(2026, 3, 2, 17, 15)),  # no offset: device timezone
    ]


def test_locations_merge_sources_and_reload_cleanly(located):
    home, run = located
    kinds = dict(query(home, "SELECT kind, count(*) FROM core.location GROUP BY kind"))
    assert kinds == {"visit": 1, "move": 1, "path": 2, "photo": 1}
    run("rebuild")
    assert dict(query(home, "SELECT kind, count(*) FROM core.location GROUP BY kind")) == kinds
    assert query(home, "SELECT n_locations FROM meta.snapshot WHERE source_type = 'google-timeline'") == [(4,)]


def test_places_are_named_from_the_reference_list_and_reach_day_view_and_ask(located):
    home, _ = located
    cfg = Config.load(home)
    con = warehouse.connect(cfg)
    assert queries.day_places(con, "2026-03-02")[0]["city"] is None  # no reference list yet: coordinates only
    con.executemany("INSERT INTO ref.city VALUES (?, ?, ?, ?, ?, ?)", [
        ("Exampleville", "Colorado", "US", 39.74, -104.99, 5000),
        ("Sampleton", "Colorado", "US", 40.01, -105.27, 3000),
        ("Faraway", "Nowhere", "US", 10.0, 10.0, 1),
    ])
    warehouse.build(con)
    places = queries.day_places(con, "2026-03-02")
    assert [p["city"] for p in places] == ["Exampleville", "Sampleton"]
    assert places[0]["region"] == "Colorado" and places[0]["first_at"] == "2026-03-02 09:00:00"
    assert queries.day(con, "2026-03-02")["places"] == places
    lines = localai._where(con, {"2026-03-02"}, None, None)
    assert lines[0] == "[2026-03-02 09:00] location: I was in Exampleville, Colorado, US (until 12:40)"
    assert localai._where(con, set(), "2026-03-01", "2026-03-05") == lines
    con.close()


def test_workout_routes_come_from_the_health_database(tmp_path):
    db = tmp_path / "HealthDomain" / "Health" / "healthdb_secure.sqlite"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE location_series_data (series_identifier INTEGER, timestamp REAL, latitude REAL, longitude REAL, horizontal_accuracy REAL)")
    con.executemany("INSERT INTO location_series_data VALUES (?, ?, ?, ?, ?)",
                    [(1, 700000000.0, 39.7392, -104.9903, 4.5), (1, 700000005.0, 0.0, 0.0, 4.5)])
    con.commit()
    con.close()
    (point,) = list(ios_backup._workout_routes(tmp_path))
    assert (point.kind, point.latitude, point.accuracy_m) == ("workout", 39.7392, 4.5)
    assert point.at_ms == (700000000 + 978_307_200) * 1000
    assert list(ios_backup._workout_routes(tmp_path / "missing")) == []


def test_exif_reader_survives_non_images(tmp_path):
    from zoneinfo import ZoneInfo

    junk = tmp_path / "broken.jpg"
    junk.write_bytes(b"not an image")
    assert folder.read_exif(junk, ZoneInfo("UTC")) == {}


def test_town_list_loads_from_downloaded_files(tmp_path):
    import zipfile

    from datafactory import places

    folder = tmp_path / "reference"
    folder.mkdir()
    (folder / places.REGIONS).write_text("US.CO\tColorado\tColorado\t5417618\n")
    city = ["1", "Exampleville", "Exampleville", "", "39.74", "-104.99", "P", "PPL", "US", "", "CO", "", "", "", "5000", "", "1600", "America/Denver", "2026-01-01"]
    odd = ["2", 'O"Quote', "x", "", "10.5", "20.5", "P", "PPL", "ZZ", "", "00", "", "", "", "", "", "", "", ""]
    with zipfile.ZipFile(folder / places.CITIES, "w") as archive:
        archive.writestr("cities1000.txt", "\n".join("\t".join(row) for row in (city, odd)) + "\n")
    main(["--home", str(tmp_path / "home"), "init"])
    con = warehouse.connect(Config.load(tmp_path / "home"))
    assert places.load(con, folder) == 2
    assert con.execute("SELECT name, region, country, latitude, population FROM ref.city ORDER BY name").fetchall() == [
        ("Exampleville", "Colorado", "US", 39.74, 5000), ('O"Quote', None, "ZZ", 10.5, 0)]
    con.close()

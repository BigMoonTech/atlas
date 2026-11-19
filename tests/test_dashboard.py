"""The local web dashboard, exercised over HTTP against a synthetic warehouse.

All names and numbers are fictional (555-01xx range, example.com). The local
model is never contacted: `localai.answer` and `localai.models` are patched.
"""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlencode

import pytest
from test_pipeline import GALAXY_XML, JESSE, KELLY, ME_ANDROID, PIXEL_XML, VCF, ms
from test_sources_more import AMR_SECOND, CALLS_XML, make_ios_backup

from datafactory import dashboard, localai, warehouse
from datafactory.cli import main
from datafactory.config import Config
from datafactory.dashboard import media, server

STATIC = Path(dashboard.__file__).parent / "static"


def _picture() -> bytes:
    """A real JPEG when Pillow is installed, otherwise bytes that only look like one."""
    try:
        from PIL import Image
    except ImportError:
        return b"\xff\xd8 not a decodable jpeg " * 20
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), (20, 160, 150)).save(buffer, "JPEG")
    return buffer.getvalue()


PICTURE = _picture()


@pytest.fixture(scope="module")
def dash(tmp_path_factory):
    """One synthetic factory (two Androids and an iPhone backup) with the dashboard running on a free port."""
    root = tmp_path_factory.mktemp("dashboard")
    home, src = root / "home", root / "exports"
    src.mkdir()
    (src / "pixel.xml").write_text(PIXEL_XML)
    (src / "galaxy.xml").write_text(GALAXY_XML)
    (src / "contacts.vcf").write_text(VCF)
    (src / "media.xml").write_text(f"""<?xml version='1.0' encoding='UTF-8'?>
<smses count="2">
  <mms date="{ms(2026, 4, 2, 10, 0, 0)}" msg_box="1" address="{JESSE}" m_id="m1"><parts>
    <part seq="0" ct="text/plain" text="Two files for you" />
    <part seq="1" ct="image/jpeg" cl="rack.jpg" data="{base64.b64encode(PICTURE).decode()}" />
    <part seq="2" ct="text/html" cl="page.html" data="{base64.b64encode(b'<script>alert(1)</script>').decode()}" /></parts>
    <addrs><addr address="{JESSE}" type="137" /><addr address="{ME_ANDROID}" type="151" /></addrs></mms>
  <sms address="{JESSE}" date="{ms(2026, 4, 2, 10, 5, 0)}" type="1" body="&lt;img src=x onerror=alert(1)&gt; markup is just text" contact_name="Jesse Example" />
</smses>""")
    make_ios_backup(src / "iphone-backup")
    (src / "calls.xml").write_text(CALLS_XML)
    vvm = src / "VisualVoiceMail"
    vvm.mkdir()
    (vvm / "2025550143_20260501120000_1.amr").write_bytes(AMR_SECOND)

    def run(*argv: str) -> None:
        main(["--home", str(home), *argv])

    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = "UTC"
    cfg.save()
    run("device", "add", "pixel", "--platform", "android", "--number", ME_ANDROID)
    run("device", "add", "galaxy", "--platform", "android", "--number", ME_ANDROID)
    run("device", "add", "iphone", "--platform", "ios", "--number", "me@example.com")
    run("ingest", "android-smsbr-xml", str(src / "pixel.xml"), "--device", "pixel")
    run("ingest", "android-smsbr-xml", str(src / "media.xml"), "--device", "pixel")
    run("ingest", "android-smsbr-xml", str(src / "galaxy.xml"), "--device", "galaxy")
    run("ingest", "vcard", str(src / "contacts.vcf"), "--device", "iphone")
    run("ingest", "ios-backup", str(src / "iphone-backup"), "--device", "iphone")
    run("ingest", "android-smsbr-calls", str(src / "calls.xml"), "--device", "galaxy")
    run("ingest", "android-visualvoicemail", str(vvm), "--device", "galaxy")

    cfg = Config.load(home)
    httpd = dashboard.make_server(cfg, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.url, cfg
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def fetch(base: str, path: str, headers: dict | None = None, data: bytes | None = None, method: str | None = None):
    request = urllib.request.Request(base + path, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def get_json(base: str, path: str, **params):
    status, headers, body = fetch(base, path + ("?" + urlencode(params) if params else ""))
    assert headers["Content-Type"].startswith("application/json"), (path, status, body[:200])
    return status, json.loads(body)


def ok(base: str, path: str, **params) -> dict:
    status, payload = get_json(base, path, **params)
    assert status == 200, (path, params, payload)
    return payload


def person_id(base: str, name: str) -> str:
    found = ok(base, "api/people", q=name)["items"]
    assert len(found) == 1, found
    return found[0]["id"]


# ------------------------------------------------------------------ page --

def test_page_and_assets_never_reference_another_host(dash):
    base, _ = dash
    status, headers, body = fetch(base, "")
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    page = body.decode()
    assert "Yours alone" in page
    csp = headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "connect-src 'self'" in csp and "script-src 'self';" in csp
    # The only other hosts the page may contact are the public map layers; nothing can be sent anywhere else.
    from datafactory.dashboard import server as dashboard_server
    allowed = set(dashboard_server.MAP_HOSTS)
    assert {word for word in csp.replace(";", " ").split() if word.startswith("http")} == allowed
    assert "http" not in dashboard_server.LOCAL_CSP
    # Everything the page pulls in is relative, so it survives a reverse-proxy path prefix.
    links = re.findall(r'(?:src|href)="([^"]+)"', page)
    assert links and all(not link.startswith(("/", "http", "//")) for link in links)

    assets = sorted(p.name for p in STATIC.iterdir() if p.is_file())
    assert {"index.html", "app.js", "app.css", "ui.js", "chart.js", "heatmap.js", "map.js", "theme.js", "cases.js", "cases.css",
            "replay.js", "replay.css", "globe.js", "life.css", "sky.js", "maplibre-gl.js",
            "maplibre-gl-worker.js"} <= set(assets)
    for name in assets:
        status, headers, raw = fetch(base, f"static/{name}")
        assert status == 200, name
        assert raw == (STATIC / name).read_bytes()
        if name.startswith("maplibre-gl"):
            continue   # the vendored map engine: third-party code, held in check by the page policy above
        if name == "globe.js":   # the one file that names other hosts: the public map layers, and only those
            hosts = set(re.findall(r"https://[a-z0-9.-]+", raw.decode()))
            assert hosts and hosts <= allowed, hosts
            raw = re.sub(rb"https://[a-z0-9.-]+", b"", raw)
        assert b"http://" not in raw and b"https://" not in raw, name
        if name.endswith((".js", ".css", ".html")):
            text = raw.decode()
            assert not re.search(r"""["'(]//[a-z0-9]""", text, re.I), name            # protocol-relative URLs
            assert not re.search(r"""["'`]/(api|media|static)\b""", text), name       # absolute paths
            assert not re.search(r"@import|url\(", text), name                        # nothing fetched from CSS
        if name.endswith(".js"):
            for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "DOMParser"):
                assert sink not in raw.decode(), (name, sink)
    assert fetch(base, "static/../server.py")[0] == 404
    assert fetch(base, "static/nope.js")[0] == 404
    assert fetch(base, "no/such/page")[0] == 404


def test_requests_for_another_host_name_are_refused(dash):
    base, _ = dash
    status, _, body = fetch(base, "api/overview", headers={"Host": "attacker.example.com"})
    assert status == 403 and b"loopback" in body
    assert fetch(base, "api/meta", headers={"Host": "localhost:1234"})[0] == 200


# ------------------------------------------------------------------- json --

def test_every_json_endpoint_returns_sane_data(dash):
    base, cfg = dash
    meta = ok(base, "api/meta")
    assert meta["timezone"] == "UTC" and meta["loopback"] is True
    assert set(meta["features"]) == {"thumbnails", "heic", "ffmpeg"}

    overview = ok(base, "api/overview")
    totals = overview["totals"]
    assert totals["messages"] == 10 and totals["messages_in"] + totals["messages_out"] == 10
    assert (totals["calls"], totals["voicemails"], totals["photos"], totals["photos_with_gps"]) == (5, 2, 2, 1)
    assert totals["first_at"] == "2024-06-01 14:00:00" and totals["last_at"] == "2026-06-20 09:30:00"
    assert {(c["device"], c["what"]) for c in overview["coverage"]} >= {
        ("pixel", "messages"), ("galaxy", "messages"), ("galaxy", "calls"), ("iphone", "voicemails"), ("iphone", "photos")}
    assert len(overview["snapshots"]) == 7
    march = next(m for m in overview["monthly"] if m["month"] == "2026-03")
    assert march == {"month": "2026-03", "msg_in": 1, "msg_out": 2, "calls": 3, "voicemails": 0}

    daily = ok(base, "api/activity/daily")["days"]
    assert ["2026-03-02", 1, 2, 1, 0] in daily and daily == sorted(daily)
    assert sum(d[1] + d[2] for d in daily) == totals["messages"]

    people = ok(base, "api/people")
    assert people["total"] == len(people["items"]) >= 3
    by_name = {p["name"]: p for p in people["items"]}
    assert by_name["Jesse Example"]["n_messages"] == 6 and by_name["Jesse Example"]["n_calls"] == 2
    assert by_name["Kelly Example"]["n_voicemails"] == 1 and by_name["Kelly Example"]["in_contacts"]
    assert not by_name["+12025550199"]["in_contacts"] and by_name["+12025550199"]["id"] == "h:+12025550199"
    assert ok(base, "api/people", q="555-0177")["items"][0]["name"] == "Kelly Example"   # found by number
    assert ok(base, "api/people", limit=1, offset=1, sort="name")["items"][0]["name"] == "Jesse Example"
    assert "Example Supply Co" not in by_name                               # a contact card with no activity is not listed

    conversations = ok(base, "api/conversations")
    assert conversations["total"] == 4
    assert [c["title"] for c in ok(base, "api/conversations", kind="group")["items"]] == ["Jesse Example, Kelly Example"]

    calls = ok(base, "api/calls")
    assert calls["total"] == 5 and calls["total_seconds"] == 250
    assert [c["at"] for c in calls["items"]] == sorted((c["at"] for c in calls["items"]), reverse=True)
    assert {c["direction"] for c in ok(base, "api/calls", direction="missed")["items"]} == {"missed"}
    assert ok(base, "api/calls", q="kelly", since="2024-06-01", until="2024-06-01")["total"] == 2
    assert ok(base, "api/calls", since="2026-03-03")["total"] == 2

    voicemails = ok(base, "api/voicemails")
    assert voicemails["total"] == 2
    printer = ok(base, "api/voicemails", q="printer")["items"]
    assert [v["transcript"] for v in printer] == ["Call me back about the printer"]
    assert printer[0]["party_name"] == "Kelly Example" and printer[0]["audio_path"].endswith("/7.amr")
    assert printer[0]["audio_mode"] in ("transcode", "download")

    months = ok(base, "api/photos/months")["months"]
    assert months == [{"month": "2023-07", "n": 2, "n_gps": 1, "n_local": 1}]
    photos = ok(base, "api/photos")
    assert [p["id"] for p in photos["items"]] == ["ASSET-2", "ASSET-1"]
    assert photos["items"][0]["path"] is None and photos["items"][1]["path"].startswith("vault/iphone/")
    assert ok(base, "api/photos", month="2023-07", gps=1)["total"] == 1
    assert ok(base, "api/photos", kind="video")["items"][0]["duration_s"] == 12.5
    assert ok(base, "api/photos", bbox="38,-78,39,-77")["total"] == 1
    assert ok(base, "api/photos", bbox="0,0,1,1")["total"] == 0
    assert ok(base, "api/photos", since="2024-01-01")["total"] == 0
    assert ok(base, "api/photos/points") == {"points": [[38.8977, -77.0365]], "truncated": False}

    day = ok(base, "api/day", date="2026-03-02")
    assert day["summary"] == {"msg_in": 1, "msg_out": 2, "calls": 1, "voicemails": 0}
    assert [e["event"] for e in day["items"]] == ["message", "message", "message", "call"]
    assert day["threads"][0]["title"] == "Jesse Example" and day["threads"][0]["n"] == 3

    # Bad input is refused with a JSON explanation, never a stack trace.
    for path, params in [("api/calls", {"since": "yesterday"}), ("api/photos", {"month": "2023-13"}),
                         ("api/photos", {"bbox": "1,2,3"}), ("api/people", {"limit": "many"}), ("api/day", {}),
                         ("api/person", {}), ("api/conversation", {})]:
        status, payload = get_json(base, path, **params)
        assert status == 400 and payload["error"], (path, params)
    assert get_json(base, "api/person", id="p_nobody")[0] == 404
    assert get_json(base, "api/conversation", key="0" * 32)[0] == 404
    # Nothing is left holding the warehouse: another process could write right now.
    warehouse.connect(cfg).close()


def test_search_finds_a_known_message_and_links_into_the_thread(dash):
    base, _ = dash
    found = ok(base, "api/search", q="server down")
    assert found["total"] == 1 and found["terms"] == ["server", "down"]
    hit = found["items"][0]
    assert hit["body"] == "Server is down again, can you look?" and hit["conversation"] == "Jesse Example"
    assert hit["before"] is None and hit["after"]["body"] == "On it. Swapping the drive tonight."
    assert hit["after"]["sender_name"] == "me"

    assert ok(base, "api/search", q="SERVER", who="jesse")["total"] == 1          # case-insensitive, person filter
    assert ok(base, "api/search", q="server", who="kelly")["total"] == 0
    assert ok(base, "api/search", q='"drive tonight"')["total"] == 2               # phrase; the genuine repeat counts twice
    assert ok(base, "api/search", q="tonight drive swapping")["total"] == 2        # every word, any order
    assert ok(base, "api/search", q="printer", since="2026-05-05")["total"] == 1
    assert ok(base, "api/search", q="printer", until="2026-05-04")["total"] == 1
    assert ok(base, "api/search", q="printer", who="555-0177")["total"] == 1       # a number finds the SMS thread only
    assert ok(base, "api/search", q="%")["total"] == 0                             # wildcards are not special
    assert ok(base, "api/search", q="")["items"] == []
    # Reactions quote the message they react to; they are not search results.
    assert all("Loved" not in m["body"] for m in ok(base, "api/search", q="Friday at 10")["items"])

    # Markup in a message body comes back as plain text for the page to show as text.
    markup = ok(base, "api/search", q="onerror")["items"][0]
    assert markup["body"] == "<img src=x onerror=alert(1)> markup is just text"

    thread = ok(base, "api/conversation", key=hit["conversation_key"], around=hit["id"], limit=2)
    assert thread["focus"] == hit["id"] and thread["offset"] == 0
    assert hit["id"] in [m["id"] for m in thread["messages"]]


def test_person_page_and_timeline_merge_messages_calls_and_voicemails(dash):
    base, _ = dash
    jesse = person_id(base, "jesse")
    person = ok(base, "api/person", id=jesse)
    assert person["name"] == "Jesse Example" and person["handles"] == [JESSE]
    assert person["totals"] == {"msg_in": 4, "msg_out": 2, "calls": 2, "voicemails": 1,
                                "first_at": "2026-03-02 15:00:00", "last_at": "2026-06-20 09:30:00"}
    assert {m["month"] for m in person["monthly"]} == {"2026-03", "2026-04", "2026-05", "2026-06"}
    assert [c["kind"] for c in person["conversations"]] == ["direct", "group"]
    assert ok(base, "api/person", id=jesse, groups=1)["totals"]["msg_in"] == 5      # plus the group photo
    assert ["2026-03-02", 1, 2, 1, 0] in ok(base, "api/activity/daily", id=jesse)["days"]

    timeline = ok(base, "api/person/timeline", id=jesse)
    events = [(e["at"], e["event"], e["direction"]) for e in timeline["items"]]
    assert timeline["total"] == len(events) == 9
    assert events == sorted(events, key=lambda e: e[0])                               # one stream, in date order
    assert events[:5] == [
        ("2026-03-02 15:00:00", "message", "in"), ("2026-03-02 15:05:00", "message", "out"),
        ("2026-03-02 15:05:00", "message", "out"), ("2026-03-02 16:00:00", "call", "in"),
        ("2026-03-03 09:00:00", "call", "missed"),
    ]
    assert {e[1] for e in events} == {"message", "call", "voicemail"}
    voicemail = next(e for e in timeline["items"] if e["event"] == "voicemail")
    assert voicemail["at"] == "2026-05-01 12:00:00" and voicemail["audio_path"].endswith("_1.amr")
    assert timeline["items"][0]["text"] == "Server is down again, can you look?"

    march = ok(base, "api/person/timeline", id=jesse, since="2026-03-03", until="2026-03-31")
    assert [(e["event"], e["direction"]) for e in march["items"]] == [("call", "missed")]
    only_calls = ok(base, "api/person/timeline", id=jesse, types="call", order="desc")
    assert [e["at"] for e in only_calls["items"]] == ["2026-03-03 09:00:00", "2026-03-02 16:00:00"]
    paged = ok(base, "api/person/timeline", id=jesse, limit=4, offset=4)
    assert paged["total"] == 9 and [e["at"] for e in paged["items"]] == [e[0] for e in events[4:8]]
    with_groups = ok(base, "api/person/timeline", id=jesse, groups=1)
    assert with_groups["total"] == 10
    assert any(e["conversation_kind"] == "group" and e["text"] == "Photo of the new rack" for e in with_groups["items"])

    # Kelly is one person across an email thread, a phone thread, iPhone calls and a voicemail.
    kelly = ok(base, "api/person/timeline", id=person_id(base, "kelly"))
    assert {e["event"] for e in kelly["items"]} == {"message", "call", "voicemail"}
    assert [e["at"] for e in kelly["items"]] == sorted(e["at"] for e in kelly["items"])
    # Someone who is only a number in the call log still has a page.
    stranger = ok(base, "api/person/timeline", id="h:+12025550199")
    assert [(e["event"], e["direction"], e["duration_s"]) for e in stranger["items"]] == [("call", "out", 30.0)]


def test_conversation_reads_in_order_with_paging_dates_and_attachments(dash):
    base, _ = dash
    key = ok(base, "api/conversations", q="jesse", kind="direct")["items"][0]["key"]
    latest = ok(base, "api/conversation", key=key, limit=4, end=1)
    assert latest["total"] == 6 and latest["offset"] == 4                           # the last page by default
    assert [m["body"] for m in latest["messages"]][-1] == "Website changes look great"
    assert latest["conversation"]["parties"] == [{"id": person_id(base, "jesse"), "name": "Jesse Example", "handle": JESSE}]

    first = ok(base, "api/conversation", key=key, limit=4, offset=0)
    stamps = [m["at"] for m in first["messages"]]
    assert stamps == sorted(stamps) and stamps[0] == "2026-03-02 15:00:00" and len(stamps) == 4
    jumped = ok(base, "api/conversation", key=key, limit=4, date="2026-04-01")
    assert jumped["offset"] == 3 and jumped["messages"][0]["body"] == "Two files for you"

    files = jumped["messages"][0]["attachments"]
    assert [(a["kind"], a["mime"], a["name"], a["held_locally"]) for a in files] == [
        ("image", "image/jpeg", "rack.jpg", True), ("other", "text/html", "page.html", True)]
    assert files[0]["path"].startswith("extracted/pixel/") and files[0]["size"] == len(PICTURE)
    status, headers, body = fetch(base, "media?" + urlencode({"path": files[0]["path"]}))
    assert status == 200 and headers["Content-Type"] == "image/jpeg" and body == PICTURE
    # An HTML attachment is handed over as a download, never rendered on the dashboard's origin.
    status, headers, body = fetch(base, "media?" + urlencode({"path": files[1]["path"]}))
    assert status == 200 and body == b"<script>alert(1)</script>"
    assert headers["Content-Type"] == "text/plain; charset=utf-8"
    assert headers["Content-Disposition"].startswith("attachment") and "sandbox" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"


# ------------------------------------------------------------------ media --

def test_media_serves_vault_files_with_ranges_and_nothing_else(dash, tmp_path):
    base, cfg = dash
    path = ok(base, "api/voicemails", q="printer")["items"][0]["audio_path"]
    assert (cfg.home / path).read_bytes() == AMR_SECOND
    url = "media?" + urlencode({"path": path})

    status, headers, body = fetch(base, url)
    assert status == 200 and body == AMR_SECOND
    assert headers["Content-Type"] == "audio/amr" and headers["Accept-Ranges"] == "bytes"
    assert int(headers["Content-Length"]) == len(AMR_SECOND)
    etag = headers["ETag"]

    status, headers, body = fetch(base, url, headers={"Range": "bytes=0-5"})
    assert status == 206 and body == b"#!AMR\n"
    assert headers["Content-Range"] == f"bytes 0-5/{len(AMR_SECOND)}" and headers["Content-Length"] == "6"
    status, headers, body = fetch(base, url, headers={"Range": "bytes=100-"})
    assert status == 206 and body == AMR_SECOND[100:] and headers["Content-Range"].startswith("bytes 100-")
    status, headers, body = fetch(base, url, headers={"Range": "bytes=-32"})
    assert status == 206 and body == AMR_SECOND[-32:]
    status, headers, body = fetch(base, url, headers={"Range": f"bytes=10-{10**9}"})
    assert status == 206 and body == AMR_SECOND[10:]                                  # clamped to the file
    status, headers, _ = fetch(base, url, headers={"Range": f"bytes={len(AMR_SECOND)}-"})
    assert status == 416 and headers["Content-Range"] == f"bytes */{len(AMR_SECOND)}"
    assert fetch(base, url, headers={"Range": "bytes=0-5", "If-Range": '"stale"'})[0] == 200
    assert fetch(base, url, headers={"If-None-Match": etag})[0] == 304
    status, headers, body = fetch(base, url, method="HEAD")
    assert status == 200 and body == b"" and int(headers["Content-Length"]) == len(AMR_SECOND)
    status, headers, _ = fetch(base, url + "&download=1")
    assert status == 200 and headers["Content-Disposition"].startswith('attachment; filename="7.amr"')

    # Only vault/, extracted/ and cache/ are reachable, however the path is dressed up.
    outside = tmp_path / "secret.txt"
    outside.write_text("not for the browser")
    (cfg.home / "extracted" / "escape.txt").symlink_to(outside)
    (cfg.home / "extracted" / "escape-dir").symlink_to(tmp_path, target_is_directory=True)
    refused = [
        "", "config.json", "warehouse.duckdb", "../config.json", "vault/../config.json", "vault/../../etc/passwd",
        "/etc/passwd", "//etc/passwd", "vault", "vault/", "vault/iphone", "extracted/../warehouse.duckdb",
        "vault\\..\\config.json", "tmp/x", str(cfg.home / path), str(outside), "extracted/escape.txt",
        "extracted/escape-dir/secret.txt", "vault/iphone/nope.amr", path + "\x00.jpg", "./config.json",
    ]
    for bad in refused:
        for route in ("media", "api/thumb", "api/audio"):
            status, _, body = fetch(base, f"{route}?" + urlencode({"path": bad}))
            assert status == 404 and b"not for the browser" not in body, (route, bad)
    assert fetch(base, "media?path=vault/%2e%2e/config.json")[0] == 404
    assert fetch(base, "media/../config.json")[0] == 404
    assert fetch(base, "media")[0] == 404

    # The cache directory is the third allowed root.
    cached = media.cache_dir(cfg, "thumbs") / "probe.txt"
    cached.write_text("cache ok")
    status, headers, body = fetch(base, "media?" + urlencode({"path": "cache/dashboard/thumbs/probe.txt"}))
    assert status == 200 and body == b"cache ok" and headers["Content-Disposition"].startswith("attachment")


def test_range_parsing():
    assert media.parse_range(None, 100) is None and media.parse_range("lines=1-2", 100) is None
    assert media.parse_range("bytes=0-0", 100) == (0, 0) and media.parse_range("bytes=5-", 100) == (5, 99)
    assert media.parse_range("bytes=-10", 100) == (90, 99) and media.parse_range("bytes=-500", 100) == (0, 99)
    assert media.parse_range("bytes=0-9,20-29", 100) is None                          # multi-range: send it all
    for bad in ("bytes=100-", "bytes=50-40", "bytes=-0"):
        with pytest.raises(media.MediaError):
            media.parse_range(bad, 100)


def test_thumbnails_are_made_cached_and_fail_gracefully(dash):
    base, cfg = dash
    key = ok(base, "api/conversations", q="jesse", kind="direct")["items"][0]["key"]
    picture = ok(base, "api/conversation", key=key, date="2026-04-02")["messages"][0]["attachments"][0]["path"]
    heic = ok(base, "api/photos", local=1)["items"][0]["path"]            # "not really a photo": undecodable
    assert heic.endswith(".HEIC")
    status, _, body = fetch(base, "api/thumb?" + urlencode({"path": heic, "size": 160}))
    assert status == 404 and json.loads(body)["error"]
    status, _, body = fetch(base, "api/thumb?" + urlencode({"path": "vault/nope.jpg"}))
    assert status == 404
    amr = ok(base, "api/voicemails")["items"][0]["audio_path"]
    assert fetch(base, "api/thumb?" + urlencode({"path": amr}))[0] == 404  # not an image

    status, headers, body = fetch(base, "api/thumb?" + urlencode({"path": picture, "size": 100}))
    assert status == 200 and headers["Content-Type"] == "image/jpeg"
    if not media.pillow_available():
        assert body == PICTURE                                             # no Pillow: the original is passed through
        return
    from PIL import Image

    with Image.open(io.BytesIO(body)) as image:
        assert image.format == "JPEG" and image.size == (160, 120)         # 100 rounds up to the 160 box
    cached = list((cfg.home / "cache" / "dashboard" / "thumbs").glob("*/*.jpg"))
    assert len(cached) == 1 and cached[0].read_bytes() == body
    stamp = cached[0].stat().st_mtime_ns
    assert fetch(base, "api/thumb?" + urlencode({"path": picture, "size": 160}))[2] == body
    assert cached[0].stat().st_mtime_ns == stamp                           # served from the cache, not remade
    big = fetch(base, "api/thumb?" + urlencode({"path": picture, "size": 4000}))[2]
    with Image.open(io.BytesIO(big)) as image:
        assert image.size == (640, 480)                                    # never enlarged
    # The vault itself is never written to.
    assert not list((cfg.home / "vault").rglob("*.jpg")) and not list((cfg.home / "extracted").rglob("*.none"))


def test_thumbnails_without_pillow_fall_back_to_the_original(dash, monkeypatch):
    base, _ = dash
    monkeypatch.setattr(media, "pillow_available", lambda: False)
    key = ok(base, "api/conversations", q="jesse", kind="direct")["items"][0]["key"]
    picture = ok(base, "api/conversation", key=key, date="2026-04-02")["messages"][0]["attachments"][0]["path"]
    status, headers, body = fetch(base, "api/thumb?" + urlencode({"path": picture, "size": 640}))
    assert status == 200 and headers["Content-Type"] == "image/jpeg" and body == PICTURE
    assert ok(base, "api/meta")["features"]["thumbnails"] is False


def test_voicemail_audio_without_ffmpeg_offers_a_download(dash, monkeypatch):
    base, _ = dash
    monkeypatch.setattr(media, "ffmpeg_path", lambda: None)
    item = ok(base, "api/voicemails", q="printer")["items"][0]
    assert item["audio_mode"] == "download"
    status, _, body = fetch(base, "api/audio?" + urlencode({"path": item["audio_path"]}))
    assert status == 501 and "ffmpeg" in json.loads(body)["error"]
    assert fetch(base, "media?" + urlencode({"path": item["audio_path"], "download": 1}))[2] == AMR_SECOND
    assert ok(base, "api/meta")["features"]["ffmpeg"] is False
    assert media.audio_mode("vault/x/clip.m4a") == "direct" and media.audio_mode(None) == "none"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
def test_voicemail_audio_is_transcoded_when_ffmpeg_is_present(dash):
    base, cfg = dash
    item = ok(base, "api/voicemails", q="printer")["items"][0]
    assert item["audio_mode"] == "transcode"
    url = "api/audio?" + urlencode({"path": item["audio_path"]})
    status, headers, body = fetch(base, url)
    assert status == 200 and headers["Content-Type"] == "audio/wav"
    assert body[:4] == b"RIFF" and body[8:12] == b"WAVE" and len(body) > 1000
    status, headers, part = fetch(base, url, headers={"Range": "bytes=0-3"})
    assert status == 206 and part == b"RIFF"                                # seeking works on the converted file
    assert len(list((cfg.home / "cache" / "dashboard" / "audio").glob("*/*.wav"))) == 1


# -------------------------------------------------------------------- ask --

def post_ask(base: str, payload, headers: dict | None = None):
    send = {"Content-Type": "application/json", "X-Requested-With": "factory-dashboard"}
    send.update(headers or {})
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    status, _, body = fetch(base, "api/ask", headers=send, data=data, method="POST")
    return status, json.loads(body)


def test_ask_passes_the_question_to_the_local_model(dash, monkeypatch):
    base, cfg = dash
    seen = {}

    def fake_answer(cfg_arg, con, question, who=None, since=None, until=None):
        # The connection handed over is live and read-only.
        seen.update(question=question, who=who, since=since, until=until, home=cfg_arg.home,
                    rows=con.execute("SELECT count(*) FROM mart.message").fetchone()[0])
        with pytest.raises(Exception):
            con.execute("CREATE TABLE core.nope (x INTEGER)")
        return {"answer": "You swapped the drive on 2 March 2026.", "records_used": 3}

    monkeypatch.setattr(localai, "answer", fake_answer)
    status, payload = post_ask(base, {"question": " When did I fix the server? ", "who": "jesse",
                                      "since": "2026-01-01", "until": "2026-12-31"})
    assert status == 200
    assert payload["answer"] == "You swapped the drive on 2 March 2026." and payload["records_used"] == 3
    assert isinstance(payload["seconds"], (int, float))
    assert seen == {"question": "When did I fix the server?", "who": "jesse", "since": "2026-01-01",
                    "until": "2026-12-31", "home": cfg.home, "rows": 11}
    post_ask(base, {"question": "Anything?"})
    assert (seen["who"], seen["since"], seen["until"]) == (None, None, None)

    def refuse(*args, **kwargs):
        raise localai.LocalAIError("Local model is not reachable at http://127.0.0.1:8000/v1")

    monkeypatch.setattr(localai, "answer", refuse)
    status, payload = post_ask(base, {"question": "Anything?"})
    assert status == 502 and "not reachable" in payload["error"]

    monkeypatch.setattr(localai, "answer", lambda *a, **k: pytest.fail("must not reach the model"))
    assert post_ask(base, {"question": "   "})[0] == 400
    assert post_ask(base, {"question": "x", "since": "last week"})[0] == 400
    assert post_ask(base, b"not json")[0] == 400
    assert post_ask(base, [1, 2])[0] == 400
    assert post_ask(base, {"question": "x"}, {"X-Requested-With": "something-else"})[0] == 403   # not our page
    assert post_ask(base, {"question": "x"}, {"Content-Type": "text/plain"})[0] == 403           # a cross-site form
    assert post_ask(base, b"x" * (server.MAX_POST + 1))[0] == 413
    assert fetch(base, "api/ask")[0] == 405
    assert fetch(base, "api/overview", data=b"{}", method="POST")[0] == 404

    monkeypatch.setattr(localai, "models", lambda cfg_arg: [{"id": "local-test-model"}])
    assert ok(base, "api/ask/status") == {"available": True, "models": ["local-test-model"]}
    monkeypatch.setattr(localai, "models", refuse)
    status = ok(base, "api/ask/status")
    assert status["available"] is False and "not reachable" in status["error"]


# ----------------------------------------------------------- availability --

def test_missing_or_locked_warehouse_is_reported_clearly(dash, tmp_path):
    _, cfg = dash
    empty = Config(home=tmp_path / "empty", data={"timezone": "UTC"})
    empty.home.mkdir()
    httpd = dashboard.make_server(empty, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        status, payload = get_json(httpd.url, "api/overview")
        assert status == 503 and "no warehouse" in payload["error"] and "factory ingest" in payload["error"]
        assert ok(httpd.url, "api/meta")["warehouse"] is False
        assert fetch(httpd.url, "")[0] == 200                               # the page still loads to show the error
    finally:
        httpd.shutdown()
        httpd.server_close()

    # Another process holding the write lock (an ingest, a rebuild) is a 503 with a plain explanation.
    copy = tmp_path / "locked"
    copy.mkdir()
    shutil.copy(cfg.db_path, copy / "warehouse.duckdb")
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import duckdb, sys; con = duckdb.connect(sys.argv[1]); print('held', flush=True); sys.stdin.read()",
         str(copy / "warehouse.duckdb")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    locked = dashboard.make_server(Config(home=copy, data={"timezone": "UTC"}), "127.0.0.1", 0)
    threading.Thread(target=locked.serve_forever, daemon=True).start()
    try:
        assert holder.stdout.readline().strip() == "held"
        status, payload = get_json(locked.url, "api/people")
        assert status == 503 and "locked by another process" in payload["error"]
        holder.stdin.close()
        holder.wait(timeout=20)
        assert ok(locked.url, "api/people")["total"] >= 3                   # and it recovers once the writer is done
    finally:
        holder.kill()
        locked.shutdown()
        locked.server_close()


def test_serve_prints_the_address_once_and_warns_off_loopback(monkeypatch, capsys, tmp_path):
    assert server.is_loopback("127.0.0.1") and server.is_loopback("localhost") and server.is_loopback("::1")
    assert server.is_loopback("127.8.9.10") and server.is_loopback("[::1]")
    assert not server.is_loopback("0.0.0.0") and not server.is_loopback("192.168.1.20") and not server.is_loopback("")

    cfg = Config(home=tmp_path, data={"timezone": "UTC"})
    opened = []
    monkeypatch.setattr(server.webbrowser, "open", opened.append)

    def interrupted(self, *args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(server.DashboardServer, "serve_forever", interrupted)
    dashboard.serve(cfg, host="127.0.0.1", port=0)                           # Ctrl-C ends it without a traceback
    out, err = capsys.readouterr()
    assert out.count("http://127.0.0.1:") == 1 and "WARNING" not in err and not opened

    class Exposed:                                                           # stands in for a bind to all interfaces
        loopback_only, url = False, "http://0.0.0.0:8765/"

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(server, "make_server", lambda *args: Exposed())
    dashboard.serve(cfg, host="0.0.0.0", port=8765)
    out, err = capsys.readouterr()
    assert out.count("http://0.0.0.0:8765/") == 1
    assert "WARNING" in err and "not a loopback address" in err and "no password" in err


def test_cli_wires_the_dashboard_command(monkeypatch, tmp_path):
    called = {}
    monkeypatch.setattr(dashboard, "serve", lambda cfg, **kwargs: called.update(kwargs, home=cfg.home))
    home = tmp_path / "home"
    main(["--home", str(home), "init"])
    main(["--home", str(home), "dashboard", "--port", "0"])
    assert called == {"host": "127.0.0.1", "port": 0, "open_browser": False, "home": home}


def test_settings_are_saved_from_the_page_and_only_a_public_token_is_accepted(dash):
    import urllib.error
    import urllib.request

    base, cfg = dash

    def post(body, headers=None):
        request = urllib.request.Request(base + "api/settings", json.dumps(body).encode(),
                                         headers or {"Content-Type": "application/json", "X-Requested-With": "factory-dashboard"})
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    assert json.loads(fetch(base, "api/settings")[2])["map"] == {"online": True, "mapbox_token": ""}
    token = "pk." + "a" * 60 + "." + "b" * 22           # the shape of a public token; not a real one
    status, saved = post({"mapbox_token": token})
    assert status == 200 and saved["map"]["mapbox_token"] == token
    stored = cfg.home / "settings" / "app.json"
    assert json.loads(stored.read_text())["map"]["mapbox_token"] == token and stored.stat().st_mode & 0o077 == 0
    assert post({"mapbox_token": "sk." + "a" * 60 + "." + "b" * 22})[0] == 400      # a secret token is refused
    assert post({"mapbox_token": "hello"})[0] == 400
    assert post({"online": False}, {"Content-Type": "application/json"})[0] == 403    # not from the page itself
    assert post({"online": False})[1]["map"] == {"online": False, "mapbox_token": token}
    assert "http" not in fetch(base, "")[1]["Content-Security-Policy"]                 # offline means no outside host at all
    assert post({"mapbox_token": "", "online": True})[1]["map"] == {"online": True, "mapbox_token": ""}

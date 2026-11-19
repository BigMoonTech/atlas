"""A local, read-only web dashboard over the warehouse.

Everything is served from this package: no CDN, no web fonts, no map tiles, no
analytics. The page's Content-Security-Policy forbids the browser from
contacting any other host, so nothing (GPS coordinates included) can leak
through a stray URL.

    factory dashboard            # http://127.0.0.1:8765/
"""

from __future__ import annotations

from .server import make_server, serve

__all__ = ["make_server", "serve"]

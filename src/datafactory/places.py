"""Names for coordinates, worked out on this machine.

A coordinate is turned into "town, state" by finding the nearest entry in the
GeoNames list of populated places (geonames.org, CC BY 4.0). The list is
public reference data and is downloaded once; no coordinate ever leaves this
machine. Without it everything still works, there are just no place names.
"""

from __future__ import annotations

import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .config import Config

BASE = "https://download.geonames.org/export/dump/"
CITIES, REGIONS = "cities1000.zip", "admin1CodesASCII.txt"


def fetch(cfg: Config) -> Path:
    """Download the two reference files into <home>/reference. Sends nothing but the request."""
    folder = cfg.home / "reference"
    folder.mkdir(mode=0o700, exist_ok=True)
    for name in (CITIES, REGIONS):
        request = urllib.request.Request(BASE + name, headers={"User-Agent": "personal-data-factory"})
        with urllib.request.urlopen(request, timeout=120) as response:
            (folder / name).write_bytes(response.read())
    return folder


def load(con, folder: Path) -> int:
    """Fill ref.city from the files in `folder`. Returns how many places were loaded."""
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(folder / CITIES) as archive:
        cities = archive.extract(archive.namelist()[0], tmp)
        text = "delim = '\t', header = false, quote = '', escape = '', all_varchar = true, null_padding = true"
        con.execute("DELETE FROM ref.city")
        con.execute(
            f"""INSERT INTO ref.city
                SELECT c.column01, r.column1, c.column08, CAST(c.column04 AS DOUBLE), CAST(c.column05 AS DOUBLE),
                       coalesce(TRY_CAST(c.column14 AS BIGINT), 0)
                FROM read_csv(?, {text}) c
                LEFT JOIN read_csv(?, {text}) r ON r.column0 = c.column08 || '.' || c.column10
                WHERE TRY_CAST(c.column04 AS DOUBLE) IS NOT NULL AND TRY_CAST(c.column05 AS DOUBLE) IS NOT NULL""",
            [cities, str(folder / REGIONS)],
        )
    return con.execute("SELECT count(*) FROM ref.city").fetchone()[0]

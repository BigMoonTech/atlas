"""Where the data lives, and which devices feed it.

Everything personal sits under FACTORY_HOME, which must be outside any git
repository:

    $FACTORY_HOME/
        config.json        timezone, default phone region, device registry
        vault/             immutable copies of every export ever ingested
        warehouse.duckdb   derived; can always be rebuilt from the vault
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo


def default_home() -> Path:
    if env := os.environ.get("FACTORY_HOME"):
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    return Path(xdg).expanduser() / "personal-data-factory"


def system_timezone() -> str:
    try:
        tz = Path("/etc/timezone").read_text().strip()
        if tz:
            return tz
    except OSError:
        pass
    target = os.path.realpath("/etc/localtime")
    if "zoneinfo/" in target:
        return target.split("zoneinfo/", 1)[1]
    return "UTC"


def inside_git_repo(path: Path) -> bool:
    path = path.resolve()
    return any((p / ".git").exists() for p in (path, *path.parents))


@dataclass
class Config:
    home: Path
    data: dict = field(default_factory=dict)

    @classmethod
    def load(cls, home: Path | None = None) -> "Config":
        home = (home or default_home()).expanduser()
        path = home / "config.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        return cls(home=home, data=data)

    def init(self) -> None:
        if inside_git_repo(self.home):
            raise SystemExit(
                f"Refusing to use {self.home}: it is inside a git repository. "
                "Personal data must live outside any repo. Set FACTORY_HOME elsewhere."
            )
        self.home.mkdir(parents=True, exist_ok=True)
        os.chmod(self.home, 0o700)
        self.vault.mkdir(exist_ok=True)
        os.chmod(self.vault, 0o700)
        self.data.setdefault("timezone", system_timezone())
        self.data.setdefault("default_region", "US")
        self.data.setdefault("devices", {})
        self.save()

    def save(self) -> None:
        path = self.home / "config.json"
        path.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n")
        os.chmod(path, 0o600)

    def require_init(self) -> None:
        if not (self.home / "config.json").exists():
            raise SystemExit(f"No factory at {self.home}. Run `factory init` first.")

    @property
    def vault(self) -> Path:
        return self.home / "vault"

    @property
    def db_path(self) -> Path:
        return self.home / "warehouse.duckdb"

    @property
    def timezone(self) -> str:
        tz = self.data.get("timezone", "UTC")
        ZoneInfo(tz)  # raises if this is not a real zone name
        return tz

    @property
    def region(self) -> str:
        return self.data.get("default_region", "US")

    @property
    def devices(self) -> dict[str, dict]:
        return self.data.setdefault("devices", {})

    def device(self, device_id: str) -> dict:
        try:
            return self.devices[device_id]
        except KeyError:
            known = ", ".join(sorted(self.devices)) or "none yet"
            raise SystemExit(
                f"Unknown device '{device_id}' (known: {known}). Add it with `factory device add`."
            ) from None

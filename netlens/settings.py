"""User settings saved as JSON in paths.config_dir()/settings.json. A missing or broken file gives the defaults."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import i18n, paths

INTERVALS = (1.0, 2.0, 5.0)                 # seconds between ping rounds
TARGETS = ("1.1.1.1", "8.8.8.8", "9.9.9.9")  # the internet address that is pinged
SCAN_EVERY = (0, 2, 5, 15, 60)              # minutes between automatic device scans (0 = only by hand)
SPEED_EVERY = (0, 1, 3, 6, 24)              # hours between automatic speed tests (0 = only by hand)
LATENCY_LIMITS = (80, 150, 300)             # ms: average delay that counts as a problem
LOSS_LIMITS = (2, 5, 10)                    # % of pings lost within a minute
RETENTION = (7, 30, 90)                     # days of history


def settings_path() -> Path:
    return paths.config_dir() / "settings.json"


def backup_target(primary: str) -> str:
    """The second internet target: from another company than the first."""
    return "1.1.1.1" if primary == "8.8.8.8" else "8.8.8.8"


@dataclass
class Settings:
    language: str = i18n.DEFAULT_LANGUAGE
    interval: float = 2.0
    target: str = "1.1.1.1"
    scan_every: int = 5
    speed_every: int = 0
    latency_limit: int = 150
    loss_limit: int = 5
    retention_days: int = 30
    notify_devices: bool = True
    notify_problems: bool = True
    keep_running: bool = True               # closing the window keeps watching from the tray / menu bar
    launch_at_login: bool = False

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "Settings":
        path = path or settings_path()
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        result = cls()
        choices = {"interval": INTERVALS, "target": TARGETS, "scan_every": SCAN_EVERY, "speed_every": SPEED_EVERY,
                   "latency_limit": LATENCY_LIMITS, "loss_limit": LOSS_LIMITS, "retention_days": RETENTION}
        if data.get("language") in i18n.LANGUAGES:
            result.language = data["language"]
        for name, allowed in choices.items():
            if data.get(name) in allowed and not isinstance(data.get(name), bool):
                setattr(result, name, type(getattr(result, name))(data[name]))
        for name in ("notify_devices", "notify_problems", "keep_running", "launch_at_login"):
            if isinstance(data.get(name), bool):
                setattr(result, name, data[name])
        return result

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    def save(self, path: Optional[Path] = None) -> None:
        path = Path(path or settings_path())
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)  # atomic: a crash never leaves half a file
        except OSError:
            pass  # an unwritable settings folder must not break the app

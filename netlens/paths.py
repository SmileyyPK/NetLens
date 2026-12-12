"""Where NetLens keeps its settings and its history database (latency, speed tests, devices, events).

Settings:  macOS ~/Library/Application Support/NetLens/settings.json
           Windows %APPDATA%\\NetLens\\settings.json
History:   macOS ~/Library/Application Support/NetLens/history.sqlite3
           Windows %LOCALAPPDATA%\\NetLens\\history.sqlite3
Tests override both with NETLENS_CONFIG_DIR and NETLENS_DATA_DIR.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

CONFIG_ENV = "NETLENS_CONFIG_DIR"
DATA_ENV = "NETLENS_DATA_DIR"
NAME = "NetLens"


def config_dir() -> Path:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / NAME
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / NAME
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / NAME.lower()


def data_dir() -> Path:
    override = os.environ.get(DATA_ENV)
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / NAME
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / NAME.lower()


def history_path() -> Path:
    return data_dir() / "history.sqlite3"

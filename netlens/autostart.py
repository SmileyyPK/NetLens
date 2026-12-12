"""Launch at login for the packaged app.

macOS:   ~/Library/LaunchAgents/pl.smileyy.netlens.plist runs `open -a NetLens.app --args --background`
Windows: HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\\NetLens = "<exe>" --background
With --background NetLens starts without a window: it keeps watching the connection and the devices
from the tray (Windows) or menu bar (macOS). While working on the code (not frozen) nothing is registered.
"""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path
from typing import Optional

LABEL = "pl.smileyy.netlens"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "NetLens"


def _app_bundle() -> Optional[Path]:
    exe = Path(sys.executable).resolve()
    for parent in exe.parents:
        if parent.suffix == ".app":
            return parent
    return None


def agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def mac_agent(app: Path) -> dict:
    return {"Label": LABEL, "ProgramArguments": ["/usr/bin/open", "-g", "-a", str(app), "--args", "--background"],
            "RunAtLoad": True, "ProcessType": "Interactive"}


def set_enabled(enabled: bool) -> bool:
    """Registers or removes the login item. Returns False when it could not (or should not) be changed."""
    if not getattr(sys, "frozen", False):
        return False
    try:
        if sys.platform == "darwin":
            path = agent_path()
            app = _app_bundle()
            if enabled and app:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(plistlib.dumps(mac_agent(app)))
            elif not enabled:
                path.unlink(missing_ok=True)
            return True
        if sys.platform.startswith("win"):
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, f'"{sys.executable}" --background')
                else:
                    try:
                        winreg.DeleteValue(key, VALUE)
                    except FileNotFoundError:
                        pass
            return True
    except OSError:
        return False
    return False

"""Running system tools (route, arp, traceroute, nettop) without a console window popping up on Windows."""

from __future__ import annotations

import subprocess
import sys
from typing import Optional, Sequence

NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0


def output(cmd: Sequence[str], timeout: float = 10.0) -> Optional[str]:
    """The command's standard output as text, or None when it is missing, fails to start or times out."""
    try:
        result = subprocess.run(list(cmd), capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    data = result.stdout or b""
    for encoding in ("utf-8", "cp852", "latin-1"):     # cp852: the Polish Windows console
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")

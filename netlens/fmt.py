"""Numbers for people: bytes, rates, percentages, durations and clock times."""

from __future__ import annotations

import time
from typing import Optional

_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def size(value: Optional[float], digits: int = 1) -> str:
    """1536 -> '1.5 KB' (1024-based, like Activity Monitor and Task Manager)."""
    if value is None:
        return "–"
    value = float(value)
    unit = 0
    while abs(value) >= 1024 and unit < len(_UNITS) - 1:
        value /= 1024
        unit += 1
    if unit == 0:
        return f"{int(value)} B"
    return f"{value:.{digits}f} {_UNITS[unit]}"


def rate(value: Optional[float]) -> str:
    """Bytes per second -> '2.4 MB/s'."""
    if value is None:
        return "–"
    return size(max(0.0, value)) + "/s"


def percent(value: Optional[float], digits: int = 0) -> str:
    if value is None:
        return "–"
    return f"{value:.{digits}f}%"


def duration(seconds: float) -> str:
    """75 -> '1m 15s', 3700 -> '1h 1m', 90000 -> '1d 1h'."""
    seconds = int(max(0, seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def clock(ts: float, seconds: bool = False) -> str:
    return time.strftime("%H:%M:%S" if seconds else "%H:%M", time.localtime(ts))


def stamp(ts: float) -> str:
    """Date and time for logs and exports: '2026-12-11 14:05:09'."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def bits(value: Optional[float]) -> str:
    """Bits per second -> '94.2 Mb/s' (1000-based, like every speed test)."""
    if value is None:
        return "–"
    value = max(0.0, float(value))
    for unit, size in (("Gb/s", 1e9), ("Mb/s", 1e6), ("kb/s", 1e3)):
        if value >= size:
            number = value / size
            return f"{number:.0f} {unit}" if number >= 100 else f"{number:.1f} {unit}"
    return f"{value:.0f} b/s"


def mbps(value: Optional[float]) -> str:
    """Bits per second -> '94.2' (the number only, in Mb/s)."""
    if value is None:
        return "–"
    number = value / 1e6
    return f"{number:.0f}" if number >= 100 else f"{number:.1f}"


def ms(value: Optional[float], digits: Optional[int] = None) -> str:
    """12.345 -> '12 ms', 0.42 -> '0.4 ms'."""
    if value is None:
        return "–"
    if digits is None:
        digits = 1 if value < 10 else 0
    return f"{value:.{digits}f} ms"


def date_time(ts: float) -> str:
    """'12 Dec 14:05' for lists (today: just '14:05')."""
    now = time.localtime()
    local = time.localtime(ts)
    if (local.tm_year, local.tm_yday) == (now.tm_year, now.tm_yday):
        return time.strftime("%H:%M", local)
    return time.strftime("%d.%m %H:%M", local)

"""Who made a network card: the first 24, 28 or 36 bits of a MAC address name the maker (IEEE registries).

The list ships with the app in data/oui.txt.gz (built by scripts/make_oui.py), so no lookup ever leaves the
computer. Phones and computers often use a random "private" MAC per network; those are recognised by the
locally administered bit and named as such instead of guessing a maker.
"""

from __future__ import annotations

import gzip
import re
import threading
from pathlib import Path
from typing import Optional

DATA = Path(__file__).resolve().parent.parent / "data" / "oui.txt.gz"
_HEX = re.compile(r"^[0-9a-f]{1,2}$", re.I)


def normalize_mac(text: Optional[str]) -> Optional[str]:
    """'4:92:26:65:14:40', '04-92-26-65-14-40' or '0492.2665.1440' -> '04:92:26:65:14:40'; anything else -> None."""
    if not text:
        return None
    text = text.strip()
    if "." in text and len(text.replace(".", "")) == 12:            # Cisco style
        digits = text.replace(".", "")
        parts = [digits[i:i + 2] for i in range(0, 12, 2)]
    else:
        parts = re.split(r"[:-]", text)
    if len(parts) != 6 or not all(_HEX.match(p) for p in parts):
        return None
    mac = ":".join(p.zfill(2).upper() for p in parts)
    if mac in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"):
        return None
    return mac


def is_random(mac: Optional[str]) -> bool:
    """A locally administered address: a private / randomised MAC (iPhone, Android, Windows, macOS Wi-Fi)."""
    mac = normalize_mac(mac)
    return bool(mac) and bool(int(mac[:2], 16) & 0x02)


def is_multicast(mac: Optional[str]) -> bool:
    mac = normalize_mac(mac)
    return bool(mac) and bool(int(mac[:2], 16) & 0x01)


class VendorDB:
    """Longest-prefix lookup over the IEEE MA-S (36 bit), MA-M (28 bit) and MA-L (24 bit) lists."""

    def __init__(self, path: Path = DATA) -> None:
        self.path = path
        self._tables: Optional[dict[int, dict[str, str]]] = None
        self._lock = threading.Lock()

    def _load(self) -> dict[int, dict[str, str]]:
        with self._lock:
            if self._tables is None:
                tables: dict[int, dict[str, str]] = {}
                try:
                    text = gzip.decompress(self.path.read_bytes()).decode("utf-8")
                except OSError:
                    text = ""
                for line in text.splitlines():
                    prefix, bits, name = line.split("\t", 2)
                    tables.setdefault(int(bits), {})[prefix] = name
                self._tables = tables
            return self._tables

    def __len__(self) -> int:
        return sum(len(t) for t in self._load().values())

    def lookup(self, mac: Optional[str]) -> Optional[str]:
        mac = normalize_mac(mac)
        if not mac or is_random(mac):
            return None
        digits = mac.replace(":", "")
        tables = self._load()
        for bits in sorted(tables, reverse=True):
            name = tables[bits].get(digits[: bits // 4])
            if name:
                return name
        return None


_db: Optional[VendorDB] = None


def vendor(mac: Optional[str]) -> Optional[str]:
    """The maker of this MAC address, or None (unknown or private address)."""
    global _db
    if _db is None:
        _db = VendorDB()
    return _db.lookup(mac)


def short_vendor(name: Optional[str]) -> str:
    """'ASUSTek COMPUTER INC.' -> 'ASUSTek', 'Apple, Inc.' -> 'Apple' for narrow columns and the map."""
    if not name:
        return ""
    name = re.sub(r"[,.]?\s+(inc|corp|corporation|co|ltd|limited|llc|gmbh|s\.?a|ag|b\.?v|technologies|technology|"
                  r"electronics|computer|communications?|international|holdings?|company|co\.,? ?ltd)\b\.?",
                  "", name, flags=re.I)
    name = re.sub(r"\s{2,}", " ", name).strip(" ,.")
    return name.split(" ")[0] if len(name) > 22 else name

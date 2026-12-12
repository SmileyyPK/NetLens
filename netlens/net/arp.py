"""The system's ARP table: which MAC address answers for which IP address on the local network.

After NetLens pokes every address of the network, the operating system has asked "who has 192.168.1.23?" for
each of them; every device that answered is in this table. Reading it needs no administrator rights.
"""

from __future__ import annotations

import re
import sys

from . import run
from .oui import is_multicast, normalize_mac

_IP = r"(\d{1,3}(?:\.\d{1,3}){3})"


def _keep(ip: str, mac: str | None) -> bool:
    if not mac or is_multicast(mac):
        return False
    last = ip.rsplit(".", 1)[-1]
    return not ip.startswith(("224.", "239.", "255.", "169.254.")) and last != "255"


def parse_unix(text: str) -> dict[str, str]:
    """macOS / BSD `arp -an`: '? (192.168.1.1) at 4:92:26:65:14:40 on en0 ifscope [ethernet]'."""
    table: dict[str, str] = {}
    for match in re.finditer(rf"\({_IP}\) at ([0-9a-fA-F:]+)", text or ""):
        ip, mac = match.group(1), normalize_mac(match.group(2))
        if _keep(ip, mac):
            table[ip] = mac
    return table


def parse_windows(text: str) -> dict[str, str]:
    """Windows `arp -a`: '  192.168.1.1           04-92-26-65-14-40     dynamic' (the last word is translated)."""
    table: dict[str, str] = {}
    for match in re.finditer(rf"^\s*{_IP}\s+([0-9a-fA-F]{{2}}(?:-[0-9a-fA-F]{{2}}){{5}})\s", text or "", re.M):
        ip, mac = match.group(1), normalize_mac(match.group(2))
        if _keep(ip, mac):
            table[ip] = mac
    return table


def parse_proc(text: str) -> dict[str, str]:
    """Linux /proc/net/arp."""
    table: dict[str, str] = {}
    for line in (text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4 and parts[2] != "0x0":
            mac = normalize_mac(parts[3])
            if _keep(parts[0], mac):
                table[parts[0]] = mac
    return table


def read_table() -> dict[str, str]:
    """IP -> MAC for every neighbour the system knows right now."""
    if sys.platform.startswith("win"):
        return parse_windows(run.output(["arp", "-a"], timeout=10) or "")
    if sys.platform == "darwin":
        return parse_unix(run.output(["arp", "-an"], timeout=10) or "")
    try:
        with open("/proc/net/arp", encoding="ascii") as handle:
            return parse_proc(handle.read())
    except OSError:
        return {}

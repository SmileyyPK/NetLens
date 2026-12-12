"""Raw packets through Scapy, used only when the system allows them: as administrator / root on macOS, or with
Npcap installed on Windows. Then the scan sends real ARP requests itself (it also finds devices that ignore
pings and are missing from the system's ARP table). Without these rights NetLens works the same way through
the system: ping, UDP probes and the ARP table, which find the same devices on a normal home network.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


def npcap_installed() -> bool:
    root = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    return (root / "System32" / "Npcap").is_dir()


def available() -> bool:
    """Can this process send raw ARP packets right now?"""
    if sys.platform.startswith("win"):
        return npcap_installed()
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def arp_scan(cidr: str, timeout: float = 2.0) -> Optional[dict[str, str]]:
    """IP -> MAC from a raw ARP sweep, or None when raw packets are not possible here."""
    if not available():
        return None
    try:
        from scapy.all import ARP, Ether, conf, srp   # imported late: Scapy takes a second to load
        from .oui import normalize_mac
        conf.verb = 0
        answered, _ = srp(Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=cidr), timeout=timeout, retry=1)
        found = {}
        for _sent, received in answered:
            mac = normalize_mac(received.hwsrc)
            if mac:
                found[received.psrc] = mac
        return found
    except Exception:
        return None

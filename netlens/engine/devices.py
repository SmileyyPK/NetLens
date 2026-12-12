"""The device book: every device ever seen on each network, merged scan after scan.

A network is identified by its router's MAC address, so devices from home and from work never mix, and a new
router means a new network. A device is identified by its MAC address (or IP when the MAC is unknown). Its
automatic name improves as better sources answer; a name the user gives it always wins.

"New device" is reported only for networks that were scanned before: the first scan of a network finds
everything for the first time, which is not news.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from ..net.scan import Device, ScanResult
from .history import DeviceRow, History


def network_id(result: ScanResult) -> Optional[str]:
    if result.network is None:
        return None
    gateway = next((d for d in result.devices if d.is_gateway), None)
    if gateway and gateway.mac:
        return gateway.mac
    return f"{result.network.cidr}@{result.network.gateway or '-'}"


@dataclass
class Applied:
    network: str
    rows: list[DeviceRow]
    online: list[str]
    new: list[DeviceRow] = field(default_factory=list)
    first_scan: bool = False


def merge(old: Optional[DeviceRow], device: Device, network: str, ts: float) -> DeviceRow:
    data = device.to_dict()
    if old is None:
        return DeviceRow(network, device.key, device.mac, device.ip, device.vendor, device.name, "", device.kind,
                         ts, ts, data)
    names = dict(old.data.get("names") or {})
    names.update({k: v for k, v in device.names.items() if v})       # sources that answered now replace old ones
    data["names"] = names
    data["services"] = sorted(set(old.data.get("services") or []) | set(device.services))
    data["model"] = device.model or old.data.get("model")
    data["maker"] = device.maker or old.data.get("maker")
    if not device.ports and old.data.get("ports"):
        data["ports"] = old.data["ports"]
    best = Device.from_dict(data).name or old.name
    kind = old.kind if old.data.get("kind_set") else device.kind
    if kind == "unknown" and old.kind != "unknown":
        kind = old.kind
    data["kind_set"] = bool(old.data.get("kind_set"))
    return DeviceRow(network, device.key, device.mac, device.ip, device.vendor or old.vendor, best,
                     old.custom_name, kind, old.first_seen, ts, data)


def apply(history: History, result: ScanResult, ts: Optional[float] = None) -> Optional[Applied]:
    network = network_id(result)
    if network is None or result.cancelled:
        return None
    ts = ts or time.time()
    info = result.network
    router = next((d for d in result.devices if d.is_gateway), None)
    scans_before = history.touch_network(network, router.name if router else "", info.cidr, info.gateway or "", ts)
    known = {row.key: row for row in history.devices(network)}
    rows, new = [], []
    for device in result.devices:
        old = known.get(device.key)
        if old is None and device.mac is None:
            # A device without a MAC (rare): match it by IP to an older entry so it is not "new" every time.
            old = next((r for r in known.values() if r.ip == device.ip and r.mac is None), None)
        row = merge(old, device, network, ts)
        rows.append(row)
        if old is None and scans_before > 0 and not device.is_self:
            new.append(row)
    history.save_devices(rows)
    online = [row.key for row in rows]
    history.add_presence(ts, network, online)
    return Applied(network, rows, online, new, first_scan=scans_before == 0)

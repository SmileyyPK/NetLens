"""Traceroute: the routers between this computer and a host, with the delay to each.

Echo requests go out with a growing time-to-live (TTL). The router where the TTL runs out answers "time
exceeded", which reveals its address and the delay to it. Several TTLs are probed at once (like mtr), so a
full route takes about as long as its slowest hop, not the sum of all of them.

Native ICMP (ping.py) needs no administrator rights on macOS and Windows; when it is unavailable the system's
`traceroute` / `tracert` is run and its output parsed.
"""

from __future__ import annotations

import ipaddress
import re
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import dns, iface, ping, run


@dataclass
class Hop:
    ttl: int
    addr: Optional[str] = None                  # None: nobody answered (shown as *)
    rtts: list[Optional[float]] = field(default_factory=list)
    name: Optional[str] = None

    @property
    def best(self) -> Optional[float]:
        values = [r for r in self.rtts if r is not None]
        return min(values) if values else None

    @property
    def avg(self) -> Optional[float]:
        values = [r for r in self.rtts if r is not None]
        return statistics.fmean(values) if values else None

    @property
    def loss(self) -> float:
        return 0.0 if not self.rtts else sum(r is None for r in self.rtts) / len(self.rtts)

    @property
    def private(self) -> bool:
        try:
            return bool(self.addr) and ipaddress.ip_address(self.addr).is_private
        except ValueError:
            return False

    def to_dict(self) -> dict:
        return {"ttl": self.ttl, "addr": self.addr, "rtts": self.rtts, "name": self.name}


@dataclass
class TraceResult:
    target: str
    ip: Optional[str]
    hops: list[Hop] = field(default_factory=list)
    reached: bool = False
    method: str = "icmp"
    error: str = ""
    started: float = 0.0
    took: float = 0.0

    def to_dict(self) -> dict:
        return {"target": self.target, "ip": self.ip, "hops": [h.to_dict() for h in self.hops],
                "reached": self.reached, "method": self.method, "error": self.error, "started": self.started}

    @classmethod
    def from_dict(cls, data: dict) -> "TraceResult":
        result = cls(data.get("target", ""), data.get("ip"), reached=bool(data.get("reached")),
                     method=data.get("method", "icmp"), error=data.get("error", ""),
                     started=float(data.get("started") or 0))
        result.hops = [Hop(int(h["ttl"]), h.get("addr"), list(h.get("rtts") or []), h.get("name"))
                       for h in data.get("hops") or []]
        return result


HopCallback = Callable[[Hop], None]


def _names(hops: list[Hop], cancel: threading.Event) -> None:
    servers = iface.dns_servers() or ["1.1.1.1"]
    todo = [h for h in hops if h.addr and not h.name]

    def lookup(hop: Hop) -> None:
        if cancel.is_set():
            return
        name = dns.ptr(servers[0], hop.addr, timeout=1.0)
        if name and name != hop.addr:
            hop.name = name.rstrip(".")
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lookup, todo))


def trace_native(target: str, ip: str, max_hops: int, probes: int, timeout: float, on_hop: Optional[HopCallback],
                 cancel: threading.Event, batch: int = 8) -> TraceResult:
    result = TraceResult(target, ip, method="icmp")
    reached_at: Optional[int] = None
    ttl = 1
    while ttl <= max_hops and reached_at is None and not cancel.is_set():
        ttls = list(range(ttl, min(max_hops, ttl + batch - 1) + 1))
        hops = {t: Hop(t) for t in ttls}
        lock = threading.Lock()

        def probe(t: int) -> None:
            nonlocal reached_at
            for _ in range(probes):
                if cancel.is_set():
                    return
                answer = ping.ping(ip, timeout, ttl=t)
                with lock:
                    hop = hops[t]
                    if answer.addr and (answer.ttl_exceeded or answer.ok or answer.unreachable):
                        hop.addr = hop.addr or answer.addr
                        hop.rtts.append(answer.rtt)
                        if answer.ok or answer.addr == ip:
                            reached_at = t if reached_at is None else min(reached_at, t)
                    else:
                        hop.rtts.append(None)
        with ThreadPoolExecutor(len(ttls)) as pool:
            list(pool.map(probe, ttls))
        for t in ttls:
            if reached_at is not None and t > reached_at:
                break
            result.hops.append(hops[t])
            if on_hop:
                on_hop(hops[t])
        ttl += batch
    result.reached = reached_at is not None
    return result


_UNIX_HOP = re.compile(r"^\s*(\d+)\s+(.*)$")
_ADDR = re.compile(r"\(?(\d{1,3}(?:\.\d{1,3}){3})\)?")
_MS = re.compile(r"<?\s*(\d+(?:[.,]\d+)?)\s*ms", re.I)


def parse_traceroute(text: str) -> list[Hop]:
    """macOS `traceroute -n` and Windows `tracert -d` lines -> hops. '*' / 'Request timed out' -> no address."""
    hops = []
    for line in (text or "").splitlines():
        match = _UNIX_HOP.match(line)
        if not match:
            continue
        ttl, rest = int(match.group(1)), match.group(2)
        if ttl > 64:
            continue
        times = [float(v.replace(",", ".")) for v in _MS.findall(rest)]
        stars = rest.count("*")
        addresses = _ADDR.findall(rest)
        addr = addresses[-1] if addresses and sys.platform.startswith("win") else (addresses[0] if addresses
                                                                                    else None)
        if not times and not addr and not stars:
            continue
        hops.append(Hop(ttl, addr, times + [None] * stars))
    return hops


def trace_command(target: str, ip: str, max_hops: int, timeout: float) -> TraceResult:
    if sys.platform.startswith("win"):
        cmd = ["tracert", "-d", "-h", str(max_hops), "-w", str(int(timeout * 1000)), ip]
    else:
        cmd = ["traceroute", "-n", "-q", "2", "-w", str(max(1, round(timeout))), "-m", str(max_hops), ip]
    text = run.output(cmd, timeout=max_hops * timeout * 3 + 10) or ""
    hops = parse_traceroute(text)
    return TraceResult(target, ip, hops, any(h.addr == ip for h in hops), "command")


def trace(target: str, max_hops: int = 30, probes: int = 3, timeout: float = 1.0,
          on_hop: Optional[HopCallback] = None, cancel: Optional[threading.Event] = None,
          names: bool = True) -> TraceResult:
    """The route to `target` (host name or IPv4). Never raises; an unknown host comes back with `error`."""
    cancel = cancel or threading.Event()
    started = time.time()
    ip = ping.resolve(target.strip())
    if ip is None:
        return TraceResult(target, None, error="unknown host", started=started)
    if ping.method() == "command":
        result = trace_command(target, ip, max_hops, timeout)
        for hop in result.hops:
            if on_hop:
                on_hop(hop)
    else:
        result = trace_native(target, ip, max_hops, probes, timeout, on_hop, cancel)
        if not result.hops or all(h.addr is None for h in result.hops):
            fallback = trace_command(target, ip, max_hops, timeout)       # e.g. a firewall drops ICMP replies
            if any(h.addr for h in fallback.hops):
                result = fallback
    if names and not cancel.is_set():
        _names(result.hops, cancel)
    result.started, result.took = started, time.time() - started
    return result

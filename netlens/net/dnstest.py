"""DNS benchmark: how fast and how honest each DNS server is from this network.

For every server (the ones the system uses, the router, and well-known public ones):
- first     each popular name once: what a page load sees when the server has to look it up;
- cached    the same names again: what most lookups cost;
- uncached  random names under a real domain: the server must ask the internet every time;
- honesty   a random name that cannot exist must come back as NXDOMAIN. A server that answers with an address
            instead redirects typos and dead links to its own pages (NXDOMAIN hijacking).
Servers are tested in parallel; questions to one server go one after another so they do not queue up.
"""

from __future__ import annotations

import random
import statistics
import string
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import dns, iface

PUBLIC = [("Cloudflare", "1.1.1.1"), ("Google", "8.8.8.8"), ("Quad9", "9.9.9.9"), ("OpenDNS", "208.67.222.222"),
          ("AdGuard", "94.140.14.14"), ("Control D", "76.76.2.0")]
DOMAINS = ["google.com", "youtube.com", "facebook.com", "wikipedia.org", "amazon.com", "netflix.com", "github.com",
           "microsoft.com", "apple.com", "instagram.com"]
UNCACHED_BASE = "example.com"


def _random_label(size: int = 14) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=size))


@dataclass
class ServerScore:
    name: str
    server: str
    kind: str                                   # system | router | public
    first: list[Optional[float]] = field(default_factory=list)
    cached: list[Optional[float]] = field(default_factory=list)
    uncached: list[Optional[float]] = field(default_factory=list)
    hijacks: Optional[bool] = None              # None: not known (no answer)
    errors: list[str] = field(default_factory=list)

    @staticmethod
    def _median(values: list[Optional[float]]) -> Optional[float]:
        good = [v for v in values if v is not None]
        return statistics.median(good) if good else None

    @property
    def first_ms(self) -> Optional[float]:
        return self._median(self.first)

    @property
    def cached_ms(self) -> Optional[float]:
        return self._median(self.cached)

    @property
    def uncached_ms(self) -> Optional[float]:
        return self._median(self.uncached)

    @property
    def success(self) -> float:
        values = self.first + self.cached + self.uncached
        return 0.0 if not values else sum(v is not None for v in values) / len(values)

    @property
    def score(self) -> Optional[float]:
        """One number to rank servers: mostly cached speed, then first lookups, punished for failures."""
        parts = [(self.cached_ms, 0.5), (self.first_ms, 0.3), (self.uncached_ms, 0.2)]
        known = [(v, w) for v, w in parts if v is not None]
        if not known or self.success < 0.5:
            return None
        total = sum(v * w for v, w in known) / sum(w for _v, w in known)
        return total / max(0.1, self.success) ** 2

    @property
    def works(self) -> bool:
        return self.success >= 0.5


@dataclass
class Report:
    servers: list[ServerScore]
    system: list[Optional[float]] = field(default_factory=list)       # getaddrinfo times for the same names
    cancelled: bool = False

    @property
    def best(self) -> Optional[ServerScore]:
        ranked = [s for s in self.servers if s.score is not None and s.hijacks is not True]
        return min(ranked, key=lambda s: s.score) if ranked else None

    @property
    def best_public(self) -> Optional[ServerScore]:
        ranked = [s for s in self.servers if s.kind == "public" and s.score is not None and s.hijacks is not True]
        return min(ranked, key=lambda s: s.score) if ranked else None

    @property
    def system_ms(self) -> Optional[float]:
        good = [v for v in self.system if v is not None]
        return statistics.median(good) if good else None


def servers_to_test(gateway: Optional[str], system: Optional[list[str]] = None) -> list[ServerScore]:
    system = [s for s in (system if system is not None else iface.dns_servers()) if ":" not in s]
    result: list[ServerScore] = []
    seen: set[str] = set()
    public = dict((ip, name) for name, ip in PUBLIC)
    for server in system:
        if server not in seen:
            seen.add(server)
            label = public.get(server) or ("router" if server == gateway else server)
            result.append(ServerScore(label, server, "router" if server == gateway else "system"))
    if gateway and gateway not in seen:
        seen.add(gateway)
        result.append(ServerScore("router", gateway, "router"))
    for name, ip in PUBLIC:
        if ip not in seen:
            seen.add(ip)
            result.append(ServerScore(name, ip, "public"))
    return result


Progress = Callable[[float, Optional[ServerScore]], None]


def benchmark(gateway: Optional[str] = None, progress: Optional[Progress] = None,
              cancel: Optional[threading.Event] = None, domains: Optional[list[str]] = None,
              servers: Optional[list[ServerScore]] = None, timeout: float = 1.5) -> Report:
    cancel = cancel or threading.Event()
    progress = progress or (lambda fraction, server: None)
    domains = domains or DOMAINS
    servers = servers if servers is not None else servers_to_test(gateway)
    uncached = 3
    steps_per_server = len(domains) * 2 + uncached + 1
    total = steps_per_server * len(servers) + len(domains)
    done = [0]
    lock = threading.Lock()

    def step(server: Optional[ServerScore] = None) -> None:
        with lock:
            done[0] += 1
            fraction = done[0] / total
        progress(fraction, server)

    def ask(server: str, name: str) -> dns.Result:
        return dns.query(server, name, "A", timeout)

    def test(score: ServerScore) -> None:
        for name in domains:
            if cancel.is_set():
                return
            result = ask(score.server, name)
            score.first.append(result.ms if result.ok else None)
            if not result.ok:
                score.errors.append(result.error)
            step()
        for name in domains:
            if cancel.is_set():
                return
            result = ask(score.server, name)
            score.cached.append(result.ms if result.ok else None)
            step()
        for _ in range(uncached):
            if cancel.is_set():
                return
            result = ask(score.server, f"{_random_label()}.{UNCACHED_BASE}")
            score.uncached.append(result.ms if result.ok else None)
            step()
        result = ask(score.server, f"nl-{_random_label(18)}.com")
        if result.ok:
            score.hijacks = result.rcode == "NOERROR" and bool(result.addresses)
        step(score)

    report = Report(servers)
    with ThreadPoolExecutor(len(servers) or 1) as pool:
        futures = [pool.submit(test, s) for s in servers]
        for name in domains:                          # meanwhile: what programs see through the system
            if cancel.is_set():
                break
            result = dns.system_lookup(name)
            report.system.append(result.ms if result.ok else None)
            step()
        for future in futures:
            future.result()
    report.cancelled = cancel.is_set()
    return report


@dataclass
class Lookup:
    server: ServerScore
    result: dns.Result


def lookup_everywhere(name: str, qtype: str = "A", gateway: Optional[str] = None,
                      servers: Optional[list[ServerScore]] = None) -> list[Lookup]:
    """The same question to every server: do they agree, and how fast is each?"""
    servers = servers if servers is not None else servers_to_test(gateway)
    with ThreadPoolExecutor(len(servers) or 1) as pool:
        results = list(pool.map(lambda s: dns.query(s.server, name.strip(), qtype, 2.0), servers))
    return [Lookup(s, r) for s, r in zip(servers, results)]

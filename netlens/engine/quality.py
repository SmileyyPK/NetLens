"""Connection quality from a steady stream of pings to three targets:

    gateway    the router: tells whether the local network (Wi-Fi / cable) works
    internet   a fast public address (1.1.1.1 by default)
    backup     a second one from another company (8.8.8.8), so one server's hiccup is not called an outage

LiveQuality keeps the last ten minutes for the live charts. MinuteAggregator turns pings into one database row per
minute and target. ProblemDetector decides, on every round of pings, whether the connection is fine or has a
problem, and opens and closes problem periods:

    lan        the router stopped answering            (3 lost pings in a row)
    outage     the router answers, the internet doesn't (3 rounds where both internet targets were lost)
    loss       ≥ loss limit of internet pings lost in the last minute
    latency    the internet's average delay over 30 s ≥ the delay limit

A problem ends after 15 seconds without it. Shorter blips do not split one long problem into many.
"""

from __future__ import annotations

import statistics
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

TARGETS = ("gateway", "internet", "backup")
KINDS = ("lan", "outage", "loss", "latency")
SEVERITY = {"lan": 4, "outage": 3, "loss": 2, "latency": 1}


@dataclass
class Stats:
    avg: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None
    jitter: Optional[float] = None
    loss: float = 0.0                 # percent
    sent: int = 0
    last: Optional[float] = None


def summarize(values: list[Optional[float]]) -> Stats:
    good = [v for v in values if v is not None]
    stats = Stats(sent=len(values), last=values[-1] if values else None)
    if values:
        stats.loss = (len(values) - len(good)) / len(values) * 100
    if good:
        stats.avg = statistics.fmean(good)
        stats.min, stats.max = min(good), max(good)
        if len(good) >= 2:
            stats.jitter = statistics.fmean(abs(b - a) for a, b in zip(good, good[1:]))
    return stats


class LiveQuality:
    """The last `keep` rounds of pings for each target (time, delay or None for lost).

    Rounds taken while a speed test fills the line on purpose are remembered as `loaded`: they stay in the
    charts but do not count in stats(), so a test does not make the connection look bad afterwards."""

    def __init__(self, keep: int = 600) -> None:
        self.samples: dict[str, deque] = {t: deque(maxlen=keep) for t in TARGETS}
        self.loaded: deque = deque(maxlen=keep)

    def add(self, ts: float, results: dict[str, Optional[float]], loaded: bool = False) -> None:
        for target, rtt in results.items():
            if target in self.samples:
                self.samples[target].append((ts, rtt))
        if loaded:
            self.loaded.append(ts)

    def stats(self, target: str, seconds: float = 60.0, now: Optional[float] = None) -> Stats:
        now = now or time.time()
        loaded = set(self.loaded)
        recent = [(ts, rtt) for ts, rtt in self.samples.get(target, ()) if ts >= now - seconds]
        calm = [rtt for ts, rtt in recent if ts not in loaded]
        return summarize(calm if calm else [rtt for _ts, rtt in recent])

    def series(self, target: str, seconds: float, now: Optional[float] = None) -> tuple[list[float], list]:
        now = now or time.time()
        items = [(ts, rtt) for ts, rtt in self.samples.get(target, ()) if ts >= now - seconds]
        return [ts for ts, _ in items], [rtt for _, rtt in items]


class MinuteAggregator:
    """Pings -> one row per (minute, target). take() hands over the minutes that are over."""

    def __init__(self) -> None:
        self.buckets: dict[tuple[int, str], list[Optional[float]]] = {}

    def add(self, ts: float, results: dict[str, Optional[float]]) -> None:
        minute = int(ts // 60 * 60)
        for target, rtt in results.items():
            self.buckets.setdefault((minute, target), []).append(rtt)

    def take(self, now: Optional[float] = None, everything: bool = False):
        from .history import PingRow
        current = int((now or time.time()) // 60 * 60)
        rows = []
        for key in sorted(self.buckets):
            minute, target = key
            if everything or minute < current:
                stats = summarize(self.buckets.pop(key))
                rows.append(PingRow(minute, target, stats.sent, round(stats.sent * stats.loss / 100), stats.avg,
                                    stats.min, stats.max, stats.jitter))
        return rows


@dataclass
class Change:
    """What the detector says after a round: a problem started, changed kind, or ended."""
    what: str                         # start | update | end
    kind: str
    start: float
    end: Optional[float] = None
    loss: Optional[float] = None
    latency: Optional[float] = None


@dataclass
class Limits:
    loss: float = 5.0                 # percent of internet pings lost within a minute
    latency: float = 150.0            # ms, average over 30 s
    lost_in_row: int = 3
    calm: float = 15.0                # seconds without trouble before a problem counts as over


@dataclass
class ProblemDetector:
    limits: Limits = field(default_factory=Limits)
    rounds: deque = field(default_factory=lambda: deque(maxlen=900))     # (ts, {target: rtt})
    kind: Optional[str] = None
    start: Optional[float] = None
    last_bad: float = 0.0
    worst_loss: Optional[float] = None
    worst_latency: Optional[float] = None

    def _recent(self, seconds: float, now: float) -> list[tuple[float, dict]]:
        return [r for r in self.rounds if r[0] >= now - seconds]

    def _after_outage(self, rounds: list[tuple[float, dict]]) -> list[tuple[float, dict]]:
        """Only the rounds after the last outage: once the line is back, the lost pings of the outage itself must
        not keep it going as 'packet loss' for another minute."""
        run, cut = 0, 0
        for index, (_ts, r) in enumerate(rounds):
            if r.get("internet") is None and r.get("backup") is None:
                run += 1
                if run >= self.limits.lost_in_row:
                    cut = index + 1
            else:
                run = 0
        return rounds[cut:]

    def current(self, now: float) -> tuple[Optional[str], Optional[float], Optional[float]]:
        """(kind of trouble right now or None, internet loss %, internet delay ms)."""
        tail = list(self.rounds)[-self.limits.lost_in_row:]
        full = len(tail) == self.limits.lost_in_row
        gateway_known = any("gateway" in r for _ts, r in tail)
        if full and gateway_known and all(r.get("gateway", 0.0) is None for _ts, r in tail):
            return "lan", None, None
        if full and all(r.get("internet") is None and r.get("backup", None) is None for _ts, r in tail):
            return "outage", 100.0, None
        minute = self._after_outage(self._recent(60, now))
        internet = [min((v for v in (r.get("internet"), r.get("backup")) if v is not None), default=None)
                    for _ts, r in minute]
        primary = [r.get("internet") for _ts, r in minute]
        loss = summarize(primary).loss if len(primary) >= 10 else 0.0
        both_lost = summarize(internet).loss if len(internet) >= 10 else 0.0
        delay = summarize([r.get("internet") for _ts, r in self._recent(30, now)]).avg
        if len(primary) >= 10 and loss >= self.limits.loss and both_lost >= self.limits.loss / 2:
            return "loss", loss, delay
        if delay is not None and delay >= self.limits.latency and len(self._recent(30, now)) >= 5:
            return "latency", loss, delay
        return None, loss, delay

    def update(self, ts: float, results: dict[str, Optional[float]]) -> list[Change]:
        self.rounds.append((ts, results))
        kind, loss, delay = self.current(ts)
        changes: list[Change] = []
        if kind:
            self.last_bad = ts
            if loss is not None:
                self.worst_loss = max(self.worst_loss or 0.0, loss)
            if delay is not None:
                self.worst_latency = max(self.worst_latency or 0.0, delay)
            if self.kind is None:
                self.kind, self.start = kind, ts
                changes.append(Change("start", kind, ts, loss=loss, latency=delay))
            elif SEVERITY[kind] > SEVERITY[self.kind]:
                self.kind = kind                         # a problem only escalates; it ends as a whole
                changes.append(Change("update", kind, self.start, loss=self.worst_loss, latency=self.worst_latency))
        elif self.kind and ts - self.last_bad >= self.limits.calm:
            changes.append(Change("end", self.kind, self.start, self.last_bad, self.worst_loss, self.worst_latency))
            self.kind = self.start = None
            self.worst_loss = self.worst_latency = None
        return changes

    def finish(self, now: float) -> Optional[Change]:
        """Closes an open problem when NetLens stops."""
        if self.kind is None:
            return None
        change = Change("end", self.kind, self.start, max(self.last_bad, self.start), self.worst_loss,
                        self.worst_latency)
        self.kind = self.start = None
        return change


def score(gateway: Stats, internet: Stats, limits: Limits = Limits()) -> Optional[int]:
    """0-100: how good the connection feels right now (delay, jitter and loss to the internet, and the router)."""
    if internet.sent == 0:
        return None
    if internet.avg is None:
        return 0
    value = 100.0
    value -= min(40.0, max(0.0, internet.avg - 20) * 40 / max(1.0, limits.latency - 20))
    value -= min(20.0, (internet.jitter or 0.0) * 0.6)
    value -= min(50.0, internet.loss * 5)
    if gateway.sent and gateway.loss:
        value -= min(20.0, gateway.loss * 2)
    return int(max(0, min(100, round(value))))

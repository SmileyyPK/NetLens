"""The collector: watches the connection on its own thread and hands finished snapshots to the window.

Every tick (1, 2 or 5 s, see Settings) it pings the router and two internet addresses at once, feeds the problem
detector and the minute aggregator, and reads the traffic of this computer, its programs and (every few ticks)
the router. Once a minute the finished rows go to the database. Device scans and speed tests run in their own
threads, on a schedule or when asked from the window, and report progress through Qt signals.
Every 15 seconds it checks whether the computer moved to another network (new router or address).
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Optional

from PySide6.QtCore import QMetaObject, QObject, Qt, QThread, QTimer, Signal, Slot

from .engine import devices as device_book
from .engine.history import Event, History, TrafficRow
from .engine.quality import Change, Limits, MinuteAggregator, ProblemDetector
from .net import arp, iface, ping
from .net.scan import Scanner, ScanResult
from .net.speed import SpeedResult, SpeedTest
from .net.traffic import AppMeter, AppTraffic, InterfaceMeter, Rates, RouterInfo, RouterMeter
from .settings import Settings, backup_target

FLUSH_EVERY = 60.0
NETWORK_EVERY = 15.0
PRUNE_EVERY = 3600.0
ROUTER_EVERY = 3            # ticks between router counter readings
TOP_APPS = 12


@dataclass
class Snapshot:
    ts: float
    results: dict[str, Optional[float]]           # target -> ms or None (lost)
    rates: Optional[Rates] = None                 # this computer
    router: Optional[Rates] = None                # the whole home (UPnP), when available
    apps: list[AppTraffic] = field(default_factory=list)
    problem: Optional[str] = None                 # kind of the open problem
    changes: list[Change] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    testing: bool = False                         # a speed test is running (pings are under load)


@dataclass
class ScanDone:
    result: ScanResult
    applied: Optional[device_book.Applied]
    events: list[Event] = field(default_factory=list)
    auto: bool = False


@dataclass
class SpeedDone:
    result: SpeedResult
    auto: bool = False
    events: list[Event] = field(default_factory=list)


def targets(settings: Settings, network: Optional[iface.NetInfo]) -> dict[str, str]:
    result = {"internet": settings.target, "backup": backup_target(settings.target)}
    if network and network.gateway:
        result["gateway"] = network.gateway
    return result


def gateway_id(network: Optional[iface.NetInfo]) -> Optional[str]:
    """The network's identity (its router's MAC address, as the device book uses it) without a full scan."""
    if network is None or not network.gateway:
        return None
    ping.ping(network.gateway, 0.5)                     # makes sure the router is in the ARP table
    mac = arp.read_table().get(network.gateway)
    return mac or f"{network.cidr}@{network.gateway}"


class Collector(QObject):
    snapshot = Signal(object)             # Snapshot
    network = Signal(object)              # iface.NetInfo or None
    router = Signal(object)               # RouterInfo or None
    scan_progress = Signal(str, float)    # step, 0..1
    scan_done = Signal(object)            # ScanDone
    speed_progress = Signal(str, float, object)
    speed_done = Signal(object)           # SpeedDone
    event = Signal(object)                # Event from a background job (scan, speed test)

    def __init__(self, settings: Settings, history: History) -> None:
        super().__init__()
        self.settings = settings
        self.history = history
        self.net: Optional[iface.NetInfo] = None
        self.network_id: Optional[str] = None
        self._timer: Optional[QTimer] = None
        self._scan_thread: Optional[threading.Thread] = None
        self._speed: Optional[SpeedTest] = None
        self._scan_cancel = threading.Event()
        self._scan_requested = False
        self._speed_requested = False
        self._limits_changed = False

    # --- called from the window (any thread): only set flags, the tick picks them up ---------------------------

    def request_scan(self) -> None:
        self._scan_requested = True

    def cancel_scan(self) -> None:
        self._scan_cancel.set()

    def request_speed(self) -> None:
        self._speed_requested = True

    def cancel_speed(self) -> None:
        if self._speed:
            self._speed.cancel.set()

    def limits_changed(self) -> None:
        self._limits_changed = True

    @property
    def scanning(self) -> bool:
        return bool(self._scan_thread and self._scan_thread.is_alive())

    @property
    def testing(self) -> bool:
        return self._speed is not None

    # --- collector thread --------------------------------------------------------------------------------------

    @Slot()
    def start(self) -> None:
        self.pool = ThreadPoolExecutor(3, thread_name_prefix="ping")
        self.detector = ProblemDetector(self._limits())
        self.aggregator = MinuteAggregator()
        self.apps = AppMeter()
        self.router_meter = RouterMeter()
        self.interface = InterfaceMeter()
        self.problem_id: Optional[int] = None
        self._traffic: dict[int, list] = {}
        self._app_bytes: dict[int, dict[str, list[float]]] = {}
        self._ticks = 0
        self._last_tick = time.time()
        now = time.monotonic()
        self._last_flush = self._last_network = now
        self._last_prune = 0.0
        self._last_scan = 0.0
        self._last_speed = time.time()           # the first automatic test waits a full period
        self.history.close_open_problems()
        self._check_network(force=True)
        self._timer = QTimer()
        self._timer.timeout.connect(self.tick)
        self._timer.start(int(self.settings.interval * 1000))
        QTimer.singleShot(300, self.tick)

    def _limits(self) -> Limits:
        return Limits(loss=float(self.settings.loss_limit), latency=float(self.settings.latency_limit))

    @Slot()
    def stop(self) -> None:
        if self._timer:
            self._timer.stop()
        self._scan_cancel.set()
        self.cancel_speed()
        try:
            change = self.detector.finish(time.time())
            if change and self.problem_id:
                self.history.close_problem(self.problem_id, change.end or time.time(), change.kind, change.loss,
                                           change.latency)
            self._flush(everything=True)
        except Exception:
            pass
        self.apps.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _check_network(self, force: bool = False) -> None:
        current = iface.local_network()
        old = self.net
        changed = force or (current is None) != (old is None) or (
            current is not None and old is not None and (current.gateway, current.ip, current.interface)
            != (old.gateway, old.ip, old.interface))
        if not changed:
            return
        self.net = current
        self.network_id = gateway_id(current)
        self.interface = InterfaceMeter(current.interface if current else "")
        self.interface.sample()
        self.network.emit(current)
        if not force and current is not None:
            event = self.history.add_event("network", current.cidr, {
                "ip": current.ip, "gateway": current.gateway, "interface": current.interface,
                "before": old.gateway if old else None})
            self.event.emit(event)
        self._find_router()
        if current is not None and self.settings.scan_every:
            self._scan_requested = True

    def _find_router(self) -> None:
        gateway = self.net.gateway if self.net else None
        meter = RouterMeter()

        def work() -> None:
            found = gateway is not None and meter.find(gateway)
            if found:
                meter.sample()
                self.router_meter = meter
            else:
                self.router_meter = RouterMeter()
            self.router.emit(meter.info if found else None)
        threading.Thread(target=work, name="router-find", daemon=True).start()

    @Slot()
    def tick(self) -> None:
        now = time.time()
        elapsed = max(0.1, min(10.0, now - self._last_tick))
        self._last_tick = now
        self._ticks += 1
        wanted = int(self.settings.interval * 1000)
        if self._timer and self._timer.interval() != wanted:
            self._timer.setInterval(wanted)
        if self._limits_changed:
            self._limits_changed = False
            self.detector.limits = self._limits()

        monotonic = time.monotonic()
        if monotonic - self._last_network >= NETWORK_EVERY:
            self._last_network = monotonic
            self._check_network()

        # 1. ping everything at once
        aims = targets(self.settings, self.net)
        timeout = min(1.0, self.settings.interval * 0.8)
        futures = {name: self.pool.submit(ping.ping, host, timeout) for name, host in aims.items()}
        results: dict[str, Optional[float]] = {}
        for name, future in futures.items():
            try:
                answer = future.result(timeout + 1.5)
                results[name] = answer.rtt if answer.ok else None
            except Exception:
                results[name] = None
        if not self.testing:      # a speed test fills the line on purpose: keep its delays out of the history
            self.aggregator.add(now, results)

        # 2. problems (not while a speed test fills the line on purpose)
        changes, events = [], []
        if not self.testing:
            changes = self.detector.update(now, results)
        for change in changes:
            events += self._record(change)

        # 3. traffic
        rates = self.interface.sample()
        router = self.router_meter.sample() if self.router_meter.control and self._ticks % ROUTER_EVERY == 0 \
            else None
        minute = int(now // 60 * 60)
        bucket = self._traffic.setdefault(minute, [0.0, 0.0, None, None])
        if rates:
            bucket[0] += rates.down * elapsed
            bucket[1] += rates.up * elapsed
        if router:
            span = elapsed * ROUTER_EVERY
            bucket[2] = (bucket[2] or 0.0) + router.down * span
            bucket[3] = (bucket[3] or 0.0) + router.up * span
        apps = self.apps.sample()
        app_minute = self._app_bytes.setdefault(minute, {})
        for app in apps:
            if app.down or app.up:
                totals = app_minute.setdefault(app.name, [0.0, 0.0])
                totals[0] += app.down * elapsed
                totals[1] += app.up * elapsed

        # 4. upkeep
        if monotonic - self._last_flush >= FLUSH_EVERY:
            self._last_flush = monotonic
            self._flush()
        if monotonic - self._last_prune >= PRUNE_EVERY:
            self._last_prune = monotonic
            self.history.prune(self.settings.retention_days)
        self._schedule(monotonic)

        self.snapshot.emit(Snapshot(now, results, rates, router, apps, self.detector.kind, changes, events,
                                    self.testing))

    def _record(self, change: Change) -> list[Event]:
        network = self.network_id or ""
        if change.what == "start":
            self.problem_id = self.history.open_problem(change.start, change.kind, network)
            return []
        if change.what == "update":
            return []
        if self.problem_id:
            self.history.close_problem(self.problem_id, change.end or time.time(), change.kind, change.loss,
                                       change.latency)
        self.problem_id = None
        active = self.history.active_between(network, change.start, change.end or time.time()) if network else []
        event = self.history.add_event("problem", change.kind, {
            "start": change.start, "end": change.end, "loss": change.loss, "latency": change.latency,
            "devices": active}, ts=change.end)
        return [event]

    def _flush(self, everything: bool = False) -> None:
        self.history.add_ping(self.aggregator.take(everything=everything))
        current = int(time.time() // 60 * 60)
        rows, apps = [], []
        for minute in sorted(self._traffic):
            if everything or minute < current:
                down, up, router_down, router_up = self._traffic.pop(minute)
                rows.append(TrafficRow(minute, int(down), int(up),
                                       None if router_down is None else int(router_down),
                                       None if router_up is None else int(router_up)))
        for minute in sorted(self._app_bytes):
            if everything or minute < current:
                totals = self._app_bytes.pop(minute)
                top = sorted(totals.items(), key=lambda item: item[1][0] + item[1][1], reverse=True)[:TOP_APPS]
                apps += [(minute, name, int(down), int(up)) for name, (down, up) in top if down + up >= 1024]
        self.history.add_traffic(rows)
        self.history.add_apps(apps)

    # --- scans and speed tests ------------------------------------------------------------------------------------

    def _schedule(self, monotonic: float) -> None:
        every = self.settings.scan_every * 60
        due = every and monotonic - self._last_scan >= every
        if (self._scan_requested or due) and not self.scanning and self.net is not None:
            auto = not self._scan_requested
            self._scan_requested = False
            self._last_scan = monotonic
            self._start_scan(auto)
        hours = self.settings.speed_every
        speed_due = hours and time.time() - self._last_speed >= hours * 3600 and self.detector.kind is None
        if (self._speed_requested or speed_due) and self._speed is None and self.net is not None:
            auto = not self._speed_requested
            self._speed_requested = False
            self._last_speed = time.time()
            self._start_speed(auto)
        elif self._speed_requested and self.net is None:
            self._speed_requested = False
            self.speed_done.emit(SpeedDone(SpeedResult(ts=time.time(), error="offline")))

    def _start_scan(self, auto: bool) -> None:
        self._scan_cancel = threading.Event()
        cancel, network = self._scan_cancel, self.net

        def work() -> None:
            try:
                result = Scanner().run(lambda step, fraction: self.scan_progress.emit(step, fraction), cancel,
                                       network)
            except Exception:
                result = ScanResult(network, [], time.time(), 0.0, "system", cancelled=True)
            applied = device_book.apply(self.history, result) if not result.cancelled else None
            events = []
            if applied:
                self.network_id = applied.network
                for row in applied.new:
                    events.append(self.history.add_event("new_device", row.label, {
                        "key": row.key, "ip": row.ip, "mac": row.mac, "vendor": row.vendor, "kind": row.kind}))
            self.scan_done.emit(ScanDone(result, applied, events, auto))
        self._scan_thread = threading.Thread(target=work, name="scan", daemon=True)
        self._scan_thread.start()

    def _start_speed(self, auto: bool) -> None:
        test = SpeedTest(seconds=6.0 if auto else 10.0)
        self._speed = test

        def work() -> None:
            try:
                result = test.run(lambda phase, fraction, value: self.speed_progress.emit(phase, fraction, value))
            except Exception as error:
                result = SpeedResult(ts=time.time(), error=str(error))
            events = []
            if not result.error:
                self.history.add_speed(result, auto, self.network_id or "")
                events.append(self.history.add_event("speed", result.server, {
                    "down": result.down, "up": result.up, "ping": result.ping, "auto": auto}))
            self._speed = None
            self.speed_done.emit(SpeedDone(result, auto, events))
        threading.Thread(target=work, name="speedtest", daemon=True).start()


class Monitor(QObject):
    """Owns the collector thread. Create once, call start(), and stop() before quitting."""

    def __init__(self, settings: Settings, history: History) -> None:
        super().__init__()
        self.thread = QThread()
        self.thread.setObjectName("collector")
        self.collector = Collector(settings, history)
        self.collector.moveToThread(self.thread)
        self.thread.started.connect(self.collector.start)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        if self.thread.isRunning():
            # Blocking: the last minute of history is written before the thread ends.
            QMetaObject.invokeMethod(self.collector, "stop", Qt.BlockingQueuedConnection)
            self.thread.quit()
            self.thread.wait(5000)

"""What the window keeps between snapshots: the last minutes of pings and traffic, the network, the router, the
devices of the current network and the state of scans and speed tests.

Lives on the UI thread and is fed from the collector's signals. Pages read it when they repaint, so a page that
is not visible costs nothing.
"""

from __future__ import annotations

from collections import deque
from typing import Optional

from PySide6.QtCore import QObject, Signal

from ..engine.history import DeviceRow, History
from ..engine.quality import LiveQuality, Stats, score
from ..monitor import ScanDone, Snapshot, SpeedDone
from ..net.iface import NetInfo
from ..net.speed import SpeedResult
from ..net.traffic import AppTraffic, RouterInfo
from ..settings import Settings

LIVE_POINTS = 600          # ten minutes at one point per second, twenty at two


class LiveState(QObject):
    updated = Signal()                 # every snapshot
    network_changed = Signal()
    devices_changed = Signal()
    scan_changed = Signal()
    speed_changed = Signal()
    events_changed = Signal()

    def __init__(self, settings: Settings, history: History) -> None:
        super().__init__()
        self.settings = settings
        self.history = history
        self.snapshot: Optional[Snapshot] = None
        self.quality = LiveQuality(LIVE_POINTS)
        self.times: deque = deque(maxlen=LIVE_POINTS)
        self.down: deque = deque(maxlen=LIVE_POINTS)
        self.up: deque = deque(maxlen=LIVE_POINTS)
        self.router_times: deque = deque(maxlen=LIVE_POINTS)
        self.router_down: deque = deque(maxlen=LIVE_POINTS)
        self.router_up: deque = deque(maxlen=LIVE_POINTS)
        self.apps: list[AppTraffic] = []
        self.net: Optional[NetInfo] = None
        self.router: Optional[RouterInfo] = None
        self.network_id: Optional[str] = None
        self.devices: list[DeviceRow] = []
        self.online: set[str] = set()
        self.last_scan: Optional[float] = None
        self.scan_method = ""
        self.scanning = False
        self.scan_step = ""
        self.scan_fraction = 0.0
        self.testing = False
        self.speed_phase = ""
        self.speed_fraction = 0.0
        self.speed_value: Optional[float] = None
        self.speed_partial: dict[str, Optional[float]] = {}
        self.last_speed: Optional[SpeedResult] = None
        rows = history.speed_rows(limit=1)
        if rows:
            row = rows[0]
            self.last_speed = SpeedResult(row.ts, row.down, row.up, row.ping, row.jitter, row.loaded, row.server)

    # --- feeding ---------------------------------------------------------------------------------------------

    def add(self, snap: Snapshot) -> None:
        self.snapshot = snap
        self.quality.add(snap.ts, snap.results, loaded=snap.testing)
        if snap.rates:
            self.times.append(snap.ts)
            self.down.append(snap.rates.down)
            self.up.append(snap.rates.up)
        if snap.router:
            self.router_times.append(snap.ts)
            self.router_down.append(snap.router.down)
            self.router_up.append(snap.router.up)
        if snap.apps or not self.apps:
            self.apps = snap.apps
        self.updated.emit()
        if snap.events or snap.changes:
            self.events_changed.emit()

    def set_network(self, net: Optional[NetInfo], network_id: Optional[str] = None) -> None:
        self.net = net
        if network_id is not None or net is None:
            self.network_id = network_id
            self.load_devices()
        self.network_changed.emit()

    def set_router(self, info: Optional[RouterInfo]) -> None:
        self.router = info
        self.router_times.clear()
        self.router_down.clear()
        self.router_up.clear()
        self.network_changed.emit()

    def scan_progress(self, step: str, fraction: float) -> None:
        self.scanning = True
        self.scan_step, self.scan_fraction = step, fraction
        self.scan_changed.emit()

    def scan_started(self) -> None:
        self.scanning = True
        self.scan_step, self.scan_fraction = "probe", 0.0
        self.scan_changed.emit()

    def scan_finished(self, done: ScanDone) -> None:
        self.scanning = False
        if done.applied:
            self.network_id = done.applied.network
            self.online = set(done.applied.online)
            self.last_scan = done.result.started + done.result.took
            self.scan_method = done.result.method
            self.load_devices()
        self.scan_changed.emit()
        if done.events:
            self.events_changed.emit()

    def speed_started(self) -> None:
        self.testing = True
        self.speed_phase, self.speed_fraction, self.speed_value = "connect", 0.0, None
        self.speed_partial = {}
        self.speed_changed.emit()

    def speed_progress(self, phase: str, fraction: float, value) -> None:
        self.testing = phase != "done"
        if phase != self.speed_phase and self.speed_phase in ("download", "upload", "latency"):
            self.speed_partial[self.speed_phase] = self.speed_value
        self.speed_phase, self.speed_fraction, self.speed_value = phase, fraction, value
        self.speed_changed.emit()

    def speed_finished(self, done: SpeedDone) -> None:
        self.testing = False
        self.speed_phase = "done"
        if not done.result.error:
            self.last_speed = done.result
        self.speed_result = done.result
        self.speed_changed.emit()
        if done.events:
            self.events_changed.emit()

    # --- devices ---------------------------------------------------------------------------------------------

    def load_devices(self) -> None:
        self.devices = self.history.devices(self.network_id) if self.network_id else []
        self.devices_changed.emit()

    def device(self, key: str) -> Optional[DeviceRow]:
        return next((d for d in self.devices if d.key == key), None)

    def is_online(self, row: DeviceRow) -> bool:
        return row.key in self.online if self.last_scan else False

    def label_of(self, key: str) -> str:
        row = self.device(key)
        return row.label if row else key

    # --- reading ---------------------------------------------------------------------------------------------

    def stats(self, target: str, seconds: float = 60.0) -> Stats:
        return self.quality.stats(target, seconds)

    def score(self) -> Optional[int]:
        from ..engine.quality import Limits
        limits = Limits(loss=float(self.settings.loss_limit), latency=float(self.settings.latency_limit))
        return score(self.stats("gateway"), self.stats("internet"), limits)

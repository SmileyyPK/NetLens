"""Overview: is the internet fine right now, how fast are the router and the internet answering, what flows through
this computer and the whole home, the devices, the last speed test, DNS, and the latest events."""

from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from .. import fmt, theme
from ..i18n import t
from ..net import iface
from .base import Dot, GlassPanel, Page, button, label
from .charts import LineChart, ScoreRing, Series
from .icons import IconLabel
from .state import LiveState
from .texts import describe_event, event_color, kind_name, status

WINDOW = 300.0             # seconds shown in the live cards


class Card(GlassPanel):
    def __init__(self, title: str, color: str, icon: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, radius=18, glow=color, glow_at=(0.0, 0.0), glow_alpha=34)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(IconLabel(icon, color, 15))
        head.addWidget(label(title.upper(), 11, theme.MUTED, QFont.DemiBold))
        head.addStretch(1)
        self.badge = label("", 11, theme.DIM, mono=True)
        head.addWidget(self.badge)
        layout.addLayout(head)
        self.value = label("–", 26, theme.TEXT, QFont.Bold, mono=True)
        layout.addWidget(self.value)
        self.sub = label("", 12, theme.MUTED)
        layout.addWidget(self.sub)
        self.chart = LineChart(height=56)
        layout.addWidget(self.chart)
        self.body = layout


class OverviewPage(Page):
    open_section = Signal(str)
    scan_now = Signal()
    speed_now = Signal()

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("overview.title"), "", parent=parent)
        self.live = live
        root = self.layout_

        # --- status ------------------------------------------------------------------------------------------
        self.hero = GlassPanel(radius=22, glow=theme.GOOD, glow_at=(0.05, 0.5), glow_alpha=50)
        hero = QHBoxLayout(self.hero)
        hero.setContentsMargins(22, 16, 22, 16)
        hero.setSpacing(22)
        self.ring = ScoreRing()
        hero.addWidget(self.ring)
        words = QVBoxLayout()
        words.setSpacing(4)
        self.headline = label("", 24, theme.TEXT, QFont.Bold)
        self.explain = label("", 13, theme.MUTED, wrap=True)
        self.facts = label("", 13, theme.TEXT, mono=True)
        words.addStretch(1)
        words.addWidget(self.headline)
        words.addWidget(self.explain)
        words.addSpacing(4)
        words.addWidget(self.facts)
        words.addStretch(1)
        hero.addLayout(words, 1)
        side = QVBoxLayout()
        side.setSpacing(8)
        side.addStretch(1)
        side.addWidget(button(t("overview.timeline"), lambda: self.open_section.emit("timeline"), primary=False))
        side.addWidget(button(t("overview.diagnose"), lambda: self.open_section.emit("diagnostics"), primary=False))
        side.addStretch(1)
        hero.addLayout(side)
        root.addWidget(self.hero)

        # --- live cards ---------------------------------------------------------------------------------------
        grid = QGridLayout()
        grid.setSpacing(12)
        self.router_card = Card(t("overview.router"), theme.GATEWAY, "router")
        self.internet_card = Card(t("overview.internet"), theme.INTERNET, "internet")
        self.loss_card = Card(t("overview.loss"), theme.PROBLEM["loss"], "diagnostics")
        self.traffic_card = Card(t("overview.traffic"), theme.DOWN, "traffic")
        for index, card in enumerate((self.router_card, self.internet_card, self.loss_card, self.traffic_card)):
            grid.addWidget(card, 0, index)
        self.loss_card.chart.value_format = lambda v: f"{v:.0f}%"
        root.addLayout(grid)

        # --- devices, speed, network ---------------------------------------------------------------------------
        row = QHBoxLayout()
        row.setSpacing(12)
        self.devices_panel = self._devices_panel()
        self.speed_panel = self._speed_panel()
        self.network_panel = self._network_panel()
        row.addWidget(self.devices_panel, 1)
        row.addWidget(self.speed_panel, 1)
        row.addWidget(self.network_panel, 1)
        root.addLayout(row)

        # --- events ------------------------------------------------------------------------------------------
        events = GlassPanel(radius=18)
        events_layout = QVBoxLayout(events)
        events_layout.setContentsMargins(20, 14, 20, 14)
        events_layout.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(label(t("overview.events"), 15, theme.TEXT, QFont.DemiBold))
        head.addStretch(1)
        head.addWidget(button(t("overview.all_events"), lambda: self.open_section.emit("timeline"), primary=False,
                              height=28, size=12))
        events_layout.addLayout(head)
        self.events_box = QVBoxLayout()
        self.events_box.setSpacing(2)
        events_layout.addLayout(self.events_box)
        root.addWidget(events)
        root.addStretch(1)

        live.updated.connect(self.refresh)
        live.network_changed.connect(self.refresh_network)
        live.devices_changed.connect(self.refresh_devices)
        live.scan_changed.connect(self.refresh_devices)
        live.speed_changed.connect(self.refresh_speed)
        live.events_changed.connect(self.refresh_events)
        self._clock = QTimer(self)
        self._clock.timeout.connect(self.refresh_devices)
        self._clock.start(30_000)
        self.refresh_network()
        self.refresh_devices()
        self.refresh_speed()
        self.refresh_events()

    # --- panels -------------------------------------------------------------------------------------------------

    def _panel(self, title: str, icon: str, color: str) -> tuple[GlassPanel, QVBoxLayout]:
        panel = GlassPanel(radius=18, glow=color, glow_at=(1.0, 0.0), glow_alpha=30)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(IconLabel(icon, color, 15))
        head.addWidget(label(title.upper(), 11, theme.MUTED, QFont.DemiBold))
        head.addStretch(1)
        layout.addLayout(head)
        return panel, layout

    def _devices_panel(self) -> GlassPanel:
        panel, layout = self._panel(t("overview.devices"), "devices", theme.KIND["phone"])
        self.devices_value = label("–", 26, theme.TEXT, QFont.Bold, mono=True)
        self.devices_sub = label("", 12, theme.MUTED, wrap=True)
        self.devices_kinds = label("", 12, theme.TEXT, wrap=True)
        layout.addWidget(self.devices_value)
        layout.addWidget(self.devices_sub)
        layout.addWidget(self.devices_kinds)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.scan_button = button(t("overview.scan"), self.scan_now.emit, primary=True, height=32)
        buttons.addWidget(self.scan_button)
        buttons.addWidget(button(t("overview.open_devices"), lambda: self.open_section.emit("devices"),
                                 primary=False, height=32))
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return panel

    def _speed_panel(self) -> GlassPanel:
        panel, layout = self._panel(t("overview.speed"), "speed", theme.DOWN)
        numbers = QHBoxLayout()
        numbers.setSpacing(18)
        self.speed_down = label("–", 26, theme.DOWN, QFont.Bold, mono=True)
        self.speed_up = label("–", 26, theme.UP, QFont.Bold, mono=True)
        for widget, caption in ((self.speed_down, t("speed.download")), (self.speed_up, t("speed.upload"))):
            column = QVBoxLayout()
            column.setSpacing(0)
            column.addWidget(widget)
            column.addWidget(label(caption + " · Mb/s", 11, theme.DIM))
            numbers.addLayout(column)
        numbers.addStretch(1)
        layout.addLayout(numbers)
        self.speed_sub = label("", 12, theme.MUTED, wrap=True)
        layout.addWidget(self.speed_sub)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        self.speed_button = button(t("overview.run_speed"), self.speed_now.emit, primary=True, height=32)
        buttons.addWidget(self.speed_button)
        buttons.addWidget(button(t("overview.open_speed"), lambda: self.open_section.emit("speed"), primary=False,
                                 height=32))
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return panel

    def _network_panel(self) -> GlassPanel:
        panel, layout = self._panel(t("overview.network"), "map", theme.BACKUP)
        self.network_rows = label("", 12, theme.TEXT, wrap=True)
        self.network_rows.setTextFormat(Qt.RichText)
        layout.addWidget(self.network_rows)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addWidget(button(t("overview.open_map"), lambda: self.open_section.emit("map"), primary=False,
                                 height=32))
        buttons.addWidget(button(t("overview.test_dns"), lambda: self.open_section.emit("diagnostics"),
                                 primary=False, height=32))
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return panel

    # --- refresh ------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        if not self.isVisible():
            return
        live = self.live
        snap = live.snapshot
        now = snap.ts if snap else time.time()
        gateway, internet = live.stats("gateway"), live.stats("internet")
        backup = live.stats("backup")
        score = live.score()
        kind = snap.problem if snap else None
        if live.net is None:
            kind = "offline"
        headline, color = status(kind, score)
        self.headline.setText(headline)
        self.hero.set_glow(color)
        self.ring.set_value(score if live.net else None, t("overview.score"))
        if kind == "offline":
            self.explain.setText(t("overview.explain.offline"))
        elif kind:
            self.explain.setText(t(f"overview.explain.{kind}"))
        elif snap and snap.testing:
            self.explain.setText(t("overview.explain.testing"))
        elif score is not None and score < 80:
            self.explain.setText(t(f"overview.explain.{self._cause(gateway, internet)}"))
        else:
            self.explain.setText(t("overview.explain.ok", target=live.settings.target))
        self.facts.setText(t("overview.facts", router=fmt.ms(gateway.avg), internet=fmt.ms(internet.avg),
                             jitter=fmt.ms(internet.jitter), loss=f"{internet.loss:.0f}%"))

        start = now - WINDOW
        times, values = live.quality.series("gateway", WINDOW, now)
        self.router_card.value.setText(fmt.ms(gateway.last if gateway.last is not None else gateway.avg))
        self.router_card.sub.setText(t("overview.router_sub", avg=fmt.ms(gateway.avg), loss=f"{gateway.loss:.0f}%"))
        self.router_card.badge.setText(live.net.gateway if live.net and live.net.gateway else "")
        self.router_card.chart.set_data([Series(values, theme.GATEWAY, fill=True)], times, None, start, now)
        self.router_card.chart.value_format = lambda v: f"{v:.0f} ms"

        times, values = live.quality.series("internet", WINDOW, now)
        btimes, bvalues = live.quality.series("backup", WINDOW, now)
        self.internet_card.value.setText(fmt.ms(internet.last if internet.last is not None else internet.avg))
        self.internet_card.sub.setText(t("overview.internet_sub", jitter=fmt.ms(internet.jitter),
                                         backup=fmt.ms(backup.avg)))
        self.internet_card.badge.setText(live.settings.target)
        self.internet_card.chart.set_data([Series(values, theme.INTERNET, fill=True)], times, None, start, now)

        loss_times, loss_values = self._loss_series(now)
        lost = sum(1 for _ts, rtt in live.quality.samples["internet"] if rtt is None and _ts >= start)
        self.loss_card.value.setText(f"{live.stats('internet', WINDOW).loss:.1f}%")
        self.loss_card.sub.setText(t("overview.loss_sub", lost=lost, minutes=int(WINDOW // 60)))
        self.loss_card.chart.set_data([Series(loss_values, theme.PROBLEM["loss"], fill=True)], loss_times, None,
                                      start, now)

        down = live.down[-1] if live.down else None
        up = live.up[-1] if live.up else None
        self.traffic_card.value.setText(f"↓ {fmt.rate(down)}")
        home = ""
        if live.router_down:
            home = " · " + t("overview.home", down=fmt.rate(live.router_down[-1]), up=fmt.rate(live.router_up[-1]))
        self.traffic_card.sub.setText(f"↑ {fmt.rate(up)}{home}")
        times = [ts for ts in live.times if ts >= start]
        count = len(times)
        self.traffic_card.chart.set_data([Series(list(live.down)[-count:] if count else [], theme.DOWN, fill=True),
                                          Series(list(live.up)[-count:] if count else [], theme.UP)],
                                         times, None, start, now)
        self.traffic_card.badge.setText(live.net.interface if live.net else "")

    def _loss_series(self, now: float) -> tuple[list[float], list[float]]:
        """Packet loss in % per 20-second step over the window."""
        step = 20.0
        buckets: dict[int, list[int]] = {}
        for ts, rtt in self.live.quality.samples["internet"]:
            if ts >= now - WINDOW:
                bucket = buckets.setdefault(int(ts // step), [0, 0])
                bucket[0] += 1
                bucket[1] += rtt is None
        keys = sorted(buckets)
        return [k * step + step / 2 for k in keys], [buckets[k][1] / buckets[k][0] * 100 for k in keys]

    def refresh_network(self) -> None:
        live = self.live
        net = live.net
        if net is None:
            self.set_subtitle(t("overview.subtitle_offline"))
            self.network_rows.setText(t("overview.offline_rows"))
            return
        kind = t("overview.wifi") if net.wifi else t("overview.wired")
        self.set_subtitle(t("overview.subtitle", kind=kind, interface=net.interface, ip=net.ip, prefix=net.prefix,
                            gateway=net.gateway or "–"))
        rows = []

        def row(name: str, value: str) -> None:
            rows.append(f"<tr><td style='color:{theme.DIM}; padding-right:14px'>{name}</td>"
                        f"<td style='font-family:\"{theme.FONT_MONO}\"'>{value}</td></tr>")
        row(t("overview.net.address"), f"{net.ip}/{net.prefix}")
        row(t("overview.net.gateway"), net.gateway or "–")
        if live.router:
            row(t("overview.net.router"), " ".join(x for x in (live.router.maker.split(" ")[0] if live.router.maker
                                                                 else "", live.router.model) if x) or "–")
            if live.router.external_ip:
                row(t("overview.net.wan"), live.router.external_ip)
        row(t("overview.net.dns"), ", ".join(iface.dns_servers()[:3]) or "–")
        if live.last_speed and live.last_speed.ip:
            row(t("overview.net.public"), live.last_speed.ip)
        if net.mac:
            row(t("overview.net.mac"), net.mac + (" " + t("overview.private") if _private(net.mac) else ""))
        self.network_rows.setText(f"<table cellspacing='0' cellpadding='2'>{''.join(rows)}</table>")

    def refresh_devices(self) -> None:
        live = self.live
        if live.scanning:
            self.scan_button.setEnabled(False)
            self.scan_button.setText(t("overview.scanning", percent=f"{live.scan_fraction * 100:.0f}"))
        else:
            self.scan_button.setEnabled(live.net is not None)
            self.scan_button.setText(t("overview.scan"))
        if not live.last_scan:
            known = len(live.devices)
            self.devices_value.setText(str(known) if known else "–")
            self.devices_sub.setText(t("overview.devices_known", count=known) if known else t("overview.not_scanned"))
            self.devices_kinds.setText("")
            return
        online = [d for d in live.devices if d.key in live.online]
        self.devices_value.setText(str(len(online)))
        new = [d for d in live.devices if d.first_seen >= time.time() - 86400 and d.first_seen > _first(live)]
        sub = t("overview.devices_sub", online=len(online), known=len(live.devices),
                ago=fmt.duration(time.time() - live.last_scan))
        if new:
            sub += " · " + t("overview.devices_new", count=len(new))
        self.devices_sub.setText(sub)
        kinds: dict[str, int] = {}
        for device in online:
            kinds[device.kind] = kinds.get(device.kind, 0) + 1
        parts = [f"<span style='color:{theme.KIND.get(k, theme.DIM)}'>●</span> {kind_name(k)} {n}"
                 for k, n in sorted(kinds.items(), key=lambda item: -item[1])]
        self.devices_kinds.setTextFormat(Qt.RichText)
        self.devices_kinds.setText("&nbsp;&nbsp; ".join(parts))

    def refresh_speed(self) -> None:
        live = self.live
        if live.testing:
            self.speed_button.setEnabled(False)
            self.speed_button.setText(t(f"speed.phase.{live.speed_phase}") if live.speed_phase else t("speed.running"))
            if live.speed_phase in ("download", "upload") and live.speed_value:
                target = self.speed_down if live.speed_phase == "download" else self.speed_up
                target.setText(fmt.mbps(live.speed_value))
            return
        self.speed_button.setEnabled(live.net is not None)
        self.speed_button.setText(t("overview.run_speed"))
        result = live.last_speed
        if result is None:
            self.speed_down.setText("–")
            self.speed_up.setText("–")
            self.speed_sub.setText(t("overview.no_speed"))
            return
        self.speed_down.setText(fmt.mbps(result.down))
        self.speed_up.setText(fmt.mbps(result.up))
        self.speed_sub.setText(t("overview.speed_sub", ping=fmt.ms(result.ping), when=fmt.date_time(result.ts),
                                 server=result.server or "Cloudflare"))

    def refresh_events(self) -> None:
        while self.events_box.count():
            item = self.events_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        events = self.live.history.events(limit=6)
        if not events:
            self.events_box.addWidget(label(t("overview.no_events"), 13, theme.DIM, wrap=True))
            return
        for event in events:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 3, 0, 3)
            row.setSpacing(10)
            row.addWidget(Dot(event_color(event)))
            row.addWidget(label(fmt.date_time(event.ts), 12, theme.DIM, mono=True))
            text = label(describe_event(event, self.live.label_of), 13, theme.TEXT)
            text.setWordWrap(True)
            row.addWidget(text, 1)
            self.events_box.addWidget(line)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
        self.refresh_network()

    def _cause(self, gateway, internet) -> str:
        """What lowers the score most right now (same weights as quality.score)."""
        limit = self.live.settings.latency_limit
        penalties = {
            "slow": min(40.0, max(0.0, (internet.avg or 0) - 20) * 40 / max(1.0, limit - 20)),
            "jitter": min(20.0, (internet.jitter or 0.0) * 0.6),
            "lossy": min(50.0, internet.loss * 5) + (min(20.0, gateway.loss * 2) if gateway.sent else 0.0),
        }
        return max(penalties, key=penalties.get)


def _private(mac: str) -> bool:
    from ..net.oui import is_random
    return is_random(mac)


def _first(live: LiveState) -> float:
    """When this network was first scanned: devices seen then are not "new"."""
    return min((d.first_seen for d in live.devices), default=0.0)

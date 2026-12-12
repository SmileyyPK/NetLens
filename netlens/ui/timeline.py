"""Network Timeline: when the internet had problems and which devices were online at the time.

One time axis for everything: the delay to the router and the internet with problem periods shaded, packet loss
per minute, the traffic of the home (or this computer), and one lane per device that is lit while the device was
on the network. Hover the chart for that moment's devices and busiest programs. Below, every problem with its
duration, how bad it got, the devices that were online and what this computer was downloading.
"""

from __future__ import annotations

import csv
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from .. import fmt, theme
from ..engine.history import Problem
from ..i18n import t
from .base import Dot, GlassPanel, Page, Segmented, button, label
from .charts import Band, Bars, Lane, Lanes, LineChart, Series
from .state import LiveState
from .texts import describe_event, event_color, problem_details, problem_name

RANGES = {"1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400}
MARGINS = (52, 8, 10, 4)             # the same plot area for every strip, so they line up
MAX_LANES = 14


class TimelinePage(Page):
    exported = Signal(str)
    open_device = Signal(str)

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("timeline.title"), t("timeline.subtitle"), parent=parent)
        self.live = live
        self.range = Segmented([(key, t(f"timeline.range.{key}")) for key in RANGES], "24h")
        self.range.changed.connect(lambda _v: self.refresh())
        self.actions.addWidget(self.range)
        self.actions.addWidget(button(t("timeline.export"), self.export, primary=False))

        self.summary = GlassPanel(radius=18, glow=theme.GOOD, glow_at=(0.0, 0.5), glow_alpha=36)
        summary = QHBoxLayout(self.summary)
        summary.setContentsMargins(20, 14, 20, 14)
        summary.setSpacing(28)
        self.figures: dict[str, tuple] = {}
        for key in ("uptime", "problems", "down", "delay", "loss"):
            column = QVBoxLayout()
            column.setSpacing(0)
            value = label("–", 22, theme.TEXT, QFont.Bold, mono=True)
            caption = label(t(f"timeline.fig.{key}"), 11, theme.DIM)
            column.addWidget(value)
            column.addWidget(caption)
            summary.addLayout(column)
            self.figures[key] = (value, caption)
        summary.addStretch(1)
        self.layout_.addWidget(self.summary)

        panel = GlassPanel(radius=18)
        box = QVBoxLayout(panel)
        box.setContentsMargins(12, 12, 12, 12)
        box.setSpacing(4)
        self.legend = label("", 12, theme.MUTED)
        self.legend.setTextFormat(Qt.RichText)
        box.addWidget(self.legend)
        self.chart = LineChart(axis=True, height=240)
        self.chart.margins = (MARGINS[0], 10, MARGINS[2], 24)
        self.chart.value_format = lambda v: f"{v:.0f} ms"
        self.chart.tooltip = self._tooltip
        box.addWidget(self.chart)
        box.addWidget(label(t("timeline.loss"), 11, theme.DIM))
        self.loss = Bars(34)
        self.loss.color_for = lambda v: theme.PROBLEM["loss"] if v < 50 else theme.RED
        box.addWidget(self.loss)
        self.traffic_title = label(t("timeline.traffic"), 11, theme.DIM)
        box.addWidget(self.traffic_title)
        self.traffic = LineChart(height=56)
        self.traffic.margins = (MARGINS[0], 4, MARGINS[2], 2)
        box.addWidget(self.traffic)
        box.addSpacing(6)
        head = QHBoxLayout()
        head.addWidget(label(t("timeline.devices"), 13, theme.TEXT, QFont.DemiBold))
        head.addStretch(1)
        self.lanes_note = label("", 11, theme.DIM)
        head.addWidget(self.lanes_note)
        box.addLayout(head)
        self.lanes = Lanes()
        self.lanes.binary = True
        self.lanes.value_format = lambda v: t("timeline.online") if v else t("timeline.offline")
        box.addWidget(self.lanes)
        self.layout_.addWidget(panel)

        problems = GlassPanel(radius=18)
        pbox = QVBoxLayout(problems)
        pbox.setContentsMargins(20, 14, 20, 14)
        pbox.setSpacing(6)
        pbox.addWidget(label(t("timeline.problems"), 15, theme.TEXT, QFont.DemiBold))
        self.problem_list = QVBoxLayout()
        self.problem_list.setSpacing(8)
        pbox.addLayout(self.problem_list)
        self.layout_.addWidget(problems)

        events = GlassPanel(radius=18)
        ebox = QVBoxLayout(events)
        ebox.setContentsMargins(20, 14, 20, 14)
        ebox.setSpacing(4)
        ebox.addWidget(label(t("timeline.events"), 15, theme.TEXT, QFont.DemiBold))
        self.event_list = QVBoxLayout()
        self.event_list.setSpacing(2)
        ebox.addLayout(self.event_list)
        self.layout_.addWidget(events)
        self.layout_.addStretch(1)

        self._presence: list[tuple[float, list[str]]] = []
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(60_000)
        live.events_changed.connect(self.refresh)
        live.scan_changed.connect(self.refresh)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    # --- data -------------------------------------------------------------------------------------------------

    def period(self) -> tuple[float, float]:
        end = time.time()
        return end - RANGES[self.range.value()], end

    def refresh(self) -> None:
        if not self.isVisible():
            return
        live = self.live
        start, end = self.period()
        history = live.history
        bucket = 60 if end - start <= 6 * 3600 else (300 if end - start <= 86400 else 1800)
        rows = history.ping_rows(start, end)
        series: dict[str, dict[int, list]] = {}
        loss: dict[int, list[int]] = {}
        for row in rows:
            key = int(row.ts // bucket * bucket)
            item = series.setdefault(row.target, {}).setdefault(key, [0.0, 0])
            if row.avg is not None:
                item[0] += row.avg * (row.sent - row.lost)
                item[1] += row.sent - row.lost
            if row.target == "internet":
                lost = loss.setdefault(key, [0, 0])
                lost[0] += row.sent
                lost[1] += row.lost
        keys = sorted({k for target in series.values() for k in target})
        times = [k + bucket / 2 for k in keys]

        def line(target: str) -> list[Optional[float]]:
            values = series.get(target, {})
            return [values[k][0] / values[k][1] if k in values and values[k][1] else None for k in keys]
        problems = history.problems(start, end)
        bands = [Band(p.start, p.end or end, theme.PROBLEM.get(p.kind, theme.RED)) for p in problems]
        self.chart.set_data([Series(line("gateway"), theme.GATEWAY, width=1.6, label=t("timeline.router")),
                             Series(line("backup"), theme.BACKUP, width=1.4, label=t("timeline.backup"),
                                    dashed=True),
                             Series(line("internet"), theme.INTERNET, fill=True, label=t("timeline.internet"))],
                            times, None, start, end, bands=bands)
        loss_keys = sorted(loss)
        self.loss.set_data([k + bucket / 2 for k in loss_keys],
                           [loss[k][1] / loss[k][0] * 100 if loss[k][0] else 0 for k in loss_keys], start, end,
                           100, MARGINS[0], MARGINS[2])

        traffic = history.traffic_rows(start, end)
        tbuckets: dict[int, list[float]] = {}
        home = any(r.router_down is not None for r in traffic)
        for row in traffic:
            key = int(row.ts // bucket * bucket)
            item = tbuckets.setdefault(key, [0.0, 0.0])
            item[0] += (row.router_down if home and row.router_down is not None else row.down)
            item[1] += (row.router_up if home and row.router_up is not None else row.up)
        tkeys = sorted(tbuckets)
        self.traffic_title.setText(t("timeline.traffic_home") if home else t("timeline.traffic"))
        self.traffic.set_data([Series([tbuckets[k][0] / bucket for k in tkeys], theme.DOWN, fill=True),
                               Series([tbuckets[k][1] / bucket for k in tkeys], theme.UP, width=1.4)],
                              [k + bucket / 2 for k in tkeys], None, start, end, bands=bands)
        self.legend.setText("&nbsp;&nbsp;&nbsp;".join([
            f"<span style='color:{theme.GATEWAY}'>━</span> {t('timeline.router')}",
            f"<span style='color:{theme.INTERNET}'>━</span> {t('timeline.internet')} ({live.settings.target})",
            f"<span style='color:{theme.BACKUP}'>┅</span> {t('timeline.backup')}",
            *[f"<span style='color:{theme.PROBLEM[k]}'>■</span> {problem_name(k)}" for k in theme.PROBLEM]]))

        self._lanes(start, end, bands)
        self._summary(rows, problems, start, end)
        self._problems(problems)
        self._events(start, end)

    def _lanes(self, start: float, end: float, bands: list[Band]) -> None:
        live = self.live
        network = live.network_id
        self._presence = live.history.presence(network, start - 1800, end) if network else []
        steps = 120
        width = (end - start) / steps
        times = [start + (i + 0.5) * width for i in range(steps)]
        gap = max(900.0, live.settings.scan_every * 60 * 2.5)
        online: dict[str, list[float]] = {}
        rows = self._presence
        for index, (ts, keys) in enumerate(rows):
            until = rows[index + 1][0] if index + 1 < len(rows) else min(end, ts + live.settings.scan_every * 60
                                                                       or ts + 300)
            if until - ts > gap:
                until = ts + gap / 2.5
            first = int((max(ts, start) - start) // width)
            last = int((min(until, end) - start) // width)
            for key in keys:
                lane = online.setdefault(key, [0.0] * steps)
                for i in range(max(0, first), min(steps, last + 1)):
                    lane[i] = 1.0
        ranked = sorted(online.items(), key=lambda item: -sum(item[1]))
        lanes = []
        for key, values in ranked[:MAX_LANES]:
            row = live.device(key)
            if row is None:
                continue
            lanes.append(Lane(row.label, theme.KIND.get(row.kind, theme.DIM), values))
        self.lanes.bands = bands
        self.lanes.set_data(lanes, times, start, end)
        hidden = len(ranked) - len(lanes)
        if not rows:
            self.lanes_note.setText(t("timeline.no_scans"))
        else:
            self.lanes_note.setText(t("timeline.lanes_more", count=hidden) if hidden > 0 else
                                    t("timeline.lanes_note", count=len(rows)))

    def _summary(self, rows, problems: list[Problem], start: float, end: float) -> None:
        internet = [r for r in rows if r.target == "internet"]
        sent = sum(r.sent for r in internet)
        lost = sum(r.lost for r in internet)
        watched = len({r.ts for r in internet}) * 60
        down = sum(min(p.end or end, end) - max(p.start, start) for p in problems if p.kind in ("outage", "lan"))
        delays = [(r.avg, r.sent - r.lost) for r in internet if r.avg is not None]
        weight = sum(w for _a, w in delays)
        figures = self.figures
        if not watched:
            for value, _caption in figures.values():
                value.setText("–")
            self.summary.set_glow(theme.DIM)
            return
        uptime = max(0.0, 100.0 * (1 - down / watched))
        figures["uptime"][0].setText(f"{uptime:.2f}%" if uptime < 100 else "100%")
        figures["problems"][0].setText(str(len(problems)))
        figures["down"][0].setText(fmt.duration(down) if down else "0s")
        figures["delay"][0].setText(fmt.ms(sum(a * w for a, w in delays) / weight) if weight else "–")
        figures["loss"][0].setText(f"{lost / sent * 100:.2f}%" if sent else "–")
        figures["uptime"][1].setText(t("timeline.fig.uptime_of", watched=fmt.duration(watched)))
        bad = down > 0 or len(problems) > 3
        self.summary.set_glow(theme.RED if bad else (theme.WARN if problems else theme.GOOD))

    def _clear(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _problems(self, problems: list[Problem]) -> None:
        self._clear(self.problem_list)
        if not problems:
            self.problem_list.addWidget(label(t("timeline.no_problems"), 13, theme.DIM, wrap=True))
            return
        live = self.live
        for problem in reversed(problems[-30:]):
            end = problem.end or time.time()
            box = QWidget()
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 4, 0, 4)
            row.setSpacing(12)
            row.addWidget(Dot(theme.PROBLEM.get(problem.kind, theme.RED), 10), 0, Qt.AlignTop)
            words = QVBoxLayout()
            words.setSpacing(2)
            title = t("timeline.problem_line", what=problem_name(problem.kind), start=fmt.date_time(problem.start),
                      end=fmt.clock(end) if problem.end else t("timeline.now"),
                      duration=fmt.duration(max(1, end - problem.start)))
            words.addWidget(label(title, 13, theme.TEXT, QFont.DemiBold))
            details = problem_details(problem.loss, problem.latency)
            if details:
                words.addWidget(label(details, 12, theme.MUTED))
            keys = live.history.active_between(live.network_id, problem.start, end) if live.network_id else []
            if keys:
                names = [live.label_of(k) for k in keys]
                shown = ", ".join(names[:8]) + (f" +{len(names) - 8}" if len(names) > 8 else "")
                words.addWidget(label(t("timeline.problem_devices", count=len(keys), names=shown), 12, theme.TEXT,
                                      wrap=True))
            else:
                words.addWidget(label(t("timeline.problem_no_devices"), 12, theme.DIM, wrap=True))
            apps = live.history.top_apps(problem.start - 60, end + 60, 3)
            if apps:
                text = ", ".join(f"{name} ↓ {fmt.size(down)}" for name, down, _up in apps)
                words.addWidget(label(t("timeline.problem_apps", apps=text), 12, theme.MUTED, wrap=True))
            row.addLayout(words, 1)
            self.problem_list.addWidget(box)

    def _events(self, start: float, end: float) -> None:
        self._clear(self.event_list)
        events = self.live.history.events(limit=40, kinds=("new_device", "network", "speed"), start=start, end=end)
        if not events:
            self.event_list.addWidget(label(t("timeline.no_events"), 13, theme.DIM))
            return
        for event in events:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 2, 0, 2)
            row.setSpacing(10)
            row.addWidget(Dot(event_color(event)))
            row.addWidget(label(fmt.date_time(event.ts), 12, theme.DIM, mono=True))
            row.addWidget(label(describe_event(event, self.live.label_of), 13, theme.TEXT, wrap=True), 1)
            self.event_list.addWidget(line)

    def _tooltip(self, ts: float, index: int) -> list[tuple[str, str]]:
        """Extra lines in the hover box: a problem at that time, devices online, busiest programs."""
        live = self.live
        rows: list[tuple[str, str]] = []
        for problem in live.history.problems(ts - 30, ts + 30):
            rows.append((theme.PROBLEM.get(problem.kind, theme.RED), problem_name(problem.kind)))
        keys: list[str] = []
        for scan_ts, items in self._presence:
            if scan_ts <= ts + 60:
                keys = items
            else:
                break
        if keys:
            names = [live.label_of(k) for k in keys]
            rows.append(("", t("timeline.tip_devices", count=len(names))))
            rows.append(("", ", ".join(names[:5]) + (" …" if len(names) > 5 else "")))
        apps = live.history.top_apps(ts - 90, ts + 90, 2)
        if apps:
            rows.append(("", ", ".join(f"{name} ↓ {fmt.size(down)}" for name, down, _up in apps)))
        return rows

    # --- export -----------------------------------------------------------------------------------------------

    def export(self) -> None:
        start, end = self.period()
        suggested = str(Path.home() / f"NetLens-{time.strftime('%Y-%m-%d_%H%M')}.csv")
        path, _ = QFileDialog.getSaveFileName(self, t("timeline.export"), suggested, "CSV (*.csv)")
        if not path:
            return
        written = export_csv(self.live, Path(path), start, end)
        self.exported.emit(t("timeline.exported", files=", ".join(p.name for p in written)))


def export_csv(live: LiveState, path: Path, start: float, end: float) -> list[Path]:
    """The minutes (delay and loss per target, traffic) and the problems of the period, as two CSV files."""
    history = live.history
    path = path.with_suffix(".csv")
    problems_path = path.with_name(path.stem + "-problems.csv")
    traffic = {r.ts: r for r in history.traffic_rows(start, end)}
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp", "local_time", "target", "sent", "lost", "avg_ms", "min_ms", "max_ms",
                         "jitter_ms", "down_bytes", "up_bytes", "home_down_bytes", "home_up_bytes"])
        for row in history.ping_rows(start, end):
            flow = traffic.get(row.ts)
            writer.writerow([row.ts, fmt.stamp(row.ts), row.target, row.sent, row.lost, _round(row.avg),
                             _round(row.min), _round(row.max), _round(row.jitter),
                             flow.down if flow else "", flow.up if flow else "",
                             flow.router_down if flow and flow.router_down is not None else "",
                             flow.router_up if flow and flow.router_up is not None else ""])
    with problems_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["start", "end", "start_local", "end_local", "kind", "seconds", "worst_loss_pct",
                         "worst_delay_ms", "devices_online"])
        for problem in history.problems(start, end):
            stop = problem.end or end
            keys = history.active_between(live.network_id, problem.start, stop) if live.network_id else []
            writer.writerow([round(problem.start), round(stop), fmt.stamp(problem.start), fmt.stamp(stop),
                             problem.kind, round(stop - problem.start), _round(problem.loss),
                             _round(problem.latency), "; ".join(live.label_of(k) for k in keys)])
    return [path, problems_path]


def _round(value: Optional[float]) -> str:
    return "" if value is None else f"{value:.2f}"

"""Traffic: what flows through this computer and (when the router tells) the whole home, live and over the last
day or week, and which programs of this computer use the network."""

from __future__ import annotations

import sys
import time
from typing import Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QTableView, QVBoxLayout, QWidget

from .. import fmt, theme
from ..i18n import t
from ..net.traffic import AppTraffic
from .base import GlassPanel, Page, Segmented, label
from .charts import LineChart, Series
from .icons import IconLabel
from .state import LiveState

RANGES = {"live": 600, "day": 86400, "week": 7 * 86400}


class AppModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.apps: list[AppTraffic] = []
        self.hour: dict[str, tuple[int, int]] = {}
        self.bytes = True

    def columns(self) -> list[str]:
        return ["name", "down", "up", "hour"] if self.bytes else ["name", "connections", "remotes"]

    def set_data(self, apps: list[AppTraffic], hour: dict[str, tuple[int, int]], with_bytes: bool) -> None:
        self.beginResetModel()
        self.bytes = with_bytes
        names = {a.name for a in apps}
        extra = [AppTraffic(name) for name in hour if name not in names] if with_bytes else []
        items = apps + extra
        if with_bytes:
            items.sort(key=lambda a: (a.down + a.up, sum(hour.get(a.name, (0, 0)))), reverse=True)
            items = [a for a in items if a.down + a.up > 0 or sum(hour.get(a.name, (0, 0))) > 0]
        self.apps, self.hour = items[:60], hour
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.apps)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.columns())

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return t(f"traffic.col.{self.columns()[section]}")
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        app = self.apps[index.row()]
        column = self.columns()[index.column()]
        if role == Qt.DisplayRole:
            if column == "name":
                return app.name
            if column == "down":
                return fmt.rate(app.down) if app.down else "–"
            if column == "up":
                return fmt.rate(app.up) if app.up else "–"
            if column == "hour":
                down, up = self.hour.get(app.name, (0, 0))
                return f"↓ {fmt.size(down)}  ↑ {fmt.size(up)}" if down or up else "–"
            if column == "connections":
                return str(app.connections)
            if column == "remotes":
                return ", ".join(app.remotes[:4]) + (" …" if len(app.remotes) > 4 else "")
        if role == Qt.FontRole and column != "name":
            return theme.mono(12)
        if role == Qt.FontRole:
            return theme.sans(13, QFont.DemiBold)
        if role == Qt.ForegroundRole and column == "down":
            return QColor(theme.DOWN)
        if role == Qt.ForegroundRole and column == "up":
            return QColor(theme.UP)
        if role == Qt.ForegroundRole and column in ("hour", "remotes"):
            return QColor(theme.MUTED)
        return None


class Stat(GlassPanel):
    def __init__(self, title: str, icon: str, color: str) -> None:
        super().__init__(radius=18, glow=color, glow_at=(0.0, 0.0), glow_alpha=30)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(IconLabel(icon, color, 15))
        head.addWidget(label(title.upper(), 11, theme.MUTED, QFont.DemiBold))
        head.addStretch(1)
        layout.addLayout(head)
        row = QHBoxLayout()
        self.down = label("–", 22, theme.DOWN, QFont.Bold, mono=True)
        self.up = label("–", 22, theme.UP, QFont.Bold, mono=True)
        row.addWidget(self.down)
        row.addSpacing(14)
        row.addWidget(self.up)
        row.addStretch(1)
        layout.addLayout(row)
        self.sub = label("", 12, theme.MUTED, wrap=True)
        layout.addWidget(self.sub)


class TrafficPage(Page):
    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("traffic.title"), "", parent=parent)
        self.live = live
        self.range = Segmented([(key, t(f"traffic.range.{key}")) for key in RANGES], "live")
        self.range.changed.connect(lambda _v: self.refresh(force=True))
        self.actions.addWidget(self.range)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.computer = Stat(t("traffic.computer"), "computer", theme.DOWN)
        self.home = Stat(t("traffic.home"), "router", theme.HOME)
        self.today = Stat(t("traffic.today"), "timeline", theme.UP)
        for card in (self.computer, self.home, self.today):
            cards.addWidget(card, 1)
        self.layout_.addLayout(cards)

        chart_panel = GlassPanel(radius=18)
        chart_layout = QVBoxLayout(chart_panel)
        chart_layout.setContentsMargins(14, 12, 14, 12)
        self.legend = label("", 12, theme.MUTED)
        self.legend.setTextFormat(Qt.RichText)
        chart_layout.addWidget(self.legend)
        self.chart = LineChart(axis=True, height=230)
        self.chart.value_format = lambda v: fmt.rate(v).replace("/s", "")
        chart_layout.addWidget(self.chart)
        self.layout_.addWidget(chart_panel)

        apps_panel = GlassPanel(radius=18)
        apps_layout = QVBoxLayout(apps_panel)
        apps_layout.setContentsMargins(14, 12, 14, 12)
        head = QHBoxLayout()
        head.addWidget(label(t("traffic.apps"), 15, theme.TEXT, QFont.DemiBold))
        head.addStretch(1)
        apps_layout.addLayout(head)
        self.apps_note = label("", 12, theme.MUTED, wrap=True)
        apps_layout.addWidget(self.apps_note)
        self.model = AppModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QTableView.NoSelection)
        self.table.setMinimumHeight(300)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        apps_layout.addWidget(self.table)
        self.layout_.addWidget(apps_panel)
        self.layout_.addWidget(label(t("traffic.devices_note"), 12, theme.DIM, wrap=True))

        self._last_history = 0.0
        live.updated.connect(self.refresh)
        live.network_changed.connect(lambda: self.refresh(force=True))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh(force=True)

    def refresh(self, force: bool = False) -> None:
        if not self.isVisible():
            return
        live = self.live
        now = time.time()
        down = live.down[-1] if live.down else None
        up = live.up[-1] if live.up else None
        self.computer.down.setText(f"↓ {fmt.rate(down)}")
        self.computer.up.setText(f"↑ {fmt.rate(up)}")
        self.computer.sub.setText(t("traffic.computer_sub", interface=live.net.interface if live.net else "–"))
        if live.router and live.router_down:
            self.home.down.setText(f"↓ {fmt.rate(live.router_down[-1])}")
            self.home.up.setText(f"↑ {fmt.rate(live.router_up[-1])}")
            others = max(0.0, live.router_down[-1] - (down or 0))
            self.home.sub.setText(t("traffic.home_sub", router=live.router.model or live.router.name,
                                    others=fmt.rate(others)))
        else:
            self.home.down.setText("–")
            self.home.up.setText("–")
            self.home.sub.setText(t("traffic.home_wait") if live.router else t("traffic.home_none"))

        key = self.range.value()
        if key == "live":
            start = now - RANGES["live"]
            mine = [Series(list(live.down), theme.DOWN, fill=True, label=t("traffic.down")),
                    Series(list(live.up), theme.UP, label=t("traffic.up"))]
            if live.router_times:
                home = [Series(list(live.router_down), theme.HOME, dashed=True, width=1.6,
                               label=t("traffic.home_down"))]
                self._overlay(home, list(live.router_times), start, now, mine, list(live.times))
            else:
                self.chart.set_data(mine, list(live.times), None, start, now)
        elif force or now - self._last_history > 60:
            self._last_history = now
            self._history_chart(now - RANGES[key], now)
        self._legend()

        if force or now - getattr(self, "_last_today", 0) > 30:
            self._last_today = now
            midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
            rows = live.history.traffic_rows(midnight, now)
            mine = (sum(r.down for r in rows), sum(r.up for r in rows))
            home = [r for r in rows if r.router_down is not None]
            self.today.down.setText(f"↓ {fmt.size(mine[0])}")
            self.today.up.setText(f"↑ {fmt.size(mine[1])}")
            if home:
                self.today.sub.setText(t("traffic.today_home", down=fmt.size(sum(r.router_down for r in home)),
                                         up=fmt.size(sum(r.router_up or 0 for r in home))))
            else:
                self.today.sub.setText(t("traffic.today_sub"))
            hour = {name: (d, u) for name, d, u in live.history.top_apps(now - 3600, now, 60)}
            self._hour = hour
        with_bytes = sys.platform == "darwin"          # nettop; Windows shows connections instead
        self.model.set_data(list(live.apps), getattr(self, "_hour", {}), with_bytes)
        self.apps_note.setText(t("traffic.apps_note_bytes") if with_bytes else t("traffic.apps_note_connections"))
        self.set_subtitle(t("traffic.subtitle"))

    def _overlay(self, home: list[Series], home_times: list[float], start: float, end: float,
                 mine: list[Series], times: list[float]) -> None:
        """Puts this computer and the whole home on one time axis (they are sampled at different moments)."""
        merged_times = sorted(set(times) | set(home_times))
        def spread(series: Series, source: list[float]) -> Series:
            lookup = dict(zip(source, series.values))
            return Series([lookup.get(ts) for ts in merged_times], series.color, series.fill, series.width,
                          series.label, series.dashed)
        values = [spread(s, times) for s in mine] + [spread(s, home_times) for s in home]
        for series in values:          # fill holes so lines do not break between the two sampling rhythms
            last = None
            filled = []
            for value in series.values:
                last = value if value is not None else last
                filled.append(last)
            series.values = filled
        self.chart.set_data(values, merged_times, None, start, end)

    def _history_chart(self, start: float, end: float) -> None:
        rows = self.live.history.traffic_rows(start, end)
        bucket = 60 if end - start <= 86400 else 600
        grouped: dict[int, list[float]] = {}
        for row in rows:
            key = int(row.ts // bucket * bucket)
            item = grouped.setdefault(key, [0, 0, 0, 0, 0])
            item[0] += row.down
            item[1] += row.up
            item[2] += row.router_down or 0
            item[3] += row.router_up or 0
            item[4] += 1 if row.router_down is not None else 0
        keys = sorted(grouped)
        times = [k + bucket / 2 for k in keys]
        series = [Series([grouped[k][0] / bucket for k in keys], theme.DOWN, fill=True, label=t("traffic.down")),
                  Series([grouped[k][1] / bucket for k in keys], theme.UP, label=t("traffic.up"))]
        if any(grouped[k][4] for k in keys):
            series.append(Series([grouped[k][2] / bucket if grouped[k][4] else None for k in keys], theme.HOME,
                                 dashed=True, width=1.6, label=t("traffic.home_down")))
        self.chart.set_data(series, times, None, start, end)

    def _legend(self) -> None:
        parts = [f"<span style='color:{theme.DOWN}'>━</span> {t('traffic.down')}",
                 f"<span style='color:{theme.UP}'>━</span> {t('traffic.up')}"]
        if self.live.router:
            parts.append(f"<span style='color:{theme.HOME}'>┅</span> {t('traffic.home_down')}")
        self.legend.setText("&nbsp;&nbsp;&nbsp;".join(parts))

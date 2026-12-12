"""Speed test: the dial while it runs, the results (download, upload, delay, jitter, delay under load with a
bufferbloat grade) and every earlier test on a chart and in a list."""

from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QHeaderView, QTableView, QVBoxLayout, QWidget

from .. import fmt, theme
from ..engine.history import SpeedRow
from ..i18n import t
from .base import GlassPanel, Page, button, label
from .charts import Gauge, LineChart, Meter, Series
from .state import LiveState


def bloat_grade(idle: Optional[float], loaded: Optional[float]) -> Optional[str]:
    """How much the delay grows while the line is full (like the Waveform bufferbloat test)."""
    if idle is None or loaded is None:
        return None
    rise = max(0.0, loaded - idle)
    for limit, grade in ((5, "A+"), (30, "A"), (60, "B"), (200, "C"), (400, "D")):
        if rise < limit:
            return grade
    return "F"


GRADE_COLOR = {"A+": theme.GOOD, "A": theme.GOOD, "B": "#a3e635", "C": theme.WARN, "D": "#fb923c", "F": theme.RED}


class Tile(QWidget):
    def __init__(self, title: str, color: str = theme.TEXT) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(label(title.upper(), 11, theme.DIM, QFont.DemiBold))
        self.value = label("–", 24, color, QFont.Bold, mono=True)
        layout.addWidget(self.value)
        self.sub = label("", 11, theme.MUTED)
        layout.addWidget(self.sub)


class SpeedModel(QAbstractTableModel):
    COLUMNS = ("when", "down", "up", "ping", "loaded", "server", "how")

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[SpeedRow] = []

    def set_rows(self, rows: list[SpeedRow]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return t(f"speed.col.{self.COLUMNS[section]}")
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = self.COLUMNS[index.column()]
        if role == Qt.DisplayRole:
            return {"when": fmt.stamp(row.ts)[:16], "down": fmt.bits(row.down), "up": fmt.bits(row.up),
                    "ping": fmt.ms(row.ping), "loaded": fmt.ms(row.loaded), "server": row.server or "–",
                    "how": t("speed.auto") if row.auto else t("speed.manual")}[column]
        if role == Qt.FontRole and column not in ("server", "how"):
            return theme.mono(12)
        if role == Qt.ForegroundRole:
            return QColor({"down": theme.DOWN, "up": theme.UP}.get(column, theme.MUTED if column != "when"
                                                                   else theme.TEXT))
        return None


class SpeedPage(Page):
    start_test = Signal()
    stop_test = Signal()

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("speed.title"), t("speed.subtitle"), parent=parent)
        self.live = live
        top = QHBoxLayout()
        top.setSpacing(12)

        dial = GlassPanel(radius=22, glow=theme.DOWN, glow_at=(0.5, 0.4), glow_alpha=40)
        dial_layout = QVBoxLayout(dial)
        dial_layout.setContentsMargins(20, 16, 20, 18)
        self.gauge = Gauge()
        dial_layout.addWidget(self.gauge, 1)
        self.phase = label(t("speed.ready"), 13, theme.MUTED)
        self.phase.setAlignment(Qt.AlignCenter)
        dial_layout.addWidget(self.phase)
        self.bar = Meter(theme.DOWN, 4)
        dial_layout.addWidget(self.bar)
        dial_layout.addSpacing(8)
        self.go = button(t("speed.start"), self._clicked, primary=True, height=40, size=14)
        dial_layout.addWidget(self.go)
        self.dial = dial
        top.addWidget(dial, 5)

        results = GlassPanel(radius=22)
        grid = QGridLayout(results)
        grid.setContentsMargins(22, 18, 22, 18)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(16)
        self.down = Tile(t("speed.download"), theme.DOWN)
        self.up = Tile(t("speed.upload"), theme.UP)
        self.ping = Tile(t("speed.ping"))
        self.jitter = Tile(t("speed.jitter"))
        self.loaded = Tile(t("speed.loaded"))
        self.grade = Tile(t("speed.bufferbloat"))
        for i, tile in enumerate((self.down, self.up, self.ping, self.jitter, self.loaded, self.grade)):
            grid.addWidget(tile, i // 2, i % 2)
        self.server = label("", 12, theme.MUTED, wrap=True)
        grid.addWidget(self.server, 3, 0, 1, 2)
        grid.setRowStretch(4, 1)
        top.addWidget(results, 4)
        self.layout_.addLayout(top)

        history = GlassPanel(radius=18)
        history_layout = QVBoxLayout(history)
        history_layout.setContentsMargins(14, 12, 14, 12)
        head = QHBoxLayout()
        head.addWidget(label(t("speed.history"), 15, theme.TEXT, QFont.DemiBold))
        head.addStretch(1)
        self.history_note = label("", 12, theme.MUTED)
        head.addWidget(self.history_note)
        history_layout.addLayout(head)
        self.chart = LineChart(axis=True, height=180)
        self.chart.value_format = lambda v: f"{v / 1e6:.0f}"
        history_layout.addWidget(self.chart)
        self.model = SpeedModel()
        table = QTableView()
        table.setModel(self.model)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(28)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setSelectionMode(QTableView.NoSelection)
        table.setMinimumHeight(220)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        history_layout.addWidget(table)
        self.layout_.addWidget(history)
        self.layout_.addWidget(label(t("speed.note"), 12, theme.DIM, wrap=True))

        live.speed_changed.connect(self.refresh)
        live.network_changed.connect(self.refresh)
        self.refresh()
        self.refresh_history()

    def _clicked(self) -> None:
        if self.live.testing:
            self.stop_test.emit()
        else:
            self.live.speed_started()
            self.start_test.emit()

    def refresh(self) -> None:
        live = self.live
        if live.testing:
            self.go.setText(t("speed.stop"))
            self.go.setEnabled(True)
            phase = live.speed_phase or "connect"
            self.phase.setText(t(f"speed.phase.{phase}"))
            color = theme.UP if phase == "upload" else theme.DOWN
            self.bar.color = color
            self.bar.set_fraction(live.speed_fraction)
            self.dial.set_glow(color)
            if phase in ("download", "upload"):
                self.gauge.set_value(live.speed_value, color, t(f"speed.{phase}"))
                (self.down if phase == "download" else self.up).value.setText(fmt.mbps(live.speed_value))
            elif phase == "latency" and live.speed_value is not None:
                self.ping.value.setText(fmt.ms(live.speed_value))
                self.gauge.set_value(None, theme.DOWN, t("speed.ping"))
            if "download" in live.speed_partial and phase == "upload":
                self.down.value.setText(fmt.mbps(live.speed_partial["download"]))
            return
        self.go.setText(t("speed.again") if live.last_speed else t("speed.start"))
        self.go.setEnabled(live.net is not None)
        self.bar.set_fraction(0)
        self.dial.set_glow(theme.DOWN)
        result = getattr(live, "speed_result", None)
        if result is not None and result.error and result.ts >= time.time() - 120:
            self.phase.setText(t("speed.failed", error=t("speed.cancelled") if result.error == "cancelled"
                                 else result.error))
        elif live.net is None:
            self.phase.setText(t("speed.offline"))
        else:
            self.phase.setText(t("speed.ready"))
        self.show_result(live.last_speed)
        if result is not None and not result.error:
            self.refresh_history()

    def show_result(self, result) -> None:
        if result is None:
            self.gauge.set_value(None, theme.DOWN, "")
            for tile in (self.down, self.up, self.ping, self.jitter, self.loaded, self.grade):
                tile.value.setText("–")
                tile.sub.setText("")
            self.server.setText(t("speed.never"))
            return
        self.gauge.set_value(result.down, theme.DOWN, t("speed.download"))
        self.down.value.setText(fmt.mbps(result.down))
        self.down.sub.setText("Mb/s")
        self.up.value.setText(fmt.mbps(result.up))
        self.up.sub.setText("Mb/s")
        self.ping.value.setText(fmt.ms(result.ping))
        self.ping.sub.setText(t("speed.ping_sub"))
        self.jitter.value.setText(fmt.ms(result.jitter))
        self.jitter.sub.setText(t("speed.jitter_sub"))
        self.loaded.value.setText(fmt.ms(result.loaded))
        self.loaded.sub.setText(t("speed.loaded_sub"))
        grade = bloat_grade(result.ping, result.loaded)
        self.grade.value.setText(grade or "–")
        self.grade.value.setStyleSheet(f"color: {GRADE_COLOR.get(grade, theme.TEXT)};")
        self.grade.sub.setText(t(f"speed.grade.{grade}") if grade else "")
        where = " · ".join(x for x in (f"Cloudflare {result.server}" if result.server else "Cloudflare",
                                       getattr(result, "country", ""), getattr(result, "ip", "")) if x)
        used = getattr(result, "used", 0)
        self.server.setText(t("speed.server", where=where, when=fmt.stamp(result.ts)[:16],
                              used=fmt.size(used) if used else "–"))

    def refresh_history(self) -> None:
        rows = self.live.history.speed_rows(time.time() - 90 * 86400)
        self.model.set_rows(rows)
        ordered = list(reversed(rows))
        times = [r.ts for r in ordered]
        if times:
            start = min(times[0], time.time() - 86400)
            self.chart.set_data([Series([r.down for r in ordered], theme.DOWN, fill=True, label=t("speed.download")),
                                 Series([r.up for r in ordered], theme.UP, label=t("speed.upload"))],
                                times, None, start - 600, time.time() + 600)
            self.chart.value_format = lambda v: f"{v / 1e6:.0f} Mb/s" if v else "0"
        else:
            self.chart.set_data([], [], 100, time.time() - 86400, time.time())
        downs = [r.down for r in rows if r.down]
        self.history_note.setText(t("speed.history_note", count=len(rows),
                                    avg=fmt.bits(sum(downs) / len(downs)) if downs else "–"))

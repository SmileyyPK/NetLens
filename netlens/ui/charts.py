"""Charts drawn with QPainter: live sparklines, the timeline chart with problem bands and hover, presence lanes,
loss bars, meters, the quality ring and the speed gauge.

Nothing here knows about networks or history: widgets get plain lists of numbers and repaint only when
their data changes, so a dozen charts cost almost nothing per update.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import fmt, theme


@dataclass
class Series:
    values: Sequence[Optional[float]]
    color: str
    fill: bool = False
    width: float = 2.0
    label: str = ""
    dashed: bool = False


@dataclass
class Marker:
    ts: float
    color: str
    text: str = ""


@dataclass
class Band:
    """A shaded period behind the lines (a problem in the timeline)."""
    start: float
    end: float
    color: str


def _path(points: list[Optional[QPointF]]) -> list[QPainterPath]:
    """Polylines through the points; None breaks the line (no data)."""
    paths, current = [], None
    for point in points:
        if point is None:
            if current is not None:
                paths.append(current)
            current = None
            continue
        if current is None:
            current = QPainterPath(point)
        else:
            current.lineTo(point)
    if current is not None:
        paths.append(current)
    return paths


def nice_max(value: float) -> float:
    """A round axis maximum at or above value: 0.7 -> 1, 37 -> 50, 1300 -> 2000."""
    if value <= 0:
        return 1.0
    magnitude = 10 ** len(str(int(value))) / 10 if value >= 1 else 1.0
    for step in (1, 2, 2.5, 5, 10):
        if value <= step * magnitude:
            return step * magnitude
    return 10 * magnitude



def _gap_limit(times: list[float]) -> Optional[float]:
    """A pause longer than this between two points is a hole in the history, not a slope (3× the usual step)."""
    steps = sorted(b - a for a, b in zip(times, times[1:]) if b > a)
    return steps[len(steps) // 2] * 3 if len(steps) >= 3 else None

class LineChart(QWidget):
    """Lines over time. With `axis` it draws time and value labels and shows a hover cross with values.

    set_data(series, times, y_max, start, end): times are the x positions (epoch seconds) of the values.
    hovered(ts) is emitted while the mouse moves over the plot (None when it leaves).
    """

    hovered = Signal(object)

    def __init__(self, axis: bool = False, height: int = 48, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.axis = axis
        self.series: list[Series] = []
        self.times: list[float] = []
        self.markers: list[Marker] = []
        self.bands: list[Band] = []
        self.margins: Optional[tuple[float, float, float, float]] = None   # left, top, right, bottom
        self.y_max: Optional[float] = 100.0
        self.start = self.end = 0.0
        self.value_format: Callable[[float], str] = lambda v: f"{v:.0f}%"
        self.tooltip: Optional[Callable[[float, int], list[tuple[str, str]]]] = None
        self._hover_x: Optional[float] = None
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding if axis else QSizePolicy.Fixed)
        if not axis:
            self.setFixedHeight(height)
        self.setMouseTracking(axis)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    def sizeHint(self) -> QSize:
        return QSize(240, self.minimumHeight())

    def set_data(self, series: list[Series], times: Optional[list[float]] = None, y_max: Optional[float] = 100.0,
                 start: Optional[float] = None, end: Optional[float] = None,
                 markers: Optional[list[Marker]] = None, bands: Optional[list[Band]] = None) -> None:
        self.series = series
        self.bands = bands or []
        count = max((len(s.values) for s in series), default=0)
        self.times = list(times) if times is not None else list(range(count))
        self.start = start if start is not None else (self.times[0] if self.times else 0.0)
        self.end = end if end is not None else (self.times[-1] if self.times else 1.0)
        self.y_max = y_max
        self.markers = markers or []
        self.update()

    def plot_rect(self) -> QRectF:
        rect = QRectF(self.rect())
        if self.margins:
            left, top, right, bottom = self.margins
            return rect.adjusted(left, top, -right, -bottom)
        if self.axis:
            return rect.adjusted(self._label_width(), 10, -10, -24)
        return rect.adjusted(1, 3, -1, -1)

    def _label_width(self) -> float:
        """Room for the widest value label, so '976.6 KB' is not cut to '6.6 KB'."""
        metrics = QFontMetrics(theme.mono(10))
        top = self._top()
        widest = max(metrics.horizontalAdvance(self.value_format(top * f)) for f in (0.0, 0.5, 1.0))
        return max(44.0, widest + 14.0)

    def _top(self) -> float:
        if self.y_max is not None:
            return self.y_max
        peak = max((v for s in self.series for v in s.values if v is not None), default=0.0)
        return nice_max(peak * 1.1)

    def _x(self, ts: float, plot: QRectF) -> float:
        span = max(1e-9, self.end - self.start)
        return plot.left() + (ts - self.start) / span * plot.width()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        plot = self.plot_rect()
        top = self._top()
        for band in self.bands:
            if band.end >= self.start and band.start <= self.end:
                left = self._x(max(band.start, self.start), plot)
                right = max(left + 2.0, self._x(min(band.end, self.end), plot))
                painter.fillRect(QRectF(left, plot.top(), right - left, plot.height()), theme.color(band.color, 38))
                painter.fillRect(QRectF(left, plot.top(), right - left, 2), theme.color(band.color, 200))
        if self.axis:
            self._paint_axis(painter, plot, top)
        gap = _gap_limit(self.times)
        for series in self.series:
            points: list[Optional[QPointF]] = []
            previous: Optional[float] = None
            for ts, value in zip(self.times, series.values):
                if previous is not None and gap and ts - previous > gap:
                    points.append(None)   # NetLens was not recording here: break the line
                previous = ts
                if value is None:
                    points.append(None)
                    continue
                y = plot.bottom() - max(0.0, min(1.0, value / top)) * plot.height()
                points.append(QPointF(self._x(ts, plot), y))
            for path in _path(points):
                if path.elementCount() == 1:   # a lone value (e.g. the first minute of history): a dot
                    point = path.elementAt(0)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(series.color))
                    painter.drawEllipse(QPointF(point.x, point.y), 3.5, 3.5)
                    continue
                if series.fill and path.elementCount() > 1:
                    area = QPainterPath(path)
                    last = path.elementAt(path.elementCount() - 1)
                    first = path.elementAt(0)
                    area.lineTo(last.x, plot.bottom())
                    area.lineTo(first.x, plot.bottom())
                    area.closeSubpath()
                    gradient = QLinearGradient(0, plot.top(), 0, plot.bottom())
                    gradient.setColorAt(0.0, theme.color(series.color, 90))
                    gradient.setColorAt(1.0, theme.color(series.color, 0))
                    painter.fillPath(area, gradient)
                pen = QPen(QColor(series.color), series.width)
                pen.setJoinStyle(Qt.RoundJoin)
                pen.setCapStyle(Qt.RoundCap)
                if series.dashed:
                    pen.setStyle(Qt.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)
        for marker in self.markers:
            if self.start <= marker.ts <= self.end:
                x = self._x(marker.ts, plot)
                painter.setPen(QPen(theme.color(marker.color, 120), 1, Qt.DashLine))
                painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(marker.color))
                painter.drawEllipse(QPointF(x, plot.top() + 3), 3.5, 3.5)
        if self.axis and self._hover_x is not None:
            self._paint_hover(painter, plot, top)

    def _paint_axis(self, painter: QPainter, plot: QRectF, top: float) -> None:
        painter.setFont(theme.mono(10))
        for fraction in (0.0, 0.5, 1.0):
            y = plot.bottom() - fraction * plot.height()
            painter.setPen(QPen(QColor(255, 255, 255, 14 if fraction else 26), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(theme.DIM))
            painter.drawText(QRectF(0, y - 8, plot.left() - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                             self.value_format(top * fraction))
        span = self.end - self.start
        if span <= 0:
            return
        step = next((s for s in (60, 300, 600, 1800, 3600, 7200, 10800, 21600, 43200, 86400)
                     if span / s <= 8), 86400)
        local_offset = -time.localtime(self.start).tm_gmtoff
        first = ((self.start - local_offset) // step + 1) * step + local_offset
        tick = first
        while tick < self.end:
            x = self._x(tick, plot)
            painter.setPen(QPen(QColor(255, 255, 255, 10), 1))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            painter.setPen(QColor(theme.DIM))
            text = time.strftime("%a %H:%M" if span > 86400 * 1.5 else "%H:%M", time.localtime(tick))
            painter.drawText(QRectF(x - 40, plot.bottom() + 4, 80, 16), Qt.AlignCenter, text)
            tick += step

    def _paint_hover(self, painter: QPainter, plot: QRectF, top: float) -> None:
        if not self.times:
            return
        x = max(plot.left(), min(plot.right(), self._hover_x))
        ts = self.start + (x - plot.left()) / max(1.0, plot.width()) * (self.end - self.start)
        index = min(range(len(self.times)), key=lambda i: abs(self.times[i] - ts))
        x = self._x(self.times[index], plot)
        painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
        painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        rows: list[tuple[str, str]] = [("", fmt.clock(self.times[index]))]
        for series in self.series:
            if index < len(series.values) and series.values[index] is not None:
                y = plot.bottom() - max(0.0, min(1.0, series.values[index] / top)) * plot.height()
                painter.setPen(QPen(QColor(theme.BG), 2))
                painter.setBrush(QColor(series.color))
                painter.drawEllipse(QPointF(x, y), 4, 4)
                rows.append((series.color, f"{series.label}  {self.value_format(series.values[index])}"))
        if self.tooltip:
            rows += self.tooltip(self.times[index], index)
        self._paint_box(painter, plot, x, rows)

    def _paint_box(self, painter: QPainter, plot: QRectF, x: float, rows: list[tuple[str, str]]) -> None:
        painter.setFont(theme.sans(12))
        metrics = painter.fontMetrics()
        width = max(metrics.horizontalAdvance(text) for _c, text in rows) + 34
        height = len(rows) * 19 + 12
        left = x + 12 if x + 12 + width < plot.right() else x - 12 - width
        box = QRectF(left, plot.top() + 4, width, height)
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.setBrush(theme.GLASS_STRONG)
        painter.drawRoundedRect(box, 10, 10)
        for i, (color, text) in enumerate(rows):
            y = box.top() + 6 + i * 19
            if color:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(QRectF(box.left() + 10, y + 6, 8, 8), 2, 2)
            painter.setPen(QColor(theme.TEXT if i else theme.MUTED))
            painter.setFont(theme.sans(12, QFont.DemiBold if not i else QFont.Normal))
            painter.drawText(QRectF(box.left() + (24 if color else 10), y, width, 19), Qt.AlignVCenter, text)

    def mouseMoveEvent(self, event) -> None:
        if not self.axis:
            return
        plot = self.plot_rect()
        x = event.position().x()
        self._hover_x = x if plot.left() - 4 <= x <= plot.right() + 4 else None
        if self._hover_x is not None and self.end > self.start:
            self.hovered.emit(self.start + (x - plot.left()) / max(1.0, plot.width()) * (self.end - self.start))
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover_x = None
        self.hovered.emit(None)
        self.update()


@dataclass
class Lane:
    label: str
    color: str
    values: list[float]                 # one per bucket
    note: str = ""                      # right-hand text, e.g. "avg 12%"


class Lanes(QWidget):
    """One row per device (or app): a strip that is lit where it was online (or busy) at that time."""

    LABEL = 190
    ROW = 26

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.lanes: list[Lane] = []
        self.times: list[float] = []
        self.peak = 100.0
        self.start = self.end = 0.0
        self.value_format: Callable[[float], str] = lambda v: f"{v:.0f}%"
        self.bands: list[Band] = []
        self.binary = False             # True: a lane is simply on (lit) or off, no brightness scale
        self._hover: Optional[tuple[int, int]] = None
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, lanes: list[Lane], times: list[float], start: float, end: float) -> None:
        self.lanes, self.times, self.start, self.end = lanes, times, start, end
        self.peak = max([max(l.values, default=0.0) for l in lanes] + [1.0])
        self.setFixedHeight(max(1, len(lanes)) * self.ROW + 4)
        self.update()

    def _strip(self) -> QRectF:
        return QRectF(44, 0, self.width() - 54, self.height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        strip = self._strip()
        count = len(self.times)
        cell = strip.width() / max(1, count)
        span = max(1e-9, self.end - self.start)
        for band in self.bands:
            if band.end >= self.start and band.start <= self.end:
                left = strip.left() + (max(band.start, self.start) - self.start) / span * strip.width()
                right = strip.left() + (min(band.end, self.end) - self.start) / span * strip.width()
                painter.fillRect(QRectF(left, 0, max(2.0, right - left), self.height()),
                                 theme.color(band.color, 34))
        for row, lane in enumerate(self.lanes):
            y = row * self.ROW + 2
            back = QRectF(strip.left(), y + 3, strip.width(), self.ROW - 8)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 8))
            painter.drawRoundedRect(back, 5, 5)
            for index, value in enumerate(lane.values):
                if value <= 0.05:
                    continue
                strength = 0.75 if self.binary else min(1.0, (value / self.peak) ** 0.6)
                painter.setBrush(theme.color(lane.color, int(40 + 215 * strength)))
                painter.drawRect(QRectF(strip.left() + index * cell, y + 3, max(1.0, cell + 0.4), self.ROW - 8))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(theme.BG), 2))
            painter.drawRoundedRect(back.adjusted(-1, -1, 1, 1), 6, 6)
            # label drawn over the strip start, on a dark chip so it stays readable
            painter.setFont(theme.sans(12, QFont.DemiBold))
            text = painter.fontMetrics().elidedText(lane.label, Qt.ElideRight, self.LABEL)
            width = painter.fontMetrics().horizontalAdvance(text) + 26
            chip = QRectF(strip.left() + 4, y + 5, width, self.ROW - 12)
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.color(theme.BG, 200))
            painter.drawRoundedRect(chip, 4, 4)
            painter.setBrush(QColor(lane.color))
            painter.drawEllipse(QPointF(chip.left() + 9, chip.center().y()), 3.5, 3.5)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(chip.adjusted(18, 0, 0, 0), Qt.AlignVCenter, text)
        if self._hover:
            row, index = self._hover
            if row < len(self.lanes) and index < count:
                lane = self.lanes[row]
                x = strip.left() + (index + 0.5) * cell
                text = f"{lane.label} · {fmt.clock(self.times[index])} · {self.value_format(lane.values[index])}"
                painter.setFont(theme.sans(12))
                width = painter.fontMetrics().horizontalAdvance(text) + 20
                left = min(max(strip.left(), x - width / 2), strip.right() - width)
                y = row * self.ROW + 2
                box = QRectF(left, y - 26 if row else y + self.ROW, width, 22)
                painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
                painter.setBrush(theme.GLASS_STRONG)
                painter.drawRoundedRect(box, 7, 7)
                painter.setPen(QColor(theme.TEXT))
                painter.drawText(box, Qt.AlignCenter, text)

    def mouseMoveEvent(self, event) -> None:
        strip = self._strip()
        pos = event.position()
        if not self.times or not strip.contains(pos):
            self._hover = None
        else:
            index = int((pos.x() - strip.left()) / max(1e-6, strip.width()) * len(self.times))
            self._hover = (int(pos.y() // self.ROW), max(0, min(len(self.times) - 1, index)))
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover = None
        self.update()


class Meter(QWidget):
    """A thin horizontal bar: fraction 0-1 in a colour, turning amber and red near full when `warn` is set."""

    def __init__(self, color: str = theme.RED, height: int = 6, warn: bool = False,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.color = color
        self.warn = warn
        self.fraction = 0.0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_fraction(self, value: Optional[float]) -> None:
        value = 0.0 if value is None else max(0.0, min(1.0, value))
        if abs(value - self.fraction) > 0.001:
            self.fraction = value
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 18))
        painter.drawRoundedRect(rect, radius, radius)
        if self.fraction > 0:
            color = self.color
            if self.warn and self.fraction >= 0.9:
                color = theme.RED
            elif self.warn and self.fraction >= 0.75:
                color = theme.WARN
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(0, 0, max(rect.height(), rect.width() * self.fraction), rect.height()),
                                    radius, radius)


class Bars(QWidget):
    """Thin vertical bars over time (packet loss per minute): value 0..y_max, coloured by `color_for`."""

    def __init__(self, height: int = 34, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.times: list[float] = []
        self.values: list[float] = []
        self.start = self.end = 0.0
        self.y_max = 100.0
        self.color_for: Callable[[float], str] = lambda v: theme.RED
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, times: list[float], values: list[float], start: float, end: float, y_max: float = 100.0,
                 left: float = 44, right: float = 10) -> None:
        self.times, self.values, self.start, self.end, self.y_max = times, values, start, end, y_max
        self._margins = (left, right)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        left, right = getattr(self, "_margins", (44, 10))
        plot = QRectF(self.rect()).adjusted(left, 2, -right, -2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 8))
        painter.drawRoundedRect(plot, 4, 4)
        span = max(1e-9, self.end - self.start)
        width = max(1.5, plot.width() / max(1.0, span / 60.0) * 0.8)
        for ts, value in zip(self.times, self.values):
            if value <= 0 or not (self.start <= ts <= self.end):
                continue
            x = plot.left() + (ts - self.start) / span * plot.width()
            height = max(2.0, min(1.0, value / self.y_max) * plot.height())
            painter.setBrush(QColor(self.color_for(value)))
            painter.drawRoundedRect(QRectF(x - width / 2, plot.bottom() - height, width, height), 1, 1)


class ScoreRing(QWidget):
    """The connection score 0-100 as a ring that changes colour from red to green."""

    def __init__(self, size: int = 112, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.value: Optional[int] = None
        self.caption = ""
        self.setFixedSize(size, size)

    def set_value(self, value: Optional[int], caption: str = "") -> None:
        if value != self.value or caption != self.caption:
            self.value, self.caption = value, caption
            self.update()

    @staticmethod
    def color_of(value: Optional[int]) -> str:
        if value is None:
            return theme.DIM
        if value >= 80:
            return theme.GOOD
        if value >= 55:
            return theme.WARN
        return theme.RED

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        color = self.color_of(self.value)
        painter.setPen(QPen(QColor(255, 255, 255, 22), 9, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(rect, 0, 360 * 16)
        if self.value:
            painter.setPen(QPen(QColor(color), 9, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(rect, 90 * 16, -int(360 * 16 * self.value / 100))
        painter.setPen(QColor(theme.TEXT))
        painter.setFont(theme.mono(30, QFont.Bold))
        painter.drawText(rect.adjusted(0, -8, 0, -8), Qt.AlignCenter, "–" if self.value is None else str(self.value))
        painter.setPen(QColor(theme.DIM))
        painter.setFont(theme.sans(11))
        painter.drawText(rect.adjusted(0, 34, 0, 0), Qt.AlignCenter, self.caption)


class Gauge(QWidget):
    """The speed test dial: a 270° arc on a logarithmic Mb/s scale (1 to 1000+) with the current value."""

    MARKS = (1, 5, 10, 50, 100, 250, 500, 1000)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.value: Optional[float] = None       # bits per second
        self.color = theme.DOWN
        self.unit = "Mb/s"
        self.caption = ""
        self.setMinimumSize(300, 260)

    def set_value(self, value: Optional[float], color: Optional[str] = None, caption: Optional[str] = None) -> None:
        self.value = value
        if color:
            self.color = color
        if caption is not None:
            self.caption = caption
        self.update()

    @staticmethod
    def fraction(mbps: float) -> float:
        import math
        if mbps <= 1:
            return max(0.0, mbps) * 0.08
        return min(1.0, 0.08 + math.log10(mbps) / 3 * 0.92)

    def paintEvent(self, event) -> None:
        import math
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height() * 1.15)
        rect = QRectF((self.width() - side) / 2 + 18, 18, side - 36, side - 36)
        start_angle, span = 225, -270
        painter.setPen(QPen(QColor(255, 255, 255, 20), 14, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(rect, start_angle * 16, span * 16)
        mbps = (self.value or 0) / 1e6
        fraction = self.fraction(mbps) if self.value else 0.0
        if fraction > 0:
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0.0, theme.color(self.color, 120))
            gradient.setColorAt(1.0, QColor(self.color))
            pen = QPen(QBrush(gradient), 14, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen)
            painter.drawArc(rect, start_angle * 16, int(span * 16 * fraction))
        center = rect.center()
        radius = rect.width() / 2
        painter.setFont(theme.mono(10))
        for mark in self.MARKS:
            angle = math.radians(start_angle + span * self.fraction(mark))
            point = QPointF(center.x() + math.cos(angle) * (radius - 30), center.y() - math.sin(angle) * (radius - 30))
            painter.setPen(QColor(theme.DIM))
            painter.drawText(QRectF(point.x() - 22, point.y() - 8, 44, 16), Qt.AlignCenter, str(mark))
        painter.setPen(QColor(theme.TEXT))
        painter.setFont(theme.mono(44, QFont.Bold))
        number = "–" if self.value is None else (f"{mbps:.0f}" if mbps >= 100 else f"{mbps:.1f}")
        painter.drawText(QRectF(rect.left(), center.y() - 40, rect.width(), 56), Qt.AlignCenter, number)
        painter.setFont(theme.sans(13))
        painter.setPen(QColor(theme.MUTED))
        painter.drawText(QRectF(rect.left(), center.y() + 14, rect.width(), 20), Qt.AlignCenter, self.unit)
        painter.setPen(QColor(self.color))
        painter.setFont(theme.sans(13, QFont.DemiBold))
        painter.drawText(QRectF(rect.left(), rect.bottom() - 26, rect.width(), 22), Qt.AlignCenter, self.caption)

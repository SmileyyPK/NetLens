"""Reusable widgets: glass panels, switches, segmented choices (shared look with SmileyyHub and WhatsRunning)."""

from __future__ import annotations

from typing import Callable, Optional, Sequence

from PySide6.QtCore import Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from .. import theme


def paint_backdrop(painter: QPainter, rect: QRectF, accent: Optional[str] = None) -> None:
    """Window background: near-black with large soft colour blobs. `accent` recolours the right-hand blob."""
    painter.fillRect(rect, QColor(theme.BG))
    for index, (hue, alpha, (cx, cy), radius) in enumerate(theme.BLOBS):
        if index == 1 and accent:
            hue, alpha = accent, 70
        centre = QPointF(rect.left() + rect.width() * cx, rect.top() + rect.height() * cy)
        r = rect.width() * radius
        gradient = QRadialGradient(centre, r)
        gradient.setColorAt(0.0, theme.color(hue, alpha))
        gradient.setColorAt(0.45, theme.color(hue, int(alpha * 0.45)))
        gradient.setColorAt(1.0, theme.color(hue, 0))
        painter.fillRect(rect, QBrush(gradient))


class GlassPanel(QFrame):
    """A rounded, semi-transparent panel. `glow` adds a soft hue in one corner; `hover` lightens it on mouse-over."""

    def __init__(self, parent: Optional[QWidget] = None, radius: int = 20, glow: Optional[str] = None,
                 glow_at: tuple[float, float] = (0.0, 0.5), glow_alpha: int = 46, strong: bool = False,
                 hover: bool = False) -> None:
        super().__init__(parent)
        self.radius = radius
        self.glow = glow
        self.glow_at = glow_at
        self.glow_alpha = glow_alpha
        self.strong = strong
        self.hover = hover
        self._hovered = False
        self.setAttribute(Qt.WA_Hover, hover)

    def set_glow(self, hue: Optional[str]) -> None:
        self.glow = hue
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self.radius, self.radius)
        hovered = self.hover and self._hovered
        fill = theme.GLASS_STRONG if self.strong else (theme.GLASS_FILL_HOVER if hovered else theme.GLASS_FILL)
        painter.fillPath(path, fill)
        if self.glow:
            centre = QPointF(rect.left() + rect.width() * self.glow_at[0], rect.top() + rect.height() * self.glow_at[1])
            gradient = QRadialGradient(centre, max(rect.width(), rect.height()) * 0.6)
            gradient.setColorAt(0.0, theme.color(self.glow, self.glow_alpha))
            gradient.setColorAt(1.0, theme.color(self.glow, 0))
            painter.fillPath(path, QBrush(gradient))
        painter.setPen(QPen(theme.GLASS_BORDER_HOVER if hovered else theme.GLASS_BORDER, 1))
        painter.drawPath(path)


class Toggle(QAbstractButton):
    """An animated on/off switch: red with a glow when on."""

    def __init__(self, checked: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(46, 26)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def sizeHint(self) -> QSize:
        return QSize(46, 26)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        off, on = QColor(255, 255, 255, 31), QColor(theme.RED)
        track = QColor(
            int(off.red() + (on.red() - off.red()) * self._pos),
            int(off.green() + (on.green() - off.green()) * self._pos),
            int(off.blue() + (on.blue() - off.blue()) * self._pos),
            int(off.alpha() + (on.alpha() - off.alpha()) * self._pos))
        if self._pos > 0.05:
            glow = QRadialGradient(rect.center(), rect.width() * 0.75)
            glow.setColorAt(0.0, theme.color(theme.RED, int(70 * self._pos)))
            glow.setColorAt(1.0, theme.color(theme.RED, 0))
            painter.fillRect(rect, QBrush(glow))
        painter.setPen(Qt.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, 13, 13)
        x = 3 + (rect.width() - 26) * self._pos
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QRectF(x, 3, 20, 20))


def label(text: str = "", size: int = 14, color: str = theme.TEXT, weight=None, mono: bool = False,
          wrap: bool = False, parent: Optional[QWidget] = None) -> QLabel:
    widget = QLabel(text, parent)
    font = theme.mono(size) if mono else theme.sans(size)
    if weight is not None:
        font.setWeight(weight)
    widget.setFont(font)
    widget.setStyleSheet(f"color: {color};")
    widget.setWordWrap(wrap)
    if wrap:
        widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
    return widget


def button(text: str, on_click: Callable[[], None], primary: bool = True, height: int = 36,
           size: int = 13, color: str = theme.TEXT) -> QPushButton:
    widget = QPushButton(text)
    widget.setCursor(Qt.PointingHandCursor)
    widget.setFixedHeight(height)
    widget.setStyleSheet(theme.primary_style(size=size) if primary else theme.ghost_style(size=size, text=color))
    widget.clicked.connect(lambda *_: on_click())
    return widget


class Segmented(QWidget):
    """Two or more options side by side; the chosen one is red. Emits `changed(value)`."""

    changed = Signal(str)

    def __init__(self, options: Sequence[tuple[str, str]], value: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("segmented")
        self.setStyleSheet("#segmented { background: rgba(255, 255, 255, 0.06); border-radius: 12px; }")
        self.setAttribute(Qt.WA_StyledBackground)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        self._buttons: dict[str, QPushButton] = {}
        for key, text in options:
            item = QPushButton(text)
            item.setCursor(Qt.PointingHandCursor)
            item.setFixedHeight(30)
            item.setMinimumWidth(56)
            item.clicked.connect(lambda *_, k=key: self.set_value(k, emit=True))
            layout.addWidget(item)
            self._buttons[key] = item
        self._value = value
        self._restyle()

    def value(self) -> str:
        return self._value

    def set_value(self, value: str, emit: bool = False) -> None:
        if value not in self._buttons:
            return
        changed = value != self._value
        self._value = value
        self._restyle()
        if emit and changed:
            self.changed.emit(value)

    def _restyle(self) -> None:
        for key, item in self._buttons.items():
            if key == self._value:
                item.setStyleSheet(f"QPushButton {{ background: {theme.RED}; color: #fff; border-radius: 9px;"
                                   f" font-weight: 600; font-size: 13px; padding: 0 12px; }}")
            else:
                item.setStyleSheet(f"QPushButton {{ background: transparent; color: {theme.MUTED}; border-radius: 9px;"
                                   f" font-weight: 600; font-size: 13px; padding: 0 12px; }}"
                                   f" QPushButton:hover {{ color: {theme.TEXT}; }}")


class Chip(QPushButton):
    """A small rounded choice used for quick targets ("google.com") and filters."""

    def __init__(self, text: str, on_click: Optional[Callable[[], None]] = None, parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(26)
        self.setStyleSheet(f"""
            QPushButton {{ background: rgba(255, 255, 255, 0.06); color: {theme.MUTED}; border-radius: 13px;
                           padding: 0 12px; font-size: 12px; border: 1px solid rgba(255, 255, 255, 0.06); }}
            QPushButton:hover {{ color: {theme.TEXT}; border-color: rgba(255, 255, 255, 0.16); }}""")
        if on_click:
            self.clicked.connect(lambda *_: on_click())


def field(placeholder: str = "", text: str = "") -> "QLineEdit":
    from PySide6.QtWidgets import QLineEdit
    widget = QLineEdit(text)
    widget.setObjectName("field")
    widget.setPlaceholderText(placeholder)
    widget.setMinimumHeight(32)
    return widget


class Dot(QWidget):
    """A small coloured status dot (online, offline, problem)."""

    def __init__(self, color: str = theme.DIM, size: int = 8, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.color = color
        self.setFixedSize(size + 6, size + 6)
        self._size = size

    def set_color(self, color: str) -> None:
        if color != self.color:
            self.color = color
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        glow = QRadialGradient(center, self.width() / 2)
        glow.setColorAt(0.0, theme.color(self.color, 110))
        glow.setColorAt(1.0, theme.color(self.color, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(center, self.width() / 2, self.height() / 2)
        painter.setBrush(QColor(self.color))
        painter.drawEllipse(center, self._size / 2, self._size / 2)


class Page(QWidget):
    """A section of the window: a title, a subtitle line and a scrollable body (or a fixed one)."""

    def __init__(self, title: str, subtitle: str = "", scroll: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        from PySide6.QtWidgets import QScrollArea, QVBoxLayout
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QWidget()
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(26, 20, 26, 6)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = label(title, 26, theme.TEXT, QFont.Bold)
        self.subtitle = label(subtitle, 13, theme.MUTED)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        head_layout.addLayout(titles, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        head_layout.addLayout(self.actions)
        outer.addWidget(head)
        self.body = QWidget()
        self.layout_ = QVBoxLayout(self.body)
        self.layout_.setContentsMargins(26, 10, 26, 22)
        self.layout_.setSpacing(14)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            area.setWidget(self.body)
            outer.addWidget(area, 1)
        else:
            outer.addWidget(self.body, 1)

    def set_subtitle(self, text: str) -> None:
        if self.subtitle.text() != text:
            self.subtitle.setText(text)

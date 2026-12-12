"""Small stroke icons for the sidebar and buttons, drawn from inline SVG."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

PATHS = {
    # actions
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
    "play": '<path d="M7 5v14l12-7z"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
    "external": '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "export": '<path d="M12 15V3M7 8l5-5 5 5M5 14v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/>',
    "layout": '<circle cx="12" cy="5" r="2"/><circle cx="5" cy="18" r="2"/><circle cx="19" cy="18" r="2"/>'
              '<path d="M11 7 6 16M13 7l5 9"/>',
    "down": '<path d="M12 4v15M6 13l6 6 6-6"/>',
    "up": '<path d="M12 20V5M6 11l6-6 6 6"/>',
    # sections
    "overview": '<rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="3" width="8" height="5" rx="2"/>'
                '<rect x="13" y="10" width="8" height="11" rx="2"/><rect x="3" y="13" width="8" height="8" rx="2"/>',
    "devices": '<rect x="3" y="4" width="13" height="10" rx="2"/><path d="M7 18h5"/><rect x="17" y="9" width="5" height="11" rx="1.5"/>',
    "map": '<circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="19" r="2.5"/><circle cx="19" cy="19" r="2.5"/>'
           '<circle cx="12" cy="14" r="2.5"/><path d="M12 7.5v4M10 15.5l-3.2 2M14 15.5l3.2 2"/>',
    "traffic": '<path d="M7 4v16M3 16l4 4 4-4M17 20V4M13 8l4-4 4 4"/>',
    "speed": '<path d="M4 17a8 8 0 1 1 16 0"/><path d="m12 17 4.5-6"/><circle cx="12" cy="17" r="1.3"/>',
    "diagnostics": '<path d="M3 12h4l2-6 4 12 2-6h6"/>',
    "timeline": '<path d="M3 17l5-6 4 3 4-7 5 6"/><path d="M3 21h18"/>',
    "settings": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    # device kinds
    "router": '<rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 16.5h.01M11 16.5h.01M8 13l-2-6M16 13l2-6"/>'
              '<path d="M9.5 6.5a4 4 0 0 1 5 0"/>',
    "computer": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "phone": '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
    "tablet": '<rect x="4" y="3" width="16" height="18" rx="2.5"/><path d="M11 18h2"/>',
    "tv": '<rect x="2.5" y="5" width="19" height="12" rx="2"/><path d="M8 21h8M9 2l3 3 3-3"/>',
    "speaker": '<rect x="6" y="2.5" width="12" height="19" rx="3"/><circle cx="12" cy="14" r="3.5"/><path d="M12 6.5h.01"/>',
    "printer": '<path d="M7 8V3h10v5"/><rect x="3" y="8" width="18" height="9" rx="2"/><path d="M7 14h10v7H7z"/>',
    "console": '<path d="M6 8h12a4 4 0 0 1 3.8 5.3l-1.3 3.9a2 2 0 0 1-3.4.6L15 15H9l-2.1 2.8a2 2 0 0 1-3.4-.6l-1.3-3.9A4 4 0 0 1 6 8z"/>'
               '<path d="M8 10.5v3M6.5 12h3M15.5 11.5h.01M17.5 12.5h.01"/>',
    "camera": '<rect x="3" y="7" width="13" height="10" rx="2"/><path d="m16 11 5-3v8l-5-3"/><circle cx="9.5" cy="12" r="2"/>',
    "nas": '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 7h6M9 11h6M9 17h.01M12 17h.01"/>',
    "iot": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/>',
    "unknown": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17h.01"/>',
    "internet": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    "hop": '<circle cx="12" cy="12" r="4"/>',
}


def _svg(name: str, color: str, stroke: float) -> QByteArray:
    return QByteArray(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'.encode())


@lru_cache(maxsize=512)
def pixmap(name: str, color: str, size: int = 16, stroke: float = 2.0, ratio: float = 2.0) -> QPixmap:
    result = QPixmap(int(size * ratio), int(size * ratio))
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(_svg(name if name in PATHS else "unknown", color, stroke)).render(painter, QRectF(0, 0, size * ratio, size * ratio))
    painter.end()
    result.setDevicePixelRatio(ratio)
    return result


def icon(name: str, color: str, size: int = 16, stroke: float = 2.0) -> QIcon:
    return QIcon(pixmap(name, color, size, stroke))


class IconLabel(QWidget):
    """A fixed-size stroke icon that ignores the mouse."""

    def __init__(self, name: str, color: str, size: int = 16, stroke: float = 2.0, parent=None) -> None:
        super().__init__(parent)
        self._renderer = QSvgRenderer(_svg(name if name in PATHS else "unknown", color, stroke))
        self.setFixedSize(QSize(size, size))
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_icon(self, name: str, color: str, stroke: float = 2.0) -> None:
        self._renderer = QSvgRenderer(_svg(name if name in PATHS else "unknown", color, stroke))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        self._renderer.render(painter, QRectF(self.rect()))

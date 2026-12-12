"""Look of NetLens: the black-and-red smileyy style shared with SmileyyHub (frosted-glass panels over a
dark background with soft colour glows). Every measurement has its own colour, used in its card, its charts and
the lists: download is always cyan, upload violet, the router amber, the internet red.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication

ASSETS = Path(__file__).resolve().parent / "assets"
CHEVRON = (ASSETS / "chevron.svg").as_posix()

BG = "#070708"
PANEL = "#101012"
LINE = "#1c1c1f"
TEXT = "#f5f5f6"
MUTED = "#a1a1aa"
DIM = "#63636c"
RED = "#ff2a3d"
RED_HOVER = "#ff4757"
RED_SOFT = "#26090c"
SUCCESS = "#22c55e"
ERROR_TEXT = "#fca5ad"

# Glass: fill and border drawn over the colour blobs.
GLASS_FILL = QColor(20, 20, 24, 140)
GLASS_FILL_HOVER = QColor(30, 30, 36, 165)
GLASS_STRONG = QColor(18, 18, 22, 248)
GLASS_BORDER = QColor(255, 255, 255, 18)
GLASS_BORDER_HOVER = QColor(255, 255, 255, 40)

# Background blobs: (colour, alpha 0-255, centre x/y as a fraction of the window, radius as a fraction of width).
BLOBS = [
    ("#ff2a3d", 70, (0.04, -0.06), 0.40),
    ("#7c3aed", 40, (1.0, 0.30), 0.34),
    ("#0ea5e9", 26, (0.45, 1.14), 0.32),
]

# One colour per measurement (cards, charts, lists).
DOWN = "#22d3ee"
UP = "#a855f7"
GATEWAY = "#f59e0b"
INTERNET = RED
BACKUP = "#3b82f6"
HOME = "#22c55e"            # the whole home (router counters)
WARN = "#f59e0b"
GOOD = SUCCESS
# Problem kinds in the timeline and the event log.
PROBLEM = {"lan": "#f59e0b", "outage": RED, "loss": "#fb7185", "latency": "#eab308"}
# Device kinds: dots, map nodes and icons.
KIND = {"router": RED, "computer": "#3b82f6", "phone": "#a855f7", "tablet": "#c084fc", "tv": "#22d3ee",
        "speaker": "#ec4899", "printer": "#f59e0b", "console": "#22c55e", "camera": "#fb923c", "nas": "#94a3b8",
        "iot": "#14b8a6", "unknown": "#71717a"}
# Device lanes in the timeline.
LANES = ["#ff2a3d", "#a855f7", "#22d3ee", "#f59e0b", "#22c55e", "#3b82f6", "#ec4899", "#94a3b8"]

FONT_SANS = "Space Grotesk"
FONT_MONO = "JetBrains Mono"


def load_fonts() -> None:
    """The site fonts, for this program only (nothing is installed in the system)."""
    global FONT_SANS, FONT_MONO
    families: set[str] = set()
    for path in sorted((ASSETS / "fonts").glob("*.ttf")):
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            families.update(QFontDatabase.applicationFontFamilies(font_id))
    if "Space Grotesk" not in families:
        FONT_SANS = "Segoe UI"
    if "JetBrains Mono" not in families:
        FONT_MONO = "Consolas"


def sans(size: float, weight: QFont.Weight = QFont.Normal) -> QFont:
    font = QFont(FONT_SANS)
    font.setPixelSize(round(size))
    font.setWeight(weight)
    return font


def mono(size: float, weight: QFont.Weight = QFont.Normal) -> QFont:
    font = QFont(FONT_MONO)
    font.setPixelSize(round(size))
    font.setWeight(weight)
    return font


def color(hex_color: str, alpha: int = 255) -> QColor:
    result = QColor(hex_color)
    result.setAlpha(alpha)
    return result


def rgba(hex_color: str, alpha: float) -> str:
    """'#ff2a3d', 0.2 -> 'rgba(255, 42, 61, 0.2)' for style sheets."""
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:g})"


def apply(qt_app) -> None:
    """Fonts, dark window frames (macOS and Windows 11) and the shared style sheet."""
    load_fonts()
    try:
        QGuiApplication.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    except AttributeError:  # Qt older than 6.8
        pass
    qt_app.setFont(sans(14))
    qt_app.setStyleSheet(stylesheet())


def stylesheet() -> str:
    return f"""
    QWidget {{ color: {TEXT}; background: transparent; }}
    QLabel {{ background: transparent; }}
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle {{ background: rgba(255, 255, 255, 0.14); border-radius: 3px; min-height: 30px; min-width: 30px; }}
    QScrollBar::handle:hover {{ background: rgba(255, 255, 255, 0.26); }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
        width: 0; height: 0; background: none; }}
    QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE}; padding: 5px 8px; border-radius: 6px; }}
    QMenu {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {RED_SOFT}; }}
    QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 8px; }}
    QLineEdit {{ background: transparent; border: none; color: {TEXT}; font-size: 14px;
                 selection-background-color: {RED}; selection-color: #ffffff; }}
    QPushButton {{ border: none; }}
    QPushButton:focus {{ outline: none; }}
    QTableView, QTreeView, QListView {{ background: transparent; border: none; outline: none;
        gridline-color: transparent; selection-background-color: {RED_SOFT}; selection-color: {TEXT};
        alternate-background-color: rgba(255, 255, 255, 0.018); font-size: 13px; }}
    QTableView::item {{ padding: 0 8px; border: none; }}
    QTableView::item:selected {{ background: {RED_SOFT}; color: {TEXT}; }}
    QTableView::item:hover {{ background: rgba(255, 255, 255, 0.04); }}
    QHeaderView {{ background: transparent; border: none; }}
    QHeaderView::section {{ background: transparent; color: {DIM}; border: none; border-bottom: 1px solid {LINE};
        padding: 6px 8px; font-size: 11px; font-weight: 600; text-transform: uppercase; }}
    QHeaderView::section:hover {{ color: {MUTED}; }}
    QHeaderView::down-arrow, QHeaderView::up-arrow {{ width: 0; height: 0; }}
    QTableCornerButton::section {{ background: transparent; border: none; }}
    QComboBox, QSpinBox, QDoubleSpinBox {{ background: rgba(255, 255, 255, 0.06); color: {TEXT};
        border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px; padding: 4px 10px; min-height: 22px;
        font-size: 13px; }}
    QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: rgba(255, 255, 255, 0.18); }}
    QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {RED}; }}
    QComboBox::drop-down {{ border: none; width: 18px; }}
    QComboBox::down-arrow {{ image: url("{CHEVRON}"); width: 10px; height: 6px; margin-right: 8px; }}
    QComboBox QAbstractItemView {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px;
        selection-background-color: {RED_SOFT}; outline: none; }}
    QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
        width: 0; border: none; }}
    QLineEdit#field {{ background: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 8px; padding: 4px 10px; min-height: 22px; font-size: 13px; }}
    QLineEdit#field:focus {{ border-color: {RED}; }}
    QMessageBox {{ background: {PANEL}; }}
    QMessageBox QLabel {{ color: {TEXT}; }}
    QMessageBox QPushButton {{ background: rgba(255, 255, 255, 0.08); color: {TEXT}; border-radius: 8px;
        padding: 6px 16px; min-width: 70px; }}
    QMessageBox QPushButton:default {{ background: {RED}; color: #ffffff; }}
    """


def primary_style(radius: int = 10, size: int = 13) -> str:
    return f"""
        QPushButton {{ background: {RED}; color: #ffffff; border-radius: {radius}px; padding: 0 18px;
                       font-weight: 600; font-size: {size}px; }}
        QPushButton:hover {{ background: {RED_HOVER}; }}
        QPushButton:pressed {{ background: #e01e31; }}
        QPushButton:disabled {{ background: {RED_SOFT}; color: {rgba(RED, 0.5)}; }}"""


def ghost_style(radius: int = 10, size: int = 13, text: str = TEXT) -> str:
    return f"""
        QPushButton {{ background: rgba(255, 255, 255, 0.07); color: {text}; border-radius: {radius}px;
                       padding: 0 16px; font-size: {size}px; }}
        QPushButton:hover {{ background: rgba(255, 255, 255, 0.13); }}
        QPushButton:pressed {{ background: rgba(255, 255, 255, 0.18); }}
        QPushButton:disabled {{ color: {DIM}; }}"""

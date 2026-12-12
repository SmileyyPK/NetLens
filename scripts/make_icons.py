"""Renders assets/icon.svg to netlens/assets/icon.png (1024 px) and icon.ico (Windows, 16-256 px).

Run after changing the icon: python scripts/make_icons.py (needs PySide6 and Pillow).
"""
import io
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SVG = ROOT / "assets" / "icon.svg"
OUT = ROOT / "netlens" / "assets"

app = QGuiApplication([])
image = QImage(1024, 1024, QImage.Format_ARGB32)
image.fill(Qt.transparent)
painter = QPainter(image)
painter.setRenderHint(QPainter.Antialiasing)
QSvgRenderer(str(SVG)).render(painter, QRectF(0, 0, 1024, 1024))
painter.end()
image.save(str(OUT / "icon.png"))
buffer = QBuffer()
buffer.open(QBuffer.ReadWrite)
image.save(buffer, "PNG")
Image.open(io.BytesIO(bytes(buffer.data()))).save(
    OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon.png, icon.ico")

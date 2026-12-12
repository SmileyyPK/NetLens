"""The network map: the internet at the top, the provider's routers on the way (from the last traceroute), the
home router, and every device around it, grouped by kind. Drawn with Qt's graphics scene, so nodes can be dragged,
the map zoomed with the wheel and panned by dragging the background. Click a device for its details."""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsObject, QGraphicsPathItem, QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QVBoxLayout, QWidget)

from .. import fmt, theme
from ..engine.history import DeviceRow
from ..i18n import t
from ..net import oui
from ..net.scan import KINDS
from .base import GlassPanel, Page, Toggle, button, label
from .icons import pixmap
from .state import LiveState
from .texts import kind_name

RING = 9                  # devices in the first ring around the router


class Node(QGraphicsObject):
    def __init__(self, key: str, kind: str, title: str, subtitle: str, color: str, radius: float = 26,
                 dim: bool = False, tag: str = "") -> None:
        super().__init__()
        self.key, self.kind, self.title, self.subtitle = key, kind, title, subtitle
        self.color, self.radius, self.dim, self.tag = color, radius, dim, tag
        self.edges: list["Edge"] = []
        self.selected_ = False
        self._hover = False
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges |
                      QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setZValue(2)
        metrics = QFontMetrics(theme.sans(12, QFont.DemiBold))
        self._title = metrics.elidedText(title, Qt.ElideRight, 150)
        self._width = max(2 * radius + 8, metrics.horizontalAdvance(self._title) + 16, 90)

    @property
    def side(self) -> bool:
        """Provider routers sit on the line to the internet: their labels go to the right, not under the line."""
        return self.kind in ("hop", "internet")

    def boundingRect(self) -> QRectF:
        r = self.radius + 14
        if self.side:
            return QRectF(-r, -r, r + self.radius + 10 + self._width, 2 * r)
        return QRectF(-max(r, self._width / 2), -r, max(2 * r, self._width), 2 * r + 40)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.Antialiasing)
        r = self.radius
        color = QColor(theme.DIM if self.dim else self.color)
        if self.selected_ or self._hover:
            glow = QRadialGradient(QPointF(0, 0), r + 14)
            glow.setColorAt(0.55, theme.color(color.name(), 90 if self.selected_ else 50))
            glow.setColorAt(1.0, theme.color(color.name(), 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(glow))
            painter.drawEllipse(QPointF(0, 0), r + 14, r + 14)
        painter.setBrush(theme.GLASS_STRONG)
        pen = QPen(color, 2.4 if self.selected_ else 1.6)
        if self.dim:
            pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.drawEllipse(QPointF(0, 0), r, r)
        inner = QRadialGradient(QPointF(0, -r / 3), r)
        inner.setColorAt(0.0, theme.color(color.name(), 70))
        inner.setColorAt(1.0, theme.color(color.name(), 8))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(inner))
        painter.drawEllipse(QPointF(0, 0), r - 1, r - 1)
        size = int(r * 0.95)
        painter.drawPixmap(QRectF(-size / 2, -size / 2, size, size).toRect(),
                           pixmap(self.kind, theme.TEXT if not self.dim else theme.MUTED, size))
        if self.side:
            left = r + 10
            painter.setFont(theme.sans(12, QFont.DemiBold))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QRectF(left, -17, self._width, 18), Qt.AlignLeft | Qt.AlignVCenter, self._title)
            painter.setFont(theme.mono(10))
            painter.setPen(QColor(theme.DIM))
            painter.drawText(QRectF(left, 0, self._width, 15), Qt.AlignLeft | Qt.AlignVCenter, self.subtitle)
            return
        painter.setFont(theme.sans(12, QFont.DemiBold))
        painter.setPen(QColor(theme.TEXT if not self.dim else theme.MUTED))
        painter.drawText(QRectF(-self._width / 2, r + 4, self._width, 18), Qt.AlignCenter, self._title)
        painter.setFont(theme.mono(10))
        painter.setPen(QColor(theme.DIM))
        painter.drawText(QRectF(-self._width / 2, r + 21, self._width, 15), Qt.AlignCenter, self.subtitle)
        if self.tag:
            painter.setFont(theme.sans(10, QFont.Bold))
            width = QFontMetrics(painter.font()).horizontalAdvance(self.tag) + 12
            pill = QRectF(r * 0.55, -r - 6, width, 17)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(self.color))
            painter.drawRoundedRect(pill, 8.5, 8.5)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(pill, Qt.AlignCenter, self.tag)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            for edge in self.edges:
                edge.adjust()
        return super().itemChange(change, value)

    def hoverEnterEvent(self, event) -> None:
        self._hover = True
        self.update()

    def hoverLeaveEvent(self, event) -> None:
        self._hover = False
        self.update()


class Edge(QGraphicsPathItem):
    def __init__(self, a: Node, b: Node, color: str, dashed: bool = False, width: float = 1.6) -> None:
        super().__init__()
        self.a, self.b = a, b
        a.edges.append(self)
        b.edges.append(self)
        pen = QPen(theme.color(color, 120), width, Qt.DashLine if dashed else Qt.SolidLine, Qt.RoundCap)
        self.setPen(pen)
        self.setZValue(0)
        self.adjust()

    def adjust(self) -> None:
        start, end = self.a.pos(), self.b.pos()
        path = QPainterPath(start)
        middle = QPointF((start.x() + end.x()) / 2, (start.y() + end.y()) / 2)
        bend = QPointF(middle.x(), start.y() + (end.y() - start.y()) * 0.35)
        path.quadTo(bend, end)
        self.setPath(path)


class MapView(QGraphicsView):
    def __init__(self, scene: QGraphicsScene) -> None:
        super().__init__(scene)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setStyleSheet("background: transparent; border: none;")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def wheelEvent(self, event) -> None:
        factor = 1.0015 ** event.angleDelta().y()
        scale = self.transform().m11() * factor
        if 0.3 <= scale <= 3.0:
            self.scale(factor, factor)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 10))
        step = 32
        left, top = int(rect.left() // step * step), int(rect.top() // step * step)
        for x in range(left, int(rect.right()) + step, step):
            for y in range(top, int(rect.bottom()) + step, step):
                painter.drawEllipse(QPointF(x, y), 1.1, 1.1)

    def fit(self) -> None:
        bounds = self.scene().itemsBoundingRect().adjusted(-40, -40, 40, 40)
        self.fitInView(bounds, Qt.KeepAspectRatio)
        if self.transform().m11() > 1.2:
            self.resetTransform()
            self.scale(1.2, 1.2)
            self.centerOn(bounds.center())


def layout_positions(count: int) -> list[QPointF]:
    """Places around the router (at 0, 0): a fan below it, a second wider ring when there are many."""
    points = []
    rings, left = [], count
    capacity = RING
    while left > 0:
        take = min(left, capacity)
        rings.append(take)
        left -= take
        capacity += 7
    for ring, take in enumerate(rings):
        radius = 230 + ring * 150
        spread = min(200.0, 60.0 + take * 18.0)
        for index in range(take):
            angle = 90 + (index - (take - 1) / 2) * (spread / max(1, take - 1) if take > 1 else 0)
            rad = math.radians(angle)
            points.append(QPointF(math.cos(rad) * radius * 1.25, math.sin(rad) * radius))
    return points


class MapPage(Page):
    open_device = Signal(str)

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("map.title"), "", scroll=False, parent=parent)
        self.live = live
        self.moved: dict[str, QPointF] = {}
        self.nodes: dict[str, Node] = {}
        self.selected: Optional[str] = None
        self.actions.addWidget(label(t("map.offline"), 12, theme.MUTED))
        self.show_offline = Toggle(False)
        self.show_offline.toggled.connect(lambda _on: self.rebuild())
        self.actions.addWidget(self.show_offline)
        self.actions.addSpacing(8)
        self.actions.addWidget(button(t("map.arrange"), self._arrange, primary=False))
        self.actions.addWidget(button(t("map.fit"), lambda: self.view.fit(), primary=False))

        panel = GlassPanel(radius=20)
        stack = QHBoxLayout(panel)
        stack.setContentsMargins(4, 4, 4, 4)
        self.scene = QGraphicsScene(self)
        self.scene.selectionChanged.connect(self._selection)
        self.view = MapView(self.scene)
        stack.addWidget(self.view, 1)
        self.card = GlassPanel(radius=16, strong=True)
        self.card.setFixedWidth(270)
        card = QVBoxLayout(self.card)
        card.setContentsMargins(16, 14, 16, 14)
        card.setSpacing(6)
        self.card_title = label("", 16, theme.TEXT, QFont.Bold, wrap=True)
        self.card_text = label("", 12, theme.TEXT, wrap=True)
        self.card_text.setTextFormat(Qt.RichText)
        card.addWidget(self.card_title)
        card.addWidget(self.card_text)
        card.addStretch(1)
        self.card_button = button(t("map.open_device"), self._open_selected, primary=False, height=30, size=12)
        card.addWidget(self.card_button)
        stack.addWidget(self.card)
        self.card.hide()
        self.layout_.addWidget(panel, 1)
        self.legend = label("", 12, theme.MUTED)
        self.legend.setTextFormat(Qt.RichText)
        self.layout_.addWidget(self.legend)

        live.devices_changed.connect(self._later)
        live.scan_changed.connect(self._later)
        live.network_changed.connect(self._later)
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.timeout.connect(self.rebuild)
        self._built_once = False
        self.rebuild()

    def _later(self) -> None:
        self._pending.start(150)

    def _arrange(self) -> None:
        self.moved.clear()
        self.rebuild()
        self.view.fit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.rebuild()
        if not self._built_once:
            self._built_once = True
            QTimer.singleShot(0, self.view.fit)

    # --- building ---------------------------------------------------------------------------------------------

    def _remember_positions(self) -> None:
        for key, node in self.nodes.items():
            self.moved[key] = node.pos()

    def rebuild(self) -> None:
        live = self.live
        if self.nodes:
            self._remember_positions()
        self.scene.clear()
        self.nodes = {}
        net = live.net
        devices = [d for d in live.devices if live.is_online(d) or self.show_offline.isChecked() or
                   not live.last_scan]
        router_row = next((d for d in devices if d.data.get("is_gateway")), None)
        online_count = sum(1 for d in live.devices if live.is_online(d))
        self.set_subtitle(t("map.subtitle", online=online_count, cidr=net.cidr) if net else t("map.subtitle_offline"))

        hops = self._provider_hops()
        top = -max(330.0, (len(hops) + 1) * 90.0)      # room for every provider router between the two
        internet = self._add(Node("internet", "internet", t("map.internet"),
                                  live.router.external_ip if live.router and live.router.external_ip else "",
                                  theme.RED, 30), QPointF(0, top))
        router_title = router_row.label if router_row else (live.router.model if live.router else t("kind.router"))
        router = self._add(Node(router_row.key if router_row else "router", "router", router_title,
                                net.gateway if net and net.gateway else "", theme.KIND["router"], 34),
                           QPointF(0, 0))
        previous = internet
        for index, (addr, name, rtt) in enumerate(reversed(hops)):
            y = top + 70 + index * (-top - 140) / max(1, len(hops) - 1) if len(hops) > 1 else top / 2
            node = self._add(Node(f"hop:{addr}", "hop", name or addr, fmt.ms(rtt) if rtt else addr, theme.MUTED,
                                  9), QPointF(0, y))
            node.setFlag(QGraphicsItem.ItemIsSelectable, False)
            self.scene.addItem(Edge(previous, node, theme.RED, dashed=True, width=1.2))
            previous = node
        self.scene.addItem(Edge(previous, router, theme.RED, width=2.2))

        others = [d for d in devices if d is not router_row]
        order = {kind: i for i, kind in enumerate(KINDS)}
        others.sort(key=lambda d: (not d.data.get("is_self"), order.get(d.kind, 99), d.label.lower()))
        for row, point in zip(others, layout_positions(len(others))):
            online = live.is_online(row) or not live.last_scan
            tag = t("map.you") if row.data.get("is_self") else ""
            node = self._add(Node(row.key, row.kind, row.label, row.ip, theme.KIND.get(row.kind, theme.DIM),
                                  24, dim=not online, tag=tag), point)
            self.scene.addItem(Edge(router, node, theme.KIND.get(row.kind, theme.DIM) if online else theme.DIM,
                                    dashed=not online))
        kinds: dict[str, int] = {}
        for row in others:
            kinds[row.kind] = kinds.get(row.kind, 0) + 1
        self.legend.setText("&nbsp;&nbsp;&nbsp;".join(
            f"<span style='color:{theme.KIND.get(k, theme.DIM)}'>●</span> {kind_name(k)} {n}"
            for k, n in sorted(kinds.items(), key=lambda item: order.get(item[0], 99))) +
            (f"&nbsp;&nbsp;&nbsp;<span style='color:{theme.DIM}'>{t('map.hint')}</span>"))
        if self.selected and self.selected in self.nodes:
            self.nodes[self.selected].setSelected(True)
        elif not live.devices:
            self.card.hide()

    def _add(self, node: Node, default: QPointF) -> Node:
        node.setPos(self.moved.get(node.key, default))
        self.scene.addItem(node)
        self.nodes[node.key] = node
        return node

    def _provider_hops(self) -> list[tuple[str, Optional[str], Optional[float]]]:
        """Up to four public routers from the last traceroute (the provider's side of the connection)."""
        trace = self.live.history.last_trace()
        if not trace:
            return []
        hops = [h for h in trace.get("hops") or [] if h.get("addr")]
        public = []
        for hop in hops[1:]:
            if hop["addr"] == trace.get("ip"):
                break
            rtts = [r for r in hop.get("rtts") or [] if r is not None]
            public.append((hop["addr"], hop.get("name"), min(rtts) if rtts else None))
        return public[:4]

    # --- selection ----------------------------------------------------------------------------------------------

    def _selection(self) -> None:
        try:
            items = self.scene.selectedItems()
        except RuntimeError:
            return
        for node in self.nodes.values():
            node.selected_ = node in items
            node.update()
        node = items[0] if items else None
        if not isinstance(node, Node) or node.kind in ("internet", "hop"):
            self.card.hide()
            self.selected = None
            return
        self.selected = node.key
        row = self.live.device(node.key)
        if row is None:
            self.card.hide()
            return
        self.card_title.setText(row.label)
        facts = [kind_name(row.kind), row.ip]
        if row.mac:
            facts.append(row.mac + (f" ({t('devices.private_mac').lower()})" if oui.is_random(row.mac) else ""))
        if row.vendor:
            facts.append(row.vendor)
        if row.data.get("model"):
            facts.append(row.data["model"])
        rtt = row.data.get("rtt")
        if rtt is not None and self.live.is_online(row):
            facts.append(t("map.latency", ms=fmt.ms(rtt)))
        seen = t("devices.online_now") if self.live.is_online(row) else t("devices.last_seen",
                                                                        when=fmt.date_time(row.last_seen))
        facts.append(f"<span style='color:{theme.DIM}'>{seen}</span>")
        self.card_text.setText("<br>".join(facts))
        self.card.show()

    def _open_selected(self) -> None:
        if self.selected:
            self.open_device.emit(self.selected)

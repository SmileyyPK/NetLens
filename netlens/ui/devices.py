"""Devices: every device of the current network (online now or seen before), sortable and searchable, with a
details panel: names from every source, maker, model, services, open ports, and the user's own name and kind."""

from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QMenu, QMessageBox, QTableView, QVBoxLayout,
                               QWidget)

from .. import fmt, theme
from ..engine.history import DeviceRow
from ..i18n import t
from ..net import oui
from ..net.scan import KINDS, PORTS
from .base import GlassPanel, Page, Segmented, button, field, label
from .icons import IconLabel, pixmap
from .state import LiveState
from .texts import kind_name

COLUMNS = ("name", "ip", "mac", "vendor", "kind", "latency", "first", "last")


def _ip_key(ip: str) -> tuple:
    try:
        return tuple(int(p) for p in ip.split("."))
    except ValueError:
        return (999,)


HIDDEN = ("mac", "first", "last")


class DeviceModel(QAbstractTableModel):
    def __init__(self, live: LiveState) -> None:
        super().__init__()
        self.live = live
        self.rows: list[DeviceRow] = []

    def reload(self) -> None:
        self.beginResetModel()
        self.rows = list(self.live.devices)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return t(f"devices.col.{COLUMNS[section]}")
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = COLUMNS[index.column()]
        online = self.live.is_online(row)
        if role == Qt.DisplayRole:
            if column == "name":
                return row.label
            if column == "ip":
                return row.ip
            if column == "mac":
                return row.mac or "–"
            if column == "vendor":
                if row.mac and oui.is_random(row.mac):
                    return t("devices.private_mac")
                return oui.short_vendor(row.vendor or row.data.get("maker")) or "–"
            if column == "kind":
                return kind_name(row.kind)
            if column == "latency":
                rtt = row.data.get("rtt")
                return fmt.ms(rtt) if online and rtt is not None else "–"
            if column == "first":
                return fmt.date_time(row.first_seen)
            if column == "last":
                return t("devices.now") if online else fmt.date_time(row.last_seen)
        if role == Qt.UserRole:            # sort keys
            return {"name": row.label.lower(), "ip": _ip_key(row.ip), "mac": row.mac or "",
                    "vendor": (row.vendor or "").lower(), "kind": row.kind,
                    "latency": row.data.get("rtt") if online and row.data.get("rtt") is not None else 1e9,
                    "first": row.first_seen, "last": 4e9 if online else row.last_seen}[column]
        if role == Qt.DecorationRole and column == "name":
            color = theme.KIND.get(row.kind, theme.DIM) if online else theme.DIM
            return pixmap(row.kind, color, 16)
        if role == Qt.ForegroundRole:
            if not online:
                return QColor(theme.DIM)
            if column in ("ip", "mac", "latency", "first", "last"):
                return QColor(theme.MUTED)
        if role == Qt.FontRole and column in ("ip", "mac", "latency"):
            return theme.mono(12)
        if role == Qt.FontRole and column == "name":
            return theme.sans(13, QFont.DemiBold)
        if role == Qt.ToolTipRole and column == "name":
            return " · ".join(x for x in (row.label, row.ip, row.mac, row.vendor) if x)
        return None


class DeviceFilter(QSortFilterProxyModel):
    def __init__(self, live: LiveState) -> None:
        super().__init__()
        self.live = live
        self.text = ""
        self.only_online = True
        self.setSortRole(Qt.UserRole)

    def set_text(self, text: str) -> None:
        self.text = text.strip().lower()
        self.invalidateFilter()

    def set_online(self, only: bool) -> None:
        self.only_online = only
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, parent: QModelIndex) -> bool:
        row = self.sourceModel().rows[source_row]
        if self.only_online and self.live.last_scan and not self.live.is_online(row):
            return False
        if not self.text:
            return True
        haystack = " ".join(str(x) for x in (row.label, row.name, row.ip, row.mac, row.vendor, row.kind,
                                             kind_name(row.kind), row.data.get("model"),
                                             *(row.data.get("names") or {}).values()) if x).lower()
        return self.text in haystack

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        a, b = left.data(Qt.UserRole), right.data(Qt.UserRole)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


class Details(GlassPanel):
    """The selected device: what NetLens knows about it, and the user's own name and kind."""

    changed = Signal()

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, radius=18)
        self.live = live
        self.key: Optional[str] = None
        self.setFixedWidth(340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)
        top = QHBoxLayout()
        self.icon = IconLabel("unknown", theme.DIM, 34)
        top.addWidget(self.icon)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.title = label("", 17, theme.TEXT, QFont.Bold, wrap=True)
        self.status = label("", 12, theme.MUTED)
        names.addWidget(self.title)
        names.addWidget(self.status)
        top.addLayout(names, 1)
        layout.addLayout(top)

        layout.addWidget(label(t("devices.rename"), 11, theme.DIM, QFont.DemiBold))
        self.name = field(t("devices.rename_hint"))
        self.name.editingFinished.connect(self._rename)
        layout.addWidget(self.name)
        layout.addWidget(label(t("devices.kind"), 11, theme.DIM, QFont.DemiBold))
        self.kind = QComboBox()
        for kind in KINDS:
            self.kind.addItem(kind_name(kind), kind)
        self.kind.activated.connect(self._set_kind)
        layout.addWidget(self.kind)

        self.facts = label("", 12, theme.TEXT, wrap=True)
        self.facts.setTextFormat(Qt.RichText)
        self.facts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addSpacing(6)
        layout.addWidget(self.facts)
        layout.addStretch(1)
        actions = QHBoxLayout()
        self.open_web = button(t("devices.open_web"), self._open_web, primary=False, height=30, size=12)
        actions.addWidget(self.open_web)
        actions.addWidget(button(t("devices.forget"), self._forget, primary=False, height=30, size=12,
                                 color=theme.ERROR_TEXT))
        actions.addStretch(1)
        layout.addLayout(actions)
        self.show_device(None)

    def show_device(self, key: Optional[str]) -> None:
        self.key = key
        row = self.live.device(key) if key else None
        for widget in (self.name, self.kind, self.open_web):
            widget.setEnabled(row is not None)
        if row is None:
            self.title.setText(t("devices.pick"))
            self.status.setText("")
            self.facts.setText("")
            self.name.setText("")
            self.icon.set_icon("unknown", theme.DIM)
            self.open_web.setVisible(False)
            return
        online = self.live.is_online(row)
        self.icon.set_icon(row.kind, theme.KIND.get(row.kind, theme.DIM) if online else theme.DIM)
        self.title.setText(row.label)
        seen = t("devices.online_now") if online else t("devices.last_seen", when=fmt.date_time(row.last_seen))
        self.status.setText(f"{kind_name(row.kind)} · {seen}")
        self.name.setText(row.custom_name)
        self.name.setPlaceholderText(row.name or row.data.get("model") or row.vendor or row.ip)
        self.kind.setCurrentIndex(max(0, self.kind.findData(row.kind)))
        ports = row.data.get("ports") or []
        self.open_web.setVisible(80 in ports or 443 in ports or 8080 in ports)
        self.facts.setText(self._facts(row))

    def _facts(self, row: DeviceRow) -> str:
        data = row.data
        rows = []

        def add(name: str, value: str, mono: bool = False) -> None:
            if value:
                style = f"font-family:'{theme.FONT_MONO}'" if mono else ""
                rows.append(f"<tr><td style='color:{theme.DIM}; padding:2px 12px 2px 0' valign='top'>{name}</td>"
                            f"<td style='{style}'>{value}</td></tr>")
        add(t("devices.f.ip"), row.ip, True)
        mac = row.mac or "–"
        if row.mac and oui.is_random(row.mac):
            mac += f"<br><span style='color:{theme.DIM}'>{t('devices.private_note')}</span>"
        add(t("devices.f.mac"), mac, True)
        add(t("devices.f.vendor"), row.vendor or data.get("maker") or "")
        add(t("devices.f.model"), data.get("model") or "")
        names = data.get("names") or {}
        sources = [f"{v} <span style='color:{theme.DIM}'>({t('devices.source.' + k)})</span>"
                   for k, v in names.items() if v and k in ("mdns", "upnp", "dhcp", "netbios", "self", "host")]
        add(t("devices.f.names"), "<br>".join(sources))
        ports = data.get("ports") or []
        add(t("devices.f.ports"), ", ".join(f"{p} {PORTS.get(p, '')}".strip() for p in ports))
        services = [s.split(".")[0].lstrip("_") for s in data.get("services") or []]
        add(t("devices.f.services"), ", ".join(services))
        if data.get("rtt") is not None and self.live.is_online(row):
            add(t("devices.f.latency"), fmt.ms(data["rtt"]), True)
        add(t("devices.f.first"), fmt.stamp(row.first_seen))
        add(t("devices.f.last"), fmt.stamp(row.last_seen))
        if data.get("is_gateway"):
            add("", f"<span style='color:{theme.RED}'>{t('devices.is_gateway')}</span>")
        if data.get("is_self"):
            add("", f"<span style='color:{theme.BACKUP}'>{t('devices.is_self')}</span>")
        return f"<table cellspacing='0'>{''.join(rows)}</table>"

    def _rename(self) -> None:
        row = self.live.device(self.key) if self.key else None
        if row is None or self.name.text().strip() == row.custom_name:
            return
        self.live.history.rename_device(row.network, row.key, self.name.text())
        self.live.load_devices()
        self.changed.emit()

    def _set_kind(self) -> None:
        row = self.live.device(self.key) if self.key else None
        kind = self.kind.currentData()
        if row is None or kind == row.kind:
            return
        self.live.history.set_device_kind(row.network, row.key, kind)
        self.live.load_devices()
        self.changed.emit()

    def _open_web(self) -> None:
        row = self.live.device(self.key) if self.key else None
        if row:
            ports = row.data.get("ports") or []
            scheme = "http" if 80 in ports or 8080 in ports else "https"
            port = ":8080" if 8080 in ports and 80 not in ports else ""
            QDesktopServices.openUrl(QUrl(f"{scheme}://{row.ip}{port}/"))

    def _forget(self) -> None:
        row = self.live.device(self.key) if self.key else None
        if row is None:
            return
        answer = QMessageBox.question(self, t("devices.forget"), t("devices.forget_text", name=row.label),
                                      QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer == QMessageBox.Yes:
            self.live.history.forget_device(row.network, row.key)
            self.live.load_devices()
            self.show_device(None)
            self.changed.emit()


class DevicesPage(Page):
    scan_now = Signal()
    cancel_scan = Signal()

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("devices.title"), "", scroll=False, parent=parent)
        self.live = live
        self.scan_button = button(t("devices.scan"), self._scan_clicked, primary=True)
        self.actions.addWidget(self.scan_button)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.search = field(t("devices.search"))
        self.search.setClearButtonEnabled(True)
        bar.addWidget(self.search, 1)
        self.mode = Segmented([("online", t("devices.online")), ("all", t("devices.all"))], "online")
        bar.addWidget(self.mode)
        self.layout_.addLayout(bar)

        self.progress = label("", 12, theme.MUTED)
        self.layout_.addWidget(self.progress)

        row = QHBoxLayout()
        row.setSpacing(12)
        table_panel = GlassPanel(radius=18)
        table_layout = QVBoxLayout(table_panel)
        table_layout.setContentsMargins(8, 8, 8, 8)
        self.model = DeviceModel(live)
        self.proxy = DeviceFilter(live)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(COLUMNS.index("ip"), Qt.AscendingOrder)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setSelectionMode(QTableView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in zip(COLUMNS[1:], (118, 150, 130, 110, 70, 140, 140)):
            self.table.setColumnWidth(COLUMNS.index(column), width)
        self.table.setWordWrap(False)
        for column in HIDDEN:                      # shown in the details panel; right-click the header to add
            self.table.setColumnHidden(COLUMNS.index(column), True)
        header.setContextMenuPolicy(Qt.CustomContextMenu)
        header.customContextMenuRequested.connect(self._columns_menu)
        self.table.selectionModel().currentRowChanged.connect(self._selected)
        table_layout.addWidget(self.table)
        row.addWidget(table_panel, 1)
        self.details = Details(live)
        self.details.changed.connect(self._reload)
        row.addWidget(self.details)
        self.layout_.addLayout(row, 1)

        self.search.textChanged.connect(self.proxy.set_text)
        self.mode.changed.connect(lambda v: self.proxy.set_online(v == "online"))
        live.devices_changed.connect(self._reload)
        live.scan_changed.connect(self._scan_state)
        self._ticker = QTimer(self)
        self._ticker.timeout.connect(self._scan_state)
        self._ticker.start(30_000)
        self._reload()
        self._scan_state()

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def select(self, key: str) -> None:
        if self.live.last_scan and key not in self.live.online:
            self.mode.set_value("all", emit=True)
        for row in range(self.proxy.rowCount()):
            source = self.proxy.mapToSource(self.proxy.index(row, 0))
            if self.model.rows[source.row()].key == key:
                self.table.selectRow(row)
                self.table.scrollTo(self.proxy.index(row, 0))
                break
        self.details.show_device(key)

    def _reload(self) -> None:
        selected = self.details.key
        self.model.reload()
        if selected:
            for row in range(self.proxy.rowCount()):
                source = self.proxy.mapToSource(self.proxy.index(row, 0))
                if self.model.rows[source.row()].key == selected:
                    self.table.selectRow(row)
                    break
            self.details.show_device(selected if self.live.device(selected) else None)
        self._scan_state()

    def _selected(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if current.isValid():
            source = self.proxy.mapToSource(current)
            self.details.show_device(self.model.rows[source.row()].key)

    def _scan_clicked(self) -> None:
        if self.live.scanning:
            self.cancel_scan.emit()
        else:
            self.live.scan_started()
            self.scan_now.emit()

    def _scan_state(self) -> None:
        live = self.live
        online = sum(1 for d in live.devices if live.is_online(d))
        if live.scanning:
            self.scan_button.setText(t("devices.stop"))
            self.progress.setText(t("devices.progress", step=t(f"scan.step.{live.scan_step or 'probe'}"),
                                    percent=f"{live.scan_fraction * 100:.0f}"))
        else:
            self.scan_button.setText(t("devices.scan"))
            self.scan_button.setEnabled(live.net is not None)
            if live.last_scan:
                method = t(f"scan.method.{live.scan_method or 'system'}")
                self.progress.setText(t("devices.last_scan", ago=fmt.duration(time.time() - live.last_scan),
                                        method=method))
            else:
                self.progress.setText(t("devices.never") if live.net else t("devices.offline"))
        if live.net:
            self.set_subtitle(t("devices.subtitle", online=online, known=len(live.devices), cidr=live.net.cidr))
        else:
            self.set_subtitle(t("devices.subtitle_offline"))

    def _menu(self, point) -> None:
        index = self.table.indexAt(point)
        if not index.isValid():
            return
        row = self.model.rows[self.proxy.mapToSource(index).row()]
        menu = QMenu(self)
        menu.addAction(t("devices.copy_ip"), lambda: QGuiApplication.clipboard().setText(row.ip))
        if row.mac:
            menu.addAction(t("devices.copy_mac"), lambda: QGuiApplication.clipboard().setText(row.mac))
        menu.addAction(t("devices.copy_name"), lambda: QGuiApplication.clipboard().setText(row.label))
        menu.exec(self.table.viewport().mapToGlobal(point))

    def _columns_menu(self, pos) -> None:
        menu = QMenu(self)
        for index, column in enumerate(COLUMNS[1:], start=1):
            action = menu.addAction(t(f"devices.col.{column}"))
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(index))
            action.toggled.connect(lambda on, i=index: self.table.setColumnHidden(i, not on))
        menu.exec(self.table.horizontalHeader().mapToGlobal(pos))

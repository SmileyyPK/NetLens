"""Diagnostics: the DNS test (which server answers fastest and honestly, and do they agree about a name) and
traceroute (every router on the way to a host, with the delay to each)."""

from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QStackedWidget, QStyledItemDelegate, QTableView,
                               QVBoxLayout, QWidget)

from .. import fmt, theme
from ..i18n import t
from ..net import dnstest, trace
from .base import Chip, GlassPanel, Page, Segmented, button, field, label
from .charts import Meter
from .jobs import Job
from .state import LiveState


def _table(model: QAbstractTableModel, height: int = 260) -> QTableView:
    table = QTableView()
    table.setModel(model)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(30)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setSelectionMode(QTableView.NoSelection)
    table.setMinimumHeight(height)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    return table


def _speed_color(ms: Optional[float]) -> QColor:
    if ms is None:
        return QColor(theme.DIM)
    if ms < 20:
        return QColor(theme.GOOD)
    if ms < 60:
        return QColor(theme.TEXT)
    if ms < 150:
        return QColor(theme.WARN)
    return QColor(theme.RED)


# --- DNS -------------------------------------------------------------------------------------------------------

class DnsModel(QAbstractTableModel):
    COLUMNS = ("server", "address", "first", "cached", "uncached", "success", "honest")

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dnstest.ServerScore] = []
        self.best: Optional[dnstest.ServerScore] = None

    def set_rows(self, rows: list[dnstest.ServerScore], best: Optional[dnstest.ServerScore]) -> None:
        self.beginResetModel()
        self.rows = sorted(rows, key=lambda s: (s.score is None, s.score or 0))
        self.best = best
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return t(f"dns.col.{self.COLUMNS[section]}")
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = self.COLUMNS[index.column()]
        values = {"first": row.first_ms, "cached": row.cached_ms, "uncached": row.uncached_ms}
        if role == Qt.DisplayRole:
            if column == "server":
                name = t("dns.router") if row.kind == "router" else row.name
                tags = []
                if row.kind in ("system", "router") and row.server in _system_servers():
                    tags.append(t("dns.in_use"))
                if row is self.best:
                    tags.append(t("dns.fastest"))
                return name + (f"  ·  {' · '.join(tags)}" if tags else "")
            if column == "address":
                return row.server
            if column in values:
                return fmt.ms(values[column])
            if column == "success":
                return f"{row.success * 100:.0f}%" if row.first else "–"
            if column == "honest":
                return {None: "–", False: t("dns.honest_yes"), True: t("dns.honest_no")}[row.hijacks]
        if role == Qt.ForegroundRole:
            if column in values:
                return _speed_color(values[column])
            if column == "honest" and row.hijacks:
                return QColor(theme.RED)
            if column == "honest" and row.hijacks is False:
                return QColor(theme.GOOD)
            if column == "success" and row.first and row.success < 0.95:
                return QColor(theme.WARN)
            if column == "address":
                return QColor(theme.MUTED)
        if role == Qt.FontRole:
            if column == "server":
                return theme.sans(13, QFont.Bold if row is self.best else QFont.DemiBold)
            return theme.mono(12)
        return None


def _system_servers() -> list[str]:
    from ..net import iface
    return iface.dns_servers()


class LookupModel(QAbstractTableModel):
    COLUMNS = ("server", "answer", "time", "status")

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dnstest.Lookup] = []

    def set_rows(self, rows: list[dnstest.Lookup]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return t(f"dns.lookup.col.{self.COLUMNS[section]}")
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self.rows[index.row()]
        column = self.COLUMNS[index.column()]
        result = item.result
        if role == Qt.DisplayRole:
            if column == "server":
                return (t("dns.router") if item.server.kind == "router" else item.server.name) + \
                    f"  ({item.server.server})"
            if column == "answer":
                return ", ".join(result.addresses[:4]) + (" …" if len(result.addresses) > 4 else "") or "–"
            if column == "time":
                return fmt.ms(result.ms)
            if column == "status":
                return result.rcode or result.error or "–"
        if role == Qt.ForegroundRole:
            if column == "time":
                return _speed_color(result.ms)
            if column == "status":
                return QColor(theme.GOOD if result.rcode == "NOERROR" else theme.WARN if result.rcode
                              else theme.RED)
        if role == Qt.FontRole and column != "server":
            return theme.mono(12)
        return None


class DnsTab(QWidget):
    def __init__(self, live: LiveState) -> None:
        super().__init__()
        self.live = live
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        panel = GlassPanel(radius=18)
        box = QVBoxLayout(panel)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(8)
        head = QHBoxLayout()
        words = QVBoxLayout()
        words.addWidget(label(t("dns.title"), 16, theme.TEXT, QFont.DemiBold))
        words.addWidget(label(t("dns.text"), 12, theme.MUTED, wrap=True))
        head.addLayout(words, 1)
        self.run = button(t("dns.run"), self._run, primary=True)
        head.addWidget(self.run, 0, Qt.AlignTop)
        box.addLayout(head)
        self.bar = Meter(theme.BACKUP, 4)
        box.addWidget(self.bar)
        self.summary = label(t("dns.not_run"), 13, theme.TEXT, wrap=True)
        self.summary.setTextFormat(Qt.RichText)
        box.addWidget(self.summary)
        self.model = DnsModel()
        self.table = _table(self.model, 280)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Fixed)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, self.model.columnCount()):
            self.table.setColumnWidth(column, 150 if column == 1 else 116)
        box.addWidget(self.table)
        box.addWidget(label(t("dns.legend"), 11, theme.DIM, wrap=True))
        layout.addWidget(panel)

        lookup = GlassPanel(radius=18)
        lbox = QVBoxLayout(lookup)
        lbox.setContentsMargins(18, 14, 18, 14)
        lbox.setSpacing(8)
        lbox.addWidget(label(t("dns.lookup"), 16, theme.TEXT, QFont.DemiBold))
        lbox.addWidget(label(t("dns.lookup_text"), 12, theme.MUTED, wrap=True))
        row = QHBoxLayout()
        self.name = field(t("dns.lookup_hint"), "github.com")
        self.name.returnPressed.connect(self._lookup)
        row.addWidget(self.name, 1)
        self.qtype = QComboBox()
        for name in ("A", "AAAA", "CNAME", "TXT", "NS"):
            self.qtype.addItem(name)
        row.addWidget(self.qtype)
        self.lookup_button = button(t("dns.lookup_run"), self._lookup, primary=False)
        row.addWidget(self.lookup_button)
        lbox.addLayout(row)
        self.lookup_summary = label("", 12, theme.MUTED, wrap=True)
        lbox.addWidget(self.lookup_summary)
        self.lookup_model = LookupModel()
        lbox.addWidget(_table(self.lookup_model, 240))
        layout.addWidget(lookup)

        self.job = Job(self._work, self)
        self.job.progress.connect(lambda f: self.bar.set_fraction(f))
        self.job.done.connect(self._done)
        self.job.failed.connect(lambda text: self._done(None, text))
        self.lookup_job = Job(self._lookup_work, self)
        self.lookup_job.done.connect(self._lookup_done)
        self.lookup_job.failed.connect(lambda text: self.lookup_summary.setText(text))

    def _work(self, gateway, report, cancel):
        return dnstest.benchmark(gateway, progress=lambda fraction, server: report(fraction), cancel=cancel)

    def _run(self) -> None:
        if self.job.running:
            self.job.stop()
            return
        self.run.setText(t("dns.stop"))
        self.summary.setText(t("dns.running"))
        self.bar.set_fraction(0)
        self.job.start(self.live.net.gateway if self.live.net else None)

    def _done(self, report: Optional[dnstest.Report], error: str = "") -> None:
        self.run.setText(t("dns.run"))
        self.bar.set_fraction(0)
        if report is None:
            self.summary.setText(t("dns.failed", error=error))
            return
        best, public = report.best, report.best_public
        self.model.set_rows(report.servers, best)
        if report.cancelled:
            self.summary.setText(t("dns.cancelled"))
            return
        parts = []
        if best:
            name = t("dns.router") if best.kind == "router" else best.name
            parts.append(t("dns.summary_best", name=name, ms=fmt.ms(best.cached_ms), first=fmt.ms(best.first_ms)))
        in_use = [s for s in report.servers if s.server in _system_servers()]
        if in_use and best and in_use[0] is not best and in_use[0].score and best.score:
            slower = in_use[0].score / best.score
            if slower >= 1.5:
                parts.append(t("dns.summary_slower", name=t("dns.router") if in_use[0].kind == "router"
                               else in_use[0].name, times=f"{slower:.1f}"))
        if public and public is not best:
            parts.append(t("dns.summary_public", name=public.name, ms=fmt.ms(public.cached_ms)))
        liars = [s for s in report.servers if s.hijacks]
        if liars:
            names = ", ".join(t("dns.router") if s.kind == "router" else s.name for s in liars)
            parts.append(f"<span style='color:{theme.RED}'>{t('dns.summary_hijack', names=names)}</span>")
        if report.system_ms is not None:
            parts.append(t("dns.summary_system", ms=fmt.ms(report.system_ms)))
        self.summary.setText("<br>".join(parts))

    def _lookup_work(self, name, qtype, gateway, report, cancel):
        return dnstest.lookup_everywhere(name, qtype, gateway)

    def _lookup(self) -> None:
        name = self.name.text().strip()
        if not name or self.lookup_job.running:
            return
        self.lookup_summary.setText(t("dns.lookup_running", name=name))
        self.lookup_job.start(name, self.qtype.currentText(), self.live.net.gateway if self.live.net else None)

    def _lookup_done(self, rows: list[dnstest.Lookup]) -> None:
        self.lookup_model.set_rows(rows)
        answers = {tuple(sorted(r.result.addresses)) for r in rows if r.result.ok and r.result.addresses}
        if not answers:
            self.lookup_summary.setText(t("dns.lookup_none"))
        elif len(answers) == 1:
            self.lookup_summary.setText(t("dns.lookup_same"))
        else:
            self.lookup_summary.setText(t("dns.lookup_differ", count=len(answers)))


# --- traceroute ---------------------------------------------------------------------------------------------------

class HopModel(QAbstractTableModel):
    COLUMNS = ("ttl", "address", "name", "best", "avg", "loss", "bar")

    def __init__(self) -> None:
        super().__init__()
        self.hops: list[trace.Hop] = []

    def set_hops(self, hops: list[trace.Hop]) -> None:
        self.beginResetModel()
        self.hops = list(hops)
        self.endResetModel()

    def add(self, hop: trace.Hop) -> None:
        self.beginInsertRows(QModelIndex(), len(self.hops), len(self.hops))
        self.hops.append(hop)
        self.endInsertRows()

    @property
    def peak(self) -> float:
        return max((h.avg or 0 for h in self.hops), default=1.0) or 1.0

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.hops)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return t(f"trace.col.{self.COLUMNS[section]}")
        return None

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        hop = self.hops[index.row()]
        column = self.COLUMNS[index.column()]
        if role == Qt.DisplayRole:
            if column == "ttl":
                return str(hop.ttl)
            if column == "address":
                return hop.addr or "*"
            if column == "name":
                if not hop.addr:
                    return t("trace.silent")
                return hop.name or (t("trace.private") if hop.private else "–")
            if column == "best":
                return fmt.ms(hop.best)
            if column == "avg":
                return fmt.ms(hop.avg)
            if column == "loss":
                return f"{hop.loss * 100:.0f}%" if hop.rtts else "–"
        if role == Qt.UserRole and column == "bar":
            return (hop.avg or 0) / self.peak
        if role == Qt.ForegroundRole:
            if column in ("best", "avg"):
                return _speed_color(hop.avg if column == "avg" else hop.best)
            if column == "loss" and hop.loss > 0:
                return QColor(theme.WARN if hop.addr else theme.DIM)
            if not hop.addr or column in ("ttl", "name"):
                return QColor(theme.MUTED)
        if role == Qt.FontRole and column not in ("name",):
            return theme.mono(12)
        return None


class BarDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option, index) -> None:
        fraction = index.data(Qt.UserRole) or 0.0
        rect = QRectF(option.rect).adjusted(8, 11, -8, -11)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 14))
        painter.drawRoundedRect(rect, 4, 4)
        if fraction > 0:
            painter.setBrush(theme.color(theme.BACKUP, 210))
            painter.drawRoundedRect(QRectF(rect.left(), rect.top(), max(6.0, rect.width() * fraction),
                                           rect.height()), 4, 4)
        painter.restore()


class TraceTab(QWidget):
    QUICK = ("1.1.1.1", "google.com", "wikipedia.org", "github.com", "netflix.com")

    def __init__(self, live: LiveState) -> None:
        super().__init__()
        self.live = live
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        panel = GlassPanel(radius=18)
        box = QVBoxLayout(panel)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(8)
        box.addWidget(label(t("trace.title"), 16, theme.TEXT, QFont.DemiBold))
        box.addWidget(label(t("trace.text"), 12, theme.MUTED, wrap=True))
        row = QHBoxLayout()
        self.host = field(t("trace.hint"), "wikipedia.org")
        self.host.returnPressed.connect(self._run)
        row.addWidget(self.host, 1)
        self.run = button(t("trace.run"), self._run, primary=True)
        row.addWidget(self.run)
        box.addLayout(row)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for host in self.QUICK:
            chips.addWidget(Chip(host, lambda h=host: self._quick(h)))
        self.router_chip = Chip(t("trace.router"), lambda: self._quick(self.live.net.gateway if self.live.net and
                                                                        self.live.net.gateway else "192.168.1.1"))
        chips.addWidget(self.router_chip)
        chips.addStretch(1)
        box.addLayout(chips)
        self.summary = label(t("trace.not_run"), 13, theme.TEXT, wrap=True)
        self.summary.setTextFormat(Qt.RichText)
        box.addWidget(self.summary)
        self.model = HopModel()
        table = _table(self.model, 420)
        table.setItemDelegateForColumn(HopModel.COLUMNS.index("bar"), BarDelegate(table))
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        for column, width in zip(HopModel.COLUMNS, (44, 130, 0, 80, 80, 64, 0)):
            if width:
                table.setColumnWidth(HopModel.COLUMNS.index(column), width)
        header.setSectionResizeMode(HopModel.COLUMNS.index("name"), QHeaderView.Stretch)
        header.setSectionResizeMode(HopModel.COLUMNS.index("bar"), QHeaderView.Stretch)
        box.addWidget(table)
        layout.addWidget(panel)
        self.job = Job(self._work, self)
        self.job.progress.connect(self._hop)
        self.job.done.connect(self._done)
        self.job.failed.connect(lambda text: self._finish(t("trace.failed", error=text)))
        last = live.history.last_trace()
        if last:
            result = trace.TraceResult.from_dict(last)
            self.model.set_hops(result.hops)
            self.host.setText(result.target)
            self.summary.setText(self._describe(result) + f"<br><span style='color:{theme.DIM}'>"
                                 f"{t('trace.from', when=fmt.stamp(result.started)[:16])}</span>")

    def _work(self, host, report, cancel):
        return trace.trace(host, on_hop=report, cancel=cancel)

    def _quick(self, host: str) -> None:
        self.host.setText(host)
        self._run()

    def _run(self) -> None:
        if self.job.running:
            self.job.stop()
            return
        host = self.host.text().strip()
        if not host:
            return
        self.model.set_hops([])
        self.run.setText(t("trace.stop"))
        self.summary.setText(t("trace.running", host=host))
        self.job.start(host)

    def _hop(self, hop: trace.Hop) -> None:
        self.model.add(hop)

    def _done(self, result: trace.TraceResult) -> None:
        self.model.set_hops(result.hops)
        if not result.error and result.hops:
            self.live.history.add_trace(result.started or time.time(), result.target, result.to_dict())
            self.live.devices_changed.emit()          # the map shows the provider's routers
        self._finish(self._describe(result))

    def _finish(self, text: str) -> None:
        self.run.setText(t("trace.run"))
        self.summary.setText(text)

    def _describe(self, result: trace.TraceResult) -> str:
        if result.error:
            return t("trace.unknown_host", host=result.target)
        last = result.hops[-1] if result.hops else None
        if result.reached and last:
            text = t("trace.reached", host=result.target, ip=result.ip, hops=len(result.hops), ms=fmt.ms(last.best))
        else:
            answered = [h for h in result.hops if h.addr]
            text = t("trace.not_reached", host=result.target, hop=answered[-1].ttl if answered else 0)
        jumps = []
        previous = 0.0
        for hop in result.hops:
            if hop.best is not None:
                if hop.best - previous >= 25 and previous:
                    jumps.append(t("trace.jump", ttl=hop.ttl, ms=fmt.ms(hop.best - previous),
                                   name=hop.name or hop.addr))
                previous = hop.best
        if jumps:
            text += f"<br><span style='color:{theme.MUTED}'>{jumps[0]}</span>"
        if result.method == "command":
            text += f"<br><span style='color:{theme.DIM}'>{t('trace.by_command')}</span>"
        return text


class DiagnosticsPage(Page):
    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("diag.title"), t("diag.subtitle"), parent=parent)
        self.tabs = Segmented([("dns", t("diag.dns")), ("trace", t("diag.trace"))], "dns")
        self.actions.addWidget(self.tabs)
        self.stack = QStackedWidget()
        self.dns = DnsTab(live)
        self.trace = TraceTab(live)
        self.stack.addWidget(self.dns)
        self.stack.addWidget(self.trace)
        self.tabs.changed.connect(lambda v: self.stack.setCurrentWidget(self.dns if v == "dns" else self.trace))
        self.layout_.addWidget(self.stack)
        self.layout_.addStretch(1)

    def show_tab(self, key: str) -> None:
        self.tabs.set_value(key, emit=True)

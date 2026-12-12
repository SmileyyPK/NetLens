"""Settings: language, how often to ping and what, when a problem counts as one, automatic scans and speed tests,
notifications, history, running in the background, launch at login and updates."""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from .. import __version__, autostart, fmt, i18n, paths, settings as settings_module, theme
from ..i18n import t
from ..net import ping, raw
from .base import GlassPanel, Page, Segmented, Toggle, button, label
from .state import LiveState


class SettingRow(QWidget):
    def __init__(self, title: str, text: str, control: QWidget, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 8)
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(label(title, 14, theme.TEXT, QFont.DemiBold))
        self.text = label(text, 12, theme.MUTED, wrap=True)
        if text:
            column.addWidget(self.text)
        layout.addLayout(column, 1)
        layout.addSpacing(20)
        layout.addWidget(control, 0, Qt.AlignVCenter)


class SettingsPage(Page):
    language_changed = Signal(str)
    check_updates = Signal()
    monitoring_changed = Signal()

    def __init__(self, live: LiveState, parent: Optional[QWidget] = None) -> None:
        super().__init__(t("settings.title"), t("settings.subtitle"), parent=parent)
        self.live = live
        s = live.settings
        root = self.layout_

        self.panel = GlassPanel(radius=18)
        rows = QVBoxLayout(self.panel)
        rows.setContentsMargins(20, 8, 20, 8)
        rows.setSpacing(0)
        language = Segmented(list(i18n.LANGUAGES.items()), s.language)
        language.changed.connect(self.language_changed.emit)
        rows.addWidget(SettingRow(t("settings.language"), t("settings.language_text"), language))
        rows.addWidget(self._choice("interval", [(f"{v:g}", t("settings.seconds", n=f"{v:g}"))
                                                 for v in settings_module.INTERVALS], float))
        rows.addWidget(self._choice("target", [(v, v) for v in settings_module.TARGETS], str))
        rows.addWidget(self._choice("latency_limit", [(str(v), f"{v} ms") for v in settings_module.LATENCY_LIMITS],
                                    int, monitoring=True))
        rows.addWidget(self._choice("loss_limit", [(str(v), f"{v}%") for v in settings_module.LOSS_LIMITS], int,
                                    monitoring=True))
        rows.addWidget(self._choice("scan_every", [(str(v), t("settings.minutes", n=v) if v else t("settings.off"))
                                                   for v in settings_module.SCAN_EVERY], int))
        rows.addWidget(self._choice("speed_every", [(str(v), t("settings.hours", n=v) if v else t("settings.off"))
                                                    for v in settings_module.SPEED_EVERY], int))
        rows.addWidget(self._choice("retention_days", [(str(v), t("settings.days", n=v))
                                                       for v in settings_module.RETENTION], int))
        root.addWidget(self.panel)

        panel = GlassPanel(radius=18)
        rows = QVBoxLayout(panel)
        rows.setContentsMargins(20, 8, 20, 8)
        rows.setSpacing(0)
        rows.addWidget(self._toggle("notify_devices"))
        rows.addWidget(self._toggle("notify_problems"))
        tray = t("settings.keep_running_text_mac") if sys.platform == "darwin" else t("settings.keep_running_text_win")
        rows.addWidget(self._toggle("keep_running", tray))
        login = Toggle(s.launch_at_login)
        login.toggled.connect(self._login)
        login_text = t("settings.login_text") if getattr(sys, "frozen", False) else t("settings.login_dev")
        rows.addWidget(SettingRow(t("settings.login"), login_text, login))
        clear = button(t("settings.clear"), self.clear_history, primary=False, height=32, color=theme.ERROR_TEXT)
        self.history_row = SettingRow(t("settings.history"), " ", clear)
        rows.addWidget(self.history_row)
        root.addWidget(panel)

        about = GlassPanel(radius=18)
        about_layout = QHBoxLayout(about)
        about_layout.setContentsMargins(20, 14, 20, 14)
        column = QVBoxLayout()
        column.addWidget(label(f"NetLens {__version__}", 14, theme.TEXT, QFont.DemiBold))
        how = t("settings.how", ping=ping.method(), raw=t("settings.raw_yes") if raw.available()
                else t("settings.raw_no_win") if sys.platform.startswith("win") else t("settings.raw_no_mac"))
        column.addWidget(label(how, 12, theme.MUTED, wrap=True))
        self.update_status = label("", 12, theme.MUTED, wrap=True)
        column.addWidget(self.update_status)
        about_layout.addLayout(column, 1)
        about_layout.addWidget(button(t("settings.check_updates"), self.check_updates.emit, primary=False, height=32),
                               0, Qt.AlignTop)
        root.addWidget(about)
        root.addStretch(1)

        self._size_timer = QTimer(self)
        self._size_timer.timeout.connect(self._update_size)
        self._size_timer.start(30_000)
        self._update_size()

    def highlight(self) -> None:
        """Called for `--settings`: briefly outline the settings panel in red."""
        self.panel.set_glow(theme.RED)
        QTimer.singleShot(1600, lambda: self.panel.set_glow(None))

    def _choice(self, name: str, options: list[tuple[str, str]], kind, monitoring: bool = False) -> SettingRow:
        current = getattr(self.live.settings, name)
        value = f"{current:g}" if isinstance(current, float) else str(current)
        control = Segmented(options, value)
        control.changed.connect(lambda v: self._set(name, kind(v), monitoring))
        return SettingRow(t(f"settings.{name}"), t(f"settings.{name}_text"), control)

    def _toggle(self, name: str, text: Optional[str] = None) -> SettingRow:
        toggle = Toggle(getattr(self.live.settings, name))
        toggle.toggled.connect(lambda on: self._set(name, on))
        return SettingRow(t(f"settings.{name}"), text if text is not None else t(f"settings.{name}_text"), toggle)

    def _set(self, name: str, value, monitoring: bool = False) -> None:
        setattr(self.live.settings, name, value)
        self.live.settings.save()
        if monitoring:
            self.monitoring_changed.emit()

    def _login(self, on: bool) -> None:
        self.live.settings.launch_at_login = on
        self.live.settings.save()
        autostart.set_enabled(on)

    def _update_size(self) -> None:
        path = paths.history_path()
        size = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                size += path.with_name(path.name + suffix).stat().st_size
            except OSError:
                pass
        oldest = self.live.history.oldest()
        since = fmt.stamp(oldest)[:16] if oldest else "–"
        self.history_row.text.setText(t("settings.history_text", size=fmt.size(size), since=since, path=str(path)))

    def set_update_status(self, text: str) -> None:
        self.update_status.setText(text)

    def clear_history(self) -> None:
        answer = QMessageBox.question(self, t("settings.clear"), t("settings.clear_confirm"),
                                      QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer == QMessageBox.Yes:
            self.live.history.clear()
            self.live.events_changed.emit()
            self._update_size()

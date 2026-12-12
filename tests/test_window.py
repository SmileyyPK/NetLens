"""The window without a real screen: every page builds and refreshes with data, in English and Polish."""

import time
import unittest
from unittest import mock

import pytest

from netlens.engine import devices as device_book
from netlens.engine.history import History, PingRow, TrafficRow
from netlens.monitor import ScanDone, Snapshot, SpeedDone
from netlens.net.iface import NetInfo
from netlens.net.scan import Device, ScanResult
from netlens.net.speed import SpeedResult
from netlens.net.traffic import AppTraffic, Rates
from netlens.settings import Settings

NET = NetInfo("en0", "192.168.1.159", "255.255.255.0", "192.168.1.1", "D2:00:3E:6A:1E:26")


def fill(history: History, now: float) -> None:
    for minute in range(30):
        ts = int(now // 60 * 60) - (30 - minute) * 60
        history.add_ping([PingRow(ts, "gateway", 30, 0, 3.0, 2.0, 6.0, 0.5),
                          PingRow(ts, "internet", 30, 6 if minute == 20 else 0, 12.0, 9.0, 30.0, 2.0)])
        history.add_traffic([TrafficRow(ts, 600_000, 90_000, 2_000_000, 300_000)])
    pid = history.open_problem(now - 600, "loss")
    history.close_problem(pid, now - 540, "loss", 20.0, 40.0)
    history.add_event("problem", "loss", {"start": now - 600, "end": now - 540, "loss": 20.0, "devices": ["x"]},
                      ts=now - 540)


@pytest.mark.usefixtures("qapp")
class WindowTest(unittest.TestCase):
    def make(self, language):
        from netlens import i18n
        from netlens.ui.state import LiveState
        from netlens.ui.window import SECTIONS, MainWindow
        i18n.set_language(language)
        now = time.time()
        history = History(":memory:")
        fill(history, now)
        live = LiveState(Settings(language=language), history)
        router = Device("192.168.1.1", mac="04:92:26:65:14:40", names={"upnp": "RT-AC1200G+"}, kind="router",
                        is_gateway=True, rtt=3.0)
        tv = Device("192.168.1.30", mac="AC:5A:F0:00:00:01", names={"mdns": "Living room TV"}, kind="tv",
                    ports=[80, 8009])
        result = ScanResult(NET, [router, tv], now - 5, 4.0, "system")
        applied = device_book.apply(history, result, ts=now - 5)
        with mock.patch.object(Settings, "save"):
            window = MainWindow(live, "")
            window.show()
            live.set_network(NET, applied.network)
            live.scan_finished(ScanDone(result, applied))
            for i in range(6):
                live.add(Snapshot(now - 12 + i * 2, {"gateway": 3.0, "internet": 11.0 + i, "backup": 14.0},
                                  Rates(50_000, 9_000), Rates(400_000, 60_000),
                                  [AppTraffic("Browser", 40_000, 5_000, 4, ["1.1.1.1"])]))
            speed = SpeedResult(now - 60, 180e6, 25e6, 11.0, 2.0, 40.0, "WAW", "PL", "", 200_000_000)
            history.add_speed(speed, auto=False, network=applied.network)
            live.speed_finished(SpeedDone(speed))
            for key in SECTIONS:
                window.show_section(key)
                self.assertIs(window.stack.currentWidget(), window.pages[key])
            window.pages["timeline"].range.set_value("1h", emit=True)
            window.open_device(tv.key)
            self.assertEqual(window.section, "devices")
            window.pages["devices"].mode.set_value("all", emit=True)
            window.build()   # a language change rebuilds in place
            window.quit_on_close = True
            window.hide()
        return window, live

    def test_english_and_polish(self):
        for language in ("en", "pl"):
            with self.subTest(language=language):
                _window, live = self.make(language)
                self.assertEqual(len(live.devices), 2)
                self.assertIsNotNone(live.score())

    def test_event_texts(self):
        from netlens.engine.history import Event
        from netlens.ui.texts import describe_event
        new = Event(1, 0, "new_device", "Living room TV", {"ip": "192.168.1.30", "vendor": "Samsung"})
        self.assertEqual(describe_event(new), "New device: Living room TV (192.168.1.30 · Samsung)")
        problem = Event(2, 0, "problem", "outage", {"start": 100, "end": 190})
        self.assertTrue(describe_event(problem).startswith("Internet outage for 1m 30s"))


def test_csv_export(qapp, tmp_path):
    from netlens.ui.state import LiveState
    from netlens.ui.timeline import export_csv
    now = time.time()
    history = History(":memory:")
    fill(history, now)
    live = LiveState(Settings(), history)
    files = export_csv(live, tmp_path / "netlens.csv", now - 3600, now)
    text = (tmp_path / "netlens.csv").read_text(encoding="utf-8")
    assert text.lstrip("\ufeff").startswith("timestamp,")       # the BOM lets Excel read UTF-8
    assert len(text.splitlines()) > 20
    assert (tmp_path / "netlens-problems.csv").exists()
    assert files


def test_chart_axis_has_room_for_long_labels(qapp):
    from netlens import fmt
    from netlens.ui.charts import LineChart, Series
    chart = LineChart(axis=True)
    chart.value_format = lambda v: fmt.rate(v).replace("/s", "")
    chart.set_data([Series([900_000.0, 950_000.0], "#ffffff")], [0, 1], None, 0, 1)
    assert chart.plot_rect().left() > 60

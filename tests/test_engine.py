"""Problem detection, the quality score, minute rows, history and how scans become known devices."""

import tempfile
import time
import unittest
from pathlib import Path

from netlens.engine import devices
from netlens.engine.history import History, PingRow, TrafficRow
from netlens.engine.quality import Limits, LiveQuality, MinuteAggregator, ProblemDetector, score, summarize
from netlens.net.iface import NetInfo
from netlens.net.scan import Device, ScanResult
from netlens.settings import Settings, backup_target

OK = {"gateway": 3.0, "internet": 10.0, "backup": 12.0}


def run(detector, rounds, start=1000.0, step=2.0):
    changes = []
    for i, results in enumerate(rounds):
        changes += detector.update(start + i * step, results)
    return changes


class DetectorTest(unittest.TestCase):
    def test_outage_starts_after_three_rounds_and_ends_after_calm(self):
        detector = ProblemDetector()
        down = {"gateway": 3.0, "internet": None, "backup": None}
        changes = run(detector, [OK] * 5 + [down] * 5 + [OK] * 10)
        self.assertEqual([(c.what, c.kind) for c in changes], [("start", "outage"), ("end", "outage")])
        self.assertEqual(changes[0].start, 1000 + 7 * 2)          # the third lost round in a row
        self.assertEqual(changes[1].end, 1000 + 9 * 2)            # the last bad round

    def test_router_down_is_lan(self):
        detector = ProblemDetector()
        lan = {"gateway": None, "internet": None, "backup": None}
        changes = run(detector, [OK] * 3 + [lan] * 4)
        self.assertEqual([(c.what, c.kind) for c in changes], [("start", "lan")])
        self.assertEqual(detector.finish(2000).what, "end")
        self.assertIsNone(detector.finish(2001))

    def test_one_target_lost_is_not_an_outage(self):
        detector = ProblemDetector()
        changes = run(detector, [{"gateway": 3.0, "internet": None, "backup": 12.0}] * 10)
        self.assertEqual([c.kind for c in changes if c.what == "start"], [])

    def test_loss_and_latency(self):
        detector = ProblemDetector(Limits(loss=5))
        lossy = [OK if i % 5 else {"gateway": 3.0, "internet": None, "backup": None} for i in range(30)]
        self.assertIn(("start", "loss"), [(c.what, c.kind) for c in run(detector, lossy)])
        detector = ProblemDetector(Limits(latency=150))
        slow = [{"gateway": 3.0, "internet": 300.0, "backup": 280.0}] * 10
        self.assertEqual([(c.what, c.kind) for c in run(detector, slow)], [("start", "latency")])

    def test_problem_escalates(self):
        detector = ProblemDetector(Limits(latency=150))
        slow = {"gateway": 3.0, "internet": 300.0, "backup": 280.0}
        down = {"gateway": 3.0, "internet": None, "backup": None}
        changes = run(detector, [slow] * 6 + [down] * 4)
        self.assertEqual([(c.what, c.kind) for c in changes], [("start", "latency"), ("update", "outage")])


class QualityTest(unittest.TestCase):
    def test_summarize_and_score(self):
        stats = summarize([10.0, None, 14.0, 12.0])
        self.assertEqual((stats.sent, stats.loss, stats.avg, stats.jitter), (4, 25.0, 12.0, 3.0))
        good = summarize([10.0] * 20)
        self.assertEqual(score(good, good), 100)
        self.assertLess(score(good, summarize([10.0, None] * 10)), 60)
        self.assertIsNone(score(good, summarize([])))
        self.assertEqual(score(good, summarize([None] * 5)), 0)

    def test_speed_test_rounds_do_not_count(self):
        live = LiveQuality()
        now = time.time()
        for i in range(10):
            live.add(now - 20 + i, {"internet": 10.0})
        for i in range(10):
            live.add(now - 10 + i, {"internet": 400.0}, loaded=True)
        self.assertEqual(live.stats("internet", 60, now).avg, 10.0)
        self.assertEqual(len(live.series("internet", 60, now)[0]), 20)   # still in the chart

    def test_minutes(self):
        aggregator = MinuteAggregator()
        aggregator.add(60.0, {"internet": 10.0, "gateway": 2.0})
        aggregator.add(70.0, {"internet": None, "gateway": 4.0})
        aggregator.add(125.0, {"internet": 9.0})
        rows = aggregator.take(now=130.0)
        self.assertEqual(sorted((r.ts, r.target, r.sent, r.lost) for r in rows),
                         [(60, "gateway", 2, 0), (60, "internet", 2, 1)])
        self.assertEqual(len(aggregator.take(now=130.0, everything=True)), 1)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.history = History(":memory:")

    def test_rows_problems_events(self):
        h = self.history
        h.add_ping([PingRow(60, "internet", 30, 3, 12.0, 9.0, 20.0, 1.5)])
        h.add_traffic([TrafficRow(60, 1000, 200, 5000, 900)])
        self.assertEqual(h.ping_rows(0, 100)[0].loss, 10.0)
        self.assertEqual(h.traffic_rows(0, 100)[0].router_down, 5000)
        pid = h.open_problem(100.0, "outage")
        self.assertIsNone(h.problems(0, 200)[0].end)
        h.close_problem(pid, 160.0, "outage", 100.0, None)
        problem = h.problems(0, 200)[0]
        self.assertEqual((problem.kind, problem.duration), ("outage", 60.0))
        h.add_event("new_device", "AA:BB", {"ip": "192.168.1.5"}, ts=150.0)
        self.assertEqual(h.events(kinds=["new_device"])[0].detail["ip"], "192.168.1.5")
        self.assertEqual(h.oldest(), 60)
        h.clear()
        self.assertEqual(h.ping_rows(0, 100), [])

    def test_file_survives_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "history.sqlite3"
            history = History(path)
            history.add_event("network", "net", {})
            history.close()
            again = History(path)
            self.assertEqual(len(again.events()), 1)
            again.close()                       # Windows cannot delete an open database


def scan(*devs, ts=None):
    net = NetInfo("en0", "192.168.1.159", "255.255.255.0", "192.168.1.1", "D2:00:3E:6A:1E:26")
    return ScanResult(net, list(devs), ts or time.time(), 3.0, "system")


ROUTER = Device("192.168.1.1", mac="04:92:26:65:14:40", names={"upnp": "RT-AC1200G+"}, kind="router",
                is_gateway=True)


class DevicesTest(unittest.TestCase):
    def test_first_scan_reports_nothing_new_then_new_devices(self):
        history = History(":memory:")
        me = Device("192.168.1.159", mac="D2:00:3E:6A:1E:26", names={"self": "Laptop"}, is_self=True)
        first = devices.apply(history, scan(ROUTER, me), ts=1000)
        self.assertEqual((first.network, first.first_scan, first.new), ("04:92:26:65:14:40", True, []))
        tv = Device("192.168.1.30", mac="AC:5A:F0:00:00:01", names={"mdns": "Living room TV"}, kind="tv")
        second = devices.apply(history, scan(ROUTER, me, tv), ts=2000)
        self.assertEqual([row.name for row in second.new], ["Living room TV"])
        self.assertEqual(len(history.devices(second.network)), 3)
        self.assertEqual(sorted(history.active_between(second.network, 1500, 2500)), sorted(second.online))

    def test_merge_keeps_names_and_choices(self):
        history = History(":memory:")
        tv = Device("192.168.1.30", mac="AC:5A:F0:00:00:01", names={"mdns": "TV"}, kind="tv")
        applied = devices.apply(history, scan(ROUTER, tv), ts=1000)
        history.rename_device(applied.network, tv.key, "Bedroom TV")
        history.set_device_kind(applied.network, tv.key, "console")
        again = Device("192.168.1.31", mac="AC:5A:F0:00:00:01", ports=[80])
        devices.apply(history, scan(ROUTER, again), ts=2000)
        row = next(r for r in history.devices(applied.network) if r.key == tv.key)
        self.assertEqual((row.label, row.kind, row.ip, row.first_seen), ("Bedroom TV", "console", "192.168.1.31",
                                                                         1000))
        self.assertEqual(row.data["names"]["mdns"], "TV")


class SettingsTest(unittest.TestCase):
    def test_round_trip_and_bad_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            Settings(language="pl", interval=5.0, scan_every=15).save(path)
            loaded = Settings.load(path)
            self.assertEqual((loaded.language, loaded.interval, loaded.scan_every), ("pl", 5.0, 15))
            path.write_text('{"interval": 0.01, "language": "xx", "keep_running": "yes", "loss_limit": true}')
            loaded = Settings.load(path)
            self.assertEqual((loaded.interval, loaded.language, loaded.keep_running, loaded.loss_limit),
                             (2.0, "en", True, 5))
            path.write_text("not json")
            self.assertEqual(Settings.load(path), Settings())

    def test_backup_target_is_another_company(self):
        self.assertEqual(backup_target("1.1.1.1"), "8.8.8.8")
        self.assertEqual(backup_target("8.8.8.8"), "1.1.1.1")

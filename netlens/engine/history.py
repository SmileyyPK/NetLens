"""Everything NetLens remembers, in one SQLite database (WAL mode, safe to use from the monitor thread and the
window at the same time).

    ping       per minute and target: pings sent, lost, average / min / max delay and jitter
    traffic    per minute: bytes down / up of this computer and, when the router tells, of the whole home
    apps       per minute: the programs of this computer that used the network (top 12)
    speed      every speed test
    networks   every network NetLens has been on (identified by the router's MAC address)
    devices    every device seen per network, with the name the user gave it
    presence   which devices were online at each scan (the device lanes of the timeline)
    problems   periods with an outage, packet loss or high delay
    events     new devices, network changes and finished problems, for the log and notifications
    traces     the last traceroutes (the map shows the route to the internet)
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS ping (ts INTEGER, target TEXT, sent INTEGER, lost INTEGER, avg REAL, min REAL, max REAL,
    jitter REAL, PRIMARY KEY (ts, target));
CREATE TABLE IF NOT EXISTS traffic (ts INTEGER PRIMARY KEY, down INTEGER, up INTEGER, router_down INTEGER,
    router_up INTEGER);
CREATE TABLE IF NOT EXISTS apps (ts INTEGER, app TEXT, down INTEGER, up INTEGER, PRIMARY KEY (ts, app));
CREATE TABLE IF NOT EXISTS speed (ts REAL PRIMARY KEY, down REAL, up REAL, ping REAL, jitter REAL, loaded REAL,
    server TEXT, used INTEGER, auto INTEGER, network TEXT);
CREATE TABLE IF NOT EXISTS networks (id TEXT PRIMARY KEY, name TEXT, cidr TEXT, gateway TEXT, first_seen REAL,
    last_seen REAL, scans INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS devices (network TEXT, key TEXT, mac TEXT, ip TEXT, vendor TEXT, name TEXT,
    custom_name TEXT, kind TEXT, first_seen REAL, last_seen REAL, data TEXT, PRIMARY KEY (network, key));
CREATE TABLE IF NOT EXISTS presence (ts REAL, network TEXT, keys TEXT, PRIMARY KEY (ts, network));
CREATE TABLE IF NOT EXISTS problems (id INTEGER PRIMARY KEY AUTOINCREMENT, start REAL, end REAL, kind TEXT,
    loss REAL, latency REAL, network TEXT);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, subject TEXT,
    detail TEXT);
CREATE TABLE IF NOT EXISTS traces (ts REAL PRIMARY KEY, target TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS events_ts ON events (ts);
CREATE INDEX IF NOT EXISTS problems_start ON problems (start);
"""


@dataclass
class PingRow:
    ts: int
    target: str
    sent: int
    lost: int
    avg: Optional[float]
    min: Optional[float]
    max: Optional[float]
    jitter: Optional[float]

    @property
    def loss(self) -> float:
        return self.lost / self.sent * 100 if self.sent else 0.0


@dataclass
class TrafficRow:
    ts: int
    down: int
    up: int
    router_down: Optional[int] = None
    router_up: Optional[int] = None


@dataclass
class SpeedRow:
    ts: float
    down: Optional[float]
    up: Optional[float]
    ping: Optional[float]
    jitter: Optional[float]
    loaded: Optional[float]
    server: str
    used: int
    auto: bool


@dataclass
class DeviceRow:
    network: str
    key: str
    mac: Optional[str]
    ip: str
    vendor: Optional[str]
    name: str
    custom_name: str
    kind: str
    first_seen: float
    last_seen: float
    data: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        return self.custom_name or self.name or self.data.get("model") or self.vendor or self.ip


@dataclass
class Problem:
    id: int
    start: float
    end: Optional[float]
    kind: str                     # lan | outage | loss | latency
    loss: Optional[float]         # worst packet loss in %
    latency: Optional[float]      # worst average delay in ms
    network: str = ""

    @property
    def duration(self) -> float:
        return (self.end or time.time()) - self.start


@dataclass
class Event:
    id: int
    ts: float
    kind: str                     # problem | new_device | network | speed
    subject: str
    detail: dict


class History:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        with self._lock:
            if self.path != ":memory:":
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)
            self.db.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self.db.close()
            except sqlite3.Error:
                pass

    def _write(self, sql: str, rows: Iterable[tuple] | tuple = ()) -> int:
        with self._lock:
            try:
                if isinstance(rows, tuple):
                    cursor = self.db.execute(sql, rows)
                else:
                    cursor = self.db.executemany(sql, list(rows))
                self.db.commit()
                return cursor.lastrowid or 0
            except sqlite3.Error:
                return 0

    def _read(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            try:
                return self.db.execute(sql, args).fetchall()
            except sqlite3.Error:
                return []

    # --- writing --------------------------------------------------------------------------------------------

    def add_ping(self, rows: Iterable[PingRow]) -> None:
        self._write("INSERT OR REPLACE INTO ping VALUES (?,?,?,?,?,?,?,?)",
                    ((r.ts, r.target, r.sent, r.lost, r.avg, r.min, r.max, r.jitter) for r in rows))

    def add_traffic(self, rows: Iterable[TrafficRow]) -> None:
        self._write("INSERT OR REPLACE INTO traffic VALUES (?,?,?,?,?)",
                    ((r.ts, r.down, r.up, r.router_down, r.router_up) for r in rows))

    def add_apps(self, rows: Iterable[tuple[int, str, int, int]]) -> None:
        self._write("INSERT OR REPLACE INTO apps VALUES (?,?,?,?)", rows)

    def add_speed(self, result, auto: bool, network: str = "") -> None:
        self._write("INSERT OR REPLACE INTO speed VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (result.ts, result.down, result.up, result.ping, result.jitter, result.loaded,
                     result.server, result.used, int(auto), network))

    def add_event(self, kind: str, subject: str, detail: Optional[dict] = None, ts: Optional[float] = None) -> Event:
        ts = ts or time.time()
        detail = detail or {}
        rowid = self._write("INSERT INTO events (ts, kind, subject, detail) VALUES (?,?,?,?)",
                            (ts, kind, subject, json.dumps(detail, ensure_ascii=False)))
        return Event(rowid, ts, kind, subject, detail)

    def open_problem(self, start: float, kind: str, network: str = "") -> int:
        return self._write("INSERT INTO problems (start, end, kind, loss, latency, network) VALUES (?,?,?,?,?,?)",
                           (start, None, kind, None, None, network))

    def close_problem(self, problem_id: int, end: float, kind: str, loss: Optional[float],
                      latency: Optional[float]) -> None:
        self._write("UPDATE problems SET end=?, kind=?, loss=?, latency=? WHERE id=?",
                    (end, kind, loss, latency, problem_id))

    def close_open_problems(self, end: Optional[float] = None) -> None:
        """At start-up: a problem still open from the last run ended when NetLens stopped watching."""
        rows = self._read("SELECT id, start FROM problems WHERE end IS NULL")
        for problem_id, start in rows:
            last = self._read("SELECT MAX(ts) FROM ping WHERE ts >= ?", (int(start),))
            stop = (last[0][0] + 60) if last and last[0][0] else (end or start + 60)
            self._write("UPDATE problems SET end=? WHERE id=?", (max(start + 1, stop), problem_id))

    def add_trace(self, ts: float, target: str, data: dict) -> None:
        self._write("INSERT OR REPLACE INTO traces VALUES (?,?,?)", (ts, target, json.dumps(data)))
        self._write("DELETE FROM traces WHERE ts NOT IN (SELECT ts FROM traces ORDER BY ts DESC LIMIT 20)")

    # --- networks and devices ----------------------------------------------------------------------------------

    def touch_network(self, network_id: str, name: str, cidr: str, gateway: str, ts: float) -> int:
        """Records a scan of this network; returns how many scans it had before."""
        rows = self._read("SELECT scans FROM networks WHERE id=?", (network_id,))
        before = rows[0][0] if rows else 0
        if rows:
            self._write("UPDATE networks SET name=?, cidr=?, gateway=?, last_seen=?, scans=scans+1 WHERE id=?",
                        (name, cidr, gateway, ts, network_id))
        else:
            self._write("INSERT INTO networks VALUES (?,?,?,?,?,?,1)", (network_id, name, cidr, gateway, ts, ts))
        return before

    def networks(self) -> list[tuple[str, str, str, float, int]]:
        return [(r[0], r[1], r[2], r[3], r[4]) for r in
                self._read("SELECT id, name, cidr, last_seen, scans FROM networks ORDER BY last_seen DESC")]

    def devices(self, network: str) -> list[DeviceRow]:
        rows = self._read("SELECT network, key, mac, ip, vendor, name, custom_name, kind, first_seen, last_seen, data"
                          " FROM devices WHERE network=?", (network,))
        return [DeviceRow(*r[:10], data=json.loads(r[10] or "{}")) for r in rows]

    def save_devices(self, rows: Iterable[DeviceRow]) -> None:
        self._write("INSERT OR REPLACE INTO devices VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    ((d.network, d.key, d.mac, d.ip, d.vendor, d.name, d.custom_name, d.kind, d.first_seen,
                      d.last_seen, json.dumps(d.data, ensure_ascii=False)) for d in rows))

    def rename_device(self, network: str, key: str, name: str) -> None:
        self._write("UPDATE devices SET custom_name=? WHERE network=? AND key=?", (name.strip(), network, key))

    def set_device_kind(self, network: str, key: str, kind: str) -> None:
        """A kind chosen by the user; later scans keep it (data.kind_set)."""
        rows = self._read("SELECT data FROM devices WHERE network=? AND key=?", (network, key))
        data = json.loads(rows[0][0] or "{}") if rows else {}
        data["kind_set"] = True
        self._write("UPDATE devices SET kind=?, data=? WHERE network=? AND key=?",
                    (kind, json.dumps(data, ensure_ascii=False), network, key))

    def forget_device(self, network: str, key: str) -> None:
        self._write("DELETE FROM devices WHERE network=? AND key=?", (network, key))

    def add_presence(self, ts: float, network: str, keys: list[str]) -> None:
        self._write("INSERT OR REPLACE INTO presence VALUES (?,?,?)", (ts, network, json.dumps(keys)))

    def presence(self, network: str, start: float, end: float) -> list[tuple[float, list[str]]]:
        rows = self._read("SELECT ts, keys FROM presence WHERE network=? AND ts BETWEEN ? AND ? ORDER BY ts",
                          (network, start, end))
        return [(ts, json.loads(keys)) for ts, keys in rows]

    def active_between(self, network: str, start: float, end: float, slack: float = 600) -> list[str]:
        """Devices seen online during [start, end] (or by the last scan before it, up to `slack` seconds)."""
        rows = self.presence(network, start, end)
        before = self._read("SELECT ts, keys FROM presence WHERE network=? AND ts < ? AND ts >= ? "
                            "ORDER BY ts DESC LIMIT 1", (network, start, start - slack))
        keys: list[str] = []
        for _ts, items in ([(b[0], json.loads(b[1])) for b in before] + rows):
            for key in items:
                if key not in keys:
                    keys.append(key)
        return keys

    # --- reading ------------------------------------------------------------------------------------------------

    def ping_rows(self, start: float, end: float, target: Optional[str] = None) -> list[PingRow]:
        sql = "SELECT ts, target, sent, lost, avg, min, max, jitter FROM ping WHERE ts BETWEEN ? AND ?"
        args: tuple = (int(start), int(end))
        if target:
            sql += " AND target=?"
            args += (target,)
        return [PingRow(*r) for r in self._read(sql + " ORDER BY ts", args)]

    def traffic_rows(self, start: float, end: float) -> list[TrafficRow]:
        return [TrafficRow(*r) for r in self._read("SELECT ts, down, up, router_down, router_up FROM traffic "
                                                   "WHERE ts BETWEEN ? AND ? ORDER BY ts", (int(start), int(end)))]

    def top_apps(self, start: float, end: float, limit: int = 8) -> list[tuple[str, int, int]]:
        rows = self._read("SELECT app, SUM(down), SUM(up) FROM apps WHERE ts BETWEEN ? AND ? GROUP BY app "
                          "ORDER BY SUM(down) + SUM(up) DESC LIMIT ?", (int(start), int(end), limit))
        return [(r[0], int(r[1] or 0), int(r[2] or 0)) for r in rows]

    def speed_rows(self, start: float = 0, end: float = 4e9, limit: int = 500) -> list[SpeedRow]:
        rows = self._read("SELECT ts, down, up, ping, jitter, loaded, server, used, auto FROM speed "
                          "WHERE ts BETWEEN ? AND ? ORDER BY ts DESC LIMIT ?", (start, end, limit))
        return [SpeedRow(*r[:8], auto=bool(r[8])) for r in rows]

    def problems(self, start: float, end: float) -> list[Problem]:
        rows = self._read("SELECT id, start, end, kind, loss, latency, network FROM problems "
                          "WHERE start <= ? AND (end IS NULL OR end >= ?) ORDER BY start", (end, start))
        return [Problem(*r[:6], network=r[6] or "") for r in rows]

    def events(self, limit: int = 200, kinds: Optional[Iterable[str]] = None, start: float = 0,
               end: float = 4e9) -> list[Event]:
        sql = "SELECT id, ts, kind, subject, detail FROM events WHERE ts BETWEEN ? AND ?"
        args: tuple = (start, end)
        if kinds:
            kinds = list(kinds)
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += tuple(kinds)
        rows = self._read(sql + " ORDER BY ts DESC, id DESC LIMIT ?", args + (limit,))
        return [Event(r[0], r[1], r[2], r[3], json.loads(r[4] or "{}")) for r in rows]

    def last_trace(self, target: Optional[str] = None) -> Optional[dict]:
        sql = "SELECT data FROM traces"
        args: tuple = ()
        if target:
            sql += " WHERE target=?"
            args = (target,)
        rows = self._read(sql + " ORDER BY ts DESC LIMIT 1", args)
        return json.loads(rows[0][0]) if rows else None

    def oldest(self) -> Optional[float]:
        rows = self._read("SELECT MIN(ts) FROM ping")
        return float(rows[0][0]) if rows and rows[0][0] else None

    # --- upkeep ------------------------------------------------------------------------------------------------

    def prune(self, days: int) -> None:
        cutoff = time.time() - days * 86400
        for table in ("ping", "traffic", "apps", "presence"):
            self._write(f"DELETE FROM {table} WHERE ts < ?", (cutoff,))
        self._write("DELETE FROM events WHERE ts < ?", (cutoff,))
        self._write("DELETE FROM problems WHERE end IS NOT NULL AND end < ?", (cutoff,))
        self._write("DELETE FROM speed WHERE ts < ?", (time.time() - max(days, 90) * 86400,))

    def clear(self) -> None:
        """Deletes the history; devices and their names stay (they are knowledge, not history)."""
        for table in ("ping", "traffic", "apps", "speed", "presence", "problems", "events", "traces"):
            self._write(f"DELETE FROM {table}")
        with self._lock:
            try:
                self.db.execute("VACUUM")
            except sqlite3.Error:
                pass

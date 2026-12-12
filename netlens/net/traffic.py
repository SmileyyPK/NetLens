"""How much is being downloaded and uploaded right now, at three levels:

- this computer:   the interface counters (psutil), every second;
- its programs:    macOS `nettop` gives bytes per process without administrator rights; Windows does not share
                   per-process bytes with normal programs, so there NetLens shows each program's open connections;
- the whole home:  the router's own WAN counters over UPnP (GetTotalBytesReceived/Sent), when the router
                   offers them, which counts every device together. No computer on the network can see another
                   device's traffic by itself: it never passes through it.
"""

from __future__ import annotations

import io
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

import psutil

from . import discover


@dataclass
class Rates:
    down: float = 0.0          # bytes per second
    up: float = 0.0


class InterfaceMeter:
    """Bytes per second through one interface (or all of them when the name is unknown)."""

    def __init__(self, interface: str = "") -> None:
        self.interface = interface
        self._last: Optional[tuple[float, int, int]] = None

    def _counters(self) -> Optional[tuple[int, int]]:
        try:
            if self.interface:
                stats = psutil.net_io_counters(pernic=True).get(self.interface)
                if stats:
                    return stats.bytes_recv, stats.bytes_sent
            stats = psutil.net_io_counters()
            return (stats.bytes_recv, stats.bytes_sent) if stats else None
        except (OSError, RuntimeError):
            return None

    def sample(self) -> Optional[Rates]:
        counters = self._counters()
        now = time.monotonic()
        if counters is None:
            return None
        last, self._last = self._last, (now, *counters)
        if last is None or now <= last[0]:
            return None
        elapsed = now - last[0]
        return Rates(max(0, counters[0] - last[1]) / elapsed, max(0, counters[1] - last[2]) / elapsed)


# --- programs ----------------------------------------------------------------------------------------------------

@dataclass
class AppTraffic:
    name: str
    down: float = 0.0              # bytes per second (macOS); 0 on Windows
    up: float = 0.0
    connections: int = 0
    remotes: list[str] = field(default_factory=list)
    pids: list[int] = field(default_factory=list)


def parse_nettop(text: str) -> dict[tuple[str, int], tuple[int, int]]:
    """`nettop -P -L 1 -x -J bytes_in,bytes_out` CSV -> (name, pid) -> (bytes in, bytes out) since the process began."""
    result = {}
    for line in (text or "").splitlines():
        parts = line.rstrip(",").split(",")
        if len(parts) < 3 or parts[1] == "bytes_in":
            continue
        match = re.match(r"^(.*)\.(\d+)$", parts[0])
        if not match:
            continue
        try:
            result[(match.group(1), int(match.group(2)))] = (int(parts[1]), int(parts[2]))
        except ValueError:
            continue
    return result


class NettopStream:
    """One long-running `nettop -L 0 -s 2` (macOS) whose CSV blocks are read as they arrive; starting nettop for
    every sample would cost 5 seconds each time, because it waits before exiting."""

    def __init__(self, interval: int = 2) -> None:
        self.interval = interval
        self.blocks: list[tuple[float, dict]] = []      # the last two complete blocks
        self.process = None
        self._lock = threading.Lock()

    def start(self) -> bool:
        """nettop writes to a pipe in large buffered chunks, so it gets a pseudo-terminal and flushes every line."""
        if self.process is not None:
            return self.process.poll() is None
        try:
            import pty
            master, slave = pty.openpty()
            self.process = subprocess.Popen(
                ["nettop", "-P", "-L", "0", "-s", str(self.interval), "-x", "-J", "bytes_in,bytes_out"],
                stdout=slave, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, close_fds=True)
            os.close(slave)
        except (OSError, ImportError):
            self.process = None
            return False
        threading.Thread(target=self._read, args=(master,), name="nettop", daemon=True).start()
        return True

    def _read(self, master: int) -> None:
        current: list[str] = []
        try:
            with io.open(master, "r", errors="replace", newline="") as stream:
                for line in stream:
                    line = line.rstrip("\r\n")
                    if line.endswith(",bytes_in,bytes_out,"):
                        if current:
                            block = parse_nettop("\n".join(current))
                            with self._lock:
                                self.blocks = (self.blocks + [(time.monotonic(), block)])[-2:]
                        current = []
                    else:
                        current.append(line)
        except OSError:
            pass                       # the pty closes when nettop stops

    def latest(self) -> Optional[tuple[tuple[float, dict], tuple[float, dict]]]:
        with self._lock:
            return (self.blocks[0], self.blocks[1]) if len(self.blocks) == 2 else None

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(2)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None


class AppMeter:
    """Per-program traffic: rates from nettop on macOS, open connections elsewhere."""

    def __init__(self) -> None:
        self.stream: Optional[NettopStream] = NettopStream() if sys.platform == "darwin" else None
        self.bytes_supported = bool(self.stream and self.stream.start())

    def stop(self) -> None:
        if self.stream:
            self.stream.stop()

    def sample(self) -> list[AppTraffic]:
        if self.bytes_supported:
            return self._sample_nettop()
        return self._sample_connections()

    def _sample_nettop(self) -> list[AppTraffic]:
        pair = self.stream.latest()
        if pair is None:
            return []
        (before_time, before), (now, counters) = pair
        elapsed = max(0.001, now - before_time)
        apps: dict[str, AppTraffic] = {}
        for (name, pid), (down, up) in counters.items():
            app = apps.setdefault(name, AppTraffic(name))
            app.pids.append(pid)
            if (name, pid) in before:
                old = before[(name, pid)]
                app.down += max(0, down - old[0]) / elapsed
                app.up += max(0, up - old[1]) / elapsed
        return sorted(apps.values(), key=lambda a: a.down + a.up, reverse=True)

    def _sample_connections(self) -> list[AppTraffic]:
        try:
            connections = psutil.net_connections(kind="inet")
        except (psutil.AccessDenied, OSError, RuntimeError):
            return []
        by_pid: dict[int, list] = defaultdict(list)
        for conn in connections:
            if conn.raddr and conn.pid:
                by_pid[conn.pid].append(conn)
        apps: dict[str, AppTraffic] = {}
        for pid, items in by_pid.items():
            try:
                name = psutil.Process(pid).name()
            except (psutil.Error, OSError):
                continue
            if name.lower().endswith(".exe"):
                name = name[:-4]
            app = apps.setdefault(name, AppTraffic(name))
            app.pids.append(pid)
            app.connections += len(items)
            for conn in items:
                remote = conn.raddr.ip
                if remote not in app.remotes and not remote.startswith(("127.", "::1")):
                    app.remotes.append(remote)
        return sorted(apps.values(), key=lambda a: a.connections, reverse=True)


# --- the router -------------------------------------------------------------------------------------------------

WAN_COMMON = "urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1"
WRAP = 2 ** 32           # the UPnP counters are 32-bit and wrap around every 4 GB


def _soap(url: str, service: str, action: str, timeout: float = 2.0) -> str:
    body = (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            f's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{service}"/></s:Body></s:Envelope>').encode()
    request = urllib.request.Request(url, data=body, headers={
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{service}#{action}"'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(20000).decode("utf-8", errors="replace")


def _tag(xml: str, name: str) -> Optional[str]:
    match = re.search(rf"<{name}>([^<]*)</{name}>", xml)
    return match.group(1).strip() if match else None


def counter_delta(before: int, after: int) -> int:
    """Bytes between two readings of a 32-bit counter (it may have wrapped; a router restart resets it)."""
    if after >= before:
        return after - before
    if before > WRAP * 0.75:              # wrapped past 4 GB
        return after + WRAP - before
    return after                           # restarted from zero


@dataclass
class RouterInfo:
    name: str = ""
    maker: str = ""
    model: str = ""
    down_max: int = 0                     # link speed the router reports, bits per second
    up_max: int = 0
    external_ip: str = ""


class RouterMeter:
    """The router's WAN byte counters over UPnP IGD. find() once, then sample() every few seconds."""

    def __init__(self) -> None:
        self.control: Optional[str] = None
        self.service = WAN_COMMON
        self.info: Optional[RouterInfo] = None
        self._last: Optional[tuple[float, int, int]] = None
        self.failures = 0

    def find(self, gateway: Optional[str], timeout: float = 2.0) -> bool:
        """Looks for an Internet Gateway Device on the router. False when it has none (or UPnP is off)."""
        replies = discover.ssdp_search(timeout, "urn:schemas-upnp-org:device:InternetGatewayDevice:1")
        replies = [r for r in replies if not gateway or r.ip == gateway] or replies
        for reply in replies:
            device = discover.describe(reply.location, timeout)
            if not device:
                continue
            for service, url in device.services:
                if "WANCommonInterfaceConfig" in service:
                    self.control, self.service = url, service
                    self.info = RouterInfo(device.friendly, device.maker, device.model)
                    self._read_link(device)
                    return True
        return False

    def _read_link(self, device) -> None:
        try:
            xml = _soap(self.control, self.service, "GetCommonLinkProperties")
            self.info.down_max = int(_tag(xml, "NewLayer1DownstreamMaxBitRate") or 0)
            self.info.up_max = int(_tag(xml, "NewLayer1UpstreamMaxBitRate") or 0)
        except Exception:
            pass
        for service, url in device.services:
            if "WANIPConnection" in service or "WANPPPConnection" in service:
                try:
                    self.info.external_ip = _tag(_soap(url, service, "GetExternalIPAddress"),
                                                 "NewExternalIPAddress") or ""
                except Exception:
                    pass
                break

    def totals(self) -> Optional[tuple[int, int]]:
        if not self.control:
            return None
        try:
            down = int(_tag(_soap(self.control, self.service, "GetTotalBytesReceived"), "NewTotalBytesReceived"))
            up = int(_tag(_soap(self.control, self.service, "GetTotalBytesSent"), "NewTotalBytesSent"))
            self.failures = 0
            return down, up
        except Exception:
            self.failures += 1
            return None

    def sample(self) -> Optional[Rates]:
        totals = self.totals()
        now = time.monotonic()
        if totals is None:
            return None
        last, self._last = self._last, (now, *totals)
        if last is None or now <= last[0]:
            return None
        elapsed = now - last[0]
        return Rates(counter_delta(last[1], totals[0]) / elapsed, counter_delta(last[2], totals[1]) / elapsed)


def reverse_host(ip: str) -> Optional[str]:
    try:
        return socket.gethostbyaddr(ip)[0]
    except OSError:
        return None

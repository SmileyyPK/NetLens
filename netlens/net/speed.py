"""Speed test against Cloudflare's public test servers (speed.cloudflare.com), the nearest of 300+ locations.

1. Latency   20 empty requests on one open connection; the server's own processing time (Server-Timing)
             is subtracted, so the number is the network's round trip. Jitter = mean change between them.
2. Download  several parallel connections fetch large files for a fixed time. The speed is taken after the
             first quarter (TCP ramps up first) and is the average of the busy part.
3. Upload    the same with large POST requests.
While downloading, ICMP pings to 1.1.1.1 measure latency under load: a big rise ("bufferbloat") is what makes
calls and games stutter while someone downloads.

Nothing about the user is sent; Cloudflare sees the public IP address like any website does.
"""

from __future__ import annotations

import http.client
import re
import ssl
import statistics
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import ping

HOST = "speed.cloudflare.com"
DOWN_CHUNK = 25_000_000
UP_CHUNK = 8_000_000
BLOCK = 64 * 1024


@dataclass
class SpeedResult:
    ts: float = 0.0
    down: Optional[float] = None          # bits per second
    up: Optional[float] = None
    ping: Optional[float] = None          # ms, idle
    jitter: Optional[float] = None
    loaded: Optional[float] = None        # ms, ping while downloading
    server: str = ""                      # Cloudflare location code, e.g. WAW
    country: str = ""
    ip: str = ""
    used: int = 0                         # bytes transferred
    error: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


Progress = Callable[[str, float, Optional[float]], None]     # (phase, 0..1, current value: ms or bit/s)


def _context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _connection(timeout: float = 10.0) -> http.client.HTTPSConnection:
    return http.client.HTTPSConnection(HOST, timeout=timeout, context=_context())


_HEADERS = {"User-Agent": "NetLens-speedtest", "Accept": "*/*"}


def server_timing(value: Optional[str]) -> float:
    """'cfSpeedEdge;dur=3, cfSpeedWorker;dur=14' -> 17 (ms the server spent on the request), 0 when missing."""
    return sum(float(v) for v in re.findall(r"dur=([\d.]+)", value or ""))


def jitter(values: list[float]) -> Optional[float]:
    if len(values) < 2:
        return None
    return statistics.fmean(abs(b - a) for a, b in zip(values, values[1:]))


def steady_rate(samples: list[tuple[float, int]], skip: float = 0.25) -> Optional[float]:
    """Bits per second from (seconds since start, total bytes) samples, ignoring the first `skip` of the time."""
    if len(samples) < 3:
        return None
    end = samples[-1][0]
    start_time = end * skip
    first = next((s for s in samples if s[0] >= start_time), samples[0])
    last = samples[-1]
    if last[0] - first[0] <= 0.2:
        return None
    return (last[1] - first[1]) * 8 / (last[0] - first[0])


class SpeedTest:
    def __init__(self, seconds: float = 10.0, streams: int = 6, latency_probes: int = 20) -> None:
        self.seconds = seconds
        self.streams = streams
        self.latency_probes = latency_probes
        self.cancel = threading.Event()

    # --- steps ---------------------------------------------------------------------------------------------------

    def info(self, result: SpeedResult) -> None:
        conn = _connection(6)
        try:
            conn.request("GET", "/cdn-cgi/trace", headers=_HEADERS)
            text = conn.getresponse().read().decode("utf-8", "replace")
        finally:
            conn.close()
        fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        result.server, result.country, result.ip = fields.get("colo", ""), fields.get("loc", ""), fields.get("ip", "")

    def latency(self, result: SpeedResult, progress: Progress) -> None:
        conn = _connection(6)
        values: list[float] = []
        try:
            for index in range(self.latency_probes):
                if self.cancel.is_set():
                    return
                began = time.perf_counter()
                conn.request("GET", "/__down?bytes=0", headers=_HEADERS)
                response = conn.getresponse()
                response.read()
                took = (time.perf_counter() - began) * 1000 - server_timing(response.getheader("Server-Timing"))
                if index:                              # the first request also opens TLS: not a fair sample
                    values.append(max(0.1, took))
                progress("latency", (index + 1) / self.latency_probes, values[-1] if values else None)
        finally:
            conn.close()
        if values:
            result.ping = statistics.median(values)
            result.jitter = jitter(values)

    def _transfer(self, phase: str, worker: Callable[[list, threading.Event, float], None],
                  progress: Progress) -> tuple[Optional[float], int]:
        counter = [0]
        stop = threading.Event()
        deadline = time.perf_counter() + self.seconds
        threads = [threading.Thread(target=worker, args=(counter, stop, deadline), daemon=True, name=f"speed-{phase}")
                   for _ in range(self.streams)]
        began = time.perf_counter()
        for thread in threads:
            thread.start()
        samples: list[tuple[float, int]] = []
        while time.perf_counter() < deadline and not self.cancel.is_set():
            time.sleep(0.2)
            now = time.perf_counter() - began
            samples.append((now, counter[0]))
            window = [s for s in samples if s[0] >= now - 1.5]
            current = None
            if len(window) >= 2 and window[-1][0] > window[0][0]:
                current = (window[-1][1] - window[0][1]) * 8 / (window[-1][0] - window[0][0])
            progress(phase, min(1.0, now / self.seconds), current)
            if not any(t.is_alive() for t in threads):
                break
        stop.set()
        for thread in threads:
            thread.join(timeout=3)
        return steady_rate(samples), counter[0]

    def _download_worker(self, counter: list, stop: threading.Event, deadline: float) -> None:
        conn = _connection(10)
        try:
            while not stop.is_set() and time.perf_counter() < deadline:
                conn.request("GET", f"/__down?bytes={DOWN_CHUNK}", headers=_HEADERS)
                response = conn.getresponse()
                while not stop.is_set():
                    block = response.read(BLOCK)
                    if not block:
                        break
                    counter[0] += len(block)
                    if time.perf_counter() >= deadline:
                        return
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()

    def _upload_worker(self, counter: list, stop: threading.Event, deadline: float) -> None:
        conn = _connection(10)
        block = bytes(BLOCK)

        def body():
            sent = 0
            while sent < UP_CHUNK:
                if stop.is_set() or time.perf_counter() >= deadline:
                    raise _Stop()
                piece = block[: min(BLOCK, UP_CHUNK - sent)]
                yield piece
                sent += len(piece)
                counter[0] += len(piece)
        try:
            while not stop.is_set() and time.perf_counter() < deadline:
                headers = dict(_HEADERS, **{"Content-Type": "application/octet-stream",
                                            "Content-Length": str(UP_CHUNK)})
                conn.request("POST", "/__up", body=body(), headers=headers)
                conn.getresponse().read()
        except (_Stop, OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()

    def _loaded_pings(self, stop: threading.Event, values: list[float]) -> None:
        while not stop.is_set():
            answer = ping.ping("1.1.1.1", 1.0)
            if answer.ok and answer.rtt is not None:
                values.append(answer.rtt)
            stop.wait(0.3)

    # --- all of it -----------------------------------------------------------------------------------------------

    def run(self, progress: Optional[Progress] = None) -> SpeedResult:
        progress = progress or (lambda phase, fraction, value: None)
        result = SpeedResult(ts=time.time())
        try:
            progress("connect", 0.0, None)
            self.info(result)
            self.latency(result, progress)
            loaded: list[float] = []
            pinging = threading.Event()
            pinger = threading.Thread(target=self._loaded_pings, args=(pinging, loaded), daemon=True)
            pinger.start()
            result.down, used_down = self._transfer("download", self._download_worker, progress)
            pinging.set()
            if loaded:
                result.loaded = statistics.median(loaded)
            if not self.cancel.is_set():
                result.up, used_up = self._transfer("upload", self._upload_worker, progress)
            else:
                used_up = 0
            result.used = used_down + used_up
            if self.cancel.is_set():
                result.error = "cancelled"
            elif result.down is None and result.up is None:
                result.error = "no data"
        except (OSError, http.client.HTTPException, ssl.SSLError) as error:
            result.error = str(error) or error.__class__.__name__
        progress("done", 1.0, None)
        return result


class _Stop(Exception):
    pass

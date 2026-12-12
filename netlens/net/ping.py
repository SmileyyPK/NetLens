"""ICMP echo ("ping") without administrator rights, with an optional TTL for traceroute.

macOS (and Linux when net.ipv4.ping_group_range allows it) let normal programs open a SOCK_DGRAM ICMP socket;
Windows has IcmpSendEcho in iphlpapi.dll. Both are used directly, so a ping costs a few microseconds of CPU and
no process start. When neither works the system `ping` command is the fallback.

A reply is matched to its request by identifier and sequence number; a "time exceeded" answer from a router on
the way (traceroute) carries the original header, which is matched the same way.
"""

from __future__ import annotations

import itertools
import os
import re
import select
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass
from typing import Optional

from . import run

PAYLOAD = b"NetLens-ping-" + bytes(19)            # 32 bytes, like Windows ping
_IDENT = os.getpid() & 0xFFFF
_seq = itertools.count(1)
_seq_lock = threading.Lock()


@dataclass
class PingResult:
    host: str
    ok: bool                         # an echo reply came back from the host itself
    rtt: Optional[float] = None      # milliseconds
    addr: Optional[str] = None       # who answered (a router on the way when ttl_exceeded)
    ttl_exceeded: bool = False
    unreachable: bool = False
    error: str = ""


def _next_seq() -> int:
    with _seq_lock:
        return next(_seq) & 0xFFFF


def checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    total = (total >> 16) + (total & 0xFFFF)
    total += total >> 16
    return ~total & 0xFFFF


def echo_packet(ident: int, seq: int, payload: bytes = PAYLOAD) -> bytes:
    header = struct.pack("!BBHHH", 8, 0, 0, ident, seq)
    return struct.pack("!BBHHH", 8, 0, checksum(header + payload), ident, seq) + payload


def parse_reply(data: bytes, ident: int, seq: int, check_ident: bool = True) -> Optional[str]:
    """'echo', 'ttl', 'unreachable' when the packet answers our (ident, seq), else None.

    `data` may start with the IPv4 header (macOS) or directly with ICMP (Linux)."""
    if len(data) >= 20 and data[0] >> 4 == 4:
        data = data[(data[0] & 0x0F) * 4:]
    if len(data) < 8:
        return None
    kind = data[0]
    if kind == 0:
        _t, _c, _s, r_ident, r_seq = struct.unpack("!BBHHH", data[:8])
        if r_seq == seq and (r_ident == ident or not check_ident):
            return "echo"
        return None
    if kind in (11, 3):                 # time exceeded / destination unreachable: original IP header + 8 bytes
        inner = data[8:]
        if len(inner) < 28 or inner[0] >> 4 != 4:
            return None
        icmp = inner[(inner[0] & 0x0F) * 4:]
        if len(icmp) < 8 or icmp[0] != 8:
            return None
        _t, _c, _s, r_ident, r_seq = struct.unpack("!BBHHH", icmp[:8])
        if r_seq == seq and (r_ident == ident or not check_ident):
            return "ttl" if kind == 11 else "unreachable"
    return None


# --- macOS / Linux: unprivileged ICMP socket ------------------------------------------------------------------

def _ping_socket(ip: str, timeout: float, ttl: Optional[int]) -> PingResult:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
    try:
        if ttl:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
        seq = _next_seq()
        # Linux replaces the identifier with the socket's port, so it is not compared there.
        check_ident = sys.platform == "darwin"
        sent = time.perf_counter()
        sock.sendto(echo_packet(_IDENT, seq), (ip, 0))
        deadline = sent + timeout
        while True:
            left = deadline - time.perf_counter()
            if left <= 0:
                return PingResult(ip, False, error="timeout")
            ready, _, _ = select.select([sock], [], [], left)
            if not ready:
                return PingResult(ip, False, error="timeout")
            data, (addr, _port) = sock.recvfrom(2048)
            kind = parse_reply(data, _IDENT, seq, check_ident)
            if kind is None:
                continue                  # someone else's ping on the same machine
            rtt = (time.perf_counter() - sent) * 1000
            if kind == "echo":
                return PingResult(ip, addr == ip, rtt, addr)
            return PingResult(ip, False, rtt, addr, ttl_exceeded=kind == "ttl", unreachable=kind == "unreachable")
    finally:
        sock.close()


# --- Windows: IcmpSendEcho ----------------------------------------------------------------------------------------

_win = None


def _win_api():
    global _win
    if _win is None:
        import ctypes
        from ctypes import wintypes

        class IP_OPTION_INFORMATION(ctypes.Structure):
            _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                        ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]

        class ICMP_ECHO_REPLY(ctypes.Structure):
            _fields_ = [("Address", wintypes.ULONG), ("Status", wintypes.ULONG), ("RoundTripTime", wintypes.ULONG),
                        ("DataSize", wintypes.USHORT), ("Reserved", wintypes.USHORT), ("Data", ctypes.c_void_p),
                        ("Options", IP_OPTION_INFORMATION)]

        api = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
        api.IcmpCreateFile.restype = wintypes.HANDLE
        api.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
        api.IcmpSendEcho.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.WORD,
                                     ctypes.POINTER(IP_OPTION_INFORMATION), ctypes.c_void_p, wintypes.DWORD,
                                     wintypes.DWORD]
        api.IcmpSendEcho.restype = wintypes.DWORD
        _win = (ctypes, api, IP_OPTION_INFORMATION, ICMP_ECHO_REPLY)
    return _win


IP_SUCCESS, IP_TTL_EXPIRED_TRANSIT, IP_REQ_TIMED_OUT = 0, 11013, 11010
_UNREACHABLE = (11002, 11003, 11004, 11005)


def _ping_windows(ip: str, timeout: float, ttl: Optional[int]) -> PingResult:
    ctypes, api, Options, Reply = _win_api()
    handle = api.IcmpCreateFile()
    if not handle or handle == ctypes.c_void_p(-1).value:
        raise OSError("IcmpCreateFile failed")
    try:
        options = Options(Ttl=ttl or 128)
        size = ctypes.sizeof(Reply) + len(PAYLOAD) + 64
        buffer = ctypes.create_string_buffer(size)
        address = struct.unpack("<I", socket.inet_aton(ip))[0]
        sent = time.perf_counter()
        count = api.IcmpSendEcho(handle, address, PAYLOAD, len(PAYLOAD), ctypes.byref(options), buffer, size,
                                 max(1, int(timeout * 1000)))
        measured = (time.perf_counter() - sent) * 1000
        reply = Reply.from_buffer_copy(buffer.raw[:ctypes.sizeof(Reply)])
        status = reply.Status if (count or reply.Address) else ctypes.get_last_error()
        addr = socket.inet_ntoa(struct.pack("<I", reply.Address)) if reply.Address else None
        rtt = float(reply.RoundTripTime) if reply.RoundTripTime else min(measured, 1.0)
        if count and status == IP_SUCCESS:
            return PingResult(ip, addr == ip, rtt, addr)
        if status == IP_TTL_EXPIRED_TRANSIT and addr:
            return PingResult(ip, False, measured if not reply.RoundTripTime else rtt, addr, ttl_exceeded=True)
        if status in _UNREACHABLE and addr:
            return PingResult(ip, False, rtt, addr, unreachable=True)
        return PingResult(ip, False, error="timeout" if status in (IP_REQ_TIMED_OUT, 0) else f"status {status}")
    finally:
        api.IcmpCloseHandle(handle)


# --- fallback: the ping command ------------------------------------------------------------------------------

_TIME = re.compile(r"[=<]\s*([\d]+(?:[.,]\d+)?)\s*ms", re.I)


def parse_ping_output(text: str) -> Optional[float]:
    """'time=12.3 ms' / 'czas=12ms' / 'time<1ms' -> milliseconds (the first reply), None when nothing came back."""
    for line in (text or "").splitlines():
        if "ttl" in line.lower():
            match = _TIME.search(line)
            if match:
                return float(match.group(1).replace(",", "."))
    return None


def _ping_command(ip: str, timeout: float) -> PingResult:
    if sys.platform.startswith("win"):
        cmd = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), ip]
    elif sys.platform == "darwin":
        cmd = ["ping", "-c", "1", "-t", str(max(1, round(timeout))), ip]
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, round(timeout))), ip]
    rtt = parse_ping_output(run.output(cmd, timeout=timeout + 2) or "")
    return PingResult(ip, rtt is not None, rtt, ip if rtt is not None else None,
                      error="" if rtt is not None else "timeout")


# --- public ----------------------------------------------------------------------------------------------------

_method: Optional[str] = None


def method() -> str:
    """'socket', 'icmp.dll' or 'command': how pings are sent on this computer."""
    global _method
    if _method is None:
        if sys.platform.startswith("win"):
            try:
                _win_api()
                _method = "icmp.dll"
            except (OSError, AttributeError):
                _method = "command"
        else:
            try:
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP).close()
                _method = "socket"
            except OSError:
                _method = "command"
    return _method


def resolve(host: str) -> Optional[str]:
    try:
        return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
    except (OSError, IndexError, UnicodeError):
        return None


def ping(host: str, timeout: float = 1.0, ttl: Optional[int] = None) -> PingResult:
    """One echo request. Never raises: failures come back as ok=False with an error text."""
    ip = resolve(host)
    if ip is None:
        return PingResult(host, False, error="unknown host")
    try:
        how = method()
        if how == "socket":
            return _ping_socket(ip, timeout, ttl)
        if how == "icmp.dll":
            return _ping_windows(ip, timeout, ttl)
        if ttl:
            return PingResult(ip, False, error="ttl not supported")
        return _ping_command(ip, timeout)
    except OSError as error:
        return PingResult(ip, False, error=str(error) or error.__class__.__name__)

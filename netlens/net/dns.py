"""A small DNS client (RFC 1035) written for measuring: it asks one chosen server over UDP, times the answer to a
fraction of a millisecond and reports what came back, including errors the system resolver would hide.

The same code reads device names: PTR questions to the router's DNS (names from DHCP), unicast mDNS questions to
a device's port 5353, and NetBIOS name queries (port 137) to Windows computers.
"""

from __future__ import annotations

import random
import select
import socket
import struct
import time
from dataclasses import dataclass, field
from typing import Optional

TYPES = {"A": 1, "NS": 2, "CNAME": 5, "PTR": 12, "TXT": 16, "AAAA": 28, "SRV": 33, "ANY": 255}
TYPE_NAMES = {v: k for k, v in TYPES.items()}
RCODES = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED"}


@dataclass
class Record:
    name: str
    type: int
    ttl: int
    value: str
    section: str = "answer"        # answer | authority | additional

    @property
    def type_name(self) -> str:
        return TYPE_NAMES.get(self.type, str(self.type))


@dataclass
class Message:
    id: int
    rcode: int
    truncated: bool
    answers: list[Record] = field(default_factory=list)
    extra: list[Record] = field(default_factory=list)     # authority + additional

    @property
    def rcode_name(self) -> str:
        return RCODES.get(self.rcode, str(self.rcode))


@dataclass
class Result:
    server: str
    name: str
    qtype: str
    ok: bool                         # NOERROR or NXDOMAIN came back in time (the server works)
    ms: Optional[float] = None
    rcode: str = ""
    addresses: list[str] = field(default_factory=list)   # A / AAAA / PTR / CNAME values of the answer
    error: str = ""


def encode_name(name: str) -> bytes:
    out = b""
    for label in name.strip(".").split("."):
        if label:
            raw = label.encode("idna") if not label.isascii() else label.encode("ascii")
            out += bytes([len(raw)]) + raw
    return out + b"\0"


def build_query(name: str, qtype: int | str = "A", qid: Optional[int] = None, recursion: bool = True,
                unicast_response: bool = False) -> bytes:
    qid = random.randint(0, 0xFFFF) if qid is None else qid
    qtype = TYPES[qtype] if isinstance(qtype, str) else qtype
    flags = 0x0100 if recursion else 0
    qclass = 0x8001 if unicast_response else 1           # mDNS "QU" bit asks for a unicast answer
    return struct.pack("!HHHHHH", qid, flags, 1, 0, 0, 0) + encode_name(name) + struct.pack("!HH", qtype, qclass)


def _read_name(data: bytes, offset: int, depth: int = 0) -> tuple[str, int]:
    labels, jumped, end = [], False, offset
    while True:
        if offset >= len(data) or depth > 20:
            raise ValueError("bad name")
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            pointer = struct.unpack("!H", data[offset:offset + 2])[0] & 0x3FFF
            if not jumped:
                end = offset + 2
            jumped = True
            offset = pointer
            depth += 1
            continue
        offset += 1
        labels.append(data[offset:offset + length].decode("utf-8", errors="replace"))
        offset += length
    return ".".join(labels), (end if jumped else offset)


def _value(data: bytes, rtype: int, start: int, length: int) -> str:
    raw = data[start:start + length]
    if rtype == 1 and length == 4:
        return socket.inet_ntoa(raw)
    if rtype == 28 and length == 16:
        return socket.inet_ntop(socket.AF_INET6, raw)
    if rtype in (2, 5, 12):
        return _read_name(data, start)[0]
    if rtype == 33 and length >= 7:
        priority, weight, port = struct.unpack("!HHH", raw[:6])
        return f"{_read_name(data, start + 6)[0]}:{port}"
    if rtype == 16:
        parts, i = [], 0
        while i < len(raw):
            size = raw[i]
            parts.append(raw[i + 1:i + 1 + size].decode("utf-8", errors="replace"))
            i += 1 + size
        return " ".join(parts)
    return raw.hex()


def parse_message(data: bytes) -> Message:
    if len(data) < 12:
        raise ValueError("short message")
    qid, flags, qd, an, ns, ar = struct.unpack("!HHHHHH", data[:12])
    offset = 12
    for _ in range(qd):
        _name, offset = _read_name(data, offset)
        offset += 4
    message = Message(qid, flags & 0x000F, bool(flags & 0x0200))
    for section, count in (("answer", an), ("authority", ns), ("additional", ar)):
        for _ in range(count):
            name, offset = _read_name(data, offset)
            rtype, _rclass, ttl, length = struct.unpack("!HHIH", data[offset:offset + 10])
            offset += 10
            record = Record(name, rtype, ttl, _value(data, rtype, offset, length), section)
            offset += length
            (message.answers if section == "answer" else message.extra).append(record)
    return message


def reverse_name(ip: str) -> str:
    return ".".join(reversed(ip.split("."))) + ".in-addr.arpa"


def query(server: str, name: str, qtype: str = "A", timeout: float = 2.0, port: int = 53,
          recursion: bool = True) -> Result:
    """One question to one server over UDP. Never raises."""
    qid = random.randint(0, 0xFFFF)
    packet = build_query(name, qtype, qid, recursion)
    family = socket.AF_INET6 if ":" in server else socket.AF_INET
    try:
        sock = socket.socket(family, socket.SOCK_DGRAM)
    except OSError as error:
        return Result(server, name, qtype, False, error=str(error))
    try:
        sent = time.perf_counter()
        sock.sendto(packet, (server, port))
        deadline = sent + timeout
        while True:
            left = deadline - time.perf_counter()
            ready = select.select([sock], [], [], max(0.0, left))[0] if left > 0 else []
            if not ready:
                return Result(server, name, qtype, False, error="timeout")
            data, _addr = sock.recvfrom(4096)
            ms = (time.perf_counter() - sent) * 1000
            try:
                message = parse_message(data)
            except (ValueError, struct.error, IndexError):
                continue
            if message.id != qid:
                continue
            wanted = TYPES.get(qtype, 0)
            values = [r.value for r in message.answers if r.type == wanted or (wanted in (1, 28) and r.type == 5)]
            values = [v for v in values if v] or [r.value for r in message.answers]
            works = message.rcode in (0, 3)
            return Result(server, name, qtype, works, ms, message.rcode_name, values,
                          "" if works else message.rcode_name)
    except OSError as error:
        return Result(server, name, qtype, False, error=str(error) or error.__class__.__name__)
    finally:
        sock.close()


def system_lookup(name: str) -> Result:
    """The way programs resolve names (getaddrinfo with the system's cache and settings), timed."""
    sent = time.perf_counter()
    try:
        infos = socket.getaddrinfo(name, 443, proto=socket.IPPROTO_TCP)
        ms = (time.perf_counter() - sent) * 1000
        addresses = list(dict.fromkeys(i[4][0] for i in infos))
        return Result("system", name, "A", True, ms, "NOERROR", addresses)
    except socket.gaierror as error:
        ms = (time.perf_counter() - sent) * 1000
        return Result("system", name, "A", False, ms, "NXDOMAIN" if error.errno in (socket.EAI_NONAME, 11001)
                      else "", error=str(error))
    except (OSError, UnicodeError) as error:
        return Result("system", name, "A", False, error=str(error))


# --- device names -------------------------------------------------------------------------------------------------

def ptr(server: str, ip: str, timeout: float = 1.0, port: int = 53) -> Optional[str]:
    """The name `server` has for `ip` (the router knows DHCP names; port 5353 asks the device itself via mDNS)."""
    result = query(server, reverse_name(ip), "PTR", timeout, port, recursion=port == 53)
    if result.ok and result.addresses:
        return clean_name(result.addresses[0])
    return None


def clean_name(name: str) -> str:
    """'Living-Room-TV.local.' / 'pc.lan' / 'host.home.arpa' -> 'Living-Room-TV' / 'pc' / 'host'."""
    name = name.strip().rstrip(".")
    for suffix in (".local", ".lan", ".home", ".home.arpa", ".localdomain", ".router", ".domain", ".asus.com",
                   ".fritz.box", ".box", ".station", ".gateway", ".attlocal.net", ".hitronhub.home"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name


def _netbios_encode(name: str = "*") -> bytes:
    raw = name.upper().ljust(16, "\0")[:16].encode("ascii")
    encoded = bytes(c for b in raw for c in (0x41 + (b >> 4), 0x41 + (b & 0x0F)))
    return bytes([32]) + encoded + b"\0"


def parse_netbios(data: bytes) -> Optional[str]:
    """The computer name from a NetBIOS node status answer (the first unique <00> name)."""
    try:
        if len(data) < 57:
            return None
        offset = 12 + 34 + 4 + 4 + 2           # header, name, type+class, TTL, rdlength
        count = data[offset]
        offset += 1
        for _ in range(count):
            name = data[offset:offset + 15].decode("ascii", errors="replace").strip()
            suffix, flags = data[offset + 15], struct.unpack("!H", data[offset + 16:offset + 18])[0]
            offset += 18
            if suffix == 0x00 and not flags & 0x8000 and name:
                return name
    except (IndexError, struct.error):
        return None
    return None


def netbios_name(ip: str, timeout: float = 0.8) -> Optional[str]:
    packet = struct.pack("!HHHHHH", random.randint(0, 0xFFFF), 0, 1, 0, 0, 0) + _netbios_encode() + \
        struct.pack("!HH", 0x21, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(packet, (ip, 137))
            data, _ = sock.recvfrom(2048)
            return parse_netbios(data)
    except OSError:
        return None

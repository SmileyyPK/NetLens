"""This computer's place in the network: which interface goes to the internet, its address and mask, the router
(default gateway), the DNS servers and the addresses worth scanning.

Nothing here needs administrator rights. The local address comes from a UDP "connect" (no packet is sent),
the gateway from the routing table (`route -n get default` on macOS, `route print` on Windows), the DNS
servers from /etc/resolv.conf (macOS) or GetNetworkParams (Windows).
"""

from __future__ import annotations

import ipaddress
import re
import socket
import sys
from dataclasses import dataclass
from typing import Optional

import psutil

from . import run
from .oui import normalize_mac

MAX_HOSTS = 1024        # bigger networks are scanned around this computer's own address


@dataclass
class NetInfo:
    interface: str               # en0, "Wi-Fi", "Ethernet"
    ip: str
    netmask: str
    gateway: Optional[str]
    mac: Optional[str]
    speed: int = 0               # link speed in Mb/s when the system reports it

    @property
    def network(self) -> ipaddress.IPv4Network:
        return ipaddress.IPv4Network(f"{self.ip}/{self.netmask}", strict=False)

    @property
    def prefix(self) -> int:
        return self.network.prefixlen

    @property
    def cidr(self) -> str:
        return str(self.network)

    @property
    def wifi(self) -> bool:
        name = self.interface.lower()
        return "wi-fi" in name or "wlan" in name or "wireless" in name or (sys.platform == "darwin" and
                                                                             self.interface == "en0" and _mac_wifi())


def _mac_wifi() -> bool:
    """On most Macs en0 is Wi-Fi; desktops with Ethernet on en0 say so in networksetup."""
    text = run.output(["networksetup", "-listallhardwareports"], timeout=3) or ""
    match = re.search(r"Hardware Port: (.+)\nDevice: en0", text)
    return bool(match) and "wi-fi" in match.group(1).lower()


def local_ip() -> Optional[str]:
    """The address this computer uses to reach the internet (a UDP connect sends nothing)."""
    for target in ("1.1.1.1", "8.8.8.8", "192.168.0.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((target, 53))
                address = sock.getsockname()[0]
                if address and not address.startswith("0."):
                    return address
        except OSError:
            continue
    return None


# --- default gateway ------------------------------------------------------------------------------------------

def parse_route_get(text: str) -> Optional[str]:
    """macOS `route -n get default` -> gateway address."""
    match = re.search(r"^\s*gateway:\s*(\d+\.\d+\.\d+\.\d+)\s*$", text or "", re.M)
    return match.group(1) if match else None


def parse_route_print(text: str, local: Optional[str] = None) -> Optional[str]:
    """Windows `route print -4 0.0.0.0`: the default route with the lowest metric (preferring our interface)."""
    best: Optional[tuple[int, int, str]] = None
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
            gateway, interface = parts[2], parts[3]
            try:
                ipaddress.IPv4Address(gateway)
                metric = int(parts[4])
            except ValueError:
                continue
            rank = (0 if local and interface == local else 1, metric, gateway)
            best = rank if best is None or rank < best else best
    return best[2] if best else None


def parse_proc_route(text: str) -> Optional[str]:
    """Linux /proc/net/route: destination 00000000 -> gateway in little-endian hex."""
    for line in (text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) > 2 and parts[1] == "00000000":
            return socket.inet_ntoa(bytes.fromhex(parts[2])[::-1])
    return None


def default_gateway(local: Optional[str] = None) -> Optional[str]:
    if sys.platform == "darwin":
        return parse_route_get(run.output(["route", "-n", "get", "default"], timeout=3) or "")
    if sys.platform.startswith("win"):
        return parse_route_print(run.output(["route", "print", "-4", "0.0.0.0"], timeout=5) or "", local)
    try:
        with open("/proc/net/route", encoding="ascii") as handle:
            return parse_proc_route(handle.read())
    except OSError:
        return None


# --- DNS servers ----------------------------------------------------------------------------------------------

def parse_resolv_conf(text: str) -> list[str]:
    servers = []
    for line in (text or "").splitlines():
        match = re.match(r"\s*nameserver\s+([0-9a-fA-F:.]+)", line)
        if match and match.group(1) not in servers:
            servers.append(match.group(1))
    return servers


def _windows_dns() -> list[str]:
    import ctypes
    from ctypes import wintypes

    class IP_ADDR_STRING(ctypes.Structure):
        pass
    IP_ADDR_STRING._fields_ = [("Next", ctypes.POINTER(IP_ADDR_STRING)), ("IpAddress", ctypes.c_char * 16),
                               ("IpMask", ctypes.c_char * 16), ("Context", wintypes.DWORD)]

    class FIXED_INFO(ctypes.Structure):
        _fields_ = [("HostName", ctypes.c_char * 132), ("DomainName", ctypes.c_char * 132),
                    ("CurrentDnsServer", ctypes.c_void_p), ("DnsServerList", IP_ADDR_STRING),
                    ("NodeType", wintypes.UINT), ("ScopeId", ctypes.c_char * 260), ("EnableRouting", wintypes.UINT),
                    ("EnableProxy", wintypes.UINT), ("EnableDns", wintypes.UINT)]

    size = wintypes.ULONG(0)
    get = ctypes.windll.iphlpapi.GetNetworkParams
    get(None, ctypes.byref(size))
    buffer = ctypes.create_string_buffer(size.value or ctypes.sizeof(FIXED_INFO))
    if get(buffer, ctypes.byref(size)) != 0:
        return []
    info = ctypes.cast(buffer, ctypes.POINTER(FIXED_INFO)).contents
    servers, node = [], ctypes.pointer(info.DnsServerList)
    while node:
        address = node.contents.IpAddress.decode("ascii", "ignore").strip("\x00 ")
        if address and address not in servers:
            servers.append(address)
        node = node.contents.Next
    return servers


def dns_servers() -> list[str]:
    """The DNS servers the system asks, in order."""
    try:
        if sys.platform.startswith("win"):
            return _windows_dns()
        with open("/etc/resolv.conf", encoding="utf-8", errors="replace") as handle:
            return parse_resolv_conf(handle.read())
    except (OSError, AttributeError, ValueError):
        return []


# --- putting it together ----------------------------------------------------------------------------------------

def local_network() -> Optional[NetInfo]:
    """The network this computer uses to reach the internet, or None when it is offline."""
    address = local_ip()
    if not address:
        return None
    interface, netmask, mac = "", "255.255.255.0", None
    for name, addresses in psutil.net_if_addrs().items():
        ipv4 = [a for a in addresses if a.family == socket.AF_INET and a.address == address]
        if ipv4:
            interface = name
            netmask = ipv4[0].netmask or netmask
            for item in addresses:
                if item.family == psutil.AF_LINK:
                    mac = normalize_mac(item.address)
            break
    speed = 0
    try:
        stats = psutil.net_if_stats().get(interface)
        speed = stats.speed if stats else 0
    except OSError:
        pass
    return NetInfo(interface=interface, ip=address, netmask=netmask, gateway=default_gateway(address), mac=mac,
                   speed=speed)


def hosts_to_scan(info: NetInfo, limit: int = MAX_HOSTS) -> list[str]:
    """Every address of the local network except the network and broadcast ones. Networks larger than `limit`
    (e.g. a /16) are cut to the `limit` addresses around this computer, always keeping the gateway."""
    network = info.network
    if network.prefixlen >= 31:
        return []
    if network.num_addresses - 2 <= limit:
        hosts = [str(h) for h in network.hosts()]
    else:
        own = int(ipaddress.IPv4Address(info.ip))
        first, last = int(network.network_address) + 1, int(network.broadcast_address) - 1
        start = max(first, min(own - limit // 2, last - limit + 1))
        hosts = [str(ipaddress.IPv4Address(n)) for n in range(start, start + limit)]
        if info.gateway and info.gateway not in hosts:
            hosts.insert(0, info.gateway)
    return hosts

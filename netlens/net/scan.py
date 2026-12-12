"""The device scan: who is on the local network, what they are and what they call themselves.

1. Probe  every address of the network at once: an ICMP echo and a UDP datagram, so the system asks
          "who has this address?" over ARP even for devices that ignore pings (phones, IoT).
2. ARP    read the system's ARP table (or send raw ARP requests with Scapy when allowed): IP -> MAC.
3. Ports  a quick TCP connect to a short list of telling ports (printer, SMB, AirPlay, RTSP camera...).
4. Names  the router's DNS (DHCP names), mDNS / Bonjour, SSDP / UPnP and NetBIOS.
5. Kind   maker, services, ports and names decide: router, computer, phone, TV, printer, speaker...

A /24 home network takes about 5-8 seconds. Everything runs in threads; `cancel` stops it between steps.
"""

from __future__ import annotations

import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import arp, discover, dns, iface, oui, ping, raw

PORTS = {22: "SSH", 53: "DNS", 80: "HTTP", 139: "NetBIOS", 443: "HTTPS", 445: "SMB", 548: "AFP", 554: "RTSP",
         631: "IPP", 1883: "MQTT", 3389: "RDP", 5000: "UPnP/NAS", 7000: "AirPlay", 8008: "Cast", 8009: "Cast",
         8080: "HTTP alt", 8123: "Home Assistant", 9100: "Printer", 32400: "Plex", 62078: "iPhone sync"}
GENERIC = {"linux", "localhost", "unknown", "android", "espressif", "esp", "host", "device", "none"}
KINDS = ("router", "computer", "phone", "tablet", "tv", "speaker", "printer", "console", "camera", "nas", "iot",
         "unknown")


@dataclass
class Device:
    ip: str
    mac: Optional[str] = None
    vendor: Optional[str] = None
    names: dict[str, str] = field(default_factory=dict)   # source -> name: mdns, upnp, dhcp, netbios, host, self
    services: list[str] = field(default_factory=list)     # mDNS services ("_airplay._tcp")
    ports: list[int] = field(default_factory=list)
    model: Optional[str] = None
    maker: Optional[str] = None                           # from UPnP, when the MAC maker is unknown
    rtt: Optional[float] = None
    kind: str = "unknown"
    is_gateway: bool = False
    is_self: bool = False

    @property
    def key(self) -> str:
        """Stable identity across scans: the MAC address, or the IP when the MAC is unknown."""
        return self.mac or f"ip:{self.ip}"

    @property
    def random_mac(self) -> bool:
        return oui.is_random(self.mac)

    @property
    def name(self) -> str:
        for source in ("mdns", "upnp", "dhcp", "netbios", "self", "host"):
            if self.names.get(source):
                return self.names[source]
        return ""

    def to_dict(self) -> dict:
        return {"ip": self.ip, "mac": self.mac, "vendor": self.vendor, "names": self.names,
                "services": self.services, "ports": self.ports, "model": self.model, "maker": self.maker,
                "rtt": self.rtt, "kind": self.kind, "is_gateway": self.is_gateway, "is_self": self.is_self}

    @classmethod
    def from_dict(cls, data: dict) -> "Device":
        fields = {k: data.get(k) for k in ("ip", "mac", "vendor", "model", "maker", "rtt")}
        device = cls(**fields)
        device.names = dict(data.get("names") or {})
        device.services = list(data.get("services") or [])
        device.ports = [int(p) for p in data.get("ports") or []]
        device.kind = data.get("kind") if data.get("kind") in KINDS else "unknown"
        device.is_gateway = bool(data.get("is_gateway"))
        device.is_self = bool(data.get("is_self"))
        return device


@dataclass
class ScanResult:
    network: Optional[iface.NetInfo]
    devices: list[Device]
    started: float
    took: float
    method: str                       # "system" (ping + ARP table) or "raw" (Scapy ARP)
    cancelled: bool = False


# --- what is it? ----------------------------------------------------------------------------------------------------

def _has(text: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}", text) for w in words)


def classify(device: Device) -> str:
    if device.is_gateway:
        return "router"
    services = set(device.services)
    ports = set(device.ports)
    maker = f"{device.vendor or ''} {device.maker or ''}".lower()
    names = " ".join([*device.names.values(), device.model or ""]).lower()
    model = (device.model or "").lower()

    if _has(model, "iphone") or _has(names, "iphone"):
        return "phone"
    if _has(model, "ipad") or _has(names, "ipad", "tablet", "galaxy tab", "kindle", "fire hd"):
        return "tablet"
    if services & {"_ipp._tcp", "_ipps._tcp", "_printer._tcp", "_pdl-datastream._tcp"} or 9100 in ports or \
            _has(names, "printer", "laserjet", "officejet", "deskjet", "pixma") or \
            (_has(maker, "brother", "canon", "epson", "kyocera", "xerox", "lexmark") and (631 in ports or not ports)):
        return "printer"
    if _has(maker, "nintendo", "sony interactive", "valve") or _has(names, "playstation", "xbox", "nintendo",
                                                                       "switch", "steam deck", "ps5", "ps4"):
        return "console"
    if services & {"_googlecast._tcp", "_androidtvremote2._tcp", "_amzn-wplay._tcp"} or 8008 in ports or \
            _has(names, "tv", "bravia", "chromecast", "fire tv", "firetv", "roku", "apple tv", "appletv", "shield") or \
            _has(model, "appletv", "aft") or \
            (_has(maker, "lg electronics", "samsung", "tcl", "hisense", "vizio", "philips", "panasonic", "sharp",
                  "roku") and (services or 7000 in ports or 8080 in ports)):
        return "tv"
    if services & {"_sonos._tcp", "_spotify-connect._tcp"} or _has(maker, "sonos", "bose", "harman", "bang",
                                                                    "denon", "yamaha", "amazon") or \
            _has(names, "echo", "homepod", "speaker", "sonos", "nest audio", "nest mini", "home mini"):
        if not (services & {"_smb._tcp", "_companion-link._tcp"} or ports & {22, 445, 3389}):
            return "speaker"
    if 554 in ports or _has(maker, "hikvision", "dahua", "reolink", "ezviz", "wyze", "axis comm", "hanwha",
                                   "foscam", "amcrest", "arlo") or _has(names, "camera", "cam", "doorbell", "ring"):
        return "camera"
    if _has(maker, "synology", "qnap", "western digital", "buffalo", "asustor", "terramaster") or \
            _has(names, "nas", "diskstation", "synology", "qnap", "truenas", "unraid"):
        return "nas"
    if _has(model, "mac", "imac", "macbook") or services & {"_smb._tcp", "_workstation._tcp", "_ssh._tcp"} and \
            not _has(maker, "asustek") or ports & {445, 3389, 548, 22} or \
            _has(names, "pc", "desktop", "laptop", "macbook", "imac", "mac-mini", "mac mini", "workstation",
                 "thinkpad", "surface") or \
            _has(maker, "intel", "asrock", "dell", "lenovo", "micro-star", "gigabyte", "cloud network", "liteon",
                 "azurewave", "hewlett", "framework", "realtek", "elitegroup", "pegatron", "quanta"):
        return "computer"
    if 62078 in ports or "_companion-link._tcp" in services or \
            _has(names, "android", "galaxy", "pixel", "redmi", "xiaomi", "oneplus", "huawei", "oppo", "vivo",
                 "phone", "motorola", "moto ") or \
            _has(maker, "xiaomi", "oneplus", "oppo", "vivo", "huawei", "motorola", "honor", "realme", "nothing tech"):
        return "phone"
    if services & {"_hap._tcp", "_homekit._tcp", "_matter._tcp"} or 1883 in ports or \
            _has(maker, "espressif", "tuya", "shelly", "itead", "signify", "philips lighting", "roborock", "irobot",
                 "ecobee", "nest", "ring", "tp-link", "meross", "wiz", "lifx", "broadlink", "dreame", "ezviz",
                 "xiaomi iot", "silicon lab", "texas instr", "murata", "bouffalo", "beken", "amazon") or \
            _has(names, "vacuum", "plug", "bulb", "light", "sensor", "switch", "thermostat", "esp", "tasmota",
                 "shelly", "roborock", "roomba", "hub", "bridge", "nest"):
        return "iot"
    if device.random_mac and not ports:
        return "phone"           # private Wi-Fi addresses are almost always phones and tablets
    return "unknown"


# --- the scan -----------------------------------------------------------------------------------------------------

def _poke(ip: str) -> None:
    """A UDP datagram to the discard port: the system must resolve the MAC first (ARP), which is all we need."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"\0", (ip, 9))
    except OSError:
        pass


def _probe(ip: str, timeout: float) -> Optional[float]:
    _poke(ip)
    result = ping.ping(ip, timeout)
    return result.rtt if result.ok else None


def _open_ports(ip: str, ports, timeout: float) -> list[int]:
    found = []
    for port in ports:
        try:
            with socket.create_connection((ip, port), timeout=timeout):
                found.append(port)
        except OSError:
            continue
    return found


Progress = Callable[[str, float], None]        # (step, 0..1)


class Scanner:
    def __init__(self, ping_timeout: float = 0.8, port_timeout: float = 0.45, workers: int = 96,
                 use_raw: bool = True) -> None:
        self.ping_timeout = ping_timeout
        self.port_timeout = port_timeout
        self.workers = workers
        self.use_raw = use_raw

    def run(self, progress: Optional[Progress] = None, cancel: Optional[threading.Event] = None,
            network: Optional[iface.NetInfo] = None) -> ScanResult:
        started = time.time()
        cancel = cancel or threading.Event()
        report = progress or (lambda step, fraction: None)
        network = network or iface.local_network()
        if network is None:
            return ScanResult(None, [], started, time.time() - started, "system")
        hosts = iface.hosts_to_scan(network)
        rtts: dict[str, float] = {}

        # 1. probe everything at once; mDNS and SSDP listen meanwhile
        announced: dict[str, discover.Announced] = {}

        def listen() -> None:
            for source in (discover.mdns_browse(3.0, cancel), discover.upnp_devices(2.5, cancel)):
                for ip, item in source.items():
                    announced.setdefault(ip, discover.Announced()).merge(item)
        listener = threading.Thread(target=listen, name="scan-listen", daemon=True)
        listener.start()

        report("probe", 0.0)
        done = 0
        with ThreadPoolExecutor(self.workers) as pool:
            for ip, rtt in zip(hosts, pool.map(lambda h: _probe(h, self.ping_timeout), hosts)):
                done += 1
                if rtt is not None:
                    rtts[ip] = rtt
                if done % 16 == 0:
                    report("probe", done / max(1, len(hosts)))
                if cancel.is_set():
                    break
        if cancel.is_set():
            return ScanResult(network, [], started, time.time() - started, "system", True)

        # 2. who answered: the ARP table, or raw ARP when the system allows it
        report("arp", 0.0)
        method = "system"
        table = arp.read_table()
        if self.use_raw:
            extra = raw.arp_scan(network.cidr)
            if extra:
                method = "raw"
                table.update(extra)
        inside = set(hosts)
        alive = {ip for ip in table if ip in inside} | {ip for ip in rtts if ip in inside}
        alive.add(network.ip)
        if network.gateway:
            alive.add(network.gateway)

        devices: dict[str, Device] = {}
        for ip in sorted(alive, key=lambda a: tuple(int(p) for p in a.split("."))):
            mac = network.mac if ip == network.ip else table.get(ip)
            device = Device(ip=ip, mac=mac, vendor=oui.vendor(mac), rtt=rtts.get(ip),
                            is_gateway=ip == network.gateway, is_self=ip == network.ip)
            if device.is_self:
                device.rtt = 0.0
                device.names["self"] = dns.clean_name(socket.gethostname())
            devices[ip] = device

        # 3. ports and 4. names, per device in parallel
        report("ports", 0.0)
        dns_server = network.gateway or (iface.dns_servers() or [None])[0]
        others = [d for d in devices.values() if not d.is_self]
        finished = 0

        def inspect(device: Device) -> None:
            if cancel.is_set():
                return
            device.ports = _open_ports(device.ip, PORTS, self.port_timeout)
            if dns_server:
                name = dns.ptr(dns_server, device.ip, timeout=0.8)
                if name and not re.fullmatch(r"[\d.-]+", name) and name.lower() not in GENERIC:
                    device.names["dhcp"] = name
            if 139 in device.ports or 445 in device.ports or not device.names:
                name = dns.netbios_name(device.ip, 0.6)
                if name:
                    device.names["netbios"] = name

        with ThreadPoolExecutor(min(48, max(1, len(others)))) as pool:
            for _ in pool.map(inspect, others):
                finished += 1
                report("ports", finished / max(1, len(others)))
        listener.join(timeout=6)
        if cancel.is_set():
            return ScanResult(network, [], started, time.time() - started, method, True)

        report("names", 1.0)
        for ip, item in announced.items():
            device = devices.get(ip)
            if device is None:
                if ip not in inside:
                    continue
                device = devices[ip] = Device(ip=ip, mac=table.get(ip), vendor=oui.vendor(table.get(ip)))
            device.services = sorted(set(device.services) | item.services)
            friendly = next((n for n in item.names if n and not n.lower().startswith(("wfadevice", "spotifyconnect"))),
                            None)
            if friendly:
                device.names["mdns" if ip not in _upnp_only(item) else "upnp"] = friendly
            if item.hostname and item.hostname.lower() not in GENERIC and not device.names.get("dhcp"):
                device.names["host"] = item.hostname
            device.model = device.model or item.model
            device.maker = device.maker or item.maker
        for device in devices.values():
            device.kind = classify(device)
        result = sorted(devices.values(), key=lambda d: (not d.is_gateway, not d.is_self,
                                                         tuple(int(p) for p in d.ip.split("."))))
        return ScanResult(network, result, started, time.time() - started, method)


def _upnp_only(item: discover.Announced) -> set:
    """Names that came only from UPnP (no mDNS services) are stored under 'upnp'."""
    return set() if item.services else {None}

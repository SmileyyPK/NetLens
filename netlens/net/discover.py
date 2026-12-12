"""Devices that announce themselves: mDNS / Bonjour (AirPlay, Chromecast, printers, HomeKit, phones) and SSDP /
UPnP (TVs, routers, consoles, speakers). Both are multicast questions answered by the devices; NetLens only
listens to the answers and remembers which address offered which service and under which name.
"""

from __future__ import annotations

import re
import select
import socket
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Optional
from xml.etree import ElementTree

from . import dns

MDNS = ("224.0.0.251", 5353)
SSDP = ("239.255.255.250", 1900)
SERVICES_QUERY = "_services._dns-sd._udp.local"
# Asked directly as well: some devices do not answer the service list question.
COMMON_SERVICES = ("_airplay._tcp.local", "_googlecast._tcp.local", "_ipp._tcp.local", "_printer._tcp.local",
                   "_hap._tcp.local", "_companion-link._tcp.local", "_spotify-connect._tcp.local",
                   "_smb._tcp.local", "_raop._tcp.local", "_sonos._tcp.local", "_androidtvremote2._tcp.local",
                   "_ssh._tcp.local", "_http._tcp.local", "_homekit._tcp.local", "_matter._tcp.local",
                   "_device-info._tcp.local", "_workstation._tcp.local", "_amzn-wplay._tcp.local")


@dataclass
class Announced:
    services: set[str] = field(default_factory=set)       # "_airplay._tcp"
    names: list[str] = field(default_factory=list)        # friendly instance names ("Living Room")
    hostname: Optional[str] = None                        # "Mac-mini" from an A record
    model: Optional[str] = None                           # from TXT "model=" / "md=" or UPnP modelName
    maker: Optional[str] = None                           # UPnP manufacturer
    upnp_type: Optional[str] = None                       # urn:schemas-upnp-org:device:MediaRenderer:1

    def merge(self, other: "Announced") -> None:
        self.services |= other.services
        for name in other.names:
            if name not in self.names:
                self.names.append(name)
        self.hostname = self.hostname or other.hostname
        self.model = self.model or other.model
        self.maker = self.maker or other.maker
        self.upnp_type = self.upnp_type or other.upnp_type


def _service_of(name: str) -> Optional[str]:
    match = re.search(r"(_[a-z0-9-]+\._(?:tcp|udp))\.local\.?$", name, re.I)
    return match.group(1).lower() if match else None


def _instance_of(name: str) -> Optional[str]:
    match = re.match(r"^(.+?)\.(_[a-z0-9-]+\._(?:tcp|udp))\.local\.?$", name, re.I)
    if not match:
        return None
    instance = match.group(1).replace("\\032", " ").replace("\\.", ".")
    instance = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1))), instance)
    if "@" in instance:                                   # RAOP: "A1B2C3D4E5F6@Living Room"
        instance = instance.split("@", 1)[1]
    instance = re.sub(r"\s*\[[0-9a-f:]{17}\]$", "", instance, flags=re.I)     # "Router [04:92:26:65:14:40]"
    if re.fullmatch(r"[0-9a-f-]{16,}", instance, re.I):   # Chromecast ids and similar: not a name
        return None
    return instance


def _txt_model(text: str) -> Optional[str]:
    match = re.search(r"(?:^|\s)(?:model|md|ty|usb_MDL)=([^\s][^=]*?)(?=\s\w+=|$)", text)
    return match.group(1).strip() if match else None


def parse_mdns(data: bytes) -> Announced:
    found = Announced()
    message = dns.parse_message(data)
    for record in message.answers + message.extra:
        if record.type == 12:                       # PTR: service -> instance / services list
            service = _service_of(record.value) or _service_of(record.name)
            if service and service != "_services._dns-sd._udp":
                found.services.add(service)
            instance = _instance_of(record.value)
            if instance and instance not in found.names:
                found.names.append(instance)
        elif record.type == 33:                     # SRV: instance -> host:port
            service = _service_of(record.name)
            if service:
                found.services.add(service)
            host = record.value.rsplit(":", 1)[0]
            if host.endswith(".local") and not found.hostname:
                found.hostname = dns.clean_name(host)
        elif record.type == 1 and record.name.endswith(".local") and not found.hostname:
            found.hostname = dns.clean_name(record.name)
        elif record.type == 16 and not found.model:
            found.model = _txt_model(record.value)
    return found


def mdns_browse(timeout: float = 2.5, cancel=None) -> dict[str, Announced]:
    """Asks the network which mDNS services exist, then who offers each. Answers come back to our own port
    (legacy unicast), so nothing has to listen on 5353."""
    results: dict[str, Announced] = {}
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    except OSError:
        return results
    asked: set[str] = set()

    def ask(name: str) -> None:
        if name not in asked:
            asked.add(name)
            try:
                sock.sendto(dns.build_query(name, "PTR", 0, recursion=False), MDNS)
            except OSError:
                pass
    try:
        ask(SERVICES_QUERY)
        for name in COMMON_SERVICES:
            ask(name)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not (cancel and cancel.is_set()):
            ready = select.select([sock], [], [], 0.2)[0]
            if not ready:
                continue
            try:
                data, (addr, _port) = sock.recvfrom(9000)
                found = parse_mdns(data)
            except (OSError, ValueError, IndexError):
                continue
            for service in found.services:
                ask(f"{service}.local")
            results.setdefault(addr, Announced()).merge(found)
    finally:
        sock.close()
    return results


# --- SSDP / UPnP ------------------------------------------------------------------------------------------------

@dataclass
class SsdpReply:
    ip: str
    location: str
    server: str = ""
    st: str = ""


def parse_ssdp(text: str, ip: str) -> Optional[SsdpReply]:
    headers = {}
    for line in text.split("\r\n")[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()
    if "location" not in headers:
        return None
    return SsdpReply(ip, headers["location"], headers.get("server", ""), headers.get("st") or headers.get("nt", ""))


def ssdp_search(timeout: float = 2.0, target: str = "ssdp:all", cancel=None) -> list[SsdpReply]:
    message = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
               f"MX: {max(1, int(timeout) - 1)}\r\nST: {target}\r\n\r\n").encode()
    replies: list[SsdpReply] = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    except OSError:
        return replies
    try:
        sock.sendto(message, SSDP)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not (cancel and cancel.is_set()):
            if not select.select([sock], [], [], 0.2)[0]:
                continue
            try:
                data, (addr, _port) = sock.recvfrom(4096)
            except OSError:
                continue
            reply = parse_ssdp(data.decode("utf-8", errors="replace"), addr)
            if reply and not any(r.location == reply.location for r in replies):
                replies.append(reply)
    except OSError:
        pass
    finally:
        sock.close()
    return replies


@dataclass
class UpnpDevice:
    friendly: str = ""
    maker: str = ""
    model: str = ""
    model_number: str = ""
    device_type: str = ""
    services: list[tuple[str, str]] = field(default_factory=list)   # (serviceType, absolute control URL)


def parse_description(xml: str, base: str) -> UpnpDevice:
    xml = re.sub(r'\sxmlns="[^"]+"', "", xml, count=1)
    root = ElementTree.fromstring(xml)
    device = root.find("device")
    result = UpnpDevice()
    if device is not None:
        result.friendly = (device.findtext("friendlyName") or "").strip()
        result.maker = (device.findtext("manufacturer") or "").strip()
        result.model = (device.findtext("modelName") or "").strip()
        result.model_number = (device.findtext("modelNumber") or "").strip()
        result.device_type = (device.findtext("deviceType") or "").strip()
    url_base = (root.findtext("URLBase") or "").strip() or base
    for service in root.iter("service"):
        control = (service.findtext("controlURL") or "").strip()
        if control:
            result.services.append(((service.findtext("serviceType") or "").strip(),
                                    urllib.request.urljoin(url_base, control)))
    return result


def describe(location: str, timeout: float = 2.0) -> Optional[UpnpDevice]:
    if not location.startswith("http://"):
        return None
    try:
        with urllib.request.urlopen(location, timeout=timeout) as response:
            return parse_description(response.read(200_000).decode("utf-8", errors="replace"), location)
    except Exception:
        return None


def upnp_devices(timeout: float = 2.0, cancel=None) -> dict[str, Announced]:
    """IP -> what its UPnP description says (friendly name, maker, model)."""
    replies = ssdp_search(timeout, cancel=cancel)
    found: dict[str, Announced] = {}
    with ThreadPoolExecutor(8) as pool:
        for reply, device in zip(replies, pool.map(lambda r: describe(r.location), replies)):
            item = found.setdefault(reply.ip, Announced())
            if device and "wifialliance" not in device.device_type.lower():   # WPS helper, not the device
                if device.friendly and device.friendly not in item.names:
                    item.names.append(device.friendly)
                item.maker = item.maker or device.maker or None
                item.model = item.model or device.model or None
                item.upnp_type = item.upnp_type or device.device_type or None
    return found

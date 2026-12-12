"""System command output from macOS, Windows (also in Polish) and Linux turns into addresses, routes and times."""

import unittest

from netlens.net import arp, iface, ping, trace
from netlens.net.traffic import WRAP, counter_delta, parse_nettop

MAC_ARP = """? (192.168.1.1) at 4:92:26:65:14:40 on en0 ifscope [ethernet]
? (192.168.1.41) at b0:4a:39:4:6a:98 on en0 ifscope [ethernet]
? (192.168.1.50) at (incomplete) on en0 ifscope [ethernet]
? (192.168.1.255) at ff:ff:ff:ff:ff:ff on en0 ifscope [ethernet]
? (224.0.0.251) at 1:0:5e:0:0:fb on en0 ifscope permanent [ethernet]
"""

WIN_ARP = """
Interfejs: 192.168.1.20 --- 0x7
  Adres internetowy      Adres fizyczny        Typ
  192.168.1.1           04-92-26-65-14-40     dynamiczne
  192.168.1.44          08-91-15-60-44-e9     dynamiczne
  192.168.1.255         ff-ff-ff-ff-ff-ff     statyczne
  224.0.0.22            01-00-5e-00-00-16     statyczne
"""

PROC_ARP = """IP address       HW type     Flags       HW address            Mask     Device
192.168.1.1      0x1         0x2         04:92:26:65:14:40     *        wlan0
192.168.1.77     0x1         0x0         00:00:00:00:00:00     *        wlan0
"""


class ArpTest(unittest.TestCase):
    def test_macos(self):
        self.assertEqual(arp.parse_unix(MAC_ARP), {"192.168.1.1": "04:92:26:65:14:40",
                                                   "192.168.1.41": "B0:4A:39:04:6A:98"})

    def test_windows_polish(self):
        self.assertEqual(arp.parse_windows(WIN_ARP), {"192.168.1.1": "04:92:26:65:14:40",
                                                      "192.168.1.44": "08:91:15:60:44:E9"})

    def test_linux(self):
        self.assertEqual(arp.parse_proc(PROC_ARP), {"192.168.1.1": "04:92:26:65:14:40"})


class RouteTest(unittest.TestCase):
    def test_macos_route(self):
        text = "   route to: default\ndestination: default\n    gateway: 192.168.1.1\n  interface: en0\n"
        self.assertEqual(iface.parse_route_get(text), "192.168.1.1")
        self.assertIsNone(iface.parse_route_get("route: writing to routing socket: not in table"))

    def test_windows_route_prefers_lowest_metric(self):
        text = """IPv4 Route Table
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      10.0.0.1       10.0.0.5     50
          0.0.0.0          0.0.0.0   192.168.1.1   192.168.1.20     25
"""
        self.assertEqual(iface.parse_route_print(text), "192.168.1.1")
        self.assertEqual(iface.parse_route_print(text, local="10.0.0.5"), "10.0.0.1")

    def test_linux_route(self):
        text = "Iface\tDestination\tGateway\tFlags\nwlan0\t00000000\t0101A8C0\t0003\n"
        self.assertEqual(iface.parse_proc_route(text), "192.168.1.1")

    def test_resolv_conf(self):
        text = "# comment\nnameserver 192.168.1.1\nnameserver 1.1.1.1\nnameserver 192.168.1.1\nsearch home\n"
        self.assertEqual(iface.parse_resolv_conf(text), ["192.168.1.1", "1.1.1.1"])

    def test_hosts_to_scan(self):
        info = iface.NetInfo("en0", "192.168.1.159", "255.255.255.0", "192.168.1.1", None)
        hosts = iface.hosts_to_scan(info)
        self.assertEqual((len(hosts), hosts[0], hosts[-1]), (254, "192.168.1.1", "192.168.1.254"))
        self.assertEqual(info.cidr, "192.168.1.0/24")
        big = iface.NetInfo("en0", "10.0.200.7", "255.255.0.0", "10.0.0.1", None)
        hosts = iface.hosts_to_scan(big, limit=256)
        self.assertIn("10.0.0.1", hosts)
        self.assertIn("10.0.200.7", hosts)
        self.assertLessEqual(len(hosts), 257)


class PingParseTest(unittest.TestCase):
    def test_outputs(self):
        self.assertEqual(ping.parse_ping_output("64 bytes from 1.1.1.1: icmp_seq=0 ttl=57 time=9.731 ms"), 9.731)
        self.assertEqual(ping.parse_ping_output("Odpowiedź z 1.1.1.1: bajtów=32 czas=12ms TTL=57"), 12.0)
        self.assertEqual(ping.parse_ping_output("Reply from 192.168.1.1: bytes=32 time<1ms TTL=64"), 1.0)
        self.assertIsNone(ping.parse_ping_output("Request timed out.\nUpłynął limit czasu żądania."))

    def test_packet_checksum(self):
        packet = ping.echo_packet(0x1234, 7)
        self.assertEqual(packet[0], 8)
        self.assertEqual(ping.checksum(packet), 0)       # a valid packet sums to zero


class TraceParseTest(unittest.TestCase):
    def test_macos(self):
        text = """traceroute to wikipedia.org (185.15.59.224), 30 hops max, 40 byte packets
 1  192.168.1.1  3.512 ms  2.901 ms  3.110 ms
 2  * * *
 3  109.231.34.200  5.6 ms *  6.0 ms
"""
        hops = trace.parse_traceroute(text)
        self.assertEqual([h.ttl for h in hops], [1, 2, 3])
        self.assertEqual(hops[0].addr, "192.168.1.1")
        self.assertAlmostEqual(hops[0].best, 2.901)
        self.assertIsNone(hops[1].addr)
        self.assertEqual(hops[1].loss, 1.0)
        self.assertAlmostEqual(hops[2].loss, 1 / 3)
        self.assertTrue(hops[0].private)


class TrafficParseTest(unittest.TestCase):
    def test_nettop(self):
        text = ",bytes_in,bytes_out,\nSafari.512,10240,2048,\nkernel_task.0,5,6,\nnot a line\n"
        self.assertEqual(parse_nettop(text), {("Safari", 512): (10240, 2048), ("kernel_task", 0): (5, 6)})

    def test_counter_delta(self):
        self.assertEqual(counter_delta(100, 250), 150)
        self.assertEqual(counter_delta(WRAP - 100, 50), 150)     # wrapped past 4 GB
        self.assertEqual(counter_delta(5000, 20), 20)            # the router restarted

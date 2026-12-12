"""MAC makers, DNS messages, NetBIOS names and the speed test helpers, without the network."""

import struct
import unittest

from netlens.net import dns, oui, speed
from netlens.net.dnstest import ServerScore, servers_to_test
from netlens.net.scan import Device, classify


class OuiTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(oui.normalize_mac("4:92:26:65:14:40"), "04:92:26:65:14:40")
        self.assertEqual(oui.normalize_mac("04-92-26-65-14-40"), "04:92:26:65:14:40")
        self.assertEqual(oui.normalize_mac("0492.2665.1440"), "04:92:26:65:14:40")
        self.assertIsNone(oui.normalize_mac("ff:ff:ff:ff:ff:ff"))
        self.assertIsNone(oui.normalize_mac("nonsense"))

    def test_random_and_multicast(self):
        self.assertTrue(oui.is_random("D2:00:3E:6A:1E:26"))
        self.assertFalse(oui.is_random("04:92:26:65:14:40"))
        self.assertTrue(oui.is_multicast("01:00:5E:00:00:FB"))

    def test_vendor_database(self):
        self.assertIn("ASUS", oui.vendor("04:92:26:65:14:40") or "")
        self.assertIn("Apple", oui.vendor("00:03:93:00:00:01") or "")
        self.assertIsNone(oui.vendor("D2:00:3E:6A:1E:26"))
        self.assertEqual(oui.short_vendor("ASUSTek COMPUTER INC."), "ASUSTek")
        self.assertEqual(oui.short_vendor("Apple, Inc."), "Apple")


def answer(query: bytes, records: list[tuple[int, bytes]], rcode: int = 0) -> bytes:
    """A DNS reply to `query`, with compressed names pointing at the question."""
    qid = query[:2]
    header = qid + struct.pack(">HHHHH", 0x8180 | rcode, 1, len(records), 0, 0)
    body = query[12:]
    for rtype, rdata in records:
        body += b"\xc0\x0c" + struct.pack(">HHIH", rtype, 1, 300, len(rdata)) + rdata
    return header + body


class DnsTest(unittest.TestCase):
    def test_query_and_answers(self):
        query = dns.build_query("example.com", "A", qid=0x4242)
        self.assertEqual(query[:2], b"\x42\x42")
        reply = dns.parse_message(answer(query, [(1, bytes([93, 184, 215, 14])), (1, bytes([1, 2, 3, 4]))]))
        self.assertEqual(reply.id, 0x4242)
        self.assertEqual([r.value for r in reply.answers], ["93.184.215.14", "1.2.3.4"])

    def test_nxdomain(self):
        query = dns.build_query("nothing.invalid")
        reply = dns.parse_message(answer(query, [], rcode=3))
        self.assertEqual((reply.rcode, reply.answers), (3, []))

    def test_ptr_name_and_cleaning(self):
        self.assertEqual(dns.reverse_name("192.168.1.41"), "41.1.168.192.in-addr.arpa")
        query = dns.build_query("41.1.168.192.in-addr.arpa", "PTR")
        rdata = dns.encode_name("roborock-vacuum-a15.home")
        reply = dns.parse_message(answer(query, [(12, rdata)]))
        self.assertEqual(dns.clean_name(reply.answers[0].value), "roborock-vacuum-a15")

    def test_netbios(self):
        name = b"BRW74977901913 ".ljust(15) + b"\x00"
        data = b"\x00" * 56 + bytes([1]) + name + b"\x04\x00"
        self.assertEqual(dns.parse_netbios(data), "BRW74977901913")


class DnsTestPlanTest(unittest.TestCase):
    def test_servers(self):
        servers = servers_to_test("192.168.1.1", ["192.168.1.1", "9.9.9.9"])
        self.assertEqual((servers[0].server, servers[0].kind), ("192.168.1.1", "router"))
        self.assertEqual(len({s.server for s in servers}), len(servers))   # no server twice
        self.assertIn("1.1.1.1", {s.server for s in servers})

    def test_score(self):
        fast = ServerScore("A", "1.1.1.1", "public", first=[10.0], cached=[2.0, 4.0], uncached=[20.0])
        slow = ServerScore("B", "8.8.8.8", "public", first=[30.0], cached=[25.0], uncached=[40.0])
        broken = ServerScore("C", "9.9.9.9", "public", first=[None], cached=[None, 5.0], uncached=[None])
        self.assertEqual(fast.cached_ms, 3.0)
        self.assertLess(fast.score, slow.score)
        self.assertFalse(broken.works)
        self.assertIsNone(broken.score)


class SpeedHelpersTest(unittest.TestCase):
    def test_server_timing(self):
        self.assertEqual(speed.server_timing("cfSpeedEdge;dur=3, cfSpeedWorker;dur=14"), 17)
        self.assertEqual(speed.server_timing(None), 0)

    def test_jitter_and_rate(self):
        self.assertIsNone(speed.jitter([10.0]))
        self.assertAlmostEqual(speed.jitter([10.0, 14.0, 12.0]), 3.0)
        samples = [(0.5, 0), (1.0, 1_000_000), (2.0, 3_500_000), (4.0, 8_500_000)]
        self.assertAlmostEqual(speed.steady_rate(samples), (8_500_000 - 1_000_000) * 8 / 3.0)
        self.assertIsNone(speed.steady_rate(samples[:2]))


class ClassifyTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(classify(Device("192.168.1.1", is_gateway=True)), "router")
        printer = Device("192.168.1.230", vendor="Cloud Network Technology", ports=[631, 9100])
        self.assertEqual(classify(printer), "printer")
        phone = Device("192.168.1.58", mac="D2:00:3E:6A:1E:26", names={"dhcp": "moto-g85-5G"})
        self.assertEqual(classify(phone), "phone")
        self.assertEqual(Device("192.168.1.9").key, "ip:192.168.1.9")

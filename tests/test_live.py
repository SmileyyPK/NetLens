"""On this machine, without the internet: pinging and tracing localhost, the local network and the ARP table."""

import sys
import unittest

from netlens.net import arp, iface, ping, trace


class LiveTest(unittest.TestCase):
    def test_ping_localhost(self):
        result = ping.ping("127.0.0.1", timeout=2.0)
        self.assertTrue(result.ok, result)
        self.assertLess(result.rtt, 500)
        expected = "icmp.dll" if sys.platform.startswith("win") else "socket"
        self.assertEqual(ping.method(), expected)     # the fast way, without administrator rights

    def test_unknown_host(self):
        self.assertFalse(ping.ping("no-such-host.invalid", timeout=1.0).ok)

    def test_trace_localhost(self):
        result = trace.trace("127.0.0.1", max_hops=3, probes=1, timeout=1.0)
        self.assertTrue(result.reached)
        self.assertEqual(result.hops[-1].addr, "127.0.0.1")

    def test_local_network_and_arp_table_do_not_crash(self):
        info = iface.local_network()
        if info is not None:
            self.assertTrue(info.ip)
            self.assertLessEqual(len(iface.hosts_to_scan(info)), iface.MAX_HOSTS + 1)
        self.assertIsInstance(arp.read_table(), dict)

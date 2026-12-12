"""Start point of the downloadable app (PyInstaller)."""
import os
import sys

if os.environ.get("SMOKE_TEST"):  # CI: does the packaged app have its modules, data, fonts and certificates?
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import sqlite3
    import tempfile
    import time

    import certifi
    from PySide6.QtNetwork import QLocalServer  # noqa: F401
    from PySide6.QtWidgets import QApplication

    from netlens import __version__, theme
    from netlens.engine.history import History
    from netlens.monitor import Snapshot
    from netlens.net import arp, dns, iface, oui, ping
    from netlens.net.traffic import InterfaceMeter
    from netlens.settings import Settings
    from netlens.ui.state import LiveState
    from netlens.ui.window import SECTIONS, MainWindow

    if not os.path.exists(certifi.where()):
        sys.exit("certifi certificates missing")
    if not oui.vendor("04:92:26:65:14:40"):
        sys.exit("MAC maker database missing")
    try:
        from scapy.all import ARP, Ether  # noqa: F401
    except Exception as error:   # raw ARP scans (Npcap / root) need Scapy's layers
        sys.exit(f"scapy missing: {error}")
    answer = ping.ping("127.0.0.1", timeout=2.0)
    if not answer.ok:
        sys.exit(f"ping failed ({ping.method()})")
    dns.build_query("example.com")
    app = QApplication([])
    theme.apply(app)
    from PySide6.QtGui import QFontDatabase
    if not {"Space Grotesk", "JetBrains Mono"} <= set(QFontDatabase.families()):
        sys.exit("fonts missing")
    icon = os.path.join(os.path.dirname(theme.__file__), "assets", "icon.png")
    if not os.path.exists(icon) or not os.path.exists(theme.CHEVRON):
        sys.exit("icon or combo box arrow missing")
    history = History(os.path.join(tempfile.mkdtemp(), "smoke.sqlite3"))
    live = LiveState(Settings(), history)
    window = MainWindow(live, icon)
    meter = InterfaceMeter()
    meter.sample()
    live.add(Snapshot(time.time(), {"gateway": 2.0, "internet": answer.rtt, "backup": None}, meter.sample()))
    for key in SECTIONS:
        window.show_section(key)
    net = iface.local_network()
    print("NetLens", __version__, "ping", ping.method(), f"{answer.rtt:.2f} ms", "network",
          net.cidr if net else "none", "arp", len(arp.read_table()), "sqlite", sqlite3.sqlite_version, "OK")
    sys.exit(0)

from netlens.__main__ import main  # noqa: E402

sys.exit(main())

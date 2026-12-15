<p align="center">
  <img src="assets/icon.svg" width="128" height="128" alt="NetLens icon">
</p>

<h1 align="center">🔎 NetLens</h1>

<p align="center">
  <b>A network analyzer that remembers when your internet failed and who was online, for macOS and Windows.</b><br>
  Devices on your network with makers and names, a live network map, delay and packet loss to the router and
  the internet, DNS benchmark, traceroute, a speed test with bufferbloat grade, traffic of your programs and the
  whole home, and a Network Timeline of every problem.
</p>

<p align="center">
  <a href="https://github.com/SmileyyPK/NetLens/releases/latest"><img src="https://img.shields.io/github/v/release/SmileyyPK/NetLens?label=release&color=ff2a3d" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-111?logo=apple" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows&logoColor=white" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/PySide6-Qt%206.8-41CD52?logo=qt&logoColor=white" alt="PySide6">
  <img src="https://img.shields.io/badge/Scapy-optional-555" alt="Scapy">
  <img src="https://img.shields.io/badge/SQLite-history-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/admin%20rights-not%20needed-2ea043" alt="No administrator rights needed">
  <a href="https://github.com/SmileyyPK/NetLens/actions/workflows/tests.yml"><img src="https://github.com/SmileyyPK/NetLens/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
</p>

<p align="center">
  <a href="https://smileyypk.github.io/"><b>smileyypk.github.io</b></a> · all my apps in one place
</p>

<p align="center">
  <img src="docs/overview.jpg" width="860" alt="NetLens overview: quality score, router and internet delay, devices and the last speed test">
</p>

---

## At a glance

| macOS | Windows | What it does |
|:---:|:---:|---|
| **⌘1** – **⌘7** | **Ctrl+1** – **Ctrl+7** | Overview · Devices · Network map · Traffic · Speed test · Diagnostics · Timeline |
| **⌘,** | **Ctrl+,** | Settings |
| **⌘R** | **Ctrl+R** | Scan the network for devices now |
| **⌘T** | **Ctrl+T** | Run a speed test |
| **⌘F** | **Ctrl+F** | Search devices by name, address, maker or kind |
| **⌘E** | **Ctrl+E** | Export the Timeline period as CSV |

NetLens pings your router and two internet addresses every 2 seconds, scans the network every 5 minutes and
keeps 30 days of history in a local SQLite database. It keeps watching from the menu bar (macOS) or the tray
(Windows) when the window is closed and tells you when the internet drops or a new device joins. It needs no
administrator rights. The interface is in English by default; Polish is one click away in Settings.

## Contents

- [Features](#-features)
- [What each system can tell](#-what-each-system-can-tell)
- [Download](#-download)
- [First launch](#first-launch)
- [How to use](#how-to-use)
- [How problems are detected](#how-problems-are-detected)
- [Speed test](#speed-test)
- [Settings](#settings)
- [Privacy](#privacy)
- [Troubleshooting](#troubleshooting)
- [Build from source](#build-from-source)
- [Architecture](#architecture)
- [Releasing a new version](#releasing-a-new-version)
- [Uninstall](#uninstall)
- [License](#license)

## ✨ Features

| | Feature | What it means |
|:---:|---|---|
| 📡 | **Device scan** | Every device on your network with IP, MAC, maker (offline database of 59,000 MAC prefixes), name and kind: router, computer, phone, TV, speaker, printer, console, camera, NAS, smart home. Names come from the router (DHCP), Bonjour/mDNS, UPnP and NetBIOS. Rename devices and fix their kind; NetLens remembers them per network. |
| 🔔 | **New device alerts** | A notification when a device NetLens has never seen joins the network. A red badge on *Devices* counts them. Phones with private (random) MAC addresses are marked as such. |
| 🗺️ | **Network map** | The internet, your router and every device around it, colored by kind, with the ping of each one. Drag, zoom, click for details, show offline devices; after a traceroute the map adds your provider's routers between the router and the internet. |
| 📶 | **Delay and packet loss** | Router, internet (1.1.1.1) and a second internet target from another company, every 2 s. Jitter, loss per minute and a 0–100 quality score that says *why* it is lower. |
| 🚨 | **Problem detection** | Four kinds: router not answering, internet outage, packet loss, high delay. Each one is recorded with its start, end, worst loss and delay, and a notification when it starts and ends. |
| 🕰️ | **Network Timeline** | 1 h, 6 h, 24 h or 7 days: delay to the router and the internet with problems shaded, packet loss, traffic, and one lane per device showing **when it was online**. Every problem lists the devices that were online and what this computer was busy with. CSV export. |
| ⚡ | **Speed test** | Download, upload, idle delay, jitter, **delay under load** and a bufferbloat grade (A+ to F), against Cloudflare's nearest server. History chart and table; optional automatic tests every 1–24 h. |
| 🧪 | **DNS test** | Your router, the DNS this computer uses and six public resolvers (Cloudflare, Google, Quad9, OpenDNS, AdGuard, Control D): first lookup, cached, uncached, success rate and whether they redirect names that do not exist. Plus *Do the servers agree?* for any name. |
| 🧭 | **Traceroute** | Every hop to any host with best and average delay, loss, names and a delay bar; the biggest jump is pointed out. No administrator rights needed. |
| 📊 | **Traffic** | This computer live and over 24 h / 7 days, **the whole home** from the router's counters (UPnP), and per-program traffic on this computer. |
| 🔄 | **One-click updates** | When a new version is out, a banner offers **Update now**: the app downloads it, checks its SHA-256, replaces itself and opens again. |

<p align="center">
  <img src="docs/timeline.jpg" width="860" alt="Network Timeline: delays with problems shaded, packet loss, traffic and the devices that were online">
</p>

## 🧭 What each system can tell

Both versions have the same pages and look the same. Where a system does not give something without
administrator rights, NetLens says so instead of guessing:

| | macOS | Windows |
|---|---|---|
| Ping and traceroute | ✅ unprivileged ICMP sockets | ✅ `IcmpSendEcho` (the Windows ping API) |
| Device scan | ✅ ping sweep + system ARP table; raw ARP (Scapy) only when run as root | ✅ ping sweep + ARP table; raw ARP when [Npcap](https://npcap.com) is installed |
| Names | ✅ DHCP (router), Bonjour, UPnP, NetBIOS | ✅ the same |
| Traffic per program | ✅ bytes per program (`nettop`) | ⚠️ open connections per program (bytes need administrator rights) |
| Whole-home traffic | ✅ when the router shares UPnP counters | ✅ the same |
| Traffic per other device | ❌ see below | ❌ see below |

**Why not "which device uses how much internet"?** Other devices talk to the router directly; their packets
never pass through this computer. The only ways to count them are the router's own statistics or putting this
computer in the middle of every connection (ARP spoofing), which slows the network down, trips security
software and is not something an app should do quietly. NetLens shows what can be measured honestly: the
**whole home** total from the router (UPnP), exact numbers **for this computer** and its programs, and the
Timeline shows **which devices were online** when the line was busy or broken.

## 📥 Download

| System | File |
|---|---|
| macOS with Apple Silicon (M1–M4) | [NetLens-macOS-AppleSilicon.zip](https://github.com/SmileyyPK/NetLens/releases/latest/download/NetLens-macOS-AppleSilicon.zip) |
| macOS with Intel | [NetLens-macOS-Intel.zip](https://github.com/SmileyyPK/NetLens/releases/latest/download/NetLens-macOS-Intel.zip) |
| Windows 10 / 11 | [NetLens-Windows.exe](https://github.com/SmileyyPK/NetLens/releases/latest/download/NetLens-Windows.exe) |

All versions: [Releases](https://github.com/SmileyyPK/NetLens/releases).
NetLens is also available as a module in [SmileyyHub](https://github.com/SmileyyPK/SmileyyHub).

## First launch

1. **System warning.** The app isn't signed with a paid certificate, so the first time:
   on macOS **System Settings → Privacy & Security → Open Anyway**, on Windows **More info → Run anyway**.
2. **macOS:** unzip and drag `NetLens.app` to **Applications**. **Windows:** run `NetLens-Windows.exe`
   (a single file, no installer).
3. **Local network access.** macOS 15 asks once whether NetLens may find devices on your local network:
   choose **Allow**. Windows may ask about the firewall: allow **private networks**.
4. The first scan starts right away and takes about 10 seconds; delays appear within 2 seconds.
   **History starts now:** the Timeline fills in from the first minute.
5. Optional: **Settings → Launch at login**, so NetLens records problems from the moment you log in.

**Started from [SmileyyHub](https://github.com/SmileyyPK/SmileyyHub).** The hub passes `--language en|pl`
(saved like the switch in Settings) and, for **Settings**, `--settings`: the window opens on Settings and the
panel flashes red. `--background` starts without a window (used by *Launch at login*).

## How to use

1. **Overview** answers *is my internet OK?*: the quality score, the reason when it is lower, delay to the router
   and the internet, packet loss, traffic, devices, the last speed test and your network (address, router model,
   WAN address, DNS, public IP).
2. **Devices**: search, switch between *Online* and *All known*, click a device for its details (names and where
   they came from, open ports, services, first and last seen). Give it your own name and kind; right-click to
   copy its IP, MAC or name; *Open web page* appears when the device serves one (router, printer, NAS). Right-click the table header to show
   the MAC and first/last seen columns.
3. **Network map**: click a device for a card with its address, maker and ping, then **Open in Devices**.
   *Show offline* adds known devices that are away; *Arrange* and *Fit* tidy the view.
4. **Traffic**: *Live*, *24 h* or *7 days*. The dashed green line is the whole home (when the router shares it).
5. **Speed test**: press **Start test** (about 25 seconds). The bufferbloat grade tells how calls and games
   behave while someone downloads.
6. **Diagnostics**: *DNS test* (about 2 seconds) and *Traceroute* with quick targets (1.1.1.1, google.com, your
   router…).
7. **Timeline**: pick the period, hover the chart for delays and the devices online at that moment, read the
   problem list below, **Export CSV** for a report (`netlens.csv` and `netlens-problems.csv`).

<p align="center">
  <img src="docs/devices.jpg" width="860" alt="Devices: the list with makers and kinds, and the details of one device">
</p>

<p align="center">
  <img src="docs/map.jpg" width="860" alt="Network map: the internet, the router and every device around it">
</p>

## How problems are detected

Every round NetLens pings the router, the internet target and a second target from another company
(1.1.1.1 and 8.8.8.8). Three lost packets cost nothing; a problem has to last:

| Problem | Starts when | Notification |
|---|---|---|
| **Router not answering** | 3 rounds in a row without the router | yes |
| **Internet outage** | 3 rounds in a row without **both** internet targets (one silent server is not an outage) | yes |
| **Packet loss** | ≥ 5% of internet pings lost within a minute (2 / 5 / 10% in Settings) | yes |
| **High delay** | average internet delay ≥ 150 ms over 30 s (80 / 150 / 300 ms in Settings) | no |

A problem ends after 15 calm seconds. It only gets worse while it lasts (high delay → outage) and is saved as
one entry with its worst loss and delay. When the line comes back, the pings lost during the outage do not count
as packet loss afterwards. Rounds taken during a speed test are kept out of the score and the history: the test
fills the line on purpose.

## Speed test

| Measurement | How |
|---|---|
| Download / upload | 6 parallel streams to `speed.cloudflare.com` for 10 s each; the first quarter (TCP warm-up) is skipped |
| Delay | 20 small requests, minus the time the server reports it spent (`Server-Timing`) |
| Jitter | average change between consecutive delays |
| Under load | ICMP pings to 1.1.1.1 while downloading |
| Bufferbloat | how much the delay grows under load: < 5 ms **A+**, < 30 **A**, < 60 **B**, < 200 **C**, < 400 **D**, more **F** |

A 10-second test on a fast line moves a few hundred MB, so automatic tests are off by default and run 6 s
when switched on. They are skipped during an open problem.

<p align="center">
  <img src="docs/speed.jpg" width="860" alt="Speed test: gauge, download, upload, delay, jitter, delay under load and bufferbloat grade">
</p>

## Settings

| Setting | Default | Meaning |
|---|---|---|
| Language | English | English or Polish |
| Ping every | 2 s | 1, 2 or 5 s |
| Internet target | 1.1.1.1 | 1.1.1.1, 8.8.8.8 or 9.9.9.9; the second target is always from another company |
| High delay from | 150 ms | 80, 150 or 300 ms |
| Packet loss from | 5% | 2, 5 or 10% |
| Scan for devices | 5 min | Off, 2, 5, 15 or 60 min |
| Automatic speed test | Off | Every 1, 3, 6 or 24 h |
| Keep history for | 30 days | 7, 30 or 90 days; speed tests are kept 90 days |
| Notify about new devices / outages | on | System notifications, at most one every 6 s |
| Keep watching when the window is closed | on | Off = closing the window quits |
| Launch at login | off | Starts without a window (`--background`) |
| History | – | Size, since when, where it is, **Clear history** (devices and their names stay) |

Settings are saved right away in `~/Library/Application Support/NetLens/settings.json` (macOS) or
`%APPDATA%\NetLens\settings.json` (Windows).

## Privacy

- History stays on the computer, in `history.sqlite3` (`~/Library/Application Support/NetLens/` on macOS,
  `%LOCALAPPDATA%\NetLens\` on Windows). Nothing is uploaded and there is no account.
- What NetLens contacts, and only to measure:
  - your **router** and devices on your **local network** (ping, ARP, Bonjour, UPnP, NetBIOS, DNS names);
  - **1.1.1.1 and 8.8.8.8** (or the target you pick) with small ping packets;
  - **speed.cloudflare.com** during a speed test (Cloudflare sees your IP address, like any website);
  - the **DNS servers** in the DNS test, with popular names, random names under `example.com` and one name that
    cannot exist;
  - the host you **trace**;
  - **api.github.com** once a few seconds after start, to check for updates (set `SMILEYY_NO_UPDATE_CHECK=1` to
    turn it off).
- NetLens only listens and asks. It does not change router settings and never puts itself between other
  devices and the router.

## Troubleshooting

| Problem | Fix |
|---|---|
| macOS: "NetLens can't be opened" | **System Settings → Privacy & Security → Open Anyway** (once). |
| Windows: SmartScreen | **More info → Run anyway**. |
| Only the router and this computer are found | macOS: **System Settings → Privacy & Security → Local Network → NetLens** on. Windows: allow NetLens on private networks in the firewall. Guest Wi-Fi networks often hide devices from each other. |
| A device has no name | It did not tell the router its name and does not announce itself. Give it your own name in Devices. |
| A phone shows *Private address* | Phones use a random MAC per network, which hides the maker; the name still often comes from the router. |
| *Whole home* says the router does not share its counters | Turn on **UPnP** in the router's settings, or ignore it: everything else works without it. |
| Windows: programs show connections, not bytes | Windows gives per-program bytes only to administrators. |
| The speed test is slower than other tests | Other tests pick other servers; Cloudflare's nearest location is used here. Wi-Fi is usually the limit: test with a cable to compare. |
| The Timeline has no device lanes | Turn on **Settings → Scan for devices**; lanes come from scans. |
| The window disappeared | It is still running: click the menu bar icon (macOS) or the tray icon (Windows) → **Open NetLens**. |

## Build from source

Python 3.12 on macOS or Windows:

```bash
git clone https://github.com/SmileyyPK/NetLens.git
cd NetLens
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                                        # 66 tests: parsers, DNS, detector, history, window
python -m netlens                                       # run it
```

On macOS keep the virtual environment **outside** `~/Desktop` and `~/Documents`: Qt cannot load its platform
plugin from folders protected by macOS privacy settings.

Build the downloadable app (the result lands in `dist/upload/`):

```bash
pip install "pyinstaller>=6.10" pillow
python packaging/build.py                 # or: python packaging/build.py macOS-Intel
```

The build runs the packaged app once in test mode (`SMOKE_TEST=1`): it must find its fonts, icon,
certificates, the MAC maker database and Scapy's layers, ping 127.0.0.1 and build every page.
After changing `assets/icon.svg`, run `python scripts/make_icons.py`. To refresh the maker database, run
`python scripts/make_oui.py <manuf file>` (the Wireshark `manuf` list).

## Architecture

```
netlens/
├── net/                  talking to the network (no Qt)
│   ├── iface.py          this computer's interface, gateway and DNS servers (macOS, Windows, Linux)
│   ├── ping.py           ICMP: unprivileged sockets (macOS), IcmpSendEcho (Windows), ping command (fallback)
│   ├── arp.py            the system ARP table (arp -an, arp -a in any language, /proc/net/arp)
│   ├── raw.py            raw ARP sweep through Scapy when root / Npcap allows it
│   ├── oui.py            MAC → maker from netlens/data/oui.txt.gz, random-MAC detection
│   ├── dns.py            a small DNS client (queries, PTR, answers) and NetBIOS names
│   ├── discover.py       Bonjour (mDNS), SSDP and UPnP device descriptions
│   ├── scan.py           the scan: sweep → ARP → ports → names → kind of device
│   ├── trace.py          traceroute with parallel TTL probes, or the system command
│   ├── speed.py          the Cloudflare speed test
│   ├── dnstest.py        DNS benchmark and "do the servers agree?"
│   └── traffic.py        interface counters, per-program traffic (nettop / connections), router UPnP counters
├── engine/
│   ├── quality.py        live stats, the quality score, minute rows, the problem detector
│   ├── devices.py        scans → known devices per network, new-device events, presence
│   └── history.py        SQLite (WAL): pings, traffic, programs, speed tests, devices, presence, problems, events
├── monitor.py            the collector thread: ping rounds, detector, traffic, scheduled scans and speed tests
├── ui/                   PySide6 window: overview, devices, map, traffic, speed, diagnostics, timeline, settings
│   ├── charts.py         QPainter charts (lines with problem bands, presence lanes, bars, gauge, score ring)
│   └── state.py          live buffers on the UI thread
├── app.py                single instance, tray / menu bar, notifications, update check, start options
├── hub.py · updates.py · selfupdate.py · settings.py · i18n.py · theme.py · paths.py · autostart.py · fmt.py
packaging/                PyInstaller build and smoke test
scripts/                  icon and MAC database generators
tests/                    pytest (runs on macOS and Windows in GitHub Actions)
```

**Data flow.** A `QTimer` on the collector thread pings the three targets in parallel, feeds the problem
detector and the minute aggregator, reads traffic, writes finished minutes to SQLite and hands a `Snapshot`
to the window through a queued Qt signal. Scans, speed tests, DNS tests and traceroutes run in their own
threads and report progress the same way. The window keeps the last 20 minutes in memory and reads older
history only for the Traffic, Speed and Timeline pages.

**Why Graphviz is not used.** The map is drawn with Qt's graphics scene: it stays interactive (drag, zoom,
click), follows the app's colors and needs no extra program on the computer.

## Releasing a new version

The [`release.yml`](.github/workflows/release.yml) workflow builds macOS (Apple Silicon and Intel) and
Windows versions, tests the packaged app and publishes the files in Releases:

```bash
git tag v1.0.1
git push origin v1.0.1
```

The Apple Silicon zip is built locally from the same tag when GitHub's ARM machines are busy:
`git worktree add --detach /tmp/nl v1.0.1`, then `GITHUB_REF_NAME=v1.0.1 python packaging/build.py
macOS-AppleSilicon` and `gh release upload v1.0.1 dist/upload/NetLens-macOS-AppleSilicon.zip`.

## Uninstall

**macOS:**

1. Menu bar icon → **Quit NetLens** (turn off *Launch at login* first if it was on).
2. Delete `NetLens.app` from **Applications**.
3. Delete settings and history: `rm -rf ~/Library/Application\ Support/NetLens`
   and, if present, `~/Library/LaunchAgents/pl.smileyy.netlens.plist`.

**Windows:**

1. Tray icon → **Quit NetLens** (turn off *Launch at login* first if it was on).
2. Delete `NetLens-Windows.exe`.
3. Delete `%APPDATA%\NetLens` and `%LOCALAPPDATA%\NetLens`.

## License

[MIT](LICENSE): you may use, change and distribute this code as long as you keep the author notice.

The fonts [Space Grotesk](https://github.com/floriankarsten/space-grotesk) and
[JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) are under the SIL Open Font License
(license files in `netlens/assets/fonts`). The MAC maker list is built from Wireshark's
[manufacturer list](https://www.wireshark.org/download/automated/data/manuf), which is generated from the
public IEEE registry.

---

<p align="center">Made by <a href="https://smileyypk.github.io">Smileyy</a> · more apps at <a href="https://smileyypk.github.io">smileyypk.github.io</a></p>

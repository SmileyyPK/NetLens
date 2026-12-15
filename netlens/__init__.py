"""NetLens: a network analyzer for macOS and Windows. Finds every device on the local network, watches latency
and packet loss, tests DNS, traces routes, measures speed, draws the network map and keeps a timeline of when the
internet had problems and which devices were online at the time."""

try:  # packaging/build.py writes this file from the version tag
    from ._build_version import VERSION as __version__
except ImportError:
    __version__ = "1.1.0"

REPO = "NetLens"  # github.com/SmileyyPK/<REPO>: update check
APP_NAME = "NetLens"  # file names in Releases

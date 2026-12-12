"""Buduje wersję do pobrania: macOS (.app w .zip) albo Windows (.exe).

Użycie (z katalogu głównego repozytorium):
    pip install -r requirements.txt pyinstaller pillow
    python packaging/build.py                # platforma wykrywana automatycznie
    python packaging/build.py macOS-Intel    # własna nazwa platformy w nazwie pliku

Wynik trafia do dist/upload/, np. NetLens-macOS-AppleSilicon.zip albo NetLens-Windows.exe.
Na GitHubie robi to automatycznie workflow .github/workflows/release.yml
po wypchnięciu tagu wersji, np. `git tag v1.0.1 && git push --tags`.
"""
from __future__ import annotations

import os
import platform
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

# --- ustawienia tej aplikacji ------------------------------------------------
APP_NAME = "NetLens"
ENTRY = "packaging/entry.py"
BUNDLE_ID = "pl.smileyy.netlens"
WINDOWED = True          # False = program konsolowy (okno terminala)
MENU_BAR_APP = False      # macOS: zwykła aplikacja z oknem i ikoną w Docku
_PKG = Path(__file__).resolve().parent.parent / "netlens"
EXTRA_ARGS = ['--add-data', f"{_PKG / 'assets'}{os.pathsep}netlens/assets",
              '--add-data', f"{_PKG / 'data'}{os.pathsep}netlens/data",          # MAC maker database (OUI)
              '--hidden-import', 'PySide6.QtSvg', '--hidden-import', 'PySide6.QtNetwork',
              # Scapy loads its protocol layers by name at run time (raw ARP scans with Npcap / root)
              '--collect-submodules', 'scapy.layers', '--collect-submodules', 'scapy.arch',
              '--collect-data', 'scapy', '--hidden-import', 'scapy.all']
for _module in ("matplotlib", "IPython", "cryptography", "numpy", "tkinter"):
    EXTRA_ARGS += ["--exclude-module", _module]
for _module in ("QtQml", "QtQuick", "QtSql", "QtTest", "QtOpenGL", "QtOpenGLWidgets", "QtXml",
                "QtConcurrent", "QtDBus", "QtPrintSupport"):
    EXTRA_ARGS += ["--exclude-module", f"PySide6.{_module}"]
def _discover_services() -> tuple:
    """The mDNS services NetLens asks about (netlens/net/discover.py), without importing the app."""
    import ast
    tree = ast.parse((_PKG / "net" / "discover.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "COMMON_SERVICES":
            return ast.literal_eval(node.value)
    return ()


MAC_ARGS = []
WIN_ARGS = []
MAC_PLIST = {"NSHumanReadableCopyright": "© 2026 Smileyy",
             "CFBundleDisplayName": "NetLens",
             "LSMinimumSystemVersion": "12.0",
             # macOS 15+ asks once before an app may talk to devices on the local network (scans, pings)
             "NSLocalNetworkUsageDescription": "NetLens scans your local network to list its devices and "
                                               "measures the delay to your router.",
             "NSBonjourServices": ["_services._dns-sd._udp"] + [
                 name.removesuffix(".local") for name in _discover_services()]}
# -----------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
UPLOAD = DIST / "upload"
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"


def version() -> str:
    ref = os.environ.get("GITHUB_REF_NAME", "")
    return ref[1:] if ref.startswith("v") else "1.0.0"


def default_platform() -> str:
    if IS_WIN:
        return "Windows"
    if IS_MAC:
        return "macOS-AppleSilicon" if platform.machine() == "arm64" else "macOS-Intel"
    return "Linux"


def run(cmd, **kwargs) -> None:
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kwargs)


def smoke_test(binary: Path) -> None:
    """Uruchamia spakowaną aplikację w trybie testu: sprawdza, czy ma wszystkie moduły."""
    env = dict(os.environ, SMOKE_TEST="1")
    run([binary], env=env, timeout=180)
    print("Test spakowanej aplikacji: OK", flush=True)


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else default_platform()
    shutil.rmtree(DIST, ignore_errors=True)
    shutil.rmtree(ROOT / "build", ignore_errors=True)
    UPLOAD.mkdir(parents=True)
    (ROOT / "netlens" / "_build_version.py").write_text(f'VERSION = "{version()}"\n', encoding="utf-8")

    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--name", APP_NAME, "--icon", ROOT / "netlens" / "assets" / ("icon.ico" if IS_WIN else "icon.png"),
            "--specpath", ROOT / "build", *EXTRA_ARGS,
            "--windowed" if WINDOWED else "--console"]
    if IS_MAC:
        args += ["--osx-bundle-identifier", BUNDLE_ID, *MAC_ARGS]
        if not WINDOWED:
            args.append("--onefile")
    else:
        args += ["--onefile", *WIN_ARGS]
    run(args + [ROOT / ENTRY])

    if IS_MAC and WINDOWED:
        app = DIST / f"{APP_NAME}.app"
        smoke_test(app / "Contents" / "MacOS" / APP_NAME)
        plist_path = app / "Contents" / "Info.plist"
        info = plistlib.loads(plist_path.read_bytes())
        info.update({"CFBundleShortVersionString": version(), "CFBundleVersion": version(),
                     "NSHighResolutionCapable": True, **MAC_PLIST})
        if MENU_BAR_APP:
            info["LSUIElement"] = True
        plist_path.write_bytes(plistlib.dumps(info))
        # Po zmianie Info.plist trzeba podpisać ponownie (podpis lokalny, ad-hoc).
        run(["xattr", "-cr", app])
        run(["codesign", "--force", "--deep", "--sign", "-", app])
        out = UPLOAD / f"{APP_NAME}-{target}.zip"
        run(["ditto", "-c", "-k", "--norsrc", "--keepParent", app, out])
    elif IS_MAC:
        binary = DIST / APP_NAME
        smoke_test(binary)
        run(["codesign", "--force", "--sign", "-", binary])
        out = UPLOAD / f"{APP_NAME}-{target}.zip"
        run(["ditto", "-c", "-k", "--norsrc", binary, out])
    else:
        exe = DIST / f"{APP_NAME}.exe"
        smoke_test(exe)
        out = UPLOAD / f"{APP_NAME}-{target}.exe"
        shutil.copy2(exe, out)
    print(f"\nGotowe: {out}  ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()

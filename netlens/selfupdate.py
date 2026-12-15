"""Aktualizacja jednym kliknięciem: pobiera nową wersję, sprawdza ją, podmienia aplikację i uruchamia ją ponownie.

1. `prepare` pobiera plik z wydania dla tego komputera do folderu tymczasowego, sprawdza SHA-256 podany przez
   GitHuba i rozpakowuje go (macOS: <App>.app przez ditto, Windows: sam plik .exe).
2. `install_and_restart` uruchamia mały skrypt pomocniczy, a aplikacja się zamyka. Skrypt czeka, aż stara
   wersja się zakończy, wstawia nową w to samo miejsce (stara zostaje do udanej podmiany) i ją otwiera.
   Gdy aplikację zainstalował SmileyyHub, skrypt poprawia też numer wersji w jego module.json.

Aktualizuje się tylko spakowana aplikacja w folderze, do którego może pisać. W innym wypadku (uruchomienie
ze źródeł, kopia tylko do odczytu, aplikacja uruchomiona przez macOS z tymczasowej kopii) `target()` daje None
i `update_or_open` otwiera pobieranie w przeglądarce, jak dawniej.

Ten sam plik jest w każdej aplikacji Smileyy. Język komunikatów ustawia aplikacja: `selfupdate.language = ...`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from .updates import Release, _ssl_context

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")
CHUNK = 256 * 1024
HUB_MANIFEST = "module.json"  # SmileyyHub zapisuje tu zainstalowaną wersję modułu

TEXTS = {
    "en": {
        "install": "Update now",
        "install_version": "Update to {version} now",
        "downloading": "Downloading the update… {percent}%",
        "restarting": "Restarting…",
        "failed": "The update failed: {error}",
        "err.download": "the download failed ({error})",
        "err.checksum": "the downloaded file is damaged",
        "err.unpack": "the file couldn't be unpacked",
        "err.no_file": "there is no file for this system",
    },
    "pl": {
        "install": "Zaktualizuj teraz",
        "install_version": "Zaktualizuj do {version} teraz",
        "downloading": "Pobieram aktualizację… {percent}%",
        "restarting": "Uruchamiam ponownie…",
        "failed": "Aktualizacja się nie udała: {error}",
        "err.download": "pobieranie się nie udało ({error})",
        "err.checksum": "pobrany plik jest uszkodzony",
        "err.unpack": "nie udało się rozpakować pliku",
        "err.no_file": "nie ma pliku na ten system",
    },
}

language: Callable[[], str] = lambda: "en"  # noqa: E731  aplikacja podstawia swój bieżący język


def t(key: str, **values) -> str:
    try:
        code = str(language() or "en").lower()
    except Exception:
        code = "en"
    texts = TEXTS["pl"] if code.startswith(("pl", "polish", "polski")) else TEXTS["en"]
    text = texts.get(key) or TEXTS["en"].get(key) or key
    return text.format(**values) if values else text


class SelfUpdateError(Exception):
    """Problem z aktualizacją, z opisem w języku aplikacji."""


def target(executable: Optional[str] = None, frozen: Optional[bool] = None) -> Optional[Path]:
    """Plik do podmiany (<App>.app albo <App>.exe) albo None, gdy aplikacja nie może się sama zaktualizować."""
    if not (getattr(sys, "frozen", False) if frozen is None else frozen):
        return None
    exe = Path(executable or sys.executable).resolve()
    if IS_MAC:
        found = next((p for p in exe.parents if p.suffix == ".app"), None)
        if found is None or "/AppTranslocation/" in str(found):
            return None
    elif IS_WIN:
        found = exe
    else:
        return None
    return found if os.access(found.parent, os.W_OK) and os.access(found, os.W_OK) else None


def download(url: str, dest: Path, on_progress: Optional[Callable[[int, int], None]] = None,
             expected_size: int = 0) -> str:
    """Pobiera `url` do `dest` i zwraca SHA-256 (hex)."""
    request = urllib.request.Request(url, headers={"User-Agent": "Smileyy-self-update"})
    digest, done = hashlib.sha256(), 0
    part = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(request, timeout=60, context=_ssl_context()) as response, \
                open(part, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0) or expected_size
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total)
        if total and done != total:
            raise OSError(f"{done} / {total} B")
        part.replace(dest)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def prepare(release: Release, on_progress: Optional[Callable[[float], None]] = None,
            fetch: Callable = download, unpack: Optional[Callable[[Path, Path], None]] = None) -> Path:
    """Pobiera i sprawdza nową wersję; zwraca rozpakowaną <App>.app albo <App>.exe."""
    if not release.download_url.endswith((".zip", ".exe")):
        raise SelfUpdateError(t("err.no_file"))
    stage = Path(tempfile.mkdtemp(prefix="smileyy-update-"))
    archive = stage / release.download_url.rsplit("/", 1)[1]
    progress = (lambda done, total: on_progress(done / total if total else 0.0)) if on_progress else None
    try:
        sha = fetch(release.download_url, archive, on_progress=progress,
                    expected_size=getattr(release, "size", 0))
    except Exception as error:
        raise SelfUpdateError(t("err.download", error=error)) from error
    expected = getattr(release, "sha256", "")
    if expected and sha.lower() != expected.lower():
        archive.unlink(missing_ok=True)
        raise SelfUpdateError(t("err.checksum"))
    if archive.suffix.lower() == ".exe":
        return archive
    out = stage / "new"
    out.mkdir()
    try:
        (unpack or _unpack)(archive, out)
    except Exception as error:
        raise SelfUpdateError(t("err.unpack")) from error
    finally:
        archive.unlink(missing_ok=True)
    apps = sorted(p for p in out.iterdir() if p.suffix == ".app")
    if not apps:
        raise SelfUpdateError(t("err.unpack"))
    return apps[0]


def _unpack(archive: Path, out: Path) -> None:
    if IS_MAC:  # ditto zachowuje dowiązania, uprawnienia i podpis wewnątrz .app
        subprocess.run(["ditto", "-x", "-k", str(archive), str(out)], check=True, capture_output=True)
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(out)], capture_output=True)
    else:
        shutil.unpack_archive(str(archive), str(out), "zip")


def hub_manifest(old: Path, version: str, sha256: str) -> Optional[str]:
    """Nowa treść module.json, gdy aplikację zainstalował SmileyyHub (inaczej None)."""
    try:
        data = json.loads((old.parent / HUB_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("entry") != old.name:
        return None
    data.update(version=version, sha256=sha256 or data.get("sha256", ""), installed_at=time.time())
    return json.dumps(data, indent=2)


def mac_script(new: Path, old: Path, pid: int) -> str:
    q = lambda p: "'" + str(p).replace("'", "'\\''") + "'"  # noqa: E731
    backup = old.with_name(old.name + ".old")
    manifest = old.parent / HUB_MANIFEST
    return f"""#!/bin/sh
# Aktualizacja: czekamy na zamknięcie starej wersji, podmieniamy ją na nową i otwieramy.
n=0
while kill -0 {pid} 2>/dev/null; do
  n=$((n+1)); [ $n -gt 300 ] && {{ rm -f "$0"; exit 1; }}  # aplikacja się nie zamknęła: nic nie zmieniamy
  sleep 0.2
done
rm -rf {q(backup)}
if mv {q(old)} {q(backup)}; then
  if mv {q(new)} {q(old)}; then
    rm -rf {q(backup)}
    [ -f {q(str(manifest) + '.new')} ] && mv {q(str(manifest) + '.new')} {q(manifest)}
  else
    mv {q(backup)} {q(old)}
  fi
fi
rm -f {q(str(manifest) + '.new')}
open {q(old)}
rm -f "$0"
"""


def windows_script(new: Path, old: Path) -> str:
    # Stary .exe jest zablokowany, dopóki wszystkie procesy aplikacji się nie zakończą, więc próbujemy dłużej.
    # Gdy aplikacja się nie zamknęła (np. anulowano zamykanie), skrypt nic nie zmienia i niczego nie otwiera.
    # ping odczekuje sekundę: timeout potrzebuje konsoli, której ukryty skrypt nie ma.
    manifest = old.parent / HUB_MANIFEST
    return f"""@echo off
set n=0
:retry
move /Y "{new}" "{old}" >nul 2>&1
if not errorlevel 1 goto moved
set /a n+=1
if %n% geq 90 goto done
ping -n 2 127.0.0.1 >nul
goto retry
:moved
if exist "{manifest}.new" move /Y "{manifest}.new" "{manifest}" >nul 2>&1
start "" "{old}"
:done
if exist "{manifest}.new" del "{manifest}.new"
(goto) 2>nul & del "%~f0"
"""


def _clean_env() -> dict:
    """Środowisko nowej wersji bez zmiennych starego procesu PyInstallera."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEIPASS"))}


def install_and_restart(new: Path, old: Path, release: Optional[Release] = None, pid: Optional[int] = None,
                        runner: Callable = subprocess.Popen) -> None:
    """Uruchamia skrypt, który podmieni `old` na `new` po zamknięciu aplikacji. Potem aplikacja ma się zamknąć."""
    pid = pid or os.getpid()
    if release is not None:
        manifest = hub_manifest(old, release.version, getattr(release, "sha256", ""))
        if manifest:
            (old.parent / (HUB_MANIFEST + ".new")).write_text(manifest, encoding="utf-8")
    folder = Path(tempfile.mkdtemp(prefix="smileyy-update-"))
    if IS_WIN:
        script = folder / "update.cmd"
        script.write_text(windows_script(new, old), encoding="utf-8")
        flags = 0x00000200 | 0x08000000  # CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW (ukryta konsola)
        runner(["cmd.exe", "/c", str(script)], creationflags=flags, close_fds=True, env=_clean_env())
    else:
        script = folder / "update.sh"
        script.write_text(mac_script(new, old, pid), encoding="utf-8")
        script.chmod(0o700)
        runner(["/bin/sh", str(script)], start_new_session=True, close_fds=True, env=_clean_env(),
               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


_busy = threading.Lock()


def update_or_open(release: Release, open_url: Callable[[str], None], on_status: Callable[[str], None],
                   quit_app: Callable[[], None], on_failed: Optional[Callable[[str], None]] = None) -> bool:
    """Przycisk „Zaktualizuj teraz”. Bez możliwości podmiany: otwiera pobieranie w przeglądarce.

    on_status(tekst), on_failed(tekst) i quit_app() są wołane z wątku roboczego: aplikacja sama przenosi je do
    wątku interfejsu. Zwraca True, gdy aktualizacja ruszyła w tle (albo już trwa).
    """
    old = target()
    if old is None:
        open_url(release.download_url)
        return False
    if not _busy.acquire(blocking=False):
        return True

    def work() -> None:
        last = [-1]

        def progress(fraction: float) -> None:
            percent = int(fraction * 100)
            if percent != last[0]:
                last[0] = percent
                on_status(t("downloading", percent=percent))
        try:
            progress(0.0)
            new = prepare(release, on_progress=progress)
            on_status(t("restarting"))
            install_and_restart(new, old, release)
        except Exception as error:
            _busy.release()
            message = t("failed", error=error if isinstance(error, SelfUpdateError) else error.__class__.__name__)
            (on_failed or on_status)(message)
            return
        quit_app()

    threading.Thread(target=work, name="self-update", daemon=True).start()
    return True

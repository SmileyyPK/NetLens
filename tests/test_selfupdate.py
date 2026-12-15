"""Testy aktualizacji jednym kliknięciem (bez sieci: pobieranie i rozpakowanie są podstawione)."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from netlens import selfupdate
from netlens.updates import Release

ZIP = "https://github.com/SmileyyPK/X/releases/download/v9.0.0/X-macOS-AppleSilicon.zip"
EXE = "https://github.com/SmileyyPK/X/releases/download/v9.0.0/X-Windows.exe"


def setUpModule():  # komunikaty po angielsku, niezależnie od języka ustawionego przez inne testy
    global _english
    _english = mock.patch.object(selfupdate, "language", lambda: "en")
    _english.start()


def tearDownModule():
    _english.stop()


def release(url=ZIP, sha256=""):
    return Release(version="9.0.0", page_url="https://github.com/x", download_url=url, sha256=sha256, size=4)


def fake_fetch(content=b"data"):
    def fetch(url, dest, on_progress=None, expected_size=0):
        Path(dest).write_bytes(content)
        if on_progress:
            on_progress(len(content), len(content))
        return hashlib.sha256(content).hexdigest()
    return fetch


class TargetTest(unittest.TestCase):
    def test_not_from_source(self):
        self.assertIsNone(selfupdate.target(sys.executable, frozen=False))

    @unittest.skipUnless(sys.platform == "darwin", "pakiet .app na macOS")
    def test_mac_app_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "X.app" / "Contents" / "MacOS" / "X"
            exe.parent.mkdir(parents=True)
            exe.write_text("")
            self.assertEqual(selfupdate.target(str(exe), frozen=True), (Path(tmp) / "X.app").resolve())
            self.assertIsNone(selfupdate.target("/private/var/folders/AppTranslocation/A/d/X.app/Contents/MacOS/X",
                                                frozen=True))


class PrepareTest(unittest.TestCase):
    def test_bad_checksum_is_refused(self):
        with self.assertRaisesRegex(selfupdate.SelfUpdateError, "damaged"):
            selfupdate.prepare(release(sha256="0" * 64), fetch=fake_fetch())

    def test_download_error_is_readable(self):
        def broken(*args, **kwargs):
            raise OSError("HTTP 500")
        with self.assertRaisesRegex(selfupdate.SelfUpdateError, "HTTP 500"):
            selfupdate.prepare(release(), fetch=broken)

    def test_exe_and_zip(self):
        progress = []
        new = selfupdate.prepare(release(EXE, hashlib.sha256(b"data").hexdigest()), on_progress=progress.append,
                                 fetch=fake_fetch())
        self.assertEqual((new.name, new.read_bytes(), progress), ("X-Windows.exe", b"data", [1.0]))
        app = selfupdate.prepare(release(), fetch=fake_fetch(),
                                 unpack=lambda archive, out: (out / "X.app" / "Contents").mkdir(parents=True))
        self.assertEqual(app.name, "X.app")
        with self.assertRaisesRegex(selfupdate.SelfUpdateError, "unpacked"):
            selfupdate.prepare(release(), fetch=fake_fetch(), unpack=lambda archive, out: None)

    def test_polish_messages(self):
        with mock.patch.object(selfupdate, "language", lambda: "pl"):
            self.assertEqual(selfupdate.t("install"), "Zaktualizuj teraz")
            with self.assertRaisesRegex(selfupdate.SelfUpdateError, "uszkodzony"):
                selfupdate.prepare(release(sha256="0" * 64), fetch=fake_fetch())


class InstallTest(unittest.TestCase):
    def test_hub_manifest_gets_the_new_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "X.app"
            self.assertIsNone(selfupdate.hub_manifest(old, "9.0.0", "ab"))
            (Path(tmp) / "module.json").write_text(json.dumps({"version": "1.0.0", "entry": "X.app", "sha256": ""}))
            data = json.loads(selfupdate.hub_manifest(old, "9.0.0", "ab"))
            self.assertEqual((data["version"], data["sha256"], data["entry"]), ("9.0.0", "ab", "X.app"))

    def test_restart_starts_helper_without_pyinstaller_variables(self):
        calls = []
        with mock.patch.dict(os.environ, {"_PYI_APPLICATION_HOME_DIR": "x", "_MEIPASS2": "y"}):
            selfupdate.install_and_restart(Path("/tmp/new.app"), Path("/tmp/none/old.app"), pid=1,
                                           runner=lambda args, **kw: calls.append((args, kw)))
        args, kwargs = calls[0]
        self.assertTrue(Path(args[-1]).exists())
        self.assertNotIn("_PYI_APPLICATION_HOME_DIR", kwargs["env"])
        self.assertNotIn("_MEIPASS2", kwargs["env"])

    def test_windows_script(self):
        script = selfupdate.windows_script(Path(r"C:\t\new.exe"), Path(r"C:\Apps\X.exe"))
        self.assertIn(r'move /Y "C:\t\new.exe" "C:\Apps\X.exe"', script)
        self.assertIn(r'start "" "C:\Apps\X.exe"', script)
        self.assertNotIn("timeout", script)

    @unittest.skipIf(sys.platform.startswith("win"), "powłoka POSIX")
    def test_mac_script_swaps_after_the_app_quits(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            old, new = tmp / "Apps" / "My X's.app", tmp / "cache" / "X.app"
            for app, text in ((old, "old"), (new, "new")):
                app.mkdir(parents=True)
                (app / "v").write_text(text)
            (old.parent / "module.json.new").write_text("{}")
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            (bin_dir / "open").write_text(f'#!/bin/sh\necho "$1" > "{tmp}/opened"\n')
            (bin_dir / "open").chmod(0o755)
            waiting = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.6)"])
            threading.Thread(target=waiting.wait, daemon=True).start()
            script = tmp / "update.sh"
            script.write_text(selfupdate.mac_script(new, old, waiting.pid))
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}")
            self.assertEqual(subprocess.run(["/bin/sh", str(script)], env=env, timeout=30).returncode, 0)
            self.assertEqual((old / "v").read_text(), "new")
            self.assertEqual((old.parent / "module.json").read_text(), "{}")
            self.assertFalse(new.exists() or script.exists() or old.with_name(old.name + ".old").exists())
            self.assertEqual((tmp / "opened").read_text().strip(), str(old))


class UpdateOrOpenTest(unittest.TestCase):
    def test_without_writable_app_opens_the_download(self):
        opened = []
        with mock.patch.object(selfupdate, "target", return_value=None):
            started = selfupdate.update_or_open(release(), opened.append, print, lambda: None)
        self.assertEqual((started, opened), (False, [ZIP]))

    def test_downloads_installs_and_quits(self):
        status, done = [], threading.Event()
        with mock.patch.object(selfupdate, "target", return_value=Path("/tmp/X.app")), \
                mock.patch.object(selfupdate, "prepare", return_value=Path("/tmp/n/X.app")), \
                mock.patch.object(selfupdate, "install_and_restart") as install:
            self.assertTrue(selfupdate.update_or_open(release(), print, status.append, done.set))
            self.assertTrue(done.wait(5))
        install.assert_called_once()
        self.assertEqual(status[-1], "Restarting…")
        self.assertFalse(selfupdate._busy.acquire(blocking=False))  # drugi klik nie zaczyna od nowa
        selfupdate._busy.release()

    def test_failure_is_reported_and_can_be_retried(self):
        failed, done = [], threading.Event()
        with mock.patch.object(selfupdate, "target", return_value=Path("/tmp/X.app")), \
                mock.patch.object(selfupdate, "prepare", side_effect=selfupdate.SelfUpdateError("boom")):
            selfupdate.update_or_open(release(), print, lambda s: None, lambda: None,
                                      on_failed=lambda m: (failed.append(m), done.set()))
            self.assertTrue(done.wait(5))
        self.assertEqual(failed, ["The update failed: boom"])
        self.assertTrue(selfupdate._busy.acquire(blocking=False))
        selfupdate._busy.release()

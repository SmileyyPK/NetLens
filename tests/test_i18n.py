"""Both languages have the same texts, with the same {placeholders}, and every key used in the code exists."""

import re
import string
import unittest
from pathlib import Path

from netlens import i18n

PACKAGE = Path(i18n.__file__).parent


def placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


class TextsTest(unittest.TestCase):
    def test_same_keys_and_placeholders(self):
        en, pl = i18n.STRINGS["en"], i18n.STRINGS["pl"]
        self.assertEqual(set(en) - set(pl), set())
        self.assertEqual(set(pl) - set(en), set())
        for key in en:
            with self.subTest(key=key):
                self.assertEqual(placeholders(en[key]), placeholders(pl[key]))
                self.assertTrue(pl[key].strip())

    def test_every_literal_key_in_code_exists(self):
        used = set()
        for path in PACKAGE.rglob("*.py"):
            if path.name == "selfupdate.py":  # ma własne teksty EN/PL (selfupdate.t)
                continue
            used |= set(re.findall(r"""(?<!selfupdate\.)\bt\(\s*["']([a-z_]+\.[a-z0-9_.]+)["']""",
                                   path.read_text(encoding="utf-8")))
        missing = sorted(k for k in used if not k.endswith(".") and k not in i18n.STRINGS["en"])
        self.assertEqual(missing, [])

    def test_generated_keys_exist(self):
        from netlens.net.scan import KINDS
        from netlens.settings import Settings
        from netlens.ui.devices import COLUMNS
        from netlens.ui.timeline import RANGES
        from netlens.ui.window import SECTIONS
        keys = [f"kind.{k}" for k in KINDS] + [f"nav.{s}" for s in SECTIONS]
        keys += [f"timeline.range.{r}" for r in RANGES] + [f"devices.col.{c}" for c in COLUMNS]
        keys += [f"{p}.{k}" for p in ("problem", "status", "overview.explain")
                 for k in ("lan", "outage", "loss", "latency")]
        keys += [f"overview.explain.{k}" for k in ("ok", "testing", "offline", "slow", "jitter", "lossy")]
        keys += [f"status.{k}" for k in ("good", "fair", "poor", "offline", "waiting")]
        keys += [f"speed.grade.{g}" for g in ("A+", "A", "B", "C", "D", "F")]
        keys += [f"speed.phase.{p}" for p in ("connect", "latency", "download", "upload", "done")]
        keys += [f"scan.step.{s}" for s in ("probe", "arp", "ports", "names")]
        keys += [f"scan.method.{m}" for m in ("system", "raw")]
        keys += [f"devices.source.{s}" for s in ("mdns", "upnp", "dhcp", "netbios", "self", "host")]
        names = ("interval", "target", "latency_limit", "loss_limit", "scan_every", "speed_every",
                 "retention_days", "notify_devices", "notify_problems", "keep_running")
        keys += [f"settings.{n}" for n in names] + [f"settings.{n}_text" for n in names if n != "keep_running"]
        self.assertTrue(all(hasattr(Settings(), n) for n in names))
        self.assertEqual([k for k in keys if k not in i18n.STRINGS["en"]], [])

    def test_switching_and_fallback(self):
        i18n.set_language("pl")
        self.assertEqual(i18n.t("nav.timeline"), "Oś czasu")
        i18n.set_language("xx")
        self.assertEqual(i18n.language(), "en")
        self.assertEqual(i18n.t("no.such.key"), "no.such.key")


if __name__ == "__main__":
    unittest.main()


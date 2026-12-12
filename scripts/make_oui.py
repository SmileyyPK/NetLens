"""Builds netlens/data/oui.txt.gz, the offline list of network card makers, from Wireshark's `manuf` file
(the IEEE MA-L, MA-M and MA-S registries in one file).

    python scripts/make_oui.py                 # downloads https://www.wireshark.org/download/automated/data/manuf
    python scripts/make_oui.py path/to/manuf   # or uses a local copy

Each line of the output: <prefix in hex>\t<prefix length in bits>\t<vendor>.
"""
import gzip
import sys
import urllib.request
from pathlib import Path

URL = "https://www.wireshark.org/download/automated/data/manuf"
OUT = Path(__file__).resolve().parent.parent / "netlens" / "data" / "oui.txt.gz"


def parse(text: str):
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("\t") if p.strip()]
        if len(parts) < 2:
            continue
        prefix, bits = parts[0], 24
        if "/" in prefix:
            prefix, bits_text = prefix.split("/", 1)
            bits = int(bits_text)
        digits = prefix.replace(":", "").replace("-", "").upper()
        name = parts[2] if len(parts) > 2 else parts[1]
        digits = digits[: bits // 4]
        if len(digits) * 4 != bits:
            continue
        yield digits, bits, name


def main() -> None:
    if len(sys.argv) > 1:
        text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
    else:
        text = urllib.request.urlopen(URL, timeout=60).read().decode("utf-8", errors="replace")
    rows = sorted(set(parse(text)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"{prefix}\t{bits}\t{name}\n" for prefix, bits, name in rows)
    OUT.write_bytes(gzip.compress(body.encode("utf-8"), 9, mtime=0))
    print(f"{OUT.name}: {len(rows)} prefixes, {OUT.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()

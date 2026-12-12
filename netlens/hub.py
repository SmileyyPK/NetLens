"""SmileyyHub contract (github.com/SmileyyPK/SmileyyHub).

SmileyyHub starts its modules with two extra arguments:

  --settings          open the settings right away
  --language en|pl    use this interface language and save it, as if picked in the app

parse() takes both out of the argument list, so the rest of the app never sees them.
An unknown language is ignored; the app keeps its saved one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

LANGUAGES = ("en", "pl")


@dataclass
class HubArgs:
    settings: bool = False
    language: Optional[str] = None
    rest: list = field(default_factory=list)


def parse(argv: Sequence[str]) -> HubArgs:
    result = HubArgs()
    items = list(argv)
    index = 0
    while index < len(items):
        arg = items[index]
        value = None
        if arg == "--settings":
            result.settings = True
        elif arg == "--language":
            if index + 1 < len(items):
                index += 1
                value = items[index]
        elif arg.startswith("--language="):
            value = arg.split("=", 1)[1]
        else:
            result.rest.append(arg)
        if value is not None and value.strip().lower() in LANGUAGES:
            result.language = value.strip().lower()
        index += 1
    return result

"""Interface texts in English (default) and Polish.

    from .i18n import t
    t("devices.subtitle", count=12, online=9)

English is used when nothing else is chosen; the choice is saved in settings.py and applied with set_language().
"""

from __future__ import annotations

DEFAULT_LANGUAGE = "en"
LANGUAGES = {"en": "English", "pl": "Polski"}  # code -> name shown in the language switch

STRINGS: dict[str, dict[str, str]] = {"en": {}, "pl": {}}

_language = DEFAULT_LANGUAGE


def set_language(code: str) -> None:
    global _language
    _language = code if code in LANGUAGES else DEFAULT_LANGUAGE
    try:   # number fields follow the app's language, not the system region: 90.0 in English, 90,0 in Polish
        from PySide6.QtCore import QLocale
        QLocale.setDefault(QLocale(QLocale.Polish if _language == "pl" else QLocale.English,
                                   QLocale.Poland if _language == "pl" else QLocale.UnitedStates))
    except ImportError:
        pass


def language() -> str:
    return _language


def t(key: str, **values) -> str:
    """Text for the current language; falls back to English, then to the key itself."""
    text = STRINGS[_language].get(key) or STRINGS[DEFAULT_LANGUAGE].get(key) or key
    return text.format(**values) if values else text

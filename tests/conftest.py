import os
import sys
import tempfile

import pytest

if sys.platform != "darwin":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # CI: windows without a screen
# Tests never read or overwrite the user's real settings or history.
os.environ["NETLENS_CONFIG_DIR"] = tempfile.mkdtemp(prefix="netlens-config-")
os.environ["NETLENS_DATA_DIR"] = tempfile.mkdtemp(prefix="netlens-data-")
os.environ["SMILEYY_NO_UPDATE_CHECK"] = "1"

from netlens import i18n  # noqa: E402


@pytest.fixture(autouse=True)
def default_language():
    """Every test starts in English (the default) and leaves no other language behind."""
    i18n.set_language("en")
    yield
    i18n.set_language("en")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    from netlens import theme
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app

"""Keep the server's import-time configuration migration away from the user's settings."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


def pytest_configure(config):
    directory = TemporaryDirectory(prefix="voiceon-pytest-")
    config.add_cleanup(directory.cleanup)
    patch = pytest.MonkeyPatch()
    config.add_cleanup(patch.undo)
    patch.setenv("VOICEON_CONFIG", str(Path(directory.name) / "config.json"))

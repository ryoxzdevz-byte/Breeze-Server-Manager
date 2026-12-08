"""User-data locations, including the one-time move from the old folder name.

Up to 0.4 the app kept its data in the folder derived from the package name
(``%LOCALAPPDATA%\\mcsc\\mcsc`` on Windows, ``~/.local/share/mcsc`` on Linux).
Breeze now uses ``%LOCALAPPDATA%\\Breeze`` (``~/.local/share/Breeze``); the old
folder is moved there on the first run so servers, settings, worlds and logs
are kept.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from appdirs import user_data_dir

logger = logging.getLogger(__name__)

APP_NAME = "Breeze"
# Folder used up to 0.4. It is only read for the one-time migration.
LEGACY_APP_NAME = "mcsc"


def _legacy_data_dir() -> Path:
    """Where the old name kept the data (appdirs adds an author folder on Windows)."""
    try:
        return Path(user_data_dir(LEGACY_APP_NAME))
    except Exception:  # pylint: disable=broad-exception-caught
        return Path()


def data_dir() -> str:
    """The Breeze data folder, moving the old one there on first use."""
    current = Path(user_data_dir(APP_NAME, False))
    legacy = _legacy_data_dir()
    if not current.exists() and legacy.is_dir() and legacy != current:
        try:
            current.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(legacy), str(current))
            logger.info("Moved the user data from %s to %s", legacy, current)
            # On Windows the old author folder is now empty: drop it.
            try:
                legacy.parent.rmdir()
            except OSError:
                pass
        except OSError:
            logger.exception("Can't move the user data from %s to %s", legacy, current)
    return os.fspath(current)

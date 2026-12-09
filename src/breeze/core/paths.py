"""User-data location for Breeze.

The app keeps servers, settings, worlds and logs under a single folder:
``%LOCALAPPDATA%\\Breeze`` on Windows and ``~/.local/share/Breeze`` on Linux.
"""

from __future__ import annotations

import os
from pathlib import Path

from appdirs import user_data_dir

APP_NAME = "Breeze"


def data_dir() -> str:
    """The Breeze data folder."""
    return os.fspath(Path(user_data_dir(APP_NAME, False)))

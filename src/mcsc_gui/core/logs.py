"""Find and read the log files kept by Breeze and by each Minecraft server.

Files are returned newest first (by modification time), with a server's
``latest.log`` always ahead of rotated/app logs. :meth:`LogFile.read_lines`
also returns the newest line first, so both the list and the viewer follow the
same order.
"""

from __future__ import annotations

import datetime
import gzip
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from mcsc_gui.config.settings import LOG_DIR_PATH

LOG_VIEW_LINES = 1000
SOURCE_APP = "Breeze"


@dataclass(frozen=True)
class LogFile:
    """A log file on disk, with the name of the app/server that wrote it."""

    path: Path
    source: str
    modified: float
    size: int

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def when(self) -> str:
        """Local date and time of the last modification."""
        return datetime.datetime.fromtimestamp(self.modified).strftime("%Y-%m-%d %H:%M")

    def read_lines(self, limit: int = LOG_VIEW_LINES, *, newest_first: bool = True) -> list[str]:
        """Read the last ``limit`` lines, stripping line endings.

        Rotated Minecraft logs are gzip compressed. A corrupt or truncated log
        is read as far as possible instead of breaking the page.
        """
        opener = gzip.open if self.path.suffix.lower() == ".gz" else open
        with opener(self.path, "rt", encoding="utf-8", errors="replace") as handle:
            lines = [line.rstrip("\r\n") for line in deque(handle, maxlen=max(0, limit))]
        return lines[::-1] if newest_first else lines


def _collect(folder: Path, source: str, patterns: Iterable[str]) -> list[LogFile]:
    files: list[LogFile] = []
    if not folder.is_dir():
        return files
    for pattern in patterns:
        for path in folder.glob(pattern):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append(LogFile(path, source, stat.st_mtime, stat.st_size))
    return files


def _sort_files(files: Iterable[LogFile]) -> list[LogFile]:
    unique: dict[str, LogFile] = {}
    for item in files:
        unique[str(item.path).lower()] = item
    # A live "latest.log" is the file users want first, even when an app log or
    # another server was touched more recently. Within a group use mtime.
    return sorted(unique.values(), key=lambda f: (
        f.path.name.casefold() == "latest.log", f.modified, str(f.path).lower()),
        reverse=True)


def _server_files(server) -> list[LogFile]:
    root = Path(server.server_dir)
    source = server.config.name or root.name
    files = _collect(root / "logs", source, ("*.log*",))
    files += _collect(root / "crash-reports", source, ("*.txt", "*.log*"))
    return files


def list_server_log_files(server) -> list[LogFile]:
    """Only one server's log files (``logs/`` and crash reports), latest first."""
    return _sort_files(_server_files(server))


def list_log_files(servers: Iterable | None = None, *,
                   log_dir: str | Path | None = None) -> list[LogFile]:
    """Every available log file, sorted with the most recent one first.

    ``servers`` is normally :func:`mcsc_gui.core.server_manager.get_servers`;
    it is a parameter so the page can be tested without the app manager.
    Use :func:`list_server_log_files` when only one server's logs are wanted.
    """
    files = _collect(Path(log_dir or LOG_DIR_PATH), SOURCE_APP, ("*.log*",))
    for server in servers or ():
        files += _server_files(server)
    return _sort_files(files)

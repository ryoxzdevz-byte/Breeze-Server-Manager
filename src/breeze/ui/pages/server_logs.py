"""Server Logs section: only this server's Minecraft logs and crash reports."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QWidget

from breeze_core import MinecraftServer

from breeze.core import logs
from breeze.core.translations import translate as _
from breeze.ui.navigator import SERVER_LOGS
from breeze.ui.pages.logs_page import LogsPage
from breeze.ui.pages.server_base import ServerPage
from breeze.ui.server_events import ServerEvents


class ServerLogsPage(ServerPage):
    """Standard server header plus a browser scoped to one server."""

    section = SERVER_LOGS

    def __init__(
        self, server: MinecraftServer, events: ServerEvents,
        parent: QWidget | None = None, *,
        log_files: Callable[[MinecraftServer], list[logs.LogFile]] = logs.list_server_log_files,
    ) -> None:
        super().__init__(server, events, parent)
        self.browser = LogsPage(
            self,
            show_heading=False,
            list_files=lambda: log_files(server),
            folder=server.server_dir / "logs",
            empty_hint=_("Start the server to create a log."))
        self.body.addWidget(self.browser, 1)

    def refresh(self) -> None:
        """Keep the server header and the scoped file list in sync."""
        super().refresh()
        if hasattr(self, "browser"):
            self.browser.refresh()

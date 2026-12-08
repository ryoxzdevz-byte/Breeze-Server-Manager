"""Server console: the live log at full size and the command input."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from breeze_core import MinecraftServer, ServerState

from breeze.config import settings as breeze_settings
from breeze.core import command_suggestions, server_manager as sm
from breeze.ui.navigator import CONSOLE
from breeze.ui.pages.server_base import ServerPage
from breeze.ui.server_events import ServerEvents
from breeze.ui.tasks import run_task
from breeze.ui.usage import filter_poll_lines, usage_history
from breeze.ui.widgets.console import ConsoleView


class ServerConsolePage(ServerPage):
    section = CONSOLE

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        self.console = ConsoleView(breeze_settings.MAX_LOG_LINES)
        self.console.command_submitted.connect(self._send_command)
        self.body.addWidget(self.console, 1)
        self.console.set_lines(filter_poll_lines(
            server.id, list(server.output), history=True))
        self.console.set_suggestions(command_suggestions.suggestions(server))
        self.refresh()

    def refresh(self) -> None:
        super().refresh()
        self.console.set_input_enabled(self.server.is_active)
        self.console.set_suggestions(command_suggestions.suggestions(self.server))

    def on_state_changed(self, old: str, new: str) -> None:
        if new == ServerState.STARTING:
            self.console.set_lines([])  # breeze_core clears its buffer on start

    def on_output(self, lines: list) -> None:
        lines = list(lines)
        self.console.append_lines(filter_poll_lines(self.server.id, lines))
        usage_history.observe_output(self.server.id, lines)

    def _send_command(self, command: str) -> None:
        # "stop" is routed to stop_server (graceful, with SERVER_STOP_TIMEOUT)
        run_task(sm.send_command(self.server, command))
